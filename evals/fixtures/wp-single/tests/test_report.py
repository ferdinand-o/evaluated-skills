from src.report import rows


def test_rows_have_month_and_revenue():
    assert all(set(row) == {"monat", "umsatz"} for row in rows())
