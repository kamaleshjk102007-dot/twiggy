"""Create (or update) an admin-capable user account for local operations.

Usage:
    python scripts/create_admin.py --email admin@example.com --password "StrongPass123" --name "Admin"

The users table has no separate role column in this phase; "admin" here means a
normal user created from the CLI with a verified email that operators can use
for catalog checks. The password is hashed with bcrypt and never printed.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.exceptions import AppError  # noqa: E402
from app.database.session import session_scope  # noqa: E402
from app.services import auth_service  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a Twiggy account from the command line.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--name", default="Twiggy Admin")
    parser.add_argument("--city", default="Bengaluru")
    args = parser.parse_args()

    with session_scope() as db:
        try:
            result = auth_service.signup(
                db,
                {
                    "email": args.email,
                    "password": args.password,
                    "fullName": args.name,
                    "city": args.city,
                },
            )
        except AppError as exc:
            if exc.code == "EMAIL_TAKEN":
                print(f"Account already exists for {args.email}.")
                return 0
            print(f"Could not create account: {exc.message}")
            return 1
    print(f"Created account {args.email} (user id {result['user'].id}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
