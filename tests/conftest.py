"""Pytest configuration and fixtures for the Moda test suite.

Provides:
1. Session-level automatic creation and seeding of `wardrobe.db` from `data/inventory.json`
   (reuses setup_db.py) so tests run cleanly on fresh clones without manual setup.
2. Registration and dynamic handling of the 'network' marker: tests marked with @pytest.mark.network
   skip cleanly if an internet connection to external services (e.g. Open-Meteo) is unavailable.
"""

import os
import sys
import socket
import pytest

# Ensure root repository directory is at the front of sys.path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from setup_db import init_wardrobe_db


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers",
        "network: marks tests that require external network access (e.g. Open-Meteo weather lookup)",
    )


@pytest.fixture(scope="session", autouse=True)
def ensure_wardrobe_database():
    """Ensure wardrobe.db exists and is seeded with inventory.json before running any tests."""
    init_wardrobe_db(force_reseed=False)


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
