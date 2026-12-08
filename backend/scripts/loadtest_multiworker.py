"""Drive concurrent research tasks across multiple Stone Agent workers.

The script only drives already-running workers; it does not start or kill them.
Start two single-process uvicorn instances with the same DB/Redis and a paced
mock LLM, then run:

    uv run python -m scripts.loadtest_multiworker \
        --base-urls http://127.0.0.1:9560,http://127.0.0.1:9561 \
        --username <user> --password <pass> \
        --tasks 24 --concurrency 6 --cancel-ratio 0.25

Worker environment for meaningful results:

    STONE_LLM_PROVIDER=mock STONE_LLM_MOCK_DELAY_SECONDS=0.1
    STONE_GENERATION_MAX_CONCURRENT>=concurrency  (per-user slot limit)
    STONE_RATE_LIMIT_AUTH_PER_MIN>=tasks*2        (per-user request limit)
    STONE_SEARCH_PROVIDER=none
    STONE_EMBEDDING_PROVIDER=hash STONE_EMBEDDING_DIMENSION=512
    STONE_TASK_LEASE_HEARTBEAT_SECONDS=5 STONE_TASK_LEASE_TTL_SECONDS=30
    STONE_SLOT_LEASE_HEARTBEAT_SECONDS=5 STONE_SLOT_LEASE_TTL_SECONDS=30
    STONE_TASK_RECONCILE_INTERVAL_SECONDS=10
    unique STONE_INSTANCE_ID per process; metrics enabled.

It reports task throughput/latency, cross-worker cancellation results, and the
Prometheus counters scraped from each instance (leases, reconcile, slots, DB
pool peak). Exit code is 1 when any task failed unexpectedly, a lease was lost,
a slot lease leaked, or cancellations were requested but none were confirmed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.common.sse import parse_sse_frame

_METRIC_LINE = re.compile(
    r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?P<labels>\{.*\})?\s+(?P<value>[^\s]+)$"
)
_LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')

_TERMINAL_TIMEOUT = "stream_ended_without_terminal"


@dataclass
class TaskResult:
    index: int
    instance: str
    status: str
    duration: float
    task_id: str | None = None
    error: str | None = None
    cancel_result: str | None = None


@dataclass
class InstanceReport:
    base_url: str
    final_slots: dict[str, float] = field(default_factory=dict)
    slot_acquire: dict[str, float] = field(default_factory=dict)
    lease_renewed: dict[str, float] = field(default_factory=dict)
    lease_lost: dict[str, float] = field(default_factory=dict)
    reconcile_cycles: dict[str, float] = field(default_factory=dict)
    reconcile_recovered: dict[str, float] = field(default_factory=dict)
    cancel_requests: dict[str, float] = field(default_factory=dict)
    cancel_outcomes: dict[str, float] = field(default_factory=dict)
    cancel_observed: dict[str, float] = field(default_factory=dict)
    db_pool_peak_checked_out: float = 0.0
    slot_peak: float = 0.0


def _metric_key(name: str, labels: dict[str, str]) -> str:
    if not labels:
        return name
    inner = ",".join(f'{key}="{value}"' for key, value in sorted(labels.items()))
    return f"{name}{{{inner}}}"


def parse_prometheus(text: str) -> dict[str, float]:
    """Parse flat Prometheus text samples into ``{key: value}`` (labels sorted)."""
    samples: dict[str, float] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _METRIC_LINE.match(line)
        if match is None:
            continue
        labels: dict[str, str] = {}
        raw_labels = match.group("labels")
        if raw_labels:
            labels = {m.group(1): m.group(2) for m in _LABEL.finditer(raw_labels)}
        try:
            value = float(match.group("value"))
        except ValueError:
            continue
        samples[_metric_key(match.group("name"), labels)] = value
    return samples


def _get(samples: dict[str, float], name: str, **labels: str) -> float:
    return samples.get(_metric_key(name, labels), 0.0)


def _label_delta(
    before: dict[str, float],
    after: dict[str, float],
    name: str,
    *labels: str,
) -> dict[str, float]:
    keys = {key for key in (*before, *after) if key.startswith(f"{name}{{")}
    deltas: dict[str, float] = {}
    for key in keys:
        inner = key[len(name) + 1 : -1]
        parsed = {m.group(1): m.group(2) for m in _LABEL.finditer(inner)}
        if any(label not in parsed for label in labels):
            continue
        delta = after.get(key, 0.0) - before.get(key, 0.0)
        if delta:
            deltas["/".join(parsed[label] for label in labels)] = round(delta, 3)
    return deltas


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * p / 100
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[int(position)]
    return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)


async def scrape(client: httpx.AsyncClient, base_url: str) -> dict[str, float]:
    response = await client.get(f"{base_url}/metrics", timeout=5.0)
    if response.status_code == 404:
        raise RuntimeError(f"{base_url}/metrics is disabled (STONE_METRICS_ENABLED=false)")
    response.raise_for_status()
    return parse_prometheus(response.text)


async def login(client: httpx.AsyncClient, base_url: str, username: str, password: str) -> str:
    response = await client.post(
        f"{base_url}/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    response.raise_for_status()
    token = response.json().get("accessToken")
    if not token:
        raise RuntimeError("login response did not contain accessToken")
    return str(token)


async def cancel_task(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    task_id: str,
    delay_seconds: float,
) -> str:
    await asyncio.sleep(delay_seconds)
    try:
        response = await client.post(
            f"{base_url}/api/v1/tasks/{task_id}/cancel",
            headers=headers,
            timeout=10.0,
        )
    except httpx.HTTPError as exc:  # pragma: no cover - network failure path
        return f"error:{type(exc).__name__}"
    if response.status_code == 200:
        body = response.json()
        status = str(body.get("status") or "")
        result = body.get("result")
        error = body.get("error")
        if error is None and isinstance(result, dict):
            error = result.get("error")
        if status in {"queued", "running"}:
            return "timeout"
        if error in {"cancelled", "Video task cancelled"}:
            return "confirmed"
        return "finished"
    if response.status_code == 409:
        return "missed"
    return f"http_{response.status_code}"


async def run_task(
    *,
    index: int,
    base_url: str,
    cancel_url: str | None,
    client: httpx.AsyncClient,
    headers: dict[str, str],
    semaphore: asyncio.Semaphore,
    topic_prefix: str,
    run_id: str,
    cancel_delay: float,
    stream_timeout: float,
) -> TaskResult:
    async with semaphore:
        started = time.monotonic()
        topic = f"{topic_prefix}-{run_id}-{index:03d}"
        payload = {"topic": topic, "useSearch": False}
        task_id: str | None = None
        terminal: str | None = None
        error: str | None = None
        cancel_result: str | None = None
        cancel_job: asyncio.Task[str] | None = None
        finished: float | None = None
        try:
            async with client.stream(
                "POST",
                f"{base_url}/api/v1/agents/research",
                json=payload,
                headers=headers,
                timeout=stream_timeout,
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode("utf-8", "replace")
                    return TaskResult(
                        index=index,
                        instance=base_url,
                        status="http_error",
                        duration=time.monotonic() - started,
                        error=f"{response.status_code}: {body[:200]}",
                    )
                buffer = ""
                async for line in response.aiter_lines():
                    if line:
                        buffer += line + "\n"
                        continue
                    parsed = parse_sse_frame(buffer)
                    buffer = ""
                    if parsed is None:
                        continue
                    event, data = parsed
                    if event == "meta":
                        task_id = str(data.get("task_id") or "") or None
                        if cancel_url is not None and task_id is not None and cancel_job is None:
                            cancel_job = asyncio.create_task(
                                cancel_task(client, cancel_url, headers, task_id, cancel_delay)
                            )
                    elif event == "done":
                        terminal = "completed"
                        finished = time.monotonic()
                        break
                    elif event == "error":
                        code = str(data.get("code") or data.get("message") or "error")
                        terminal = "cancelled" if code == "cancelled" else "failed"
                        error = code
                        finished = time.monotonic()
                        break
                if terminal is None and buffer.strip():
                    parsed = parse_sse_frame(buffer)
                    if parsed is not None:
                        event, data = parsed
                        if event == "done":
                            terminal = "completed"
                            finished = time.monotonic()
                        elif event == "error":
                            code = str(data.get("code") or data.get("message") or "error")
                            terminal = "cancelled" if code == "cancelled" else "failed"
                            error = code
                            finished = time.monotonic()
        except (httpx.HTTPError, TimeoutError) as exc:
            return TaskResult(
                index=index,
                instance=base_url,
                status="stream_error",
                duration=time.monotonic() - started,
                task_id=task_id,
                error=type(exc).__name__,
            )
        finally:
            if cancel_job is not None:
                cancel_result = await cancel_job
        duration = (finished or time.monotonic()) - started
        return TaskResult(
            index=index,
            instance=base_url,
            status=terminal or _TERMINAL_TIMEOUT,
            duration=duration,
            task_id=task_id,
            error=error,
            cancel_result=cancel_result,
        )


async def monitor(
    *,
    client: httpx.AsyncClient,
    base_urls: list[str],
    stop: asyncio.Event,
    interval: float,
    peak_pool: dict[str, float],
    peak_slots: dict[str, float],
) -> None:
    while not stop.is_set():
        for base_url in base_urls:
            try:
                samples = await scrape(client, base_url)
            except Exception:
                continue
            checked_out = _get(
                samples,
                "stone_db_pool_connections",
                state="checked_out",
            )
            peak_pool[base_url] = max(peak_pool.get(base_url, 0.0), checked_out)
            slots = sum(
                value
                for key, value in samples.items()
                if key.startswith("stone_slot_leases_active{")
            )
            peak_slots[base_url] = max(peak_slots.get(base_url, 0.0), slots)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass


def _build_report(
    base_url: str,
    before: dict[str, float],
    after: dict[str, float],
    peak_pool: float,
    peak_slots: float,
) -> InstanceReport:
    report = InstanceReport(base_url=base_url)
    report.final_slots = {
        _label_value(key, "resource"): value
        for key, value in after.items()
        if key.startswith("stone_slot_leases_active{")
    }
    report.slot_acquire = {
        f"{resource}/{result}": value
        for resource, result, value in (
            (
                _label_value(key, "resource"),
                _label_value(key, "result"),
                after.get(key, 0.0) - before.get(key, 0.0),
            )
            for key in (*before, *after)
            if key.startswith("stone_slot_acquire_total{")
        )
        if value
    }
    report.lease_renewed = _label_delta(before, after, "stone_task_lease_renewed_total", "entity")
    report.lease_lost = _label_delta(before, after, "stone_task_lease_lost_total", "entity")
    report.reconcile_cycles = _label_delta(
        before, after, "stone_task_reconcile_cycles_total", "result"
    )
    report.reconcile_recovered = _label_delta(
        before, after, "stone_task_reconcile_recovered_total", "kind", "reason"
    )
    report.cancel_requests = {
        f"{typ}/{result}": value
        for typ, result, value in (
            (
                _label_value(key, "type"),
                _label_value(key, "result"),
                after.get(key, 0.0) - before.get(key, 0.0),
            )
            for key in (*before, *after)
            if key.startswith("stone_task_cancel_requests_total{")
        )
        if value
    }
    report.cancel_outcomes = {
        f"{typ}/{outcome}": value
        for typ, outcome, value in (
            (
                _label_value(key, "type"),
                _label_value(key, "outcome"),
                after.get(key, 0.0) - before.get(key, 0.0),
            )
            for key in (*before, *after)
            if key.startswith("stone_task_cancel_outcomes_total{")
        )
        if value
    }
    report.cancel_observed = _label_delta(before, after, "stone_task_cancel_observed_total", "type")
    report.db_pool_peak_checked_out = peak_pool
    report.slot_peak = peak_slots
    return report


def _label_value(key: str, label: str) -> str:
    inner = key[key.index("{") + 1 : key.rindex("}")] if "{" in key else ""
    for match in _LABEL.finditer(inner):
        if match.group(1) == label:
            return match.group(2)
    return ""


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--base-urls", required=True, help="comma separated, e.g. http://a,http://b"
    )
    parser.add_argument("--username")
    parser.add_argument("--password")
    parser.add_argument("--token", help="access token; skips login")
    parser.add_argument("--tasks", type=int, default=24)
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--cancel-ratio", type=float, default=0.0, help="0..1 of tasks cancelled")
    parser.add_argument("--cancel-delay-seconds", type=float, default=0.2)
    parser.add_argument("--timeout", type=float, default=120.0, help="per task stream timeout")
    parser.add_argument("--scrape-interval", type=float, default=1.0)
    parser.add_argument("--topic-prefix", default="loadtest")
    parser.add_argument(
        "--allow-single",
        action="store_true",
        help="allow one instance (cross-worker behaviour is not exercised)",
    )
    parser.add_argument(
        "--allow-unreachable",
        action="store_true",
        help="tolerate an instance that dies during the run (chaos testing)",
    )
    parser.add_argument("--json", action="store_true", help="print machine-readable summary")
    args = parser.parse_args(argv)
    if args.tasks < 1 or args.concurrency < 1:
        parser.error("--tasks and --concurrency must be positive")
    if not 0.0 <= args.cancel_ratio <= 1.0:
        parser.error("--cancel-ratio must be between 0 and 1")
    if args.password is None:
        args.password = os.environ.get("STONE_LOADTEST_PASSWORD")
    if args.token is None and not (args.username and args.password):
        parser.error("provide --token, --username with --password, or set STONE_LOADTEST_PASSWORD")
    if len([item for item in args.base_urls.split(",") if item.strip()]) < 2 and not (
        args.allow_single
    ):
        parser.error("provide at least two --base-urls (or pass --allow-single)")
    return args


def _instance_label(samples: dict[str, float]) -> str | None:
    for key in samples:
        if key.startswith("stone_app_info{"):
            return _label_value(key, "instance")
    return None


def _slot_total(samples: dict[str, float]) -> float:
    return sum(
        value for key, value in samples.items() if key.startswith("stone_slot_leases_active{")
    )


async def _final_snapshots(
    client: httpx.AsyncClient,
    base_urls: list[str],
    *,
    fallback: dict[str, dict[str, float]],
    settle_seconds: float = 2.0,
) -> tuple[dict[str, dict[str, float]], list[str]]:
    """Scrape until slot gauges settle to zero (bounded) or the deadline passes.

    Instances that became unreachable during a chaos run fall back to their
    baseline snapshot so counter deltas stay zero instead of crashing.
    """
    snapshots: dict[str, dict[str, float]] = {}
    unreachable: list[str] = []
    for base_url in base_urls:
        try:
            snapshots[base_url] = await scrape(client, base_url)
        except Exception:
            snapshots[base_url] = fallback.get(base_url, {})
            unreachable.append(base_url)
    if unreachable:
        return snapshots, unreachable
    deadline = time.monotonic() + settle_seconds
    while time.monotonic() < deadline:
        if all(_slot_total(snapshot) == 0 for snapshot in snapshots.values()):
            break
        await asyncio.sleep(0.2)
        snapshots = {base_url: await scrape(client, base_url) for base_url in base_urls}
    return snapshots, unreachable


async def run(args: argparse.Namespace) -> int:
    base_urls = [item.strip().rstrip("/") for item in args.base_urls.split(",") if item.strip()]
    if not base_urls:
        raise SystemExit("no base urls")

    limits = httpx.Limits(
        max_connections=2 * args.concurrency + 2 * len(base_urls) + 4,
        max_keepalive_connections=args.concurrency + 2,
    )
    monitor_limits = httpx.Limits(
        max_connections=len(base_urls) + 2,
        max_keepalive_connections=len(base_urls) + 2,
    )
    async with (
        httpx.AsyncClient(limits=limits, timeout=args.timeout) as client,
        httpx.AsyncClient(limits=monitor_limits, timeout=10.0) as monitor_client,
    ):
        token = args.token or await login(client, base_urls[0], args.username, args.password)
        headers = {"Authorization": f"Bearer {token}"}
        topic_prefix = args.topic_prefix

        baseline: dict[str, dict[str, float]] = {}
        instances: list[str] = []
        for base_url in base_urls:
            baseline[base_url] = await scrape(monitor_client, base_url)
            instance = _instance_label(baseline[base_url])
            if instance is None:
                print(f"warning: {base_url} does not expose stone_app_info")
            else:
                instances.append(instance)
        if len(instances) != len(set(instances)):
            raise SystemExit(
                "both instances report the same STONE_INSTANCE_ID; lease fencing "
                "requires a unique id per process"
            )

        stop = asyncio.Event()
        peak_pool: dict[str, float] = {}
        peak_slots: dict[str, float] = {}
        monitor_task = asyncio.create_task(
            monitor(
                client=monitor_client,
                base_urls=base_urls,
                stop=stop,
                interval=args.scrape_interval,
                peak_pool=peak_pool,
                peak_slots=peak_slots,
            )
        )

        semaphore = asyncio.Semaphore(args.concurrency)
        run_id = str(int(time.time()))
        cancel_count = round(args.tasks * args.cancel_ratio)
        started_all = time.monotonic()
        results = await asyncio.gather(
            *(
                run_task(
                    index=index,
                    base_url=base_urls[index % len(base_urls)],
                    cancel_url=(
                        base_urls[(index + 1) % len(base_urls)]
                        if index < cancel_count and len(base_urls) > 1
                        else None
                    ),
                    client=client,
                    headers=headers,
                    semaphore=semaphore,
                    topic_prefix=topic_prefix,
                    run_id=run_id,
                    cancel_delay=args.cancel_delay_seconds,
                    stream_timeout=args.timeout,
                )
                for index in range(args.tasks)
            )
        )
        wall = time.monotonic() - started_all

        stop.set()
        await monitor_task
        final, unreachable = await _final_snapshots(monitor_client, base_urls, fallback=baseline)

    counts = {"completed": 0, "cancelled": 0, "failed": 0, "other": 0}
    for result in results:
        if result.status in counts:
            counts[result.status] += 1
        else:
            counts["other"] += 1
    latencies = [result.duration for result in results]
    cancels = {"confirmed": 0, "timeout": 0, "finished": 0, "missed": 0, "error": 0}
    for result in results:
        outcome = result.cancel_result
        if outcome is None:
            continue
        if outcome in cancels:
            cancels[outcome] += 1
        else:
            cancels["error"] += 1

    reports = [
        _build_report(
            base_url,
            baseline[base_url],
            final[base_url],
            peak_pool.get(base_url, 0.0),
            peak_slots.get(base_url, 0.0),
        )
        for base_url in base_urls
    ]
    lease_lost = sum(sum(report.lease_lost.values()) for report in reports)
    slots_leaked = any(
        any(value > 0 for value in report.final_slots.values()) for report in reports
    )
    failures = [result for result in results if result.status not in {"completed", "cancelled"}]
    rate_limited = sum(1 for result in failures if (result.error or "").startswith("429"))
    expected_cancels = cancel_count if len(base_urls) > 1 else 0
    cancellation_failed = cancels["error"] > 0 or (
        expected_cancels > 0 and cancels["confirmed"] == 0
    )
    expected_failures = (
        [result for result in failures if result.instance in unreachable]
        if args.allow_unreachable
        else []
    )
    unexpected_failures = [result for result in failures if result not in expected_failures]
    ok = (
        not unexpected_failures
        and lease_lost == 0
        and not slots_leaked
        and not cancellation_failed
        and (not unreachable or args.allow_unreachable)
    )

    summary: dict[str, Any] = {
        "instances": base_urls,
        "tasks": args.tasks,
        "concurrency": args.concurrency,
        "wall_seconds": round(wall, 3),
        "throughput_per_second": round(len(results) / wall, 3) if wall else 0.0,
        "counts": counts,
        "latency_ms": {
            "p50": round(percentile(latencies, 50) * 1000, 1),
            "p95": round(percentile(latencies, 95) * 1000, 1),
            "p99": round(percentile(latencies, 99) * 1000, 1),
            "max": round(max(latencies, default=0.0) * 1000, 1),
        },
        "cancels": cancels,
        "rate_limited_tasks": rate_limited,
        "unreachable_instances": unreachable,
        "lease_lost_total": lease_lost,
        "slots_leaked": slots_leaked,
        "instances_report": [
            {
                "base_url": report.base_url,
                "final_slots": report.final_slots,
                "slot_acquire": report.slot_acquire,
                "lease_renewed": report.lease_renewed,
                "lease_lost": report.lease_lost,
                "reconcile_cycles": report.reconcile_cycles,
                "reconcile_recovered": report.reconcile_recovered,
                "cancel_requests": report.cancel_requests,
                "cancel_outcomes": report.cancel_outcomes,
                "cancel_observed": report.cancel_observed,
                "db_pool_peak_checked_out": report.db_pool_peak_checked_out,
                "slot_peak": report.slot_peak,
            }
            for report in reports
        ],
        "failures": [
            {
                "index": result.index,
                "instance": result.instance,
                "status": result.status,
                "error": result.error,
                "task_id": result.task_id,
            }
            for result in failures
        ],
        "ok": ok,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        _print_human(summary)
    return 0 if ok else 1


def _print_human(summary: dict[str, Any]) -> None:
    print("== Stone Agent multi-worker load test ==")
    print(f"instances : {', '.join(summary['instances'])}")
    print(
        f"tasks     : {summary['tasks']} (concurrency {summary['concurrency']}, "
        f"wall {summary['wall_seconds']}s, {summary['throughput_per_second']} tasks/s)"
    )
    print(f"counts    : {summary['counts']}")
    print(f"latency   : {summary['latency_ms']} ms")
    print(f"cancels   : {summary['cancels']}")
    if summary["unreachable_instances"]:
        print(f"unreachable: {summary['unreachable_instances']}")
    for report in summary["instances_report"]:
        print(f"\n[{report['base_url']}]")
        print(f"  final_slots          : {report['final_slots']}")
        print(f"  slot_acquire         : {report['slot_acquire']}")
        print(f"  slot_peak            : {report['slot_peak']}")
        print(f"  lease_renewed        : {report['lease_renewed']}")
        print(f"  lease_lost           : {report['lease_lost']}")
        print(f"  reconcile_cycles     : {report['reconcile_cycles']}")
        print(f"  reconcile_recovered  : {report['reconcile_recovered']}")
        print(f"  cancel_requests      : {report['cancel_requests']}")
        print(f"  cancel_outcomes      : {report['cancel_outcomes']}")
        print(f"  cancel_observed      : {report['cancel_observed']}")
        print(f"  db_pool_peak(checked_out): {report['db_pool_peak_checked_out']}")
    if summary["failures"]:
        print("\nfailures:")
        for failure in summary["failures"]:
            print(f"  {failure}")
    if summary["rate_limited_tasks"]:
        print(
            "\nhint: some tasks were rate limited (429). Raise "
            "STONE_GENERATION_MAX_CONCURRENT above --concurrency and "
            "STONE_RATE_LIMIT_AUTH_PER_MIN above tasks*2 on the workers."
        )
    print(
        f"\nverdict: {'OK' if summary['ok'] else 'FAILED'} "
        f"(lease_lost={summary['lease_lost_total']}, slots_leaked={summary['slots_leaked']}, "
        f"cancels={summary['cancels']})"
    )


def main() -> None:
    args = _parse_args()
    try:
        code = asyncio.run(run(args))
    except KeyboardInterrupt:  # pragma: no cover - interactive use
        code = 130
    sys.exit(code)


if __name__ == "__main__":
    main()
