from pricing import discount


def test_large_orders_get_a_discount():
    assert discount(150) > 0
