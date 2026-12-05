"""`from shared import ...` keeps working after the split into pmlib/."""
import ast
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def names_imported_from_shared():
    names = set()
    for f in SCRIPTS.glob("*.py"):
        if f.name == "shared.py":
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module == "shared":
                names |= {a.name for a in n.names}
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "shared":
                names.add(n.attr)
    return sorted(names)


@pytest.mark.parametrize("name", names_imported_from_shared())
def test_shared_exports(name):
    import shared
    assert hasattr(shared, name), f"shared.{name} is missing"


def test_every_script_imports():
    import importlib
    for mod in ("price_digest", "intelligence", "saturday_summary", "fundamentals",
                "market_sentiment", "macro_calendar", "refresh_etf_holdings"):
        importlib.import_module(mod)


def test_no_module_is_big_again():
    """shared.py was 2,400 lines. Keep every module small; split new code into its own module."""
    too_big = {f.name: len(f.read_text(encoding="utf-8").splitlines())
               for f in list((SCRIPTS / "pmlib").glob("*.py")) + [SCRIPTS / "shared.py"]
               if len(f.read_text(encoding="utf-8").splitlines()) > 400}
    assert not too_big, f"split these modules: {too_big}"
