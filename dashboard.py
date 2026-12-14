# Dashboard GUI for the sampler hardware
# drives Tkinter window
# device objects passed in

import collections
import time
import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import messagebox, ttk

POLL_INTERVAL = 1.0  #seconds between sensor reads
UI_POLL_INTERVAL = 200  #milliseconds between UI queue checks

# Dark navy theme
BG = "#0d1b2a"          #window background
PANEL_BG = "#142a4d"    #panel / labelframe background
ENTRY_BG = "#1c3a63"    #entry field background
BUTTON_BG = "#1f3f6e"   #ttk button background
BUTTON_ACTIVE = "#3a67a3"
FG = "#e8e8f0"          #main text colour
FG_DIM = "#7fb3d9"      #disabled / secondary text
PUMP_ON = "#4ade80"
PUMP_OFF = "#ff5f5f"


def connect(factory):
    """Return (device, error); error is None on success."""
    try:
        return factory(), None
    except Exception as exc:
        return None, exc


def _fmt(value, unit=""):
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f} {unit}".strip()
    except (TypeError, ValueError):
        return f"{value} {unit}".strip()


class EnlargedPlotWindow:
    """A large live window showing one of the rolling MFC flow plots."""

    def __init__(self, master, trace, title):
        self.trace = trace
        self.win = tk.Toplevel(master)
        self.win.title(title)
        self.win.geometry("960x480")
        self.win.configure(bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.canvas = tk.Canvas(self.win, bg=PANEL_BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=6, pady=6)
        self.win.bind("<Configure>", lambda e: self.redraw())
        self._after_id = self.win.after(1000, self._poll)

    def redraw(self):
        try:
            self.trace(self.canvas)
        except Exception:
            pass

    def _poll(self):
        if not self.win.winfo_exists():
            return
        self.redraw()
        self._after_id = self.win.after(1000, self._poll)

    def close(self):
        try:
            if self.win.winfo_exists():
                self.win.after_cancel(self._after_id)
                self.win.destroy()
        except Exception:
            pass


class ProfileWindow:
    """A window to run a multi-step flow profile on one MFC.

    Each step sets the flow and holds it for its own duration (minutes).
    The sequence runs in the dashboard worker so the UI stays responsive.
    """

    def __init__(self, master, dash):
        self.dash = dash
        self.win = tk.Toplevel(master)
        self.win.title("Flow Profile")
        self.win.geometry("520x320")
        self.win.configure(bg=BG)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        frame = tk.Frame(self.win, bg=PANEL_BG, padx=10, pady=10)
        frame.pack(fill="both", expand=True)

        tk.Label(frame, text="MFC:", bg=PANEL_BG, fg=FG).grid(
            row=0, column=0, sticky="w", pady=3)
        self._mfc_var = tk.StringVar(value="1")
        for key, label in (("1", "MFC1"), ("2", "MFC2"), ("3", "MFC3 (end)")):
            tk.Radiobutton(frame, text=label, variable=self._mfc_var, value=key,
                           bg=PANEL_BG, fg=FG, activebackground=PANEL_BG,
                           activeforeground=FG, selectcolor=BG,
                           highlightthickness=0).grid(row=0, column=int(key),
                                                      sticky="w", pady=3)

        self._setpoints = tk.StringVar(value="40,70,100,140,170,200")
        tk.Label(frame, text="Setpoints (ml/min, comma):", bg=PANEL_BG, fg=FG).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(8, 2))
        tk.Entry(frame, textvariable=self._setpoints, bg=ENTRY_BG, fg=FG,
                 insertbackground=FG).grid(row=2, column=0, columnspan=4,
                                           sticky="ew", pady=2)

        self._minutes = tk.StringVar(value="30,30,30,30,30,30")
        tk.Label(frame, text="Minutes per step (comma):", bg=PANEL_BG, fg=FG).grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(8, 2))
        tk.Entry(frame, textvariable=self._minutes, bg=ENTRY_BG, fg=FG,
                 insertbackground=FG).grid(row=4, column=0, columnspan=4,
                                           sticky="ew", pady=2)

        buttons = tk.Frame(frame, bg=PANEL_BG)
        buttons.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(10, 4))
        self._start_button = tk.Button(
            buttons, text="Start", bg=BUTTON_BG, fg=FG,
            activebackground=BUTTON_ACTIVE, command=self._start)
        self._start_button.pack(side="left")
        self._stop_button = tk.Button(
            buttons, text="Stop", bg=BUTTON_BG, fg=FG,
            activebackground=BUTTON_ACTIVE, command=self._stop,
            state="disabled")
        self._stop_button.pack(side="left", padx=(6, 0))

        self._status = tk.StringVar(value="")
        tk.Label(frame, textvariable=self._status, bg=PANEL_BG, fg=FG_DIM).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(6, 0))

        frame.columnconfigure(3, weight=1)
        self.win.after(500, self._poll)

    def _start(self):
        try:
            setpoints = [float(x) for x in self._setpoints.get().split(",")]
            minutes = [float(x) for x in self._minutes.get().split(",")]
        except ValueError:
            self._status.set("Setpoints and minutes must be comma-separated numbers.")
            return
        if len(minutes) == 1 and len(setpoints) > 1:
            minutes = minutes * len(setpoints)
        if len(minutes) != len(setpoints):
            self._status.set("Setpoints and minutes lists must match.")
            return
        if self.dash._on_profile_start(self._mfc_var.get(), setpoints, minutes):
            self._status.set("Profile running…")
            self._start_button.config(state="disabled")
            self._stop_button.config(state="normal")

    def _stop(self):
        self.dash._on_profile_stop()
        self._status.set("stopped")
        self._start_button.config(state="normal")
        self._stop_button.config(state="disabled")

    def _poll(self):
        profile = self.dash._profile
        if profile is not None:
            total = len(profile["setpoints"])
            step = min(profile["idx"] + 1, total)
            remaining = max(0, profile["next"] - time.time())
            self._status.set(
                f"{profile['name']}: step {step}/{total}  "
                f"setpoint {profile['current']:.0f}  "
                f"next in {remaining/60:.1f} min"
            )
            self._start_button.config(state="disabled")
            self._stop_button.config(state="normal")
        if self.win.winfo_exists():
            self.win.after(500, self._poll)

    def close(self):
        try:
            if self.win.winfo_exists():
                self.win.destroy()
        except Exception:
            pass


class Dashboard:
    """
    Local control dashboard for sampler hardware
    """

    def __init__(
        self,
        root,
        valve=None,
        mfc=None,
        pressure_sensor=None,
        pump=None,
        co2=None,
        valve_num_positions=16,
        co2_log_path="co2_log.csv",
        co2_log_window=60.0,
        co2_log_fields=(),
        co2_log_mode="average",
        mfc2=None,
        mfc3=None,
    ):
        self.root = root
        self.root.title("Abbey ROAD (Remote Observation & Aquistion Dashboard)")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1560, screen_w - 20)
        height = min(900, screen_h - 80)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(1000, width), min(560, height))
        self.root.configure(bg=BG)
        self._setup_style()

        self._lock = threading.Lock()
        self._queue = Queue()      # worker - UI updates every 1s automatically
        self._actions = Queue()    # UI - worker commands e.g. set flow, Pump on
        self._stop = threading.Event()

        self.valve = valve
        self.mfc = mfc
        self.mfc2 = mfc2
        self.mfc3 = mfc3
        self.sensor = pressure_sensor
        self.pump = pump
        self.co2 = co2
        self.valve_num_positions = valve_num_positions
        self.co2_log_path = co2_log_path
        self.co2_log_window = co2_log_window
        self.co2_log_fields = tuple(co2_log_fields)
        self._log_extra_fields = tuple(co2_log_fields) + (
            "mfc_flow", "mfc2_flow", "mfc3_flow", "valve_position", "calib_ppm",
        )
        self.co2_log_mode = co2_log_mode
        self._co2_recorder = None
        self._co2_log_full = None
        self._co2_history = collections.deque(maxlen=1800)  # ~30 min at 1 Hz
        self._mfc_history = collections.deque(maxlen=1800)
        self._mfc2_history = collections.deque(maxlen=1800)
        self._mfc3_history = collections.deque(maxlen=1800)
        self._pressure_history = collections.deque(maxlen=1800)
        self._last_graph_draw = 0.0
        self._ramps = {"": None, "2": None, "3": None}
        self._valve_cycle = None
        self._profile = None
        self._profile_window = None
        self._enlarged_windows = []
        self._calib_ppm = None
        self._calib_buttons = {}
        self._pump_state = "OFF"

        self._build_ui()

        for name, device in (
            ("Valve", self.valve),
            ("MFC1", self.mfc),
            ("MFC2", self.mfc2),
            ("MFC3 (end)", self.mfc3),
            ("Pressure sensor", self.sensor),
            ("Pump", self.pump),
            ("CO2 sensor", self.co2),
        ):
            if device is None:
                self._set_status(f"{name} not connected")

        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()
        self.root.after(UI_POLL_INTERVAL, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # ------------------------------------------------------------------ UI

    def _setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Dashboard.TFrame", background=BG)
        style.configure(
            "Dashboard.TLabelframe",
            background=PANEL_BG,
            foreground=FG,
        )
        style.configure(
            "Dashboard.TLabelframe.Label",
            background=PANEL_BG,
            foreground=FG,
        )
        style.layout(
            "Dashboard.TLabelframe", style.layout("TLabelframe")
        )
        style.layout(
            "Dashboard.TLabelframe.Label",
            style.layout("TLabelframe.Label"),
        )
        style.configure(
            "Dashboard.TEntry",
            fieldbackground=ENTRY_BG,
            foreground=FG,
            insertcolor=FG,
        )
        style.configure(
            "Dashboard.TSpinbox",
            fieldbackground=ENTRY_BG,
            foreground=FG,
            insertcolor=FG,
            arrowcolor=FG_DIM,
        )
        style.layout("Dashboard.TSpinbox", style.layout("TSpinbox"))
        style.configure(
            "Dashboard.TButton",
            background=BUTTON_BG,
            foreground=FG,
            bordercolor=BUTTON_BG,
            lightcolor=BUTTON_BG,
            darkcolor=BUTTON_BG,
            focuscolor=BUTTON_BG,
        )
        style.map(
            "Dashboard.TButton",
            background=[("active", BUTTON_ACTIVE), ("disabled", BUTTON_BG)],
            foreground=[("disabled", FG_DIM)],
        )

    def _build_ui(self):
        self._var_serial = tk.StringVar(value="—")
        self._var_capacity = tk.StringVar(value="—")
        self._var_unit = tk.StringVar(value="—")
        self._var_flow = tk.StringVar(value="—")
        self._var_setpoint = tk.StringVar(value="—")
        self._var_counter = tk.StringVar(value="—")
        self._var_counter_unit = tk.StringVar(value="")

        self._var_serial2 = tk.StringVar(value="—")
        self._var_capacity2 = tk.StringVar(value="—")
        self._var_unit2 = tk.StringVar(value="—")
        self._var_flow2 = tk.StringVar(value="—")
        self._var_setpoint2 = tk.StringVar(value="—")
        self._var_counter2 = tk.StringVar(value="—")
        self._var_counter_unit2 = tk.StringVar(value="")

        self._var_serial3 = tk.StringVar(value="—")
        self._var_capacity3 = tk.StringVar(value="—")
        self._var_unit3 = tk.StringVar(value="—")
        self._var_flow3 = tk.StringVar(value="—")
        self._var_setpoint3 = tk.StringVar(value="—")
        self._var_counter3 = tk.StringVar(value="—")
        self._var_counter_unit3 = tk.StringVar(value="")

        self._var_pressure = tk.StringVar(value="—")
        self._var_firmware = tk.StringVar(value="—")
        self._var_pump = tk.StringVar(value="OFF")
        self._var_valve_pos = tk.StringVar(value="—")
        self._var_co2 = tk.StringVar(value="—")
        self._var_log_state = tk.StringVar(value="Logging: off")
        self._var_log_mode = tk.StringVar(value=self.co2_log_mode)
        self._var_calib_state = tk.StringVar(value="Calib: none")
        self._var_status = tk.StringVar(value="Ready")
        self._var_set_entry = tk.StringVar(value="0")
        self._var_set_entry2 = tk.StringVar(value="0")
        self._var_set_entry3 = tk.StringVar(value="0")
        self._var_valve_entry = tk.StringVar(value="1")
        self._var_valve_posa = tk.StringVar(value="1")
        self._var_valve_posb = tk.StringVar(value="2")
        self._var_valve_posc = tk.StringVar(value="")
        self._var_valve_interval = tk.StringVar(value="5")
        self._var_valve_cycle_state = tk.StringVar(value="")

        for suffix in ("", "2", "3"):
            setattr(self, f"_ramp_target{suffix}", tk.StringVar(value="0"))
            setattr(self, f"_ramp_step{suffix}", tk.StringVar(value="1"))
            setattr(self, f"_ramp_interval{suffix}", tk.StringVar(value="10"))
            setattr(self, f"_ramp_state{suffix}", tk.StringVar(value=""))

        self._set_flow_button = None
        self._stop_flow_button = None
        self._set_flow_button2 = None
        self._stop_flow_button2 = None
        self._set_flow_button3 = None
        self._stop_flow_button3 = None
        self._valve_go_button = None
        self._valve_home_button = None

        header = tk.Frame(self.root, bg=BG)
        header.grid(row=0, column=0, columnspan=6, sticky="ew", padx=10, pady=(10, 5))
        tk.Label(
            header, text="Abbey ROAD",
            font=("Helvetica", 16, "bold"), bg=BG, fg=FG,
        ).pack(side="left")
        ttk.Button(
            header, text="Flow Profile…", style="Dashboard.TButton",
            command=self._open_profile_window,
        ).pack(side="right")

        # scrollable middle area so nothing is hidden on small screens
        self._scroll_canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        self._scroll_canvas.grid(row=1, column=0, columnspan=6, sticky="nsew",
                                 padx=(10, 0), pady=(5, 0))
        scrollbar = ttk.Scrollbar(self.root, orient="vertical",
                                  command=self._scroll_canvas.yview)
        scrollbar.grid(row=1, column=6, sticky="ns")
        self._scroll_canvas.configure(yscrollcommand=scrollbar.set)

        inner = ttk.Frame(self._scroll_canvas, style="Dashboard.TFrame")
        inner_id = self._scroll_canvas.create_window((0, 0), window=inner,
                                                     anchor="nw")
        inner.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.configure(
                scrollregion=self._scroll_canvas.bbox("all")
            ),
        )
        self._scroll_canvas.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.itemconfigure(inner_id, width=e.width),
        )
        for button in (4, 5):
            self._scroll_canvas.bind(
                f"<Button-{button}>",
                lambda e: self._scroll_canvas.yview_scroll(
                    -1 if e.num == 4 else 1, "units"
                ),
            )
        self._scroll_canvas.bind_all("<MouseWheel>",
                                     lambda e: self._scroll_canvas.yview_scroll(
                                         -1 * (e.delta // 120), "units"
                                     ))

        content = ttk.Frame(inner, style="Dashboard.TFrame")
        content.pack(fill="both", expand=True)
        content.columnconfigure((0, 1, 2, 3, 4, 5), weight=1, uniform="panel")
        content.rowconfigure(0, weight=1)

        mfc_frame = ttk.LabelFrame(
            content, text="MFC1", style="Dashboard.TLabelframe",
        )
        mfc_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self._build_mfc_panel(mfc_frame, "", self._on_set_flow)

        mfc2_frame = ttk.LabelFrame(
            content, text="MFC2", style="Dashboard.TLabelframe"
        )
        mfc2_frame.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        if self.mfc2 is not None:
            self._build_mfc_panel(mfc2_frame, "2", self._on_set_flow2)
        else:
            tk.Label(mfc2_frame, text="not connected", bg=PANEL_BG, fg=FG_DIM
                     ).pack(padx=8, pady=8)

        mfc3_frame = ttk.LabelFrame(
            content, text="MFC3 (end)", style="Dashboard.TLabelframe"
        )
        mfc3_frame.grid(row=0, column=2, sticky="nsew", padx=(0, 10))
        if self.mfc3 is not None:
            self._build_mfc_panel(mfc3_frame, "3", self._on_set_flow3)
        else:
            tk.Label(mfc3_frame, text="not connected", bg=PANEL_BG, fg=FG_DIM
                     ).pack(padx=8, pady=8)

        pump_frame = ttk.LabelFrame(
            content, text="Pump", style="Dashboard.TLabelframe"
        )
        pump_frame.grid(row=0, column=3, sticky="nsew", padx=(0, 10))
        self._build_pump_panel(pump_frame)

        sensor_frame = ttk.LabelFrame(
            content, text="Pressure Sensor", style="Dashboard.TLabelframe"
        )
        sensor_frame.grid(row=0, column=4, sticky="nsew", padx=(0, 10))
        self._build_sensor_panel(sensor_frame)

        valve_frame = ttk.LabelFrame(
            content, text="Valve (EUTA)", style="Dashboard.TLabelframe"
        )
        valve_frame.grid(row=0, column=5, sticky="nsew")
        self._build_valve_panel(valve_frame)

        co2_frame = ttk.LabelFrame(
            content, text="CO2 Sensor (GMP343)", style="Dashboard.TLabelframe"
        )
        co2_frame.grid(row=1, column=0, columnspan=6, sticky="nsew", pady=(10, 0))
        self._build_co2_panel(co2_frame)

        self._trend_plots = []  # (canvas, history, color, title) for drawing + enlarge
        plot_specs = (
            ("MFC1 flow", self._mfc_history, "#7ab8ff"),
            ("MFC2 flow", self._mfc2_history, "#8fd694"),
            ("MFC3 (end) flow", self._mfc3_history, "#f2a25c"),
        )
        for plot_idx, (title, history, color) in enumerate(plot_specs):
            plot_frame = ttk.LabelFrame(
                content, text=title, style="Dashboard.TLabelframe"
            )
            plot_frame.grid(row=2, column=plot_idx * 2, columnspan=2,
                            sticky="nsew", padx=(0, 10) if plot_idx < 2 else (0, 0),
                            pady=(10, 0))
            canvas = tk.Canvas(
                plot_frame, bg=PANEL_BG, height=100, highlightthickness=0
            )
            canvas.pack(fill="both", expand=True, padx=4, pady=(4, 0))
            buttons = ttk.Frame(plot_frame, style="Dashboard.TFrame")
            buttons.pack(fill="x", padx=4, pady=2)
            ttk.Button(
                buttons, text="Enlarge", style="Dashboard.TButton",
                command=lambda i=plot_idx: self._open_enlarged(i),
            ).pack(side="left")
            canvas.bind(
                "<Configure>",
                lambda e, c=canvas, h=history, col=color: self._draw_mfc_trace(c, h, col),
            )
            self._trend_plots.append((canvas, history, color, title))

        pressure_frame = ttk.LabelFrame(
            content, text="Pressure (bar)", style="Dashboard.TLabelframe"
        )
        pressure_frame.grid(row=3, column=0, columnspan=6, sticky="nsew", pady=(10, 0))
        pressure_canvas = tk.Canvas(
            pressure_frame, bg=PANEL_BG, height=100, highlightthickness=0
        )
        pressure_canvas.pack(fill="both", expand=True, padx=4, pady=(4, 0))
        pressure_buttons = ttk.Frame(pressure_frame, style="Dashboard.TFrame")
        pressure_buttons.pack(fill="x", padx=4, pady=2)
        ttk.Button(
            pressure_buttons, text="Enlarge", style="Dashboard.TButton",
            command=lambda i=len(self._trend_plots): self._open_enlarged(i),
        ).pack(side="left")
        pressure_canvas.bind(
            "<Configure>",
            lambda e, c=pressure_canvas, h=self._pressure_history,
                   col="#9fb6ff": self._draw_mfc_trace(c, h, col),
        )
        self._trend_plots.append(
            (pressure_canvas, self._pressure_history, "#9fb6ff", "Pressure (bar)")
        )

        graph_frame = ttk.LabelFrame(
            inner, text="CO2 — last 30 min", style="Dashboard.TLabelframe"
        )
        graph_frame.pack(fill="x", padx=10, pady=(10, 0))
        self._graph_canvas = tk.Canvas(
            graph_frame, bg=PANEL_BG, height=140, highlightthickness=0
        )
        self._graph_canvas.pack(fill="both", expand=True, padx=4, pady=4)
        self._graph_canvas.bind("<Configure>", lambda e: self._draw_co2_graph())

        tk.Label(
            self.root,
            textvariable=self._var_status,
            anchor="w",
            relief="sunken",
            padx=8,
            bg=BG,
            fg=FG,
        ).grid(row=2, column=0, columnspan=6, sticky="ew", padx=10, pady=10)

        self.root.rowconfigure(1, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _field(self, parent, row, text, variable, column=1):
        tk.Label(parent, text=text, anchor="w", bg=PANEL_BG, fg=FG).grid(
            row=row, column=0, sticky="w", padx=8, pady=2
        )
        tk.Label(parent, textvariable=variable, anchor="w", bg=PANEL_BG, fg=FG).grid(
            row=row, column=column, sticky="w", padx=8, pady=2
        )

    def _build_mfc_panel(self, frame, suffix="", on_set=None):
        if on_set is None:
            on_set = self._on_set_flow
        v = lambda name: getattr(self, f"_var_{name}{suffix}")
        self._field(frame, 0, "Serial:", v("serial"))
        self._field(frame, 1, "Capacity:", v("capacity"))
        self._field(frame, 2, "Unit:", v("unit"))
        self._field(frame, 3, "Flow:", v("flow"))
        self._field(frame, 4, "Setpoint:", v("setpoint"))
        self._field(frame, 5, "Total:", v("counter"))

        entry_row = ttk.Frame(frame, style="Dashboard.TFrame")
        entry_row.grid(row=6, column=0, columnspan=2, sticky="ew", padx=8, pady=(10, 4))
        entry = ttk.Entry(
            entry_row, textvariable=v("set_entry"), width=10,
            style="Dashboard.TEntry",
        )
        entry.pack(side="left")
        entry.bind("<Return>", lambda e: on_set())

        set_button = ttk.Button(
            entry_row, text="Set Flow", command=on_set,
            style="Dashboard.TButton",
        )
        set_button.pack(side="left", padx=(6, 0))
        stop_button = ttk.Button(
            frame, text="Stop Flow",
            command=lambda: self._submit(f"stop_flow{suffix}"),
            style="Dashboard.TButton",
        )
        stop_button.grid(row=7, column=0, columnspan=2, sticky="ew", padx=8, pady=4)

        ramp_entries = ttk.Frame(frame, style="Dashboard.TFrame")
        ramp_entries.grid(row=8, column=0, columnspan=2, sticky="ew",
                          padx=6, pady=(6, 2))

        def ramp_entry(label, var, width=4):
            tk.Label(ramp_entries, text=label, bg=PANEL_BG, fg=FG_DIM).pack(
                side="left", padx=(2, 1)
            )
            tk.Entry(ramp_entries, textvariable=var, width=width, bg=ENTRY_BG,
                     fg=FG, insertbackground=FG).pack(side="left", padx=(0, 4))

        ramp_entry("→", getattr(self, f"_ramp_target{suffix}"))
        ramp_entry("Δ", getattr(self, f"_ramp_step{suffix}"))
        ramp_entry("min", getattr(self, f"_ramp_interval{suffix}"))

        ramp_buttons = ttk.Frame(frame, style="Dashboard.TFrame")
        ramp_buttons.grid(row=9, column=0, columnspan=2, sticky="ew",
                          padx=6, pady=(0, 8))

        ramp_button = ttk.Button(
            ramp_buttons, text="Ramp", style="Dashboard.TButton",
            command=lambda s=suffix: self._on_toggle_ramp(s),
        )
        ramp_button.pack(side="left")
        setattr(self, f"_ramp_button{suffix}", ramp_button)
        ttk.Button(
            ramp_buttons, text="Reset", style="Dashboard.TButton",
            command=lambda s=suffix: self._submit(f"reset_counter{s}"),
        ).pack(side="left", padx=(4, 0))
        tk.Label(
            ramp_buttons, textvariable=getattr(self, f"_ramp_state{suffix}"),
            bg=PANEL_BG, fg=FG_DIM,
        ).pack(side="left", padx=(6, 0))

        setattr(self, f"_set_flow_button{suffix}", set_button)
        setattr(self, f"_stop_flow_button{suffix}", stop_button)
        device = {"": self.mfc, "2": self.mfc2, "3": self.mfc3}.get(suffix)
        if device is None:
            ramp_button.config(state="disabled")
        if device is None:
            set_button.config(state="disabled")
            stop_button.config(state="disabled")

    def _build_pump_panel(self, frame):
        self._pump_status_label = tk.Label(
            frame,
            textvariable=self._var_pump,
            font=("Helvetica", 12, "bold"),
            fg=PUMP_OFF,
            bg=PANEL_BG,
        )
        self._pump_status_label.grid(row=0, column=0, padx=8, pady=4)

        on_button = tk.Button(
            frame,
            text="Pump ON",
            bg="#2e8b57",
            fg="white",
            activebackground="#3cb371",
            width=12,
            command=lambda: self._submit("pump_on"),
        )
        on_button.grid(row=1, column=0, padx=8, pady=6)

        off_button = tk.Button(
            frame,
            text="Pump OFF",
            bg="#b22222",
            fg="white",
            activebackground="#cd5c5c",
            width=12,
            command=lambda: self._submit("pump_off"),
        )
        off_button.grid(row=2, column=0, padx=8, pady=6)

        if self.pump is None:
            on_button.config(state="disabled")
            off_button.config(state="disabled")

    def _build_sensor_panel(self, frame):
        self._field(frame, 0, "Pressure:", self._var_pressure)
        self._field(frame, 1, "Firmware:", self._var_firmware)

    def _build_valve_panel(self, frame):
        self._field(frame, 0, "Position:", self._var_valve_pos)

        entry_row = ttk.Frame(frame, style="Dashboard.TFrame")
        entry_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(10, 4))
        spinbox = ttk.Spinbox(
            entry_row,
            from_=1,
            to=self.valve_num_positions,
            textvariable=self._var_valve_entry,
            width=6,
            style="Dashboard.TSpinbox",
        )
        spinbox.pack(side="left")
        spinbox.bind("<Return>", lambda e: self._on_valve_go())

        self._valve_go_button = ttk.Button(
            entry_row, text="Go", command=self._on_valve_go,
            style="Dashboard.TButton",
        )
        self._valve_go_button.pack(side="left", padx=(6, 0))

        self._valve_home_button = ttk.Button(
            frame, text="Home (position 1)", command=lambda: self._submit("valve_home"),
            style="Dashboard.TButton",
        )
        self._valve_home_button.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=4)

        cycle_entries = ttk.Frame(frame, style="Dashboard.TFrame")
        cycle_entries.grid(row=3, column=0, columnspan=2, sticky="ew",
                           padx=6, pady=(6, 2))

        def cycle_entry(label, var, width=3):
            tk.Label(cycle_entries, text=label, bg=PANEL_BG, fg=FG_DIM).pack(
                side="left", padx=(2, 1)
            )
            tk.Entry(cycle_entries, textvariable=var, width=width, bg=ENTRY_BG,
                     fg=FG, insertbackground=FG).pack(side="left", padx=(0, 4))

        cycle_entry("A", self._var_valve_posa)
        cycle_entry("B", self._var_valve_posb)
        cycle_entry("C", self._var_valve_posc)
        cycle_entry("min", self._var_valve_interval)

        cycle_buttons = ttk.Frame(frame, style="Dashboard.TFrame")
        cycle_buttons.grid(row=4, column=0, columnspan=2, sticky="ew",
                           padx=6, pady=(0, 8))
        self._valve_cycle_button = ttk.Button(
            cycle_buttons, text="Cycle", style="Dashboard.TButton",
            command=self._on_toggle_valve_cycle,
        )
        self._valve_cycle_button.pack(side="left")
        tk.Label(
            cycle_buttons, textvariable=self._var_valve_cycle_state,
            bg=PANEL_BG, fg=FG_DIM,
        ).pack(side="left", padx=(6, 0))

        if self.valve is None:
            self._valve_go_button.config(state="disabled")
            self._valve_home_button.config(state="disabled")
            self._valve_cycle_button.config(state="disabled")

    def _on_toggle_valve_cycle(self):
        """Start/stop cycling the valve between two positions."""
        if self.valve is None:
            return
        if self._valve_cycle is not None:
            self._valve_cycle = None
            self._valve_cycle_button.config(text="Cycle")
            self._var_valve_cycle_state.set("stopped")
            self._set_status("Valve cycling stopped")
            return
        try:
            pos_a = int(self._var_valve_posa.get())
            pos_b = int(self._var_valve_posb.get())
            c_raw = self._var_valve_posc.get().strip()
            interval = float(self._var_valve_interval.get()) * 60.0
        except ValueError:
            messagebox.showerror("Invalid cycle", "Positions and interval must be numbers.")
            return
        positions = [pos_a, pos_b]
        if c_raw:
            positions.append(int(c_raw))
        for pos in positions:
            if not 1 <= pos <= self.valve_num_positions:
                messagebox.showerror(
                    "Invalid cycle",
                    f"Position {pos} out of range (1..{self.valve_num_positions}).",
                )
                return
        if interval <= 0:
            messagebox.showerror("Invalid cycle", "Interval must be > 0 min.")
            return
        self._valve_cycle = {
            "positions": positions, "interval": interval,
            "next": 0.0, "idx": 0,
        }
        self._valve_cycle_button.config(text="Stop Cycle")
        seq = "↔".join(str(p) for p in positions)
        self._var_valve_cycle_state.set(f"{seq} every {interval/60:.0f} min")
        self._set_status(
            f"Valve cycling: {seq} every {interval/60:.0f} min"
        )

    def _step_valve_cycle(self):
        """Advance the valve position cycler (worker thread)."""
        cycle = self._valve_cycle
        if cycle is None:
            return
        now = time.time()
        if now < cycle["next"]:
            return
        target = cycle["positions"][cycle["idx"]]
        cycle["idx"] = (cycle["idx"] + 1) % len(cycle["positions"])
        try:
            with self._lock:
                self.valve.go(target, wait=True)
            cycle["next"] = now + cycle["interval"]
            self._queue.put({"valve_cycle_state": (target, cycle["idx"])})
        except Exception as exc:
            self._valve_cycle = None
            self._valve_cycle_button.config(text="Cycle")
            self._var_valve_cycle_state.set("error")
            self._queue.put({"error": f"valve cycle: {exc}"})

    # ------------------------------------------------------ flow profile

    def _on_profile_start(self, mfc_key, setpoints, minutes):
        """Start a flow profile: a list of (setpoint, duration_min) steps."""
        device = {"1": self.mfc, "2": self.mfc2, "3": self.mfc3}.get(mfc_key)
        name = {"1": "MFC1", "2": "MFC2", "3": "MFC3 (end)"}[mfc_key]
        suffix = {"1": "", "2": "2", "3": "3"}[mfc_key]
        if device is None:
            messagebox.showerror("Flow Profile", f"{name} not connected.")
            return False
        for sp in setpoints:
            if sp < 0 or sp > device.capacity:
                messagebox.showerror(
                    "Flow Profile",
                    f"Setpoint {sp} exceeds capacity {device.capacity} {device.unit}.",
                )
                return False
        if any(m <= 0 for m in minutes):
            messagebox.showerror("Flow Profile", "Durations must be > 0 min.")
            return False
        with self._lock:
            self._profile = {
                "device": device, "name": name, "suffix": suffix,
                "setpoints": setpoints, "minutes": minutes,
                "idx": 0, "next": 0.0, "current": 0.0,
            }
        self._set_status(f"Flow profile started on {name}")
        return True

    def _on_profile_stop(self):
        """Stop the running flow profile and zero the flow."""
        profile = self._profile
        with self._lock:
            self._profile = None
        if profile is not None:
            self._submit(f"stop_flow{profile['suffix']}")
            self._set_status(f"Flow profile stopped ({profile['name']})")

    def _step_profile(self):
        """Advance the flow profile (worker thread, non-blocking)."""
        profile = self._profile
        if profile is None:
            return
        now = time.time()
        if now < profile["next"]:
            return
        if profile["idx"] >= len(profile["setpoints"]):
            with self._lock:
                self._profile = None
            self._submit(f"stop_flow{profile['suffix']}")
            self._queue.put({"profile_done": profile["name"]})
            return
        setpoint = profile["setpoints"][profile["idx"]]
        try:
            with self._lock:
                profile["device"].set_flow(setpoint)
        except Exception as exc:
            with self._lock:
                self._profile = None
            self._submit(f"stop_flow{profile['suffix']}")
            self._queue.put({"error": f"profile {profile['name']}: {exc}"})
            return
        profile["idx"] += 1
        profile["current"] = setpoint
        profile["next"] = now + profile["minutes"][profile["idx"] - 1] * 60.0

    def _build_co2_panel(self, frame):
        frame.columnconfigure(1, weight=1)
        tk.Label(
            frame, text="CO2",
            font=("Helvetica", 12, "bold"), bg=PANEL_BG, fg=FG,
        ).grid(row=0, column=0, sticky="w", padx=12, pady=8)
        tk.Label(
            frame, textvariable=self._var_co2,
            font=("Helvetica", 24, "bold"), bg=PANEL_BG, fg="#a5c8ff",
        ).grid(row=0, column=1, sticky="w", padx=8, pady=4)

        controls = ttk.Frame(frame, style="Dashboard.TFrame")
        controls.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self._log_button = ttk.Button(
            controls, text="Start Logging", command=self._on_toggle_logging,
            style="Dashboard.TButton",
        )
        self._log_button.pack(side="left")
        tk.Label(
            controls, text="log:", bg=PANEL_BG, fg=FG,
        ).pack(side="left", padx=(10, 2))
        tk.Radiobutton(
            controls, text="minute avg", variable=self._var_log_mode, value="average",
            bg=PANEL_BG, fg=FG, activebackground=PANEL_BG, activeforeground=FG,
            selectcolor=BG, highlightthickness=0,
        ).pack(side="left")
        tk.Radiobutton(
            controls, text="raw ~2 s", variable=self._var_log_mode, value="raw",
            bg=PANEL_BG, fg=FG, activebackground=PANEL_BG, activeforeground=FG,
            selectcolor=BG, highlightthickness=0,
        ).pack(side="left")
        tk.Label(
            controls, textvariable=self._var_log_state,
            anchor="w", bg=PANEL_BG, fg=FG_DIM,
        ).pack(side="left", padx=(12, 0))

        calib = ttk.Frame(frame, style="Dashboard.TFrame")
        calib.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        tk.Label(
            calib, text="Calib gas:", bg=PANEL_BG, fg=FG,
        ).pack(side="left")
        for value, label in ((0, "0 ppm"), (3, "3 ppm"), (400, "400 ppm")):
            button = tk.Button(
                calib, text=label, width=8, bg=BUTTON_BG, fg=FG,
                activebackground=BUTTON_ACTIVE,
                command=lambda v=value: self._on_calib_select(v),
            )
            button.pack(side="left", padx=(6, 0))
            self._calib_buttons[value] = button
        tk.Label(
            calib, textvariable=self._var_calib_state,
            bg=PANEL_BG, fg=FG_DIM,
        ).pack(side="left", padx=(12, 0))

    # ----------------------------------------------------------- CO2 graph

    def _maybe_draw_graph(self):
        now = time.time()
        if now - self._last_graph_draw < 2.0:
            return
        self._last_graph_draw = now
        self._draw_co2_graph()
        for canvas, history, color, _title in self._trend_plots:
            self._draw_mfc_trace(canvas, history, color)

    def _draw_mfc_trace(self, canvas, history, color):
        """Draw a small rolling trace of an MFC flow on a canvas."""
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 50 or height < 50:
            return
        now = time.time()
        window = 1800.0
        points = [(t, v) for t, v in history if now - t <= window]
        if len(points) < 2:
            canvas.create_text(width // 2, height // 2,
                               text="collecting flow data…", fill=FG_DIM)
            return
        values = [v for _, v in points]
        lo, hi = min(values), max(values)
        if hi - lo < 0.5:
            lo, hi = lo - 0.25, hi + 0.25
        pad = max(0.5, (hi - lo) * 0.1)
        lo, hi = lo - pad, hi + pad

        m_left, m_right, m_top, m_bottom = 38, 10, 8, 18
        plot_w = width - m_left - m_right
        plot_h = height - m_top - m_bottom
        t0 = now - window

        def tx(t):
            return m_left + (t - t0) / window * plot_w

        def ty(v):
            return m_top + (hi - v) / (hi - lo) * plot_h

        for frac in (0.0, 0.5, 1.0):
            yy = m_top + frac * plot_h
            value = hi - frac * (hi - lo)
            canvas.create_line(m_left, yy, m_left + plot_w, yy, fill="#1e3a63")
            canvas.create_text(m_left - 4, yy, text=f"{value:.1f}",
                               anchor="e", fill=FG_DIM, font=("Helvetica", 7))
        for frac in (0.0, 0.5, 1.0):
            tt = t0 + frac * window
            canvas.create_text(m_left + frac * plot_w, height - 6,
                               text=time.strftime("%H:%M", time.localtime(tt)),
                               anchor="n", fill=FG_DIM, font=("Helvetica", 7))

        coords = []
        for t, v in points:
            coords.extend((tx(t), ty(v)))
        if len(coords) >= 4:
            canvas.create_line(*coords, fill=color, width=1.5, smooth=True)

        last = points[-1][1]
        canvas.create_text(m_left + plot_w - 2, m_top + 2,
                           text=f"{last:.1f}", anchor="ne", fill=color,
                           font=("Helvetica", 9, "bold"))

    def _open_profile_window(self):
        """Open (or lift) the flow-profile window."""
        if self._profile_window is not None and self._profile_window.win.winfo_exists():
            self._profile_window.win.lift()
            return
        self._profile_window = ProfileWindow(self.root, self)

    def _open_enlarged(self, plot_idx):
        """Open a large live window for one of the trend plots."""
        from dashboard import EnlargedPlotWindow
        canvas, history, color, title = self._trend_plots[plot_idx]

        def trace(target):
            self._draw_mfc_trace(target, history, color)

        window = EnlargedPlotWindow(self.root, trace, title)
        self._enlarged_windows.append(window)

    def _draw_co2_graph(self):
        canvas = self._graph_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 50 or height < 50:
            return

        now = time.time()
        window = 1800.0  # last 30 minutes
        points = [(t, c) for t, c in self._co2_history if now - t <= window]
        if len(points) < 2:
            canvas.create_text(width // 2, height // 2,
                               text="collecting CO2 data…", fill=FG_DIM)
            return

        co2s = [c for _, c in points]
        lo, hi = min(co2s), max(co2s)
        if hi - lo < 1.0:
            lo, hi = lo - 0.5, hi + 0.5
        pad = max(2.0, (hi - lo) * 0.1)
        lo, hi = lo - pad, hi + pad

        m_left, m_right, m_top, m_bottom = 46, 12, 12, 24
        plot_w = width - m_left - m_right
        plot_h = height - m_top - m_bottom
        t0 = now - window

        def tx(t):
            return m_left + (t - t0) / window * plot_w

        def ty(c):
            return m_top + (hi - c) / (hi - lo) * plot_h

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            yy = m_top + frac * plot_h
            value = hi - frac * (hi - lo)
            canvas.create_line(m_left, yy, m_left + plot_w, yy, fill="#1e3a63")
            canvas.create_text(m_left - 6, yy, text=f"{value:.0f}",
                               anchor="e", fill=FG_DIM, font=("Helvetica", 8))

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            tt = t0 + frac * window
            canvas.create_text(m_left + frac * plot_w, height - 10,
                               text=time.strftime("%H:%M", time.localtime(tt)),
                               anchor="n", fill=FG_DIM, font=("Helvetica", 8))

        coords = []
        for t, c in points:
            coords.extend((tx(t), ty(c)))
        if len(coords) >= 4:
            canvas.create_line(*coords, fill="#7ab8ff", width=1.5, smooth=True)

        last_c = points[-1][1]
        canvas.create_text(m_left + plot_w - 4, m_top + 4,
                           text=f"{last_c:.1f} ppm", anchor="ne",
                           fill="#a5c8ff", font=("Helvetica", 9, "bold"))

    def _set_status(self, text):
        self._var_status.set(f"{time.strftime('%H:%M:%S')}  {text}")

    # ------------------------------------------------------------- actions

    def _submit(self, name, *args):
        self._actions.put((name, *args))

    def _on_set_flow(self):
        if self.mfc is None:
            return
        try:
            value = float(self._var_set_entry.get())
        except ValueError:
            messagebox.showerror("Invalid setpoint", "Enter a numeric flow.")
            return
        if value < 0:
            messagebox.showerror("Invalid setpoint", "Flow cannot be negative.")
            return
        if value > self.mfc.capacity:
            messagebox.showerror(
                "Invalid setpoint",
                f"Flow {value} exceeds capacity of "
                f"{self.mfc.capacity} {self.mfc.unit}.",
            )
            return
        self._submit("set_flow", value)
        self._set_status(f"Setting flow to {value} {self.mfc.unit}...")

    def _on_set_flow2(self):
        if self.mfc2 is None:
            return
        try:
            value = float(self._var_set_entry2.get())
        except ValueError:
            messagebox.showerror("Invalid setpoint", "Enter a numeric flow.")
            return
        if value < 0:
            messagebox.showerror("Invalid setpoint", "Flow cannot be negative.")
            return
        if value > self.mfc2.capacity:
            messagebox.showerror(
                "Invalid setpoint",
                f"Flow {value} exceeds capacity of "
                f"{self.mfc2.capacity} {self.mfc2.unit}.",
            )
            return
        self._submit("set_flow2", value)
        self._set_status(f"MFC2: setting flow to {value} {self.mfc2.unit}...")

    def _on_set_flow3(self):
        if self.mfc3 is None:
            return
        try:
            value = float(self._var_set_entry3.get())
        except ValueError:
            messagebox.showerror("Invalid setpoint", "Enter a numeric flow.")
            return
        if value < 0:
            messagebox.showerror("Invalid setpoint", "Flow cannot be negative.")
            return
        if value > self.mfc3.capacity:
            messagebox.showerror(
                "Invalid setpoint",
                f"Flow {value} exceeds capacity of "
                f"{self.mfc3.capacity} {self.mfc3.unit}.",
            )
            return
        self._submit("set_flow3", value)
        self._set_status(f"MFC3 (end): setting flow to {value} {self.mfc3.unit}...")

    def _on_toggle_ramp(self, suffix):
        """Start or stop a flow ramp for one MFC (target, step, interval)."""
        device = {"": self.mfc, "2": self.mfc2, "3": self.mfc3}.get(suffix)
        name = {"": "MFC1", "2": "MFC2", "3": "MFC3 (end)"}[suffix]
        if device is None:
            return
        if self._ramps.get(suffix) is not None:
            self._ramps[suffix] = None
            getattr(self, f"_ramp_button{suffix}").config(text="Ramp")
            getattr(self, f"_ramp_state{suffix}").set("stopped")
            self._set_status(f"{name}: ramp stopped")
            return
        try:
            target = float(getattr(self, f"_ramp_target{suffix}").get())
            step = float(getattr(self, f"_ramp_step{suffix}").get())
            interval = float(getattr(self, f"_ramp_interval{suffix}").get()) * 60.0
        except ValueError:
            messagebox.showerror("Invalid ramp", "Target, step and interval must be numbers.")
            return
        if target < 0 or step <= 0 or interval <= 0:
            messagebox.showerror(
                "Invalid ramp", "Use target >= 0, step > 0 and interval > 0 min."
            )
            return
        if target > device.capacity:
            messagebox.showerror(
                "Invalid ramp",
                f"Target {target} exceeds capacity {device.capacity} {device.unit}.",
            )
            return
        try:
            current = device.get_setpoint() or 0.0
        except Exception:
            current = 0.0
        self._ramps[suffix] = {
            "device": device,
            "current": float(current),
            "target": float(target),
            "step": float(step),
            "interval": float(interval),
            "next": time.time() + interval,
        }
        getattr(self, f"_ramp_button{suffix}").config(text="Stop Ramp")
        getattr(self, f"_ramp_state{suffix}").set(f"{current:.1f}→{target:.0f}")
        self._set_status(
            f"{name}: ramping +{step:g} every {interval/60:.0f} min to {target:g}"
        )

    def _step_ramps(self):
        """Advance any active flow ramps (called from the worker thread)."""
        now = time.time()
        for suffix, ramp in list(self._ramps.items()):
            if ramp is None or now < ramp["next"]:
                continue
            if ramp["current"] >= ramp["target"] - 1e-9:
                self._ramps[suffix] = None
                self._queue.put({"ramp_done": suffix})
                continue
            new_flow = min(ramp["current"] + ramp["step"], ramp["target"])
            try:
                with self._lock:
                    ramp["device"].set_flow(new_flow)
                ramp["current"] = new_flow
                ramp["next"] = now + ramp["interval"]
                self._queue.put({
                    "ramp_progress": (suffix, new_flow, ramp["target"]),
                })
            except Exception as exc:
                self._ramps[suffix] = None
                self._queue.put({"error": f"ramp {suffix}: {exc}"})

    def _on_valve_go(self):
        if self.valve is None:
            return
        try:
            value = int(self._var_valve_entry.get())
        except ValueError:
            messagebox.showerror("Invalid position", "Enter a number.")
            return
        if not 1 <= value <= self.valve_num_positions:
            messagebox.showerror(
                "Invalid position",
                f"Position must be between 1 and {self.valve_num_positions}.",
            )
            return
        self._submit("valve_go", value)
        self._set_status(f"Moving valve to position {value}...")

    def _new_log_path(self):
        """Return a fresh timestamped CSV path for a new logging session."""
        base = Path(self.co2_log_path)
        base.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        candidate = base / f"co2_{stamp}.csv"
        counter = 1
        while candidate.exists():
            candidate = base / f"co2_{stamp}_{counter}.csv"
            counter += 1
        return str(candidate)

    def _on_calib_select(self, value):
        """Select/deselect the synthetic calibration gas (0, 3 or 400 ppm)."""
        if self._calib_ppm == value:
            self._calib_ppm = None  # toggle off -> NaN in the log
        else:
            self._calib_ppm = value
        for button_value, button in self._calib_buttons.items():
            button.config(
                bg=BUTTON_ACTIVE if button_value == self._calib_ppm else BUTTON_BG
            )
        if self._calib_ppm is None:
            self._var_calib_state.set("Calib: none")
            self._set_status("Calibration gas: none (logged as NaN)")
        else:
            self._var_calib_state.set(f"Calib: {self._calib_ppm} ppm")
            self._set_status(f"Calibration gas: {self._calib_ppm} ppm")

    def _on_toggle_logging(self):
        from co2_logger import CO2LogRecorder

        if self._co2_recorder is None:
            self._co2_log_full = self._new_log_path()
            self._co2_recorder = CO2LogRecorder(
                self._co2_log_full, self.co2_log_window,
                extra_fields=self._log_extra_fields,
                mode=self._var_log_mode.get(),
                last_fields=("valve_position",),
            )
            self._log_button.config(text="Stop Logging")
            self._var_log_state.set(f"Logging to {self._co2_log_full}…")
            self._set_status(f"CO2 logging started: {self._co2_log_full}")
        else:
            with self._lock:
                self._co2_recorder.emit()
                self._co2_recorder = None
            self._log_button.config(text="Start Logging")
            self._var_log_state.set("Logging: off")
            self._set_status(f"CO2 logging stopped: {self._co2_log_full}")

    # -------------------------------------------------------------- worker

    def _run(self):
        while not self._stop.is_set():
            self._dispatch_actions()
            self._step_ramps()
            self._step_valve_cycle()
            self._step_profile()
            self._queue.put(self._read_all())
            self._stop.wait(POLL_INTERVAL)

    def _dispatch_actions(self):
        while not self._stop.is_set():
            try:
                action = self._actions.get_nowait()
            except Empty:
                return
            self._do_action(action)

    def _do_action(self, action):
        name, *args = action
        try:
            with self._lock:
                if name == "pump_on" and self.pump is not None:
                    self.pump.on()
                    self._pump_state = "ON"
                elif name == "pump_off" and self.pump is not None:
                    self.pump.off()
                    self._pump_state = "OFF"
                elif name == "set_flow" and self.mfc is not None:
                    self.mfc.set_flow(args[0])
                elif name == "stop_flow" and self.mfc is not None:
                    self.mfc.stop_flow()
                elif name == "set_flow2" and self.mfc2 is not None:
                    self.mfc2.set_flow(args[0])
                elif name == "stop_flow2" and self.mfc2 is not None:
                    self.mfc2.stop_flow()
                elif name == "set_flow3" and self.mfc3 is not None:
                    self.mfc3.set_flow(args[0])
                elif name == "stop_flow3" and self.mfc3 is not None:
                    self.mfc3.stop_flow()
                elif name.startswith("reset_counter"):
                    suffix = name[len("reset_counter"):]
                    reset_device = {"": self.mfc, "2": self.mfc2,
                                    "3": self.mfc3}.get(suffix)
                    if reset_device is not None:
                        reset_device.reset_counter()
                elif name == "valve_go" and self.valve is not None:
                    self.valve.go(args[0], wait=True)
                elif name == "valve_home" and self.valve is not None:
                    self.valve.home(wait=True)
        except Exception as exc:
            self._queue.put({"error": f"{name}: {exc}"})
        self._queue.put(self._read_all())

    def _read_all(self):
        status = {"pump": self._pump_state}
        with self._lock:
            if self.mfc is not None:
                try:
                    mfc_status = self.mfc.get_status()
                    status["mfc"] = mfc_status
                    if mfc_status.get("flow") is not None:
                        self._mfc_history.append(
                            (time.time(), mfc_status["flow"])
                        )
                except Exception as exc:
                    status["mfc_error"] = str(exc)
            if self.mfc2 is not None:
                try:
                    mfc2_status = self.mfc2.get_status()
                    status["mfc2"] = mfc2_status
                    if mfc2_status.get("flow") is not None:
                        self._mfc2_history.append(
                            (time.time(), mfc2_status["flow"])
                        )
                except Exception as exc:
                    status["mfc2_error"] = str(exc)
            if self.mfc3 is not None:
                try:
                    mfc3_status = self.mfc3.get_status()
                    status["mfc3"] = mfc3_status
                    if mfc3_status.get("flow") is not None:
                        self._mfc3_history.append(
                            (time.time(), mfc3_status["flow"])
                        )
                except Exception as exc:
                    status["mfc3_error"] = str(exc)
            if self.sensor is not None:
                # Firmware (F48) first wakes the sensor; retry once with a
                # fresh wake if the read fails mid-session.
                try:
                    status["firmware"] = self.sensor.get_firmware()
                    status["pressure"] = self.sensor.get_pressure()
                except Exception as exc:
                    time.sleep(0.2)
                    try:
                        self.sensor.wake()
                        status["firmware"] = self.sensor.get_firmware()
                        status["pressure"] = self.sensor.get_pressure()
                    except Exception as exc2:
                        status["pressure_error"] = str(exc2)
                if status.get("pressure") is not None:
                    self._pressure_history.append(
                        (time.time(), status["pressure"])
                    )
            if self.valve is not None:
                try:
                    status["valve_position"] = self.valve.get_position()
                except Exception as exc:
                    status["valve_error"] = str(exc)
            if self.co2 is not None:
                try:
                    reading = self.co2.get_measurement()
                    status["co2"] = reading["co2"]
                    status["co2_unit"] = reading.get("unit") or "ppm"
                    self._co2_history.append((time.time(), reading["co2"]))
                    if self._co2_recorder is not None:
                        extras = {
                            key: reading[key]
                            for key in self.co2_log_fields
                            if key in reading
                        }
                        mfc_status = status.get("mfc")
                        if mfc_status and mfc_status.get("flow") is not None:
                            extras["mfc_flow"] = mfc_status["flow"]
                        mfc2_status = status.get("mfc2")
                        if mfc2_status and mfc2_status.get("flow") is not None:
                            extras["mfc2_flow"] = mfc2_status["flow"]
                        mfc3_status = status.get("mfc3")
                        if mfc3_status and mfc3_status.get("flow") is not None:
                            extras["mfc3_flow"] = mfc3_status["flow"]
                        extras["valve_position"] = status.get("valve_position")
                        extras["calib_ppm"] = (
                            self._calib_ppm
                            if self._calib_ppm is not None
                            else float("nan")
                        )
                        self._co2_recorder.add(
                            time.time(), reading["co2"], extras
                        )
                except Exception as exc:
                    status["co2_error"] = str(exc)
        return status

    # ------------------------------------------------------------ UI loop

    def _poll(self):
        try:
            while True:
                self._populate(self._queue.get_nowait())
        except Empty:
            pass
        self._maybe_draw_graph()
        self.root.after(UI_POLL_INTERVAL, self._poll)

    def _populate(self, data):
        if "error" in data:
            self._set_status("Action failed: " + data["error"])
            return
        if "ramp_done" in data:
            suffix = data["ramp_done"]
            name = {"": "MFC1", "2": "MFC2", "3": "MFC3 (end)"}[suffix]
            getattr(self, f"_ramp_button{suffix}").config(text="Ramp")
            getattr(self, f"_ramp_state{suffix}").set("done")
            self._set_status(f"{name}: ramp target reached")
            return
        if "ramp_progress" in data:
            suffix, current, target = data["ramp_progress"]
            getattr(self, f"_ramp_state{suffix}").set(f"{current:.1f}→{target:.0f}")
            return
        if "valve_cycle_state" in data:
            target, next_pos = data["valve_cycle_state"]
            self._var_valve_cycle_state.set(f"at {target}")
            self._set_status(f"Valve cycle: moved to position {target}")
            return
        if "profile_done" in data:
            self._set_status(f"Flow profile finished: {data['profile_done']}")
            return
        if "mfc_error" in data:
            self._set_status("MFC read failed: " + data["mfc_error"])
        if "mfc" in data:
            mfc = data["mfc"]
            self._var_serial.set(mfc["serial"])
            self._var_capacity.set(_fmt(mfc["capacity"]))
            self._var_unit.set(mfc["unit"])
            self._var_flow.set(_fmt(mfc["flow"], mfc["unit"]))
            self._var_setpoint.set(_fmt(mfc["setpoint"], mfc["unit"]))
            self._var_counter.set(
                f"{mfc.get('counter', 0):.1f} {mfc.get('counter_unit') or 'ln'}"
            )
        elif self.mfc is not None:
            self._set_status("MFC not responding.")
        if "mfc2_error" in data:
            self._set_status("MFC2 read failed: " + data["mfc2_error"])
        if "mfc2" in data:
            mfc2 = data["mfc2"]
            self._var_serial2.set(mfc2["serial"])
            self._var_capacity2.set(_fmt(mfc2["capacity"]))
            self._var_unit2.set(mfc2["unit"])
            self._var_flow2.set(_fmt(mfc2["flow"], mfc2["unit"]))
            self._var_setpoint2.set(_fmt(mfc2["setpoint"], mfc2["unit"]))
            self._var_counter2.set(
                f"{mfc2.get('counter', 0):.1f} {mfc2.get('counter_unit') or 'ln'}"
            )
        elif self.mfc2 is not None:
            self._set_status("MFC2 not responding.")
        if "mfc3_error" in data:
            self._set_status("MFC3 (end) read failed: " + data["mfc3_error"])
        if "mfc3" in data:
            mfc3 = data["mfc3"]
            self._var_serial3.set(mfc3["serial"])
            self._var_capacity3.set(_fmt(mfc3["capacity"]))
            self._var_unit3.set(mfc3["unit"])
            self._var_flow3.set(_fmt(mfc3["flow"], mfc3["unit"]))
            self._var_setpoint3.set(_fmt(mfc3["setpoint"], mfc3["unit"]))
            self._var_counter3.set(
                f"{mfc3.get('counter', 0):.1f} {mfc3.get('counter_unit') or 'ln'}"
            )
        elif self.mfc3 is not None:
            self._set_status("MFC3 (end) not responding.")
        if "pressure_error" in data:
            self._set_status("Pressure read failed: " + data["pressure_error"])
        if "pressure" in data:
            self._var_pressure.set(f"{data['pressure']:.3f} bar")
        if "firmware" in data:
            self._var_firmware.set(data["firmware"])
        if "valve_error" in data:
            self._set_status("Valve read failed: " + data["valve_error"])
        if "valve_position" in data:
            position = data["valve_position"]
            self._var_valve_pos.set(
                str(position) if position is not None else "moving…"
            )
        if "co2_error" in data:
            self._set_status("CO2 read failed: " + data["co2_error"])
        if "co2" in data:
            unit = data.get("co2_unit") or "ppm"
            self._var_co2.set(f"{data['co2']:.1f} {unit}")
        if self._co2_recorder is not None:
            count = self._co2_recorder.count
            since = self._co2_recorder.since
            if since is not None:
                if self._co2_recorder.mode == "raw":
                    self._var_log_state.set(
                        f"logging {self._co2_log_full} — {count} rows"
                    )
                else:
                    elapsed = int(time.time() - since)
                    self._var_log_state.set(
                        f"logging {self._co2_log_full} — {count} samples, "
                        f"{elapsed}/{int(self.co2_log_window)} s"
                    )
        if data.get("pump") != self._var_pump.get():
            self._var_pump.set(data["pump"])
            on = data["pump"] == "ON"
            self._pump_status_label.config(fg=PUMP_ON if on else PUMP_OFF)
            self._set_status(f"Pump turned {'ON' if on else 'OFF'}")

    # ------------------------------------------------------------- cleanup

    def close(self):
        self._stop.set()
        self._worker.join(timeout=2)
        if self._co2_recorder is not None:
            with self._lock:
                self._co2_recorder.emit()
            self._co2_recorder = None
        for device, name in (
            (self.pump, "pump"),
            (self.valve, "valve"),
            (self.mfc, "MFC"),
            (self.sensor, "pressure sensor"),
            (self.co2, "CO2 sensor"),
        ):
            if device is not None and hasattr(device, "close"):
                try:
                    device.close()
                except Exception as exc:
                    print(f"Failed to close {name}: {exc}")
        for window in self._enlarged_windows:
            try:
                window.close()
            except Exception:
                pass
        if self._profile_window is not None:
            try:
                self._profile_window.close()
            except Exception:
                pass
        self.root.destroy()