"""Explicitly link one Logto subject to an existing Twiggy user.

Run only from a trusted operator shell after verifying both identifiers in
their respective systems. This command never resolves accounts by email.
"""
from __future__ import annotations

import argparse

from app.database.session import session_scope
from app.mcp.oauth import MCPAuthenticationError, link_logto_subject


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, help="Existing Twiggy user UUID")
    parser.add_argument("--subject", required=True, help="Exact Logto JWT sub claim")
    args = parser.parse_args()
    if not args.subject.strip() or len(args.subject) > 255:
        parser.error("--subject must be a non-empty Logto subject of at most 255 characters")

    print("This writes one external identity link to the database selected by DATABASE_URL.")
    print(f"Twiggy user id: {args.user_id}")
    print(f"Logto subject:  {args.subject}")
    if input("Type LINK to confirm this exact mapping: ") != "LINK":
        print("No mapping was written.")
        return 1

    try:
        with session_scope() as db:
            identity = link_logto_subject(db, args.user_id, args.subject)
            db.commit()
            print(f"Linked issuer {identity.issuer} to Twiggy user {identity.user_id}.")
    except MCPAuthenticationError as exc:
        print(f"{exc.code}: {exc.message}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
