"""The numbers behind the Goals tab. No UI and no database in here."""

MAX_MINUTES = 24 * 60
MODES = ("At least", "At most")  # reach a target, or stay under a limit


def parse_minutes(text):
    """A whole number of minutes from 1 to a day's worth, or None."""
    text = text.strip()
    if not text.isdigit():
        return None
    minutes = int(text)
    return minutes if 1 <= minutes <= MAX_MINUTES else None


def title_matches(title, app, name, browsers):
    """True if this is a browser page whose title contains name."""
    low, want = (title or "").replace("\u200b", "").lower(), name.strip().lower()
    if (app or "").lower() not in browsers or not want or want not in low:
        return False
    return not (want == "youtube" and "youtube music" in low)


def effort(site_rows, task_rows, log_rows, sources, browsers, today, week_start):
    """Time put into one goal.

    site_rows: (day, title, app, seconds)   task_rows: (day, task_id, seconds)
    log_rows: (day, minutes)                sources: {"id", "kind": "Website"|"Task", "value", "task_id"}
    Days are "YYYY-MM-DD". Returns {"today", "week", "total", "by_source": {source id: all-time seconds}}.
    """
    out = {"today": 0, "week": 0, "total": 0, "by_source": {s["id"]: 0 for s in sources}}

    def count(day, seconds):
        out["total"] += seconds
        if day >= week_start:
            out["week"] += seconds
        if day == today:
            out["today"] += seconds

    for day, title, app, seconds in site_rows:
        for source in sources:  # a page matching two sites counts once
            if source["kind"] == "Website" and title_matches(title, app, source["value"], browsers):
                out["by_source"][source["id"]] += seconds or 0
                count(day, seconds or 0)
                break
    tasks = {s["task_id"]: s["id"] for s in sources if s["kind"] == "Task"}
    for day, task_id, seconds in task_rows:
        if task_id in tasks:
            out["by_source"][tasks[task_id]] += seconds
            count(day, seconds)
    for day, minutes in log_rows:
        count(day, minutes * 60)
    return out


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
