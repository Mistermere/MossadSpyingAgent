import csv
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageTk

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
# Black surfaces, off-white text and one olive-green accent for anything that shows data or can be pressed.
BG = "#000000"
SIDEBAR = "#000000"
PANEL = "#111111"
SHADE = "#1F1F1F"      # hover and selected backgrounds
LINE = "#2C2C2C"       # hairlines and secondary buttons
STRONG = "#5A5A5A"
WHITE = "#F5F5F5"      # text
SILVER = "#ABABAB"     # secondary text
LEAF = "#6B8E5A"
LEAF_HOVER = "#7BA168" # hovered buttons
LEAF_SOFT = "#4F6943"  # quieter squares
TILE_BG = HL_BG = PANEL
BORDER = HL_BORDER = TRACK = LINE
MUTED = SOFT = SILVER
ACCENT = PINK = GREEN = LEAF
RED = "#FF9B8A"        # warnings in the floating clock's form
NAV_ACTIVE = PANEL    # darker than other highlights so the green label stays readable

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
SCHEMA = (CREATE_SQL, TASKS_SQL, TASK_LOG_SQL, JOURNAL_SQL)


# --- DATABASE FUNCTIONS ---
_conn = None


def db():
    """One shared connection (UI thread only), with tables and index created on first use."""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH)
        for stmt in SCHEMA:
            _conn.execute(stmt)
        try:  # makes single-day lookups and daily totals much faster on a long history
            _conn.execute("CREATE INDEX IF NOT EXISTS usage_by_time ON app_usage(start_time, duration_seconds)")
            _conn.commit()
        except sqlite3.OperationalError:
            pass  # the tracker is writing right now; it gets created on a later start
    return _conn


def run_query(sql, params=()):
    """Run a query, creating the tables first so the dashboard works even before the tracker has."""
    return db().execute(sql, params).fetchall()


def db_write(sql, params=()):
    conn = db()
    with conn:  # commits, or rolls back on error
        return conn.execute(sql, params).lastrowid


def day_range(date_str):
    """Bounds for start_time on one day. '~' sorts after any time of day."""
    return date_str, date_str + "~"


_older_days = (None, {})  # (cutoff day, totals before it): old days no longer change


def _totals(where, cutoff):
    rows = run_query(f"""
        SELECT substr(start_time, 1, 10) AS day, SUM(duration_seconds)
        FROM app_usage
        WHERE start_time {where} ?
        GROUP BY day
    """, (cutoff,))
    return {day: secs or 0 for day, secs in rows}


def get_daily_time():
    """Seconds per day. Only the last week is re-read; a long session is saved with an earlier start."""
    global _older_days
    cutoff = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
    if _older_days[0] != cutoff:
        _older_days = (cutoff, _totals("<", cutoff))
    return {**_older_days[1], **_totals(">=", cutoff)}


def get_hourly_time(date_str):
    rows = run_query('''
        SELECT CAST(substr(start_time, 12, 2) AS INTEGER) AS hr, SUM(duration_seconds)
        FROM app_usage
        WHERE start_time >= ? AND start_time < ?
        GROUP BY hr
    ''', day_range(date_str))
    return {hr: secs or 0 for hr, secs in rows}


def get_site_totals(date_str):
    """Everything tracked on one day: [(title, app_name, seconds)], biggest first."""
    return run_query('''
        SELECT window_title, MAX(app_name), SUM(duration_seconds) AS total_seconds
        FROM app_usage
        WHERE start_time >= ? AND start_time < ?
        GROUP BY window_title
        ORDER BY total_seconds DESC
    ''', day_range(date_str))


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
        WHERE start_time >= ? AND start_time < ? AND duration_seconds >= 60
        GROUP BY window_title
        ORDER BY total_duration DESC
        LIMIT 30
    ''', day_range(date_str))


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


# --- FORMATTING HELPERS ---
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


def _load_font(bold, px):
    names = ["segoeuib.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf"] if bold else ["segoeui.ttf", "DejaVuSans.ttf"]
    for name in names:
        try:
            return ImageFont.truetype(name, max(1, int(round(px))))
        except OSError:
            continue
    return ImageFont.load_default()


def nice_time_scale(values):
    """Top of the hourly chart: at least one full hour, so a quiet day doesn't look busy."""
    return max([3600] + list(values))


def render_hours(w, h, scale, hourly, hover=None, now_hour=None):
    """24 rounded bars, one per hour, with a labelled axis underneath."""
    SS = 2
    axis_h = int(20 * scale)
    plot_h = max(1, h - axis_h)
    slot = w / 24
    bar_w = slot * 0.62
    top = nice_time_scale(hourly.values())

    big = Image.new("RGB", (w * SS, plot_h * SS), PANEL)
    d = ImageDraw.Draw(big)
    for hr in range(24):
        secs = hourly.get(hr, 0)
        x = hr * slot + (slot - bar_w) / 2
        bar_h = max(secs / top * plot_h, 6 * scale) if secs else 3 * scale
        if hr == hover or (hr == now_hour and secs):
            color = WHITE  # current or hovered hour
        else:
            color = LEAF if secs else LINE
        box = [x * SS, (plot_h - bar_h) * SS, (x + bar_w) * SS, plot_h * SS - 1]
        d.rounded_rectangle(box, radius=min(bar_w, bar_h) * SS / 2.5, fill=color)

    base = Image.new("RGB", (w, h), PANEL)
    base.paste(big.resize((w, plot_h), Image.LANCZOS), (0, 0))
    d = ImageDraw.Draw(base)
    font = _load_font(False, 11 * scale)
    for hr in (0, 6, 12, 18):
        d.text((hr * slot + (slot - bar_w) / 2, h - 2), f"{hr:02d}:00", font=font, fill=MUTED, anchor="ls")
    return base


def hour_at(w, x):
    """Index of the hour column under x."""
    return min(23, max(0, int(x / (w / 24)))) if w > 0 else None


HEAT_WEEKS = 20


def heat_layout(w, scale, max_cell=28):
    """(cell, dot, height) of a week-per-column grid on a canvas `w` px wide."""
    cell = min(w / (HEAT_WEEKS - 0.25), max_cell * scale)
    dot = cell * 0.75
    return cell, dot, int(6 * cell + dot) + 2


def render_heatmap(w, h, scale, cells, hover=None):
    """Calendar grid: columns are weeks, rows are Monday to Sunday, today is last."""
    SS = 2
    cell, dot, _ = heat_layout(w, scale)
    big = Image.new("RGB", (w * SS, h * SS), PANEL)
    d = ImageDraw.Draw(big)
    for i, color in enumerate(cells):
        col, row = divmod(i, 7)
        box = [col * cell * SS, row * cell * SS, (col * cell + dot) * SS, (row * cell + dot) * SS]
        outline = WHITE if i == hover else None  # visible on either
        d.rounded_rectangle(box, radius=dot * SS * 0.28, fill=color, outline=outline, width=2 * SS)
    return big.resize((w, h), Image.LANCZOS)


def heat_at(w, scale, count, x, y):
    """Index of the day under pixel (x, y), or None."""
    cell, _, _ = heat_layout(w, scale)
    col, row = int(x // cell), int(y // cell)
    idx = col * 7 + row
    return idx if 0 <= row < 7 and col >= 0 and 0 <= idx < count else None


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
        self.geometry("290x74")  # form starts hidden; the bulb button opens it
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
        self.time_label = ctk.CTkLabel(top, text="00:00", font=("Segoe UI", 28, "bold"), text_color=WHITE,
                                       anchor="w", height=34)
        self.time_label.place(x=14, y=28)
        self.open_btn = ctk.CTkButton(top, text="⤢", width=36, height=36, corner_radius=18,
                                      font=("Segoe UI Symbol", 14), fg_color=SHADE, hover_color=LINE,
                                      command=app.restore_from_mini)
        self.open_btn.place(relx=1.0, x=-14, rely=0.5, anchor="e")
        self.toggle_btn = ctk.CTkButton(top, text="⏸", width=36, height=36, corner_radius=18,
                                        font=("Segoe UI Symbol", 14), fg_color=LEAF, hover_color=LEAF_HOVER, text_color=BG,
                                        command=app.mini_toggle)
        self.toggle_btn.place(relx=1.0, x=-58, rely=0.5, anchor="e")

        self.form_btn = ctk.CTkButton(top, text="💡", width=36, height=36, corner_radius=18,
                                      font=("Segoe UI Symbol", 14), fg_color=SHADE, hover_color=LINE,
                                      command=self.toggle_form)
        self.form_btn.place(relx=1.0, x=-102, rely=0.5, anchor="e")

        # item form: name, site price, expected price -> Google Sheet
        self.form = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=0)
        self.form_open = False
        self.entries = []
        for hint in ("Name", "Site price", "Expected price"):
            entry = ctk.CTkEntry(self.form, placeholder_text=hint, height=30, font=("Segoe UI", 12),
                                 fg_color=BG, border_color=BORDER, text_color=WHITE)
            entry.pack(fill="x", padx=12, pady=(0, 5))
            # a borderless window doesn't always take the keyboard on click
            entry.bind("<Button-1>", lambda e: e.widget.focus_force())
            entry.bind("<Return>", lambda e: self.send())
            self.entries.append(entry)
        self.send_btn = ctk.CTkButton(self.form, text="Send", height=30, fg_color=LEAF, text_color=BG,
                                      hover_color=LEAF_HOVER, command=self.send)
        self.send_btn.pack(fill="x", padx=12)
        self.send_status = ctk.CTkLabel(self.form, text="", height=18, font=("Segoe UI", 10), text_color=MUTED)
        self.send_status.pack()
        self._sending = False

        for widget in (body, top, self.mode_label, self.time_label):  # drag from anywhere that isn't a button
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._drag)

    def toggle_form(self):
        self.form_open = not self.form_open
        if self.form_open:
            self.form.pack(fill="x")
            self.geometry("290x236")
            self.form_btn.configure(fg_color=STRONG, hover_color=STRONG)
        else:
            self.form.pack_forget()
            self.geometry("290x74")
            self.form_btn.configure(fg_color=SHADE, hover_color=LINE)
            self.focus_set()  # don't keep typing into hidden boxes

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

    def set_view(self, mode, text, state):
        view = (mode, text, state)
        if view == self._last:
            return
        self._last = view
        suffix = {"paused": "  ·  PAUSED", "done": "  ·  TIME'S UP"}.get(state, "")
        self.mode_label.configure(text=mode.upper() + suffix, text_color=PINK if state == "done" else ACCENT)
        self.time_label.configure(text=text, text_color=SOFT if state == "paused" else WHITE)
        self.toggle_btn.configure(text={"running": "⏸", "done": "✕"}.get(state, "▶"))

    def show(self):
        if not self._placed:  # first time: top-right corner of the screen
            scale = self.app.ui_scale()
            x = self.winfo_screenwidth() - int(290 * scale) - 24
            self.wm_geometry(f"+{x}+40")
            self._placed = True
        if not self.winfo_viewable():
            self.deiconify()
        self.attributes("-topmost", True)
        self.lift()

    def hide(self):
        if self.winfo_viewable():
            self.withdraw()


# --- UI APPLICATION ---
FONT = "Segoe UI"
NAV = (("TIME", ("Overview", "Activity", "Websites")), ("FOCUS", ("Tasks", "Clock", "Journal")))
TAB_ORDER = [name for _, names in NAV for name in names]


class HourChart(ctk.CTkFrame):
    """Bar chart of one day's hours, with a hover readout above it."""

    def __init__(self, parent, app, height=96):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.hourly, self.now_hour, self.hover, self.photo, self.drawn = {}, None, None, None, None
        self.readout = ctk.CTkLabel(self, text="", font=(FONT, 11), text_color=MUTED, height=16, anchor="e")
        self.readout.pack(fill="x")
        self.canvas = ctk.CTkCanvas(self, height=int(height * app.ui_scale()), width=10, bg=PANEL,
                                    highlightthickness=0)
        self.canvas.pack(fill="x", pady=(4, 0))
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Motion>", lambda e: self.set_hover(hour_at(self.canvas.winfo_width(), e.x)))
        self.canvas.bind("<Leave>", lambda e: self.set_hover(None))

    def set_data(self, hourly, now_hour=None):
        self.hourly, self.now_hour = hourly, now_hour
        self.describe_hover()
        self.draw()

    def set_hover(self, hr):
        if hr != self.hover:
            self.hover = hr
            self.describe_hover()
            self.draw()

    def describe_hover(self):
        if self.hover is not None:
            text = f"{self.hover:02d}:00 to {(self.hover + 1) % 24:02d}:00  ·  {format_time(self.hourly.get(self.hover, 0))}"
        elif any(self.hourly.values()):
            peak = max(self.hourly, key=self.hourly.get)
            text = f"Busiest hour starts at {peak:02d}:00"
        else:
            text = ""
        self.readout.configure(text=text)

    def draw(self):
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or h <= 1:
            return
        key = (w, h, sorted(self.hourly.items()), self.hover, self.now_hour)
        if key == self.drawn:
            return
        self.drawn = key
        self.photo = ImageTk.PhotoImage(render_hours(w, h, self.app.ui_scale(), self.hourly,
                                                     self.hover, self.now_hour))
        c.delete("all")
        c.create_image(0, 0, image=self.photo, anchor="nw")


class Dashboard(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Tabwise Tracker")
        self.geometry("1180x760")
        self.minsize(1000, 700)
        self.configure(fg_color=BG)

        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.daily_data = {}
        self.active_tab = "Overview"
        self.clock = ClockModel()
        self.mini = None

        self.create_sidebar()
        ctk.CTkFrame(self, width=1, fg_color=LINE, corner_radius=0).grid(row=0, column=1, sticky="ns")

        self.content_container = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.content_container.grid(row=0, column=2, sticky="nsew")
        self.content_container.grid_rowconfigure(0, weight=1)
        self.content_container.grid_columnconfigure(0, weight=1)

        self.tabs = {name: ctk.CTkFrame(self.content_container, fg_color="transparent") for name in TAB_ORDER}
        self.build_overview_tab()
        self.build_activity_tab()
        self.build_websites_tab()
        self.build_tasks_tab()
        self.build_clock_tab()
        self.build_journal_tab()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        for i, name in enumerate(TAB_ORDER, 1):  # Ctrl+1 ... Ctrl+5 switch screens
            self.bind(f"<Control-Key-{i}>", lambda e, n=name: self.show_tab(n))

        self.show_tab("Overview")
        self.after(30000, self.auto_refresh)
        self.after(200, self.clock_tick)
        self.after(1000, self.journal_tick)

    # ------------------------------------------------------------------
    # Shared pieces
    # ------------------------------------------------------------------
    def create_sidebar(self):
        side = ctk.CTkFrame(self, width=190, corner_radius=0, fg_color=SIDEBAR)
        side.grid(row=0, column=0, sticky="nsew")
        side.pack_propagate(False)

        ctk.CTkLabel(side, text="tabwise", font=(FONT, 20, "bold"), text_color=WHITE,
                     anchor="w").pack(fill="x", padx=24, pady=(24, 12))
        ctk.CTkLabel(side, text="Perseverence", font=(FONT, 11), text_color=SILVER,
                     anchor="w").pack(side="bottom", fill="x", padx=24, pady=20)

        self.nav_buttons = {}
        for group, names in NAV:
            ctk.CTkLabel(side, text=group, font=(FONT, 11, "bold"), text_color=MUTED, height=18,
                         anchor="w").pack(fill="x", padx=24, pady=(18, 6))
            for name in names:
                btn = ctk.CTkButton(side, text=name, anchor="w", height=36, corner_radius=8, font=(FONT, 13),
                                    fg_color="transparent", hover_color=SHADE, text_color=MUTED,
                                    command=lambda n=name: self.show_tab(n))
                btn.pack(fill="x", padx=12, pady=1)
                self.nav_buttons[name] = btn

    def show_tab(self, tab_name):
        if self.active_tab == "Journal":
            self.save_journal()  # don't lose the last words when leaving
        self.active_tab = tab_name
        for frame in self.tabs.values():
            frame.grid_forget()
        self.tabs[tab_name].grid(row=0, column=0, sticky="nsew")
        {"Overview": self.update_overview, "Activity": self.update_activity, "Websites": self.update_websites,
         "Tasks": self.update_tasks, "Clock": self.refresh_clock_view,
         "Journal": self.update_journal}[tab_name]()

        for name, btn in self.nav_buttons.items():
            active = name == tab_name
            btn.configure(fg_color=NAV_ACTIVE if active else "transparent",
                          hover_color=NAV_ACTIVE if active else SHADE,
                          text_color=LEAF if active else MUTED,
                          font=(FONT, 13, "bold" if active else "normal"))

    def auto_refresh(self):
        if self.active_tab == "Overview":
            self.update_overview()
        elif self.active_tab == "Tasks" and self.tasks_date != datetime.now().strftime('%Y-%m-%d'):
            self.update_tasks()  # midnight passed: daily tasks reset
        self.after(30000, self.auto_refresh)

    def ui_scale(self):
        try:
            return float(self._get_window_scaling())
        except Exception:
            return 1.0

    def page(self, name, title):
        """Padded page body with a large title; returns (body, header's right-hand side)."""
        body = ctk.CTkFrame(self.tabs[name], fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=22)
        header = ctk.CTkFrame(body, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(header, text=title, font=(FONT, 26, "bold"), text_color=WHITE, height=36,
                     anchor="w").pack(side="left")
        right = ctk.CTkFrame(header, fg_color="transparent", width=1, height=1)  # 1x1 when empty
        right.pack(side="right")
        return body, right

    def panel(self, parent, **kw):
        return ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=14, border_width=1,
                            border_color=BORDER, **kw)

    def scroll_panel(self, parent):
        frame = ctk.CTkScrollableFrame(parent, fg_color=PANEL, corner_radius=14, border_width=1,
                                       border_color=BORDER)
        frame.pack(fill="both", expand=True)
        return frame

    def outline_button(self, parent, text, command, width=88):
        return ctk.CTkButton(parent, text=text, width=width, height=32, corner_radius=8, font=(FONT, 12),
                             fg_color=PANEL, hover_color=SHADE, border_width=1, border_color=STRONG,
                             text_color=WHITE, command=command)

    def clear(self, frame):
        frame.generation = getattr(frame, "generation", 0) + 1  # cancels rows still waiting to be drawn
        for widget in frame.winfo_children():
            widget.destroy()

    def unchanged(self, frame, data):
        """True if `frame` already shows `data`, so its widgets can be kept."""
        if getattr(frame, "shown", None) == data:
            return True
        frame.shown = data
        return False

    def draw_in_batches(self, frame, items, build, start=0, generation=None):
        """Build long lists a few rows at a time so the window never freezes."""
        if generation is None:
            generation = frame.generation
        elif generation != frame.generation:
            return  # the list was cleared in the meantime
        for item in items[start:start + 8]:
            build(item)
        if start + 8 < len(items):
            self.after(1, lambda: self.draw_in_batches(frame, items, build, start + 8, generation))

    def empty_state(self, parent, text):
        ctk.CTkLabel(parent, text=text, font=(FONT, 13), text_color=MUTED).pack(pady=28)

    def build_usage_row(self, parent, name, sub, time_text, ratio, rank=None, padx=0, pady=3):
        """Name and time on one line, a proportion bar under them."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=padx, pady=pady)
        row.grid_columnconfigure(1, weight=1)
        if rank is not None:
            ctk.CTkLabel(row, text=str(rank), width=32, anchor="w", font=(FONT, 13, "bold"),
                         text_color=WHITE if rank <= 3 else MUTED).grid(row=0, column=0, rowspan=2)
        label = ctk.CTkFrame(row, fg_color="transparent")
        label.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(label, text=name, font=(FONT, 13), text_color=WHITE, height=20).pack(side="left")
        ctk.CTkLabel(label, text=sub, font=(FONT, 11), text_color=MUTED, height=20).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(row, text=time_text, font=(FONT, 13, "bold"), text_color=WHITE, height=20,
                     anchor="e").grid(row=0, column=2, sticky="e")
        bar = ctk.CTkProgressBar(row, height=4, corner_radius=2, fg_color=TRACK, progress_color=LEAF, width=10)
        bar.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(3, 0))
        bar.set(max(0.0, min(1.0, ratio)))

    # ==========================================
    # TAB 1: OVERVIEW
    # ==========================================
    def build_overview_tab(self):
        body, right = self.page("Overview", "Overview")
        self.outline_button(right, "Refresh", self.update_overview).pack(side="left", padx=(0, 8))
        self.outline_button(right, "Export", self.export_csv).pack(side="left")

        # --- hero: today's total beside today's shape ---
        hero = self.panel(body)
        hero.pack(fill="x")
        hero.grid_columnconfigure(1, weight=1)
        summary = ctk.CTkFrame(hero, fg_color="transparent", width=230, height=130)
        summary.grid(row=0, column=0, sticky="nw", padx=(22, 16), pady=16)
        summary.pack_propagate(False)
        ctk.CTkLabel(summary, text="Time today", font=(FONT, 13), text_color=MUTED, anchor="w").pack(fill="x")
        self.today_value = ctk.CTkLabel(summary, text="0m", font=(FONT, 46, "bold"), text_color=WHITE,
                                        anchor="w", height=60)
        self.today_value.pack(fill="x")
        self.today_delta = ctk.CTkLabel(summary, text="", font=(FONT, 12), text_color=WHITE, anchor="w", height=18)
        self.today_delta.pack(fill="x")
        self.today_sub = ctk.CTkLabel(summary, text="", font=(FONT, 11), text_color=MUTED, anchor="w", height=18)
        self.today_sub.pack(fill="x")
        self.today_chart = HourChart(hero, self)
        self.today_chart.grid(row=0, column=1, sticky="ew", padx=(0, 22), pady=14)

        # --- week / month / all time in one strip ---
        strip = self.panel(body)
        strip.pack(fill="x", pady=(12, 0))
        self.stats = []
        for i, title in enumerate(("This week", "This month", "All time")):
            strip.grid_columnconfigure(i * 2, weight=1, uniform="stats")
            if i:
                ctk.CTkFrame(strip, width=1, height=40, fg_color=LINE, corner_radius=0).grid(row=0, column=i * 2 - 1)
            cell = ctk.CTkFrame(strip, fg_color="transparent")
            cell.grid(row=0, column=i * 2, sticky="ew", padx=20, pady=10)
            ctk.CTkLabel(cell, text=title, font=(FONT, 12), text_color=MUTED, height=18, anchor="w").pack(fill="x")
            value = ctk.CTkLabel(cell, text="0m", font=(FONT, 22, "bold"), text_color=WHITE, height=30, anchor="w")
            value.pack(fill="x")
            sub = ctk.CTkLabel(cell, text="", font=(FONT, 11), text_color=MUTED, height=16, anchor="w")
            sub.pack(fill="x")
            self.stats.append((value, sub))

        # --- bottom: top sites and consistency ---
        bottom = ctk.CTkFrame(body, fg_color="transparent")
        bottom.pack(fill="both", expand=True, pady=(12, 0))
        bottom.grid_rowconfigure(0, weight=1)
        bottom.grid_columnconfigure(0, weight=1, uniform="bottom")
        bottom.grid_columnconfigure(1, weight=1, uniform="bottom")

        sites = self.panel(bottom)
        sites.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        head = ctk.CTkFrame(sites, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(12, 4))
        ctk.CTkLabel(head, text="Top today", font=(FONT, 15, "bold"), text_color=WHITE).pack(side="left")
        ctk.CTkButton(head, text="View all", width=64, height=28, fg_color="transparent", hover_color=SHADE,
                      text_color=WHITE, font=(FONT, 12),
                      command=lambda: self.show_tab("Websites")).pack(side="right")
        self.list_items_frame = ctk.CTkFrame(sites, fg_color="transparent")
        self.list_items_frame.pack(fill="x", padx=18, pady=(0, 10))

        prog = self.panel(bottom)
        prog.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(prog, text="Progression", font=(FONT, 15, "bold"), text_color=WHITE,
                     anchor="w").pack(fill="x", padx=18, pady=(12, 0))
        self.prog_summary = ctk.CTkLabel(prog, text="", font=(FONT, 12), text_color=MUTED, anchor="w")
        self.prog_summary.pack(fill="x", padx=18, pady=(0, 8))
        self.grid_canvas = ctk.CTkCanvas(prog, height=int(130 * self.ui_scale()), width=10, bg=PANEL,
                                         highlightthickness=0)
        self.grid_canvas.pack(fill="x", padx=18)
        self.tooltip_label = ctk.CTkLabel(prog, text="", font=(FONT, 11), text_color=MUTED, anchor="w")
        self.tooltip_label.pack(fill="x", padx=18, pady=(6, 8))
        self.grid_canvas.bind("<Configure>", lambda e: self.draw_heatmap())
        self.grid_canvas.bind("<Motion>", self.on_heat_motion)
        self.grid_canvas.bind("<Leave>", lambda e: self.set_hover(None))
        self.hover_idx, self.heat_cells, self.heat_info, self.heat_photo = None, [], [], None
        self.heat_drawn = None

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
        total_s = sum(daily.values())
        sites = get_site_totals(today_str)

        self.today_value.configure(text=format_time(today_s))
        diff = today_s - yesterday_s
        if diff > 0:
            delta = f"↑ {format_time(diff)} more than yesterday"
        elif diff < 0:
            delta = f"↓ {format_time(-diff)} less than yesterday"
        else:
            delta = "Same as yesterday"
        self.today_delta.configure(text=delta)
        self.today_sub.configure(text=f"{len(sites)} sites and apps")
        self.today_chart.set_data(get_hourly_time(today_str), now.hour)

        pct = round(week_s / total_s * 100) if total_s else 0
        for (value, sub), secs, note in zip(
                self.stats, (week_s, sum(month_days), total_s),
                (f"{pct}% of all time", f"{len(month_days)} active days", f"Across {len(daily)} days")):
            value.configure(text=format_time(secs))
            sub.configure(text=note)

        total_days, productive_days = get_progression_stats(daily)
        self.prog_summary.configure(text=f"{productive_days} of {total_days} tracked days were over 4 hours")
        self.draw_heatmap()

        if self.unchanged(self.list_items_frame, (today_s, sites)):
            return
        self.clear(self.list_items_frame)
        if not sites or today_s == 0:
            self.empty_state(self.list_items_frame, "Nothing tracked yet today.")
            return
        top, rest = sites[:4], sites[4:]
        rows = [(shorten(describe(t, a)[0], 26), secs) for t, a, secs in top]
        if rest:
            rows.append((f"{len(rest)} others", sum(r[2] for r in rest)))
        for name, secs in rows:
            self.build_usage_row(self.list_items_frame, name, f"{round(secs / today_s * 100)}%",
                                 format_time(secs), secs / today_s)

    def compute_days(self, daily, max_goal=7200):
        """Colour and tooltip for each day in the last HEAT_WEEKS calendar weeks, oldest first."""
        today = datetime.now().date()
        start = today - timedelta(days=today.weekday() + 7 * (HEAT_WEEKS - 1))
        cells, info = [], []
        for i in range((today - start).days + 1):
            day = start + timedelta(days=i)
            secs = daily.get(day.isoformat(), 0)
            color = SHADE
            if secs > 0:
                pct = secs / max_goal
                if pct < 0.25: color = "#2A3824"
                elif pct < 0.50: color = "#3D5133"
                elif pct < 0.75: color = LEAF_SOFT
                elif pct < 1.00: color = "#5D7C4E"
                else: color = LEAF
            cells.append(color)
            info.append(f"{day.strftime('%a %d %B %Y')}  ·  {format_time(secs)}")
        return cells, info

    def draw_heatmap(self):
        c = self.grid_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1 or h <= 1:
            return
        need = heat_layout(w, self.ui_scale())[2]
        if abs(h - need) > 1:
            c.configure(height=need)  # triggers another <Configure>, which draws
            return
        self.heat_cells, self.heat_info = self.compute_days(self.daily_data)
        key = (w, h, self.heat_cells, self.hover_idx)
        if key != self.heat_drawn:
            self.heat_drawn = key
            self.heat_photo = ImageTk.PhotoImage(
                render_heatmap(w, h, self.ui_scale(), self.heat_cells, self.hover_idx))
            c.delete("all")
            c.create_image(0, 0, image=self.heat_photo, anchor="nw")
        self.describe_day()

    def describe_day(self):
        if self.hover_idx is None:
            text = "Brighter means more time (brightest: 2h or more)"
        else:
            text = self.heat_info[self.hover_idx]
        self.tooltip_label.configure(text=text, text_color=MUTED if self.hover_idx is None else WHITE)

    def on_heat_motion(self, event):
        self.set_hover(heat_at(self.grid_canvas.winfo_width(), self.ui_scale(), len(self.heat_cells),
                               event.x, event.y))

    def set_hover(self, idx):
        if idx != self.hover_idx:
            self.hover_idx = idx
            self.draw_heatmap()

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
    # TAB 2: ACTIVITY
    # ==========================================
    ACTIVITY_DAYS = 14

    def build_activity_tab(self):
        body, right = self.page("Activity", "Activity")
        self.day_back = 0
        self.prev_btn = self.outline_button(right, "‹", lambda: self.step_day(1), width=32)
        self.prev_btn.pack(side="left")
        self.day_label = ctk.CTkLabel(right, text="Today", width=150, font=(FONT, 13, "bold"), text_color=WHITE)
        self.day_label.pack(side="left", padx=4)
        self.next_btn = self.outline_button(right, "›", lambda: self.step_day(-1), width=32)
        self.next_btn.pack(side="left")

        card = self.panel(body)
        card.pack(fill="x", pady=(0, 12))
        self.day_total = ctk.CTkLabel(card, text="", font=(FONT, 22, "bold"), text_color=WHITE, anchor="w")
        self.day_total.pack(fill="x", padx=20, pady=(12, 0))
        self.day_chart = HourChart(card, self, height=84)
        self.day_chart.pack(fill="x", padx=20, pady=(0, 14))
        self.activity_scroll = self.scroll_panel(body)

    def update_activity(self):
        self.day_back = 0
        self.show_day()

    def step_day(self, delta):
        self.day_back = max(0, min(self.ACTIVITY_DAYS - 1, self.day_back + delta))
        self.show_day()

    def show_day(self):
        now = datetime.now()
        day = now.date() - timedelta(days=self.day_back)
        key = day.isoformat()
        self.day_label.configure(text={0: "Today", 1: "Yesterday"}.get(self.day_back, day.strftime('%a %d %b')))
        self.prev_btn.configure(state="normal" if self.day_back < self.ACTIVITY_DAYS - 1 else "disabled")
        self.next_btn.configure(state="normal" if self.day_back > 0 else "disabled")

        hourly = get_hourly_time(key)
        self.day_total.configure(text=format_time(sum(hourly.values())))
        self.day_chart.set_data(hourly, now.hour if self.day_back == 0 else None)

        activities = get_activity_for_date(key)
        if self.unchanged(self.activity_scroll, (key, activities)):
            return
        self.clear(self.activity_scroll)
        if not activities:
            self.empty_state(self.activity_scroll, "Nothing over a minute was tracked on this day.")
            return
        biggest = activities[0][2] or 1

        def build(item):
            title, app, secs = item
            name, sub = describe(title, app)
            self.build_usage_row(self.activity_scroll, shorten(name, 56), sub, format_time(secs),
                                 secs / biggest, padx=14, pady=5)

        self.draw_in_batches(self.activity_scroll, activities, build)

    # ==========================================
    # TAB 3: WEBSITES
    # ==========================================
    def build_websites_tab(self):
        body, right = self.page("Websites", "Websites")
        ctk.CTkLabel(right, text="All time", font=(FONT, 12), text_color=MUTED).pack()
        self.websites_scroll = self.scroll_panel(body)

    def update_websites(self):
        apps = get_all_apps()
        if self.unchanged(self.websites_scroll, apps):
            return
        self.clear(self.websites_scroll)
        if not apps:
            self.empty_state(self.websites_scroll, "No websites tracked yet.")
            return
        biggest = apps[0][2] or 1

        def build(item):
            rank, (title, app, secs) = item
            name, sub = describe(title, app)
            self.build_usage_row(self.websites_scroll, shorten(name, 56), sub, format_time(secs),
                                 secs / biggest, rank=rank, padx=14, pady=5)

        self.draw_in_batches(self.websites_scroll, list(enumerate(apps, 1)), build)

    # ==========================================
    # TAB 4: DAILY TASKS
    # ==========================================
    def build_tasks_tab(self):
        body, right = self.page("Tasks", "Tasks")
        self.task_progress = ctk.CTkLabel(right, text="", font=(FONT, 13, "bold"), text_color=WHITE)
        self.task_progress.pack()
        self.task_bar = ctk.CTkProgressBar(body, height=6, corner_radius=3, fg_color=TRACK, progress_color=LEAF)
        self.task_bar.pack(fill="x", pady=(0, 14))
        self.task_bar.set(0)

        add_row = ctk.CTkFrame(body, fg_color="transparent")
        add_row.pack(fill="x", pady=(0, 14))
        self.task_entry = ctk.CTkEntry(add_row, placeholder_text="New task", height=40, corner_radius=10,
                                       fg_color=BG, border_color=STRONG, text_color=WHITE, font=(FONT, 13))
        self.task_entry.pack(side="left", fill="x", expand=True)
        self.task_entry.bind("<Return>", lambda e: self.add_task_from_entry())
        self.task_repeat = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(add_row, text="Repeat daily", variable=self.task_repeat, progress_color=STRONG,
                      font=(FONT, 12), text_color=WHITE).pack(side="left", padx=16)
        ctk.CTkButton(add_row, text="Add task", width=96, height=40, corner_radius=10, font=(FONT, 13, "bold"),
                      fg_color=LEAF, hover_color=LEAF_HOVER, text_color=BG,
                      command=self.add_task_from_entry).pack(side="left")

        self.tasks_scroll = self.scroll_panel(body)
        self.tasks_date = None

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
        if self.unchanged(self.tasks_scroll, (today, tasks)):
            return
        self.clear(self.tasks_scroll)

        done = sum(1 for t in tasks if t["done"])
        self.task_progress.configure(text=f"{done} of {len(tasks)} done today" if tasks else "")
        self.task_bar.set(done / len(tasks) if tasks else 0)

        if not tasks:
            self.empty_state(self.tasks_scroll, "Type a task above and press Enter.")
            return

        for heading, items in (("Every day", [t for t in tasks if t["repeat"]]),
                               ("One time", [t for t in tasks if not t["repeat"]])):
            if not items:
                continue
            ctk.CTkLabel(self.tasks_scroll, text=heading, font=(FONT, 12, "bold"), text_color=MUTED,
                         anchor="w").pack(fill="x", padx=16, pady=(12, 2))
            for i, t in enumerate(sorted(items, key=lambda t: t["done"])):  # unfinished first
                if i:
                    ctk.CTkFrame(self.tasks_scroll, height=1, fg_color=LINE,
                                 corner_radius=0).pack(fill="x", padx=(56, 16))
                self.build_task_row(self.tasks_scroll, t)

    def build_task_row(self, parent, t):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=4)

        var = ctk.BooleanVar(value=t["done"])
        ctk.CTkCheckBox(row, text="", variable=var, width=28, checkbox_width=24, checkbox_height=24,
                        corner_radius=12, border_width=2, fg_color=LEAF, hover_color=LEAF_HOVER,
                        border_color=STRONG, checkmark_color=BG,
                        command=lambda: self.toggle_task(t["id"], var.get())).pack(side="left", padx=(12, 8), pady=10)

        ctk.CTkButton(row, text="✕", width=32, height=32, corner_radius=8, fg_color="transparent",
                      hover_color=SHADE, text_color=MUTED, font=("Segoe UI Symbol", 13),
                      command=lambda: self.confirm_delete_task(t)).pack(side="right", padx=8)
        if t["streak"]:
            ctk.CTkLabel(row, text=f"{t['streak']}-day streak", font=(FONT, 12), text_color=WHITE,
                         fg_color=SHADE, corner_radius=8, height=26).pack(side="right", padx=4, ipadx=6)

        font = ctk.CTkFont(family=FONT, size=14, overstrike=t["done"])
        ctk.CTkLabel(row, text=shorten(t["title"], 70), font=font, text_color=MUTED if t["done"] else WHITE,
                     anchor="w").pack(side="left", fill="x", expand=True)

    def toggle_task(self, task_id, done):
        set_task_done(task_id, datetime.now().strftime('%Y-%m-%d'), done)
        self.after(10, self.update_tasks)  # redraw after the checkbox finishes its own update

    def confirm_delete_task(self, t):
        extra = "\nIts streak history will be removed too." if t["repeat"] else ""
        if messagebox.askyesno("Delete task", f"Delete \u201c{shorten(t['title'], 60)}\u201d?{extra}"):
            delete_task(t["id"])
            self.update_tasks()

    # ==========================================
    # TAB 5: CLOCK
    # ==========================================
    def build_clock_tab(self):
        body, right = self.page("Clock", "Clock")
        self.clock_mode = ctk.StringVar(value="Timer")
        ctk.CTkSegmentedButton(
            right, values=["Timer", "Stopwatch"], variable=self.clock_mode, width=220, height=32, font=(FONT, 12),
            command=lambda v: self.refresh_clock_view(), fg_color=SHADE, selected_color=STRONG,
            selected_hover_color=STRONG, unselected_color=SHADE, unselected_hover_color=LINE,
            text_color=WHITE,
        ).pack()

        card = self.panel(body)
        card.pack(fill="both", expand=True)
        center = ctk.CTkFrame(card, fg_color="transparent")
        center.place(relx=0.5, rely=0.46, anchor="center")

        self.clock_status = ctk.CTkLabel(center, text="Set a time", font=(FONT, 14), text_color=MUTED)
        self.clock_status.pack()

        # the big readout; in Timer mode it is swapped for editable H : M : S boxes until you press Start
        holder = ctk.CTkFrame(center, fg_color="transparent", width=560, height=128)
        holder.pack(pady=(6, 4))
        holder.pack_propagate(False)
        self.clock_display = ctk.CTkLabel(holder, text="00:25:00", font=(FONT, 96, "bold"), text_color=WHITE)
        self.timer_inputs = ctk.CTkFrame(holder, fg_color="transparent")
        self.t_h, self.t_m, self.t_s = ctk.StringVar(value="0"), ctk.StringVar(value="25"), ctk.StringVar(value="0")
        for var, label in ((self.t_h, "hours"), (self.t_m, "minutes"), (self.t_s, "seconds")):
            box = ctk.CTkFrame(self.timer_inputs, fg_color="transparent")
            box.pack(side="left", padx=10)
            ctk.CTkEntry(box, textvariable=var, width=120, height=84, corner_radius=12, justify="center",
                         font=(FONT, 48, "bold"), fg_color=SHADE, border_width=0, text_color=WHITE).pack()
            ctk.CTkLabel(box, text=label, font=(FONT, 11), text_color=MUTED).pack(pady=(2, 0))
            var.trace_add("write", lambda *a: self.refresh_clock_view())
        self.clock_editing = None
        self.presets_shown = True
        self.timer_total = 0

        self.clock_bar = ctk.CTkProgressBar(center, width=440, height=6, corner_radius=3, fg_color=TRACK,
                                            progress_color=LEAF)
        self.clock_bar.pack(pady=(2, 12))
        self.clock_bar.set(0)

        self.presets_frame = ctk.CTkFrame(center, fg_color="transparent")
        self.presets_frame.pack(pady=(0, 6), after=self.clock_bar)
        for label, secs in (("5 min", 300), ("10 min", 600), ("25 min", 1500), ("45 min", 2700), ("1 hour", 3600)):
            self.outline_button(self.presets_frame, label, lambda s=secs: self.set_timer_inputs(s),
                                width=76).pack(side="left", padx=4)

        btns = ctk.CTkFrame(center, fg_color="transparent")
        btns.pack(pady=(14, 0))
        self.clock_start_btn = ctk.CTkButton(btns, text="Start", width=160, height=46, corner_radius=23,
                                             font=(FONT, 15, "bold"), fg_color=LEAF, hover_color=LEAF_HOVER,
                                             text_color=BG, command=self.clock_start_pause)
        self.clock_start_btn.pack(side="left", padx=6)
        self.clock_reset_btn = ctk.CTkButton(btns, text="Reset", width=110, height=46, corner_radius=23,
                                             font=(FONT, 14), fg_color=SHADE, hover_color=LINE,
                                             text_color=WHITE, command=self.clock_reset, state="disabled")
        self.clock_reset_btn.pack(side="left", padx=6)

        ctk.CTkLabel(center, text="Switch to another app and a small floating clock keeps counting.",
                     font=(FONT, 11), text_color=MUTED).pack(pady=(18, 0))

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
            if self.clock.t_state in ("idle", "done"):
                self.timer_total = self.read_timer_inputs()  # the bar measures against this
            self.clock.t_toggle(self.read_timer_inputs())
        else:
            self.clock.s_toggle()
        self.refresh_clock_view()
        self.update_mini()

    def clock_reset(self):
        if self.clock_mode.get() == "Timer":
            self.clock.t_reset()
        else:
            self.clock.s_reset()
        self.refresh_clock_view()
        self.update_mini()

    def refresh_clock_view(self):
        c = self.clock
        fraction = 0.0
        if self.clock_mode.get() == "Timer":
            state = c.t_state
            editing = state == "idle"
            secs = self.read_timer_inputs() if editing else math.ceil(c.t_remaining() - 1e-9)
            status = {"idle": "Set a time", "running": "Counting down", "paused": "Paused", "done": "Time's up!"}[state]
            btn = {"idle": "Start", "running": "Pause", "paused": "Resume", "done": "Restart"}[state]
            if state == "done":
                fraction = 1.0
            elif not editing and self.timer_total:
                fraction = 1 - c.t_remaining() / self.timer_total
        else:
            state = c.s_state
            editing = False
            secs = int(c.s_value())
            status = {"idle": "Ready", "running": "Running", "paused": "Paused"}[state]
            btn = {"idle": "Start", "running": "Pause", "paused": "Resume"}[state]
            fraction = c.s_value() % 60 / 60  # one sweep per minute
        self.clock_bar.set(max(0.0, min(1.0, fraction)))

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
                self.presets_frame.pack(pady=(0, 6), after=self.clock_bar)
            else:
                self.presets_frame.pack_forget()

        text = fmt_hms(secs)
        if self.clock_display.cget("text") != text:
            self.clock_display.configure(text=text)
        if self.clock_status.cget("text") != status:
            self.clock_status.configure(text=status, text_color=WHITE if state == "done" else MUTED)
        if self.clock_start_btn.cget("text") != btn:
            self.clock_start_btn.configure(text=btn)
        reset_state = "normal" if state != "idle" else "disabled"
        if self.clock_reset_btn.cget("state") != reset_state:
            self.clock_reset_btn.configure(state=reset_state)

    # ==========================================
    # TAB 6: JOURNAL
    # ==========================================
    def build_journal_tab(self):
        body, right = self.page("Journal", "Journal")
        self.journal_day = datetime.now().date()
        self.journal_saved = ""
        self.outline_button(right, "‹", lambda: self.step_journal(-1), width=32).pack(side="left")
        self.journal_label = ctk.CTkLabel(right, text="Today", width=150, font=(FONT, 13, "bold"),
                                          text_color=WHITE)
        self.journal_label.pack(side="left", padx=4)
        self.journal_next = self.outline_button(right, "›", lambda: self.step_journal(1), width=32)
        self.journal_next.pack(side="left")

        columns = ctk.CTkFrame(body, fg_color="transparent")
        columns.pack(fill="both", expand=True)
        columns.grid_rowconfigure(0, weight=1)
        columns.grid_columnconfigure(0, weight=1)

        page = self.panel(columns)
        page.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.journal_status = ctk.CTkLabel(page, text="", font=(FONT, 11), text_color=MUTED, anchor="w")
        self.journal_status.pack(side="bottom", fill="x", padx=20, pady=(0, 10))
        self.journal_text = ctk.CTkTextbox(page, fg_color=PANEL, text_color=WHITE, font=(FONT, 14),
                                           wrap="word", undo=True, border_width=0)
        self.journal_text.pack(fill="both", expand=True, padx=14, pady=(14, 4))

        side = ctk.CTkFrame(columns, fg_color="transparent", width=230)
        side.grid(row=0, column=1, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkLabel(side, text="Past entries", font=(FONT, 12, "bold"), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=4, pady=(0, 4))
        self.journal_list = self.scroll_panel(side)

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
        tracked = get_daily_time().get(self.journal_day.isoformat(), 0)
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
        if self.unchanged(self.journal_list, entries):
            return
        self.clear(self.journal_list)
        if not entries:
            self.empty_state(self.journal_list, "No entries yet.")
            return
        for key, first_line in entries:
            day = datetime.strptime(key, '%Y-%m-%d').date()
            ctk.CTkButton(self.journal_list, text=f"{day.strftime('%a %d %b %Y')}\n{first_line}", anchor="w",
                          height=46, corner_radius=8, font=(FONT, 12), fg_color="transparent",
                          hover_color=SHADE, text_color=WHITE,
                          command=lambda d=day: self.open_journal(d)).pack(fill="x", pady=1)

    def journal_tick(self):
        if self.active_tab == "Journal":
            self.save_journal()
        self.after(1000, self.journal_tick)

    def on_close(self):
        if not self.save_journal() and not messagebox.askyesno(
                "Journal not saved", "Your last journal changes could not be saved. Close anyway?"):
            return
        self.destroy()

    def clock_tick(self):
        if self.clock.t_poll():
            self.ring()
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
            return focused is not None and focused.winfo_toplevel() is not self.mini
        except Exception:
            return True

    def update_mini(self):
        mode = self.clock.active_mode()
        if mode and not self.main_window_in_front():
            if self.mini is None:
                self.mini = MiniClock(self)
            if mode == "Timer":
                state, secs = self.clock.t_state, math.ceil(self.clock.t_remaining() - 1e-9)
            else:
                state, secs = self.clock.s_state, int(self.clock.s_value())
            self.mini.set_view(mode, fmt_mini(secs), state)
            self.mini.show()
        elif self.mini is not None:
            self.mini.hide()

    def mini_toggle(self):
        mode = self.clock.active_mode()
        if mode == "Timer":
            if self.clock.t_state == "done":
                self.clock.t_reset()  # the ✕ button dismisses a finished timer
            else:
                self.clock.t_toggle()
        elif mode == "Stopwatch":
            self.clock.s_toggle()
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