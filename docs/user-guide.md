# Moda User Guide

Quick-start job aids and FAQ for shop staff | Version 1.2

Moda is an AI styling assistant for fashion shops. It helps staff and shoppers in two ways: a **Styling Assistant** that builds outfit options for customers strictly from items that are active and in stock, and a **Staff Catalog Portal** (`/staff`) where authenticated staff add, edit, restock, and archive products.

**Who this is for:** shop staff who style customers, and staff who maintain the product catalogue.

## 1. The two screens

| Screen | How to open it | Use it to |
|---|---|---|
| Styling Assistant | Home page (`/`) | Choose an occasion and what the customer is looking for, then get up to three outfit options with prices, sizes, and remaining stock. (No links to `/staff` are shown on the customer kiosk.) |
| Staff Catalog Portal | Open `/staff` directly and sign in with your store staff credentials | Upload product photos (up to 5 MB), review AI tags, enter SKU, price, stock, and sizes, and edit, restock, filter, or archive existing products. |

## 2. Job aid: get outfit options for a customer

| Step | What to do | What you should see |
|---|---|---|
| 1 | Open the home page (`/`). | The occasion selector, the category chips, and the live weather pill. |
| 2 | Choose the occasion: Birthday, Casual, Office / Meeting, Date Night, Brunch, Party, Wedding, Formal Event, or Everyday. | The occasion is selected. |
| 3 | Choose what the customer is looking for: Complete Outfit, Top, Bottom, Dress, or Shoes. | The chip is highlighted. |
| 4 | Check the weather shown. It loads automatically and defaults to Vadodara. | Current conditions for the location. |
| 5 | Click **AI Style Suggest**. | Up to three looks (Look 1, Look 2, Look 3) or All Looks. |
| 6 | Read each look: the items, individual prices in rupees, available sizes, remaining stock, and the total bundle price. | A complete outfit with its price. |

**What the three outfit types mean**

| Outfit type | Pieces |
|---|---|
| One-Piece Dress | Dress and footwear |
| Classic Separates | Top, bottom, and footwear |
| Layered Statement | Top, bottom, outerwear, and footwear |

**Tip:** If Moda shows an inventory notice instead of outfits, active in-stock items cannot support that request. If it shows *"Styling service unavailable, please ask a staff member."*, check that both the web and AI services are running.

## 3. Job aid: sign in and add a new product in `/staff`

| Step | What to do | What you should see |
|---|---|---|
| 1 | Open `/staff` and sign in with your store staff username and password. | The catalogue form and the live inventory table (with a **Sign Out** button in the header). |
| 2 | Upload a garment photo (JPG, PNG, or WEBP, max 5 MB; drag and drop works). | The photo appears and Moda runs Gemini Vision tagging. |
| 3 | Wait for the AI tags: category, subcategory, colour, pattern, formality, and season. | Suggested tags with confidence scores. |
| 4 | Review the tags. Anything under **70%** confidence or missing is highlighted and marked **Needs Review**. | Highlighted fields and review badges. |
| 5 | Correct any wrong tag. Your choice always overrides the AI suggestion. | The tag shows your selection. |
| 6 | Enter a unique SKU (e.g. `MODA-xxxx`), price (0 or more), stock quantity, and available sizes (XS, S, M, L, XL, or One Size). | The commercial fields are filled in. |
| 7 | Click **Confirm & Save Product to Shop Inventory**. | The item appears in the live inventory table with its stock count. |

**Moda will reject a product if:** the category and subcategory do not match (for example Top with Jeans), the price is negative, the stock is negative or decimal, no sizes are selected, or the SKU already exists.

## 4. Job aid: manage stock, edit, filter, and archive products

- **Search & Needs Review filter:** Use the search box above the inventory table to filter by name, SKU, category, or color, or check **Needs Review Only** to inspect flagged items.
- **Quick stock updates (`−` / `+`):** Click **`−`** or **`+`** next to any item's stock badge to decrement or increment stock immediately as items sell or are restocked. Items at `0` stock are automatically excluded from customer recommendations.
- **Edit an existing product:** Click **Edit** on any row to open the edit modal and update its name, price, stock, sizes, or taxonomy tags directly (editing does not re-run Gemini Vision tagging).
- **Archive a product:** Click **Archive** on any row and confirm. Archived items are hidden from the active inventory table and are never recommended to customers.
- **Sign Out:** Click **Sign Out** in the top right when leaving a shared store tablet.

## 5. How to read a recommendation

- **Look cards:** Every item is an active, in-stock product from the catalogue with its price, sizes, and remaining stock.
- **Bundle price:** The total for the whole outfit, calculated deterministically by the system, not estimated by the AI.
- **Inventory notice:** Shown when active in-stock items cannot support the request. Moda does not invent or substitute unsuitable products.

## 6. Frequently asked questions

**Why does Moda only suggest items we have in stock?**
Moda builds outfits only from active, verified catalogue items. Zero-stock (`stock_quantity = 0`) and archived items are excluded, and if the styling backend is offline the kiosk shows an error instead of substituting fake items.

**How accurate is the AI tagging?**
It is a first draft for new uploads. Each tag has a confidence score, and Moda flags anything under 70% confidence or missing as Needs Review. Staff choices always override AI suggestions.

**Why did my photo upload fail?**
Only `.jpg`, `.jpeg`, `.png`, and `.webp` images up to 5 MB are accepted, and files are verified as valid images on the server.

**Why is `/staff` asking for a password?**
The Staff Portal is protected by staff login with a signed session cookie. After 5 failed login attempts from an IP within 15 minutes, login is temporarily rate-limited (`429`).

## 7. Troubleshooting

| What you see | Likely cause | What to do |
|---|---|---|
| *"Styling service unavailable, please ask a staff member."* | AI backend is offline or timed out | Restart the Moda backend service and retry |
| Inventory notice instead of outfits | Not enough active in-stock items for that request | Try another occasion or category, or restock/add items in `/staff` |
| Product rejected on save or edit | Invalid category-subcategory pairing, negative price/stock, or duplicate SKU | Fix the highlighted validation message and save again |
| Needs Review badge | Tag confidence under 70% or missing tag | Click **Edit** (or fix before saving) to confirm the tags |
| Too many login attempts (`429`) | 5 failed staff login attempts within 15 minutes | Wait 15 minutes and sign in with the correct `.env` staff password |
