from app.service import OrderService


def test_place_returns_validation_marker():
    service = OrderService(store={})

    assert service.place("A1") == "validate:A1"
