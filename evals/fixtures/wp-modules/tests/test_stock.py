from src.stock import available


def test_unknown_article_has_no_stock():
    assert available("Z-9") == 0
