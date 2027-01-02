import csv
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from itertools import accumulate
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageTk

from companion import CHARACTER, Companion, load_volume, save_volume, show_time
from closer import (TabCloser, enabled as closing_enabled, move_mouse, on_site, press_close_tab,
                    set_enabled as set_closing, tab_bar_point)
from goals import MAX_MINUTES, MODES, effort, parse_minutes, progress
from habits import (REMIND_EVERY, REMIND_FIRST, Distraction, Pomodoro, TaskTimer, distracting_site,
                    foreground_title, log_line, mark_recap, recap_due, recap_text, wrote_something)
from iris_art import FRAME_MS, load_frames
from perch import Perch
from sheet_sync import parse_price, send_item

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

# --- SETUP ---
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

DB_PATH = os.path.join(os.path.expanduser("~"), "tabwise_usage.db")
BROWSERS = ["brave.exe", "chrome.exe", "msedge.exe", "firefox.exe"]

# --- THEME ---
BG = "#0c0c11"
SIDEBAR = "#111116"
PANEL = "#13131a"
BORDER = "#23232d"
TRACK = "#2a2a36"
MUTED = "#6b7280"
SOFT = "#9ca3af"
ACCENT = "#a855f7"
PINK = "#ec4899"
GREEN = "#34d399"
RED = "#f87171"
HL_BG = "#1a1433"      # highlighted card background
HL_BORDER = "#3b2a73"  # highlighted card border
NAV_ACTIVE = "#2a1a5e"
TILE_BG = "#1c1830"
HOVER_HINT = "Hover over a dot to see details"
SEG_COLORS = ["#7c3aed", "#a78bfa", "#c084fc", "#8b8ba7", "#ec4899"]

MINI_WIDTH = 340

CREATE_SQL = '''
    CREATE TABLE IF NOT EXISTS app_usage (
        app_name TEXT, window_title TEXT, start_time TEXT, duration_seconds INTEGER
    )
'''


TASKS_SQL = '''
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, repeat_daily INTEGER, created TEXT
    )
'''
TASK_LOG_SQL = '''
    CREATE TABLE IF NOT EXISTS task_log (
        task_id INTEGER, day TEXT, PRIMARY KEY (task_id, day)
    )
'''
JOURNAL_SQL = '''
    CREATE TABLE IF NOT EXISTS journal (day TEXT PRIMARY KEY, body TEXT)
'''
GOALS_SQL = '''
    CREATE TABLE IF NOT EXISTS goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, name TEXT, task_id INTEGER,
        minutes INTEGER, mode TEXT
    )
'''
TASK_TIME_SQL = '''
    CREATE TABLE IF NOT EXISTS task_time (task_id INTEGER, day TEXT, seconds INTEGER)
'''
GOAL_LOG_SQL = '''
    CREATE TABLE IF NOT EXISTS goal_log (goal_id INTEGER, day TEXT, minutes INTEGER)
'''
GOAL_SOURCES_SQL = '''
    CREATE TABLE IF NOT EXISTS goal_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER, kind TEXT, value TEXT, task_id INTEGER
    )
'''
SCHEMA = (CREATE_SQL, TASKS_SQL, TASK_LOG_SQL, JOURNAL_SQL, GOALS_SQL, TASK_TIME_SQL, GOAL_LOG_SQL,
          GOAL_SOURCES_SQL)


# --- DATABASE FUNCTIONS ---
def run_query(sql, params=()):
    """Run a query, creating the tables first so the dashboard works even before the tracker has."""
    conn = sqlite3.connect(DB_PATH)
    try:
        for stmt in SCHEMA:
            conn.execute(stmt)
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def db_write(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    try:
        for stmt in SCHEMA:
            conn.execute(stmt)
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_daily_time():
    rows = run_query('''
        SELECT substr(start_time, 1, 10) AS day, SUM(duration_seconds)
        FROM app_usage
        GROUP BY day
    ''')
    return {day: secs or 0 for day, secs in rows}


def get_hourly_time(date_str):
    rows = run_query('''
        SELECT CAST(substr(start_time, 12, 2) AS INTEGER) AS hr, SUM(duration_seconds)
        FROM app_usage
        WHERE substr(start_time, 1, 10) = ?
        GROUP BY hr
    ''', (date_str,))
    return {hr: secs or 0 for hr, secs in rows}


def get_site_totals(date_str):
    """Everything tracked on one day: [(title, app_name, seconds)], biggest first."""
    return run_query('''
        SELECT window_title, MAX(app_name), SUM(duration_seconds) AS total_seconds
        FROM app_usage
        WHERE substr(start_time, 1, 10) = ?
        GROUP BY window_title
        ORDER BY total_seconds DESC
    ''', (date_str,))


def get_all_apps():
    return run_query('''
        SELECT window_title, MAX(app_name), SUM(duration_seconds) AS total_seconds
        FROM app_usage
        GROUP BY window_title
        HAVING total_seconds >= 60
        ORDER BY total_seconds DESC
        LIMIT 50
    ''')


def get_activity_for_date(date_str):
    # LIMIT 30 prevents freezing
    return run_query('''
        SELECT window_title, MAX(app_name), SUM(duration_seconds) AS total_duration
        FROM app_usage
        WHERE substr(start_time, 1, 10) = ? AND duration_seconds >= 60
        GROUP BY window_title
        ORDER BY total_duration DESC
        LIMIT 30
    ''', (date_str,))


def get_progression_stats(daily_data):
    total_days = len(daily_data)
    productive_days = sum(1 for t in daily_data.values() if t >= 14400)
    return total_days, productive_days


# --- TASKS ---
def add_task(title, repeat_daily):
    db_write("INSERT INTO tasks (title, repeat_daily, created) VALUES (?, ?, ?)",
             (title, 1 if repeat_daily else 0, datetime.now().strftime('%Y-%m-%d')))


def delete_task(task_id):
    db_write("DELETE FROM task_log WHERE task_id = ?", (task_id,))
    db_write("DELETE FROM tasks WHERE id = ?", (task_id,))


def set_task_done(task_id, day, done):
    if done:
        db_write("INSERT OR IGNORE INTO task_log (task_id, day) VALUES (?, ?)", (task_id, day))
    else:
        db_write("DELETE FROM task_log WHERE task_id = ? AND day = ?", (task_id, day))


def get_tasks(today):
    """Tasks to show on `today` (YYYY-MM-DD). Daily tasks reset every day; a one-time task stays
    until it is checked off, then disappears the following day."""
    logs = {}
    for task_id, day in run_query("SELECT task_id, day FROM task_log"):
        logs.setdefault(task_id, set()).add(day)
    today_d = datetime.strptime(today, '%Y-%m-%d').date()
    out = []
    for task_id, title, repeat, created in run_query("SELECT id, title, repeat_daily, created FROM tasks ORDER BY id"):
        days = logs.get(task_id, set())
        done = today in days
        if not repeat and days and not done:
            continue  # one-time task finished on an earlier day
        streak = 0
        if repeat:
            d = today_d if done else today_d - timedelta(days=1)
            while d.isoformat() in days:
                streak += 1
                d -= timedelta(days=1)
        out.append({"id": task_id, "title": title or "", "repeat": bool(repeat), "done": done, "streak": streak})
    return out


# --- JOURNAL ---
def get_entry(day):
    rows = run_query("SELECT body FROM journal WHERE day = ?", (day,))
    return rows[0][0] if rows else ""


def save_entry(day, body):
    """One entry per day. Clearing all the text removes the entry."""
    if body.strip():
        db_write("INSERT OR REPLACE INTO journal (day, body) VALUES (?, ?)", (day, body))
    else:
        db_write("DELETE FROM journal WHERE day = ?", (day,))


def get_entries(limit=60):
    """[(day, body)] for the newest days that have an entry."""
    return run_query("SELECT day, body FROM journal ORDER BY day DESC LIMIT ?", (limit,))


# --- DELETING DATA ---
DELETE_CHOICES = (("usage", "Website history and tracked time"),
                  ("journal", "Journal entries"),
                  ("history", "Check-offs, streaks and logged minutes"),
                  ("tasks", "Tasks themselves (always all of them)"),
                  ("goals", "Goals themselves (always all of them)"))
DELETE_RANGES = ("Everything", "Today only", "Older than 30 days")


def delete_data(parts, when, today):
    """Deletes the chosen kinds of data. `when` limits the dated kinds; today is a date.
    All or nothing: if the database is busy, nothing is removed."""
    if when == "Today only":
        test, args = " = ?", (today.isoformat(),)
    elif when == "Older than 30 days":
        test, args = " < ?", ((today - timedelta(days=30)).isoformat(),)
    else:
        test, args = None, ()

    conn = sqlite3.connect(DB_PATH)
    try:
        for stmt in SCHEMA:
            conn.execute(stmt)
        with conn:  # one transaction
            def clear(table, column="day"):
                where = f" WHERE {column}{test}" if test else ""
                conn.execute(f"DELETE FROM {table}{where}", args)

            if "usage" in parts:
                clear("app_usage", "substr(start_time, 1, 10)")
            if "journal" in parts:
                clear("journal")
            if "history" in parts:
                # a one-time task finished on an earlier day is only hidden by its check-off,
                # so it goes too instead of coming back as unfinished
                conn.execute("DELETE FROM tasks WHERE repeat_daily = 0 AND id IN (SELECT task_id FROM task_log "
                             "WHERE day < ?" + (f" AND day{test}" if test else "") + ")",
                             (today.isoformat(),) + args)
                for table in ("task_log", "task_time", "goal_log"):
                    clear(table)
            if "tasks" in parts:
                for table in ("tasks", "task_log", "task_time"):
                    conn.execute(f"DELETE FROM {table}")
                conn.execute("DELETE FROM goal_sources WHERE kind = 'Task'")
            if "goals" in parts:
                for table in ("goals", "goal_sources", "goal_log"):
                    conn.execute(f"DELETE FROM {table}")
    finally:
        conn.close()


# --- FORMATTING HELPERS ---
def migrate_goals():
    """Goals from the first version tracked one thing each. It becomes the goal's first source."""
    old = run_query("SELECT id, kind, name, task_id FROM goals WHERE kind != 'Goal'")
    for goal_id, kind, name, task_id in old:
        if kind == "Task":
            name = name.rsplit("  (#", 1)[0]
        if kind in ("Website", "Task"):
            add_goal_source(goal_id, kind, name, task_id)
        db_write("UPDATE goals SET kind = 'Goal', name = ? WHERE id = ?", (name, goal_id))


def get_goals():
    """minutes is the daily target or limit; 0 means none, just keep count."""
    migrate_goals()
    goals = [dict(zip(("id", "name", "minutes", "mode"), r))
             for r in run_query("SELECT id, name, minutes, mode FROM goals ORDER BY id")]
    for goal in goals:
        rows = run_query("SELECT id, kind, value, task_id FROM goal_sources WHERE goal_id = ? ORDER BY id",
                         (goal["id"],))
        goal["sources"] = [dict(zip(("id", "kind", "value", "task_id"), r)) for r in rows]
    return goals


def add_goal(name, minutes, mode):
    return db_write("INSERT INTO goals (kind, name, minutes, mode) VALUES ('Goal', ?, ?, ?)", (name, minutes, mode))


def add_goal_source(goal_id, kind, value, task_id=None):
    return db_write("INSERT INTO goal_sources (goal_id, kind, value, task_id) VALUES (?, ?, ?, ?)",
                    (goal_id, kind, value, task_id))


def delete_goal_source(source_id):
    db_write("DELETE FROM goal_sources WHERE id = ?", (source_id,))


def delete_goal(goal_id):
    db_write("DELETE FROM goal_sources WHERE goal_id = ?", (goal_id,))
    db_write("DELETE FROM goal_log WHERE goal_id = ?", (goal_id,))
    db_write("DELETE FROM goals WHERE id = ?", (goal_id,))


def get_effort_rows():
    """Every day's browser pages and task time, for adding up goals."""
    pages = run_query("SELECT substr(start_time, 1, 10), window_title, MAX(app_name), SUM(duration_seconds) "
                      "FROM app_usage GROUP BY 1, 2")
    return pages, run_query("SELECT day, task_id, seconds FROM task_time")


def add_task_time(task_id, day, seconds):
    db_write("INSERT INTO task_time (task_id, day, seconds) VALUES (?, ?, ?)", (task_id, day, seconds))


def add_goal_minutes(goal_id, day, minutes):
    db_write("INSERT INTO goal_log (goal_id, day, minutes) VALUES (?, ?, ?)", (goal_id, day, minutes))


def get_goal_log(goal_id):
    return run_query("SELECT day, minutes FROM goal_log WHERE goal_id = ?", (goal_id,))


def format_time(seconds):
    seconds = int(seconds or 0)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m" if minutes > 0 else f"{seconds}s"


def format_time_short(seconds):
    seconds = int(seconds or 0)
    minutes = seconds // 60
    return f"{seconds}s" if minutes == 0 else f"{minutes}m"


def describe(title, app):
    """Turn a stored (title, app_name) pair into a display name and a subtitle."""
    title = title or "Unknown"
    app = (app or "").lower()
    if app in BROWSERS:
        return title, app.replace(".exe", "").capitalize()
    return title.replace(".exe", "").capitalize(), "Application"


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 3] + "..."


def draw_sparkline(canvas, values, color, w=84, h=30):
    canvas.delete("all")
    if not values:
        values = [0, 0]
    if len(values) == 1:
        values = values * 2
    lo, hi = min(values), max(values)
    pad = 3
    pts = []
    for i, v in enumerate(values):
        x = pad + i * (w - 2 * pad) / (len(values) - 1)
        y = h / 2 if hi == lo else (h - pad) - ((v - lo) / (hi - lo)) * (h - 2 * pad)
        pts += [x, y]
    canvas.create_line(*pts, fill=color, width=2, smooth=True, capstyle="round", joinstyle="round")


def _load_font(bold, px):
    names = ["segoeuib.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf"] if bold else ["segoeui.ttf", "DejaVuSans.ttf"]
    for name in names:
        try:
            return ImageFont.truetype(name, max(1, int(round(px))))
        except OSError:
            continue
    return ImageFont.load_default()


def dots_layout(w, scale, with_stats=True, max_cell=32, rows=7, cols=20):
    """Geometry of a dot grid on a canvas `w` px wide: (cell, dot, dots_height, canvas_height)."""
    reserved = int(170 * scale) + int(24 * scale) if with_stats else 0
    cell = min((w - reserved) / (cols - 0.3), max_cell * scale)
    dot = cell * 0.7
    dots_h = (rows - 1) * cell + dot
    return cell, dot, dots_h, int(dots_h) + 2


def render_progress(w, h, scale, cells, hover_idx, stats, rows=7, cols=20, selected_idx=None, max_cell=32):
    """Smooth (anti-aliased) dot grid, optionally with Current/Estimated stats to its right.
    Dots are flush with the top-left corner; the stats are aligned to the dots' top and bottom edges."""
    stats_w = int(170 * scale)
    cell, dot, dots_h, _ = dots_layout(w, scale, bool(stats), max_cell, rows, cols)
    dots_w = (cols - 1) * cell + dot

    base = Image.new("RGB", (w, h), PANEL)

    # circles: drawn at 4x then shrunk, which is what gives smooth edges
    SS = 4
    layer = Image.new("RGB", (int(dots_w) + 3, int(dots_h) + 3), PANEL)
    big = layer.resize((layer.width * SS, layer.height * SS))
    bd = ImageDraw.Draw(big)
    for idx, color in enumerate(cells):
        r, c = divmod(idx, cols)
        x1, y1 = c * cell * SS, r * cell * SS
        box = [x1, y1, x1 + dot * SS, y1 + dot * SS]
        if idx == hover_idx:
            bd.ellipse(box, fill=color, outline="white", width=2 * SS)
        elif idx == selected_idx:
            bd.ellipse(box, fill=color, outline="#e9d5ff", width=2 * SS)
        else:
            bd.ellipse(box, fill=color)
    base.paste(big.resize(layer.size, Image.LANCZOS), (0, 0))

    if not stats:
        return base, (cell, dot, rows, cols)

    # stats text
    d = ImageDraw.Draw(base)
    f_title, f_num, f_cap = _load_font(True, 15 * scale), _load_font(True, 28 * scale), _load_font(False, 11 * scale)

    def cap_h(font, ch="H"):
        return -font.getbbox(ch, anchor="ls")[1]

    def stat_block(top, title, value, caption, color, x0, x1):
        # the cap-height tops of the title and the number both sit exactly on `top`
        d.text((x0, top + cap_h(f_title)), title, font=f_title, fill="#e5e7eb", anchor="ls")
        num_base = top + cap_h(f_num, "0")
        d.text((x1, num_base), str(value), font=f_num, fill=color, anchor="rs")
        cap_base = num_base + 10 * scale + cap_h(f_cap)
        d.text((x0, cap_base), caption, font=f_cap, fill=MUTED, anchor="ls")
        return cap_base + f_cap.getmetrics()[1]  # bottom of the block, descenders included

    current, estimated = stats
    sx = w - stats_w
    block_h = stat_block(0, "Current", current, "Days over 4 hours", PINK, sx, w)
    stat_block(dots_h - block_h, "Estimated", estimated, "Total days tracked", ACCENT, sx, w)
    return base, (cell, dot, rows, cols)


def dot_at(geom, x, y):
    """Index of the dot under pixel (x, y), or None."""
    if not geom:
        return None
    cell, dot, rows, cols = geom
    col, row = round((x - dot / 2) / cell), round((y - dot / 2) / cell)
    if 0 <= col < cols and 0 <= row < rows:
        cx, cy = col * cell + dot / 2, row * cell + dot / 2
        if (x - cx) ** 2 + (y - cy) ** 2 <= (cell / 2) ** 2:
            return row * cols + col
    return None


# --- CLOCK (timer + stopwatch) ---
def fmt_hms(secs):
    secs = max(0, int(secs))
    return f"{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


def fmt_mini(secs):
    secs = max(0, int(secs))
    h, rem = divmod(secs, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


class ClockModel:
    """Timer + stopwatch state, kept apart from the UI. `now` is injectable so it can be tested."""

    def __init__(self, now=time.monotonic):
        self.now = now
        self.t_state, self.t_left, self.t_end = "idle", 0.0, 0.0      # idle / running / paused / done
        self.s_state, self.s_elapsed, self.s_start = "idle", 0.0, 0.0  # idle / running / paused

    # timer
    def t_remaining(self):
        return max(0.0, self.t_end - self.now()) if self.t_state == "running" else self.t_left

    def t_toggle(self, total=0):
        n = self.now()
        if self.t_state in ("idle", "done"):
            if total <= 0:
                return
            self.t_state, self.t_left, self.t_end = "running", float(total), n + total
        elif self.t_state == "running":
            self.t_left, self.t_state = max(0.0, self.t_end - n), "paused"
        else:
            self.t_state, self.t_end = "running", n + self.t_left

    def t_reset(self):
        self.t_state, self.t_left = "idle", 0.0

    def t_poll(self):
        """True once, at the moment the timer reaches zero."""
        if self.t_state == "running" and self.now() >= self.t_end:
            self.t_state, self.t_left = "done", 0.0
            return True
        return False

    # stopwatch
    def s_value(self):
        if self.s_state == "running":
            return self.s_elapsed + (self.now() - self.s_start)
        return self.s_elapsed

    def s_toggle(self):
        n = self.now()
        if self.s_state == "running":
            self.s_elapsed, self.s_state = self.s_elapsed + (n - self.s_start), "paused"
        else:
            self.s_state, self.s_start = "running", n

    def s_reset(self):
        self.s_state, self.s_elapsed = "idle", 0.0

    def active_mode(self):
        """Which clock the floating window should show (the timer wins if both are active)."""
        if self.t_state != "idle":
            return "Timer"
        if self.s_state != "idle":
            return "Stopwatch"
        return None


class MiniClock(ctk.CTkToplevel):
    """Small always-on-top, draggable clock shown while the main window is minimised."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(fg_color=HL_BORDER)  # 1px purple edge
        self.geometry(f"{MINI_WIDTH}x74")  # form starts hidden; the bulb button opens it
        self._dx = self._dy = 0
        self._placed = False
        self._last = None

        body = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        body.pack(fill="both", expand=True, padx=1, pady=1)
        top = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=0, height=72)
        top.pack(fill="x")

        # left: small mode label above the big time; right: two round buttons, centred vertically
        self.mode_label = ctk.CTkLabel(top, text="TIMER", font=("Segoe UI", 9, "bold"), text_color=ACCENT,
                                       anchor="w", height=14)
        self.mode_label.place(x=16, y=11)
        self.time_label = ctk.CTkLabel(top, text="00:00", font=("Segoe UI", 28, "bold"), text_color="white",
                                       anchor="w", height=34)
        self.time_label.place(x=14, y=28)
        self.open_btn = ctk.CTkButton(top, text="⤢", width=36, height=36, corner_radius=18,
                                      font=("Segoe UI Symbol", 14), fg_color="#1f1f2a", hover_color="#2a2a38",
                                      command=app.restore_from_mini)
        self.open_btn.place(relx=1.0, x=-14, rely=0.5, anchor="e")
        self.toggle_btn = ctk.CTkButton(top, text="⏸", width=36, height=36, corner_radius=18,
                                        font=("Segoe UI Symbol", 14), fg_color="#7c3aed", hover_color="#6d28d9",
                                        command=app.mini_toggle)
        self.toggle_btn.place(relx=1.0, x=-58, rely=0.5, anchor="e")

        self.form_btn = ctk.CTkButton(top, text="💡", width=36, height=36, corner_radius=18,
                                      font=("Segoe UI Symbol", 14), fg_color="#1f1f2a", hover_color="#2a2a38",
                                      command=self.toggle_form)
        self.form_btn.place(relx=1.0, x=-102, rely=0.5, anchor="e")

        # mute or unmute the companion's voice
        self.companion_btn = ctk.CTkButton(top, text="🔊", width=36, height=36, corner_radius=18,
                                           font=("Segoe UI Emoji", 14), command=app.companion_toggle_mute)
        self.companion_btn.place(relx=1.0, x=-146, rely=0.5, anchor="e")
        self.set_muted(app.companion.muted or app.companion.volume == 0)

        # item form: name, site price, expected price -> Google Sheet
        self.form = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=0)
        self.form_open = False
        self.entries = []
        for hint in ("Name", "Site price", "Expected price"):
            entry = ctk.CTkEntry(self.form, placeholder_text=hint, height=30, font=("Segoe UI", 12),
                                 fg_color=BG, border_color=BORDER, text_color="white")
            entry.pack(fill="x", padx=12, pady=(0, 5))
            # a borderless window doesn't always take the keyboard on click
            entry.bind("<Button-1>", lambda e: e.widget.focus_force())
            entry.bind("<Return>", lambda e: self.send())
            index = len(self.entries)
            entry.bind("<Up>", lambda e, i=index: self.focus_entry(i - 1))
            entry.bind("<Down>", lambda e, i=index: self.focus_entry(i + 1))
            self.entries.append(entry)
        self.send_btn = ctk.CTkButton(self.form, text="Send", height=30, fg_color="#7c3aed",
                                      hover_color="#6d28d9", command=self.send)
        self.send_btn.pack(fill="x", padx=12)
        self.send_status = ctk.CTkLabel(self.form, text="", height=18, font=("Segoe UI", 10), text_color=MUTED)
        self.send_status.pack()
        self._sending = False

        # speech bubble for the companion: hidden until she has something to say
        self.bubble = ctk.CTkFrame(body, fg_color=BG, corner_radius=0)
        self.bubble_label = ctk.CTkLabel(self.bubble, text="", font=("Segoe UI", 11), text_color="white",
                                         anchor="w", justify="left", wraplength=300)
        self.bubble_label.pack(fill="x", padx=14, pady=8)
        self.bubble_open = False
        self.bubble_height = 0
        self._hide_id = None

        for widget in (body, top, self.mode_label, self.time_label):  # drag from anywhere that isn't a button
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)

        self.perch = Perch(self, app.ui_scale(), on_poke=app.poke_companion)  # her, sitting on the top edge
        self.bind("<Configure>", lambda e: self._follow(), add="+")

    def _follow(self):
        if self.perch.winfo_viewable():
            self.perch.place()

    def toggle_form(self):
        self.form_open = not self.form_open
        if self.form_open:
            self.form.pack(fill="x")
            self.form_btn.configure(fg_color="#7c3aed", hover_color="#6d28d9")
        else:
            self.form.pack_forget()
            self.form_btn.configure(fg_color="#1f1f2a", hover_color="#2a2a38")
            self.focus_set()  # don't keep typing into hidden boxes
        self._resize()

    def _resize(self):
        """Window height: the base strip, plus the item form and the speech bubble when they are showing."""
        height = 74 + (162 if self.form_open else 0) + (self.bubble_height if self.bubble_open else 0)
        self.geometry(f"{MINI_WIDTH}x{height}")

    def set_muted(self, muted):
        self.companion_btn.configure(text="🔇" if muted else "🔊",
                                     fg_color="#1f1f2a" if muted else "#2a1a5e")

    def say(self, line):
        """Shows one of the companion's lines in the speech bubble for a few seconds."""
        self.bubble_label.configure(text=line)
        if not self.bubble_open:
            self.bubble.pack(fill="x")
            self.bubble_open = True
        self.bubble.update_idletasks()  # measure the text, then make the window tall enough for it
        self.bubble_height = int(self.bubble.winfo_reqheight() / self.app.ui_scale()) + 1
        self._resize()
        if self._hide_id is not None:
            self.after_cancel(self._hide_id)
        self._hide_id = self.after(show_time(line), self._hide_bubble)

    def _hide_bubble(self):
        self._hide_id = None
        self.bubble.pack_forget()
        self.bubble_open = False
        self._resize()

    def focus_entry(self, index):
        """Up/Down arrows move between the boxes, wrapping at the ends."""
        self.entries[index % len(self.entries)].focus_force()
        return "break"

    def send(self):
        if self._sending:
            return
        name, site, expected = (entry.get().strip() for entry in self.entries)
        if not (name and site and expected):
            self.send_status.configure(text="Fill in all three boxes", text_color=RED)
            return
        try:
            site, expected = parse_price(site), parse_price(expected)
        except ValueError:
            self.send_status.configure(text="Write prices like 2,30", text_color=RED)
            return

        self._sending = True
        self.send_btn.configure(state="disabled")
        self.send_status.configure(text="Sending...", text_color=MUTED)
        result = {}

        def work():  # off the UI thread, so the clock keeps counting
            try:
                result["row"] = send_item(name, site, expected)
            except RuntimeError as error:
                result["error"] = str(error)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.after(100, lambda: self._check_send(thread, result))

    def _check_send(self, thread, result):
        if thread.is_alive():
            self.after(100, lambda: self._check_send(thread, result))
            return
        self._sending = False
        self.send_btn.configure(state="normal")
        if "row" in result:
            for entry in self.entries:
                entry.delete(0, "end")
            self.send_status.configure(text=f"Added on row {result['row']}", text_color=GREEN)
        else:  # keep what was typed
            self.send_status.configure(text=result.get("error", "Sending failed"), text_color=RED)

    def _start_drag(self, event):
        self._dx, self._dy = event.x_root - self.winfo_x(), event.y_root - self.winfo_y()

    def _drag(self, event):
        self.wm_geometry(f"+{event.x_root - self._dx}+{event.y_root - self._dy}")
        self.update_idletasks()
        self._follow()

    def set_view(self, mode, text, state):
        view = (mode, text, state)
        if view == self._last:
            return
        self._last = view
        suffix = {"paused": "  ·  PAUSED", "done": "  ·  TIME'S UP"}.get(state, "")
        self.mode_label.configure(text=mode.upper() + suffix, text_color=PINK if state == "done" else ACCENT)
        self.time_label.configure(text=text, text_color=SOFT if state == "paused" else "white")
        self.toggle_btn.configure(text={"running": "⏸", "done": "✕"}.get(state, "▶"))

    def show(self):
        if not self._placed:  # first time: top-right corner of the screen
            scale = self.app.ui_scale()
            x = self.winfo_screenwidth() - int(MINI_WIDTH * scale) - 24
            self.wm_geometry(f"+{x}+{40 + self.perch.height}")  # room for her above
            self._placed = True
        if not self.winfo_viewable():
            self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.update_idletasks()  # so she reads the window's current position
        self.perch.show()

    def hide(self):
        self.perch.hide()
        if self.winfo_viewable():
            self.withdraw()


# --- UI APPLICATION ---
class Dashboard(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Tabwise Tracker")
        self.geometry("1180x760")
        self.minsize(1000, 700)
        self.configure(fg_color=BG)
        icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
        if os.path.exists(icon):
            try:
                self.iconbitmap(icon)  # or the window shows the UI library's own icon
            except tk.TclError:  # the icon is only decoration
                pass

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.rectangles = {}
        self.daily_data = {}
        self.segments = []
        self.active_tab = "Overview"
        self._drawn = {}  # what each list was last built from
        self.clock = ClockModel()
        self.mini = None
        self.companion = Companion()
        self.companion.volume = load_volume()
        self.pomodoro = Pomodoro()
        self.distraction = Distraction()
        self.task_timer = TaskTimer()
        self.closer = TabCloser()
        self.close_window = None
        self._stretch = ("", 0.0)  # front window title and since when
        self._next_reminder = time.monotonic() + REMIND_FIRST
        self.recap_window = None
        self.delete_window = None
        self._companion_hide_id = None

        self.create_sidebar()

        # Right-hand side: top bar + content
        self.main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(2, weight=1)

        self.create_topbar()

        self.content_container = ctk.CTkFrame(self.main, fg_color="transparent")
        self.content_container.grid(row=2, column=0, sticky="nsew")
        self.content_container.grid_rowconfigure(0, weight=1)
        self.content_container.grid_columnconfigure(0, weight=1)

        self.tab_overview = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_activity = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_websites = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_tasks = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_goals = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_clock = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.tab_journal = ctk.CTkFrame(self.content_container, fg_color="transparent")

        self.build_overview_tab()
        self.build_activity_tab()
        self.build_websites_tab()
        self.build_tasks_tab()
        self.build_goals_tab()
        self.build_clock_tab()
        self.build_journal_tab()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.show_tab("Overview")
        self.after(30000, self.auto_refresh)
        self.after(200, self.clock_tick)
        self.after(1500, self.greet_companion)
        self.after(5000, self.habits_tick)
        self.after(1000, self.task_timer_tick)
        self.after(1000, self.journal_tick)

    # ------------------------------------------------------------------
    # Chrome: sidebar + top bar
    # ------------------------------------------------------------------
    def create_sidebar(self):
        wrapper = ctk.CTkFrame(self, width=210, corner_radius=0, fg_color=SIDEBAR)
        wrapper.grid(row=0, column=0, sticky="nsew")
        wrapper.grid_propagate(False)
        wrapper.pack_propagate(False)
        self.sidebar = wrapper

        brand = ctk.CTkFrame(wrapper, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(18, 22))
        mark = ctk.CTkLabel(brand, text="▣", width=34, height=34, corner_radius=9, fg_color="#7c3aed",
                            text_color="white", font=("Segoe UI Symbol", 16))
        mark.pack(side="left")
        ctk.CTkLabel(brand, text="tabwise", font=("Segoe UI", 20, "bold"), text_color="white").pack(side="left", padx=10)

        ctk.CTkLabel(wrapper, text="WORKSPACE", font=("Segoe UI", 10, "bold"), text_color="#4b5563",
                     anchor="w").pack(fill="x", padx=20, pady=(0, 6))

        self.nav_buttons = {}
        for name, icon in [("Overview", "▦"), ("Tasks", "✓"), ("Goals", "◎"), ("Clock", "◷"), ("Journal", "✎"), ("Activity", "↗"), ("Websites", "⊕")]:
            btn = ctk.CTkButton(
                wrapper, text=f"  {icon}   {name}", anchor="w", height=38, corner_radius=8,
                font=("Segoe UI", 13), fg_color="transparent", hover_color="#1a1a22",
                text_color=MUTED, command=lambda n=name: self.show_tab(n),
            )
            btn.pack(fill="x", padx=10, pady=2)
            self.nav_buttons[name] = btn

        self.create_companion_card(wrapper)

        # Hairline on the right edge of the sidebar
        edge = ctk.CTkFrame(self, width=1, corner_radius=0, fg_color="#1c1c25")
        edge.grid(row=0, column=0, sticky="nse")
        self.edge = edge


    def create_companion_card(self, parent):
        """Her spot on the dashboard, at the bottom of the sidebar so every tab shows it."""
        card = ctk.CTkFrame(parent, fg_color=TILE_BG, corner_radius=12)
        card.pack(side="bottom", fill="x", padx=10, pady=12)
        self.idle_images = [ctk.CTkImage(light_image=f, dark_image=f, size=f.size) for f in load_frames(110)]
        self.idle_frame = 0
        if self.idle_images:
            figure = self.idle_label = ctk.CTkLabel(card, text="", image=self.idle_images[0])
            self.after(FRAME_MS, self._animate_companion)
        else:  # no frames: fall back to the emoji
            figure = ctk.CTkLabel(card, text=CHARACTER, font=("Segoe UI Emoji", 44), height=64)
        figure.pack(pady=(10, 0))
        figure.bind("<Button-1>", lambda e: self.poke_companion())
        self.companion_text = ctk.CTkLabel(card, text="I'm here.", font=("Segoe UI", 11), text_color="white",
                                           wraplength=170, height=115)
        self.companion_text.pack(padx=10)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(2, 10))
        self.volume_icon = ctk.CTkLabel(row, text="🔊", width=20, font=("Segoe UI Emoji", 12))
        self.volume_icon.pack(side="left")
        self.volume_bar = ctk.CTkSlider(row, from_=0, to=100, number_of_steps=20, width=120, height=16,
                                        progress_color="#7c3aed", button_color=ACCENT,
                                        button_hover_color="#c084fc", command=self.set_companion_volume)
        self.volume_bar.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.volume_bar.set(self.companion.volume)
        self.show_volume()

    def _animate_companion(self):
        if self.idle_label.winfo_viewable():  # no work while the app is minimised
            self.idle_frame = (self.idle_frame + 1) % len(self.idle_images)
            self.idle_label.configure(image=self.idle_images[self.idle_frame])
        self.after(FRAME_MS, self._animate_companion)

    def greet_companion(self):
        line = self.companion.line("hello")
        self.companion_say(line)
        self.companion.speak(line)

    def poke_companion(self):
        """Clicking her gets a remark, on the dashboard and on the mini clock."""
        self.iris_says(self.companion.line("poke"))

    def iris_says(self, line):
        """One line everywhere: the dashboard card, the mini clock if it is showing, and aloud."""
        self.companion_say(line)
        if self.mini is not None and self.mini.winfo_viewable():
            self.mini.say(line)
        self.companion.speak(line)

    def habits_tick(self):
        """Once a second: distraction watch, task reminders and the evening recap."""
        try:
            running = ("running" in (self.clock.t_state, self.clock.s_state)
                       or self.task_timer.task_id is not None)
            on_break = self.pomodoro.active and self.pomodoro.on_break
            site = self.distraction.update(distracting_site(foreground_title()), running and not on_break)
            if site:
                self.iris_says(self.companion.line("distract", site=site))
            if time.monotonic() >= self._next_reminder:
                self._next_reminder = time.monotonic() + REMIND_EVERY
                self.remind_task()
            self.watch_limits(foreground_title())
            if recap_due(datetime.now()):
                self.show_recap()
        except Exception as error:  # a busy database must not stop the ticking
            print("habits:", error)
        self.after(1000, self.habits_tick)

    def remind_task(self):
        open_tasks = [t for t in get_tasks(datetime.now().strftime('%Y-%m-%d')) if not t["done"]]
        if open_tasks:
            task = self.companion.rng.choice(open_tasks)
            self.iris_says(self.companion.line("remind", task=shorten(task["title"], 40)))

    def show_recap(self):
        """A small window with the day in a few lines."""
        now = datetime.now()
        today = now.strftime('%Y-%m-%d')
        self.save_journal()  # so text typed a moment ago counts
        tasks = get_tasks(today)
        top = next((r for r in get_site_totals(today) if r[1] in BROWSERS), None)
        text = recap_text(format_time(get_daily_time().get(today, 0)), sum(t["done"] for t in tasks), len(tasks),
                          (shorten(top[0], 40), format_time(top[2])) if top else None,
                          wrote_something(get_entry(today)))

        window = ctk.CTkToplevel(self)
        window.title("Iris: today's recap")
        window.geometry("420x250")
        window.configure(fg_color=PANEL)
        window.attributes("-topmost", True)
        ctk.CTkLabel(window, text=text, font=("Segoe UI", 14), text_color="white", justify="left",
                     anchor="w", wraplength=370).pack(fill="both", expand=True, padx=24, pady=(18, 8))

        def write():
            window.destroy()
            self.restore_from_mini()
            self.show_tab("Journal")
            self.open_journal(now.date())

        ctk.CTkButton(window, text="Open journal", height=34, fg_color="#7c3aed", hover_color="#6d28d9",
                      command=write).pack(pady=(0, 16))
        self.recap_window = window
        mark_recap(today)
        self.companion.speak("Daily recap. " + text)

    def companion_say(self, line):
        """Shows her line on the dashboard for a few seconds."""
        self.companion_text.configure(text=line)
        if self._companion_hide_id is not None:
            self.after_cancel(self._companion_hide_id)
        self._companion_hide_id = self.after(show_time(line), self._companion_rest)

    def _companion_rest(self):
        self._companion_hide_id = None
        self.companion_text.configure(text="I'm here.")

    def create_topbar(self):
        bar = ctk.CTkFrame(self.main, height=46, corner_radius=0, fg_color=BG)
        bar.grid(row=0, column=0, sticky="ew")
        bar.pack_propagate(False)

        self.bc_workspace = ctk.CTkLabel(bar, text="My workspace", font=("Segoe UI", 12), text_color=MUTED)
        self.bc_workspace.pack(side="left", padx=(24, 0))
        self.bc_slash = ctk.CTkLabel(bar, text="/", font=("Segoe UI", 12), text_color="#374151")
        self.bc_slash.pack(side="left", padx=8)
        self.crumb = ctk.CTkLabel(bar, text="Overview", font=("Segoe UI", 12, "bold"), text_color="white")
        self.crumb.pack(side="left")
        ctk.CTkLabel(bar, text="Perseverence", font=("Segoe UI", 12, "bold"), text_color="white").pack(side="right", padx=28)
        ctk.CTkButton(bar, text="Delete data", width=96, height=28, corner_radius=8, font=("Segoe UI", 12),
                      fg_color="transparent", hover_color="#2a1520", border_width=1, border_color=BORDER,
                      text_color=MUTED, command=self.open_delete_window).pack(side="right")

        ctk.CTkFrame(self.main, height=1, corner_radius=0, fg_color="#1c1c25").grid(row=1, column=0, sticky="ew")

    def changed(self, name, data):
        """True if this list has to be rebuilt. Creating its widgets is slow, so only do it for new data."""
        if self._drawn.get(name) == data:
            return False
        self._drawn[name] = data
        return True

    # --- deleting data ---
    def open_delete_window(self):
        if self.delete_window is not None and self.delete_window.winfo_exists():
            self.delete_window.lift()
            return
        window = self.delete_window = ctk.CTkToplevel(self)
        window.title("Delete data")
        window.geometry("420x390")
        window.configure(fg_color=PANEL)
        window.attributes("-topmost", True)

        ctk.CTkLabel(window, text="What should be deleted?", font=("Segoe UI", 16, "bold"),
                     text_color="white", anchor="w").pack(fill="x", padx=24, pady=(18, 8))
        checks = {}
        for key, label in DELETE_CHOICES:
            checks[key] = ctk.BooleanVar(value=False)  # nothing ticked until you tick it
            ctk.CTkCheckBox(window, text=label, variable=checks[key], font=("Segoe UI", 13), text_color=SOFT,
                            fg_color="#7c3aed", hover_color="#6d28d9").pack(anchor="w", padx=24, pady=5)
        when = ctk.StringVar(value=DELETE_RANGES[0])
        ctk.CTkOptionMenu(window, values=list(DELETE_RANGES), variable=when, height=32, fg_color=BG,
                          button_color="#7c3aed", button_hover_color="#6d28d9").pack(anchor="w", padx=24, pady=(12, 4))
        message = ctk.CTkLabel(window, text="", font=("Segoe UI", 12), text_color=RED)
        message.pack()

        def go():
            parts = [key for key, var in checks.items() if var.get()]
            if not parts:
                message.configure(text="Tick at least one thing.")
                return
            names = "\n".join(f"\u2022 {label}" for key, label in DELETE_CHOICES if key in parts)
            if not messagebox.askyesno("Delete data", f"Delete ({when.get().lower()}):\n\n{names}\n\n"
                                       "This cannot be undone.", icon="warning", default="no", parent=window):
                return
            if self.erase(parts, when.get()):
                window.destroy()
            else:
                message.configure(text="The database is busy. Nothing was deleted, try again.")

        ctk.CTkButton(window, text="Delete", height=36, fg_color="#b91c1c", hover_color="#991b1b",
                      command=go).pack(pady=(4, 16))

    def erase(self, parts, when):
        """Deletes, then redraws. False if nothing could be deleted."""
        if not self.save_journal():  # or the open entry would be written back afterwards
            return False
        try:
            delete_data(parts, when, datetime.now().date())
        except sqlite3.OperationalError as error:
            print("delete:", error)
            return False
        if "tasks" in parts:
            self.task_timer.clear()  # its task is gone, so there is nothing to log
            self.show_task_timer()
        self.load_journal(self.journal_day)
        self.show_tab(self.active_tab)
        return True

    def show_tab(self, tab_name):
        if self.active_tab == "Journal":
            self.save_journal()  # don't lose the last words when leaving
        self.active_tab = tab_name
        self.crumb.configure(text=tab_name)

        self.tab_overview.grid_forget()
        self.tab_activity.grid_forget()
        self.tab_websites.grid_forget()
        self.tab_tasks.grid_forget()
        self.tab_goals.grid_forget()
        self.tab_clock.grid_forget()
        self.tab_journal.grid_forget()

        if tab_name == "Overview":
            self.tab_overview.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_overview()
        elif tab_name == "Activity":
            self.tab_activity.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_activity()
        elif tab_name == "Websites":
            self.tab_websites.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_websites()
        elif tab_name == "Tasks":
            self.tab_tasks.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_tasks()
        elif tab_name == "Goals":
            self.tab_goals.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_goals()
        elif tab_name == "Clock":
            self.tab_clock.grid(row=0, column=0, sticky="nsew")
            self.refresh_clock_view()
        elif tab_name == "Journal":
            self.tab_journal.grid(row=0, column=0, sticky="nsew")
            self.update_idletasks()  # show the tab first, then fill it
            self.update_journal()

        for name, btn in self.nav_buttons.items():
            if name == tab_name:
                btn.configure(fg_color=NAV_ACTIVE, text_color="white", hover_color=NAV_ACTIVE)
            else:
                btn.configure(fg_color="transparent", text_color=MUTED, hover_color="#1a1a22")

    def auto_refresh(self):
        if self.active_tab == "Overview":
            self.update_overview()
        elif self.active_tab == "Tasks" and self.tasks_date != datetime.now().strftime('%Y-%m-%d'):
            self.update_tasks()  # midnight passed: daily tasks reset
        elif self.active_tab == "Goals":
            self.refresh_goal_progress()  # only the numbers, so typing is not interrupted
        self.after(30000, self.auto_refresh)

    def page_header(self, parent, title, subtitle):
        header = ctk.CTkFrame(parent, fg_color="transparent")
        header.pack(fill="x", pady=(0, 20))
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left")
        title_label = ctk.CTkLabel(left, text=title, font=("Segoe UI", 26, "bold"), text_color="white",
                                   anchor="w", justify="left")
        title_label.pack(anchor="w")
        sub_label = ctk.CTkLabel(left, text=subtitle, font=("Segoe UI", 12), text_color=MUTED,
                                 anchor="w", justify="left")
        sub_label.pack(anchor="w", pady=(2, 0))
        right = ctk.CTkFrame(header, fg_color="transparent", width=1, height=1)  # 1x1 when empty (default is 200x200)
        right.pack(side="right")
        return right

    def refresh_button(self, parent, **pack_kw):
        btn = ctk.CTkButton(parent, text="↻  Refresh", width=96, height=34, corner_radius=8, font=("Segoe UI", 12),
                            fg_color=PANEL, hover_color="#1c1c26", border_width=1, border_color=BORDER,
                            text_color=ACCENT, command=lambda: self.show_tab(self.active_tab))
        btn.pack(**pack_kw)
        return btn

    def panel(self, parent, **kw):
        return ctk.CTkFrame(parent, fg_color=kw.pop("fg_color", PANEL), corner_radius=14,
                            border_width=1, border_color=kw.pop("border_color", BORDER), **kw)

    # ==========================================
    # TAB 1: OVERVIEW
    # ==========================================
    def build_overview_tab(self):
        main_frame = ctk.CTkFrame(self.tab_overview, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)

        right = self.page_header(main_frame, "A little clarity for your day.",
                                 "See where your browser time goes, one tab at a time.")
        now = datetime.now()
        self.date_pill = ctk.CTkLabel(right, text=f"▦   Today, {now:%b} {now.day}   ▾", height=34, corner_radius=8,
                                      fg_color=PANEL, text_color=SOFT, font=("Segoe UI", 12))
        self.date_pill.pack(side="left", padx=(0, 10), ipadx=10)
        self.overview_refresh = self.refresh_button(right, side="left", padx=(0, 10))
        ctk.CTkButton(right, text="⤓  Export", width=90, height=34, corner_radius=8, font=("Segoe UI", 12),
                      fg_color=PANEL, hover_color="#1c1c26", border_width=1, border_color=BORDER,
                      text_color="white", command=self.export_csv).pack(side="left")

        # --- stat cards ---
        self.cards_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        self.cards_frame.pack(fill="x")
        for i in range(4):
            self.cards_frame.grid_columnconfigure(i, weight=1, uniform="cards")

        self.cards = [
            self.create_card(0, "Browser time today", "◷", False),
            self.create_card(1, "Weekly time", "✦", True),
            self.create_card(2, "Monthly time", "◎", False),
            self.create_card(3, "Total time", "✦", True),
        ]

        # --- bottom row ---
        self.bottom_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        self.bottom_frame.pack(fill="both", expand=True, pady=(16, 0))
        self.bottom_frame.grid_rowconfigure(0, weight=1)
        self.bottom_frame.grid_columnconfigure(0, weight=2, uniform="bottom")
        self.bottom_frame.grid_columnconfigure(1, weight=3, uniform="bottom")

        # Time by website
        self.list_frame = self.panel(self.bottom_frame)
        self.list_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        head = ctk.CTkFrame(self.list_frame, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 10))
        ctk.CTkLabel(head, text="Time by website", font=("Segoe UI", 16, "bold"), text_color="white").pack(side="left")
        ctk.CTkButton(head, text="View all ↗", width=70, height=22, fg_color="transparent", hover_color="#1c1c26",
                      text_color=ACCENT, font=("Segoe UI", 11), command=lambda: self.show_tab("Websites")).pack(side="right")

        self.seg_canvas = ctk.CTkCanvas(self.list_frame, height=8, bg=PANEL, highlightthickness=0)
        self.seg_canvas.pack(fill="x", padx=20, pady=(0, 10))
        self.seg_canvas.bind("<Configure>", lambda e: self.draw_segments())

        self.list_items_frame = ctk.CTkFrame(self.list_frame, fg_color="transparent")
        self.list_items_frame.pack(fill="x", padx=20, pady=(0, 14))

        # Progression level
        self.prog_frame = self.panel(self.bottom_frame)
        self.prog_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(self.prog_frame, text="Progression level", font=("Segoe UI", 26, "bold"),
                     text_color="white").pack(anchor="w", padx=24, pady=(18, 2))
        ctk.CTkLabel(self.prog_frame, text="Success begins the moment you decide not to give up",
                     font=("Segoe UI", 12), text_color=MUTED).pack(anchor="w", padx=24)

        body = ctk.CTkFrame(self.prog_frame, fg_color="transparent")
        body.pack(fill="x", expand=True, padx=24, pady=(10, 18))
        self.grid_canvas = ctk.CTkCanvas(body, height=int(170 * self.ui_scale()), bg=PANEL, highlightthickness=0)
        self.grid_canvas.pack(fill="x")
        self.tooltip_label = ctk.CTkLabel(body, text=HOVER_HINT, font=("Segoe UI", 12, "bold"), text_color=MUTED)
        self.tooltip_label.pack(anchor="w", pady=(8, 0))
        self.grid_canvas.bind("<Configure>", lambda e: self.draw_dots())
        self.grid_canvas.bind("<Motion>", self.on_dot_motion)
        self.grid_canvas.bind("<Leave>", self.on_dot_leave)
        self.hover_idx = None
        self.prog_stats = (0, 0)
        self.dot_cells = []
        self.dot_photo = None
        self.dot_geom = None

    def ui_scale(self):
        try:
            return float(self._get_window_scaling())
        except Exception:
            return 1.0

    def create_card(self, col, title, icon, highlight):
        fg, border = (HL_BG, HL_BORDER) if highlight else (PANEL, BORDER)
        card = ctk.CTkFrame(self.cards_frame, fg_color=fg, corner_radius=14, border_width=1,
                            border_color=border, height=150)
        card.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0 if col == 3 else 8))
        card.pack_propagate(False)
        card.grid_propagate(False)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 0))
        ctk.CTkLabel(top, text=title, font=("Segoe UI", 12), text_color=ACCENT if highlight else SOFT).pack(side="left")
        ctk.CTkLabel(top, text=icon, font=("Segoe UI Symbol", 14), text_color=ACCENT if highlight else MUTED).pack(side="right")

        value = ctk.CTkLabel(card, text="0m", font=("Segoe UI", 26, "bold"), text_color="#d8b4fe" if highlight else "white")
        value.pack(anchor="w", padx=18, pady=(4, 0))
        sub = ctk.CTkLabel(card, text="", font=("Segoe UI", 10), text_color=MUTED)
        sub.pack(anchor="w", padx=18)
        delta = ctk.CTkLabel(card, text="", font=("Segoe UI", 10), text_color=GREEN)
        delta.pack(anchor="w", padx=18)

        spark = ctk.CTkCanvas(card, width=84, height=30, bg=fg, highlightthickness=0)
        spark.place(relx=1.0, rely=1.0, x=-16, y=-16, anchor="se")
        return {"value": value, "sub": sub, "delta": delta, "spark": spark, "highlight": highlight, "frame": card}

    def update_overview(self):
        now = datetime.now()
        today = now.date()
        today_str = today.isoformat()
        daily = get_daily_time()
        self.daily_data = daily

        today_s = daily.get(today_str, 0)
        yesterday_s = daily.get((today - timedelta(days=1)).isoformat(), 0)
        week_start = (today - timedelta(days=today.weekday())).isoformat()  # resets Monday
        week_s = sum(v for k, v in daily.items() if k >= week_start)
        month_days = [v for k, v in daily.items() if k.startswith(today.strftime('%Y-%m'))]  # resets on the 1st
        month_s = sum(month_days)
        total_s = sum(daily.values())

        sites = get_site_totals(today_str)

        # --- series for sparklines ---
        hourly = get_hourly_time(today_str)
        hour_series = [hourly.get(h, 0) for h in range(now.hour + 1)]
        last7 = [daily.get((today - timedelta(days=i)).isoformat(), 0) for i in range(6, -1, -1)]
        last30 = [daily.get((today - timedelta(days=i)).isoformat(), 0) for i in range(29, -1, -1)]
        base = total_s - sum(last30)
        cumulative = [base + v for v in accumulate(last30)]

        c_today, c_week, c_month, c_total = self.cards

        c_today["value"].configure(text=format_time(today_s))
        c_today["sub"].configure(text=f"Across {len(sites)} websites")
        diff = today_s - yesterday_s
        if diff > 0:
            c_today["delta"].configure(text=f"↑ {format_time(diff)} vs. yesterday", text_color=GREEN)
        elif diff < 0:
            c_today["delta"].configure(text=f"↓ {format_time(-diff)} vs. yesterday", text_color=RED)
        else:
            c_today["delta"].configure(text="Same as yesterday", text_color=MUTED)

        pct = round(week_s / total_s * 100) if total_s else 0
        c_week["value"].configure(text=format_time(week_s))
        c_week["sub"].configure(text=f"{pct}% of your browser time")

        c_month["value"].configure(text=format_time(month_s))
        c_month["sub"].configure(text=f"{len(month_days)} active days this month")

        c_total["value"].configure(text=format_time(total_s))
        c_total["sub"].configure(text=f"Across {len(daily)} days")

        for card, series in [(c_today, hour_series), (c_week, last7), (c_month, last30), (c_total, cumulative)]:
            draw_sparkline(card["spark"], series, ACCENT if card["highlight"] else "#4b4b5e")

        # --- progression ---
        total_days, productive_days = get_progression_stats(daily)
        self.prog_stats = (productive_days, total_days)
        self.draw_dots()

        # --- time by website ---
        if not self.changed("overview", (today_s, sites)):
            self.draw_segments()
            return
        for widget in self.list_items_frame.winfo_children():
            widget.destroy()

        top, rest = sites[:5], sites[5:]
        self.segments = []
        if not sites or today_s == 0:
            ctk.CTkLabel(self.list_items_frame, text="Nothing tracked yet today.",
                         font=("Segoe UI", 12), text_color=MUTED).pack(pady=20)
            self.draw_segments()
            return

        biggest = top[0][2] or 1
        for i, (title, app, secs) in enumerate(top):
            name, sub = describe(title, app)
            color = SEG_COLORS[i % len(SEG_COLORS)]
            self.segments.append((secs, color))
            self.build_site_row(self.list_items_frame, shorten(name, 24), sub, secs,
                                round(secs / today_s * 100), secs / biggest, color, name[:1].upper() or "?")
        if rest:
            other_s = sum(r[2] for r in rest)
            self.segments.append((other_s, TRACK))
            self.build_site_row(self.list_items_frame, "Other websites", f"{len(rest)} more websites", other_s,
                                round(other_s / today_s * 100), other_s / biggest, "#6b6b85", "•••")
        self.draw_segments()

    def build_site_row(self, parent, name, sub, secs, share, ratio, color, letter):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=4)
        row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(row, text=letter, width=34, height=34, corner_radius=9, fg_color=TILE_BG, text_color=color,
                     font=("Segoe UI", 13, "bold")).grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ctk.CTkLabel(row, text=name, font=("Segoe UI", 12, "bold"), text_color="white", height=18,
                     anchor="w").grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(row, text=sub, font=("Segoe UI", 10), text_color=MUTED, height=16,
                     anchor="w").grid(row=1, column=1, sticky="nw")
        ctk.CTkLabel(row, text=format_time(secs), font=("Segoe UI", 12, "bold"), text_color="white", height=18,
                     anchor="e").grid(row=0, column=2, sticky="se")

        bar_w = 70
        bar = ctk.CTkCanvas(row, width=bar_w, height=4, bg=PANEL, highlightthickness=0)
        bar.grid(row=1, column=2, sticky="ne", pady=(5, 0))
        bar.create_rectangle(0, 0, bar_w, 4, fill=TRACK, outline="")
        bar.create_rectangle(0, 0, max(3, bar_w * ratio), 4, fill=color, outline="")

        ctk.CTkLabel(row, text=f"{share}%", width=40, anchor="e", font=("Segoe UI", 10),
                     text_color=MUTED).grid(row=0, column=3, rowspan=2, padx=(10, 0))

    def draw_segments(self):
        c = self.seg_canvas
        c.delete("all")
        w = c.winfo_width()
        if w <= 1:
            return
        total = sum(s for s, _ in self.segments)
        if total <= 0:
            c.create_rectangle(0, 0, w, 8, fill=TRACK, outline="")
            return
        x = 0
        for secs, color in self.segments:
            seg_w = w * secs / total
            c.create_rectangle(x, 0, x + max(seg_w - 2, 1), 8, fill=color, outline="")
            x += seg_w

    def compute_dots(self, daily, rows=7, cols=20, max_goal=7200):
        """Colour, tooltip text and date key for each of the last rows*cols days (oldest first, today last)."""
        today = datetime.now().date()
        start = today - timedelta(days=rows * cols - 1)
        cells, info, dates = [], [], []
        for i in range(rows * cols):
            day = start + timedelta(days=i)
            key = day.strftime('%Y-%m-%d')
            secs = daily.get(key, 0)
            color = "#2a2a38"
            if secs > 0:
                pct = min(secs / max_goal, 1.0)
                if pct < 0.25: color = "#4c1d95"
                elif pct < 0.50: color = "#7e22ce"
                elif pct < 0.75: color = "#a855f7"
                elif pct < 1.00: color = "#d946ef"
                else: color = PINK
            cells.append(color)
            info.append(f"{day.strftime('%B %d, %Y')} — {format_time(secs)}")
            dates.append(key)
        return cells, info, dates

    def draw_dots(self):
        c = self.grid_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or h <= 1:
            return

        # size the canvas so the dots fill the width instead of leaving a gap
        need = dots_layout(w, self.ui_scale())[3]
        if abs(h - need) > 1:
            c.configure(height=need)  # triggers another <Configure>, which draws
            return
        self.dot_cells, self.dot_info, _ = self.compute_dots(self.daily_data)

        img, self.dot_geom = render_progress(w, h, self.ui_scale(), self.dot_cells, self.hover_idx, self.prog_stats)
        self.dot_photo = ImageTk.PhotoImage(img)  # keep a reference or tk drops it
        c.delete("all")
        c.create_image(0, 0, image=self.dot_photo, anchor="nw")

    def on_dot_motion(self, event):
        if self.dot_cells:
            self.set_hover(dot_at(self.dot_geom, event.x, event.y))

    def on_dot_leave(self, event):
        self.set_hover(None)

    def set_hover(self, idx):
        if idx == self.hover_idx:
            return
        self.hover_idx = idx
        if idx is None:
            self.tooltip_label.configure(text=HOVER_HINT, text_color=MUTED)
        else:
            self.tooltip_label.configure(text=self.dot_info[idx], text_color="white")
        self.draw_dots()

    def export_csv(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV file", "*.csv")],
            initialfile=f"tabwise_export_{datetime.now():%Y-%m-%d}.csv", title="Export usage data")
        if not path:
            return
        rows = run_query("SELECT app_name, window_title, start_time, duration_seconds FROM app_usage ORDER BY start_time")
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["app_name", "window_title", "start_time", "duration_seconds"])
            writer.writerows(rows)

    # ==========================================
    # Shared list rows (Activity + Websites tabs)
    # ==========================================
    def build_list_row(self, parent, index, title, app, time_text, highlight=False):
        name, sub = describe(title, app)
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=5, padx=10)
        row.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(row, text=str(index + 1), font=("Segoe UI", 13, "bold"), text_color=MUTED,
                     width=32, anchor="w").grid(row=0, column=0, rowspan=2)
        ctk.CTkLabel(row, text=name[:1].upper() or "?", width=34, height=34, corner_radius=9, fg_color=TILE_BG,
                     text_color=ACCENT if highlight else SOFT,
                     font=("Segoe UI", 13, "bold")).grid(row=0, column=1, rowspan=2, padx=(0, 12))
        ctk.CTkLabel(row, text=shorten(name, 50), font=("Segoe UI", 13, "bold" if highlight else "normal"),
                     text_color=ACCENT if highlight else "white", height=18, anchor="w").grid(row=0, column=2, sticky="sw")
        ctk.CTkLabel(row, text=sub, font=("Segoe UI", 10), text_color=MUTED, height=16,
                     anchor="w").grid(row=1, column=2, sticky="nw")
        ctk.CTkLabel(row, text=time_text, font=("Segoe UI", 13, "bold"), text_color="white",
                     anchor="e").grid(row=0, column=3, rowspan=2, sticky="e")

    # ==========================================
    # TAB 2: ACTIVITY
    # ==========================================
    def build_activity_tab(self):
        main_frame = ctk.CTkFrame(self.tab_activity, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)

        right = self.page_header(main_frame, "Activity Timeline", "Everything you spent time on, day by day.")
        self.date_var = ctk.StringVar(value="Today")
        self.date_dropdown = ctk.CTkOptionMenu(
            right, values=["Today"], variable=self.date_var, command=self.on_date_change,
            fg_color=PANEL, button_color="#7c3aed", button_hover_color="#6d28d9",
            dropdown_fg_color=PANEL, height=34, corner_radius=8,
        )
        self.date_dropdown.pack(side="right")
        self.refresh_button(right, side="right", padx=(0, 10))

        self.activity_scroll = ctk.CTkScrollableFrame(main_frame, fg_color=PANEL, corner_radius=14,
                                                      border_width=1, border_color=BORDER)
        self.activity_scroll.pack(fill="both", expand=True)

    def update_activity(self):
        today = datetime.now()
        date_options = ["Today"] + [(today - timedelta(days=i)).strftime('%Y-%m-%d') for i in range(1, 14)]
        self.date_dropdown.configure(values=date_options)
        self.date_var.set("Today")
        self.on_date_change("Today")

    def on_date_change(self, choice):
        query_date = datetime.now().strftime('%Y-%m-%d') if choice == "Today" else choice
        activities = [(title, app, format_time_short(secs)) for title, app, secs in get_activity_for_date(query_date)]
        if not self.changed("activity", (query_date, activities)):
            return
        for widget in self.activity_scroll.winfo_children():
            widget.destroy()

        if not activities:
            ctk.CTkLabel(self.activity_scroll, text=f"No activity tracked on {choice}.",
                         font=("Segoe UI", 14), text_color=MUTED).pack(pady=20)
            return

        for index, (title, app, time_text) in enumerate(activities):
            self.build_list_row(self.activity_scroll, index, title, app, time_text)
            if index % 5 == 0:
                self.update_idletasks()

    # ==========================================
    # TAB 3: WEBSITES
    # ==========================================
    def build_websites_tab(self):
        main_frame = ctk.CTkFrame(self.tab_websites, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)

        right = self.page_header(main_frame, "Website Leaderboard", "Your most-used sites and apps of all time.")
        self.refresh_button(right, side="right")

        self.websites_scroll = ctk.CTkScrollableFrame(main_frame, fg_color=PANEL, corner_radius=14,
                                                      border_width=1, border_color=BORDER)
        self.websites_scroll.pack(fill="both", expand=True)

    def update_websites(self):
        apps = [(title, app, format_time(secs)) for title, app, secs in get_all_apps()]
        if not self.changed("websites", apps):
            return
        for widget in self.websites_scroll.winfo_children():
            widget.destroy()

        if not apps:
            ctk.CTkLabel(self.websites_scroll, text="No websites tracked yet.",
                         font=("Segoe UI", 14), text_color=MUTED).pack(pady=20)
            return

        for index, (title, app, time_text) in enumerate(apps):
            self.build_list_row(self.websites_scroll, index, title, app, time_text, highlight=index <= 2)
            if index % 5 == 0:
                self.update_idletasks()

    # ==========================================
    # TAB 4: DAILY TASKS
    # ==========================================
    def build_tasks_tab(self):
        main_frame = ctk.CTkFrame(self.tab_tasks, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)

        right = self.page_header(main_frame, "Daily Tasks", "Build habits, one check at a time.")
        self.refresh_button(right, side="right")
        self.task_progress = ctk.CTkLabel(right, text="", height=34, corner_radius=8, fg_color=PANEL,
                                          text_color=SOFT, font=("Segoe UI", 12, "bold"))
        self.task_progress.pack(side="right", padx=(0, 10), ipadx=10)

        # --- add a task ---
        add_panel = self.panel(main_frame)
        add_panel.pack(fill="x", pady=(0, 14))
        add_row = ctk.CTkFrame(add_panel, fg_color="transparent")
        add_row.pack(fill="x", padx=16, pady=14)
        self.task_entry = ctk.CTkEntry(add_row, placeholder_text="Add a task…  (press Enter)", height=38,
                                       corner_radius=8, fg_color=BG, border_color=BORDER, text_color="white",
                                       font=("Segoe UI", 13))
        self.task_entry.pack(side="left", fill="x", expand=True)
        self.task_entry.bind("<Return>", lambda e: self.add_task_from_entry())
        self.task_repeat = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(add_row, text="Repeat daily", variable=self.task_repeat, progress_color="#7c3aed",
                      font=("Segoe UI", 12), text_color=SOFT).pack(side="left", padx=16)
        ctk.CTkButton(add_row, text="+  Add", width=84, height=38, corner_radius=8, font=("Segoe UI", 13, "bold"),
                      fg_color="#7c3aed", hover_color="#6d28d9", command=self.add_task_from_entry).pack(side="left")

        # --- the task being timed ---
        timer_panel = self.panel(main_frame)
        timer_panel.pack(fill="x", pady=(0, 14))
        timer_row = ctk.CTkFrame(timer_panel, fg_color="transparent")
        timer_row.pack(fill="x", padx=16, pady=12)
        self.task_timer_name = ctk.CTkLabel(timer_row, text="", font=("Segoe UI", 13), anchor="w")
        self.task_timer_name.pack(side="left", fill="x", expand=True)
        self.task_timer_stop = ctk.CTkButton(timer_row, text="\u25a0  Stop & log", width=120, height=34,
                                             corner_radius=8, font=("Segoe UI", 12, "bold"), fg_color="#7c3aed",
                                             hover_color="#6d28d9", command=self.stop_task)
        self.task_timer_stop.pack(side="right")
        self.task_timer_clock = ctk.CTkLabel(timer_row, text="", font=("Consolas", 20, "bold"),
                                             text_color=ACCENT)
        self.task_timer_clock.pack(side="right", padx=16)
        self.show_task_timer()

        # --- the list ---
        self.tasks_scroll = ctk.CTkScrollableFrame(main_frame, fg_color=PANEL, corner_radius=14,
                                                   border_width=1, border_color=BORDER)
        self.tasks_scroll.pack(fill="both", expand=True)
        self.tasks_date = None

    # ==========================================
    # GOALS
    # ==========================================
    def build_goals_tab(self):
        main_frame = ctk.CTkFrame(self.tab_goals, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)
        right = self.page_header(main_frame, "Goals", "Link websites and tasks to a goal and see what you put in.")
        self.close_tabs = ctk.BooleanVar(value=closing_enabled())
        ctk.CTkSwitch(right, text="Close the tab at a website limit", variable=self.close_tabs,
                      progress_color="#7c3aed", font=("Segoe UI", 12), text_color=SOFT,
                      command=lambda: set_closing(self.close_tabs.get())).pack(side="right")

        add_panel = self.panel(main_frame)
        add_panel.pack(fill="x", pady=(0, 14))
        row = ctk.CTkFrame(add_panel, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkButton(row, text="+  Add goal", width=110, height=38, corner_radius=8,
                      font=("Segoe UI", 13, "bold"), fg_color="#7c3aed", hover_color="#6d28d9",
                      command=self.add_goal_from_form).pack(side="right")
        ctk.CTkLabel(row, text="min a day", text_color=MUTED, font=("Segoe UI", 12)).pack(side="right", padx=(6, 12))
        self.goal_minutes = ctk.CTkEntry(row, width=80, height=38, corner_radius=8, fg_color=BG,
                                         border_color=BORDER, text_color="white", placeholder_text="optional")
        self.goal_minutes.pack(side="right")
        self.goal_mode = ctk.StringVar(value=MODES[0])
        ctk.CTkSegmentedButton(row, values=list(MODES), variable=self.goal_mode, selected_color="#7c3aed",
                               selected_hover_color="#6d28d9").pack(side="right", padx=10)
        self.goal_name = ctk.CTkEntry(row, height=38, corner_radius=8, fg_color=BG, border_color=BORDER,
                                      text_color="white", font=("Segoe UI", 13),
                                      placeholder_text="Your goal, e.g. Learn French")
        self.goal_name.pack(side="left", fill="x", expand=True)
        self.goal_name.bind("<Return>", lambda e: self.add_goal_from_form())
        self.goal_message = ctk.CTkLabel(add_panel, text="", text_color=RED, font=("Segoe UI", 11), height=16)
        self.goal_message.pack(anchor="w", padx=16, pady=(0, 8))

        self.goals_scroll = ctk.CTkScrollableFrame(main_frame, fg_color=PANEL, corner_radius=14,
                                                   border_width=1, border_color=BORDER)
        self.goals_scroll.pack(fill="both", expand=True)
        self.goal_rows = []

    def add_goal_from_form(self):
        name, typed = self.goal_name.get().strip(), self.goal_minutes.get().strip()
        minutes = parse_minutes(typed) if typed else 0
        if not name:
            self.goal_message.configure(text="Give the goal a name.")
        elif minutes is None:
            self.goal_message.configure(text=f"Minutes must be a number from 1 to {MAX_MINUTES}, or empty.")
        else:
            self.goal_message.configure(text="")
            add_goal(name, minutes, self.goal_mode.get())
            self.goal_name.delete(0, "end")
            self.goal_minutes.delete(0, "end")
            self.update_goals()

    def update_goals(self):
        goals = get_goals()
        tasks = get_tasks(datetime.now().strftime('%Y-%m-%d'))
        if not self.changed("goals", (goals, [(t["id"], t["title"]) for t in tasks])):
            self.refresh_goal_progress()
            return
        for widget in self.goals_scroll.winfo_children():
            widget.destroy()
        self.goal_rows = []
        if not goals:
            ctk.CTkLabel(self.goals_scroll, text="No goals yet. Add one above, then link websites and tasks to it.",
                         font=("Segoe UI", 14), text_color=MUTED).pack(pady=24)
        for goal in goals:
            self.build_goal_card(goal, tasks)
        self.refresh_goal_progress()

    def build_goal_card(self, goal, tasks):
        card = ctk.CTkFrame(self.goals_scroll, fg_color="#101016", corner_radius=10, border_width=1,
                            border_color=BORDER)
        card.pack(fill="x", padx=8, pady=6)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkButton(top, text="✕", width=32, height=28, fg_color="transparent", hover_color="#2a1a22",
                      text_color=MUTED, command=lambda: self.confirm_delete_goal(goal)).pack(side="right")
        status = ctk.CTkLabel(top, text="", font=("Segoe UI", 12), text_color=SOFT)
        status.pack(side="right", padx=12)
        ctk.CTkLabel(top, text=shorten(goal["name"], 45), font=("Segoe UI", 17, "bold"), text_color="white",
                     anchor="w").pack(side="left")
        detail = ctk.CTkLabel(card, text="", font=("Segoe UI", 12), text_color=SOFT, anchor="w")
        detail.pack(fill="x", padx=14)
        bar = None
        if goal["minutes"]:
            bar = ctk.CTkProgressBar(card, height=8, fg_color=TRACK, progress_color=ACCENT)
            bar.pack(fill="x", padx=14, pady=(2, 6))

        times = {}
        for source in goal["sources"]:
            line = ctk.CTkFrame(card, fg_color="transparent")
            line.pack(fill="x", padx=14)
            ctk.CTkButton(line, text="✕", width=24, height=22, fg_color="transparent", hover_color="#2a1a22",
                          text_color=MUTED,
                          command=lambda i=source["id"]: self.remove_goal_source(i)).pack(side="right")
            times[source["id"]] = ctk.CTkLabel(line, text="", font=("Segoe UI", 12), text_color=SOFT)
            times[source["id"]].pack(side="right", padx=8)
            ctk.CTkLabel(line, text=f"{source['kind']}  ·  {shorten(source['value'], 60)}", font=("Segoe UI", 12),
                         text_color="white", anchor="w", height=22).pack(side="left")

        add = ctk.CTkFrame(card, fg_color="transparent")
        add.pack(fill="x", padx=14, pady=(8, 12))

        def entry(width, hint):
            return ctk.CTkEntry(add, width=width, height=28, fg_color=BG, border_color=BORDER,
                                text_color="white", placeholder_text=hint)

        def button(text, command):
            ctk.CTkButton(add, text=text, width=64, height=28, fg_color="#1f1f2a", hover_color="#2a2a38",
                          command=command).pack(side="left", padx=(4, 14))

        site = entry(130, "website")
        site.pack(side="left")
        site.bind("<Return>", lambda e: self.link_website(goal["id"], site.get()))
        button("+ Site", lambda: self.link_website(goal["id"], site.get()))
        choices = {f"{shorten(t['title'], 30)}  (#{t['id']})": t for t in tasks}
        if choices:
            menu = ctk.CTkOptionMenu(add, width=170, height=28, values=list(choices), fg_color=BG,
                                     button_color="#7c3aed", button_hover_color="#6d28d9")
            menu.pack(side="left")
            button("+ Task", lambda: self.link_task(goal["id"], choices[menu.get()]))
        minutes = entry(56, "min")
        minutes.pack(side="left")
        minutes.bind("<Return>", lambda e: self.log_goal_minutes(goal["id"], minutes.get()))
        button("+ Log", lambda: self.log_goal_minutes(goal["id"], minutes.get()))
        self.goal_rows.append((goal, status, detail, bar, times))

    def link_website(self, goal_id, name):
        if name.strip():
            add_goal_source(goal_id, "Website", name.strip())
            self.update_goals()

    def link_task(self, goal_id, task):
        add_goal_source(goal_id, "Task", task["title"], task["id"])
        self.update_goals()

    def remove_goal_source(self, source_id):
        delete_goal_source(source_id)
        self.update_goals()

    def log_goal_minutes(self, goal_id, text):
        minutes = parse_minutes(text)
        if minutes is None:
            self.goal_message.configure(text="Type the minutes you did as a number.")
            return
        self.goal_message.configure(text="")
        add_goal_minutes(goal_id, datetime.now().strftime('%Y-%m-%d'), minutes)
        self._drawn.pop("goals", None)  # rebuild, which empties the box
        self.update_goals()

    def goal_effort(self, goal, pages, task_rows):
        """Today, the last 7 days and all time, including a task being timed right now."""
        today = datetime.now().date()
        timer = self.task_timer
        if timer.task_id is not None:
            task_rows = task_rows + [(timer.started_at.date().isoformat(), timer.task_id, timer.elapsed())]
        return effort(pages, task_rows, get_goal_log(goal["id"]), goal["sources"], BROWSERS,
                      today.isoformat(), (today - timedelta(days=6)).isoformat())

    def refresh_goal_progress(self):
        pages, task_rows = get_effort_rows()
        for goal, status, detail, bar, times in self.goal_rows:
            total = self.goal_effort(goal, pages, task_rows)
            detail.configure(text=f"Today {format_time(total['today'])}   ·   Last 7 days "
                                  f"{format_time(total['week'])}   ·   All time {format_time(total['total'])}")
            for source_id, label in times.items():
                label.configure(text=format_time(total["by_source"][source_id]))
            if not goal["minutes"]:
                status.configure(text="")
                continue
            share, text, mood = progress(total["today"], goal["minutes"], goal["mode"])
            color = {"good": GREEN, "bad": RED}.get(mood)
            status.configure(text=text, text_color=color or SOFT)
            bar.configure(progress_color=color or ACCENT)
            bar.set(share)

    def confirm_delete_goal(self, goal):
        if messagebox.askyesno("Delete goal", f"Delete the goal \"{goal['name']}\"? Its logged minutes go too."):
            delete_goal(goal["id"])
            self.update_goals()

    # --- closing the tab at a limit ---
    def over_limit_site(self, title):
        """The name of the "At most" website goal that the front tab has used up, or None."""
        if title != self._stretch[0]:
            self._stretch = (title, time.monotonic())
        if not closing_enabled():
            return None
        hits = [(g, s["value"]) for g in get_goals() if g["mode"] == "At most" and g["minutes"]
                for s in g["sources"] if s["kind"] == "Website" and on_site(title, s["value"])]
        if not hits:
            return None
        pages, task_rows = get_effort_rows()
        current = time.monotonic() - self._stretch[1]  # the tracker saves this only after you leave
        for goal, site in hits:
            if self.goal_effort(goal, pages, task_rows)["today"] + current >= goal["minutes"] * 60:
                return site
        return None

    def watch_limits(self, title):
        site = self.over_limit_site(title)
        action = self.closer.update(site is not None)
        if action == "warn":
            self.iris_says(self.companion.line("closing", site=site))
            self.show_close_warning()
        elif action == "cancel":
            self.hide_close_warning()
        elif action == "close":
            self.hide_close_warning()
            self.drag_and_close(site)
        if self.close_window is not None:
            self.close_label.configure(text=f"Closing this tab in {self.closer.seconds_left()}s")

    def show_close_warning(self):
        """A small strip on top of the screen. Borderless, so the browser keeps the keyboard."""
        window = tk.Toplevel(self)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.configure(bg=PANEL)
        self.close_label = tk.Label(window, bg=PANEL, fg="white", font=("Segoe UI", 12), padx=16, pady=10)
        self.close_label.pack(side="left")

        def later():
            self.closer.snooze()
            self.hide_close_warning()

        tk.Button(window, text="5 more minutes", command=later, bg="#7c3aed", fg="white", relief="flat",
                  padx=10).pack(side="left", padx=(0, 12))
        window.update_idletasks()
        window.geometry(f"+{(window.winfo_screenwidth() - window.winfo_reqwidth()) // 2}+60")
        self.close_window = window

    def hide_close_warning(self):
        if self.close_window is not None:
            self.close_window.destroy()
            self.close_window = None

    def drag_and_close(self, site):
        """Glides the mouse up to the tab bar, then closes the tab if it is still in front."""
        points = tab_bar_point()
        steps = 30

        def glide(step):
            if points and step <= steps:
                (x0, y0), (x1, y1) = points
                t = step / steps
                t = t * t * (3 - 2 * t)  # ease in and out
                move_mouse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
                self.after(20, glide, step + 1)
            elif on_site(foreground_title(), site):  # never close anything else
                press_close_tab()
                self.iris_says(self.companion.line("closed"))

        glide(1)

    def add_task_from_entry(self):
        title = self.task_entry.get().strip()
        if not title:
            return
        add_task(title, self.task_repeat.get())
        self.task_entry.delete(0, "end")
        self.update_tasks()

    def update_tasks(self):
        today = datetime.now().strftime('%Y-%m-%d')
        self.tasks_date = today
        tasks = get_tasks(today)
        if not self.changed("tasks", (today, tasks, self.task_timer.task_id)):
            return

        for widget in self.tasks_scroll.winfo_children():
            widget.destroy()

        done = sum(1 for t in tasks if t["done"])
        self.task_progress.configure(text=f"{done}/{len(tasks)} done today" if tasks else "No tasks yet")

        if not tasks:
            ctk.CTkLabel(self.tasks_scroll, text="Nothing here yet. Add your first task above.",
                         font=("Segoe UI", 14), text_color=MUTED).pack(pady=24)
            return

        for heading, items in (("DAILY", [t for t in tasks if t["repeat"]]),
                               ("TO-DO", [t for t in tasks if not t["repeat"]])):
            if not items:
                continue
            ctk.CTkLabel(self.tasks_scroll, text=heading, font=("Segoe UI", 10, "bold"), text_color="#4b5563",
                         anchor="w").pack(fill="x", padx=14, pady=(12, 2))
            for t in sorted(items, key=lambda t: t["done"]):  # unfinished first
                self.build_task_row(self.tasks_scroll, t)

    def build_task_row(self, parent, t):
        row = ctk.CTkFrame(parent, fg_color="#101016", corner_radius=10, border_width=1, border_color=BORDER)
        row.pack(fill="x", padx=8, pady=4)

        var = ctk.BooleanVar(value=t["done"])
        ctk.CTkCheckBox(row, text="", variable=var, width=28, checkbox_width=24, checkbox_height=24,
                        corner_radius=12, border_width=2, fg_color="#7c3aed", hover_color="#6d28d9",
                        border_color="#4b4b66", checkmark_color="white",
                        command=lambda: self.toggle_task(t["id"], var.get())).pack(side="left", padx=(14, 4), pady=14)

        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, padx=(6, 0))
        font = ctk.CTkFont(family="Segoe UI", size=14, overstrike=t["done"])
        ctk.CTkLabel(text, text=shorten(t["title"], 90), font=font, text_color=MUTED if t["done"] else "white",
                     anchor="w", height=20).pack(anchor="w")
        if t["repeat"]:
            sub = "Repeats daily" + (f"  ·  {t['streak']}-day streak" if t["streak"] else "")
        else:
            sub = "One-time"
        ctk.CTkLabel(text, text=sub, font=("Segoe UI", 10), text_color=ACCENT if t["streak"] else MUTED,
                     anchor="w", height=16).pack(anchor="w")

        delete_button = ctk.CTkButton(row, text="✕", width=32, height=32, corner_radius=8, fg_color="transparent",
                      hover_color="#2a1520", text_color=MUTED, font=("Segoe UI Symbol", 13),
                      command=lambda: self.confirm_delete_task(t))
        delete_button.pack(side="right", padx=10)

        running = self.task_timer.task_id == t["id"]
        if running or not t["done"]:
            ctk.CTkButton(row, text="\u25a0  Stop" if running else "\u25b6  Start", width=82, height=32,
                          corner_radius=8, font=("Segoe UI", 12),
                          fg_color="#7c3aed" if running else "#1f1f2a",
                          hover_color="#6d28d9" if running else "#2a2a38",
                          command=self.stop_task if running else lambda: self.start_task(t)).pack(side="right")

    # --- timing a task ---
    def start_task(self, t):
        """Starts timing this task. One that was already running is stopped and logged first."""
        if self.task_timer.task_id is not None and not self.stop_task():
            return
        self.task_timer.start(t["id"], t["title"], datetime.now())
        self.iris_says(self.companion.line("start"))
        self.show_task_timer()
        self.update_tasks()

    def stop_task(self, redraw=True):
        """Logs the timed task into the journal. False if the journal could not be written."""
        timer = self.task_timer
        if timer.task_id is None:
            return True
        line = log_line(timer.title, timer.started_at, datetime.now(), format_time(timer.elapsed()))
        if not self.add_to_journal(timer.started_at.date(), line):
            self.task_timer_name.configure(text="Journal is busy. Press Stop again.")
            return False
        try:
            add_task_time(timer.task_id, timer.started_at.date().isoformat(), timer.elapsed())
        except sqlite3.OperationalError as error:  # the journal already has the line
            print("task time:", error)
        timer.clear()
        if redraw:
            self.show_task_timer()
            self.update_tasks()
        return True

    def add_to_journal(self, day, line):
        """Adds a line to that day's entry without losing text still being typed."""
        if day == self.journal_day and not self.save_journal():
            return False
        try:
            body = get_entry(day.isoformat()).rstrip()
            save_entry(day.isoformat(), f"{body}\n{line}" if body else line)
        except sqlite3.OperationalError:
            return False
        if day == self.journal_day:
            self.load_journal(day)
        return True

    def show_task_timer(self):
        running = self.task_timer.task_id is not None
        self.task_timer_name.configure(
            text=shorten(self.task_timer.title, 60) if running
            else "Press \u25b6 Start on a task to time it. The time goes into your journal.",
            text_color="white" if running else MUTED)
        self.task_timer_stop.configure(state="normal" if running else "disabled")
        self.show_task_clock()

    def show_task_clock(self):
        seconds = self.task_timer.elapsed()
        self.task_timer_clock.configure(
            text=f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}")

    def task_timer_tick(self):
        if self.task_timer.task_id is not None:
            self.show_task_clock()
        self.after(1000, self.task_timer_tick)

    def toggle_task(self, task_id, done):
        today = datetime.now().strftime('%Y-%m-%d')
        set_task_done(task_id, today, done)
        if done and self.task_timer.task_id == task_id:
            self.stop_task(redraw=False)
            self.show_task_timer()
        if done:
            all_done = all(t["done"] for t in get_tasks(today))
            self.iris_says(self.companion.line("all_done" if all_done else "task_done"))
        self.after(10, self.update_tasks)  # redraw after the checkbox finishes its own update

    def confirm_delete_task(self, t):
        extra = "\nIts streak history will be removed too." if t["repeat"] else ""
        if messagebox.askyesno("Delete task", f"Delete \u201c{shorten(t['title'], 60)}\u201d?{extra}"):
            if self.task_timer.task_id == t["id"]:
                self.stop_task(redraw=False)
                self.task_timer.clear()
                self.show_task_timer()
            delete_task(t["id"])
            self.update_tasks()

    # ==========================================
    # TAB 5: CLOCK
    # ==========================================
    def build_clock_tab(self):
        main_frame = ctk.CTkFrame(self.tab_clock, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)

        self.page_header(main_frame, "Clock", "Switch to another app or minimise this one and a small floating clock keeps counting.")

        self.clock_mode = ctk.StringVar(value="Timer")
        ctk.CTkSegmentedButton(
            main_frame, values=["Timer", "Stopwatch"], variable=self.clock_mode, width=260, height=38, font=("Segoe UI", 13),
            command=lambda v: self.refresh_clock_view(), fg_color=PANEL, selected_color="#7c3aed",
            selected_hover_color="#6d28d9", unselected_color=PANEL, unselected_hover_color="#1c1c26",
            text_color="white",
        ).pack(anchor="w", pady=(0, 14))

        card = self.panel(main_frame)
        card.pack(fill="both", expand=True)
        center = ctk.CTkFrame(card, fg_color="transparent")
        center.place(relx=0.5, rely=0.46, anchor="center")

        self.clock_status = ctk.CTkLabel(center, text="Set a time", font=("Segoe UI", 14), text_color=MUTED)
        self.clock_status.pack()

        # the big readout; in Timer mode it is swapped for editable H : M : S boxes until you press Start
        holder = ctk.CTkFrame(center, fg_color="transparent", width=560, height=120)
        holder.pack(pady=(6, 4))
        holder.pack_propagate(False)
        self.clock_display = ctk.CTkLabel(holder, text="00:25:00", font=("Segoe UI", 84, "bold"), text_color="white")
        self.timer_inputs = ctk.CTkFrame(holder, fg_color="transparent")
        self.t_h, self.t_m, self.t_s = ctk.StringVar(value="0"), ctk.StringVar(value="25"), ctk.StringVar(value="0")
        for i, (var, label) in enumerate(((self.t_h, "h"), (self.t_m, "min"), (self.t_s, "sec"))):
            box = ctk.CTkFrame(self.timer_inputs, fg_color="transparent")
            box.pack(side="left", padx=10)
            ctk.CTkEntry(box, textvariable=var, width=120, height=80, justify="center", font=("Segoe UI", 48, "bold"),
                         fg_color=BG, border_color=BORDER, text_color="white").pack()
            ctk.CTkLabel(box, text=label, font=("Segoe UI", 11), text_color=MUTED).pack(pady=(2, 0))
            var.trace_add("write", lambda *a: self.refresh_clock_view())
        self.clock_editing = None
        self.presets_shown = True

        self.presets_frame = ctk.CTkFrame(center, fg_color="transparent")
        self.presets_frame.pack(pady=(0, 6))
        for label, secs in (("5 min", 300), ("10 min", 600), ("25 min", 1500), ("45 min", 2700), ("1 hour", 3600)):
            ctk.CTkButton(self.presets_frame, text=label, width=76, height=30, corner_radius=8, font=("Segoe UI", 12),
                          fg_color="#1a1a22", hover_color="#23232d", text_color=SOFT,
                          command=lambda s=secs: self.set_timer_inputs(s)).pack(side="left", padx=4)

        btns = ctk.CTkFrame(center, fg_color="transparent")
        btns.pack(pady=(16, 0))
        self.clock_start_btn = ctk.CTkButton(btns, text="Start", width=150, height=46, corner_radius=10,
                                             font=("Segoe UI", 15, "bold"), fg_color="#7c3aed", hover_color="#6d28d9",
                                             command=self.clock_start_pause)
        self.clock_start_btn.pack(side="left", padx=6)
        self.clock_reset_btn = ctk.CTkButton(btns, text="Reset", width=110, height=46, corner_radius=10,
                                             font=("Segoe UI", 14), fg_color="#1a1a22", hover_color="#23232d",
                                             text_color=SOFT, command=self.clock_reset, state="disabled")
        self.clock_reset_btn.pack(side="left", padx=6)

        ctk.CTkButton(center, text="🍅  Pomodoro 25 / 5", width=272, height=36, corner_radius=10,
                      font=("Segoe UI", 13), fg_color="#1a1a22", hover_color="#23232d", text_color=SOFT,
                      command=self.start_pomodoro).pack(pady=(10, 0))

    def start_pomodoro(self):
        """25 minutes of focus and 5 of break, over and over until Reset."""
        self.clock_mode.set("Timer")
        self.clock.t_reset()
        self.clock.t_toggle(self.pomodoro.start())
        self.companion.skip_start()
        self.iris_says(self.companion.line("focus"))
        self.refresh_clock_view()
        self.update_mini()

    def set_timer_inputs(self, secs):
        h, rem = divmod(secs, 3600)
        self.t_h.set(str(h))
        self.t_m.set(str(rem // 60))
        self.t_s.set(str(rem % 60))

    def read_timer_inputs(self):
        def num(var, cap):
            try:
                return max(0, min(cap, int(var.get().strip() or 0)))
            except ValueError:
                return 0
        return num(self.t_h, 99) * 3600 + num(self.t_m, 999) * 60 + num(self.t_s, 999)

    def clock_start_pause(self):
        if self.clock_mode.get() == "Timer":
            self.clock.t_toggle(self.read_timer_inputs())
        else:
            self.clock.s_toggle()
        self.refresh_clock_view()
        self.update_mini()

    def clock_reset(self):
        if self.clock_mode.get() == "Timer":
            self.clock.t_reset()
            self.pomodoro.stop()
        else:
            self.clock.s_reset()
        self.refresh_clock_view()
        self.update_mini()

    def refresh_clock_view(self):
        c = self.clock
        if self.clock_mode.get() == "Timer":
            state = c.t_state
            editing = state == "idle"
            secs = self.read_timer_inputs() if editing else math.ceil(c.t_remaining() - 1e-9)
            status = {"idle": "Set a time", "running": "Counting down", "paused": "Paused", "done": "Time's up!"}[state]
            btn = {"idle": "Start", "running": "Pause", "paused": "Resume", "done": "Restart"}[state]
        else:
            state = c.s_state
            editing = False
            secs = int(c.s_value())
            status = {"idle": "Ready", "running": "Running", "paused": "Paused"}[state]
            btn = {"idle": "Start", "running": "Pause", "paused": "Resume"}[state]

        if self.clock_mode.get() == "Timer" and self.pomodoro.active and state in ("running", "paused"):
            status = self.pomodoro.label() + ("  ·  paused" if state == "paused" else "")

        if editing != self.clock_editing:  # swap the big readout and the editable boxes
            self.clock_editing = editing
            if editing:
                self.clock_display.pack_forget()
                self.timer_inputs.pack(expand=True)
            else:
                self.timer_inputs.pack_forget()
                self.clock_display.pack(expand=True)
        show_presets = self.clock_mode.get() == "Timer" and editing
        if show_presets != self.presets_shown:
            self.presets_shown = show_presets
            if show_presets:
                self.presets_frame.pack(pady=(0, 6), after=self.clock_display.master)
            else:
                self.presets_frame.pack_forget()

        text = fmt_hms(secs)
        if self.clock_display.cget("text") != text:
            self.clock_display.configure(text=text)
        color = PINK if state == "done" else "white"
        if self.clock_display.cget("text_color") != color:
            self.clock_display.configure(text_color=color)
        if self.clock_status.cget("text") != status:
            self.clock_status.configure(text=status, text_color=PINK if state == "done" else MUTED)
        if self.clock_start_btn.cget("text") != btn:
            self.clock_start_btn.configure(text=btn)
        reset_state = "normal" if state != "idle" else "disabled"
        if self.clock_reset_btn.cget("state") != reset_state:
            self.clock_reset_btn.configure(state=reset_state)

    # ==========================================
    # TAB 6: JOURNAL
    # ==========================================
    def build_journal_tab(self):
        main_frame = ctk.CTkFrame(self.tab_journal, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=26)
        self.journal_day = datetime.now().date()
        self.journal_saved = ""
        self.journal_entries = None

        right = self.page_header(main_frame, "Journal", "A few lines about each day.")

        def arrow(text, delta):
            btn = ctk.CTkButton(right, text=text, width=34, height=34, corner_radius=8, fg_color=PANEL,
                                hover_color="#1c1c26", border_width=1, border_color=BORDER,
                                text_color=ACCENT, command=lambda: self.step_journal(delta))
            return btn

        arrow("‹", -1).pack(side="left")
        self.journal_label = ctk.CTkLabel(right, text="Today", width=150, font=("Segoe UI", 13, "bold"),
                                          text_color="white")
        self.journal_label.pack(side="left", padx=4)
        self.journal_next = arrow("›", 1)
        self.journal_next.pack(side="left")

        columns = ctk.CTkFrame(main_frame, fg_color="transparent")
        columns.pack(fill="both", expand=True)
        columns.grid_rowconfigure(0, weight=1)
        columns.grid_columnconfigure(0, weight=1)

        page = self.panel(columns)
        page.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.journal_status = ctk.CTkLabel(page, text="", font=("Segoe UI", 11), text_color=MUTED, anchor="w")
        self.journal_status.pack(side="bottom", fill="x", padx=20, pady=(0, 10))
        self.journal_text = ctk.CTkTextbox(page, fg_color=PANEL, text_color="white", font=("Segoe UI", 14),
                                           wrap="word", undo=True, border_width=0)
        self.journal_text.pack(fill="both", expand=True, padx=14, pady=(14, 4))

        side = ctk.CTkFrame(columns, fg_color="transparent", width=230)
        side.grid(row=0, column=1, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkLabel(side, text="PAST ENTRIES", font=("Segoe UI", 10, "bold"), text_color="#4b5563",
                     anchor="w").pack(fill="x", padx=4, pady=(0, 4))
        self.journal_list = ctk.CTkScrollableFrame(side, fg_color=PANEL, corner_radius=14,
                                                   border_width=1, border_color=BORDER)
        self.journal_list.pack(fill="both", expand=True)

    def update_journal(self):
        self.load_journal(datetime.now().date())

    def step_journal(self, delta):
        self.open_journal(self.journal_day + timedelta(days=delta))

    def open_journal(self, day):
        if day <= datetime.now().date() and self.save_journal():  # stay put if saving failed
            self.load_journal(day)

    def load_journal(self, day):
        self.journal_day = day
        body = get_entry(day.isoformat())
        self.journal_text.delete("1.0", "end")
        self.journal_text.insert("1.0", body)
        self.journal_text.edit_reset()  # Ctrl+Z must not bring back another day's text
        self.journal_saved = body
        self.label_journal_day()
        self.refresh_journal_list()

    def label_journal_day(self):
        back = (datetime.now().date() - self.journal_day).days
        self.journal_label.configure(
            text={0: "Today", 1: "Yesterday"}.get(back, self.journal_day.strftime('%d %b %Y')))
        self.journal_next.configure(state="normal" if back > 0 else "disabled")
        tracked = sum(get_hourly_time(self.journal_day.isoformat()).values())
        self.journal_status.configure(
            text=f"{self.journal_day.strftime('%A')}  ·  {format_time(tracked)} tracked  ·  saves automatically")

    def save_journal(self):
        """Write the open entry if it changed. False if it could not be saved."""
        body = self.journal_text.get("1.0", "end-1c")
        if body == self.journal_saved:
            return True
        try:
            save_entry(self.journal_day.isoformat(), body)
        except sqlite3.OperationalError:  # database busy; the next tick tries again
            self.journal_status.configure(text="Not saved yet, retrying...")
            return False
        self.journal_saved = body
        self.label_journal_day()
        self.refresh_journal_list()
        return True

    def refresh_journal_list(self):
        entries = [(day, shorten((body.strip().splitlines() or [""])[0], 28)) for day, body in get_entries()]
        if entries == self.journal_entries:
            return
        self.journal_entries = entries
        for widget in self.journal_list.winfo_children():
            widget.destroy()
        if not entries:
            ctk.CTkLabel(self.journal_list, text="No entries yet.", font=("Segoe UI", 13),
                         text_color=MUTED).pack(pady=24)
            return
        for key, first_line in entries:
            day = datetime.strptime(key, '%Y-%m-%d').date()
            ctk.CTkButton(self.journal_list, text=f"{day.strftime('%a %d %b %Y')}\n{first_line}", anchor="w",
                          height=46, corner_radius=8, font=("Segoe UI", 12), fg_color="transparent",
                          hover_color="#1a1a22", text_color="white",
                          command=lambda d=day: self.open_journal(d)).pack(fill="x", pady=1)

    def journal_tick(self):
        if self.active_tab == "Journal":
            self.save_journal()
        self.after(1000, self.journal_tick)

    def on_close(self):
        if not self.save_journal() and not messagebox.askyesno(
                "Journal not saved", "Your last journal changes could not be saved. Close anyway?"):
            return
        if not self.stop_task(redraw=False) and not messagebox.askyesno(
                "Task time not saved", "The running task could not be logged. Close anyway?"):
            return
        self.destroy()

    def clock_tick(self):
        if self.clock.t_poll():
            self.ring()
            if self.pomodoro.active:  # straight on to the next block
                self.clock.t_reset()
                self.clock.t_toggle(self.pomodoro.advance())
                self.iris_says(self.companion.line("break" if self.pomodoro.on_break else "focus"))
        if self.active_tab == "Clock":
            self.refresh_clock_view()
        self.update_mini()
        self.after(200, self.clock_tick)

    def ring(self, times=3):
        try:
            if winsound:
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
            else:
                self.bell()
        except Exception:
            pass
        if times > 1:
            self.after(900, lambda: self.ring(times - 1))

    # --- floating mini clock (shown whenever the app is minimised or another program is in front) ---
    def main_window_in_front(self):
        """True while you are actually working in the app (not minimised, not alt-tabbed away)."""
        if self.state() not in ("normal", "zoomed"):
            return False
        try:
            focused = self.focus_displayof()  # None when another program has the keyboard focus
            return focused is not None and focused.winfo_toplevel() not in (
                self.mini, getattr(self.mini, "perch", None))
        except Exception:
            return True

    def update_mini(self):
        mode = self.clock.active_mode()
        if mode == "Timer":
            state, secs = self.clock.t_state, math.ceil(self.clock.t_remaining() - 1e-9)
        elif mode == "Stopwatch":
            state, secs = self.clock.s_state, int(self.clock.s_value())
        else:
            state, secs = None, 0
        line = self.companion.update(mode, state)  # keeps counting while the app is in front too
        minimised = self.state() == "iconic"
        if minimised or (mode and not self.main_window_in_front()):
            if self.mini is None:
                self.mini = MiniClock(self)
            if mode:
                self.mini.set_view(mode, fmt_mini(secs), state)
            else:  # nothing running yet: show the timer as it is set, ready to start
                self.mini.set_view("Timer", fmt_mini(self.read_timer_inputs()), "idle")
            self.mini.show()
        elif self.mini is not None:
            self.mini.hide()
        if line:
            self.iris_says(line)

    def companion_toggle_mute(self):
        """The speaker button on the mini clock."""
        if self.companion.volume == 0:  # dragged to silent: the button brings her back
            self.companion.volume, self.companion.muted = 100, False
            save_volume(100)
        else:
            self.companion.muted = not self.companion.muted
        self.show_volume()

    def set_companion_volume(self, value):
        """The volume bar on the dashboard."""
        self.companion.volume, self.companion.muted = int(round(value)), False
        save_volume(self.companion.volume)
        self.show_volume()

    def show_volume(self):
        """Keeps the bar and the mini clock's speaker button in step."""
        silent = self.companion.muted or self.companion.volume == 0
        self.volume_bar.set(0 if self.companion.muted else self.companion.volume)
        self.volume_icon.configure(text="🔇" if silent else "🔊")
        if self.mini is not None:
            self.mini.set_muted(silent)

    def mini_toggle(self):
        mode = self.clock.active_mode()
        if mode == "Timer":
            if self.clock.t_state == "done":
                self.clock.t_reset()  # the ✕ button dismisses a finished timer
            else:
                self.clock.t_toggle()
        elif mode == "Stopwatch":
            self.clock.s_toggle()
        else:  # nothing running: start the timer (does nothing if it is set to zero)
            self.clock.t_toggle(self.read_timer_inputs())
        self.update_mini()
        if self.active_tab == "Clock":
            self.refresh_clock_view()

    def restore_from_mini(self):
        self.deiconify()
        self.state("normal")
        self.attributes("-topmost", True)   # forces the window above other programs...
        self.after(150, lambda: self.attributes("-topmost", False))  # ...then lets it behave normally
        self.lift()
        self.focus_force()
        self.update_mini()


if __name__ == "__main__":
    app = Dashboard()
    app.mainloop()