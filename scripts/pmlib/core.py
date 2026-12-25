import os


"""
core.py -- logging, file paths, config and JSON helpers.
Everything else in pmlib imports from here; this module imports nothing from pmlib except
holdings.py, which itself imports nothing from pmlib (so there is no import cycle).
"""

import json
import logging
import math
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("portfolio")

from .holdings import apply_holdings, strip_for_saving   # noqa: E402

# -- PATHS --------------------------------------------------------------------
ROOT       = Path(__file__).resolve().parent.parent.parent      # repo root
CONFIG_F   = ROOT / "portfolio_config.json"
DATA_DIR   = ROOT / "docs" / "data"
ALERTS_F   = DATA_DIR / "alerts.json"
SNAPSHOT_F = DATA_DIR / "snapshot.json"
INTEL_F    = DATA_DIR / "intelligence.json"
RATINGS_F  = DATA_DIR / "ratings_history.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# -- CONFIG -------------------------------------------------------------------
DEFAULT_CONFIG = {
    "portfolio": {"stocks": [], "etfs": []},
    "alerts": {
        "movement_threshold_pct": 3.0,
        "email_enabled": True,
        "email_from": "",
        "email_password": "",
        "email_to": "",
    },
    "last_prices": {}
}


def _sort_tickers(cfg: dict) -> None:
    """Alphabetical everywhere: the file used to list the owned stocks first, which gave them away."""
    for kind in ("stocks", "etfs"):
        rows = cfg.get("portfolio", {}).get(kind)
        if rows:
            rows.sort(key=lambda h: (h.get("ticker") or "").upper())
    for key in ("last_prices", "last_closes"):
        if cfg.get(key):
            cfg[key] = dict(sorted(cfg[key].items()))


def load_config() -> dict:
    if CONFIG_F.exists():
        cfg = json.loads(CONFIG_F.read_text())
        for k, v in DEFAULT_CONFIG.items():
            cfg.setdefault(k, v)
            if isinstance(v, dict):
                for kk, vv in v.items():
                    cfg[k].setdefault(kk, vv)
        env_map = {
            "EMAIL_FROM":     ("alerts", "email_from"),
            "EMAIL_PASSWORD": ("alerts", "email_password"),
            "EMAIL_TO":       ("alerts", "email_to"),
        }
        for env_var, (section, key) in env_map.items():
            if os.environ.get(env_var):
                cfg[section][key] = os.environ[env_var]
        # share counts: HOLDINGS secret (falls back to the file while the secret is missing)
        apply_holdings(cfg, os.environ.get("HOLDINGS"))
        _sort_tickers(cfg)
        return cfg
    cfg = DEFAULT_CONFIG.copy()
    save_config(cfg)
    return cfg


def save_config(cfg: dict):
    safe = json.loads(json.dumps(cfg))
    _sort_tickers(safe)
    if os.environ.get("GITHUB_ACTIONS"):
        # load_config() fills these from the EMAIL_* GitHub Secrets. Never write them back:
        # portfolio_config.json is committed to a public repo.
        safe["alerts"]["email_password"] = ""
        safe["alerts"]["email_from"]     = ""
        safe["alerts"]["email_to"]       = ""
    # share counts from the HOLDINGS secret are never written back (public repo)
    strip_for_saving(safe, bool(os.environ.get("GITHUB_ACTIONS")))
    CONFIG_F.write_text(json.dumps(safe, indent=2))


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return default


def _finite(obj):
    """NaN / Infinity -> None: Yahoo sometimes returns them and they are not valid JSON."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(v) for v in obj]
    return obj


def save_json(path: Path, data):
    """Always valid JSON, written in one step (a killed run never leaves half a file)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(_finite(data), indent=2, default=str))
    os.replace(tmp, path)
