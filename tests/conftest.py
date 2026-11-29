"""Pytest configuration and fixtures for the Moda test suite.

Provides:
1. Session-level isolated temporary SQLite database and JSON mirrors (never touches real wardrobe.db or data/*.json).
2. Registration and dynamic handling of the 'network' marker: tests marked with @pytest.mark.network
   skip cleanly if an internet connection to external services (e.g. Open-Meteo) is unavailable.
"""

import os
import sys
import shutil
import socket
import pytest

# Ensure root repository directory is at the front of sys.path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers",
        "network: marks tests that require external network access (e.g. Open-Meteo weather lookup)",
    )


@pytest.fixture(scope="session", autouse=True)
def ensure_wardrobe_database(tmp_path_factory):
    """Isolate all tests to a temporary SQLite DB and temporary JSON mirrors."""
    tmp_dir = tmp_path_factory.mktemp("moda_test_data")
    temp_db = str(tmp_dir / "wardrobe.db")
    temp_inv_json = str(tmp_dir / "inventory.json")
    temp_wardrobe_json = str(tmp_dir / "wardrobe.json")

    real_inv = os.path.join(ROOT_DIR, "data", "inventory.json")
    real_wardrobe = os.path.join(ROOT_DIR, "data", "wardrobe.json")
    if os.path.exists(real_inv):
        shutil.copy2(real_inv, temp_inv_json)
    if os.path.exists(real_wardrobe):
        shutil.copy2(real_wardrobe, temp_wardrobe_json)

    os.environ["MODA_DB_PATH"] = temp_db
    os.environ["MODA_INVENTORY_JSON_PATH"] = temp_inv_json
    os.environ["MODA_WARDROBE_JSON_PATH"] = temp_wardrobe_json

    import setup_db
    import tools.wardrobe as wardrobe_tool
    import services.staff_catalog as staff_catalog

    setup_db.DB_PATH = temp_db
    setup_db.INVENTORY_JSON_PATH = temp_inv_json
    wardrobe_tool.DB_PATH = temp_db
    staff_catalog.DB_PATH = temp_db
    staff_catalog.INVENTORY_JSON_PATH = temp_inv_json
    staff_catalog.WARDROBE_JSON_PATH = temp_wardrobe_json

    setup_db.init_wardrobe_db(force_reseed=True)
    return temp_db


_network_available = None


def is_network_available() -> bool:
    """Check if external internet / Open-Meteo is reachable."""
    if os.getenv("MODA_OFFLINE_TEST", "").strip() in ("1", "true", "True"):
        return False
    global _network_available
    if _network_available is None:
        try:
            sock = socket.create_connection(("open-meteo.com", 443), timeout=3.0)
            sock.close()
            _network_available = True
        except (socket.timeout, OSError):
            _network_available = False
    return _network_available


def pytest_runtest_setup(item):
    """Cleanly skip tests marked with 'network' if external connection is not reachable."""
    if "network" in item.keywords:
        if not is_network_available():
            pytest.skip("Test requires internet access (Open-Meteo unreachable)")
