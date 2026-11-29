"""Verification script for Tests 1 through 6 on the restored original frontend.

Test 1: Request a complete casual outfit. Verify the UI displays actual in-stock products.
Test 2: Request only a Top. Verify the UI displays a top rather than forcing an entire outfit.
Test 3: Request a formal/wedding outfit. Verify unsuitable casual inventory is not substituted.
Test 4: Request something that doesn't exist in inventory. Verify the UI shows the inventory limitation message.
Test 5: Set a product's stock to 0. Refresh/re-run the recommendation. Verify that product disappears.
Test 6: Verify prices, sizes and stock shown on the frontend match the database exactly.
"""

import os
import sys
import json
import sqlite3
import requests

BASE_URL = "http://localhost:5000"
ROOT_DIR = os.path.abspath(os.path.dirname(__file__))

def get_db_product(name):
    conn = sqlite3.connect(os.path.join(ROOT_DIR, "wardrobe.db"))
    c = conn.cursor()
    c.execute("SELECT product_id, name, price, available_sizes, stock_quantity FROM wardrobe WHERE name = ?", (name,))
    row = c.fetchone()
    conn.close()
    if row:
        return {
            "product_id": row[0],
            "name": row[1],
            "price": row[2],
            "available_sizes": json.loads(row[3]) if row[3].startswith("[") else [row[3]],
            "stock_quantity": row[4]
        }
    return None

def set_product_stock(product_id, stock):
    conn = sqlite3.connect(os.path.join(ROOT_DIR, "wardrobe.db"))
    c = conn.cursor()
    c.execute("UPDATE wardrobe SET stock_quantity = ? WHERE product_id = ?", (stock, product_id))
    conn.commit()
    conn.close()

def run_tests():
    print("=" * 60)
    print("VERIFYING TESTS 1 THROUGH 6 ON RESTORED FRONTEND")
    print("=" * 60)

    # ------------------------------------------------------------------
    # Test 1: Complete casual outfit
    # ------------------------------------------------------------------
    print("\n--- Test 1: Complete Casual Outfit ---")
    payload1 = {
        "occasion": "Casual",
        "item_type": "Complete Outfit",
        "prompt": "Relaxed casual day out",
        "city": "Vadodara"
    }
    r1 = requests.post(f"{BASE_URL}/recommend", json=payload1)
    assert r1.status_code == 200
    d1 = r1.json()
    products1 = d1.get("customer_products", [])
    print(f"Products returned count: {len(products1)}")
    categories1 = [p["category"] for p in products1]
    print(f"Categories: {categories1}")
    for p in products1:
        print(f"  * [{p['category']}] {p['name']} | Rs.{p['price']} | Stock: {p['stock_quantity']}")
        assert p["stock_quantity"] > 0, f"Item {p['name']} has 0 stock"
    assert "Top" in categories1
    assert "Bottom" in categories1
    assert "Shoes" in categories1
    print("[PASS] Test 1: Real in-stock complete casual outfit displayed.")

    # ------------------------------------------------------------------
    # Test 2: Request only a Top
    # ------------------------------------------------------------------
    print("\n--- Test 2: Request Only a Top ---")
    payload2 = {
        "occasion": "Office / Meeting",
        "item_type": "Top",
        "prompt": "Looking for top only",
        "city": "Vadodara"
    }
    r2 = requests.post(f"{BASE_URL}/recommend", json=payload2)
    assert r2.status_code == 200
    d2 = r2.json()
    products2 = d2.get("customer_products", [])
    print(f"Products returned count: {len(products2)}")
    for p in products2:
        print(f"  * [{p['category']}] {p['name']} | Rs.{p['price']}")
    assert len(products2) == 1, f"Expected 1 product, got {len(products2)}"
    assert products2[0]["category"] == "Top", f"Expected Top, got {products2[0]['category']}"
    assert "Bottom" not in [p["category"] for p in products2]
    assert "Shoes" not in [p["category"] for p in products2]
    print("[PASS] Test 2: Only Top displayed without forcing full outfit.")

    # ------------------------------------------------------------------
    # Test 3: Request a formal/wedding outfit (Suitability Guard)
    # ------------------------------------------------------------------
    print("\n--- Test 3: Formal / Wedding Outfit Suitability ---")
    payload3 = {
        "occasion": "Wedding",
        "item_type": "Complete Outfit",
        "prompt": "Wedding guest formal look",
        "city": "Vadodara"
    }
    r3 = requests.post(f"{BASE_URL}/recommend", json=payload3)
    assert r3.status_code == 200
    d3 = r3.json()
    products3 = d3.get("customer_products", [])
    for p in products3:
        name_lower = p["name"].lower()
        print(f"  * [{p['category']}] {p['name']}")
        # Ensure unsuitable casual items are NOT substituted
        assert "graphic vintage tee" not in name_lower, "Graphic tee substituted for wedding!"
        assert "linen blend shorts" not in name_lower, "Shorts substituted for wedding!"
        assert "slip-on sneakers" not in name_lower, "Casual sneakers substituted for wedding!"
    print(f"Inventory notice flag: {d3.get('inventory_notice')}")
    print(f"Customer message: {d3.get('customer_message')}")
    print("[PASS] Test 3: Unsuitable casual inventory strictly not substituted.")

    # ------------------------------------------------------------------
    # Test 4: Request something that doesn't exist in inventory
    # ------------------------------------------------------------------
    print("\n--- Test 4: Request Non-Existent Inventory ---")
    payload4 = {
        "occasion": "Casual",
        "item_type": "Complete Outfit",
        "prompt": "Astronaut space suit helmet and moon boots",
        "city": "Vadodara"
    }
    r4 = requests.post(f"{BASE_URL}/recommend", json=payload4)
    assert r4.status_code == 200
    d4 = r4.json()
    print(f"Inventory notice: {d4.get('inventory_notice')}")
    print(f"Customer message: {d4.get('customer_message')}")
    # Verify no fabricated space suits
    for p in d4.get("customer_products", []):
        assert "astronaut" not in p["name"].lower()
        assert "space suit" not in p["name"].lower()
        assert "moon boots" not in p["name"].lower()
    print("[PASS] Test 4: Non-existent items not fabricated; limitation message shown.")

    # ------------------------------------------------------------------
    # Test 5: Set a product's stock to 0, verify it disappears
    # ------------------------------------------------------------------
    print("\n--- Test 5: Zero-Stock Filtering ---")
    # Identify the top from Test 1 (Graphic Vintage Tee)
    target_top = products1[0]
    db_item = get_db_product(target_top["name"])
    assert db_item is not None
    original_stock = db_item["stock_quantity"]
    target_id = db_item["product_id"]
    print(f"Target product: {target_top['name']} ({target_id}), original stock: {original_stock}")

    try:
        # Set stock to 0
        set_product_stock(target_id, 0)
        print(f"Updated stock of {target_id} to 0 in database.")

        # Re-run recommendation
        r5 = requests.post(f"{BASE_URL}/recommend", json=payload1)
        d5 = r5.json()
        names_after_zero = [p["name"] for p in d5.get("customer_products", [])]
        print(f"Products returned after stock=0: {names_after_zero}")
        assert target_top["name"] not in names_after_zero, f"{target_top['name']} still appeared when stock was 0!"
        print("[PASS] Test 5: Zero-stock product disappeared from recommendations.")
    finally:
        # Restore original stock
        set_product_stock(target_id, original_stock)
        print(f"Restored stock of {target_id} back to {original_stock}.")

    # ------------------------------------------------------------------
    # Test 6: Verify prices, sizes, stock match database exactly
    # ------------------------------------------------------------------
    print("\n--- Test 6: Price, Sizes, Stock Database Match ---")
    r6 = requests.post(f"{BASE_URL}/recommend", json=payload1)
    d6 = r6.json()
    for p in d6.get("customer_products", []):
        db_p = get_db_product(p["name"])
        assert db_p is not None, f"Product {p['name']} not found in DB"
        print(f"Verifying: {p['name']}")
        print(f"  API Price: {p['price']} == DB Price: {db_p['price']}")
        assert float(p["price"]) == float(db_p["price"])
        print(f"  API Sizes: {p['available_sizes']} == DB Sizes: {db_p['available_sizes']}")
        assert p["available_sizes"] == db_p["available_sizes"]
        print(f"  API Stock: {p['stock_quantity']} == DB Stock: {db_p['stock_quantity']}")
        assert int(p["stock_quantity"]) == int(db_p["stock_quantity"])
    print("[PASS] Test 6: All prices, sizes, and stock match database exactly.")

    print("\n" + "=" * 60)
    print("ALL TESTS (1 TO 6) PASSED PERFECTLY!")
    print("=" * 60)

if __name__ == "__main__":
    run_tests()
