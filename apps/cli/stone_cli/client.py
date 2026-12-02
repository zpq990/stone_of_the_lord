"""HTTP client for the Stone Agent API."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import httpx

from stone_cli.config import Config
from stone_cli.errors import CliError
from stone_cli.sse import SSEFrame, iter_sse


class ApiClient:
    def __init__(self, config: Config, timeout: float = 30.0) -> None:
        self._config = config
        self._client = httpx.Client(
            base_url=config.base_url.rstrip("/"),
            timeout=timeout,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ApiClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        if self._config.api_key:
            return {"Authorization": f"Bearer {self._config.api_key}"}
        return {}

    def request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        response = self._client.request(
            method,
            f"/api/v1{path}",
            headers=self._headers(),
            json=json,
            params=params,
        )
        if response.status_code >= 400:
            self._raise(response)
        if response.status_code == 204:
            return None
        return response.json()

    @staticmethod
    def _raise(response: httpx.Response) -> None:
        try:
            body = response.json()
        except ValueError:
            body = {}
        raise CliError(
            body.get("message") or response.text or "Request failed",
            code=body.get("code"),
            status_code=response.status_code,
            trace_id=body.get("trace_id"),
        )

    def me(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/auth/me"))

    def stream(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> Iterator[SSEFrame]:
        timeout = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
        with self._client.stream(
            method,
            f"/api/v1{path}",
            headers=self._headers(),
            json=json,
            timeout=timeout,
        ) as response:
            if response.status_code >= 400:
                response.read()
                self._raise(response)
            yield from iter_sse(response.iter_lines())

    def list_models(self) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], self.request("GET", "/models"))

    def list_research(self, params: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/agents/research", params=params))

    def get_research(self, report_id: str) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", f"/agents/research/{report_id}"))

    def list_copywriting(self, params: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/agents/copywriting", params=params))

    def get_copywriting(self, copy_id: str) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", f"/agents/copywriting/{copy_id}"))

    def list_cards(self, params: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/agents/sales/cards", params=params))

    def create_card(self, payload: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("POST", "/agents/sales/cards", json=payload))

    def get_card(self, card_id: str) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", f"/agents/sales/cards/{card_id}"))

    def update_card(self, card_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return cast(
            dict[str, Any], self.request("PATCH", f"/agents/sales/cards/{card_id}", json=payload)
        )

    def list_visits(self, params: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/agents/sales/visits", params=params))

    def create_visit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("POST", "/agents/sales/visits", json=payload))

    def list_records(self, params: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/agents/sales/records", params=params))

    def create_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("POST", "/agents/sales/records", json=payload))
