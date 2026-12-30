#!/usr/bin/env python3
"""Zero-dependency entry point.

    python3 run.py                 # http://127.0.0.1:8000, offline mock AI
    DEEPSEEK_API_KEY=... python3 run.py   # real DeepSeek replies (env only)
"""

import argparse
import os

from app.seed import seed_demo
from app.server import serve
from app.service import SupportService


def main():
    parser = argparse.ArgumentParser(description="AI Support Workbench (personal project)")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--db", default=os.environ.get("SUPPORT_DB_PATH", "support.db"),
                        help="SQLite file path (use :memory: for ephemeral demo)")
    args = parser.parse_args()

    service = SupportService(args.db)  # AI client chosen from environment
    if seed_demo(service):
        print("Seeded fictional demo data (2 tenants).")
    serve(service, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
