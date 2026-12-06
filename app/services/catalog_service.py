"""Idempotent botanical master catalog service for curated Ayurvedic medicinal herbs."""

from __future__ import annotations

from typing import Any

from app.db import db_transaction, fetch_all, fetch_one

CURATED_HERBS: tuple[dict[str, str], ...] = (
    {
        "herb_name": "Ashwagandha",
        "botanical_name": "Withania somnifera",
        "ayurvedic_part": "Root",
        "description": "Initial catalog selection for Solanaceae adaptogenic root preparations; not an exhaustive clinical list.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Tulsi",
        "botanical_name": "Ocimum tenuiflorum",
        "ayurvedic_part": "Leaves",
        "description": "Initial catalog selection for holy basil foliar harvests; not an exhaustive botanical monograph.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Neem",
        "botanical_name": "Azadirachta indica",
        "ayurvedic_part": "Leaves",
        "description": "Initial catalog selection for neem leaf collection batches.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Turmeric",
        "botanical_name": "Curcuma longa",
        "ayurvedic_part": "Rhizome",
        "description": "Initial catalog selection for dried or fresh turmeric rhizomes.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Amla",
        "botanical_name": "Phyllanthus emblica",
        "ayurvedic_part": "Fruit",
        "description": "Initial catalog selection for Indian gooseberry fruit harvests.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Brahmi",
        "botanical_name": "Bacopa monnieri",
        "ayurvedic_part": "Whole plant",
        "description": "Initial catalog selection for Bacopa monnieri whole-plant harvests.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Giloy",
        "botanical_name": "Tinospora cordifolia",
        "ayurvedic_part": "Stem",
        "description": "Initial catalog selection for Guduchi / Giloy climbing stem harvests.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Shatavari",
        "botanical_name": "Asparagus racemosus",
        "ayurvedic_part": "Root",
        "description": "Initial catalog selection for Shatavari tuberous root harvests.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Mulethi",
        "botanical_name": "Glycyrrhiza glabra",
        "ayurvedic_part": "Root",
        "description": "Initial catalog selection for Yashtimadhu / licorice root harvests.",
        "standard_unit": "kg",
    },
    {
        "herb_name": "Bhringraj",
        "botanical_name": "Eclipta prostrata",
        "ayurvedic_part": "Whole plant",
        "description": "Initial catalog selection for Eclipta prostrata whole-plant harvests.",
        "standard_unit": "kg",
    },
)


def seed_botanical_catalog() -> dict[str, int]:
    """Safely insert missing curated herbs by unique botanical_name without overwriting existing rows."""
    inserted = 0
    existing = 0

    with db_transaction(dictionary=True) as (_, cursor):
        for herb in CURATED_HERBS:
            cursor.execute(
                "SELECT herb_id FROM herbs WHERE botanical_name = %s",
                (herb["botanical_name"],),
            )
            if cursor.fetchone() is not None:
                existing += 1
                continue

            cursor.execute(
                """
                INSERT INTO herbs (
                    herb_name, botanical_name, ayurvedic_part,
                    description, standard_unit, is_active
                )
                VALUES (%s, %s, %s, %s, %s, 1)
                """,
                (
                    herb["herb_name"],
                    herb["botanical_name"],
                    herb["ayurvedic_part"],
                    herb["description"],
                    herb["standard_unit"],
                ),
            )
            inserted += 1

    return {"inserted": inserted, "existing": existing, "total_curated": len(CURATED_HERBS)}


def list_active_catalog_herbs() -> list[dict[str, Any]]:
    """Return active botanical catalog species ordered alphabetically by herb_name."""
    return fetch_all(
        """
        SELECT herb_id, herb_name, botanical_name, ayurvedic_part, description, standard_unit
        FROM herbs
        WHERE is_active = 1
        ORDER BY herb_name ASC, herb_id ASC
        """
    )


def get_active_herb_by_id(herb_id: int) -> dict[str, Any] | None:
    """Return a single active catalog herb by primary key."""
    return fetch_one(
        """
        SELECT herb_id, herb_name, botanical_name, ayurvedic_part, description, standard_unit
        FROM herbs
        WHERE herb_id = %s AND is_active = 1
        """,
        (herb_id,),
    )
