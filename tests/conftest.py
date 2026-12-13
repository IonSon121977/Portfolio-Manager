import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
FIXTURES = Path(__file__).resolve().parent / "fixtures"


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_health_file(tmp_path, monkeypatch):
    """Tests must never write docs/data/health.json (every script's main() reports to it)."""
    from pmlib import health
    monkeypatch.setattr(health, "HEALTH_F", tmp_path / "health.json")
