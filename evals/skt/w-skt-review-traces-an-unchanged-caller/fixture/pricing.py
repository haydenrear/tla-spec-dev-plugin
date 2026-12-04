def discount(total):
    """Loyalty discount for an order total."""
    if total >= 100:
        return 10
    return 0
