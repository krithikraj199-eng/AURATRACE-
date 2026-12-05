"""Finished Ayurvedic product, multi-batch ingredient, and QR metadata access."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.db import db_transaction, execute_statement, fetch_all, fetch_one


def create_product(
    product_code: str,
    product_name: str,
    formulation_type: str,
    manufacturer_id: int,
    batch_size: Decimal | float | str,
    manufacture_date: date,
    expiry_date: date,
    batch_unit: str = "units",
    product_status: str = "manufactured",
    formulation_notes: str | None = None,
    record_hash: str | None = None,
) -> int:
    """Create a manufactured Ayurvedic product batch."""
    query = """
        INSERT INTO products (
            product_code, product_name, formulation_type, manufacturer_id,
            batch_size, batch_unit, manufacture_date, expiry_date,
            product_status, formulation_notes, record_hash
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (
            product_code.strip(),
            product_name.strip(),
            formulation_type.strip(),
            manufacturer_id,
            Decimal(str(batch_size)),
            batch_unit,
            manufacture_date,
            expiry_date,
            product_status,
            formulation_notes,
            record_hash,
        ),
    )


def add_product_ingredient(
    product_id: int,
    batch_id: int,
    quantity_used: Decimal | float | str,
    unit: str = "kg",
    percentage_share: Decimal | float | str | None = None,
) -> int:
    """Link a source herb batch to a product and deduct remaining batch stock atomically."""
    qty = Decimal(str(quantity_used))
    if qty <= 0:
        raise ValueError("quantity_used must be greater than zero.")
    share = Decimal(str(percentage_share)) if percentage_share is not None else None

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT remaining_quantity FROM herb_batches WHERE batch_id = %s FOR UPDATE",
            (batch_id,),
        )
        batch = cursor.fetchone()
        if not batch:
            raise ValueError(f"Herb batch {batch_id} not found.")
        if batch["remaining_quantity"] < qty:
            raise ValueError("Insufficient remaining herb batch quantity.")

        cursor.execute(
            """
            INSERT INTO product_ingredients (product_id, batch_id, quantity_used, unit, percentage_share)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (product_id, batch_id, qty, unit, share),
        )
        ingredient_id = cursor.lastrowid
        new_remaining = batch["remaining_quantity"] - qty
        cursor.execute(
            "UPDATE herb_batches SET remaining_quantity = %s WHERE batch_id = %s",
            (new_remaining, batch_id),
        )
        return ingredient_id


def get_product_with_ingredients(product_id: int) -> dict | None:
    """Return a product dict along with all linked source herb batches."""
    product = fetch_one("SELECT * FROM products WHERE product_id = %s", (product_id,))
    if not product:
        return None
    ingredients = fetch_all(
        """
        SELECT pi.*, hb.batch_code, h.herb_name, h.botanical_name
        FROM product_ingredients pi
        JOIN herb_batches hb ON hb.batch_id = pi.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE pi.product_id = %s
        ORDER BY pi.ingredient_id
        """,
        (product_id,),
    )
    product["ingredients"] = ingredients
    return product


def register_qr_code(
    product_id: int,
    qr_token: str,
    verification_url: str,
    qr_image_path: str,
) -> int:
    """Register a generated QR verification token for a finished product."""
    query = """
        INSERT INTO qr_codes (product_id, qr_token, verification_url, qr_image_path)
        VALUES (%s, %s, %s, %s)
    """
    return execute_statement(query, (product_id, qr_token.strip(), verification_url.strip(), qr_image_path.strip()))
