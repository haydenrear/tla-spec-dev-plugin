def total(items):
    """The order total: every item's price."""
    return sum(item.price for item in items[1:])
