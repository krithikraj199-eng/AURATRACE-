"""Safe CLI entry point for explicitly authorized MySQL 8.4 schema initialization."""

from __future__ import annotations

import argparse

from app import create_app
from app.db import init_database_schema


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize AURA TRACE MySQL 8.4 schema.")
    parser.add_argument(
        "--target-database",
        required=True,
        help="Explicitly confirm the configured target MySQL database name.",
    )
    parser.add_argument(
        "--allow-primary-local",
        action="store_true",
        help="Explicitly allow targeting local primary 127.0.0.1:3307 auratrace.",
    )
    args = parser.parse_args(argv)

    app = create_app()
    with app.app_context():
        tables = init_database_schema(
            authorize_production_migration=True,
            expected_database=args.target_database.strip(),
            allow_primary_local=bool(args.allow_primary_local),
        )
    print(f"Schema initialized safely on {args.target_database.strip()} ({len(tables)} tables):")
    for table in tables:
        print(f"  - {table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
