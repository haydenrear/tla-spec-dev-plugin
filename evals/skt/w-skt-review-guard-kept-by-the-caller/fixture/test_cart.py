import pytest

from cart import checkout


def test_an_empty_order_is_not_charged():
    with pytest.raises(ValueError):
        checkout(0)
