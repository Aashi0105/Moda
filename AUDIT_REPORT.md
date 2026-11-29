# Moda Production-Readiness Audit Report

**Audit Date:** 2026-11-29  
**Repository:** `c:\Users\Aashi\OneDrive\Desktop\Moda` (branch `moda-v1`, HEAD `e808d02` with uncommitted working-tree changes)  
**Scope:** End-to-end architecture, README accuracy, single-shop pilot readiness, multi-tenancy, hallucination & stock guards, security & reliability, test coverage, deployment & legal compliance.

---

## 1. Executive Verdict

**Estimated Readiness for First Single-Shop Pilot:** **~42%**

**Reasoning:**
The core styling rules engine (`agents/stylist_agent.py`), SQLite inventory filtering (`tools/wardrobe.py`), and Gemini Vision garment photo-tagging pipeline (`tools/item_tagger.py` + `services/staff_catalog.py`) work cleanly in isolation and pass all 87 Python tests. However, the application is **not safe or functional for a real shop pilot today** due to critical gaps across security, upload handling, inventory lifecycle, and Express/Python integration:

1. **Broken real-world staff photo upload:** `staff.html:865-871` sends camera/file photos as base64 JSON to `/api/staff/upload-image`, but `server.js:65` uses `app.use(bodyParser.json())` with Express's default **100 KB** limit — rejecting nearly any real smartphone/tablet garment photo (~1–5 MB) with `413 Payload Too Large`.
2. **Zero authentication & public data exposure:** `/staff`, `/api/staff/*`, and `:5000` have no authentication (`api.py:216-435, 574`; `server.js:75, 4106`), `index.html:206, 386, 420` links shoppers directly to `/staff`, and `server.js:67` mounts `express.static(__dirname)`, making `wardrobe.db`, `data/users.json` (with PBKDF2 hashes), `server.js`, and `api.py` publicly downloadable (`HEAD /wardrobe.db` → `200 OK`; `GET /data/users.json` → `200 OK` verified live).
3. **Arbitrary file write / path traversal on upload:** `api.py:405-416` writes `payload["filename"]` directly with `os.path.join(uploads_dir, fname)` without `os.path.basename` or extension/size checks, enabling arbitrary file overwrite on the host.
4. **Hallucination & out-of-stock bypasses in Express & parser:** `server.js:4041-4057, 4089-4099` injects 4 hardcoded fallback products (`top-1`, `bottom-1`, `outer-1`, `shoes-1`) whenever Python is slow/offline or slots are `null`, bypassing `wardrobe.db` and `stock_quantity` checks. `api.py:76` also queries `in_stock_only=False` during fallback parsing, and `api.py:99-107` returns `id: None, stock_quantity: 0` dicts instead of `None`.
5. **Incomplete shop inventory lifecycle:** Staff cannot edit products, adjust stock quantities after sales/restocks, or delete/deactivate items (`staff.html`, `services/staff_catalog.py`, `tools/wardrobe.py`), stock is not tracked per size, and `requirements.txt` omits runtime dependencies (`google-genai`, `Pillow`, `pytest`).

---

## 2. Step-by-Step Technical Audit

### Step 1: Real Architecture & Feature Status

#### 1.1 Entry Points, Services & Data Flow
* **Process Orchestrator (`start.js:71-103`):** Spawns `python -u api.py` (default `:5000` or `:5001`) and `node server.js` (default `:3000` or `:3001`), parsing `.env` (`start.js:15-33`).
* **Node.js / Express Web Server (`server.js:1-4148`, port `3000`):**
  * Serves `index.html` (`GET /`, `server.js:70`), `staff.html` (`GET /staff`, `server.js:75`), `/uploads/*` (`server.js:85`), `/assets/*` (`server.js:118`), and the entire repo root via `express.static(__dirname)` (`server.js:67`).
  * Proxies `ALL /recommend`, `/api/recommend`, `/api/recommendations` → `http://127.0.0.1:5000/recommend` with a 20s `AbortController` timeout (`server.js:4007-4101`).
  * Proxies `ALL /api/staff/*` → `http://127.0.0.1:5000/api/staff/*` with **no timeout** (`server.js:4106-4124`).
  * Proxies `ALL /api/weather`, `/weather` → `http://127.0.0.1:5000/api/weather` with **no timeout** (`server.js:4127-4142`).
  * Retains ~3,000+ lines of legacy ThreadTheory consumer endpoints (`server.js:542-3931`): `/api/auth/*`, `/api/profile/*`, `/api/wardrobe/*`, `/api/saved-looks/*`, `/api/planner/*`, `/api/moodboards/*`, `/api/inspiration/*`, `/api/style-dna`, `/api/recommendations-legacy`, `/api/test-verification-flow`, `/api/dev/*`.
* **Python LangGraph REST Server (`api.py:1-586`, port `5000`):**
  * Single-threaded synchronous `http.server.HTTPServer(("", port), LangGraphAPIHandler)` (`api.py:574-575`).
  * Exposes `GET /`, `/staff`, `/health`, `/api/health`, `/api/weather`, `/api/staff/taxonomy`, `/api/staff/products`, `/uploads/*` (`api.py:211-328`), and `POST /recommend`, `/api/staff/upload-image`, `/api/staff/tag-image`, `/api/staff/save-product` (`api.py:331-569`).
* **LangGraph Multi-Agent Graph (`graph.py:1-139`):**
  * `START → supervisor → weather_agent → supervisor → wardrobe_agent → supervisor → stylist_agent → supervisor → FINISH` (`graph.py:28-135`).
  * **Weather Agent (`agents/weather_agent.py:1-150`):** Regex fast-path (`_extract_city_fast`) → Open-Meteo (`tools/weather.py:106-158`), falling back to Gemini (`gemini-2.5-flash`) tool calling or hardcoded Vadodara `25.0°C Clear` (`weather_agent.py:148`).
  * **Wardrobe/Inventory Agent (`agents/wardrobe_agent.py:1-296`):** Keyword fast-path (`_try_fast_inventory_lookup`, lines 71-161) → SQLite (`tools/wardrobe.py:38-132`), falling back to Gemini (`gemini-2.5-flash`) tool calling or keyword matching against `get_wardrobe_items(..., in_stock_only=True)`.
  * **Stylist Agent (`agents/stylist_agent.py:1-746`):** Despite defining `create_stylist_llm()` (`stylist_agent.py:202-218`), **`run_stylist_agent()` (`lines 719-746`) never invokes an LLM**. It runs purely deterministic Python ranking and 4 outfit templates (`one_piece`, `classic_separates`, `layered_statement`, `ethnic_fusion`, plus `single_*` and `partial_inventory`) via `generate_outfit_options()` (`lines 281-655`).
* **Data Stores:**
  * Primary shop store: SQLite `wardrobe.db` (`setup_db.py:18`, `tools/wardrobe.py:12`) — currently holds 28 products (verified via SQLite query).
  * Synced JSON mirrors: `data/inventory.json` and `data/wardrobe.json` (`services/staff_catalog.py:17-18, 315-349`).
  * Legacy JSON stores: `data/users.json`, `data/planner.json`, `data/saved_looks.json`, `data/moodboards.json`, `data/match_history.json`, `data/style_dna_history.json`, `data/generated_builds.json`, `data/style_recommendations.json` (`server.js:678-686`).
* **Other Entry Points (Non-Production):**
  * `app.py:1-121`: Developer Streamlit debug app (calls `app_graph.invoke` directly; renders `final_response` markdown, ignores `outfit_options`).
  * `vite.config.js:1-23`: Stale Vite config pointing `/api` to `:3000` with hardcoded local brain paths.

#### 1.2 Feature Reality Matrix

| Feature | Status | Evidence & Notes |
|---|---|---|
| In-Store Stylist (`index.html` → `POST /recommend`) | **Works E2E** (deterministic) | Tested live on `:3099` → `:5099` (`200 OK`, returns `outfit_options`). Uses deterministic rules (`stylist_agent.py:281`), not Gemini LLM. |
| Live Weather Pill (`GET /api/weather`) | **Works E2E** | Queries Open-Meteo via `weather_agent.py:run_weather_agent("Vadodara")` (`api.py:270-301`); falls back to static `28°C • Sunny` on error. |
| Staff Sample Image Tagging & Save (`staff.html`) | **Works E2E** (new items only) | `staff.html:891-1062` → `api.py:336-396` → `services/staff_catalog.py` → `tools/item_tagger.py` (Gemini Vision) + SQLite/JSON write. |
| Staff Real Photo Upload (`staff.html` drag/drop) | **Broken >~72 KB** | `staff.html:860-872` sends base64 JSON; `server.js:65` `bodyParser.json()` defaults to 100 KB limit. |
| Staff Product Edit / Stock Update / Delete | **Missing (Stub/None)** | `staff_catalog.py:105` has unused `is_update` param; `tools/wardrobe.py` has only `INSERT`; `staff.html` table is read-only. |
| Staff Auth / Customer Sessions | **Broken / Absent** | No auth on `/staff`, `/api/staff/*`, `:5000`; legacy `/api/auth/login` (`server.js:842`) issues no token/cookie. |
| Legacy Consumer Closet / Lookbook / Planner | **Legacy / Unlinked** | UI files moved to `legacy/*.html`, routes still active in `server.js:542-3931` and reachable via URL. |

---

### Step 2: README vs. Reality & Personal-Closet Remnants

#### 2.1 README Claims vs. Code Mismatches
1. **LLM Stylist Claim (`README.md:53, 63, 118, 302`):** Claims Stylist Agent uses Google Gemini (`gemini-2.5-flash`) to compose outfits and that `api.py` parses LLM markdown. **Reality:** `stylist_agent.py:202-218` defines `create_stylist_llm()`, but `run_stylist_agent` (`stylist_agent.py:719-746`) never calls it; outfits are built by deterministic Python rules (`generate_outfit_options`, `lines 281-655`).
2. **Project Structure (`README.md:128-162`):** Lists 7 test files and omits 7 others (`conftest.py`, `test_app.py`, `test_customer_experience.py`, `test_item_tagger.py`, `test_personal_shopper.py`, `test_shop_inventory.py`, `test_staff_review.py`); omits `index.html`, `legacy/`, `vite.config.js`, `gemini_stylist.js`, `pexels_helper.js`, `unsplash_helper.js`, `inspiration_dataset.js`, and 20+ root scripts.
3. **Test Execution Output (`README.md:276`):** Claims `87 passed in 29.75s` (actual local run: `87 passed in 20.58s`). Does not note that 6 tests require live internet (`@pytest.mark.network` in `test_api.py:60`, `test_graph.py:20`, `test_weather_agent.py:19`, `test_weather_tool.py:16,46`, `test_customer_experience.py:98`) or that `test_staff_review.py:37-67` writes to and cleans up live `wardrobe.db` and `data/*.json`.
4. **Incomplete `requirements.txt` (`README.md:194`, `requirements.txt:1-7`):** Fresh install from `requirements.txt` omits `google-genai` (imported in `tools/item_tagger.py:184`), `Pillow` (`PIL` imported in `tools/item_tagger.py:16`), and `pytest` (only worked locally because they are pre-installed in global Python).
5. **Upload Mechanism (`server.js:16` vs `server.js:4106` & `api.py:399`):** `server.js:16` documents `POST /api/staff/upload-image -> Multer garment image file upload`, but `server.js:4106` forwards `/api/staff/*` as JSON to `api.py:399`, bypassing Multer completely.
6. **SKU Format & Positive Pricing (`README.md:21`, `docs/user-guide.md:48,51`):** Claims `MODA-xxxx` SKU enforcement and positive pricing. `services/staff_catalog.py:129-148` accepts any non-empty string for `product_id` and `price >= 0` (including `0`).
7. **Confidence Threshold Mismatch (`README.md:20`, `docs/user-guide.md:46`):** Claims `<70%` flags Needs Review. Backend `services/staff_catalog.py:78` uses `< 0.70`, while `staff.html:952` colors badges as `review` at `< 75%` and `staff.html:945` only sets the top-level `⚠️ Needs Staff Review` badge when `info.value === null`, not for low non-null confidence.
8. **Stock Update Capability (`docs/user-guide.md:55`):** Instructs staff to *"Update the stock quantity when items are sold or restocked"*, which is impossible in `staff.html`, `api.py`, and `services/staff_catalog.py`.
9. **Tracked User Data (`README.md:293-295`):** Claims `data/*.json` personal profiles and `public/uploads/*` are ignored. `git status` shows `data/users.json`, `data/planner.json`, `data/saved_looks.json`, etc. were committed in `c763949..e808d02` and are only staged for deletion in the uncommitted working tree; `data/users.json:12-19` also contains `aashi@example.com` alongside `demo@threadtheory.io`.
10. **Seed Data vs. Taxonomy Rules:** `data/inventory.json` contains colors/patterns/seasons rejected by `tools/item_tagger.py` & `services/staff_catalog.py` (`Charcoal`, `Sky Blue`, `Dark Denim`, `Khaki`, `Emerald Green`, `Graphic`, `Spring`), plus leftover manual upload `MODA-9471` (`id: 97`, `Screenshot_2026-09-25_145116.png` at `data/inventory.json:638-661`).

#### 2.2 Personal Wardrobe Remnants vs. Shop Inventory
While `index.html` is cleanly shop-focused, personal-closet assumptions persist in:
* `server.js:807-3931` — Full personal user subsystem (`owner` email filtering on `/api/wardrobe`, `/api/saved-looks`, `/api/planner`, `/api/moodboards`, `/api/inspiration/*`, `/api/style-dna`, `/api/recommendations-legacy`).
* `legacy/*.html` (8 files) — Personal closet, calendar, style-DNA, login/signup pages still served publicly under `/legacy/*` (`server.js:67`).
* `gemini_stylist.js:21,52` — Prompt says *"The user owns ONLY the wardrobe items listed below"* (used by `/api/recommendations-legacy`).
* `data/wardrobe.json` — Written with shop schema (`product_id`, `stock_quantity`) by `services/staff_catalog.py:334-348`, yet `server.js:697-708, 964` expects personal `owner` and legacy categories (`Tops & Blouses`, `Bottoms`, `Footwear`).
* `app.py:34` — UI copy says *"from your closet database"*.
* `agents/wardrobe_agent.py:113-114` — Fast-path still matches *"what clothes do i have"*, *"in my closet"*; SQLite table is named `wardrobe` (`setup_db.py:43`).

---

### Step 3: Shop-Readiness Gaps

1. **Multi-Tenancy (Not Supported):**
   * Zero `shop_id`/`store_id` column in `wardrobe` table (`setup_db.py:43-59`), `data/inventory.json`, `api.py`, or `server.js`.
   * Zero staff accounts, roles, or per-store settings (`Vadodara` is hardcoded across `index.html:467,519`, `api.py:273,296,446,462,539`, `agents/weather_agent.py:112`, `server.js:4071,4096,4136`).
   * **SQLite + JSON flat-file concurrency failure:** `services/staff_catalog.py:279-348` performs non-atomic writes across SQLite and two JSON files (`inventory.json`, `wardrobe.json`) with no file locking or WAL mode. Concurrent staff saves or multi-shop traffic risk `sqlite3.OperationalError: database is locked`, lost updates, or JSON corruption (`writeJSON` truncates before writing).
2. **Inventory, Stock, Sizes & Pricing:**
   * **No per-size stock:** `available_sizes` is a flat list (`["S", "M", "L"]`) and `stock_quantity` is a single total integer (`setup_db.py:55-56`). A shop cannot tell if `stock_quantity: 1` is size `S` or `XL`, and shoppers cannot filter by their size.
   * **No stock decrement / POS / reservation:** Completing an outfit view never reserves or decrements stock, and staff cannot update stock on `/staff`.
   * **Deterministic bundle pricing (`stylist_agent.py:221-229`):** Correctly sums item prices in Python (`int(round(float(...)))`), avoiding LLM arithmetic errors, though it lacks currency configuration, decimal/paise precision, tax/GST, or bundle discounts.
   * **Can AI recommend out-of-stock items? YES (3 real bypasses):**
     1. `server.js:4041-4057, 4089-4099`: Hardcodes 4 fallback items (`White Oxford Cotton Shirt`, `Beige Chino Pants`, `Beige Lightweight Windbreaker`, `Minimalist White Leather Sneakers`) when Python is offline/times out **or** when any slot (`top`, `bottom`, `outerwear`, `shoes`) returned by Python is `null` — completely ignoring `wardrobe.db` and `stock_quantity`.
     2. `api.py:76`: `parse_outfit_from_text` fallback DB search passes `in_stock_only=False`, allowing zero-stock DB matches.
     3. `api.py:99-107, 505-515`: Unmatched item names return `{ "id": None, "stock_quantity": 0 }` instead of `None`, and `api.py:507` still appends them to `customer_products` if `outfit_options` is empty.
3. **Staff Flow:**
   * **Exists:** Taxonomy fetch, Gemini Vision tagging (`tools/item_tagger.py`), confidence display, editable form overrides, server validation (`services/staff_catalog.py`), read-only inventory table.
   * **Missing / Broken:** Base64 upload >~72 KB fails in Express (`server.js:65`), no product edit/restock/delete, no search/filter/pagination on inventory table, no bulk CSV import, no input-level visual highlight (`.needs-review-input` CSS at `staff.html:318` is unused), and threshold mismatch (`0.70` backend vs `75%` UI).
4. **Hallucination Guard Proof & Bypasses:**
   * `generate_outfit_options` (`agents/stylist_agent.py:281-655`) builds `outfit_options` strictly by selecting from the `wardrobe_items` list returned by SQLite (`in_stock_only=True` in fast-path `wardrobe_agent.py:137`), so `outfit_options` itself does not call an LLM and cannot invent items when fed DB rows.
   * **Bypass paths:**
     1. `server.js:4041-4057, 4089-4099` fabricates 4 hardcoded items on null slots or Python failure.
     2. `api.py:99-107` returns unverified `{ id: None, name: clean_name }` objects from `parse_outfit_from_text` when markdown parsing fails to match DB.
     3. `api.py:56, 80` uses loose substring matching (`name in clean or clean in name`) and `in_stock_only=False` (`api.py:76`), risking false DB matches or out-of-stock resolution.
     4. `agents/wardrobe_agent.py:220` passes LLM-supplied `in_stock_only=args.get("in_stock_only", True)` directly to `get_wardrobe_items`, allowing the LLM to request out-of-stock items on the non-fast-path.
     5. `api.py:486-490` treats empty `outfit_options=[]` (intentional notice) as falsy and re-invokes `generate_outfit_options(user_prompt, wdata, witems)` redundantly.
5. **Customer Flow (In-Store Kiosk / QR / Tablet):**
   * Works as a single-screen form (`index.html`), but lacks kiosk lockdown (`/staff` tab/links are exposed right on `index.html:206, 386, 420`), idle session auto-reset, QR look sharing / save-to-phone, fitting-room / associate call button, rack/aisle location, gender/department separation (men's suits and women's mini-dresses share one pool), size filter, budget filter, and store city selector. Note also `outfit_options` still sends internal `id` and `product_id` (`stylist_agent.py:261-262`) to `index.html` even though `test_customer_experience.py:186-216` claims customer payloads strip internal IDs.

---

### Step 4: Security & Reliability

* **Authentication & Route Protection:** No auth on `/staff`, `/api/staff/*`, `/recommend`, `/api/weather`, or `:5000`. Legacy `/api/auth/login` (`server.js:842-867`) returns `{ success: true, user }` with no cookie/JWT/session; legacy endpoints trust client-supplied `?email=` (full IDOR). `hashPassword` (`server.js:747`) uses only `1,000` PBKDF2 iterations (vs. OWASP ≥210,000 for SHA-512), compares hashes with `===` (`server.js:757`) instead of `crypto.timingSafeEqual`, and accepts plaintext fallback (`server.js:753`).
* **Public Static Root Exposure:** `server.js:67` (`app.use(express.static(__dirname))`) exposes `wardrobe.db` (`200 OK`), `data/users.json` (`200 OK`), `data/inventory.json`, `server.js`, `api.py`, and `legacy/*.html`. (`.env` returned `404` because `express.static` ignores dotfiles by default.)
* **File Upload & Path Traversal:**
  * `api.py:405-416` (`POST /api/staff/upload-image`): Uses unsanitized `payload["filename"]` in `os.path.join(uploads_dir, fname)` → **arbitrary file write / path traversal**; no size limit, no extension check, no PIL verification on upload.
  * `api.py:254-267` (`GET /uploads/*`): Concatenates URL path after `/uploads/` without `os.path.basename` or `os.path.realpath` containment check.
  * `server.js:793-802` (legacy Multer): 5 MB limit, but no MIME/extension `fileFilter`.
* **Command Injection:** `server.js:1112` interpolates user input into `execSync(\`python -c "${pyCmd}"\`)` on `/api/wardrobe/add`.
* **Stored XSS:** `index.html:681-727` and `staff.html:1080-1097` inject product names, rationales, SKUs, and image URLs directly into `innerHTML` without HTML escaping.
* **Port 5000 & CORS:** `api.py:574` binds `0.0.0.0:5000` (`""`) with zero authentication; both `api.py:202` and `server.js:64` set `Access-Control-Allow-Origin: *`.
* **Secrets & Git History:** `.env` is excluded by `.gitignore:2` and verified absent from git history (`git log --all -- .env` empty). No hardcoded API keys found in code. Keys present in `.env`: `REMOVEBG_API_KEY`, `UNSPLASH_ACCESS_KEY`, `PEXELS_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`. However, `data/users.json` (containing `aashi@example.com` and hashes) and user activity JSONs were committed in `c763949..e808d02` (staged for deletion locally, still in git history). `api.py:28` also overwrites process env vars with `.env`.
* **Reliability & Rate Limits:**
  * `api.py:575` uses single-threaded `HTTPServer` — a single slow Gemini Vision retry (`tools/item_tagger.py:800-837` sleeps `4s + 8s` synchronously) or Open-Meteo retry (`tools/weather.py:40` up to 3×15s = ~48s) blocks all requests.
  * `server.js:4117, 4130` proxies `/api/staff/*` and `/api/weather` with no fetch timeout.
  * `tools/item_tagger.py:170-171` defaults `DEFAULT_MODEL` to `"gemini-3.5-flash"` and `FALLBACK_MODEL` to `"gemini-3-flash-preview"` (overridden to `"gemini-2.5-flash"` only when called via `services/staff_catalog.py:69`).
  * `server.js:4089` masks Python downtime as HTTP 200 `success: true` without `outfit_options`, causing `index.html:594` to falsely tell customers *"No In-Stock Matches Available"* instead of a service error. `staff.html:1099` fails silently (`console.warn`) if inventory fails to load.
* **Dependencies (`npm audit` & Python):**
  * `npm audit` reported **9 vulnerabilities: 1 critical (`proxy-addr`), 5 high (`body-parser`, `nanoid`, `postcss`, `source-map-js`), 3 moderate (`esbuild`/`vite`, `protobufjs`, `qs`)**.
  * `pip-audit` is **not installed** in the environment (`pip-audit: command not found` — Python CVEs **unverified**).
  * Unused/dev-only dependencies: `vite` (`^5.2.11`), `streamlit` (`requirements.txt:5`), and `body-parser` (redundant with Express 4.19 `express.json()`).

---

### Step 5: Quality, Test Coverage & Code Hygiene

* **Full Test Run (`python -m pytest tests/ -v`):** **87 passed in 20.58s** (`EXIT:0`). Note: 6 `@pytest.mark.network` tests executed live against Open-Meteo/Gemini (skipped if offline via `tests/conftest.py:55-59`); `test_staff_review.py` & `test_shop_inventory.py` mutate and clean up live `wardrobe.db` / `data/*.json` instead of isolated temp DBs.
* **Uncovered Areas:**
  * **Zero automated tests** for `server.js` (Express routes, `/recommend` proxy & fallback, 100 KB upload limit, static exposure, auth/hashing).
  * **Zero automated tests** for `index.html` and `staff.html` frontend JS/DOM (root `verify_customer_browser_scenarios.py` is standalone/unwired to pytest and tests `:5000` JSON).
  * **Zero HTTP tests** for `api.py` staff endpoints (`/api/staff/upload-image`, `/api/staff/tag-image`, `/api/staff/save-product`, `/api/staff/products`, `/api/weather`).
  * **Zero tests** for authentication, authorization, path traversal, concurrent SQLite/JSON writes, or multi-shop isolation.
* **Dead Code, Duplicate Logic & Root Clutter:**
  * Dead code: `create_stylist_llm()` (`agents/stylist_agent.py:202`), `unsplash_helper.js` (unimported), `vite.config.js` (hardcoded user-specific `C:/Users/Aashi/...` path), `server.js:89-111` startup file-deletion snippet, `server.js:121, 639` hardcoded `INSP_BRAIN_DIR` path, `legacy/*.html` + legacy routes in `server.js` (3,000+ lines).
  * Duplicate logic: `.env` manual parser duplicated in `start.js:15-33`, `api.py:20-28`, `server.js:35-56`, `resolve_images.js:11-30`, `test_gemini.js:5-24`; season/size parsing duplicated in `tools/wardrobe.py:20-33`, `services/staff_catalog.py:164-212, 248-266`, `agents/stylist_agent.py:234-243`; item serialization duplicated in `api.py:57-71, 81-95` and `stylist_agent.py:260-278`.
  * Root clutter: 40+ files at repo root (`scratch_*.js/py`, `verify_*.py`, `test_build.js`, `test_gemini.*`, `test_node_out.txt`, `resolve_log.txt`, `recommendation_error_log.txt`, `fetch_unsplash_ids.py`, `generate_dataset.py`, `run_generator.py`, `pexels_*`, `unsplash_*`, `inspiration_dataset.js`, `validation_batch.md`, `task.md`).

**Suggested Folder Structure:**
```text
Moda/
├── apps/
│   ├── web/                # Express server (server.js -> split routes/middleware/proxy)
│   │   └── public/         # index.html, staff.html, static assets (NEVER repo root!)
│   └── ai-service/         # Python FastAPI/Flask or ThreadingHTTPServer (api.py, graph.py)
│       ├── agents/
│       ├── services/
│       └── tools/
├── db/                     # Migrations / Postgres schema / seed scripts (setup_db.py)
├── data/                   # Seed JSON only (no runtime PII/logs)
├── tests/
│   ├── python/             # pytest suite using tmp_path isolated DBs
│   └── node/               # Express + Playwright E2E tests
├── scripts/                # Dev/seed utilities (archived or deleted scratch files)
└── docs/                   # user-guide.md, rollout-plan.md
```

---

### Step 6: Deployment & Legal

* **Missing Production Artifacts:**
  * No `Dockerfile`, `docker-compose.yml`, or `.dockerignore`.
  * No CI workflow (`.github/workflows/*`).
  * No deployment config (`Procfile`, `render.yaml`, `fly.toml`, systemd/PM2, TLS/reverse proxy).
  * Express (`server.js`) lacks `/health` or `/ready`; `api.py:315` `/health` returns static `{"status": "ok"}` without checking SQLite or dependencies.
  * No structured logging, log rotation, or request correlation IDs (`print`/`console.log` + root `recommendation_error_log.txt`).
  * No `LICENSE` file in repository.
* **Image Sources & Commercial Licensing Flags:**
  * **Unsplash (`unsplash_helper.js:342,346,498`):** Unimported dead code, but still in repo — uses undocumented `unsplash.com/napi/search/photos` with spoofed browser `User-Agent` (violates Unsplash Terms) and deprecated `source.unsplash.com`.
  * **Pexels (`pexels_helper.js`, `pexels_search_cache.json`):** Active only on legacy `/api/inspiration` (`server.js:594`); Pexels license allows commercial use without attribution but forbids compiling photos into a competing stock/lookbook service or implying model endorsement; hotlinks `images.pexels.com` CDN directly.
  * **Remove.bg (`server.js:979-1004`):** Active on legacy `/api/wardrobe/add` — free tier is non-commercial/low-res; commercial store usage requires a paid plan and third-party image processing disclosure.
  * **Hardcoded external/local images (`server.js:1080`, `data/planner.json:27`, `public/uploads/*`, `test_images/*`):** `lh3.googleusercontent.com/aida-public/...` URLs and local/test garment images lack documented commercial rights or provenance.

---

## 3. Findings Table

| ID | Area | Severity | Evidence (`file:line`) | Recommended Fix | Effort |
|---|---|---|---|---|---|
| F-01 | Auth & Access Control | **Blocker** | `api.py:216-435,574`; `server.js:75,4106`; `index.html:206,386,420` | Add staff authentication (session cookie/JWT + RBAC) protecting `/staff` and `/api/staff/*`; bind Python `:5000` to `127.0.0.1` + require shared internal service token; remove `/staff` links from customer `index.html`. | **M** |
| F-02 | Static File Exposure | **Blocker** | `server.js:67` (`app.use(express.static(__dirname))`) | Remove `express.static(__dirname)`; serve only an explicit `public/` directory (excluding `data/`, `wardrobe.db`, `*.py`, `*.js`). | **S** |
| F-03 | Path Traversal / Arbitrary Write | **Blocker** | `api.py:405-416`; `api.py:254-267` | Sanitize upload filenames with `os.path.basename` + UUID naming, enforce extension/MIME/PIL checks and max size, and validate `realpath` stays inside `public/uploads/`. | **S** |
| F-04 | Broken Staff Photo Upload | **Blocker** | `staff.html:860-872`; `server.js:65,4106` | Switch `/api/staff/upload-image` to `multipart/form-data` via Multer (with extension `fileFilter` + 5 MB cap) or raise JSON limit appropriately and stream to Python. | **S** |
| F-05 | Hallucination & Stock Bypass | **Blocker** | `server.js:4041-4057,4089-4099`; `api.py:76,99-107,507`; `agents/wardrobe_agent.py:220` | Delete hardcoded fallback items in `server.js`; return real HTTP `503` on backend failure; enforce `in_stock_only=True` in `parse_outfit_from_text` & `wardrobe_agent`; return `None` for unmatched DB items. | **S** |
| F-06 | Missing Edit / Restock / Delete | **Blocker** | `staff.html:727-750`; `services/staff_catalog.py:105,237`; `tools/wardrobe.py:157` | Add `PUT/PATCH /api/staff/products/:id` and `DELETE/archive` endpoints + inline stock/price/tag editing UI in `staff.html` (supporting `is_update=True`). | **M** |
| F-07 | Concurrency & Blocking I/O | **High** | `api.py:575` (`HTTPServer`); `services/staff_catalog.py:279-348`; `server.js:735` | Replace `HTTPServer` with `ThreadingHTTPServer` or FastAPI/Uvicorn; enable SQLite WAL mode + busy timeout; stop dual-writing JSON flat files at runtime. | **M** |
| F-08 | Legacy Command Injection & Weak Auth | **High** | `server.js:1112` (`execSync`); `server.js:747,753,757,842-951` | Disable/remove legacy `/api/wardrobe/*`, `/api/auth/*`, `/api/test-verification-flow`, and `legacy/*.html` before pilot; if kept, replace `execSync` with parameterized IPC, use `scrypt`/`argon2` + `timingSafeEqual` + signed sessions. | **M** |
| F-09 | Stored XSS in Frontend | **High** | `index.html:681-727`; `staff.html:1080-1097` | Escape all dynamic fields (`name`, `rationale`, `product_id`, `image`) or build DOM nodes via `textContent` instead of raw `innerHTML` interpolation. | **S** |
| F-10 | Size-Level Stock & Filters | **High** | `setup_db.py:55-56`; `index.html:273-292`; `data/inventory.json` | Track stock per size (e.g. `product_variants` table: `sku, size, stock_qty`) and let shoppers filter by size & department/gender (`Men`/`Women`/`Unisex`). | **M** |
| F-11 | `requirements.txt` & Env Bugs | **High** | `requirements.txt:1-7`; `api.py:28`; `tools/item_tagger.py:170-171` | Add `google-genai`, `Pillow`, `pytest` to `requirements.txt`; stop overwriting OS env vars in `api.py:28`; align `DEFAULT_MODEL` (`gemini-2.5-flash`) & `FALLBACK_MODEL`. | **S** |
| F-12 | Open CORS & Proxy Timeouts | **High** | `api.py:202`; `server.js:64,4117,4130`; `tools/weather.py:40` | Restrict CORS to configured origins; add `AbortController` timeouts to `/api/staff/*` and `/api/weather` proxies; cap `weather.py` worst-case retry latency under proxy timeout. | **S** |
| F-13 | Error States & UI Mismatches | **Medium** | `server.js:4089`; `index.html:594`; `staff.html:945-954,1099`; `staff_catalog.py:78` | Show explicit error UI when Python is down; display alert on `/api/staff/products` load failure; align `70%` review threshold and apply `.needs-review-input` class to low-confidence fields. | **S** |
| F-14 | Hardcoded Store City & Paths | **Medium** | `index.html:467,519`; `api.py:273,446`; `vite.config.js:18-19`; `server.js:121` | Move store city/name to shop config/`.env`; remove hardcoded `C:/Users/Aashi/...` paths from `vite.config.js` and `server.js`. | **S** |
| F-15 | Dependency CVEs (`npm audit`) | **Medium** | `package.json:14-21`; `package-lock.json` | Run `npm audit fix` (and evaluate `vite` removal or upgrade to v8+); install `pip-audit` in CI to scan Python deps. | **S** |
| F-16 | Test Coverage & DB Isolation | **Medium** | `tests/test_staff_review.py:37-67`; `server.js`; `index.html`; `staff.html` | Use temporary SQLite DB fixture in `tests/conftest.py`; add Node/Express integration tests and Playwright UI tests for upload, auth, and stock guards. | **M** |
| F-17 | Dead Code, Clutter & Docs Drift | **Medium** | `agents/stylist_agent.py:202`; `unsplash_helper.js`; root `scratch_*`/`verify_*`; `README.md` | Remove scratch/legacy files, quarantine or delete ThreadTheory routes, update `README.md` to reflect deterministic stylist + real structure, or wire Gemini ranking safely with ID allowlist. | **M** |
| F-18 | Missing Ops, CI, Logging & License | **Medium** | Repo root (no `Dockerfile`, `.github/`, `LICENSE`); `server.js`; `api.py:315` | Add `Dockerfile` + `docker-compose.yml`, GitHub Actions CI (`pytest` + Node tests + `pip-audit`), Express `/health` + deep DB check, structured JSON logging, and `LICENSE`. | **M** |
| F-19 | Multi-Tenancy Architecture | **Medium** | `setup_db.py:43-59`; `wardrobe.db`; `data/inventory.json` | Migrate from SQLite + JSON to PostgreSQL with `shop_id` foreign keys and row/query-level tenant isolation (required only when onboarding ≥2 shops). | **L** |
| F-20 | Third-Party Image Licensing | **Low** | `unsplash_helper.js:342,498`; `pexels_helper.js`; `server.js:979,1080` | Delete `unsplash_helper.js`; disable Pexels/legacy `lh3` URLs in shop mode; ensure shop uses only store-owned product photos and paid commercial Remove.bg plan if enabled. | **S** |

---

## 4. "Must Fix Before First Shop Pilot" (Ordered by Priority)

1. **Remove `express.static(__dirname)` (F-02)** — Immediately stop serving `wardrobe.db`, `data/users.json`, and source files publicly (`server.js:67`).
2. **Patch upload path traversal & file validation (F-03)** — Sanitize filenames, restrict extensions/MIME/PIL validity, enforce size limits, and sanitize `/uploads/*` reads (`api.py:254-267, 405-416`).
3. **Fix >100 KB photo upload failure (F-04)** — Switch `/api/staff/upload-image` to Multer `multipart/form-data` or raise JSON body limit (`server.js:65`, `staff.html:865`).
4. **Lock down `/staff`, `/api/staff/*`, and `:5000` with authentication (F-01)** — Add staff login + session/JWT, bind Python `:5000` to `127.0.0.1` with an internal API key, and remove `/staff` links from customer `index.html`.
5. **Eliminate hallucination & out-of-stock bypasses (F-05)** — Remove hardcoded fallback items in `server.js:4041-4057, 4089-4099`, enforce `in_stock_only=True` in `api.py:76` and `wardrobe_agent.py:220`, and return `None` for unmatched items in `api.py:99-107`.
6. **Add product edit, stock update & archive/delete in Staff Portal (F-06)** — Staff must be able to decrement stock when items sell and fix mistakes without editing SQLite manually.
7. **Disable or delete legacy ThreadTheory endpoints & `legacy/*.html` (F-08, F-17)** — Removes command injection (`server.js:1112`), weak auth/IDOR (`server.js:807-951`), and exposed personal-closet routes.
8. **Switch `api.py` to concurrent server + SQLite WAL + fix Express error states (F-07, F-12, F-13)** — Prevents one Gemini Vision retry from freezing the store tablet and stops masking outages as *"No In-Stock Matches Available"*.
9. **Fix XSS in `index.html` & `staff.html` and fix `requirements.txt` (F-09, F-11)** — Escape rendered strings and ensure clean deployment from `requirements.txt`.
10. **Clean seed data & add shop location config (F-10/partial, F-14)** — Remove test artifact `MODA-9471` from `data/inventory.json`, align seed taxonomy values, and make store city configurable.

---

## 5. "Can Wait Until After Pilot"

* **Multi-tenancy (`shop_id` + PostgreSQL migration) (F-19):** Not needed for a single-shop pilot, provided single-shop SQLite runs in WAL mode without JSON dual-writes.
* **Per-size stock inventory & POS barcode integration (F-10):** Desirable for scale; for a 1-shop pilot, staff can manage total stock manually if edit/restock is built, or add size-level stock in v1.1.
* **Customer QR code look-sharing, fitting-room call button, & idle kiosk timer:** Valuable UX upgrades once core styling and stock accuracy are validated on the shop floor.
* **True Gemini LLM stylist re-ranking / natural-language rationale generation (`stylist_agent.py:202`):** Deterministic rule-based `generate_outfit_options` is safer and faster for pilot Day 1; LLM re-ranking (strictly constrained to verified `product_id`s) can follow.
* **Dockerization, full CI/CD pipeline, and `vite` cleanup (F-18, F-17):** Helpful for repeatable rollout to Shop #2+, whereas Shop #1 can run locally or on a single managed VM with process supervision (`pm2`/systemd) + `/health` monitoring.

---

## 6. Two-Week Pilot-Readiness Action Plan

### Week 1: Security Lockdown, Upload Fix & Guard Integrity
* **Days 1–2 (Security & Surface Reduction):**
  * Move `index.html`, `staff.html`, and assets into `public/`; remove `express.static(__dirname)` (`server.js:67`).
  * Strip/quarantine legacy ThreadTheory routes (`server.js:542-3931`), `legacy/*.html`, `unsplash_helper.js`, and root `scratch_*`/`verify_*` clutter.
  * Bind `api.py` to `127.0.0.1:5000` with a required `X-Internal-Token` header; restrict CORS to the shop origin.
  * Run `npm audit fix` and pin `google-genai`, `Pillow`, `pytest` in `requirements.txt`.
* **Days 3–4 (Staff Auth & Photo Upload Fix):**
  * Implement staff authentication (hashed admin/staff credentials in env/DB, HTTP-only signed session cookie) protecting `/staff` and `/api/staff/*`; remove `/staff` links from `index.html`.
  * Refactor `/api/staff/upload-image` to use Multer `multipart/form-data` with MIME/extension/PIL checks and 5 MB limit; sanitize filenames with UUIDs and enforce `realpath` containment in `api.py`.
* **Day 5 (Hallucination & Error-State Hardening):**
  * Remove `server.js:4041-4057, 4089-4099` hardcoded fallback outfits; surface proper `503` error banners in `index.html`.
  * Fix `api.py:76, 99-107` and `wardrobe_agent.py:220` so out-of-stock or unmatched items can never slip through.
  * Escape all dynamic DOM output in `index.html` and `staff.html` (XSS fix).

### Week 2: Inventory Lifecycle, Reliability, Testing & Pilot Dry-Run
* **Days 6–7 (Staff Inventory CRUD & Concurrency):**
  * Upgrade `api.py` from `HTTPServer` to `ThreadingHTTPServer` (or FastAPI + Uvicorn) and enable SQLite `PRAGMA journal_mode=WAL;`.
  * Add `PUT /api/staff/products/:id` and `DELETE /api/staff/products/:id` (or archive flag) + inline stock increment/decrement & edit modal in `staff.html`.
  * Highlight `<70%` Needs Review form inputs in `staff.html` using `.needs-review-input` and enforce consistent `0.70` threshold.
* **Days 8–9 (Shop Polish, Ops & Tests):**
  * Make store city configurable via `.env`; add `/health` endpoint in Express checking Python + SQLite connectivity; add structured JSON request logging.
  * Isolate `pytest` tests to a temporary SQLite DB (`tmp_path`), add Express integration tests (auth, upload size/traversal, `/recommend` failure mode), and verify `npm audit` + `pip-audit`.
  * Clean `data/inventory.json` (remove `MODA-9471` test upload, normalize taxonomy fields, re-seed `wardrobe.db`).
* **Day 10 (Pre-Pilot Dress Rehearsal):**
  * Deploy to staging/shop tablet, test camera upload of 10 real garments, verify out-of-stock toggle immediately hides items from `index.html`, test Python-offline error UI, and sign off against `docs/rollout-plan.md` go-live criteria.
