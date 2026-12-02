"""`stone sales` commands."""

from __future__ import annotations

from typing import Any

import typer

from stone_cli.commands.common import client_from_config, handle_errors
from stone_cli.output import print_json, print_table

sales_app = typer.Typer(help="Sales: customer cards, visit plans and visit records.")
cards_app = typer.Typer(help="Customer cards.")
visits_app = typer.Typer(help="Visit plans.")
records_app = typer.Typer(help="Visit records.")
sales_app.add_typer(cards_app, name="cards")
sales_app.add_typer(visits_app, name="visits")
sales_app.add_typer(records_app, name="records")


def _clean(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def _render_card(card: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print_json(card)
        return
    print_table(
        "Customer card",
        ["ID", "Name", "Company", "Phone", "Version"],
        [
            [
                str(card.get("id")),
                str(card.get("name")),
                str(card.get("company") or ""),
                str(card.get("phone") or ""),
                str(card.get("version")),
            ]
        ],
    )


def _render_visit(visit: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print_json(visit)
        return
    print_table(
        "Visit plan",
        ["ID", "Customer", "Planned at", "Status", "Version"],
        [
            [
                str(visit.get("id")),
                str(visit.get("customerId")),
                str(visit.get("plannedAt")),
                str(visit.get("status")),
                str(visit.get("version")),
            ]
        ],
    )


# ---------- cards ----------


@cards_app.command("create")
def cards_create(
    name: str = typer.Option(..., "--name"),
    company: str | None = typer.Option(None, "--company"),
    title: str | None = typer.Option(None, "--title"),
    phone: str | None = typer.Option(None, "--phone"),
    wechat: str | None = typer.Option(None, "--wechat"),
    email: str | None = typer.Option(None, "--email"),
    address: str | None = typer.Option(None, "--address"),
    tags: str | None = typer.Option(None, "--tags", help="Comma separated"),
    remark: str | None = typer.Option(None, "--remark"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload = _clean(
            {
                "name": name,
                "company": company,
                "title": title,
                "phone": phone,
                "wechat": wechat,
                "email": email,
                "address": address,
                "remark": remark,
            }
        )
        if tags:
            payload["tags"] = [tag.strip() for tag in tags.split(",") if tag.strip()]
        with client_from_config() as client:
            card = client.create_card(payload)
        _render_card(card, as_json)


@cards_app.command("list")
def cards_list(
    limit: int = typer.Option(20, "--limit", min=1, max=100),
    cursor: str | None = typer.Option(None, "--cursor"),
    q: str | None = typer.Option(None, "--q"),
    tag: str | None = typer.Option(None, "--tag"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        params = _clean({"limit": limit, "cursor": cursor, "q": q, "tag": tag})
        with client_from_config() as client:
            page = client.list_cards(params)
        if as_json:
            print_json(page)
            return
        rows = [
            [
                str(card.get("id")),
                str(card.get("name")),
                str(card.get("company") or ""),
                str(card.get("phone") or ""),
                str(card.get("version")),
            ]
            for card in page.get("items", [])
        ]
        print_table("Customer cards", ["ID", "Name", "Company", "Phone", "Version"], rows)
        if page.get("nextCursor"):
            typer.echo(f"nextCursor={page['nextCursor']}")


@cards_app.command("get")
def cards_get(
    card_id: str = typer.Argument(...),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        with client_from_config() as client:
            card = client.get_card(card_id)
        _render_card(card, as_json)


@cards_app.command("update")
def cards_update(
    card_id: str = typer.Argument(...),
    version: int = typer.Option(..., "--version"),
    name: str | None = typer.Option(None, "--name"),
    company: str | None = typer.Option(None, "--company"),
    title: str | None = typer.Option(None, "--title"),
    phone: str | None = typer.Option(None, "--phone"),
    wechat: str | None = typer.Option(None, "--wechat"),
    email: str | None = typer.Option(None, "--email"),
    address: str | None = typer.Option(None, "--address"),
    remark: str | None = typer.Option(None, "--remark"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload = _clean(
            {
                "version": version,
                "name": name,
                "company": company,
                "title": title,
                "phone": phone,
                "wechat": wechat,
                "email": email,
                "address": address,
                "remark": remark,
            }
        )
        with client_from_config() as client:
            card = client.update_card(card_id, payload)
        _render_card(card, as_json)


# ---------- visits ----------


@visits_app.command("create")
def visits_create(
    customer_id: str = typer.Option(..., "--customer-id"),
    planned_at: str = typer.Option(..., "--planned-at", help="ISO8601 datetime"),
    location: str | None = typer.Option(None, "--location"),
    purpose: str | None = typer.Option(None, "--purpose"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload = _clean(
            {
                "customerId": customer_id,
                "plannedAt": planned_at,
                "location": location,
                "purpose": purpose,
            }
        )
        with client_from_config() as client:
            visit = client.create_visit(payload)
        _render_visit(visit, as_json)


@visits_app.command("list")
def visits_list(
    customer_id: str | None = typer.Option(None, "--customer-id"),
    status: str | None = typer.Option(None, "--status"),
    limit: int = typer.Option(20, "--limit", min=1, max=100),
    cursor: str | None = typer.Option(None, "--cursor"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        params = _clean(
            {
                "customerId": customer_id,
                "status": status,
                "limit": limit,
                "cursor": cursor,
            }
        )
        with client_from_config() as client:
            page = client.list_visits(params)
        if as_json:
            print_json(page)
            return
        rows = [
            [
                str(visit.get("id")),
                str(visit.get("customerId")),
                str(visit.get("plannedAt")),
                str(visit.get("status")),
                str(visit.get("version")),
            ]
            for visit in page.get("items", [])
        ]
        print_table("Visit plans", ["ID", "Customer", "Planned at", "Status", "Version"], rows)
        if page.get("nextCursor"):
            typer.echo(f"nextCursor={page['nextCursor']}")


# ---------- records ----------


@records_app.command("create")
def records_create(
    customer_id: str = typer.Option(..., "--customer-id"),
    content: str = typer.Option(..., "--content"),
    plan_id: str | None = typer.Option(None, "--plan-id"),
    result: str | None = typer.Option(None, "--result"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        payload = _clean(
            {
                "customerId": customer_id,
                "planId": plan_id,
                "content": content,
                "result": result,
            }
        )
        with client_from_config() as client:
            record = client.create_record(payload)
        if as_json:
            print_json(record)
            return
        print_table(
            "Visit record",
            ["ID", "Customer", "Result"],
            [
                [
                    str(record.get("id")),
                    str(record.get("customerId")),
                    str(record.get("result") or ""),
                ]
            ],
        )


@records_app.command("list")
def records_list(
    customer_id: str | None = typer.Option(None, "--customer-id"),
    limit: int = typer.Option(20, "--limit", min=1, max=100),
    cursor: str | None = typer.Option(None, "--cursor"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    with handle_errors():
        params = _clean({"customerId": customer_id, "limit": limit, "cursor": cursor})
        with client_from_config() as client:
            page = client.list_records(params)
        if as_json:
            print_json(page)
            return
        rows = [
            [
                str(record.get("id")),
                str(record.get("customerId")),
                str(record.get("content"))[:40],
            ]
            for record in page.get("items", [])
        ]
        print_table("Visit records", ["ID", "Customer", "Content"], rows)
        if page.get("nextCursor"):
            typer.echo(f"nextCursor={page['nextCursor']}")
