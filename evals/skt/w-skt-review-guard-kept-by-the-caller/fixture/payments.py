LEDGER = []


def charge(amount):
    """Record a charge against the account."""
    LEDGER.append(amount)
    return len(LEDGER)
