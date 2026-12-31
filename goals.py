"""The numbers behind the Goals tab. No UI and no database in here."""

MAX_MINUTES = 24 * 60
KINDS = ("Website", "Task", "Custom")
MODES = ("At least", "At most")  # reach a target, or stay under a limit


def parse_minutes(text):
    """A whole number of minutes from 1 to a day's worth, or None."""
    text = text.strip()
    if not text.isdigit():
        return None
    minutes = int(text)
    return minutes if 1 <= minutes <= MAX_MINUTES else None


def site_seconds(rows, name, browsers):
    """Time on browser pages whose title contains name. rows are (title, app, seconds)."""
    want = name.strip().lower()
    total = 0
    for title, app, seconds in rows:
        low = (title or "").replace("\u200b", "").lower()
        if (app or "").lower() not in browsers or want not in low:
            continue
        if want == "youtube" and "youtube music" in low:
            continue
        total += seconds or 0
    return total


def progress(seconds, target_minutes, mode):
    """(share of the bar filled, status text, "good" | "bad" | "")."""
    target = target_minutes * 60
    share = min(seconds / target, 1.0)
    left = max(0, -(-(target - seconds) // 60))  # minutes, rounded up
    if mode == "At most":
        if seconds > target:
            return share, f"Over by {max(1, int(seconds - target) // 60)}m", "bad"
        return share, f"{left}m left before the limit", ""
    if seconds >= target:
        return share, "Reached", "good"
    return share, f"{left}m to go", ""
