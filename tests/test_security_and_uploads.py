"""Tests for F-01, F-02, F-03, F-05, and F-11."""

import base64
import io
import os
import re
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import api


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _internal_headers() -> dict:
    return {"X-Internal-Token": os.environ.get("INTERNAL_API_TOKEN", "")}


@pytest.fixture
def api_server(monkeypatch):
    if not os.environ.get("INTERNAL_API_TOKEN"):
        monkeypatch.setenv("INTERNAL_API_TOKEN", "test-internal-token-12345")
    port = _get_free_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), api.LangGraphAPIHandler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def _make_valid_png_bytes(size=(16, 16), color=(255, 0, 0)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format="PNG")
    return buf.getvalue()


def _post_json(url: str, payload: dict, headers: dict = None):
    import requests
    return requests.post(url, json=payload, headers=headers or _internal_headers(), timeout=10)


# ---------------------------------------------------------------------------
# F-01: Python API requires X-Internal-Token on every endpoint
# ---------------------------------------------------------------------------

def test_f01_python_endpoints_require_internal_token(api_server):
    import requests

    for path in ("/health", "/api/staff/products", "/api/weather"):
        r_no_tok = requests.get(f"{api_server}{path}", timeout=5)
        assert r_no_tok.status_code == 401, f"GET {path} without token returned {r_no_tok.status_code}"

        r_bad_tok = requests.get(f"{api_server}{path}", headers={"X-Internal-Token": "wrong-token"}, timeout=5)
        assert r_bad_tok.status_code == 401, f"GET {path} with wrong token returned {r_bad_tok.status_code}"

    for path in ("/recommend", "/api/staff/upload-image", "/api/staff/save-product"):
        r_no_tok = requests.post(f"{api_server}{path}", json={}, timeout=5)
        assert r_no_tok.status_code == 401, f"POST {path} without token returned {r_no_tok.status_code}"

    r_ok = requests.get(f"{api_server}/health", headers=_internal_headers(), timeout=5)
    assert r_ok.status_code == 200


# ---------------------------------------------------------------------------
# F-02: index.html and staff.html moved into public/ and served by api.py
# ---------------------------------------------------------------------------

def test_f02_html_files_in_public_and_served(api_server):
    import requests

    assert os.path.exists(os.path.join(ROOT_DIR, "public", "index.html"))
    assert os.path.exists(os.path.join(ROOT_DIR, "public", "staff.html"))
    assert not os.path.exists(os.path.join(ROOT_DIR, "index.html"))
    assert not os.path.exists(os.path.join(ROOT_DIR, "staff.html"))

    r_idx = requests.get(f"{api_server}/", headers=_internal_headers(), timeout=5)
    assert r_idx.status_code == 200
    assert "Moda" in r_idx.text

    r_staff = requests.get(f"{api_server}/staff", headers=_internal_headers(), timeout=5)
    assert r_staff.status_code == 200
    assert "Staff Cataloging" in r_staff.text


# ---------------------------------------------------------------------------
# F-03: Upload validation, UUID naming, Pillow check, 5MB limit & traversal
# ---------------------------------------------------------------------------

def test_f03_upload_valid_image_uses_uuid_and_stays_in_uploads(api_server):
    png_bytes = _make_valid_png_bytes()
    b64 = base64.b64encode(png_bytes).decode("ascii")
    uploads_dir = os.path.realpath(os.path.join(ROOT_DIR, "public", "uploads"))

    res = _post_json(
        f"{api_server}/api/staff/upload-image",
        {"filename": "../../sneaky_name.png", "image_base64": f"data:image/png;base64,{b64}"},
    )
    try:
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["success"] is True

        saved_filename = data["filename"]
        assert re.fullmatch(r"[0-9a-f]{32}\.png", saved_filename), f"Expected UUID filename, got {saved_filename}"
        saved_path = os.path.realpath(data["image_path"])
        assert os.path.commonpath([uploads_dir, saved_path]) == uploads_dir
        assert os.path.exists(saved_path)
    finally:
        for stray in (
            os.path.join(ROOT_DIR, "sneaky_name.png"),
            res.json().get("image_path") if res.ok else None,
        ):
            if stray and os.path.exists(stray):
                try:
                    os.remove(stray)
                except OSError:
                    pass


def test_f03_upload_rejects_disallowed_extension(api_server):
    png_bytes = _make_valid_png_bytes()
    b64 = base64.b64encode(png_bytes).decode("ascii")

    for bad_name in ["evil.html", "payload.svg", "script.py", "doc.txt"]:
        res = _post_json(
            f"{api_server}/api/staff/upload-image",
            {"filename": bad_name, "image_base64": b64},
        )
        assert res.status_code == 400, f"Expected 400 for {bad_name}, got {res.status_code}"
        assert res.json().get("success") is False


def test_f03_upload_rejects_non_image_payload_with_valid_extension(api_server):
    fake_bytes = b"not actually a png file <script>alert(1)</script>"
    b64 = base64.b64encode(fake_bytes).decode("ascii")

    res = _post_json(
        f"{api_server}/api/staff/upload-image",
        {"filename": "fake.png", "image_base64": b64},
    )
    assert res.status_code == 400
    assert res.json().get("success") is False


def test_f03_upload_rejects_over_5mb(api_server):
    oversized = b"\x89PNG\r\n\x1a\n" + (b"0" * (5 * 1024 * 1024 + 1024))
    b64 = base64.b64encode(oversized).decode("ascii")

    res = _post_json(
        f"{api_server}/api/staff/upload-image",
        {"filename": "huge.png", "image_base64": b64},
    )
    assert res.status_code in (400, 413), f"Expected 400/413 for >5MB upload, got {res.status_code}"
    assert res.json().get("success") is False


def test_f03_get_uploads_blocks_path_traversal(api_server):
    host_port = api_server.replace("http://", "")
    host, port_str = host_port.split(":")
    token = os.environ.get("INTERNAL_API_TOKEN", "")
    for traversal_path in [
        "/uploads/../wardrobe.db",
        "/uploads/../../server.js",
        "/uploads/%2e%2e/%2e%2e/server.js",
        "/uploads/..\\..\\server.js",
    ]:
        with socket.create_connection((host, int(port_str)), timeout=5) as sock:
            req = (
                f"GET {traversal_path} HTTP/1.1\r\n"
                f"Host: {host_port}\r\n"
                f"X-Internal-Token: {token}\r\n"
                f"Connection: close\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            resp = sock.recv(4096).decode("utf-8", errors="replace")
        status_line = resp.splitlines()[0]
        assert any(code in status_line for code in ("400", "403", "404")), (
            f"Traversal {traversal_path} returned unexpected status: {status_line}"
        )


# ---------------------------------------------------------------------------
# F-05: Strict in_stock_only=True and None for unmatched items
# ---------------------------------------------------------------------------

def test_f05_parse_outfit_returns_none_for_unmatched_and_out_of_stock():
    # Unmatched item must return None, NOT a dict with id=None
    markdown_hallucinated = (
        "### 👔 Recommended Outfit\n"
        "- **Top:** NonExistent Hallucinated Gold Jacket\n"
        "- **Dress:** Crimson Silk Evening Maxi Dress\n"  # MODA-0024 has stock_quantity = 0 in wardrobe.db
    )
    parsed = api.parse_outfit_from_text(markdown_hallucinated, wardrobe_items=[])
    assert parsed["top"] is None, f"Unmatched item must be None, got {parsed['top']}"
    assert parsed["dress"] is None, f"Zero-stock DB item must NOT be matched, got {parsed['dress']}"


def test_f05_wardrobe_agent_ignores_llm_in_stock_false():
    from agents import wardrobe_agent

    fake_ai_msg = MagicMock()
    fake_ai_msg.tool_calls = [{
        "name": "fetch_wardrobe_inventory",
        "args": {"category": "dress", "in_stock_only": False},
    }]
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = fake_ai_msg

    fake_summary = MagicMock()
    fake_summary.content = "Checked inventory."

    with patch.object(wardrobe_agent, "create_wardrobe_llm", return_value=fake_llm), \
         patch.object(wardrobe_agent, "ChatGoogleGenerativeAI") as mock_chat:
        mock_chat.return_value.invoke.return_value = fake_summary
        res = wardrobe_agent.run_wardrobe_agent("something mysterious xqz999")

    returned_ids = [it.get("product_id") for it in res.get("wardrobe_items", [])]
    assert "MODA-0024" not in returned_ids, "Out-of-stock MODA-0024 must never be returned even if LLM passes in_stock_only=False"
    for it in res.get("wardrobe_items", []):
        assert int(it.get("stock_quantity", 0)) > 0


# ---------------------------------------------------------------------------
# F-11: requirements.txt completeness & api.py does not overwrite os.environ
# ---------------------------------------------------------------------------

def test_f11_requirements_contains_required_packages():
    req_path = os.path.join(ROOT_DIR, "requirements.txt")
    with open(req_path, "r", encoding="utf-8") as f:
        lines = [line.strip().lower() for line in f if line.strip() and not line.strip().startswith("#")]

    pkg_names = [re.split(r"[<>=!~\[]", line, maxsplit=1)[0].strip() for line in lines]
    for required in ("google-genai", "pillow", "pytest"):
        assert required in pkg_names, f"Missing '{required}' in requirements.txt"


def test_f11_api_load_env_does_not_overwrite_existing_env(monkeypatch):
    sentinel = "PRESERVED_SENTINEL_KEY_VALUE"
    monkeypatch.setenv("GEMINI_API_KEY", sentinel)
    api._load_env_file()
    assert os.environ.get("GEMINI_API_KEY") == sentinel


# ---------------------------------------------------------------------------
# F-07: ThreadingHTTPServer, SQLite WAL mode, busy timeout & atomic JSON writes
# ---------------------------------------------------------------------------

def test_f07_threading_server_and_sqlite_wal_mode(tmp_path):
    import inspect
    import tools.wardrobe as wardrobe_tool
    import services.staff_catalog as staff_catalog

    # api.py uses ThreadingHTTPServer
    src = inspect.getsource(api.run_api_server)
    assert "ThreadingHTTPServer" in src

    # SQLite connection uses WAL mode and busy_timeout
    conn = wardrobe_tool.get_db_connection()
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.close()
    assert str(mode).lower() == "wal"
    assert int(timeout_ms) >= 5000

    # Atomic JSON write creates target cleanly without leftover temp files
    target = str(tmp_path / "atomic_test.json")
    staff_catalog._atomic_write_json(target, [{"ok": True}])
    assert os.path.exists(target)
    leftovers = [f for f in os.listdir(tmp_path) if f.startswith(".tmp_")]
    assert leftovers == []


def test_tests_are_isolated_from_real_wardrobe_db():
    import tools.wardrobe as wardrobe_tool
    real_db = os.path.realpath(os.path.join(ROOT_DIR, "wardrobe.db"))
    active_db = os.path.realpath(wardrobe_tool.DB_PATH)
    assert active_db != real_db, "Tests must use an isolated temporary DB, not real wardrobe.db"


# ---------------------------------------------------------------------------
# F-06: PATCH edit, stock update, DELETE soft-archive & recommendation exclusion
# ---------------------------------------------------------------------------

def test_f06_edit_stock_update_and_archive_via_api(api_server):
    import requests
    from services.staff_catalog import save_staff_product
    from tools.wardrobe import get_wardrobe_items, get_product_by_id
    from agents.stylist_agent import generate_outfit_options

    # 1. Create a unique product in isolated temp DB
    created = save_staff_product({
        "name": "Phase3 Edit Archive Shirt",
        "product_id": "MODA-P3-EDIT-001",
        "category": "Top",
        "subcategory": "Shirt",
        "color": "Blue",
        "pattern": "Solid",
        "formality": "Smart Casual",
        "season": ["All Season"],
        "price": 1599,
        "available_sizes": ["M", "L"],
        "stock_quantity": 3,
        "image": "/uploads/blue_shirt.jpeg",
        "needs_review": True,
    })
    prod_id = created["id"]

    # 2. PATCH edit price, stock, and tags
    patch_res = requests.patch(
        f"{api_server}/api/staff/products/{prod_id}",
        headers=_internal_headers(),
        json={
            "price": 1999,
            "stock_quantity": 5,
            "pattern": "Striped",
            "formality": "Formal",
        },
        timeout=5,
    )
    assert patch_res.status_code == 200, patch_res.text
    updated = patch_res.json()["product"]
    assert updated["price"] == 1999.0
    assert updated["stock_quantity"] == 5
    assert updated["pattern"] == "Striped"
    assert updated["formality"] == "Formal"
    assert updated["needs_review"] == 0

    # 3. Quick stock_delta update (-1 and -4 -> 0 stock)
    delta_res = requests.patch(
        f"{api_server}/api/staff/products/{prod_id}",
        headers=_internal_headers(),
        json={"stock_delta": -5},
        timeout=5,
    )
    assert delta_res.status_code == 200, delta_res.text
    assert delta_res.json()["product"]["stock_quantity"] == 0

    # Zero-stock item is excluded from active recommendation queries & stylist
    in_stock_ids = {i["product_id"] for i in get_wardrobe_items(in_stock_only=True)}
    assert "MODA-P3-EDIT-001" not in in_stock_ids

    # Restore stock to 4, verify it becomes eligible
    restock_res = requests.patch(
        f"{api_server}/api/staff/products/{prod_id}",
        headers=_internal_headers(),
        json={"stock_delta": 4},
        timeout=5,
    )
    assert restock_res.status_code == 200
    assert restock_res.json()["product"]["stock_quantity"] == 4
    in_stock_ids = {i["product_id"] for i in get_wardrobe_items(in_stock_only=True)}
    assert "MODA-P3-EDIT-001" in in_stock_ids

    # 4. DELETE (soft archive)
    del_res = requests.delete(
        f"{api_server}/api/staff/products/{prod_id}",
        headers=_internal_headers(),
        timeout=5,
    )
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["product"]["is_archived"] == 1

    # Soft-archived row still exists in DB, but is excluded from active catalog & all recommendations
    db_row = get_product_by_id(prod_id)
    assert db_row is not None and db_row["is_archived"] == 1

    active_catalog_ids = {i["product_id"] for i in get_wardrobe_items(in_stock_only=False)}
    assert "MODA-P3-EDIT-001" not in active_catalog_ids

    # Even if passed directly to generate_outfit_options, archived item is excluded
    opts, is_notice, _ = generate_outfit_options(
        "Formal - Looking for Top",
        weather_data={"city": "Vadodara", "temperature": 26.0, "weather": "Clear"},
        wardrobe_items=[db_row],
    )
    assert opts == []
    assert is_notice is True

    # Also excluded from parse_outfit_from_text
    parsed = api.parse_outfit_from_text("- **Top:** Phase3 Edit Archive Shirt", wardrobe_items=[db_row])
    assert parsed["top"] is None

