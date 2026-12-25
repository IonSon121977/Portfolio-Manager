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
    from pmlib import private_file
    monkeypatch.setattr(private_file, "PRIVATE_F", tmp_path / "private.json")


@pytest.fixture(autouse=True)
def _no_yahoo_calls(request, monkeypatch):
    """Tests must not call Yahoo: every yfinance web request is refused and fails the test,
    naming the URL (the code under test often catches the error, so it is checked here)."""
    import curl_cffi.requests as cr
    calls = []

    def refuse(self, method, url, *a, **k):
        calls.append(str(url)[:100])
        raise OSError("network access in a test: " + str(url)[:100])
    monkeypatch.setattr(cr.Session, "request", refuse)
    yield
    assert not calls, "test called Yahoo (stub it): " + ", ".join(sorted(set(calls)))
