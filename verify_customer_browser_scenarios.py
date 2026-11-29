"""Moda Customer Experience Browser & Endpoint Scenarios (A through E).

Tests:
Test A: Wedding -> Complete Outfit
Test B: Casual -> Complete Outfit
Test C: Office / Meeting -> Top
Test D: Formal Event with deliberately unsuitable inventory
Test E: Product cards display correct image, price, sizes, stock
"""

import requests
import json

BASE_URL = "http://localhost:5000"

def run_scenarios():
    print("=" * 60)
    print("MODA PHASE 4 CUSTOMER EXPERIENCE VERIFICATION")
    print("=" * 60)

    # Check health and weather
    w_resp = requests.get(f"{BASE_URL}/api/weather")
    print(f"\n[LIVE WEATHER PILL] Status: {w_resp.status_code}")
    print(f"Payload: {w_resp.json()}")
    assert w_resp.status_code == 200
    assert "display" in w_resp.json()

    # ----------------------------------------------------
    # TEST A: Wedding -> Complete Outfit
    # ----------------------------------------------------
    print("\n" + "-" * 50)
    print("TEST A: Wedding -> Complete Outfit")
    print("-" * 50)
    payload_a = {
        "occasion": "Wedding",
        "item_type": "Complete Outfit",
        "style": "Surprise Me",
        "city": "Vadodara"
    }
    resp_a = requests.post(f"{BASE_URL}/recommend", json=payload_a)
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    print(f"Success: {data_a.get('success')}")
    print(f"Inventory Notice: {data_a.get('inventory_notice')}")
    print(f"Customer Message: {data_a.get('customer_message')}")
    print(f"Customer Products Count: {len(data_a.get('customer_products', []))}")
    for p in data_a.get("customer_products", []):
        print(f"  - [{p['category']}] {p['name']} | Rs.{p['price']} | Sizes: {p['available_sizes']} | Stock: {p['stock_quantity']}")

    # ----------------------------------------------------
    # TEST B: Casual -> Complete Outfit
    # ----------------------------------------------------
    print("\n" + "-" * 50)
    print("TEST B: Casual -> Complete Outfit")
    print("-" * 50)
    payload_b = {
        "occasion": "Casual",
        "item_type": "Complete Outfit",
        "style": "Comfortable",
        "city": "Vadodara"
    }
    resp_b = requests.post(f"{BASE_URL}/recommend", json=payload_b)
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    print(f"Success: {data_b.get('success')}")
    print(f"Inventory Notice: {data_b.get('inventory_notice')}")
    print(f"Is Outfit: {data_b.get('is_outfit')}")
    print(f"Customer Products Count: {len(data_b.get('customer_products', []))}")
    categories_b = [p['category'] for p in data_b.get('customer_products', [])]
    print(f"Categories returned: {categories_b}")
    for p in data_b.get("customer_products", []):
        print(f"  - [{p['category']}] {p['name']} | Rs.{p['price']} | Sizes: {p['available_sizes']} | Stock: {p['stock_quantity']}")
    assert "Top" in categories_b or "Bottom" in categories_b or "Shoes" in categories_b

    # ----------------------------------------------------
    # TEST C: Office / Meeting -> Top
    # ----------------------------------------------------
    print("\n" + "-" * 50)
    print("TEST C: Office / Meeting -> Top")
    print("-" * 50)
    payload_c = {
        "occasion": "Office / Meeting",
        "item_type": "Top",
        "style": "Minimal",
        "city": "Vadodara"
    }
    resp_c = requests.post(f"{BASE_URL}/recommend", json=payload_c)
    assert resp_c.status_code == 200
    data_c = resp_c.json()
    print(f"Success: {data_c.get('success')}")
    print(f"Inventory Notice: {data_c.get('inventory_notice')}")
    print(f"Customer Products Count: {len(data_c.get('customer_products', []))}")
    for p in data_c.get("customer_products", []):
        print(f"  - [{p['category']}] {p['name']} | Rs.{p['price']} | Sizes: {p['available_sizes']} | Stock: {p['stock_quantity']}")
    assert len(data_c.get("customer_products", [])) == 1
    assert data_c.get("customer_products")[0]["category"] == "Top"

    # ----------------------------------------------------
    # TEST D: Formal Event with deliberately unsuitable inventory
    # ----------------------------------------------------
    print("\n" + "-" * 50)
    print("TEST D: Formal Event with deliberately unsuitable inventory")
    print("-" * 50)
    payload_d = {
        "occasion": "Formal Event",
        "item_type": "Complete Outfit",
        "style": "Stylish",
        "city": "Vadodara"
    }
    resp_d = requests.post(f"{BASE_URL}/recommend", json=payload_d)
    assert resp_d.status_code == 200
    data_d = resp_d.json()
    print(f"Success: {data_d.get('success')}")
    print(f"Inventory Notice: {data_d.get('inventory_notice')}")
    print(f"Customer Message: {data_d.get('customer_message')}")
    # Verify no casual items like Graphic Vintage Tee or White Canvas Slip-On Sneakers were substituted
    for p in data_d.get("customer_products", []):
        assert "graphic vintage tee" not in p["name"].lower()
        assert "white canvas slip-on sneakers" not in p["name"].lower()
        print(f"  - [{p['category']}] {p['name']}")
    if data_d.get("inventory_notice"):
        print("  [PASS] Suitability guard triggered: Graceful limitation notice emitted instead of inappropriate products.")

    # ----------------------------------------------------
    # TEST E: Product Cards display verification
    # ----------------------------------------------------
    print("\n" + "-" * 50)
    print("TEST E: Verify Product Cards Display Fields")
    print("-" * 50)
    # Check all returned products across tests B and C
    all_tested_products = data_b.get("customer_products", []) + data_c.get("customer_products", [])
    for p in all_tested_products:
        print(f"Verifying product card: {p['name']}")
        assert p.get("image") is not None and len(p.get("image")) > 0, "Missing image"
        assert p.get("price") is not None and p.get("price") > 0, "Missing or invalid price"
        assert isinstance(p.get("available_sizes"), list) and len(p.get("available_sizes")) > 0, "Missing sizes"
        assert isinstance(p.get("stock_quantity"), int) and p.get("stock_quantity") > 0, "Missing or 0 stock"
        # Verify internal taxonomy / DB IDs are NOT leaked
        assert "product_id" not in p, "Internal product_id leaked in customer product card!"
        assert "id" not in p, "Internal id leaked in customer product card!"
        assert "confidence" not in p, "AI confidence leaked in customer product card!"
        print(f"  [PASS] Image: {p['image']}")
        print(f"  [PASS] Price: Rs.{p['price']:,}")
        print(f"  [PASS] Sizes: {p['available_sizes']}")
        print(f"  [PASS] Stock: {p['stock_quantity']} units in stock")
        print(f"  [PASS] No internal IDs/confidence leaked.")

    print("\n" + "=" * 60)
    print("ALL TESTS (A, B, C, D, E) PASSED SUCCESSFULLY!")
    print("=" * 60)

if __name__ == "__main__":
    run_scenarios()
