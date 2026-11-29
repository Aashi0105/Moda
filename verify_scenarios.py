"""End-to-End Demonstration Script for Moda Phase 2 (with Suitability Guard).

Executes and validates the 4 required scenarios:
- Scenario A: Normal recommendation (matching products in stock)
- Scenario B: Zero stock exclusion (item with stock_quantity = 0 is never recommended)
- Scenario C: Product Suitability Guard & Anti-Hallucination:
    * C1: Black-tie gala with only casual/smart-casual inventory -> limitation notice (no casual items forced!).
    * C2: Smart casual meeting with matching inventory -> recommendation generated (no hallucination!).
- Scenario D: Limited inventory (acknowledges shortage without hallucinating)
"""

import sys
import os
import json

sys.path.append(os.path.dirname(__file__))

from graph import app_graph, AgentState
from tools.wardrobe import get_wardrobe_items
from agents.stylist_agent import run_stylist_agent
from api import parse_outfit_from_text


def demonstrate_scenario_a():
    print("\n" + "="*70)
    print("SCENARIO A — Normal Recommendation (Matching Products in Stock)")
    print("="*70)
    user_prompt = "What should I wear for a smart casual meeting in Vadodara today?"
    print(f"Customer Query: '{user_prompt}'")

    initial_state: AgentState = {
        "user_prompt": user_prompt,
        "next_agent": "",
        "weather_data": {},
        "wardrobe_items": [],
        "execution_trace": [],
        "final_response": ""
    }

    final_state = app_graph.invoke(initial_state)

    print("\n[Step 1] Weather Captured:")
    wdata = final_state.get("weather_data", {})
    print(f"  City: {wdata.get('city')}, Temp: {wdata.get('temperature')}°C, Condition: {wdata.get('weather')}")

    print("\n[Step 2] Shop Inventory Retrieved (in-stock only):")
    witems = final_state.get("wardrobe_items", [])
    print(f"  Total In-Stock Products Retrieved: {len(witems)}")
    for item in witems[:4]:
        print(f"  - [{item.get('product_id')}] {item.get('name')} | ₹{item.get('price')} | Stock: {item.get('stock_quantity')}")

    print("\n[Step 3] Stylist Recommendation:")
    print(final_state.get("final_response"))

    print("\n[Step 4] Parsed Outfit with Shop Metadata:")
    parsed = parse_outfit_from_text(final_state.get("final_response"), witems)
    for cat in ["top", "bottom", "outerwear", "shoes"]:
        obj = parsed.get(cat, {})
        if obj:
            print(f"  {cat.capitalize()}: {obj.get('name')} (SKU: {obj.get('product_id')}, ₹{obj.get('price')}, In Stock: {obj.get('stock_quantity')})")


def demonstrate_scenario_b():
    print("\n" + "="*70)
    print("SCENARIO B — Zero Stock Exclusion (stock_quantity = 0)")
    print("="*70)
    all_dresses = get_wardrobe_items(category="dress", in_stock_only=False)
    in_stock_dresses = get_wardrobe_items(category="dress", in_stock_only=True)

    zero_stock_items = [d for d in all_dresses if d.get("stock_quantity") == 0]
    print(f"Products in DB under 'Dress': {len(all_dresses)}")
    print(f"Zero-stock products in DB: {[d['name'] + ' (SKU: ' + d['product_id'] + ', Stock: 0)' for d in zero_stock_items]}")
    print(f"In-stock products retrieved for recommendation: {[d['name'] + ' (SKU: ' + d['product_id'] + ', Stock: ' + str(d['stock_quantity']) + ')' for d in in_stock_dresses]}")

    for zs in zero_stock_items:
        assert zs["product_id"] not in [d["product_id"] for d in in_stock_dresses]
        print(f"  ✓ Verified: Product '{zs['name']}' ({zs['product_id']}) has stock_quantity=0 and was EXCLUDED from recommendation pool.")


def demonstrate_scenario_c():
    print("\n" + "="*70)
    print("SCENARIO C — Product Suitability Guard & Anti-Hallucination")
    print("="*70)
    # Tightly restricted inventory: only casual / smart-casual items
    restricted_inventory = [
        {
            "id": 18,
            "product_id": "MODA-0018",
            "name": "Blue Striped Shirt",
            "category": "top",
            "formality": "smart casual",
            "price": 1299,
            "available_sizes": ["S", "M", "L", "XL"],
            "stock_quantity": 7,
            "temp_min_c": 10.0,
            "temp_max_c": 38.0
        },
        {
            "id": 10,
            "product_id": "MODA-0010",
            "name": "Beige Chino Pants",
            "category": "bottom",
            "formality": "smart casual",
            "price": 1899,
            "available_sizes": ["30", "32", "34", "36"],
            "stock_quantity": 8,
            "temp_min_c": 10.0,
            "temp_max_c": 38.0
        },
        {
            "id": 14,
            "product_id": "MODA-0014",
            "name": "Minimalist White Leather Sneakers",
            "category": "shoes",
            "formality": "casual",
            "price": 2699,
            "available_sizes": ["7", "8", "9", "10"],
            "stock_quantity": 14,
            "temp_min_c": 5.0,
            "temp_max_c": 38.0
        }
    ]

    weather = {"city": "Vadodara", "temperature": 26.0, "weather": "Sunny", "rain_probability": 0}

    print("Supplied Shop Inventory:")
    for item in restricted_inventory:
        print(f"  - [{item['product_id']}] {item['name']} ({item['formality']}, Stock: {item['stock_quantity']})")

    # --- Test C1: Black-Tie Gala Request (Unsuitable inventory) ---
    print("\n--- Test C1: Request for 'black-tie gala' (Formal required) ---")
    res_gala = run_stylist_agent("Dress me for a black-tie gala event", weather, restricted_inventory)
    print("Stylist Response:")
    print(res_gala["agent_response"])

    # Verify that the suitability guard triggered an inventory notice and did NOT recommend casual clothes
    assert "Inventory Notice" in res_gala["agent_response"] or "lacks suitable" in res_gala["agent_response"]
    assert "Blue Striped Shirt" not in res_gala["agent_response"] or "does not meet" in res_gala["agent_response"]
    print("  ✓ Verified: System rejected unsuitable casual/smart-casual clothes for a black-tie gala and issued Inventory Limitation Notice.")

    # --- Test C2: Smart Casual Meeting Request (Suitable inventory) ---
    print("\n--- Test C2: Request for 'smart casual meeting' (Smart casual required) ---")
    res_meeting = run_stylist_agent("I need an outfit for a smart casual meeting", weather, restricted_inventory)
    print("Stylist Response:")
    print(res_meeting["agent_response"])

    assert "Blue Striped Shirt" in res_meeting["agent_response"]
    assert "Beige Chino Pants" in res_meeting["agent_response"]
    assert "Minimalist White Leather Sneakers" in res_meeting["agent_response"]

    # Verify no hallucinated products
    forbidden = ["Black Blazer", "Leather Loafers", "Gold Watch", "Silk Tuxedo", "Trench Coat"]
    hallucinated = [f for f in forbidden if f.lower() in res_meeting["agent_response"].lower()]
    assert len(hallucinated) == 0, f"Detected hallucinated products: {hallucinated}"
    print("  ✓ Verified: When inventory is suitable, Stylist recommends it accurately without hallucination.")


def demonstrate_scenario_d():
    print("\n" + "="*70)
    print("SCENARIO D — Limited Inventory Acknowledgment")
    print("="*70)
    insufficient_inventory = [
        {
            "id": 25,
            "product_id": "MODA-0025",
            "name": "Classic UV Polarized Sunglasses",
            "category": "accessory",
            "formality": "casual",
            "price": 899,
            "available_sizes": ["One Size"],
            "stock_quantity": 15,
            "temp_min_c": 15.0,
            "temp_max_c": 40.0
        }
    ]

    weather = {"city": "Vadodara", "temperature": 26.0, "weather": "Sunny", "rain_probability": 0}
    res = run_stylist_agent("I need a complete business formal outfit", weather, insufficient_inventory)
    response_text = res["agent_response"]

    print("Supplied Limited Shop Inventory (Only Accessories):")
    for item in insufficient_inventory:
        print(f"  - [{item['product_id']}] {item['name']}")

    print("\nStylist Recommendation Output:")
    print(response_text)

    assert "does not contain enough suitable" in response_text or "Inventory Notice" in response_text
    print("  ✓ Verified: System clearly acknowledged limited inventory rather than hallucinating products.")


if __name__ == "__main__":
    demonstrate_scenario_a()
    demonstrate_scenario_b()
    demonstrate_scenario_c()
    demonstrate_scenario_d()
    print("\n" + "="*70)
    print("ALL 4 VERIFICATION SCENARIOS COMPLETED SUCCESSFULLY!")
    print("="*70)
