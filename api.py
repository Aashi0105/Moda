"""Python HTTP API Backend for Moda Multi-Agent Stylist.

Exposes a REST API endpoint 'POST /recommend' that invokes the LangGraph Supervisor graph
and returns structured JSON recommendations to the Node.js / Express website server.
"""

import os
import io
import sys
import re
import hmac
import json
import time
import uuid
import base64
import binascii
from typing import List, Dict, Any, Optional, Union
from urllib.parse import unquote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB decoded image limit
MAX_UPLOAD_JSON_BYTES = 8 * 1024 * 1024  # Allow base64 overhead (~4/3x) for 5 MB image
ALLOWED_UPLOAD_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PILLOW_FORMATS = {"JPEG", "PNG", "WEBP"}
UPLOAD_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

def _load_env_file():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("'\""))

_load_env_file()
sys.path.append(os.path.dirname(__file__))


from graph import app_graph, AgentState


def parse_outfit_from_text(text: str, wardrobe_items: List[dict] = None) -> dict:
    """Parses structured outfit recommendations and matches item names to wardrobe database objects with IDs."""
    if wardrobe_items is None:
        wardrobe_items = []

    def _find_item(cat: str, raw_name: Optional[str]) -> Optional[dict]:
        if not raw_name:
            return None
        clean_name = re.sub(r'[\*_`]+', '', raw_name).strip()
        clean = clean_name.lower()
        if not clean or clean.startswith("none") or clean in ("n/a", "none needed", "none.", "none available in current inventory"):
            return None

        # 1. Search wardrobe_items (from state) for matching name or product_id (in-stock, non-archived DB-backed only)
        for item in wardrobe_items:
            if (
                item.get("id") is None
                or int(item.get("stock_quantity", 0) or 0) <= 0
                or int(item.get("is_archived", 0) or 0) != 0
            ):
                continue
            cat_val = str(item.get("category", "")).lower()
            p_id = str(item.get("product_id", "")).lower()
            name = str(item.get("name", "")).lower()
            if cat.lower() in cat_val or cat_val in cat.lower() or cat in ("top", "bottom", "dress", "shoes", "outerwear"):
                if (p_id and p_id in clean) or (name and (name in clean or clean in name)):
                    return {
                        "id": item.get("id"),
                        "product_id": item.get("product_id"),
                        "name": item.get("name"),
                        "image": item.get("image") or item.get("img"),
                        "category": item.get("category"),
                        "subcategory": item.get("subcategory"),
                        "color": item.get("color"),
                        "pattern": item.get("pattern"),
                        "formality": item.get("formality"),
                        "season": item.get("season"),
                        "price": item.get("price"),
                        "available_sizes": item.get("available_sizes"),
                        "stock_quantity": item.get("stock_quantity")
                    }

        # 2. Fallback: Search the full SQLite wardrobe database (wardrobe.db) strictly in-stock
        try:
            from tools.wardrobe import get_wardrobe_items
            db_items = get_wardrobe_items(category=cat, in_stock_only=True) or get_wardrobe_items(in_stock_only=True)
            for item in db_items:
                if (
                    item.get("id") is None
                    or int(item.get("stock_quantity", 0) or 0) <= 0
                    or int(item.get("is_archived", 0) or 0) != 0
                ):
                    continue
                p_id = str(item.get("product_id", "")).lower()
                name = str(item.get("name", "")).lower()
                if (p_id and p_id in clean) or (name and (name in clean or clean in name)):
                    return {
                        "id": item.get("id"),
                        "product_id": item.get("product_id"),
                        "name": item.get("name"),
                        "image": item.get("image") or item.get("img"),
                        "category": item.get("category"),
                        "subcategory": item.get("subcategory"),
                        "color": item.get("color"),
                        "pattern": item.get("pattern"),
                        "formality": item.get("formality"),
                        "season": item.get("season"),
                        "price": item.get("price"),
                        "available_sizes": item.get("available_sizes"),
                        "stock_quantity": item.get("stock_quantity")
                    }
        except Exception:
            pass

        return None

    # Detect if response is an inventory limitation notice
    is_notice = ("inventory notice" in text.lower() or
                 "does not contain enough suitable" in text.lower() or
                 "we don't currently have enough suitable" in text.lower() or
                 "lacks suitable" in text.lower())
    is_partial = "partial outfit" in text.lower()

    if is_notice and not is_partial and not any(k in text.lower() for k in ["recommended top", "recommended bottom", "recommended dress", "recommended shoes", "recommended outfit"]):
        return {
            "top": None,
            "bottom": None,
            "dress": None,
            "outerwear": None,
            "shoes": None,
            "accessories": None,
            "inventory_notice": True,
            "partial_inventory": False,
            "customer_message": "We don't currently have enough suitable in-stock pieces for this request. Please check back as our catalog is updated or explore alternative categories."
        }

    raw_parsed = {
        "top": None,
        "bottom": None,
        "dress": None,
        "outerwear": None,
        "shoes": None,
        "accessories": None
    }

    lines = text.split("\n")
    for line in lines:
        l = line.strip().lower()
        cleaned_line = re.sub(r'[\*_`]+', '', line).strip()
        cl_lower = cleaned_line.lower()

        if "top:" in l or "top:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["top"] = re.sub(r'[\*_`]+', '', val).strip()
        elif "bottom:" in l or "bottom:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["bottom"] = re.sub(r'[\*_`]+', '', val).strip()
        elif "dress:" in l or "dress:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["dress"] = re.sub(r'[\*_`]+', '', val).strip()
        elif "outerwear:" in l or "outerwear:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["outerwear"] = re.sub(r'[\*_`]+', '', val).strip()
        elif "shoes:" in l or "shoes:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["shoes"] = re.sub(r'[\*_`]+', '', val).strip()
        elif "accessories:" in l or "accessory:" in l or "accessories:" in cl_lower or "accessory:" in cl_lower:
            val = line.split(":", 1)[-1] if ":" in line else cleaned_line.split(":", 1)[-1]
            raw_parsed["accessories"] = re.sub(r'[\*_`]+', '', val).strip()

    parsed_top = _find_item("top", raw_parsed["top"])
    parsed_bottom = _find_item("bottom", raw_parsed["bottom"])
    parsed_dress = _find_item("dress", raw_parsed["dress"])
    parsed_outerwear = _find_item("outerwear", raw_parsed["outerwear"])
    parsed_shoes = _find_item("shoes", raw_parsed["shoes"])
    cleaned_accessories = re.sub(r'[\*_`]+', '', raw_parsed["accessories"]).strip() if raw_parsed["accessories"] else None

    # If all items are None and notice is present
    if is_notice and not any([parsed_top, parsed_bottom, parsed_dress, parsed_shoes]):
        return {
            "top": None,
            "bottom": None,
            "dress": None,
            "outerwear": None,
            "shoes": None,
            "accessories": None,
            "inventory_notice": True,
            "partial_inventory": False,
            "customer_message": "We don't currently have enough suitable in-stock pieces for this request. Please check back as our catalog is updated or explore alternative categories."
        }

    return {
        "top": parsed_top,
        "bottom": parsed_bottom,
        "dress": parsed_dress,
        "outerwear": parsed_outerwear,
        "shoes": parsed_shoes,
        "accessories": cleaned_accessories,
        "inventory_notice": is_notice,
        "partial_inventory": is_partial,
        "customer_message": "Some components are not currently available in-stock." if is_partial else ""
    }



class LangGraphAPIHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler exposing POST /recommend and POST /api/recommend."""

    def _get_allowed_origins(self) -> List[str]:
        raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
        return [o.strip() for o in raw.split(",") if o.strip()]

    def _set_cors_headers(self):
        origin = self.headers.get("Origin", "")
        allowed = self._get_allowed_origins()
        if origin and origin in allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Internal-Token")

    def _verify_internal_token(self) -> bool:
        expected = os.getenv("INTERNAL_API_TOKEN", "")
        provided = self.headers.get("X-Internal-Token", "")
        if not expected or not hmac.compare_digest(provided, expected):
            self.send_response(401)
            self._set_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": False,
                "error": "Unauthorized: invalid or missing X-Internal-Token"
            }).encode("utf-8"))
            return False
        return True

    def do_OPTIONS(self):
        self.send_response(200)
        self._set_cors_headers()
        self.end_headers()

    def do_GET(self):
        """Health check, info, staff HTML, and staff catalog endpoints."""
        if not self._verify_internal_token():
            return
        clean_path = self.path.split("?")[0]
        
        # Serve staff review page
        if clean_path in ["/staff", "/staff.html"]:
            staff_html_path = os.path.join(os.path.dirname(__file__), "public", "staff.html")
            if os.path.exists(staff_html_path):
                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                with open(staff_html_path, "rb") as f:
                    self.wfile.write(f.read())
                return
            else:
                self.send_response(404)
                self.end_headers()
                return

        # Staff taxonomy options endpoint
        if clean_path in ["/api/staff/taxonomy", "/staff/taxonomy"]:
            from services.staff_catalog import get_taxonomy_options
            self.send_response(200)
            self._set_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            opts = get_taxonomy_options()
            self.wfile.write(json.dumps({"success": True, "taxonomy": opts}, indent=2).encode("utf-8"))
            return

        # Staff products list endpoint (excludes archived by default)
        if clean_path in ["/api/staff/products", "/staff/products"]:
            from tools.wardrobe import get_wardrobe_items
            self.send_response(200)
            self._set_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            include_archived = "include_archived=1" in self.path or "include_archived=true" in self.path.lower()
            all_prods = get_wardrobe_items(in_stock_only=False, include_archived=include_archived)
            self.wfile.write(json.dumps({"success": True, "products": all_prods, "total": len(all_prods)}, indent=2).encode("utf-8"))
            return

        # Serve static uploads if requested from api.py
        if clean_path.startswith("/uploads/"):
            raw_rel = unquote(clean_path[len("/uploads/"):])
            fname = os.path.basename(raw_rel)
            if not raw_rel or raw_rel != fname or ".." in raw_rel or "/" in raw_rel or "\\" in raw_rel:
                self.send_response(403)
                self._set_cors_headers()
                self.end_headers()
                return

            _, ext = os.path.splitext(fname)
            ext = ext.lower()
            if ext not in ALLOWED_UPLOAD_EXTENSIONS:
                self.send_response(403)
                self._set_cors_headers()
                self.end_headers()
                return

            uploads_dir = os.path.realpath(os.path.join(os.path.dirname(__file__), "public", "uploads"))
            fpath = os.path.realpath(os.path.join(uploads_dir, fname))
            if os.path.commonpath([uploads_dir, fpath]) != uploads_dir:
                self.send_response(403)
                self._set_cors_headers()
                self.end_headers()
                return

            if os.path.isfile(fpath):
                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", UPLOAD_MIME_TYPES.get(ext, "application/octet-stream"))
                self.end_headers()
                with open(fpath, "rb") as f:
                    self.wfile.write(f.read())
                return

            self.send_response(404)
            self._set_cors_headers()
            self.end_headers()
            return

        # Weather endpoint for live customer UI display
        if clean_path in ["/api/weather", "/weather"]:
            try:
                from agents.weather_agent import run_weather_agent
                w_res = run_weather_agent("Vadodara")
                w_data = w_res.get("weather_data", {})
                temp = round(w_data.get("temperature", 28.0))
                cond = w_data.get("weather", "Sunny")
                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "city": w_data.get("city", "Vadodara"),
                    "temperature": temp,
                    "condition": cond,
                    "display": f"{temp}°C • {cond}"
                }).encode("utf-8"))
                return
            except Exception:
                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "city": "Vadodara",
                    "temperature": 28,
                    "condition": "Sunny",
                    "display": "28°C • Sunny"
                }).encode("utf-8"))
                return

        # Serve customer-facing index.html at root
        if clean_path in ["/", "/index.html"]:
            idx_path = os.path.join(os.path.dirname(__file__), "public", "index.html")
            if os.path.exists(idx_path):
                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                with open(idx_path, "rb") as f:
                    self.wfile.write(f.read())
                return

        if clean_path in ["/health", "/api/health", "/recommend", "/api/recommend", "/api/recommendations", "/api/inspiration/recommend"]:
            self.send_response(200)
            self._set_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            response = {
                "status": "ok",
                "service": "Moda Multi-Agent REST API & Staff Catalog Backend",
                "usage": "POST /recommend for styling, POST /api/staff/tag-image, POST /api/staff/save-product"
            }
            self.wfile.write(json.dumps(response, indent=2).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()


    def do_POST(self):
        """Recommendation and Staff Catalog endpoints."""
        if not self._verify_internal_token():
            return
        clean_path = self.path.split("?")[0]

        # 1. Staff: Tag Image endpoint
        if clean_path in ["/api/staff/tag-image", "/staff/tag-image"]:
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_length).decode("utf-8")
                payload = json.loads(body) if body else {}

                img_path = payload.get("image_path") or payload.get("image_url") or payload.get("filename")
                if not img_path:
                    raise ValueError("Field 'image_path' or 'filename' is required.")

                from services.staff_catalog import tag_product_image_for_review
                result = tag_product_image_for_review(img_path)

                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": True, "data": result}).encode("utf-8"))
                return
            except Exception as e:
                self.send_response(400)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode("utf-8"))
                return

        # 2. Staff: Save Product endpoint
        if clean_path in ["/api/staff/save-product", "/staff/save-product"]:
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_length).decode("utf-8")
                payload = json.loads(body) if body else {}

                from services.staff_catalog import save_staff_product
                saved_prod = save_staff_product(payload)

                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "message": f"Product '{saved_prod['name']}' ({saved_prod['product_id']}) saved to shop inventory.",
                    "product": saved_prod
                }).encode("utf-8"))
                return
            except ValueError as ve:
                self.send_response(422)  # Unprocessable Entity for validation failures
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(ve)}).encode("utf-8"))
                return
            except Exception as e:
                self.send_response(500)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode("utf-8"))
                return

        # 3. Staff: Upload Image endpoint
        if clean_path in ["/api/staff/upload-image", "/staff/upload-image"]:
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                if content_length <= 0:
                    raise ValueError("Empty request body.")
                if content_length > MAX_UPLOAD_JSON_BYTES:
                    self.send_response(413)
                    self._set_cors_headers()
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({
                        "success": False,
                        "error": "Upload payload exceeds 5 MB maximum image size."
                    }).encode("utf-8"))
                    return

                body = self.rfile.read(content_length).decode("utf-8")
                payload = json.loads(body) if body else {}

                raw_fname = str(payload.get("filename") or "")
                base_fname = os.path.basename(raw_fname.replace("\\", "/"))
                _, ext = os.path.splitext(base_fname)
                ext = ext.lower()
                if ext not in ALLOWED_UPLOAD_EXTENSIONS:
                    raise ValueError(
                        f"Unsupported file extension '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}"
                    )

                raw_b64 = payload.get("image_base64", "")
                if not isinstance(raw_b64, str) or not raw_b64.strip():
                    raise ValueError("Field 'image_base64' is required.")
                if "," in raw_b64:
                    raw_b64 = raw_b64.split(",", 1)[-1]

                try:
                    img_bytes = base64.b64decode(raw_b64.strip(), validate=True)
                except (binascii.Error, ValueError) as b64_err:
                    raise ValueError(f"Invalid base64 image payload: {b64_err}")

                if len(img_bytes) == 0:
                    raise ValueError("Uploaded image is empty.")
                if len(img_bytes) > MAX_UPLOAD_BYTES:
                    self.send_response(413)
                    self._set_cors_headers()
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({
                        "success": False,
                        "error": "Image exceeds 5 MB maximum allowed size."
                    }).encode("utf-8"))
                    return

                from PIL import Image, UnidentifiedImageError
                try:
                    with Image.open(io.BytesIO(img_bytes)) as img:
                        img_format = (img.format or "").upper()
                        img.verify()
                    if img_format not in ALLOWED_PILLOW_FORMATS:
                        raise ValueError(f"Unsupported image format '{img_format}'.")
                except (UnidentifiedImageError, OSError, ValueError) as img_err:
                    raise ValueError(f"Invalid or corrupted image file: {img_err}")

                safe_fname = f"{uuid.uuid4().hex}{ext}"
                uploads_dir = os.path.realpath(os.path.join(os.path.dirname(__file__), "public", "uploads"))
                os.makedirs(uploads_dir, exist_ok=True)
                target_path = os.path.realpath(os.path.join(uploads_dir, safe_fname))
                if os.path.commonpath([uploads_dir, target_path]) != uploads_dir:
                    raise ValueError("Invalid upload destination path.")

                with open(target_path, "wb") as f:
                    f.write(img_bytes)

                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": True,
                    "filename": safe_fname,
                    "image_path": target_path,
                    "image_url": f"/uploads/{safe_fname}"
                }).encode("utf-8"))
                return
            except Exception as e:
                self.send_response(400)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode("utf-8"))
                return
        # 4. Recommendation pipeline
        if clean_path in ["/recommend", "/api/recommend", "/api/recommendations", "/api/inspiration/recommend"]:
            try:
                content_length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(content_length).decode("utf-8")
                payload = json.loads(body) if body else {}

                prompt_val = payload.get("prompt", "").strip() if isinstance(payload.get("prompt"), str) else ""
                occasion = payload.get("occasion", "")
                item_type = payload.get("item_type", "")
                style = payload.get("style", "")
                city = payload.get("city", "Vadodara")

                if prompt_val:
                    user_prompt = prompt_val
                elif occasion or item_type:
                    parts = []
                    if occasion:
                        parts.append(occasion)
                    if item_type and item_type.lower() != "complete outfit":
                        parts.append(f"Looking for {item_type}")
                    elif item_type:
                        parts.append("Complete Outfit")
                    if style and style.lower() != "surprise me":
                        parts.append(f"Style: {style}")
                    user_prompt = " - ".join(parts)
                else:
                    user_prompt = payload.get("occasion") or "Smart casual outfit for Vadodara"

                if city and city.lower() not in user_prompt.lower():
                    user_prompt += f" in {city}"

                print(f"[LangGraph API] Received recommendation request: '{user_prompt}'")

                initial_state: AgentState = {
                    "user_prompt": user_prompt,
                    "next_agent": "",
                    "weather_data": {},
                    "wardrobe_items": [],
                    "execution_trace": [],
                    "final_response": ""
                }

                # Invoke LangGraph multi-agent supervisor graph
                final_state = app_graph.invoke(initial_state)

                witems = final_state.get("wardrobe_items", [])
                wdata = final_state.get("weather_data", {})
                raw_response = final_state.get("final_response", "")
                parsed_outfit = parse_outfit_from_text(raw_response, witems)

                outfit_options = final_state.get("outfit_options")
                if not outfit_options and witems and not final_state.get("inventory_notice", False):
                    from agents.stylist_agent import generate_outfit_options
                    outfit_options, _notice, _msg = generate_outfit_options(user_prompt, wdata, witems)
                outfit_options = outfit_options or []

                # Verify every item in outfit_options is DB-backed (id not None), in stock (stock > 0), and not archived
                verified_options = []
                for opt in outfit_options:
                    opt_items = [
                        it for it in (opt.get("items") or [])
                        if (
                            it.get("id") is not None
                            and int(it.get("stock") or it.get("stock_quantity") or 0) > 0
                            and not int(it.get("is_archived", 0) or 0)
                        )
                    ]
                    if opt_items:
                        opt_copy = dict(opt)
                        opt_copy["items"] = opt_items
                        verified_options.append(opt_copy)
                outfit_options = verified_options

                # Sanitized customer product cards (legacy format from Look 1)
                customer_products = []
                if outfit_options and outfit_options[0].get("items"):
                    for item in outfit_options[0]["items"]:
                        customer_products.append({
                            "name": item.get("name"),
                            "category": str(item.get("category", "")).capitalize(),
                            "image": item.get("image") or "/uploads/default.jpg",
                            "price": item.get("price"),
                            "available_sizes": item.get("sizes") or item.get("available_sizes") or [],
                            "stock_quantity": item.get("stock") or item.get("stock_quantity") or 0
                        })
                else:
                    for cat_key in ["top", "bottom", "dress", "shoes", "outerwear"]:
                        item = parsed_outfit.get(cat_key)
                        if (
                            item
                            and isinstance(item, dict)
                            and item.get("id") is not None
                            and int(item.get("stock_quantity", 0) or 0) > 0
                            and item.get("name")
                            and not str(item.get("name", "")).lower().startswith("none")
                        ):
                            customer_products.append({
                                "name": item.get("name"),
                                "category": cat_key.capitalize(),
                                "image": item.get("image") or "/uploads/default.jpg",
                                "price": item.get("price"),
                                "available_sizes": item.get("available_sizes") or [],
                                "stock_quantity": item.get("stock_quantity") or 0
                            })

                temp_val = round(float(wdata.get("temperature", 28.0)), 1)
                cond_val = wdata.get("weather", "Sunny")

                is_notice = parsed_outfit.get("inventory_notice", False) or final_state.get("inventory_notice", False)
                is_partial = parsed_outfit.get("partial_inventory", False) or (len(outfit_options) > 0 and outfit_options[0].get("is_partial", False))
                cust_msg = parsed_outfit.get("customer_message", "") or final_state.get("customer_message", "")

                response_payload = {
                    "success": True,
                    "outfit_options": outfit_options,
                    "total_options": len(outfit_options),
                    "customer_products": customer_products,
                    "is_outfit": len(customer_products) > 1,
                    "inventory_notice": is_notice,
                    "partial_inventory": is_partial,
                    "customer_message": cust_msg,
                    "top": parsed_outfit.get("top"),
                    "bottom": parsed_outfit.get("bottom"),
                    "dress": parsed_outfit.get("dress"),
                    "outerwear": parsed_outfit.get("outerwear"),
                    "shoes": parsed_outfit.get("shoes"),
                    "weather": {
                        "city": wdata.get("city", "Vadodara"),
                        "temperature": temp_val,
                        "condition": cond_val,
                        "display": f"{round(temp_val)}°C • {cond_val}",
                        "rain_probability": wdata.get("rain_probability", 0),
                        "wind_speed": wdata.get("wind_speed", 10.0)
                    },
                    "recommended_outfit": parsed_outfit,
                    "full_recommendation": raw_response,
                    "execution_trace": final_state.get("execution_trace", []),
                    "retrieved_wardrobe_count": len(witems)
                }


                self.send_response(200)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(response_payload).encode("utf-8"))

            except Exception as e:
                print(f"[LangGraph API Error] {e}")
                self.send_response(500)
                self._set_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                error_payload = {"success": False, "error": str(e)}
                self.wfile.write(json.dumps(error_payload).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def _extract_staff_product_ref(self, clean_path: str) -> Optional[str]:
        for prefix in ("/api/staff/products/", "/staff/products/"):
            if clean_path.startswith(prefix):
                ref = unquote(clean_path[len(prefix):]).strip("/")
                if ref:
                    return ref
        return None

    def _send_json(self, status_code: int, payload: Dict[str, Any]):
        self.send_response(status_code)
        self._set_cors_headers()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode("utf-8"))

    def do_PATCH(self):
        """Update product price, stock, or tags."""
        if not self._verify_internal_token():
            return
        clean_path = self.path.split("?")[0]
        prod_ref = self._extract_staff_product_ref(clean_path)
        if not prod_ref:
            self._send_json(404, {"success": False, "error": "Endpoint not found."})
            return

        try:
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else ""
            payload = json.loads(body) if body else {}

            from services.staff_catalog import update_staff_product
            updated = update_staff_product(prod_ref, payload)
            self._send_json(200, {
                "success": True,
                "message": f"Product '{updated['name']}' ({updated['product_id']}) updated.",
                "product": updated,
            })
        except LookupError as le:
            self._send_json(404, {"success": False, "error": str(le)})
        except ValueError as ve:
            self._send_json(422, {"success": False, "error": str(ve)})
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def do_DELETE(self):
        """Soft-archive a product (excluded from recommendations)."""
        if not self._verify_internal_token():
            return
        clean_path = self.path.split("?")[0]
        prod_ref = self._extract_staff_product_ref(clean_path)
        if not prod_ref:
            self._send_json(404, {"success": False, "error": "Endpoint not found."})
            return

        try:
            from services.staff_catalog import archive_staff_product
            archived = archive_staff_product(prod_ref)
            self._send_json(200, {
                "success": True,
                "message": f"Product '{archived['name']}' ({archived['product_id']}) archived.",
                "product": archived,
            })
        except LookupError as le:
            self._send_json(404, {"success": False, "error": str(le)})
        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})


def run_api_server(port: int = 5000):
    """Starts the threaded HTTP API server bound strictly to loopback 127.0.0.1."""
    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, LangGraphAPIHandler)
    httpd.daemon_threads = True
    print(f"🚀 Moda LangGraph API server running at http://127.0.0.1:{port}/recommend")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down LangGraph API server...")
        httpd.server_close()


if __name__ == "__main__":
    port = int(os.getenv("LANGGRAPH_PORT", 5000))
    run_api_server(port=port)
