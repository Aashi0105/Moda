"""Shop inventory tool module for Moda Multi-Agent Stylist (Phase 2).

Queries the SQLite database ('wardrobe.db') to fetch available shop inventory products,
filtering by category, subcategory, color, formality, season, temperature range, and stock availability.
"""

import sqlite3
import os
import json
from typing import List, Dict, Any, Optional, Union

DB_PATH = os.environ.get("MODA_DB_PATH") or os.path.join(os.path.dirname(__file__), "..", "wardrobe.db")


def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Opens a SQLite connection configured with WAL mode and busy timeout."""
    conn = sqlite3.connect(db_path or DB_PATH, timeout=15.0)
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def ensure_wardrobe_schema(conn: sqlite3.Connection) -> None:
    """Ensures soft-archive and review columns exist on existing wardrobe tables."""
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(wardrobe)")
    cols = {row[1] for row in cursor.fetchall()}
    altered = False
    if "is_archived" not in cols:
        cursor.execute("ALTER TABLE wardrobe ADD COLUMN is_archived INTEGER NOT NULL DEFAULT 0")
        altered = True
    if "needs_review" not in cols:
        cursor.execute("ALTER TABLE wardrobe ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0")
        altered = True
    if altered:
        conn.commit()


def _deserialize_item(row_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to deserialize JSON fields (available_sizes, season) into native Python types."""
    item = dict(row_dict)

    # Deserialize available_sizes
    raw_sizes = item.get("available_sizes")
    if isinstance(raw_sizes, str):
        try:
            item["available_sizes"] = json.loads(raw_sizes)
        except Exception:
            item["available_sizes"] = [s.strip() for s in raw_sizes.split(",") if s.strip()]

    # Deserialize season
    raw_season = item.get("season")
    if isinstance(raw_season, str) and (raw_season.startswith("[") or raw_season.startswith("{")):
        try:
            item["season"] = json.loads(raw_season)
        except Exception:
            pass

    return item


def get_wardrobe_items(
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    color: Optional[str] = None,
    formality: Optional[str] = None,
    season: Optional[str] = None,
    max_temp_c: Optional[float] = None,
    in_stock_only: bool = True,
    include_archived: bool = False
) -> List[Dict[str, Any]]:
    """Queries the SQLite shop inventory database for available clothing products with optional filters."""
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"Database file '{DB_PATH}' not found. Please run 'python setup_db.py'.")

    conn = get_db_connection(DB_PATH)
    ensure_wardrobe_schema(conn)
    conn.row_factory = sqlite3.Row  # Enables column access by name
    cursor = conn.cursor()

    query = """
        SELECT id, product_id, name, image, category, subcategory, color, pattern,
               formality, season, price, available_sizes, stock_quantity,
               temp_min_c, temp_max_c,
               COALESCE(is_archived, 0) AS is_archived,
               COALESCE(needs_review, 0) AS needs_review
        FROM wardrobe
        WHERE 1=1
    """
    params: List[Any] = []

    if not include_archived:
        query += " AND COALESCE(is_archived, 0) = 0"

    # Filter stock availability: stock_quantity > 0 for active shop recommendations
    if in_stock_only:
        query += " AND stock_quantity > 0"

    # Category filter (supports singular & plural variations e.g. 'tops' -> 'top')
    if category and category.strip():
        cat_clean = category.strip().lower()
        if cat_clean.endswith("s") and cat_clean not in ("shoes", "dress"):
            cat_clean = cat_clean[:-1]
        query += " AND (LOWER(category) = ? OR LOWER(category) LIKE ?)"
        params.extend([cat_clean, f"%{cat_clean}%"])

    # Subcategory filter
    if subcategory and subcategory.strip():
        sub_clean = subcategory.strip().lower()
        query += " AND (LOWER(subcategory) = ? OR LOWER(subcategory) LIKE ?)"
        params.extend([sub_clean, f"%{sub_clean}%"])

    # Color filter
    if color and color.strip():
        col_clean = f"%{color.strip().lower()}%"
        query += " AND LOWER(color) LIKE ?"
        params.append(col_clean)

    # Formality filter
    if formality and formality.strip():
        form_clean = formality.strip().lower()
        query += " AND LOWER(formality) = ?"
        params.append(form_clean)

    # Season filter
    if season and season.strip():
        seas_clean = f"%{season.strip().lower()}%"
        query += " AND (LOWER(season) LIKE ? OR LOWER(season) LIKE '%all-season%' OR LOWER(season) LIKE '%all season%')"
        params.append(seas_clean)

    # Weather temperature filter
    if max_temp_c is not None:
        query += " AND temp_min_c <= ? AND temp_max_c >= ?"
        params.extend([max_temp_c, max_temp_c])

    query += " ORDER BY id, category, name"

    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()

    items = [_deserialize_item(dict(row)) for row in rows]
    return items


def get_product_by_id(identifier: Union[int, str]) -> Optional[Dict[str, Any]]:
    """Retrieves a single product by numeric id or string product_id (e.g., 'MODA-0001')."""
    if not os.path.exists(DB_PATH):
        return None

    conn = get_db_connection(DB_PATH)
    ensure_wardrobe_schema(conn)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    if isinstance(identifier, int) or (isinstance(identifier, str) and identifier.isdigit()):
        cursor.execute("SELECT * FROM wardrobe WHERE id = ?", (int(identifier),))
    else:
        cursor.execute("SELECT * FROM wardrobe WHERE LOWER(product_id) = LOWER(?)", (str(identifier).strip(),))

    row = cursor.fetchone()
    conn.close()

    if row:
        return _deserialize_item(dict(row))
    return None


def add_wardrobe_item(
    name: str,
    category: str,
    color: str = "custom",
    season: Union[str, List[str]] = "all-season",
    formality: str = "casual",
    temp_min_c: float = 10.0,
    temp_max_c: float = 30.0,
    product_id: Optional[str] = None,
    image: Optional[str] = None,
    subcategory: Optional[str] = None,
    pattern: Optional[str] = "Solid",
    price: float = 0.0,
    available_sizes: Optional[List[str]] = None,
    stock_quantity: int = 1,
    is_archived: int = 0,
    needs_review: int = 0
) -> int:
    """Inserts a new clothing item into SQLite wardrobe.db."""
    conn = get_db_connection(DB_PATH)
    ensure_wardrobe_schema(conn)
    cursor = conn.cursor()

    # Generate default product_id if not supplied
    if not product_id:
        cursor.execute("SELECT MAX(id) FROM wardrobe")
        max_id_row = cursor.fetchone()
        next_num = (max_id_row[0] or 0) + 1
        product_id = f"MODA-{next_num:04d}"

    sizes_str = json.dumps(available_sizes or ["One Size"]) if isinstance(available_sizes, list) else str(available_sizes or "[]")
    season_str = json.dumps(season) if isinstance(season, list) else str(season)

    with conn:
        cursor.execute("""
            INSERT INTO wardrobe (
                product_id, name, image, category, subcategory, color,
                pattern, formality, season, price, available_sizes,
                stock_quantity, temp_min_c, temp_max_c, is_archived, needs_review
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            product_id, name, image or "", category, subcategory or "", color,
            pattern or "Solid", formality, season_str, price, sizes_str,
            stock_quantity, temp_min_c, temp_max_c, int(is_archived), int(needs_review)
        ))
        new_id = cursor.lastrowid
    conn.close()
    print(f"[WardrobeDB] Inserted product '{name}' ({product_id}, id={new_id}, category={category}, stock={stock_quantity})")
    return new_id


def update_wardrobe_item(identifier: Union[int, str], updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Updates fields of an existing product identified by id or product_id."""
    if not os.path.exists(DB_PATH):
        return None

    existing = get_product_by_id(identifier)
    if not existing:
        return None

    allowed_cols = {
        "name", "category", "subcategory", "color", "pattern", "formality",
        "season", "price", "available_sizes", "stock_quantity",
        "temp_min_c", "temp_max_c", "image", "is_archived", "needs_review"
    }
    set_clauses: List[str] = []
    params: List[Any] = []

    for col in allowed_cols:
        if col not in updates:
            continue
        val = updates[col]
        if col == "available_sizes":
            val = json.dumps(val) if isinstance(val, list) else str(val)
        elif col == "season":
            val = json.dumps(val) if isinstance(val, list) else str(val)
        elif col in ("is_archived", "needs_review", "stock_quantity"):
            val = int(val)
        elif col in ("price", "temp_min_c", "temp_max_c"):
            val = float(val)
        set_clauses.append(f"{col} = ?")
        params.append(val)

    if not set_clauses:
        return existing

    params.append(existing["id"])
    conn = get_db_connection(DB_PATH)
    ensure_wardrobe_schema(conn)
    with conn:
        conn.execute(f"UPDATE wardrobe SET {', '.join(set_clauses)} WHERE id = ?", params)
    conn.close()
    return get_product_by_id(existing["id"])


def archive_wardrobe_item(identifier: Union[int, str]) -> Optional[Dict[str, Any]]:
    """Soft-archives an existing product (sets is_archived = 1)."""
    return update_wardrobe_item(identifier, {"is_archived": 1})
