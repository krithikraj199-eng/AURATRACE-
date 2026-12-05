"""Safe CLI entry point for initializing the MySQL 8.4 `auratrace` schema."""

from app import create_app
from app.db import init_database_schema


def main() -> int:
    app = create_app()
    with app.app_context():
        tables = init_database_schema()
    print(f"Schema initialized safely on auratrace ({len(tables)} tables):")
    for table in tables:
        print(f"  - {table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
