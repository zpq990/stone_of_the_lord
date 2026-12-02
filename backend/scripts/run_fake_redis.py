"""Run a local Redis-compatible TCP server for development (fakeredis).

This is a development convenience for machines without Redis/Memurai/Docker.
Never use it in production.
"""

from __future__ import annotations

import argparse

import fakeredis


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a fakeredis TCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6379)
    args = parser.parse_args()

    server = fakeredis.TcpFakeServer((args.host, args.port), server_type="redis")
    print(f"fakeredis listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
