from __future__ import annotations

import argparse
import logging
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox
from typing import Optional

import serial.tools.list_ports

from rt95_core import (
    STATUS_POLL_SECONDS, RadioCore, format_channel_details, next_memory_channel,
)
from rt95_protocol import RT95Key
from rt95_server import add_api_arguments, start_api_server
from rt95_widgets import (
    ACCENT, BEZEL, CHASSIS, EDGE, FONT, LCD_THEMES, LED_OFF, LED_ON, MUTED,
    PANEL, TEXT, MemoryList, PanelButton, VfoScreen,
)


APP_TITLE = "RT-95 Control"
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


class RT95GUI(RadioCore, tk.Tk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        try:
            icon = tk.PhotoImage(file=Path(__file__).resolve().parent / "images" / "icon.png")
            self._window_icons = (icon.subsample(16), icon.subsample(32))
            self.iconphoto(True, *self._window_icons)
        except tk.TclError as exc:
            logging.getLogger("rt95").warning("Could not load application icon: %s", exc)
        self.geometry("1360x720")
        self.minsize(1340, 710)
        self.configure(bg=CHASSIS)

        self.lcd_theme = tk.StringVar(value=load_lcd_theme(THEME_FILE))
        self._init_core()

        self._configure_style()
        self._build_ui()
        self.refresh_ports()

        self.event_poll_after_id = self.after(50, self._process_ui_events)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _variable(self, value):
        return tk.StringVar(self, value=value)

    def _boolean_variable(self, value):
        return tk.BooleanVar(self, value=value)

    def _warn_no_port(self):
        messagebox.showwarning("No serial port", "Select the RT-95 programming cable's COM port.")

    def _report_connect_failure(self, message: str):
        messagebox.showerror("Connection failed", message)

    def show_api_status(self, text: str):
        self.api_text.set(text)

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
        self.api_text = tk.StringVar(self)
        self._label(
            header, textvariable=self.api_text, size=8, weight="bold", colour=MUTED
        ).pack(side=tk.RIGHT, padx=16)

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


def main(argv=None):
    parser = argparse.ArgumentParser(description="RT-95 remote control")
    parser.add_argument("--api", action="store_true",
                        help="allow remote control from the Android app")
    add_api_arguments(parser)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = RT95GUI()
    server = None
    if args.api:
        try:
            server = start_api_server(app, args.api_host, args.api_port)
            app.show_api_status(f"REMOTE API : {server.server_port}")
        except (OSError, ValueError) as exc:
            app.show_api_status("REMOTE API FAILED")
            messagebox.showerror("Remote API unavailable", str(exc))
    try:
        app.mainloop()
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
