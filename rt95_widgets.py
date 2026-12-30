"""Canvas widgets that give the GUI the look of a mobile ham radio."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from rt95_protocol import RT95ChannelDetails


CHASSIS = "#141619"
PANEL = "#202328"
BEZEL = "#07080a"
EDGE = "#3b414a"
TEXT = "#e8eaed"
MUTED = "#8d959f"
ACCENT = "#ff9f1c"
LED_ON = "#3ddc84"
LED_OFF = "#e5484d"

# background, ink, unlit segments
LCD_LIT = ("#f5a83a", "#1d1304", "#e79c33")
LCD_DARK = ("#4b3d26", "#1f190d", "#453822")

FONT = "Segoe UI"

# Segments: top, upper right, lower right, bottom, lower left, upper left, middle
SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abfgcd", "-": "g",
}


def rounded_rect(canvas: tk.Canvas, x1, y1, x2, y2, radius, **options):
    r = radius
    points = (
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    )
    return canvas.create_polygon(points, smooth=True, **options)


def draw_digits(canvas: tk.Canvas, text: str, x, y, width, height, ink, ghost) -> float:
    """Draw seven-segment digits and return the x position after the last one."""
    thick = max(2, height // 9)
    half = height / 2
    for char in text:
        if char == ".":
            canvas.create_rectangle(
                x, y + height - thick, x + thick, y + height, fill=ink, width=0
            )
            x += thick * 2.4
            continue
        bars = {
            "a": (x + 1, y, x + width - 1, y + thick),
            "b": (x + width - thick, y + 1, x + width, y + half - 1),
            "c": (x + width - thick, y + half + 1, x + width, y + height - 1),
            "d": (x + 1, y + height - thick, x + width - 1, y + height),
            "e": (x, y + half + 1, x + thick, y + height - 1),
            "f": (x, y + 1, x + thick, y + half - 1),
            "g": (x + 1, y + half - thick / 2, x + width - 1, y + half + thick / 2),
        }
        for segment, box in bars.items():
            fill = ink if segment in SEGMENTS.get(char, "") else ghost
            canvas.create_rectangle(*box, fill=fill, width=0)
        x += width + thick
    return x


class PanelButton(tk.Canvas):
    """Rounded front-panel key that accepts ``configure(state=...)``."""

    def __init__(self, parent, text: str, command: Callable[[], None], *, width=72,
                 height=40, fill="#31363e", foreground=TEXT, font_size=10,
                 state=tk.NORMAL):
        super().__init__(
            parent, width=width, height=height, bg=parent["bg"],
            highlightthickness=0, takefocus=1,
        )
        self._label = text
        self._command = command
        self._face = fill
        self._ink = foreground
        self._font = (FONT, font_size, "bold")
        self._enabled = state != tk.DISABLED
        self._hover = self._pressed = self._focused = False

        self.bind("<Configure>", lambda _: self._draw())
        self.bind("<Enter>", lambda _: self._update(_hover=True))
        self.bind("<Leave>", lambda _: self._update(_hover=False, _pressed=False))
        self.bind("<ButtonPress-1>", lambda _: self._update(_pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _: self._update(_focused=True))
        self.bind("<FocusOut>", lambda _: self._update(_focused=False))
        self.bind("<space>", lambda _: self.invoke())
        self.bind("<Return>", lambda _: self.invoke())
        self._draw()

    def configure(self, cnf=None, **options):
        state = options.pop("state", None)
        if state is not None:
            self._update(_enabled=str(state) != tk.DISABLED, _pressed=False)
            if not options and cnf is None:
                return None
        return super().configure(cnf, **options)

    config = configure

    def cget(self, key):
        if key == "state":
            return tk.NORMAL if self._enabled else tk.DISABLED
        if key == "text":
            return self._label
        return super().cget(key)

    __getitem__ = cget

    def invoke(self):
        if self._enabled:
            self._command()

    def _release(self, _event):
        clicked = self._pressed
        self._update(_pressed=False)
        if clicked:
            self.invoke()

    def _update(self, **flags):
        self.__dict__.update(flags)
        self._draw()

    def _draw(self):
        self.delete("all")
        width = self.winfo_width() if self.winfo_width() > 1 else int(self["width"])
        height = self.winfo_height() if self.winfo_height() > 1 else int(self["height"])
        face, ink = self._face, self._ink
        if not self._enabled:
            face, ink = "#272a30", "#626973"
        elif self._hover:
            face = self._lighten(face)
        sink = 2 if self._pressed and self._enabled else 0

        rounded_rect(self, 1, 3, width - 1, height - 1, 9, fill=BEZEL)
        rounded_rect(
            self, 1, 1 + sink, width - 1, height - 4 + sink, 9, fill=face,
            outline=ACCENT if self._focused and self._enabled else EDGE,
        )
        self.create_text(
            width / 2, (height - 3) / 2 + sink, text=self._label, fill=ink, font=self._font
        )

    @staticmethod
    def _lighten(colour: str) -> str:
        return "#" + "".join(
            f"{min(255, int(colour[i:i + 2], 16) + 22):02x}" for i in (1, 3, 5)
        )


class VfoScreen(tk.Canvas):
    """One side of the dual-band LCD."""

    def __init__(self, parent, side: str):
        super().__init__(
            parent, width=320, height=268, bg=LCD_DARK[0], highlightthickness=0
        )
        self.side = side
        self.lit = False
        self.selected = False
        self.cos = "—"
        self.channel = "—"
        self.details: Optional[RT95ChannelDetails] = None
        self.message = ""
        self.bind("<Configure>", lambda _: self.redraw())

    def show(self, **values):
        self.__dict__.update(values)
        self.redraw()

    def redraw(self):
        self.delete("all")
        background, ink, ghost = LCD_LIT if self.lit else LCD_DARK
        super().configure(bg=background)
        width = self.winfo_width() if self.winfo_width() > 1 else 320

        self._badge(12, 12, self.side, ink, ghost, background, True, size=13)
        self._badge(48, 14, "MAIN", ink, ghost, background, self.selected)
        busy = "BUSY ?" if self.cos == "Unavailable" else "BUSY"
        self._badge(width - 68, 14, busy, ink, ghost, background, self.cos == "ACTIVE")

        self._text(12, 58, self.channel, ink, 17)

        details = self.details
        frequency = "---.---"
        fine = "--"
        if details is not None and details.frequency_hz is not None:
            hz = details.frequency_hz
            frequency = f"{hz // 1_000_000}.{hz % 1_000_000 // 1000:03d}"
            fine = f"{hz % 1000 // 10:02d}"
        x = draw_digits(self, frequency, 14, 82, 29, 58, ink, ghost)
        x = draw_digits(self, fine, x + 2, 106, 17, 34, ink, ghost)
        self._text(x, 89, "MHz", ink, 9)

        if details is None:
            self._text(12, 170, self.message, ink, 10, width=width - 24, anchor=tk.NW)
            return

        shift = {"Simplex": "SIMPLEX", "+": "DUP +", "-": "DUP −", "Split": "SPLIT"}
        x = 12
        power = {"Medium": "MID"}.get(details.power, details.power.upper())
        for label in (details.bandwidth, f"PWR {power}",
                      shift.get(details.duplex, details.duplex)):
            x = self._badge(x, 156, label, ink, ghost, background, True) + 8
        if details.tx_disabled:
            self._badge(x, 156, "TX OFF", ink, ghost, background, True)

        offset = details.offset_hz
        offset_text = "Unavailable" if offset is None else f"{offset / 1_000_000:.6f} MHz"
        rows = (("OFFSET", offset_text), ("RX TONE", details.rx_tone),
                ("TX TONE", details.tx_tone))
        y = 190
        for caption, value in rows:
            self._text(12, y, caption, ink, 8, anchor=tk.NW)
            item = self._text(
                84, y - 2, value, ink, 10, width=width - 94, anchor=tk.NW
            )
            y = max(y + 24, self.bbox(item)[3] + 6)

    def _text(self, x, y, text, ink, size, *, width=0, anchor=tk.W):
        return self.create_text(
            x, y, text=text, fill=ink, anchor=anchor, width=width,
            font=(FONT, size, "bold"),
        )

    def _badge(self, x, y, label, ink, ghost, background, active, *, size=9) -> int:
        item = self._text(
            x + 6, y + 2, label, background if active else ghost, size, anchor=tk.NW
        )
        x1, y1, x2, y2 = self.bbox(item)
        box = self.create_rectangle(
            x, y, x2 + 5, y2 + 2, width=1,
            fill=ink if active else background, outline=ink if active else ghost,
        )
        self.tag_lower(box, item)
        return x2 + 5
