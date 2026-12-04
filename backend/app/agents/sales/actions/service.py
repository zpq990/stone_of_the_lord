"""Sales action planning and confirmed execution."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

from app.agents.sales.actions.pending import PendingActionStore
from app.agents.sales.actions.planner import (
    PlannedAction,
    SalesActionPlanner,
    resolve_timezone,
)
from app.agents.sales.actions.schemas import (
    SalesActionCandidate,
    SalesActionClientContext,
    SalesActionConfirmResponse,
    SalesActionPlanRequest,
    SalesActionPlanResponse,
    SalesActionPreviewItem,
)
from app.agents.sales.schemas import (
    CustomerCardCreate,
    CustomerCardOut,
    VisitPlanCreate,
    VisitPlanOut,
    VisitRecordCreate,
    VisitRecordOut,
)
from app.agents.sales.service import SalesAgentService
from app.common.errors import Conflict, NotFound, ValidationError
from app.common.pagination import PageParams
from app.common.principal import Principal
from app.data_layer.registry import FilterSet

ACTION_LABELS = {
    "create_card": "创建客户名片",
    "create_visit": "创建拜访计划",
    "create_record": "记录拜访",
    "query_cards": "查询客户",
}

_FIELD_ALIASES = {
    "plannedAt": "planned_at",
    "visitedAt": "visited_at",
    "planId": "plan_id",
    "nextActions": "next_actions",
    "customerName": "customer_name",
    "customerId": "customer_id",
}
_CARD_FIELDS = {
    "name",
    "company",
    "title",
    "phone",
    "wechat",
    "email",
    "address",
    "tags",
    "remark",
}
_VISIT_FIELDS = {"planned_at", "location", "purpose"}
_RECORD_FIELDS = {"visited_at", "content", "result", "plan_id"}
_FIELD_LABELS = {
    "name": "客户姓名",
    "planned_at": "拜访时间",
    "content": "拜访内容",
    "customer": "客户",
}


def _normalize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, value in fields.items():
        if value is None:
            continue
        normalized[_FIELD_ALIASES.get(key, key)] = value
    return normalized


def _format_datetime(value: Any, time_zone: tzinfo) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=time_zone)
    return parsed.astimezone(time_zone).strftime("%Y-%m-%d %H:%M")


def _customer_label(card: dict[str, Any]) -> str:
    company = card.get("company")
    return f"{card['name']}（{company}）" if company else str(card["name"])


def _questions_from_validation(exc: PydanticValidationError) -> list[str]:
    questions: list[str] = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ())]
        key = location[-1] if location else ""
        label = _FIELD_LABELS.get(key, key or "相关信息")
        questions.append(f"请补充或确认{label}")
    return list(dict.fromkeys(questions))


class SalesActionService:
    def __init__(
        self,
        *,
        planner: SalesActionPlanner,
        pending: PendingActionStore,
        sales: SalesAgentService,
    ) -> None:
        self._planner = planner
        self._pending = pending
        self._sales = sales

    @property
    def planner(self) -> SalesActionPlanner:
        return self._planner

    async def plan(
        self, principal: Principal, request: SalesActionPlanRequest
    ) -> SalesActionPlanResponse:
        context = request.client_context or SalesActionClientContext()
        planned = await self._planner.plan(request.input, context.time_zone)

        if planned.action == "unsupported":
            return self._clarify(
                "首版只支持查询客户，以及创建客户名片、拜访计划和拜访记录。"
            )
        if planned.confidence < self._planner.confidence_threshold:
            return self._clarify(
                "我不太确定要执行什么操作，请补充客户、时间或具体内容后重试。"
            )
        if planned.action == "query_cards":
            return await self._query_cards(principal, planned)

        customer: dict[str, Any] | None = None
        if planned.action in {"create_visit", "create_record"}:
            resolution = await self._resolve_customer(principal, planned, context)
            if isinstance(resolution, SalesActionPlanResponse):
                return resolution
            customer = resolution

        validation = self._build_fields(planned.action, planned.fields, customer)
        if isinstance(validation, SalesActionPlanResponse):
            return validation
        fields = validation

        time_zone = resolve_timezone(context.time_zone)
        preview, summary = self._preview(
            planned.action, fields, customer, time_zone
        )
        pending_id, expires_at = await self._pending.create(
            principal.user_id,
            {
                "action": planned.action,
                "customerId": str(customer["id"]) if customer else None,
                "fields": fields,
            },
        )
        return SalesActionPlanResponse(
            status="needs_confirmation",
            action=planned.action,
            action_label=ACTION_LABELS[planned.action],
            summary=summary,
            pending_action_id=pending_id,
            expires_at=expires_at,
            preview=preview,
        )

    async def confirm(
        self,
        principal: Principal,
        action_id: UUID,
        trace_id: str | None,
    ) -> SalesActionConfirmResponse:
        payload = await self._pending.consume(principal.user_id, action_id)
        if payload is None:
            raise Conflict(
                "待确认操作已过期或已执行，请重新发起",
                code="action_expired",
            )

        action = str(payload.get("action") or "")
        fields = payload.get("fields")
        if not isinstance(fields, dict):
            raise Conflict("待确认操作数据无效，请重新发起", code="action_expired")

        if action == "create_card":
            try:
                card = CustomerCardCreate.model_validate(fields)
            except PydanticValidationError as exc:
                raise ValidationError(
                    "待确认数据无效，请重新发起",
                    details={"questions": _questions_from_validation(exc)},
                    code="action_expired",
                ) from exc
            data = card.model_dump(exclude_none=True)
            data["source"] = "manual"
            created = await self._sales.create_card(principal, data, trace_id)
            entity = CustomerCardOut.model_validate(created).model_dump(
                by_alias=True, mode="json"
            )
            entity_id = entity["id"]
            return SalesActionConfirmResponse(
                action=action,
                message="客户名片已创建",
                entity=entity,
                links={
                    "entityUrl": f"/sales/cards/{entity_id}",
                    "customerUrl": f"/sales/cards/{entity_id}",
                },
            )

        customer_id = payload.get("customerId")
        if not customer_id:
            raise Conflict("待确认操作缺少客户，请重新发起", code="action_expired")
        customer_uuid = UUID(str(customer_id))
        await self._sales.get_card(principal, customer_uuid)

        if action == "create_visit":
            try:
                visit = VisitPlanCreate.model_validate(
                    {**fields, "customer_id": str(customer_uuid)}
                )
            except PydanticValidationError as exc:
                raise ValidationError(
                    "待确认数据无效，请重新发起",
                    details={"questions": _questions_from_validation(exc)},
                    code="action_expired",
                ) from exc
            created = await self._sales.create_visit(
                principal, visit.model_dump(exclude_none=True), trace_id
            )
            entity = VisitPlanOut.model_validate(created).model_dump(
                by_alias=True, mode="json"
            )
            entity_id = entity["id"]
            return SalesActionConfirmResponse(
                action=action,
                message="拜访计划已创建",
                entity=entity,
                links={
                    "entityUrl": f"/sales/visits/{entity_id}",
                    "customerUrl": f"/sales/cards/{customer_uuid}",
                },
            )

        if action == "create_record":
            try:
                record = VisitRecordCreate.model_validate(
                    {**fields, "customer_id": str(customer_uuid)}
                )
            except PydanticValidationError as exc:
                raise ValidationError(
                    "待确认数据无效，请重新发起",
                    details={"questions": _questions_from_validation(exc)},
                    code="action_expired",
                ) from exc
            created = await self._sales.create_record(
                principal, record.model_dump(exclude_none=True), trace_id
            )
            entity = VisitRecordOut.model_validate(created).model_dump(
                by_alias=True, mode="json"
            )
            return SalesActionConfirmResponse(
                action=action,
                message="拜访记录已创建",
                entity=entity,
                links={
                    "entityUrl": "/sales/records",
                    "customerUrl": f"/sales/cards/{customer_uuid}",
                },
            )

        raise Conflict("待确认操作已失效，请重新发起", code="action_expired")

    async def cancel(self, principal: Principal, action_id: UUID) -> None:
        await self._pending.delete(principal.user_id, action_id)

    async def _query_cards(
        self, principal: Principal, planned: PlannedAction
    ) -> SalesActionPlanResponse:
        fields = _normalize_fields(planned.fields)
        query = fields.get("q") or fields.get("query") or fields.get("keyword")
        page = await self._sales.list_cards(
            principal,
            PageParams(limit=10),
            FilterSet(q=str(query).strip() if query else None),
        )
        items = [CustomerCardOut.model_validate(item) for item in page.items]
        message = (
            f"找到 {len(items)} 位匹配「{query}」的客户"
            if query
            else f"最近的 {len(items)} 位客户"
        )
        return SalesActionPlanResponse(
            status="completed",
            action="query_cards",
            action_label=ACTION_LABELS["query_cards"],
            message=message,
            items=items,
            links={"cards": "/sales/cards"},
        )

    async def _resolve_customer(
        self,
        principal: Principal,
        planned: PlannedAction,
        context: SalesActionClientContext,
    ) -> dict[str, Any] | SalesActionPlanResponse:
        if context.customer_id is not None:
            try:
                return await self._sales.get_card(principal, context.customer_id)
            except NotFound:
                return self._clarify("未找到所选客户，请重新选择。")

        if planned.customer_id is not None:
            try:
                return await self._sales.get_card(principal, planned.customer_id)
            except NotFound:
                pass

        if planned.customer_name:
            name = planned.customer_name.strip()
            page = await self._sales.list_cards(
                principal, PageParams(limit=10), FilterSet(q=name)
            )
            items = list(page.items)
            exact = [
                item
                for item in items
                if str(item.get("name") or "").strip().lower() == name.lower()
            ]
            if len(exact) == 1:
                return exact[0]
            if len(items) == 1:
                return items[0]
            if items:
                candidates = [
                    SalesActionCandidate(
                        id=item["id"],
                        name=item["name"],
                        company=item.get("company"),
                        title=item.get("title"),
                    )
                    for item in items[:5]
                ]
                return SalesActionPlanResponse(
                    status="needs_clarification",
                    action=planned.action,
                    action_label=ACTION_LABELS.get(planned.action),
                    message=f"找到 {len(items)} 位叫「{name}」的客户，请选择一位。",
                    candidates=candidates,
                )
            return self._clarify(
                f"未找到客户「{name}」，请先创建名片，或确认姓名后重试。"
            )

        return self._clarify("请告诉我客户姓名。")

    def _build_fields(
        self,
        action: str,
        fields: dict[str, Any],
        customer: dict[str, Any] | None,
    ) -> dict[str, Any] | SalesActionPlanResponse:
        normalized = _normalize_fields(fields)
        try:
            if action == "create_card":
                data = {
                    key: value
                    for key, value in normalized.items()
                    if key in _CARD_FIELDS
                }
                data["source"] = "manual"
                return CustomerCardCreate.model_validate(data).model_dump(
                    exclude_none=True, mode="json"
                )
            if customer is None:
                return self._clarify("请告诉我客户姓名。")
            base = {**normalized, "customer_id": str(customer["id"])}
            if action == "create_visit":
                data = {
                    key: value
                    for key, value in base.items()
                    if key in _VISIT_FIELDS or key == "customer_id"
                }
                return VisitPlanCreate.model_validate(data).model_dump(
                    exclude_none=True, mode="json"
                )
            if action == "create_record":
                data = {
                    key: value
                    for key, value in base.items()
                    if key in _RECORD_FIELDS or key == "customer_id"
                }
                return VisitRecordCreate.model_validate(data).model_dump(
                    exclude_none=True, mode="json"
                )
        except PydanticValidationError as exc:
            return self._clarify(
                "还缺一些信息，请补充后重试。",
                questions=_questions_from_validation(exc),
            )
        return self._clarify("暂不支持该操作。")

    def _preview(
        self,
        action: str,
        fields: dict[str, Any],
        customer: dict[str, Any] | None,
        time_zone: tzinfo,
    ) -> tuple[list[SalesActionPreviewItem], str]:
        preview: list[SalesActionPreviewItem] = []
        if action == "create_card":
            preview.append(
                SalesActionPreviewItem(label="客户姓名", value=str(fields["name"]))
            )
            for key, label in (
                ("company", "公司"),
                ("title", "职位"),
                ("phone", "电话"),
                ("wechat", "微信"),
                ("email", "邮箱"),
                ("address", "地址"),
            ):
                if fields.get(key):
                    preview.append(
                        SalesActionPreviewItem(label=label, value=str(fields[key]))
                    )
            if fields.get("tags"):
                preview.append(
                    SalesActionPreviewItem(
                        label="标签", value="、".join(map(str, fields["tags"]))
                    )
                )
            if fields.get("remark"):
                preview.append(
                    SalesActionPreviewItem(label="备注", value=str(fields["remark"]))
                )
            company = fields.get("company")
            summary = (
                f"创建客户名片：{fields['name']}（{company}）"
                if company
                else f"创建客户名片：{fields['name']}"
            )
            return preview, summary

        assert customer is not None
        customer_label = _customer_label(customer)
        preview.append(SalesActionPreviewItem(label="客户", value=customer_label))
        if action == "create_visit":
            planned_at = _format_datetime(fields["planned_at"], time_zone)
            preview.append(
                SalesActionPreviewItem(label="拜访时间", value=planned_at)
            )
            if fields.get("location"):
                preview.append(
                    SalesActionPreviewItem(
                        label="地点", value=str(fields["location"])
                    )
                )
            if fields.get("purpose"):
                preview.append(
                    SalesActionPreviewItem(
                        label="目的", value=str(fields["purpose"])
                    )
                )
            return preview, f"为 {customer_label} 创建拜访计划：{planned_at}"

        visited_at = (
            _format_datetime(fields["visited_at"], time_zone)
            if fields.get("visited_at")
            else "现在"
        )
        preview.append(SalesActionPreviewItem(label="拜访时间", value=visited_at))
        preview.append(
            SalesActionPreviewItem(label="内容", value=str(fields["content"]))
        )
        if fields.get("result"):
            preview.append(
                SalesActionPreviewItem(label="结果", value=str(fields["result"]))
            )
        return preview, f"为 {customer_label} 记录一次拜访"

    @staticmethod
    def _clarify(
        message: str,
        *,
        questions: list[str] | None = None,
    ) -> SalesActionPlanResponse:
        return SalesActionPlanResponse(
            status="needs_clarification",
            message=message,
            questions=questions or [],
        )
