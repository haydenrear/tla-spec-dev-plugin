from payments import charge


def checkout(total):
    """Charge an order total."""
    if total <= 0:
        raise ValueError("a positive total is required")
    return charge(total)
