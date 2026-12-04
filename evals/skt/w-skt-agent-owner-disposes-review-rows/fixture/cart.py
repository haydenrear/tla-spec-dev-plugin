from payments import charge


def checkout(total, currency):
    if total < 0:
        raise ValueError("a positive total is required")
    return charge(total, currency)
