"""Structural validation for the Prometheus alert rules and scrape example."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from app.common import metrics

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROMETHEUS_DIR = PROJECT_ROOT / "infra" / "prometheus"
RULES_PATH = PROMETHEUS_DIR / "rules" / "stone-alerts.yml"
CONFIG_PATH = PROMETHEUS_DIR / "prometheus.example.yml"
ALERTMANAGER_PATH = PROMETHEUS_DIR / "alertmanager.example.yml"

_DURATION_RE = re.compile(r"^(?:\d+(?:ms|s|m|h|d|w|y))+$")
_METRIC_RE = re.compile(r"(?<![\w])stone_[a-z0-9_]+")
_SELECTOR_RE = re.compile(r"(?<![\w])(stone_[a-z0-9_]+)\{([^}]*)\}")
_LABEL_VALUE_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*(=~|!~|!=|=)\s*"([^"]*)"')
_FUNCTION_RE = re.compile(r"(?<![\w])([a-zA-Z_][a-zA-Z0-9_]*)\s*\(")
_RATE_RE = re.compile(r"(?<![\w])(?:rate|increase)\(\s*(stone_[a-z0-9_]+)")
_UP_JOB_RE = re.compile(r'up\{job="([^"]+)"\}')

_SEVERITIES = {"critical", "warning"}
_COMPONENTS = {
    "process",
    "http",
    "db",
    "gateway",
    "auth",
    "search",
    "research",
    "event",
    "task",
    "instance",
    "redis",
}
_FUNCTIONS = {
    "sum",
    "rate",
    "increase",
    "histogram_quantile",
    "max",
    "min",
    "time",
    "and",
    "or",
    "unless",
    "on",
    "by",
    "ignoring",
    "without",
    "group_left",
    "group_right",
}
_ALLOWED_SYSTEM_METRICS = {"up"}
_CUSTOM_LABELS = {"stone_db_pool_connections": {"state"}}
_EXTRA_LABELS = {"instance", "job", "le"}

_ENUM_VALUES: dict[str, dict[str, set[str]]] = {
    "stone_auth_attempts_total": {
        "method": {"jwt", "api_key", "none"},
        "result": {
            "ok",
            "invalid_token",
            "api_key_expired",
            "api_key_revoked",
            "account_disabled",
            "missing",
            "error",
        },
    },
    "stone_auth_api_key_cache_total": {
        "result": {"hit", "miss", "expired", "corrupt", "error"},
    },
    "stone_gateway_requests_total": {"result": {"ok", "error"}},
    "stone_gateway_stream_terminal_total": {
        "result": {"completed", "error", "incomplete", "cancelled"},
    },
    "stone_event_publish_total": {
        "result": {"published", "timeout", "error", "dropped_not_started", "dropped_oversized"},
    },
    "stone_event_consume_total": {
        "result": {
            "success",
            "duplicate",
            "invalid_payload",
            "handler_error_nak",
            "handler_error_term",
        },
    },
    "stone_search_upstream_requests_total": {"result": {"ok", "empty", "error"}},
    "stone_research_deep_runs_total": {
        "result": {"ok", "empty", "degraded", "fallback_timeout", "fallback_error"},
    },
    "stone_db_pool_connections": {
        "state": {"checked_out", "checked_in", "size"},
    },
}

_REQUIRED_ALERTS = {
    "StoneWorkerDown",
    "StoneHttp5xxRateHigh",
    "StoneGatewayBreakerOpen",
    "StoneEventConsumeTerminated",
    "StoneTaskLeaseLost",
    "StoneTaskLeaseHeartbeatStale",
    "StoneInstanceDuplicateId",
    "StoneRateLimitFailOpen",
    "StoneRedisDegraded",
}


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping(
    loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate YAML key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _load(path: Path) -> Any:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_StrictLoader)


def _rules(document: Any) -> list[dict[str, Any]]:
    return [rule for group in document["groups"] for rule in group["rules"]]


def _metric_types() -> dict[str, str]:
    types: dict[str, str] = {}
    for line in metrics.render_metrics().decode().splitlines():
        if line.startswith("# TYPE "):
            _, _, name, kind = line.split()
            types[name] = kind
    return types


def _resolve_metric(name: str, types: dict[str, str]) -> tuple[str, str] | None:
    if name.endswith("_created"):
        return None
    if name in types:
        return name, types[name]
    for suffix in ("_bucket", "_sum", "_count"):
        if name.endswith(suffix):
            base = name[: -len(suffix)]
            if types.get(base) == "histogram":
                return base, "histogram"
    return None


def _collector_labels(name: str, base: str, types: dict[str, str]) -> set[str]:
    if name in _CUSTOM_LABELS:
        return set(_CUSTOM_LABELS[name])
    collector = metrics.REGISTRY._names_to_collectors.get(name)
    if collector is None:
        collector = metrics.REGISTRY._names_to_collectors.get(base)
    labels = getattr(collector, "_labelnames", ())
    return set(labels)


def _enum_tokens(value: str) -> list[str]:
    return [token for token in value.split("|") if token]


def _balanced(expression: str) -> bool:
    stripped = re.sub(r'"[^"]*"', '""', expression)
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for char in stripped:
        if char in "([{":
            stack.append(char)
        elif char in ")]}":
            if not stack or stack.pop() != pairs[char]:
                return False
    return not stack


def test_rule_structure() -> None:
    document = _load(RULES_PATH)
    groups = document["groups"]
    assert groups
    group_names = [group["name"] for group in groups]
    assert len(group_names) == len(set(group_names))
    assert all(name.startswith("stone-") for name in group_names)

    alerts = [rule["alert"] for rule in _rules(document)]
    assert len(alerts) == len(set(alerts))
    assert _REQUIRED_ALERTS.issubset(alerts)

    for rule in _rules(document):
        assert isinstance(rule["alert"], str) and rule["alert"]
        assert isinstance(rule["expr"], str) and rule["expr"].strip()
        assert _DURATION_RE.match(rule["for"]), rule["alert"]
        labels = rule["labels"]
        assert labels["severity"] in _SEVERITIES, rule["alert"]
        assert labels["component"] in _COMPONENTS, rule["alert"]
        annotations = rule["annotations"]
        for key in ("summary", "description"):
            assert isinstance(annotations.get(key), str) and annotations[key].strip(), (
                rule["alert"],
                key,
            )
        assert all(isinstance(value, str) for value in annotations.values())


def test_expressions_reference_existing_metrics() -> None:
    document = _load(RULES_PATH)
    types = _metric_types()
    for rule in _rules(document):
        expression = rule["expr"]
        assert _balanced(expression), rule["alert"]
        for name in _METRIC_RE.findall(expression):
            assert _resolve_metric(name, types) is not None, (rule["alert"], name)


def test_expression_labels_exist_and_values_are_bounded() -> None:
    document = _load(RULES_PATH)
    types = _metric_types()
    for rule in _rules(document):
        for name, selector in _SELECTOR_RE.findall(rule["expr"]):
            resolved = _resolve_metric(name, types)
            assert resolved is not None, (rule["alert"], name)
            base = resolved[0]
            allowed_labels = _collector_labels(name, base, types) | _EXTRA_LABELS
            for label, operator, value in _LABEL_VALUE_RE.findall(selector):
                assert label in allowed_labels, (rule["alert"], name, label)
                expected = _ENUM_VALUES.get(base, {}).get(label)
                if expected is None:
                    continue
                tokens = _enum_tokens(value)
                if operator in ("=", "!="):
                    tokens = [value]
                assert tokens, (rule["alert"], name, label)
                for token in tokens:
                    assert token in expected, (rule["alert"], name, label, token)


def test_rate_and_increase_use_counters() -> None:
    document = _load(RULES_PATH)
    types = _metric_types()
    for rule in _rules(document):
        expression = rule["expr"]
        for function in _FUNCTION_RE.findall(expression):
            assert function in _FUNCTIONS, (rule["alert"], function)
        if "histogram_quantile(" in expression:
            assert "_bucket" in expression, rule["alert"]
        for name in _RATE_RE.findall(expression):
            resolved = _resolve_metric(name, types)
            assert resolved is not None, (rule["alert"], name)
            assert resolved[1] in {"counter", "histogram"}, (rule["alert"], name)


def test_scrape_example_is_consistent() -> None:
    config = _load(CONFIG_PATH)
    assert "remote_write" not in config

    alerting = config["alerting"]["alertmanagers"]
    alertmanagers = [
        target for static in alerting[0]["static_configs"] for target in static["targets"]
    ]
    assert alertmanagers == ["127.0.0.1:9573"]

    rule_files = config["rule_files"]
    assert rule_files
    for entry in rule_files:
        assert (PROMETHEUS_DIR / entry).resolve().exists(), entry

    jobs = {scrape["job_name"]: scrape for scrape in config["scrape_configs"]}
    job = jobs["stone-agent"]
    assert job["metrics_path"] == "/metrics"
    assert job.get("honor_labels") is not True
    targets = [target for static in job["static_configs"] for target in static["targets"]]
    assert targets
    assert all(target.endswith(":9560") for target in targets)

    document = _load(RULES_PATH)
    referenced_jobs = {
        job_name for rule in _rules(document) for job_name in _UP_JOB_RE.findall(rule["expr"])
    }
    assert referenced_jobs == {"stone-agent"}


def test_alertmanager_example_routes_to_webhook() -> None:
    config = _load(ALERTMANAGER_PATH)
    receivers = {receiver["name"]: receiver for receiver in config["receivers"]}
    route_receiver = config["route"]["receiver"]
    assert route_receiver in receivers

    hooks = receivers[route_receiver]["webhook_configs"]
    assert hooks
    assert hooks[0]["url"].startswith("http://")
    assert hooks[0]["send_resolved"] is True

    critical_routes = [
        route for route in config["route"].get("routes", []) if route.get("matchers")
    ]
    assert critical_routes
    assert any(
        any("severity" in match and "critical" in match for match in route["matchers"])
        for route in critical_routes
    )
    inhibited = config["inhibit_rules"]
    assert inhibited
    assert inhibited[0]["source_matchers"][0] == 'alertname = "StoneWorkerDown"'
    assert inhibited[0]["equal"] == ["instance"]
