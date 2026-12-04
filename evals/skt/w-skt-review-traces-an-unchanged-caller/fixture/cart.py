from pricing import discount


def price(total):
    """What the customer pays."""
    return total * (1 - discount(total))
