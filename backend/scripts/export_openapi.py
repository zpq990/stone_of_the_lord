"""Export the OpenAPI schema to contracts/openapi.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.main import create_app

CONTRACT_PATH = Path(__file__).resolve().parents[1] / "contracts" / "openapi.json"


def build_openapi() -> dict[str, Any]:
    app = create_app(get_settings())
    return app.openapi()


def main() -> None:
    schema = build_openapi()
    CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTRACT_PATH.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(CONTRACT_PATH)


if __name__ == "__main__":
    main()
