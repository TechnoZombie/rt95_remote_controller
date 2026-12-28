"""
Retevis RT-95 serial protocol transport.

PC <-> FJ9129A/PL2303GS <-> RT-95
9600 baud, 8 data bits, no parity, 1 stop bit.

This module retries read-only requests only. Key commands are never retried
automatically because commands such as A/B are toggles and repeating them
could undo the requested action.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Callable, Optional, Union

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # Keep importable so the GUI can show a useful dependency error.
    serial = None
    list_ports = None


LOGGER = logging.getLogger("rt95")

BAUDRATE = 9600
STATUS_REQUEST = bytes.fromhex("41 00 01 00 52 00 00 06")
FRAME_PREFIX = bytes.fromhex("41 00 01 00")
STATUS_PREFIX = bytes.fromhex("53 54")
MIC_KEY_PREFIX = bytes.fromhex("41 4C 7E 4B")
LIVE_READ_REQUEST = bytes.fromhex("52 32 60 10")
LIVE_REPLY_HEADER = bytes.fromhex("57 32 60 10")
LIVE_REPLY_LENGTH = 22
MEMORY_COUNT = 200
MEMORY_BITMAP_ADDRESS = 0x1940
MEMORY_RECORD_SIZE = 32
READ_BLOCK_SIZE = 16
SETTINGS_ADDRESS = 0x3200
VFO_RECORD_ADDRESSES = {"A": 0x1900, "B": 0x1920}
CTCSS_TENTHS_HZ = (
    625, 670, 693, 719, 744, 770, 797, 825, 854, 885,
    915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188, 1230,
    1273, 1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655,
    1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899, 1928, 1966,
    1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541,
)


def decode_bcd_frequency(data: bytes) -> int:
    if len(data) != 4 or any((byte >> 4) > 9 or (byte & 0x0F) > 9 for byte in data):
        raise ValueError("Invalid frequency in radio record")
    value = 0
    for byte in data:
        value = value * 100 + (byte >> 4) * 10 + (byte & 0x0F)
    return value * 10


def decode_tone(mode: int, ctcss: int, dcs_low: int, dcs_high: int) -> str:
    parts = []
    if mode & 1:
        if ctcss < len(CTCSS_TENTHS_HZ):
            tone = CTCSS_TENTHS_HZ[ctcss]
            parts.append(f"CTCSS {tone // 10}.{tone % 10} Hz")
        else:
            parts.append("CTCSS custom" if ctcss == 0x33 else f"CTCSS unknown ({ctcss:#04x})")
    if mode & 2:
        code = dcs_low | ((dcs_high & 1) << 8)
        polarity = " inverted" if dcs_high & 2 else ""
        parts.append(f"DCS {code:03o}{polarity}")
    return " + ".join(parts) if parts else "Off"


@dataclass(frozen=True)
class RT95ChannelDetails:
    frequency_hz: Optional[int]
    offset_hz: Optional[int]
    duplex: str
    bandwidth: str
    power: str
    rx_tone: str
    tx_tone: str
    tx_disabled: bool
    name: Optional[str] = None

    @classmethod
    def from_record(cls, record: bytes, *, include_name: bool = False) -> "RT95ChannelDetails":
        if len(record) != MEMORY_RECORD_SIZE:
            raise ValueError("Incomplete radio channel record")
        try:
            frequency = decode_bcd_frequency(record[:4]) or None
        except ValueError:
            frequency = None
        try:
            offset = decode_bcd_frequency(record[4:8])
        except ValueError:
            offset = None
        width = (record[10] >> 2) & 3
        power = (record[9] >> 2) & 3
        modes = record[11]
        return cls(
            frequency_hz=frequency,
            offset_hz=offset,
            duplex=("Simplex", "+", "-", "Split")[record[9] & 3],
            bandwidth=("12.5 kHz", "20 kHz", "25 kHz", "Unknown")[width],
            power=("Low", "Medium", "High", "Unknown")[power],
            rx_tone=decode_tone((modes >> 2) & 3, record[12], record[14], record[15]),
            tx_tone=decode_tone(modes & 3, record[13], record[16], record[17]),
            tx_disabled=bool(record[10] & 1),
            name=decode_channel_name(record[16:]) if include_name else None,
        )


@dataclass(frozen=True)
class RT95Settings:
    volume: int
    squelch_a: int
    squelch_b: int
    dual_watch: bool

    @classmethod
    def from_block(cls, data: bytes) -> "RT95Settings":
        if len(data) != READ_BLOCK_SIZE:
            raise ValueError("Incomplete radio settings block")
        volume, sql_a, sql_b = data[6] & 0x3F, data[4] & 0x0F, data[5] & 0x0F
        if volume > 36 or sql_a > 9 or sql_b > 9:
            raise ValueError("Invalid volume or squelch setting")
        return cls(volume, sql_a, sql_b, bool(data[12] & 1))


@dataclass(frozen=True)
class RT95Identity:
    model: str
    firmware: str

    @classmethod
    def from_frame(cls, frame: bytes) -> "RT95Identity":
        if len(frame) != 16 or frame[0] != 0x49 or frame[-1] != 0x06:
            raise ValueError("Invalid radio identification reply")
        def text(value: bytes) -> str:
            value = value.replace(b"\x00", b"").strip()
            if any(byte < 0x20 or byte > 0x7E for byte in value):
                raise ValueError("Invalid radio identification text")
            return value.decode("ascii")
        model, firmware = text(frame[1:8]), text(frame[9:15])
        if not model:
            raise ValueError("Radio identification has no model")
        return cls(model, firmware)


def programmed_channels(bitmap: bytes) -> list[int]:
    """Decode the occupied-channel bitmap into one-based channel numbers."""
    if len(bitmap) < (MEMORY_COUNT + 7) // 8:
        raise ValueError("Incomplete RT-95 memory bitmap")
    return [
        index + 1 for index in range(MEMORY_COUNT)
        if bitmap[index // 8] & (1 << (index % 8))
    ]


def decode_channel_name(block: bytes) -> str:
    """Decode the name in the second 16-byte channel-record block."""
    if len(block) != READ_BLOCK_SIZE:
        raise ValueError("Incomplete RT-95 channel record")
    name = block[8:14].replace(b"\x00", b"").rstrip(b" ")
    if any(byte < 0x20 or byte > 0x7E for byte in name):
        raise ValueError("Invalid characters in RT-95 channel name")
    return name.decode("ascii")


class RT95Key(IntEnum):
    """Key codes used by the RT-95 microphone interface."""

    STAR = 0x2A
    HASH = 0x23
    AB = 0x2F
    A_B = AB
    DIGIT_0 = 0x30
    DIGIT_1 = 0x31
    DIGIT_2 = 0x32
    DIGIT_3 = 0x33
    DIGIT_4 = 0x34
    DIGIT_5 = 0x35
    DIGIT_6 = 0x36
    DIGIT_7 = 0x37
    DIGIT_8 = 0x38
    DIGIT_9 = 0x39
    PA = 0x41
    A_PA = PA
    PB = 0x42
    PC = 0x43
    PD = 0x44


@dataclass(frozen=True)
class RT95Status:
    raw: bytes
    cos_a: int
    cos_b: int
    selected_vfo: str
    byte6: int
    byte12: int

    @property
    def is_receiving_a(self) -> bool:
        """Backward-compatible GUI property: COS A is asserted."""
        return bool(self.cos_a)

    @property
    def is_receiving_b(self) -> bool:
        """Backward-compatible GUI property: COS B is asserted."""
        return bool(self.cos_b)

    @classmethod
    def from_frame(cls, frame: bytes) -> "RT95Status":
        if len(frame) != 14 or frame[:2] != STATUS_PREFIX or frame[-1] != 0x06:
            raise ValueError(f"Invalid RT-95 status frame: {frame.hex(' ')}")
        return cls(
            raw=bytes(frame),
            cos_a=frame[2],
            cos_b=frame[3],
            selected_vfo="B" if frame[8] == 1 else "A" if frame[8] == 0 else f"?({frame[8]})",
            byte6=frame[6],
            byte12=frame[12],
        )


@dataclass(frozen=True)
class RT95LiveState:
    """Operating mode and memory channel read from the radio."""

    channel_a: Optional[int]
    channel_b: Optional[int]

    @classmethod
    def from_frame(cls, frame: bytes) -> "RT95LiveState":
        if (
            len(frame) != LIVE_REPLY_LENGTH
            or frame[:4] != LIVE_REPLY_HEADER
            or frame[-1] != 0x06
            or sum(frame[1:-2]) & 0xFF != frame[-2]
        ):
            raise ValueError(f"Invalid RT-95 live-state frame: {frame.hex(' ')}")

        data = frame[4:20]

        def channel(index: int, mode_index: int) -> Optional[int]:
            if data[mode_index] & 1:
                return None
            if data[index] >= 200:
                raise ValueError(f"Invalid RT-95 memory channel: {data[index]}")
            return data[index] + 1

        return cls(channel_a=channel(0, 1), channel_b=channel(7, 8))


@dataclass(frozen=True)
class RT95Stats:
    status_requests: int
    valid_status_frames: int
    malformed_frames: int
    status_timeouts: int
    status_retries: int
    tx_frames: int
    rx_bytes: int


class RT95Protocol:
    """
    Serial driver with a background RX thread and a conservative frame parser.

    Callback arguments:
      on_status(RT95Status)
      on_event(event_name: str, payload)
      on_log(level: str, message: str)
      on_unknown(bytes)
      on_stats(RT95Stats)
    """

    def __init__(
        self,
        port: Optional[str] = None,
        baudrate: int = BAUDRATE,
        *,
        on_status: Optional[Callable[[RT95Status], None]] = None,
        on_event: Optional[Callable[[str, object], None]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
        on_unknown: Optional[Callable[[bytes], None]] = None,
        on_stats: Optional[Callable[[RT95Stats], None]] = None,
        raw_log_path: Union[str, Path] = "rt95_raw_serial.log",
        min_tx_interval: float = 0.10,
        unknown_idle_flush: float = 0.25,
        serial_timeout: float = 0.05,
    ):
        self.port = port
        self.baudrate = baudrate
        self.on_status = on_status
        self.on_event = on_event
        self.on_log = on_log
        self.on_unknown = on_unknown
        self.on_stats = on_stats
        self.raw_log_path = Path(raw_log_path)
        self.min_tx_interval = max(0.0, float(min_tx_interval))
        self.unknown_idle_flush = max(0.05, float(unknown_idle_flush))
        self.serial_timeout = max(0.01, float(serial_timeout))

        self._serial = None
        self._rx_thread = None
        self._stop_event = threading.Event()
        self._tx_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._status_condition = threading.Condition(self._state_lock)
        self._live_condition = threading.Condition(self._state_lock)
        self._block_condition = threading.Condition(self._state_lock)
        self._identity_condition = threading.Condition(self._state_lock)
        self._last_status: Optional[RT95Status] = None
        self._status_generation = 0
        self._last_live_state: Optional[RT95LiveState] = None
        self._live_generation = 0
        self._pending_block_request: Optional[bytes] = None
        self._last_block_data: Optional[bytes] = None
        self._block_generation = 0
        self._identity_pending = False
        self._identity_generation = 0
        self._last_identity: Optional[RT95Identity] = None
        self._last_tx_time = 0.0
        self._rx_buffer = bytearray()
        self._unknown = bytearray()
        self._unknown_recorded_malformed = False
        self._unknown_last_time = 0.0
        self._raw_file = None
        self._stats = {
            "status_requests": 0,
            "valid_status_frames": 0,
            "malformed_frames": 0,
            "status_timeouts": 0,
            "status_retries": 0,
            "tx_frames": 0,
            "rx_bytes": 0,
        }

    @staticmethod
    def available_ports():
        if list_ports is None:
            return []
        return [p.device for p in list_ports.comports()]

    @property
    def connected(self) -> bool:
        return self._serial is not None and bool(getattr(self._serial, "is_open", False))

    def is_connected(self) -> bool:
        return self.connected

    def connect(self, port: Optional[str] = None) -> None:
        if serial is None:
            raise RuntimeError("PySerial is not installed. Run: py -m pip install pyserial")
        if self.connected:
            return
        selected_port = port or self.port
        if not selected_port:
            raise ValueError("No serial port selected.")
        self.port = selected_port
        self._serial = serial.Serial(
            port=selected_port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.serial_timeout,
            write_timeout=1.0,
        )
        self._stop_event.clear()
        self.raw_log_path.parent.mkdir(parents=True, exist_ok=True)
        self._raw_file = self.raw_log_path.open("a", encoding="utf-8", buffering=1)
        self._log("INFO", f"Connected to RT95 on {selected_port} at {self.baudrate} baud")
        self._rx_thread = threading.Thread(target=self._receive_loop, name="RT95-RX", daemon=True)
        self._rx_thread.start()

    def disconnect(self) -> None:
        self._stop_event.set()
        thread = self._rx_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._tx_lock:
            ser, self._serial = self._serial, None
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    LOGGER.exception("Error closing serial port")
        if self._raw_file:
            try:
                self._raw_file.close()
            finally:
                self._raw_file = None
        self._log("INFO", "Disconnected")

    close = disconnect

    def send_key(self, key: Union[str, int, RT95Key]) -> None:
        """Send an ASCII keypad character or a numeric key code, without retries."""
        if isinstance(key, str):
            if len(key) != 1 or key not in "0123456789*#":
                raise ValueError(f"Unsupported key: {key!r}")
            code = ord(key)
        else:
            code = int(key)
        if not 0 <= code <= 0xFF:
            raise ValueError("Key code must fit in one byte.")
        frame = FRAME_PREFIX + bytes((code, 0x00, 0x00, 0x06))
        with self._request_lock:
            self._send_frame(frame, label=f"KEY 0x{code:02X}")

    def toggle_vfo(self) -> None:
        self.send_key(RT95Key.AB)

    def request_status(self, timeout: float = 0.8, retries: int = 1) -> RT95Status:
        """
        Request a fresh status frame.

        `retries=1` means at most two total attempts. A retry occurs only after
        no valid status response arrives before timeout. No key command is
        retried. Calls are serialized so concurrent callers cannot consume
        one another's status replies.
        """
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if retries < 0:
            raise ValueError("retries cannot be negative")
        if not self.connected:
            raise RuntimeError("RT-95 is not connected.")

        with self._request_lock:
            for attempt in range(retries + 1):
                with self._status_condition:
                    generation_before = self._status_generation
                    self._stats["status_requests"] += 1
                self._notify_stats()

                self._send_frame(STATUS_REQUEST, label="STATUS REQUEST")

                deadline = time.monotonic() + timeout
                with self._status_condition:
                    while self._status_generation == generation_before:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        self._status_condition.wait(remaining)

                    if self._status_generation != generation_before and self._last_status:
                        return self._last_status

                if attempt < retries:
                    with self._state_lock:
                        self._stats["status_retries"] += 1
                    self._log(
                        "WARNING",
                        f"No valid status response within {timeout:.2f}s; retrying status request "
                        f"({attempt + 1}/{retries})",
                    )
                    self._notify_stats()
                else:
                    with self._state_lock:
                        self._stats["status_timeouts"] += 1
                    self._notify_stats()
                    raise TimeoutError(
                        f"No valid RT-95 status response after {retries + 1} attempt(s)."
                    )

        raise TimeoutError("RT-95 status request timed out.")

    def request_live_state(self, timeout: float = 0.8, retries: int = 1) -> RT95LiveState:
        """Read a fresh live-state block without changing radio settings."""
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if retries < 0:
            raise ValueError("retries cannot be negative")
        if not self.connected:
            raise RuntimeError("RT-95 is not connected.")

        with self._request_lock:
            for attempt in range(retries + 1):
                with self._live_condition:
                    generation_before = self._live_generation
                self._send_frame(LIVE_READ_REQUEST, label="LIVE STATE READ")
                deadline = time.monotonic() + timeout
                with self._live_condition:
                    while self._live_generation == generation_before:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        self._live_condition.wait(remaining)
                    if self._live_generation != generation_before and self._last_live_state:
                        return self._last_live_state
                if attempt < retries:
                    self._log("WARNING", "Live-state read timed out; retrying")

        raise TimeoutError(f"No valid RT-95 live-state reply after {retries + 1} attempt(s).")

    def read_block(self, address: int, timeout: float = 0.8, retries: int = 1) -> bytes:
        """Read one 16-byte block without writing to the radio."""
        if not 0 <= address <= 0xFFFF:
            raise ValueError("Block address must fit in two bytes")
        if timeout <= 0 or retries < 0:
            raise ValueError("Timeout must be positive and retries non-negative")
        if not self.connected:
            raise RuntimeError("RT-95 is not connected.")

        request = bytes((0x52, address >> 8, address & 0xFF, READ_BLOCK_SIZE))
        with self._request_lock:
            try:
                with self._block_condition:
                    self._pending_block_request = request
                for attempt in range(retries + 1):
                    with self._block_condition:
                        generation_before = self._block_generation
                    self._send_frame(request, label=f"READ 0x{address:04X}")
                    deadline = time.monotonic() + timeout
                    with self._block_condition:
                        while self._block_generation == generation_before:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            self._block_condition.wait(remaining)
                        if self._block_generation != generation_before and self._last_block_data is not None:
                            return self._last_block_data
                    if attempt < retries:
                        self._log("WARNING", f"Read 0x{address:04X} timed out; retrying")
            finally:
                with self._block_condition:
                    self._pending_block_request = None
        raise TimeoutError(f"No valid RT-95 reply for block 0x{address:04X}.")

    def read_channel_name(self, channel: int) -> str:
        if not 1 <= channel <= MEMORY_COUNT:
            raise ValueError("Memory channel must be between 1 and 200")
        address = (channel - 1) * MEMORY_RECORD_SIZE + READ_BLOCK_SIZE
        return decode_channel_name(self.read_block(address))

    def request_identity(self, timeout: float = 0.8, retries: int = 1) -> RT95Identity:
        """Request the radio model and firmware without changing settings."""
        if timeout <= 0 or retries < 0:
            raise ValueError("Timeout must be positive and retries non-negative")
        if not self.connected:
            raise RuntimeError("RT-95 is not connected.")
        with self._request_lock:
            try:
                with self._identity_condition:
                    self._identity_pending = True
                for attempt in range(retries + 1):
                    with self._identity_condition:
                        generation_before = self._identity_generation
                    self._send_frame(b"\x02", label="IDENTIFY")
                    deadline = time.monotonic() + timeout
                    with self._identity_condition:
                        while self._identity_generation == generation_before:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            self._identity_condition.wait(remaining)
                        if self._identity_generation != generation_before and self._last_identity:
                            return self._last_identity
                    if attempt < retries:
                        self._log("WARNING", "Radio identification timed out; retrying")
            finally:
                with self._identity_condition:
                    self._identity_pending = False
        raise TimeoutError("No valid RT-95 identification reply.")

    def read_channel_details(self, slot: str, channel: Optional[int]) -> RT95ChannelDetails:
        if slot not in VFO_RECORD_ADDRESSES:
            raise ValueError("Slot must be A or B")
        if channel is None:
            address = VFO_RECORD_ADDRESSES[slot]
        elif 1 <= channel <= MEMORY_COUNT:
            address = (channel - 1) * MEMORY_RECORD_SIZE
        else:
            raise ValueError("Memory channel must be between 1 and 200")
        record = self.read_block(address) + self.read_block(address + READ_BLOCK_SIZE)
        return RT95ChannelDetails.from_record(record, include_name=channel is not None)

    def read_settings(self) -> RT95Settings:
        return RT95Settings.from_block(self.read_block(SETTINGS_ADDRESS))

    def get_last_status(self) -> Optional[RT95Status]:
        with self._state_lock:
            return self._last_status

    def get_stats(self) -> RT95Stats:
        with self._state_lock:
            return RT95Stats(**self._stats)

    def reset_stats(self) -> None:
        with self._state_lock:
            for key in self._stats:
                self._stats[key] = 0
        self._notify_stats()

    def _send_frame(self, frame: bytes, label: str) -> None:
        if not self.connected:
            raise RuntimeError("RT-95 is not connected.")
        with self._tx_lock:
            delay = self.min_tx_interval - (time.monotonic() - self._last_tx_time)
            if delay > 0:
                time.sleep(delay)
            written = self._serial.write(frame)
            self._serial.flush()
            self._last_tx_time = time.monotonic()
        if written != len(frame):
            raise IOError(f"Serial write incomplete: {written}/{len(frame)} bytes")
        with self._state_lock:
            self._stats["tx_frames"] += 1
        self._raw("TX", frame)
        self._log("DEBUG", f"TX {label}: {frame.hex(' ').upper()}")
        self._notify_stats()

    def _receive_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                ser = self._serial
                if ser is None:
                    break
                data = ser.read(64)
                now = time.monotonic()
                if data:
                    with self._state_lock:
                        self._stats["rx_bytes"] += len(data)
                    self._raw("RX", data)
                    self._rx_buffer.extend(data)
                    self._parse_buffer(now)
                    self._notify_stats()
                elif self._unknown and now - self._unknown_last_time >= self.unknown_idle_flush:
                    self._flush_unknown()
            except Exception as exc:
                if not self._stop_event.is_set():
                    self._log("ERROR", f"Serial receive error: {exc}")
                    time.sleep(0.1)

    def _parse_buffer(self, now: float) -> None:
        """Parse known fixed-length frames; preserve and aggregate everything else."""
        while self._rx_buffer:
            with self._state_lock:
                pending_request = self._pending_block_request
                identity_pending = self._identity_pending
            if identity_pending and self._rx_buffer[0] == 0x02:
                del self._rx_buffer[:1]
                continue
            if identity_pending and self._rx_buffer[0] == 0x49:
                if len(self._rx_buffer) < 16:
                    break
                candidate = bytes(self._rx_buffer[:16])
                try:
                    identity = RT95Identity.from_frame(candidate)
                except ValueError:
                    self._record_malformed(candidate)
                    self._unknown_recorded_malformed = True
                    self._unknown.append(self._rx_buffer.pop(0))
                    self._unknown_last_time = now
                else:
                    del self._rx_buffer[:16]
                    self._flush_unknown()
                    with self._identity_condition:
                        if self._identity_pending:
                            self._last_identity = identity
                            self._identity_generation += 1
                            self._identity_condition.notify_all()
                continue
            pending_reply = b"\x57" + pending_request[1:] if pending_request else None
            if pending_request and self._rx_buffer.startswith(pending_request):
                del self._rx_buffer[:len(pending_request)]
                continue
            if pending_reply and self._rx_buffer.startswith(pending_reply):
                if len(self._rx_buffer) < LIVE_REPLY_LENGTH:
                    break
                candidate = bytes(self._rx_buffer[:LIVE_REPLY_LENGTH])
                if candidate[-1] != 0x06 or sum(candidate[1:-2]) & 0xFF != candidate[-2]:
                    self._record_malformed(candidate)
                    self._unknown_recorded_malformed = True
                    self._unknown.append(self._rx_buffer.pop(0))
                    self._unknown_last_time = now
                else:
                    del self._rx_buffer[:LIVE_REPLY_LENGTH]
                    self._flush_unknown()
                    with self._block_condition:
                        if self._pending_block_request == pending_request:
                            self._last_block_data = candidate[4:20]
                            self._block_generation += 1
                            self._block_condition.notify_all()
                continue

            # The half-duplex bus echoes the four-byte read request.
            if self._rx_buffer.startswith(LIVE_READ_REQUEST):
                del self._rx_buffer[:len(LIVE_READ_REQUEST)]
                continue

            # A codeplug read reply is binary: its data may contain frame headers.
            if self._rx_buffer.startswith(LIVE_REPLY_HEADER):
                if len(self._rx_buffer) < LIVE_REPLY_LENGTH:
                    break
                candidate = bytes(self._rx_buffer[:LIVE_REPLY_LENGTH])
                try:
                    live_state = RT95LiveState.from_frame(candidate)
                except ValueError:
                    self._record_malformed(candidate)
                    self._unknown_recorded_malformed = True
                    self._unknown.append(self._rx_buffer.pop(0))
                    self._unknown_last_time = now
                else:
                    del self._rx_buffer[:LIVE_REPLY_LENGTH]
                    self._flush_unknown()
                    with self._live_condition:
                        self._last_live_state = live_state
                        self._live_generation += 1
                        self._live_condition.notify_all()
                    self._emit("live_state", live_state)
                continue

            # Host echo: 41 00 01 00 KEY 00 00 06 (8 bytes)
            if self._rx_buffer.startswith(FRAME_PREFIX):
                if len(self._rx_buffer) < 8:
                    break
                candidate = bytes(self._rx_buffer[:8])
                if candidate[5:] == b"\x00\x00\x06":
                    del self._rx_buffer[:8]
                    self._flush_unknown()
                    self._emit("key_echo", candidate)
                    self._log("DEBUG", f"RX key echo: {candidate.hex(' ').upper()}")
                    continue

            # Status response: 53 54 + 11 payload bytes + ACK (14 bytes)
            if self._rx_buffer.startswith(STATUS_PREFIX):
                if len(self._rx_buffer) < 14:
                    break
                candidate = bytes(self._rx_buffer[:14])
                if candidate[-1] == 0x06:
                    del self._rx_buffer[:14]
                    self._flush_unknown()
                    try:
                        status = RT95Status.from_frame(candidate)
                    except ValueError:
                        self._record_malformed(candidate)
                    else:
                        with self._status_condition:
                            self._last_status = status
                            self._status_generation += 1
                            self._stats["valid_status_frames"] += 1
                            self._status_condition.notify_all()
                        self._emit("status", status)
                        if self.on_status:
                            self._safe_callback(self.on_status, status)
                        self._notify_stats()
                    continue

            # Radio microphone/keypad event: 41 4C 7E 4B KEY 0D 0A
            if self._rx_buffer.startswith(MIC_KEY_PREFIX):
                if len(self._rx_buffer) < 7:
                    break
                candidate = bytes(self._rx_buffer[:7])
                if candidate[5:] == b"\x0D\x0A":
                    del self._rx_buffer[:7]
                    self._flush_unknown()
                    self._emit("mic_key", candidate)
                    continue

            # Do not discard a possible partial header just because the OS
            # delivered the serial frame in several reads (even one byte/read).
            # This is essential for the 53 54 status signature.
            if any(
                len(self._rx_buffer) < len(signature)
                and signature.startswith(self._rx_buffer)
                for signature in (
                    FRAME_PREFIX, STATUS_PREFIX, MIC_KEY_PREFIX,
                    LIVE_READ_REQUEST, LIVE_REPLY_HEADER,
                    *([pending_request, pending_reply] if pending_request else []),
                )
            ):
                break

            # No known frame starts at this position. Move one byte into the
            # unknown accumulator and continue searching for a valid signature.
            self._unknown.append(self._rx_buffer.pop(0))
            self._unknown_last_time = now

        if self._unknown and now - self._unknown_last_time >= self.unknown_idle_flush:
            self._flush_unknown()

    def _flush_unknown(self) -> None:
        if not self._unknown:
            return
        data = bytes(self._unknown)
        self._unknown.clear()
        # A long unknown sequence ending in ACK during a status transaction is
        # counted as malformed/corrupted frame data, not a valid status frame.
        if not self._unknown_recorded_malformed and len(data) >= 10 and data.endswith(b"\x06"):
            with self._state_lock:
                self._stats["malformed_frames"] += 1
        self._unknown_recorded_malformed = False
        self._log("WARNING", f"RX UNKNOWN ({len(data)}): {data.hex(' ').upper()}")
        if self.on_unknown:
            self._safe_callback(self.on_unknown, data)
        self._emit("unknown", data)
        self._notify_stats()

    def _record_malformed(self, data: bytes) -> None:
        with self._state_lock:
            self._stats["malformed_frames"] += 1
        self._log("WARNING", f"RX MALFORMED ({len(data)}): {data.hex(' ').upper()}")
        self._emit("malformed", data)
        self._notify_stats()

    def _raw(self, direction: str, data: bytes) -> None:
        if not self._raw_file:
            return
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{stamp}.{int((time.time() % 1) * 1000):03d} {direction}: {data.hex(' ').upper()}\n"
        try:
            self._raw_file.write(line)
        except Exception:
            LOGGER.exception("Could not write raw serial log")

    def _log(self, level: str, message: str) -> None:
        getattr(LOGGER, level.lower(), LOGGER.info)(message)
        if self.on_log:
            self._safe_callback(self.on_log, level, message)

    def _emit(self, name: str, payload) -> None:
        if self.on_event:
            self._safe_callback(self.on_event, name, payload)

    def _notify_stats(self) -> None:
        if self.on_stats:
            self._safe_callback(self.on_stats, self.get_stats())

    @staticmethod
    def _safe_callback(callback, *args) -> None:
        try:
            callback(*args)
        except Exception:
            LOGGER.exception("RT-95 callback failed")
