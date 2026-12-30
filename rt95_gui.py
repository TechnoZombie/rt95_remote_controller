from __future__ import annotations

import logging
import queue
import threading
import time
import tkinter as tk
from bisect import bisect_left, bisect_right
from pathlib import Path
from tkinter import ttk, messagebox
from typing import Optional

import serial.tools.list_ports

from rt95_protocol import (
    MEMORY_BITMAP_ADDRESS, READ_BLOCK_SIZE, RT95ChannelDetails, RT95Key,
    RT95LiveState, RT95Protocol, RT95Settings, RT95Status, programmed_channels,
)
from rt95_widgets import (
    ACCENT, BEZEL, CHASSIS, EDGE, FONT, LCD_THEMES, LED_OFF, LED_ON, MUTED,
    PANEL, TEXT, MemoryList, PanelButton, VfoScreen,
)


APP_TITLE = "RT-95 Control"
STATUS_POLL_SECONDS = 2.0
THEME_FILE = Path.home() / ".rt95_lcd_theme"


def load_lcd_theme(path: Path) -> str:
    try:
        theme = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "Amber"
    return theme if theme in LCD_THEMES else "Amber"


def save_lcd_theme(path: Path, theme: str) -> None:
    try:
        path.write_text(theme, encoding="utf-8")
    except OSError as exc:
        logging.getLogger("rt95").warning("Could not save display theme: %s", exc)


def next_memory_channel(channels: tuple[int, ...], current: int, direction: int) -> int:
    """Choose the next programmed channel, wrapping at either end."""
    if not channels or direction not in (-1, 1):
        raise ValueError("A direction and at least one programmed channel are required")
    if direction == 1:
        return channels[bisect_right(channels, current) % len(channels)]
    return channels[(bisect_left(channels, current) - 1) % len(channels)]


def format_frequency(hz: Optional[int]) -> str:
    if hz is None:
        return "Unavailable"
    return f"{hz // 1_000_000}.{hz % 1_000_000:06d} MHz"


def format_channel_details(details: RT95ChannelDetails) -> str:
    tx = " (TX disabled)" if details.tx_disabled else ""
    return (
        f"Frequency: {format_frequency(details.frequency_hz)}   |   {details.bandwidth}"
        f"   |   TX power setting: {details.power}{tx}\n"
        f"Shift: {details.duplex}   |   Offset / split: {format_frequency(details.offset_hz)}\n"
        f"RX tone: {details.rx_tone}   |   TX tone: {details.tx_tone}"
    )


class RT95GUI(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry("1360x720")
        self.minsize(1340, 710)
        self.configure(bg=CHASSIS)

        self.radio: Optional[RT95Protocol] = None
        self.connected = False

        self.ui_events: queue.Queue = queue.Queue()
        self.command_queue: queue.Queue = queue.Queue()
        self.worker_thread: Optional[threading.Thread] = None
        self.worker_running = threading.Event()

        self.status_poll_after_id = None
        self.event_poll_after_id = None
        self.status_request_pending = False
        self.channel_names: dict[int, str] = {}
        self.memory_channels: tuple[int, ...] = ()
        self.memory_step_pending = False
        self.monitor_pending = False
        self.live_state: Optional[RT95LiveState] = None
        self.channel_details: dict[str, RT95ChannelDetails] = {}

        self.lcd_theme = tk.StringVar(value=load_lcd_theme(THEME_FILE))
        self.dual_watch = tk.BooleanVar(value=True)
        self.connection_text = tk.StringVar(value="Disconnected")
        self.port_text = tk.StringVar()
        self.vfo_text = tk.StringVar(value="—")
        self.channel_a_text = tk.StringVar(value="—")
        self.channel_b_text = tk.StringVar(value="—")
        self.memory_scan_text = tk.StringVar(value="Memory names: not loaded")
        self.identity_text = tk.StringVar(value="Radio identification: —")
        self.settings_text = tk.StringVar(value="Volume / squelch / dual watch: —")
        self.detail_a_text = tk.StringVar(value="Waiting for radio data...")
        self.detail_b_text = tk.StringVar(value="Waiting for radio data...")
        self.cos_a_text = tk.StringVar(value="—")
        self.cos_b_text = tk.StringVar(value="—")
        self.last_command_text = tk.StringVar(value="No commands sent")
        self.last_result_text = tk.StringVar(value="No status received yet")
        self.activity_text = tk.StringVar(value="Select the programming cable's COM port.")

        self._configure_style()
        self._build_ui()
        self.refresh_ports()

        self.event_poll_after_id = self.after(50, self._process_ui_events)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "Radio.Vertical.TScrollbar", background=EDGE, troughcolor=BEZEL,
            arrowcolor=ACCENT, bordercolor=PANEL, lightcolor=EDGE, darkcolor=EDGE,
        )
        style.configure(
            "Radio.TCombobox", fieldbackground=BEZEL, background=PANEL, foreground=TEXT,
            arrowcolor=ACCENT, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE,
            padding=6,
        )
        style.map(
            "Radio.TCombobox",
            fieldbackground=[("disabled", PANEL), ("readonly", BEZEL)],
            foreground=[("disabled", MUTED), ("readonly", TEXT)],
            selectbackground=[("readonly", BEZEL)],
            selectforeground=[("readonly", TEXT)],
        )
        for option, value in (("background", BEZEL), ("foreground", TEXT),
                              ("selectBackground", ACCENT), ("selectForeground", BEZEL)):
            self.option_add(f"*TCombobox*Listbox.{option}", value)

    @staticmethod
    def _label(parent, *, size=10, weight="normal", colour=TEXT, **options):
        return tk.Label(
            parent, bg=parent["bg"], fg=colour, font=(FONT, size, weight), **options
        )

    @staticmethod
    def _panel(parent, colour=PANEL, **options):
        return tk.Frame(
            parent, bg=colour, highlightthickness=1, highlightbackground=EDGE, **options
        )

    def _build_ui(self):
        root = tk.Frame(self, bg=CHASSIS, padx=16, pady=12)
        root.pack(fill=tk.BOTH, expand=True)

        self._build_header(root)

        body = tk.Frame(root, bg=CHASSIS)
        body.pack(fill=tk.BOTH, expand=True, pady=10)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self._build_faceplate(body)
        self.memory_list = MemoryList(body, self.select_memory)
        self.memory_list.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        self._build_microphone(body)

        activity = self._panel(root, padx=12, pady=6)
        activity.pack(fill=tk.X)
        summary = tk.Frame(activity, bg=PANEL)
        summary.pack(fill=tk.X)
        self._label(summary, textvariable=self.last_command_text, weight="bold").pack(
            side=tk.LEFT
        )
        self._label(summary, textvariable=self.last_result_text, colour=MUTED).pack(
            side=tk.RIGHT
        )
        self._label(
            activity, textvariable=self.activity_text, colour=MUTED, anchor=tk.W,
            justify=tk.LEFT, wraplength=980,
        ).pack(fill=tk.X)

        self._bind_display()

    def _build_header(self, root):
        header = tk.Frame(root, bg=CHASSIS)
        header.pack(fill=tk.X)

        brand = tk.Frame(header, bg=CHASSIS)
        brand.pack(side=tk.LEFT)
        self._label(brand, text="RETEVIS", size=18, weight="bold").pack(side=tk.LEFT)
        self._label(
            brand, text=" RT-95", size=18, weight="bold", colour=ACCENT
        ).pack(side=tk.LEFT)
        self._label(
            brand, text="DUAL BAND  •  REMOTE CONTROL", size=8, weight="bold", colour=MUTED
        ).pack(side=tk.LEFT, padx=14, pady=(8, 0))

        status = tk.Frame(header, bg=CHASSIS)
        status.pack(side=tk.RIGHT)
        self.connection_led = tk.Canvas(
            status, width=14, height=14, bg=CHASSIS, highlightthickness=0
        )
        self.connection_led.pack(side=tk.LEFT, padx=(0, 8))
        self._label(status, textvariable=self.connection_text, weight="bold").pack(
            side=tk.LEFT
        )

        connection = self._panel(root, padx=12, pady=8)
        connection.pack(fill=tk.X, pady=(10, 0))
        self._label(
            connection, text="SERIAL PORT", size=8, weight="bold", colour=MUTED
        ).pack(side=tk.LEFT, padx=(0, 10))
        self.port_combo = ttk.Combobox(
            connection, textvariable=self.port_text, state="readonly", width=48,
            style="Radio.TCombobox",
        )
        self.port_combo.pack(side=tk.LEFT)
        PanelButton(
            connection, "REFRESH", self.refresh_ports, width=90, height=36
        ).pack(side=tk.LEFT, padx=8)
        self.disconnect_button = PanelButton(
            connection, "DISCONNECT", self.disconnect_radio, width=120, height=36,
            state=tk.DISABLED,
        )
        self.disconnect_button.pack(side=tk.RIGHT)
        self.connect_button = PanelButton(
            connection, "CONNECT", self.connect_radio, width=120, height=36,
            fill="#c96f00", foreground="#ffffff",
        )
        self.connect_button.pack(side=tk.RIGHT, padx=8)

    def _build_faceplate(self, body):
        faceplate = self._panel(body, padx=14, pady=14)
        faceplate.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        bezel = tk.Frame(faceplate, bg=BEZEL, padx=10, pady=10)
        bezel.pack(fill=tk.BOTH, expand=True)
        bezel.columnconfigure((0, 2), weight=1, uniform="vfo")
        bezel.rowconfigure(0, weight=1)
        self.screens = {"A": VfoScreen(bezel, "A"), "B": VfoScreen(bezel, "B")}
        self.screens["A"].grid(row=0, column=0, sticky="nsew")
        self.screen_divider = tk.Frame(bezel, bg=BEZEL, width=3)
        self.screen_divider.grid(row=0, column=1, sticky="ns")
        self.screens["B"].grid(row=0, column=2, sticky="nsew")

        self.lcd_footer = tk.Frame(bezel, padx=12, pady=6)
        self.lcd_footer.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(3, 0))
        for variable in (self.settings_text, self.identity_text):
            tk.Label(
                self.lcd_footer, textvariable=variable,
                font=(FONT, 9, "bold"), anchor=tk.W, justify=tk.LEFT, wraplength=610,
            ).pack(fill=tk.X)

        controls = tk.Frame(faceplate, bg=PANEL)
        controls.pack(fill=tk.X, pady=(14, 0))
        controls.columnconfigure((0, 1, 2), weight=1, uniform="control")

        self.memory_down_button = PanelButton(
            controls, "▼  MEM.DOWN", lambda: self.step_memory(-1), height=46,
            state=tk.DISABLED,
        )
        self.memory_up_button = PanelButton(
            controls, "▲  MEM.UP", lambda: self.step_memory(1), height=46,
            state=tk.DISABLED,
        )
        status_button = PanelButton(controls, "STATUS", self.request_status, height=46)
        for column, button in enumerate(
            (self.memory_down_button, self.memory_up_button, status_button)
        ):
            button.grid(row=0, column=column, sticky="ew", padx=4)

        info = tk.Frame(faceplate, bg=PANEL)
        info.pack(fill=tk.X, padx=4, pady=(8, 0))
        self._label(
            info, textvariable=self.memory_scan_text, size=9, colour=MUTED
        ).pack(side=tk.LEFT)
        for theme in reversed(LCD_THEMES):
            tk.Radiobutton(
                info, text=theme.upper(), value=theme, variable=self.lcd_theme,
                command=lambda: save_lcd_theme(THEME_FILE, self.lcd_theme.get()),
                indicatoron=False, width=7, font=(FONT, 8, "bold"), bg="#31363e",
                fg=TEXT, selectcolor="#c96f00", activebackground=EDGE,
                activeforeground=TEXT, relief=tk.FLAT, offrelief=tk.FLAT,
                borderwidth=0, pady=3, highlightthickness=1,
                highlightbackground=PANEL, highlightcolor=ACCENT,
            ).pack(side=tk.RIGHT, padx=1)
        self._label(
            info, text="DISPLAY", size=8, weight="bold", colour=MUTED
        ).pack(side=tk.RIGHT, padx=(0, 8))

    def _build_microphone(self, body):
        microphone = self._panel(body, padx=14, pady=14)
        microphone.grid(row=0, column=2, sticky="ns")
        self._label(
            microphone, text="DTMF MICROPHONE", size=9, weight="bold", colour=MUTED
        ).pack()
        grille = tk.Canvas(
            microphone, width=200, height=44, bg=PANEL, highlightthickness=0
        )
        grille.pack(pady=(8, 12))
        for y in range(6, 44, 10):
            grille.create_line(30, y, 170, y, fill=BEZEL, width=4, capstyle=tk.ROUND)

        keypad = tk.Frame(microphone, bg=PANEL)
        keypad.pack()

        # Keep references so connection state can enable/disable every key.
        self.key_buttons = []
        for row_index, row in enumerate(("123", "456", "789", "*0#")):
            for col_index, key in enumerate(row):
                button = PanelButton(
                    keypad, key, lambda value=key: self.send_key(value), width=58,
                    height=50, font_size=14, state=tk.DISABLED,
                )
                button.grid(row=row_index, column=col_index, padx=3, pady=4)
                self.key_buttons.append(button)

        programmable = []
        for row_index, (label, key) in enumerate((
            ("PA", RT95Key.A_PA), ("PB", RT95Key.PB),
            ("PC", RT95Key.PC), ("PD", RT95Key.PD),
        )):
            button = PanelButton(
                keypad, label, lambda value=key: self.send_key(value), width=58,
                height=50, fill="#4a3514", foreground=ACCENT, state=tk.DISABLED,
            )
            button.grid(row=row_index, column=3, padx=(12, 3), pady=4)
            programmable.append(button)
        self.a_pa_button, self.pb_button, self.pc_button, self.pd_button = programmable

        self.ab_button = PanelButton(
            keypad, "A/B", self.toggle_vfo, height=42, state=tk.DISABLED
        )
        self.ab_button.grid(row=4, column=0, columnspan=3, sticky="ew", padx=3, pady=(8, 0))
        self.special_buttons = programmable + [self.ab_button]

    def _bind_display(self):
        """Mirror the state variables onto the LCD and connection LED."""
        def watch(variable, update):
            variable.trace_add("write", lambda *_: update())
            update()

        def show_vfo():
            for side, screen in self.screens.items():
                screen.show(selected=self.vfo_text.get() == side)

        watch(self.vfo_text, show_vfo)
        for variable in (self.vfo_text, self.dual_watch):
            watch(variable, self._layout_screens)
        for side, channel, cos, detail in (
            ("A", self.channel_a_text, self.cos_a_text, self.detail_a_text),
            ("B", self.channel_b_text, self.cos_b_text, self.detail_b_text),
        ):
            screen = self.screens[side]
            watch(channel, lambda s=screen, v=channel: s.show(channel=v.get()))
            watch(cos, lambda s=screen, v=cos: s.show(cos=v.get()))
            watch(detail, lambda s=side, v=detail: self._show_details(s, v.get()))
        watch(self.connection_text, self._show_connection)
        watch(self.lcd_theme, self._show_connection)
        for variable in (self.vfo_text, self.channel_a_text, self.channel_b_text):
            watch(variable, self._highlight_memory)

    def _layout_screens(self):
        """Like the radio, show only the selected VFO when dual watch is off."""
        selected = self.vfo_text.get()
        single = not self.dual_watch.get()
        if single and selected == "Unavailable":
            return  # A missed status reply should not make the display jump.
        if single and selected in self.screens:
            for side, screen in self.screens.items():
                if side != selected:
                    screen.grid_remove()
            self.screen_divider.grid_remove()
            self.screens[selected].grid(row=0, column=0, columnspan=3, sticky="nsew")
        else:
            self.screens["A"].grid(row=0, column=0, columnspan=1, sticky="nsew")
            self.screen_divider.grid()
            self.screens["B"].grid(row=0, column=2, columnspan=1, sticky="nsew")

    def _show_details(self, side: str, text: str):
        details = self.channel_details.get(side)
        # Any other text is a progress or error message, so old readings are hidden.
        if details is not None and text != format_channel_details(details):
            details = None
        self.screens[side].show(details=details, message=text)

    def _show_connection(self):
        online = self.connection_text.get().startswith("Connected")
        self.connection_led.delete("all")
        self.connection_led.create_oval(
            2, 2, 12, 12, fill=LED_ON if online else LED_OFF, width=0
        )
        lit, dimmed = LCD_THEMES[self.lcd_theme.get()]
        palette = lit if online else dimmed
        background, ink, _ = palette
        self.lcd_footer.configure(bg=background)
        for label in self.lcd_footer.winfo_children():
            label.configure(bg=background, fg=ink)
        for screen in self.screens.values():
            screen.show(palette=palette)

    def refresh_ports(self):
        ports = sorted(
            serial.tools.list_ports.comports(),
            key=lambda item: item.device
        )
        values = [f"{port.device} — {port.description}" for port in ports]
        self.port_combo["values"] = values

        if values:
            current = self.port_text.get()
            matching = next((value for value in values if value.startswith(current + " —")), None)
            self.port_text.set(matching or values[0])
            self.activity_text.set(f"Found {len(values)} serial port(s).")
        else:
            self.port_text.set("")
            self.activity_text.set("No serial ports detected. Check the programming cable.")

    def _selected_port(self) -> Optional[str]:
        value = self.port_text.get().strip()
        if not value:
            return None
        return value.split(" — ", 1)[0].strip()

    def connect_radio(self):
        port = self._selected_port()
        if not port:
            messagebox.showwarning("No serial port", "Select the RT-95 programming cable's COM port.")
            return

        self.connect_button.configure(state=tk.DISABLED)
        self.activity_text.set(f"Connecting to {port}...")
        threading.Thread(
            target=self._connect_worker, args=(port,), daemon=True
        ).start()

    def _connect_worker(self, port: str):
        radio = RT95Protocol(
            port=port,
            baudrate=9600,
            min_tx_interval=0.1,
            raw_log_path="rt95_raw_serial.log",
        )
        radio.on_status = lambda status: self.ui_events.put(("status", status))
        radio.on_error = lambda error: self.ui_events.put(("error", str(error)))
        radio.on_frame = lambda kind, frame: self.ui_events.put(("frame", kind, frame))

        try:
            radio.connect()
            self.ui_events.put(("connected", radio))
        except Exception as exc:
            try:
                radio.disconnect()
            except Exception:
                pass
            self.ui_events.put(("connect_failed", str(exc)))

    def _handle_connected(self, radio: RT95Protocol):
        self.radio = radio
        self.connected = True
        self.command_queue = queue.Queue()
        self.worker_running = threading.Event()
        self.worker_running.set()
        self.channel_names.clear()
        self.memory_channels = ()
        self.memory_step_pending = False
        self.monitor_pending = False
        self._update_memory_buttons()
        self.live_state = None
        self.memory_scan_text.set("Memory names: loading...")
        self.identity_text.set("Radio identification: loading...")
        self.settings_text.set("Volume / squelch / dual watch: loading...")
        self.detail_a_text.set("Waiting for radio data...")
        self.detail_b_text.set("Waiting for radio data...")

        self.connection_text.set(f"Connected — {radio.port} @ 9600 8N1")
        self.connect_button.configure(state=tk.DISABLED)
        self.disconnect_button.configure(state=tk.NORMAL)
        self.port_combo.configure(state=tk.DISABLED)
        self._set_keypad_state(tk.NORMAL)
        self.activity_text.set("Connected. Requesting initial radio status...")

        self.worker_thread = threading.Thread(
            target=self._command_worker,
            args=(radio, self.command_queue, self.worker_running),
            name="RT95-GUI-TX", daemon=True,
        )
        self.worker_thread.start()

        self._enqueue_status_request()
        self.command_queue.put(("identify", None))
        self.command_queue.put(("scan_bitmap", (0, b"")))
        self._schedule_status_poll()

    def _command_worker(self, radio=None, command_queue=None, running=None):
        radio = radio if radio is not None else self.radio
        command_queue = command_queue if command_queue is not None else self.command_queue
        running = running if running is not None else self.worker_running
        while running.is_set():
            try:
                task = command_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if task is None:
                command_queue.task_done()
                break

            kind, value = task
            try:
                if radio is None or not radio.connected:
                    raise ConnectionError("Radio is disconnected")

                if kind == "key":
                    radio.send_key(value)
                    label = self._key_label(value)
                    self.ui_events.put(("command_sent", f"Key {label} transmitted"))
                elif kind == "status":
                    try:
                        status = radio.request_status(timeout=2.0)
                        self.ui_events.put(("status_request_complete", status))
                    except Exception as exc:
                        self.ui_events.put(("status_error", radio, str(exc)))
                        self.ui_events.put(("command_error", str(exc)))
                    try:
                        live_state = radio.request_live_state(timeout=0.8)
                        self.ui_events.put(("live_state", live_state, radio))
                    except Exception as exc:
                        self.ui_events.put(("live_state_error", str(exc), radio))
                elif kind == "identify":
                    identity = radio.request_identity()
                    self.ui_events.put(("identity", radio, identity))
                elif kind == "monitor":
                    stage, snapshot = value
                    if stage in ("A", "B"):
                        channel = snapshot.channel_a if stage == "A" else snapshot.channel_b
                        details = radio.read_channel_details(stage, channel)
                        latest = radio.request_live_state(timeout=0.8)
                        self.ui_events.put(("live_state", latest, radio))
                        latest_channel = latest.channel_a if stage == "A" else latest.channel_b
                        if latest_channel == channel:
                            if channel is not None and details.name is not None:
                                self.ui_events.put(("channel_name", radio, channel, details.name))
                            self.ui_events.put(("channel_details", radio, stage, channel, details))
                    else:
                        self.ui_events.put(("radio_settings", radio, radio.read_settings()))
                elif kind == "toggle_vfo":
                    radio.toggle_vfo()
                    self.ui_events.put((
                        "command_sent",
                        "A/B toggle transmitted; waiting for status confirmation"
                    ))
                    # Give the radio time to process the toggle before querying it.
                    time.sleep(0.35)
                    # Query after the toggle; status is authoritative.
                    status = radio.request_status(timeout=2.0)
                    self.ui_events.put(("status_request_complete", status))
                elif kind == "scan_bitmap":
                    index, bitmap = value
                    bitmap += radio.read_block(MEMORY_BITMAP_ADDRESS + index * READ_BLOCK_SIZE)
                    if running.is_set():
                        if index == 0:
                            command_queue.put(("scan_bitmap", (1, bitmap)))
                        else:
                            channels = programmed_channels(bitmap)
                            self.ui_events.put(("programmed_channels", radio, tuple(channels)))
                            self.ui_events.put(("scan_progress", radio, 0, len(channels)))
                            if channels:
                                command_queue.put(("scan_name", (channels, 0)))
                elif kind == "scan_name":
                    channels, index = value
                    channel = channels[index]
                    name = radio.read_channel_name(channel)
                    if running.is_set():
                        self.ui_events.put(("channel_name", radio, channel, name))
                        self.ui_events.put(("scan_progress", radio, index + 1, len(channels)))
                        if index + 1 < len(channels):
                            command_queue.put(("scan_name", (channels, index + 1)))
                elif kind in ("memory_step", "memory_select"):
                    status = radio.request_status(timeout=2.0)
                    if status.selected_vfo not in ("A", "B"):
                        raise RuntimeError("Radio did not report a valid selected VFO")
                    live = radio.request_live_state(timeout=0.8)
                    current = live.channel_a if status.selected_vfo == "A" else live.channel_b
                    if current is None:
                        raise RuntimeError(f"VFO {status.selected_vfo} is not in memory mode")
                    if kind == "memory_select":
                        target = value
                    else:
                        target = next_memory_channel(value[0], current, value[1])
                    for digit in f"{target:03d}":
                        if not running.is_set():
                            raise ConnectionError("Disconnected during channel entry")
                        radio.send_key(digit)
                    time.sleep(0.35)
                    if not running.is_set():
                        raise ConnectionError("Disconnected before channel confirmation")
                    confirmed_status = radio.request_status(timeout=2.0)
                    confirmed_live = radio.request_live_state(timeout=0.8)
                    self.ui_events.put(("status_request_complete", confirmed_status))
                    self.ui_events.put(("live_state", confirmed_live, radio))
                    confirmed_channel = (
                        confirmed_live.channel_a if status.selected_vfo == "A"
                        else confirmed_live.channel_b
                    )
                    if confirmed_status.selected_vfo != status.selected_vfo or confirmed_channel != target:
                        raise RuntimeError(f"Radio did not confirm channel {target:03d}")
                    self.ui_events.put(("memory_step_done", radio, target))
            except Exception as exc:
                if kind in ("scan_bitmap", "scan_name"):
                    self.ui_events.put(("scan_error", radio, str(exc)))
                elif kind in ("memory_step", "memory_select"):
                    self.ui_events.put(("memory_step_error", radio, str(exc)))
                elif kind == "identify":
                    self.ui_events.put(("identity_error", radio, str(exc)))
                elif kind == "monitor":
                    stage, snapshot = value
                    self.ui_events.put(("monitor_error", radio, stage, snapshot, str(exc)))
                else:
                    self.ui_events.put(("command_error", str(exc)))
            finally:
                if kind == "status":
                    self.ui_events.put(("status_pending", False))
                elif kind == "monitor" and running.is_set():
                    stage, snapshot = value
                    if stage == "A":
                        command_queue.put(("monitor", ("B", snapshot)))
                    elif stage == "B":
                        command_queue.put(("monitor", ("settings", snapshot)))
                    else:
                        self.ui_events.put(("monitor_done", radio))
                command_queue.task_done()

    @staticmethod
    def _key_label(key):
        if isinstance(key, RT95Key):
            if key == RT95Key.STAR:
                return "*"
            if key == RT95Key.HASH:
                return "#"
            if key == RT95Key.A_PA:
                return "A/PA"
            if key == RT95Key.PB:
                return "B/PB"
            if key == RT95Key.PC:
                return "C/PC"
            if key == RT95Key.PD:
                return "D/PD"
            if key == RT95Key.A_B:
                return "A/B"
            return chr(key.value)
        return str(key)

    def _enqueue_status_request(self):
        if not self.connected or self.status_request_pending:
            return
        self.status_request_pending = True
        self.command_queue.put(("status", None))

    def _schedule_monitor(self, state: RT95LiveState):
        if self.connected and not self.monitor_pending:
            self.monitor_pending = True
            self.command_queue.put(("monitor", ("A", state)))

    def request_status(self):
        if not self.connected:
            return
        self._enqueue_status_request()

    def _schedule_status_poll(self):
        if self.connected:
            self.status_poll_after_id = self.after(
                int(STATUS_POLL_SECONDS * 1000), self._periodic_status_poll
            )

    def _periodic_status_poll(self):
        self._enqueue_status_request()
        self._schedule_status_poll()

    def send_key(self, key):
        if not self.connected:
            return
        self.command_queue.put(("key", key))
        self.last_command_text.set(f"Queued: key {self._key_label(key)}")
        self.activity_text.set("Key command queued for transmission.")

    def toggle_vfo(self):
        if not self.connected:
            return
        self.command_queue.put(("toggle_vfo", None))
        self.last_command_text.set("Queued: A/B toggle")
        self.activity_text.set("A/B toggle queued. The selected VFO will update only after status confirmation.")

    def step_memory(self, direction):
        if not self.connected or self.memory_step_pending or len(self.memory_channels) < 2:
            return
        self.memory_step_pending = True
        self._update_memory_buttons()
        self.command_queue.put(("memory_step", (self.memory_channels, direction)))
        self.activity_text.set("Changing channel; waiting for radio confirmation...")

    def select_memory(self, channel):
        if not self.connected or self.memory_step_pending or channel not in self.memory_channels:
            return
        self.memory_step_pending = True
        self._update_memory_buttons()
        self.command_queue.put(("memory_select", channel))
        self.activity_text.set(f"Selecting channel {channel:03d}; waiting for radio confirmation...")

    def _update_memory_buttons(self):
        ready = self.connected and not self.memory_step_pending
        state = tk.NORMAL if ready and len(self.memory_channels) > 1 else tk.DISABLED
        self.memory_down_button.configure(state=state)
        self.memory_up_button.configure(state=state)
        self.memory_list.set_enabled(ready)

    def _highlight_memory(self):
        current = None
        if self.live_state is not None:
            current = {
                "A": self.live_state.channel_a, "B": self.live_state.channel_b,
            }.get(self.vfo_text.get())
        self.memory_list.set_active(current)

    def _set_keypad_state(self, state):
        for button in self.key_buttons + self.special_buttons:
            button.configure(state=state)

    def disconnect_radio(self):
        if not self.connected:
            return

        self.connected = False
        self.worker_running.clear()
        self.status_request_pending = False
        self.memory_step_pending = False
        self.monitor_pending = False
        self._update_memory_buttons()

        if self.status_poll_after_id is not None:
            self.after_cancel(self.status_poll_after_id)
            self.status_poll_after_id = None

        # A sentinel wakes the worker if it is waiting for work.
        self.command_queue.put(None)

        radio = self.radio
        self.radio = None

        threading.Thread(
            target=self._disconnect_worker, args=(radio,), daemon=True
        ).start()

        self.connection_text.set("Disconnecting...")
        self.disconnect_button.configure(state=tk.DISABLED)
        self._set_keypad_state(tk.DISABLED)

    def _disconnect_worker(self, radio):
        if radio is not None:
            radio.disconnect()
        self.ui_events.put(("disconnected", None))

    def _handle_disconnected(self):
        self.connection_text.set("Disconnected")
        self.connect_button.configure(state=tk.NORMAL)
        self.disconnect_button.configure(state=tk.DISABLED)
        self.port_combo.configure(state="readonly")
        self.vfo_text.set("—")
        self.channel_a_text.set("—")
        self.channel_b_text.set("—")
        self.channel_names.clear()
        self.memory_channels = ()
        self.memory_step_pending = False
        self.live_state = None
        self.dual_watch.set(True)
        self.memory_list.set_channels((), {})
        self.memory_scan_text.set("Memory names: not loaded")
        self.identity_text.set("Radio identification: —")
        self.settings_text.set("Volume / squelch / dual watch: —")
        self.detail_a_text.set("Waiting for radio data...")
        self.detail_b_text.set("Waiting for radio data...")
        self.cos_a_text.set("—")
        self.cos_b_text.set("—")
        self.last_result_text.set("No status received")
        self.activity_text.set("Disconnected.")

    def _process_ui_events(self):
        try:
            while True:
                event = self.ui_events.get_nowait()
                kind = event[0]

                if kind == "connected":
                    self._handle_connected(event[1])

                elif kind == "connect_failed":
                    self.connect_button.configure(state=tk.NORMAL)
                    self.connection_text.set("Disconnected")
                    self.activity_text.set(f"Connection failed: {event[1]}")
                    messagebox.showerror("Connection failed", event[1])

                elif kind == "disconnected":
                    self._handle_disconnected()

                elif kind == "status":
                    self._display_status(event[1])

                elif kind == "status_request_complete":
                    # The on_status callback normally already updated the UI.
                    self._display_status(event[1])

                elif kind == "status_error" and self.radio is event[1]:
                    self.vfo_text.set("Unavailable")
                    self.cos_a_text.set("Unavailable")
                    self.cos_b_text.set("Unavailable")

                elif kind == "live_state":
                    if self.connected and self.radio is event[2]:
                        previous = self.live_state
                        if previous is None or previous.channel_a != event[1].channel_a:
                            self.detail_a_text.set("Updating...")
                        if previous is None or previous.channel_b != event[1].channel_b:
                            self.detail_b_text.set("Updating...")
                        self._display_live_state(event[1])
                        self._schedule_monitor(event[1])

                elif kind == "live_state_error":
                    if self.connected and self.radio is event[2]:
                        self.live_state = None
                        self.channel_a_text.set("Unavailable")
                        self.channel_b_text.set("Unavailable")
                        self.detail_a_text.set("Unavailable")
                        self.detail_b_text.set("Unavailable")
                        self.activity_text.set(f"Channel read failed: {event[1]}")

                elif kind == "identity" and self.radio is event[1]:
                    identity = event[2]
                    firmware = identity.firmware or "unknown"
                    self.identity_text.set(f"Radio: {identity.model}   |   Firmware: {firmware}")

                elif kind == "identity_error" and self.radio is event[1]:
                    self.identity_text.set(f"Radio identification unavailable: {event[2]}")

                elif kind == "channel_details" and self.radio is event[1]:
                    slot, channel, details = event[2:]
                    if self.live_state is not None:
                        current = self.live_state.channel_a if slot == "A" else self.live_state.channel_b
                        if current == channel:
                            variable = self.detail_a_text if slot == "A" else self.detail_b_text
                            self.channel_details[slot] = details
                            variable.set(format_channel_details(details))

                elif kind == "radio_settings" and self.radio is event[1]:
                    settings: RT95Settings = event[2]
                    self.dual_watch.set(settings.dual_watch)
                    watch = "On" if settings.dual_watch else "Off"
                    self.settings_text.set(
                        f"Volume: {settings.volume}/36   |   Squelch A/B: "
                        f"{settings.squelch_a}/{settings.squelch_b}   |   Dual watch: {watch}"
                    )

                elif kind == "monitor_error" and self.radio is event[1]:
                    stage, snapshot, error = event[2:]
                    if stage == "settings":
                        self.settings_text.set(f"Radio settings unavailable: {error}")
                    elif self.live_state is not None:
                        current = self.live_state.channel_a if stage == "A" else self.live_state.channel_b
                        expected = snapshot.channel_a if stage == "A" else snapshot.channel_b
                        if current == expected:
                            variable = self.detail_a_text if stage == "A" else self.detail_b_text
                            variable.set(f"Settings unavailable: {error}")
                            if expected is not None:
                                self.channel_names.pop(expected, None)
                                self._display_live_state(self.live_state)

                elif kind == "monitor_done" and self.radio is event[1]:
                    self.monitor_pending = False

                elif kind == "channel_name" and self.radio is event[1]:
                    self.channel_names[event[2]] = event[3]
                    self.memory_list.set_name(event[2], event[3])
                    if self.live_state is not None:
                        self._display_live_state(self.live_state)

                elif kind == "programmed_channels" and self.radio is event[1]:
                    self.memory_channels = event[2]
                    self.memory_list.set_channels(event[2], self.channel_names)
                    self._update_memory_buttons()

                elif kind == "scan_progress" and self.radio is event[1]:
                    done, total = event[2:]
                    if done == total:
                        self.memory_scan_text.set(f"Memory names: loaded {total} channel(s)")
                    else:
                        self.memory_scan_text.set(f"Memory names: loading {done}/{total}")

                elif kind == "scan_error" and self.radio is event[1]:
                    self.memory_scan_text.set(f"Memory names: load failed ({event[2]})")

                elif kind == "memory_step_done" and self.radio is event[1]:
                    self.memory_step_pending = False
                    self._update_memory_buttons()
                    self.last_command_text.set(f"Channel {event[2]:03d} selected")
                    self.activity_text.set("Channel change confirmed by the radio.")

                elif kind == "memory_step_error" and self.radio is event[1]:
                    self.memory_step_pending = False
                    self._update_memory_buttons()
                    self.last_command_text.set("Channel change not confirmed")
                    self.activity_text.set(f"Channel change failed: {event[2]}. Check the radio.")

                elif kind == "status_pending":
                    self.status_request_pending = event[1]

                elif kind == "command_sent":
                    self.last_command_text.set(event[1])
                    self.activity_text.set("Command transmitted. This does not by itself confirm radio execution.")

                elif kind == "command_error":
                    self.activity_text.set(f"Command error: {event[1]}")

                elif kind == "error":
                    self.activity_text.set(f"Serial receive error: {event[1]}")

                elif kind == "frame":
                    # Frame details are available for diagnostics; avoid flooding the UI.
                    pass

        except queue.Empty:
            pass

        self.event_poll_after_id = self.after(50, self._process_ui_events)

    def _display_status(self, status: RT95Status):
        self.vfo_text.set(status.selected_vfo)
        self.cos_a_text.set("ACTIVE" if status.is_receiving_a else "0")
        self.cos_b_text.set("ACTIVE" if status.is_receiving_b else "0")
        self.last_result_text.set(
            f"Confirmed status received — VFO {status.selected_vfo}"
        )
        self.activity_text.set("Radio status updated from a valid status frame.")

    def _display_live_state(self, state: RT95LiveState):
        self.live_state = state

        def display(channel):
            if channel is None:
                return "VFO"
            name = self.channel_names.get(channel)
            return f"{channel:03d} - {name}" if name else f"{channel:03d}"

        self.channel_a_text.set(display(state.channel_a))
        self.channel_b_text.set(display(state.channel_b))

    def _on_close(self):
        if self.status_poll_after_id is not None:
            self.after_cancel(self.status_poll_after_id)

        self.connected = False
        self.worker_running.clear()

        radio = self.radio
        self.radio = None

        if radio is not None:
            threading.Thread(target=radio.disconnect, daemon=True).start()

        self.destroy()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = RT95GUI()
    app.mainloop()


if __name__ == "__main__":
    main()
