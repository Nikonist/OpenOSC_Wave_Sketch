#!/usr/bin/env python3
"""
Wave Sketch v1.0 for OpenOSC AWG
================================
Freeware by Nikonist
Version:       v1.0
Release date:  2026-11-29
"""
APP_NAME = "Wave Sketch"
APP_VERSION = "v1.0"
RELEASE_DATE = "2026-11-29"
AUTHOR = "Nikonist"
import math
import random
import re
import os

# ----------------------------------------------------------------------------
# Core logic (no GUI) - can be imported and tested on its own
# ----------------------------------------------------------------------------
LIMITS = {"ZT706S": (20, 255), "ZT703S": (2, 1024), "ZT703S (280/360 MHz)": (2, 1024)}
# highest sample rate: ZT706S module 200 MS/s; ZT703S 6.25 MS/s at 200 MHz CPU,
# 10 MS/s when the CPU runs at 280 or 360 MHz
MAX_RATE = {"ZT706S": 200e6, "ZT703S": 6.25e6, "ZT703S (280/360 MHz)": 10e6}
MODEL_INFO = {
    "ZT706S": "External generator module: 20-255 points, 8-bit output levels "
              "(byte = code x 255 / 4095), up to 200 MS/s.",
    "ZT703S": "Built-in 12-bit DAC: 2-1024 points, codes 0-4095 used directly, "
              "up to 6.25 MS/s (CPU at 200 MHz). The scope uses its DAC timer's "
              "nearest rate and shows it.",
    "ZT703S (280/360 MHz)": "Built-in 12-bit DAC: 2-1024 points, codes 0-4095 used "
              "directly, up to 10 MS/s with the CPU at 280 or 360 MHz. The scope "
              "uses its DAC timer's nearest rate and shows it.",
}
CLK_706 = 200e6


def clamp(v, lo=-1.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def to_code(v):
    """Map -1..+1 to the AWG code 0..4095."""
    return int(max(0, min(4095, round((clamp(v) + 1) / 2 * 4095))))


def _phase(x):
    return (x / (2 * math.pi)) % 1.0


def sq(x):
    return 1.0 if _phase(x) < 0.5 else -1.0


def tri(x):
    return 1 - 4 * abs(_phase(x) - 0.5)


def saw(x):
    return 2 * _phase(x) - 1


def pulse(x, duty=0.5):
    return 1.0 if _phase(x) < duty else -1.0


def noise():
    return random.gauss(0, 1) / 3


def step(t, t0):
    return 1.0 if t >= t0 else -1.0


def gauss(t, c, w):
    return math.exp(-(((t - c) / w) ** 2))


def sinc(x):
    return 1.0 if x == 0 else math.sin(x) / x


def _build_namespace():
    ns = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
    ns.update(PI=math.pi, E=math.e, sq=sq, tri=tri, saw=saw, pulse=pulse,
              noise=noise, step=step, gauss=gauss, sinc=sinc, clamp=clamp,
              abs=abs, min=min, max=max, round=round)
    return ns


NAMESPACE = _build_namespace()

PRESETS = [
    ("sine", "sin(x)"),
    ("square", "sq(x)"),
    ("triangle", "tri(x)"),
    ("saw", "saw(x)"),
    ("pulse 20%", "pulse(x, 0.2)"),
    ("harmonics", "sin(x) + 0.3*sin(3*x) + 0.15*sin(5*x)"),
    ("AM", "(1 + 0.6*sin(x)) / 1.6 * sin(15*x)"),
    ("chirp", "sin(2*pi*(t + 4.5*t*t))"),
    ("damped ring", "0 if t < 0.05 else exp(-(t-0.05)*8) * cos(20*pi*(t-0.05))"),
    ("sinc", "sinc((t-0.5)*24)*1.6 - 0.6"),
    ("ECG", "1.6*(0.15*gauss(t,.18,.035) - 0.12*gauss(t,.36,.012) + gauss(t,.40,.014)"
            " - 0.25*gauss(t,.44,.012) + 0.3*gauss(t,.68,.06)) - 0.6"),
    ("half-wave", "max(sin(x), 0)*2 - 1"),
    ("full-wave", "abs(sin(x))*2 - 1"),
    ("RC charge", "2*(1 - exp(-6*t)) - 1"),
    ("RC discharge", "2*exp(-6*t) - 1"),
    ("staircase", "floor(t*8)/7*2 - 1"),
    ("noisy sine", "0.8*sin(x) + 0.15*noise()"),
]


def compile_formula(src):
    """Return a function f(t, x, i, N, y) or raise SyntaxError/ValueError."""
    src = src.strip()
    if not src:
        raise ValueError("Type a formula first.")
    if "__" in src or "import" in src:
        raise ValueError("That name is not allowed in a formula.")
    src = src.replace("^", "**")          # allow ^ as power
    code = compile(src, "<formula>", "eval")
    for name in code.co_names:
        if name not in NAMESPACE and name not in ("t", "x", "i", "N", "y"):
            raise ValueError("Unknown name: " + name)

    def f(t, x, i, n, y):
        env = dict(NAMESPACE, t=t, x=x, i=i, N=n, y=y)
        return eval(code, {"__builtins__": {}}, env)
    return f


def apply_formula(src, data, add=False):
    """Return (new_data, clipped_count)."""
    f = compile_formula(src)
    n = len(data)
    out = []
    for i in range(n):
        t = i / n
        try:
            v = float(f(t, 2 * math.pi * t, i, n, data[i]))
        except ZeroDivisionError:
            raise ValueError("Division by zero at i=%d (t=%.3f)" % (i, t))
        if not math.isfinite(v):
            raise ValueError("Not a number at i=%d (t=%.3f)" % (i, t))
        out.append(data[i] + v if add else v)
    clipped = sum(1 for v in out if v > 1 or v < -1)
    return [clamp(v) for v in out], clipped


def resample(data, n):
    m = len(data)
    if m == n:
        return list(data)
    out = []
    for i in range(n):
        p = (0 if n == 1 else i / (n - 1)) * (m - 1)
        a = int(math.floor(p))
        b = min(m - 1, a + 1)
        fr = p - a
        out.append(data[a] * (1 - fr) + data[b] * fr)
    return out


def rate_for(model, n, f):
    """Return dict(req, enter, rate, actual, max_f, out_of_range, note).

    enter  = the whole S/s value to type on the scope (F2)
    shown  = the frequency the scope screen then shows (enter / points)
    rate   = the rate the generator module plays (200 MHz / whole divisor, per
             the OpenOSC docs), so actual = rate / points is the real output
    """
    req = f * n
    hi = MAX_RATE[model]
    enter = int(min(hi, max(1, round(req))))
    if model == "ZT706S":
        # 200 MHz / whole divisor, nearest to the request; a tie takes the higher rate
        d0 = max(1, int(math.floor(CLK_706 / enter)))
        ra, rb = CLK_706 / d0, CLK_706 / (d0 + 1)
        rate = ra if abs(ra - enter) <= abs(rb - enter) else rb
        note = ("ZT706S plays 200 MHz / a whole divisor (%d here), the one nearest "
                "the rate you enter. Rates are nominal." % round(CLK_706 / rate))
    else:
        rate = float(enter)
        note = ("ZT703S uses its DAC timer's nearest rate, up to %s. "
                "The scope shows the applied rate." % fmt_rate(hi))
    return dict(req=req, enter=enter, rate=rate, actual=rate / n, shown=enter / n, max_f=hi / n,
                out_of_range=(req > hi + 0.5 or req < 0.5), note=note)


def best_points(model, f):
    """Point count (within the model's limits) whose actual frequency is closest
    to f. On a tie the larger count wins (finer waveform)."""
    lo, hi = LIMITS[model]
    best = None
    for n in range(lo, hi + 1):
        r = rate_for(model, n, f)
        key = (round(abs(r["actual"] - f) / f, 12), -n)
        if best is None or key < best[0]:
            best = (key, n, r)
    return best[1], best[2]


def _fmt(v, units):
    a = abs(v)
    for div, u in units:
        if a >= div:
            s = ("%.6g" % (v / div))
            return s + " " + u
    return "%.6g %s" % (v, units[-1][1])


HZ_UNITS = [(1e6, "MHz"), (1e3, "kHz"), (0, "Hz")]
RATE_UNITS = [(1e6, "MS/s"), (1e3, "kS/s"), (0, "S/s")]


def _unit(v, units):
    a = abs(v)
    for d, u in units:
        if a >= d and d > 0:
            return d, u
    return 1.0, units[-1][1]


def fmt_device(v, units, decimals):
    """Like the scope screen: fixed decimals, cut off (not rounded)."""
    d, u = _unit(v, units)
    q = 10 ** decimals
    x = math.floor(v / d * q + 1e-6) / q
    return "%.*f %s" % (decimals, x, u)


def fmt_hz(v):
    """Frequency as the scope shows it: 5 decimals, e.g. 66.66666 kHz, 1.00502 MHz."""
    return fmt_device(v, HZ_UNITS, 5)


def fmt_rate(v):
    """Sample rate as typed on the scope (F2): 6 decimals, e.g. 17.000000 MS/s."""
    return fmt_device(v, RATE_UNITS, 6)


def safe_name(name):
    n = re.sub(r"\.csv$", "", name.strip(), flags=re.I)
    n = re.sub(r"[^A-Za-z0-9_\-]+", "_", n)[:40]
    return n or "wave"


def make_csv(data, name, model, freq):
    lines = ["# %s - made with %s %s" % (safe_name(name), APP_NAME, APP_VERSION),
             "# %d pts, %s" % (len(data), model)]
    if freq and freq > 0:
        r = rate_for(model, len(data), freq)
        lines.append("# set Sample rate (F2) %s" % fmt_rate(r["enter"]))
        lines.append("# scope shows %s" % fmt_hz(r["shown"]))
    lines.append("code")
    lines += [str(to_code(v)) for v in data]
    clean = []
    for l in lines:
        l = "".join(ch for ch in l if 0x20 <= ord(ch) <= 0x7E)[:64]
        clean.append(l)
    return "\n".join(clean) + "\n"


def parse_csv(text):
    """Read a CSV / text file. Returns (data -1..1, was_codes)."""
    vals = []
    for raw in text.splitlines():
        l = raw.strip()
        if not l or l.startswith("#"):
            continue
        parts = [p for p in re.split(r"[,;\t ]+", l) if p]
        try:
            vals.append(float(parts[-1]))
        except (ValueError, IndexError):
            continue        # header line
    if len(vals) < 2:
        raise ValueError("No numbers found. The file needs one value per line.")
    lo, hi = min(vals), max(vals)
    is_codes = lo >= 0 and hi <= 4095 and hi > 1 and all(v == int(v) for v in vals)
    if is_codes:
        return [v / 4095 * 2 - 1 for v in vals], True
    if hi - lo < 1e-12:
        return [0.0] * len(vals), False
    return [(v - lo) / (hi - lo) * 2 - 1 for v in vals], False


# ----------------------------------------------------------------------------
# GUI
# ----------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    SCREEN, GRID, GRID_MAJOR, TRACE, LABEL = "#0e1418", "#1f2b33", "#34495a", "#ffd23f", "#5f8aa0"
    PAD = 10

    # ---- dark theme palette ----
    BG, PANEL, FIELD, LINE = "#14191d", "#1b2227", "#10151a", "#2e3840"
    FG, MUTED = "#e4e8eb", "#94a1ab"
    ACCENT, ACCENT_FG, DANGER = "#ffc533", "#1a1400", "#ff8a80"
    BTN, BTN_HOVER, BTN_ON = "#26313a", "#31404c", "#46607a"
    FLAT, FLAT_HOVER, FLAT_ON = "#1f4466", "#2a5a85", "#3a76a8"

    class App:
        def __init__(self, root):
            self.root = root
            root.title("%s %s for OpenOSC AWG" % (APP_NAME, APP_VERSION))
            # fit the window to the screen (leave room for the taskbar and title bar)
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            w, h = min(1180, sw - 60), min(760, sh - 110)
            root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 3)))
            root.minsize(min(640, w), min(420, h))
            self.n = 255
            self.data, _ = apply_formula("sin(2*pi*t) + 0.3*sin(2*pi*3*t)", [0.0] * self.n)
            self.data = [clamp(v / 1.3) for v in self.data]
            self.undo = []
            self.mode = "draw"
            self.line_start = None
            self.last = None
            self.hover = None

            self.model = tk.StringVar(value="ZT706S")
            self.pts = tk.StringVar(value="255")
            self.freq = tk.StringVar(value="1000")
            self.fname = tk.StringVar(value="my_wave")
            self.status = tk.StringVar(value="Drag on the screen to draw, or apply a formula.")
            self.err = tk.StringVar()
            self.readout = tk.StringVar()
            self.o_rate = tk.StringVar()
            self.o_freq = tk.StringVar()
            self.o_err = tk.StringVar()
            self.o_play = tk.StringVar()
            self.model_info = tk.StringVar(value=MODEL_INFO["ZT706S"])
            self.pts_label = tk.StringVar(value="Points (20-255)")
            self.o_max = tk.StringVar()
            self.note = tk.StringVar()

            self._build()
            self.freq.trace_add("write", lambda *a: self.update_freq())
            self.changed()

        # ---------- layout ----------
        def _build(self):
            style = ttk.Style()
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
            self.root.configure(bg=BG)
            style.configure(".", background=BG, foreground=FG, bordercolor=LINE,
                            lightcolor=LINE, darkcolor=LINE, troughcolor=FIELD,
                            focuscolor=ACCENT, insertcolor=FG, fieldbackground=FIELD,
                            selectbackground=ACCENT, selectforeground=ACCENT_FG)
            style.configure("TFrame", background=BG)
            style.configure("TLabel", background=BG, foreground=FG)
            style.configure("TLabelframe", background=BG, bordercolor=LINE,
                            lightcolor=LINE, darkcolor=LINE)
            style.configure("TLabelframe.Label", background=BG, foreground=MUTED)
            style.configure("TButton", background=BTN, foreground=FG, bordercolor=LINE,
                            lightcolor=BTN, darkcolor=BTN, padding=(8, 3))
            style.map("TButton",
                      background=[("pressed", BTN_ON), ("active", BTN_HOVER)],
                      lightcolor=[("pressed", BTN_ON), ("active", BTN_HOVER)],
                      darkcolor=[("pressed", BTN_ON), ("active", BTN_HOVER)],
                      foreground=[("pressed", "#ffffff"), ("active", "#ffffff")])
            style.configure("TEntry", fieldbackground=FIELD, foreground=FG,
                            insertcolor=FG, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
            style.map("TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)],
                      darkcolor=[("focus", ACCENT)])
            style.configure("TCombobox", fieldbackground=FIELD, background=BTN, foreground=FG,
                            arrowcolor=FG, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                            selectbackground=FIELD, selectforeground=FG)
            style.map("TCombobox", fieldbackground=[("readonly", FIELD)],
                      foreground=[("readonly", FG)], background=[("active", BTN_HOVER)],
                      bordercolor=[("focus", ACCENT)])
            style.configure("TSpinbox", fieldbackground=FIELD, background=BTN, foreground=FG,
                            arrowcolor=FG, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
            style.map("TSpinbox", background=[("active", BTN_HOVER)], bordercolor=[("focus", ACCENT)])
            style.configure("Vertical.TScrollbar", background=BTN, troughcolor=BG,
                            arrowcolor=FG, bordercolor=BG, lightcolor=BTN, darkcolor=BTN)
            style.map("Vertical.TScrollbar", background=[("active", BTN_HOVER)])
            # drop-down list of the comboboxes
            self.root.option_add("*TCombobox*Listbox.background", FIELD)
            self.root.option_add("*TCombobox*Listbox.foreground", FG)
            self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
            self.root.option_add("*TCombobox*Listbox.selectForeground", ACCENT_FG)
            style.configure("Big.TLabel", font=("Segoe UI", 13, "bold"), foreground=ACCENT)
            style.configure("Head.TLabel", font=("Segoe UI", 9, "bold"), foreground=MUTED)
            style.configure("Err.TLabel", foreground=DANGER)
            style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"),
                            background=ACCENT, foreground=ACCENT_FG,
                            lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=ACCENT)
            style.map("Accent.TButton", background=[("pressed", "#e0a800"), ("active", "#ffd45c")],
                      lightcolor=[("pressed", "#e0a800"), ("active", "#ffd45c")],
                      darkcolor=[("pressed", "#e0a800"), ("active", "#ffd45c")],
                      foreground=[("pressed", ACCENT_FG), ("active", ACCENT_FG)])

            # status bar first, so it never gets squeezed out when the window shrinks
            bar = ttk.Frame(self.root, relief="sunken")
            bar.pack(fill="x", side="bottom")
            ttk.Label(bar, text="Freeware by %s" % AUTHOR, font=("Segoe UI", 7),
                      foreground="#d5dce1", padding=(8, 4, 10, 4)).pack(side="right")
            ttk.Label(bar, textvariable=self.status, anchor="w",
                      padding=(12, 4)).pack(side="left", fill="x", expand=True)

            main = ttk.Frame(self.root, padding=10)
            main.pack(fill="both", expand=True)
            main.columnconfigure(0, weight=1)
            main.rowconfigure(0, weight=1)

            # left: screen + toolbar
            left = ttk.Frame(main)
            left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
            left.rowconfigure(1, weight=1)
            left.columnconfigure(0, weight=1)
            ttk.Label(left, textvariable=self.readout, font=("Consolas", 10)).grid(row=0, column=0, sticky="w", pady=(0, 4))
            self.cv = tk.Canvas(left, bg=SCREEN, highlightthickness=0, cursor="crosshair",
                                width=300, height=200)
            self.cv.grid(row=1, column=0, sticky="nsew")
            self.cv.bind("<Configure>", lambda e: self.draw())
            self.cv.bind("<ButtonPress-1>", self.on_down)
            self.cv.bind("<B1-Motion>", self.on_drag)
            self.cv.bind("<ButtonRelease-1>", self.on_up)
            self.cv.bind("<Motion>", self.on_move)
            self.cv.bind("<Leave>", self.on_leave)

            tb = ttk.Frame(left)
            tb.grid(row=2, column=0, sticky="ew", pady=(8, 0))
            self.b_draw = ttk.Button(tb, text="Draw", command=lambda: self.set_mode("draw"))
            self.b_line = ttk.Button(tb, text="Line", command=lambda: self.set_mode("line"))
            # Flat (clear the board) gets its own light-blue colour
            style.configure("Flat.TButton", background=FLAT, lightcolor=FLAT, darkcolor=FLAT)
            style.map("Flat.TButton",
                      background=[("pressed", FLAT_ON), ("active", FLAT_HOVER)],
                      lightcolor=[("pressed", FLAT_ON), ("active", FLAT_HOVER)],
                      darkcolor=[("pressed", FLAT_ON), ("active", FLAT_HOVER)])
            buttons = [
                ttk.Button(tb, text="Flat", command=self.flat, style="Flat.TButton"),
                self.b_draw, self.b_line,
                ttk.Button(tb, text="Undo", command=self.do_undo),
                ttk.Button(tb, text="Smooth", command=self.smooth),
                ttk.Button(tb, text="Normalize", command=self.normalize),
                ttk.Button(tb, text="Invert", command=lambda: self.op(lambda d: [-v for v in d])),
                ttk.Button(tb, text="Reverse", command=lambda: self.op(lambda d: d[::-1])),
                ttk.Button(tb, text="+ Noise", command=lambda: self.op(lambda d: [clamp(v + noise() * 0.15) for v in d])),
            ]
            # all buttons on one row
            for k, b in enumerate(buttons):
                b.grid(row=0, column=k, padx=(0, 4), pady=2)

            def keep_toolbar_visible():
                # never let the window get narrower than the toolbar + side panel,
                # so no button is squashed and loses its label
                self.root.update_idletasks()
                need_w = tb.winfo_reqwidth() + self.rc.winfo_reqwidth() + 60
                cur_w, cur_h = self.root.minsize()
                self.root.minsize(max(cur_w, need_w), cur_h)
                if self.root.winfo_width() < need_w:
                    self.root.geometry("%dx%d" % (need_w, self.root.winfo_height()))
            self.root.after(150, keep_toolbar_visible)
            self.root.bind_all("<Control-z>", lambda e: self.do_undo())
            self.root.bind_all("<Control-s>", lambda e: self.save())
            self.root.bind_all("<Control-n>", lambda e: self.flat())

            # right: controls
            # right column scrolls when the window is shorter than its content
            holder = ttk.Frame(main)
            holder.grid(row=0, column=1, sticky="ns")
            holder.rowconfigure(0, weight=1)
            self.rc = tk.Canvas(holder, highlightthickness=0, bd=0, background=BG, width=360)
            vsb = ttk.Scrollbar(holder, orient="vertical", command=self.rc.yview)
            self.rc.configure(yscrollcommand=vsb.set)
            self.rc.grid(row=0, column=0, sticky="ns")
            right = ttk.Frame(self.rc, padding=(0, 0, 4, 0))
            win = self.rc.create_window(0, 0, window=right, anchor="nw")

            def fit_right(event=None):
                self.rc.configure(width=right.winfo_reqwidth(),
                                  scrollregion=(0, 0, right.winfo_reqwidth(), right.winfo_reqheight()))
                if right.winfo_reqheight() > self.rc.winfo_height() + 1:
                    vsb.grid(row=0, column=1, sticky="ns")
                else:
                    vsb.grid_remove()
                    self.rc.yview_moveto(0)
            right.bind("<Configure>", fit_right)
            self.rc.bind("<Configure>", fit_right)

            def wheel(event):
                if vsb.winfo_ismapped():
                    delta = event.delta if event.delta else (120 if event.num == 4 else -120)
                    self.rc.yview_scroll(int(-delta / 120) or (-1 if delta > 0 else 1), "units")
            for w_ in (self.rc, right):
                w_.bind("<Enter>", lambda e: (self.root.bind_all("<MouseWheel>", wheel),
                                              self.root.bind_all("<Button-4>", wheel),
                                              self.root.bind_all("<Button-5>", wheel)))
                w_.bind("<Leave>", lambda e: (self.root.unbind_all("<MouseWheel>"),
                                              self.root.unbind_all("<Button-4>"),
                                              self.root.unbind_all("<Button-5>")))

            # formula
            fr = ttk.LabelFrame(right, text=" Formula ", padding=10)
            fr.pack(fill="x", pady=(0, 10))
            ttk.Label(fr, text="y(t) =   result -1...+1, t from 0 to 1 over one period").pack(anchor="w")
            self.fx = tk.Text(fr, height=3, width=42, font=("Consolas", 10), wrap="word",
                              bg=FIELD, fg=FG, insertbackground=ACCENT, relief="flat",
                              selectbackground=ACCENT, selectforeground=ACCENT_FG,
                              highlightthickness=1, highlightbackground=LINE,
                              highlightcolor=ACCENT, padx=6, pady=4)
            self.fx.insert("1.0", "sin(x) + 0.3*sin(3*x)")
            self.fx.pack(fill="x", pady=4)
            self.fx.bind("<Control-Return>", lambda e: (self.apply_fx(False), "break")[1])
            ttk.Label(fr, textvariable=self.err, style="Err.TLabel", wraplength=330).pack(anchor="w")
            row = ttk.Frame(fr)
            row.pack(fill="x", pady=4)
            ttk.Button(row, text="Apply formula", style="Accent.TButton", command=lambda: self.apply_fx(False)).pack(side="left")
            ttk.Button(row, text="Add to current", command=lambda: self.apply_fx(True)).pack(side="left", padx=6)
            prow = ttk.Frame(fr)
            prow.pack(fill="x", pady=(4, 2))
            ttk.Label(prow, text="Preset:").pack(side="left")
            self.preset = ttk.Combobox(prow, state="readonly", values=[p[0] for p in PRESETS], width=18)
            self.preset.pack(side="left", padx=6)
            self.preset.bind("<<ComboboxSelected>>", self.on_preset)
            ttk.Label(fr, wraplength=330, foreground=MUTED, justify="left",
                      text="Variables: t 0...1, x = 2*pi*t, i index, N points, y current value.\n"
                           "Math: sin cos exp abs sqrt pi floor ... (^ or ** for power)\n"
                           "Helpers: sq(x) tri(x) saw(x) pulse(x,duty) noise() step(t,t0) "
                           "gauss(t,c,w) sinc(x)\nIf/else: a if t < 0.5 else b").pack(anchor="w", pady=(4, 0))

            # sample-rate helper: what to set on the scope's AWG screen (F2)
            fq = ttk.LabelFrame(right, text=" Sample rate helper ", padding=10)
            fq.pack(fill="x", pady=(0, 10))
            g = ttk.Frame(fq)
            g.pack(fill="x")
            g.columnconfigure(0, weight=1)
            ttk.Label(g, text="Model").grid(row=0, column=0, columnspan=2, sticky="w")
            cb = ttk.Combobox(g, textvariable=self.model, state="readonly", values=list(LIMITS))
            cb.grid(row=1, column=0, columnspan=2, sticky="ew")
            cb.bind("<<ComboboxSelected>>", lambda e: self.on_model())
            ttk.Label(g, textvariable=self.model_info, wraplength=330,
                      foreground=MUTED).grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 8))
            ttk.Label(g, text="Desired frequency (Hz)").grid(row=3, column=0, sticky="w")
            ttk.Label(g, textvariable=self.pts_label).grid(row=3, column=1, sticky="w", padx=(10, 0))
            ttk.Entry(g, textvariable=self.freq).grid(row=4, column=0, sticky="ew")
            self.sp = ttk.Spinbox(g, textvariable=self.pts, from_=20, to=255, width=8, command=self.on_points)
            self.sp.grid(row=4, column=1, sticky="w", padx=(10, 0))
            self.sp.bind("<Return>", lambda e: self.on_points())
            self.sp.bind("<FocusOut>", lambda e: self.on_points())
            res = ttk.Frame(fq)
            res.pack(fill="x", pady=(8, 0))
            res.columnconfigure(1, weight=1)
            ttk.Label(res, text="Set Sample rate (F2)").grid(row=0, column=0, sticky="w")
            ttk.Label(res, textvariable=self.o_rate, style="Big.TLabel").grid(row=0, column=1, sticky="e")
            ttk.Label(res, text="Device shows freq").grid(row=1, column=0, sticky="w")
            ttk.Label(res, textvariable=self.o_freq).grid(row=1, column=1, sticky="e")
            row = ttk.Frame(fq)
            row.pack(fill="x", pady=(8, 0))
            ttk.Button(row, text="Best points for this frequency", command=self.fit_points).pack(side="left")
            ttk.Label(fq, textvariable=self.note, wraplength=330, foreground=MUTED).pack(anchor="w", pady=(6, 0))

            # export
            fe = ttk.LabelFrame(right, text=" Export ", padding=10)
            fe.pack(fill="x")
            ttk.Label(fe, text="File name").pack(anchor="w")
            ttk.Entry(fe, textvariable=self.fname).pack(fill="x")
            row = ttk.Frame(fe)
            row.pack(fill="x", pady=6)
            ttk.Button(row, text="Save .csv", style="Accent.TButton", command=self.save).pack(side="left")
            ttk.Button(row, text="Copy CSV", command=self.copy).pack(side="left", padx=6)
            ttk.Button(row, text="Open .csv...", command=self.open).pack(side="left")

            self.set_mode("draw")

        # ---------- drawing ----------
        def geo(self):
            w, h = max(50, self.cv.winfo_width()), max(50, self.cv.winfo_height())
            return w, h, w - 2 * PAD, h - 2 * PAD

        def xy(self, i, v, g):
            w, h, iw, ih = g
            x = PAD + (0 if self.n == 1 else i / (self.n - 1)) * iw
            y = PAD + (1 - (v + 1) / 2) * ih
            return x, y

        def draw(self):
            c = self.cv
            c.delete("all")
            g = self.geo()
            w, h, iw, ih = g
            for k in range(11):
                x = PAD + k / 10 * iw
                c.create_line(x, PAD, x, PAD + ih, fill=GRID_MAJOR if k == 5 else GRID)
            for k in range(9):
                y = PAD + k / 8 * ih
                c.create_line(PAD, y, PAD + iw, y, fill=GRID_MAJOR if k == 4 else GRID)
            c.create_text(PAD + 4, PAD + 8, text="4095", anchor="w", fill=LABEL, font=("Consolas", 8))
            c.create_text(PAD + 4, PAD + ih / 2 - 8, text="2048", anchor="w", fill=LABEL, font=("Consolas", 8))
            c.create_text(PAD + 4, PAD + ih - 8, text="0", anchor="w", fill=LABEL, font=("Consolas", 8))
            pts = []
            for i, v in enumerate(self.data):
                pts.extend(self.xy(i, v, g))
            if len(pts) >= 4:
                c.create_line(*pts, fill="#7a6420", width=5)       # glow
                c.create_line(*pts, fill=TRACE, width=2)
            if self.n <= 128:
                for i, v in enumerate(self.data):
                    x, y = self.xy(i, v, g)
                    c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=TRACE, outline="")
            if self.hover is not None:
                x, _ = self.xy(self.hover[0], 0, g)
                c.create_line(x, PAD, x, PAD + ih, fill="#3a4a55", dash=(2, 3))
                if self.mode == "line" and self.line_start is not None:
                    a = self.xy(*self.line_start, g)
                    b = self.xy(*self.hover, g)
                    c.create_line(*a, *b, fill="#ffffff", dash=(5, 4))

        def point(self, e):
            w, h, iw, ih = self.geo()
            fx = (e.x - PAD) / iw
            fy = (e.y - PAD) / ih
            i = int(max(0, min(self.n - 1, round(fx * (self.n - 1)))))
            return i, clamp(1 - 2 * fy)

        def set_seg(self, a, b):
            if a[0] == b[0]:
                self.data[b[0]] = b[1]
                return
            s = 1 if b[0] > a[0] else -1
            for i in range(a[0], b[0] + s, s):
                f = (i - a[0]) / (b[0] - a[0])
                self.data[i] = a[1] + (b[1] - a[1]) * f

        def on_down(self, e):
            p = self.point(e)
            if self.mode == "draw":
                self.push()
                self.last = p
                self.data[p[0]] = p[1]
                self.changed(full=False)
            else:
                if self.line_start is None:
                    self.line_start = p
                    self.status.set("Click the end point of the line.")
                else:
                    self.push()
                    self.set_seg(self.line_start, p)
                    self.line_start = None
                    self.changed()
            self.hover = p
            self.draw()

        def on_drag(self, e):
            p = self.point(e)
            self.hover = p
            if self.mode == "draw" and self.last is not None:
                self.set_seg(self.last, p)
                self.last = p
                self.changed(full=False)
            self.show_readout()

        def on_up(self, e):
            if self.mode == "draw" and self.last is not None:
                self.last = None
                self.changed()

        def on_move(self, e):
            self.hover = self.point(e)
            self.draw()
            self.show_readout()

        def on_leave(self, e):
            self.hover = None
            self.draw()
            self.show_readout()

        def set_mode(self, m):
            self.mode = m
            self.line_start = None
            self.b_draw.state(["pressed"] if m == "draw" else ["!pressed"])
            self.b_line.state(["pressed"] if m == "line" else ["!pressed"])
            self.status.set("Draw mode: drag on the screen." if m == "draw"
                            else "Line mode: click the start point, then the end point.")
            self.draw()

        # ---------- edits ----------
        def push(self):
            self.undo.append(list(self.data))
            del self.undo[:-80]

        def op(self, fn):
            self.push()
            self.data = fn(self.data)
            self.changed()

        def do_undo(self):
            if not self.undo:
                self.status.set("Nothing to undo.")
                return
            self.data = self.undo.pop()
            if len(self.data) != self.n:
                self.n = len(self.data)
                self.pts.set(str(self.n))
            self.changed()

        def flat(self):
            self.push()
            self.data = [0.0] * self.n
            self.err.set("")
            self.set_mode("draw")
            self.changed()
            self.status.set("Board cleared to a flat line (%d points). Undo brings the old waveform back." % self.n)

        def smooth(self):
            d, n = self.data, self.n
            self.op(lambda _: [(d[(i - 1) % n] + 2 * d[i] + d[(i + 1) % n]) / 4 for i in range(n)])

        def normalize(self):
            lo, hi = min(self.data), max(self.data)
            if hi - lo < 1e-9:
                self.status.set("The waveform is flat; nothing to normalize.")
                return
            self.op(lambda d: [(v - lo) / (hi - lo) * 2 - 1 for v in d])

        def apply_fx(self, add):
            self.err.set("")
            src = self.fx.get("1.0", "end")
            try:
                new, clipped = apply_formula(src, self.data, add)
            except SyntaxError as ex:
                self.err.set("Syntax error: %s" % (ex.msg,))
                return
            except Exception as ex:
                self.err.set(str(ex))
                return
            self.push()
            self.data = new
            self.changed()
            if clipped:
                self.err.set("%d points went past +/-1 and were clipped. Try Normalize, "
                             "or scale the formula." % clipped)
            else:
                self.status.set("Formula applied.")

        def on_preset(self, e):
            name = self.preset.get()
            for n, src in PRESETS:
                if n == name:
                    self.fx.delete("1.0", "end")
                    self.fx.insert("1.0", src)
                    self.apply_fx(False)
                    if not self.fname.get() or self.fname.get() in ("my_wave", "new_wave") \
                            or self.fname.get() in [safe_name(p[0]) for p in PRESETS]:
                        self.fname.set(safe_name(n))
                    break

        def on_model(self):
            m = self.model.get()
            lo, hi = LIMITS[m]
            self.model_info.set(MODEL_INFO[m])
            self.pts_label.set("Points (%d-%d)" % (lo, hi))
            self.sp.configure(from_=lo, to=hi)
            self.pts.set(str(max(lo, min(hi, self.n))))
            self.on_points()

        def on_points(self):
            lo, hi = LIMITS[self.model.get()]
            try:
                n = int(float(self.pts.get()))
            except ValueError:
                n = self.n
            n = max(lo, min(hi, n))
            self.pts.set(str(n))
            if n != self.n:
                self.push()
                self.data = resample(self.data, n)
                self.n = n
            self.changed()

        def fit_points(self):
            f = self.get_freq()
            if not f:
                self.status.set("Type a target frequency first.")
                return
            model = self.model.get()
            n, r = best_points(model, f)
            if n != self.n:
                self.push()
                self.data = resample(self.data, n)
                self.n = n
                self.pts.set(str(n))
            self.changed()
            self.status.set("%d points: %s plays at %s (%+.3f %%). Undo restores the old point count."
                            % (n, fmt_hz(f), fmt_hz(r["actual"]), (r["actual"] - f) / f * 100))

        # ---------- readouts ----------
        def show_readout(self):
            parts = ["PTS %d" % self.n]
            if self.hover is not None:
                i = self.hover[0]
                c = to_code(self.data[i])
                parts += ["IDX %d" % i, "CODE %d" % c]
                if self.model.get() == "ZT706S":
                    parts.append("BYTE %d" % round(c * 255 / 4095))
            f = self.get_freq()
            if f:
                r = rate_for(self.model.get(), self.n, f)
                parts += ["FREQ " + fmt_hz(r["shown"]), "SAMPLING " + fmt_rate(r["enter"])]
            self.readout.set("    ".join(parts))

        def get_freq(self):
            try:
                f = float(self.freq.get().replace(",", ".").replace(" ", ""))
                return f if f > 0 else None
            except ValueError:
                return None

        def update_freq(self):
            f = self.get_freq()
            model = self.model.get()
            self.o_max.set(fmt_hz(MAX_RATE[model] / self.n))
            if not f:
                for v in (self.o_rate, self.o_play, self.o_freq, self.o_err):
                    v.set("-")
                self.note.set("Type a frequency above 0 Hz.")
            else:
                r = rate_for(model, self.n, f)
                self.o_rate.set(fmt_rate(r["enter"]))
                self.o_freq.set("%s  (%d pts)" % (fmt_hz(r["shown"]), self.n))
                real_diff = abs(r["actual"] - r["shown"]) / r["shown"]
                if r["out_of_range"]:
                    lo = LIMITS[model][0]
                    self.note.set("Too fast for %d points (max %s). Use fewer points or press "
                                  "Best points. Top speed is %s at %d points."
                                  % (self.n, fmt_hz(r["max_f"]), fmt_hz(MAX_RATE[model] / lo), lo))
                elif real_diff > 0.0005:
                    self.note.set("Note: per the OpenOSC docs the generator module only plays "
                                  "200 MHz / a whole number (200MHz / %d = %s), so the real output "
                                  "may be %s. Best points finds a point count where they match."
                                  % (round(CLK_706 / r["rate"]), fmt_rate(r["rate"]), fmt_hz(r["actual"])))
                else:
                    self.note.set("")
            self.show_readout()

        def changed(self, full=True):
            self.draw()
            if full:
                self.update_freq()
            else:
                self.show_readout()

        # ---------- files ----------
        def csv_text(self):
            return make_csv(self.data, self.fname.get(), self.model.get(), self.get_freq())

        def save(self):
            path = filedialog.asksaveasfilename(
                title="Save waveform CSV", defaultextension=".csv",
                initialfile=safe_name(self.fname.get()) + ".csv",
                filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
            if not path:
                return
            try:
                with open(path, "w", newline="\n", encoding="ascii") as fh:
                    fh.write(self.csv_text())
            except OSError as ex:
                messagebox.showerror("Save failed", str(ex))
                return
            self.status.set("Saved %s. Copy it to /openosc/AWG/ on the scope." % os.path.basename(path))

        def copy(self):
            self.root.clipboard_clear()
            self.root.clipboard_append(self.csv_text())
            self.status.set("Copied %d points to the clipboard." % self.n)

        def open(self):
            path = filedialog.askopenfilename(
                title="Open waveform CSV",
                filetypes=[("CSV / text", "*.csv *.txt"), ("All files", "*.*")])
            if not path:
                return
            try:
                with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                    data, was_codes = parse_csv(fh.read())
            except (OSError, ValueError) as ex:
                messagebox.showerror("Could not open file", str(ex))
                return
            self.push()
            lo, hi = LIMITS[self.model.get()]
            count = len(data)
            if count > hi or count < lo:
                data = resample(data, max(lo, min(hi, count)))
            self.data = data
            self.n = len(data)
            self.pts.set(str(self.n))
            self.fname.set(safe_name(os.path.splitext(os.path.basename(path))[0]))
            msg = "Loaded %d values from %s" % (count, os.path.basename(path))
            if self.n != count:
                msg += ", resampled to %d points" % self.n
            if not was_codes:
                msg += " (scaled to 0-4095)"
            self.status.set(msg + ".")
            self.changed()

    try:
        from ctypes import windll          # sharper text on Windows high-DPI screens
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    try:                                   # dark title bar on Windows 10/11
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        for attr in (20, 19):              # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old id)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on))
        root.withdraw()                    # redraw the frame so the change shows at once
        root.deiconify()
    except Exception:
        pass
    root.mainloop()


if __name__ == "__main__":
    run_gui()
