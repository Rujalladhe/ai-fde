def not_connected(name: str, payload: dict) -> dict:
    """Integration without credentials: say so plainly, show what would have been sent."""
    return {"ok": False, "not_connected": True, "integration": name, "would_send": payload}
