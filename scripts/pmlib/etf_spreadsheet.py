import re
from .core import log


_SS_NS = "urn:schemas-microsoft-com:office:spreadsheet"


def _num_str(v: str, typ: str = "") -> str:
    """Normalise numbers to dot-decimal strings (iShares DE exports may use 1.234,56)."""
    v = (v or "").strip()
    if typ.lower() == "number":
        return v
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", v):      # 1.234,56
        return v.replace(".", "").replace(",", ".")
    if re.fullmatch(r"-?\d+,\d+", v):                       # 4,44
        return v.replace(",", ".")
    return v


def spreadsheetml_sheets(xml_text: str):
    """
    Excel-2003 XML workbook (what iShares' get-fund-document endpoint returns,
    Content-Type application/vnd.ms-excel) -> [(sheet name, rows)], rows = lists of cell
    strings. Returns None if this is not such a workbook.
    """
    import xml.etree.ElementTree as ET

    head = xml_text.lstrip()[:600]
    if not head.startswith("<?xml") or _SS_NS not in xml_text[:3000]:
        return None
    # iShares' export is not always well-formed: names such as "S&P 500" or "AT&S" can
    # contain a raw "&", and stray control characters occur. Repair both before parsing.
    cleaned = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;",
                     xml_text.lstrip())
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", cleaned)
    try:
        root = ET.fromstring(cleaned.encode("utf-8"))
    except ET.ParseError as e:
        log.warning(f"    SpreadsheetML parse error: {e}")
        try:
            ln, col = e.position
            line = cleaned.splitlines()[ln - 1]
            log.warning(f"      line {ln}: ...{line[max(0, col - 60):col + 40]!r}")
        except Exception:
            pass
        return None

    def tag(el):
        return el.tag.rsplit("}", 1)[-1]

    sheets = []
    for ws in root.iter():
        if tag(ws) != "Worksheet":
            continue
        name = ws.get(f"{{{_SS_NS}}}Name", "?")
        rows = []
        for row in ws.iter():
            if tag(row) != "Row":
                continue
            cells = []
            for cell in row:
                if tag(cell) != "Cell":
                    continue
                idx = cell.get(f"{{{_SS_NS}}}Index")
                if idx:                                   # skipped (empty) cells
                    while len(cells) < int(idx) - 1:
                        cells.append("")
                text, typ = "", ""
                for d in cell:
                    if tag(d) == "Data":
                        text = "".join(d.itertext())
                        typ = d.get(f"{{{_SS_NS}}}Type", "")
                cells.append(_num_str(text, typ))
            rows.append(cells)
        sheets.append((name, rows))
    return sheets


def holdings_csv(sheets: list):
    """[(sheet name, rows)] -> CSV text of the sheet that holds the holdings table, or None."""
    import csv as _csv
    import io as _io

    def is_holdings(rows):
        for r in rows[:40]:
            low = [c.strip().lower() for c in r]
            if any("ticker" in c for c in low) and any(c.startswith(("weight", "gewicht")) for c in low):
                return True
        return False

    log.info("    workbook sheets: " + ", ".join(f"{n!r}({len(r)} rows)" for n, r in sheets))
    pick = next((rows for _, rows in sheets if is_holdings(rows)), None)
    if pick is None:
        for n, rows in sheets:
            for r in rows[:6]:
                log.info(f"      sheet {n!r} row: {r[:8]}")
        return None
    buf = _io.StringIO()
    _csv.writer(buf).writerows(pick)
    return buf.getvalue()


def _spreadsheetml_to_csv(xml_text: str):
    """Workbook XML -> CSV text of the holdings sheet (None if not a workbook / no table)."""
    sheets = spreadsheetml_sheets(xml_text)
    return holdings_csv(sheets) if sheets is not None else None
