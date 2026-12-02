SUPPORTED = {"EUR", "USD"}


def charge(total, currency):
    if currency not in SUPPORTED:
        raise ValueError(f"unsupported currency {currency}")
    return {"charged": total, "currency": currency}
