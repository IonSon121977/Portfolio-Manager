from pmlib.etf_ssga import parse_ssga_rows


def test_ssga_rows_comma_decimals_and_cash():
    rows = [
        ["Fund Name", "SPDR MSCI World"],
        ["Security Name", "ISIN", "Percent of Fund"],
        ["APPLE INC", "US0378331005", "4,5"],
        ["MICROSOFT CORP", "US5949181045", 3.25],
        ["USD CASH", "CASH", "0,1"],
        [None, None, None],
    ]
    h = parse_ssga_rows(rows)
    assert h == [
        {"ticker": "US0378331005", "name": "APPLE INC", "weight_pct": 4.5},
        {"ticker": "US5949181045", "name": "MICROSOFT CORP", "weight_pct": 3.25},
    ]
