import os
import queue
import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from rt95_gui import RT95GUI, load_lcd_theme, save_lcd_theme
from rt95_protocol import RT95Key, RT95Protocol


class FakeSerial:
    is_open = True

    def __init__(self):
        self.frames = []

    def write(self, frame):
        self.frames.append(frame)
        return len(frame)

    def flush(self):
        pass


class KeyCommandTests(unittest.TestCase):
    def setUp(self):
        self.radio = RT95Protocol(min_tx_interval=0)
        self.serial = FakeSerial()
        self.radio._serial = self.serial

    def test_keypad_characters_send_ascii_frames(self):
        for key in "0123456789*#":
            with self.subTest(key=key):
                self.radio.send_key(key)
                self.assertEqual(
                    self.serial.frames[-1],
                    b"\x41\x00\x01\x00" + bytes([ord(key)]) + b"\x00\x00\x06",
                )
        self.assertEqual(len(self.serial.frames), 12)

    def test_special_keys_and_numeric_codes(self):
        self.assertIs(RT95Key.A_PA, RT95Key.PA)
        self.assertIs(RT95Key.A_B, RT95Key.AB)
        self.radio.send_key(RT95Key.A_PA)
        self.radio.send_key(RT95Key.PB)
        self.radio.send_key(RT95Key.PC)
        self.radio.send_key(RT95Key.PD)
        self.radio.toggle_vfo()
        self.radio.send_key(1)
        self.assertEqual(
            self.serial.frames,
            [
                bytes.fromhex("41 00 01 00 41 00 00 06"),
                bytes.fromhex("41 00 01 00 42 00 00 06"),
                bytes.fromhex("41 00 01 00 43 00 00 06"),
                bytes.fromhex("41 00 01 00 44 00 00 06"),
                bytes.fromhex("41 00 01 00 2F 00 00 06"),
                bytes.fromhex("41 00 01 00 01 00 00 06"),
            ],
        )
        self.assertEqual(RT95GUI._key_label(RT95Key.A_PA), "A/PA")
        self.assertEqual(RT95GUI._key_label(RT95Key.PB), "B/PB")
        self.assertEqual(RT95GUI._key_label(RT95Key.PC), "C/PC")
        self.assertEqual(RT95GUI._key_label(RT95Key.PD), "D/PD")
        self.assertEqual(RT95GUI._key_label(RT95Key.A_B), "A/B")

    def test_invalid_key_does_not_send(self):
        for key in ("", "12", "A", "²", "１", -1, 256):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    self.radio.send_key(key)
        self.assertEqual(self.serial.frames, [])

    def test_gui_worker_checks_status_after_toggle(self):
        status = object()
        radio = SimpleNamespace(
            connected=True, toggle_vfo=Mock(), request_status=Mock(return_value=status)
        )
        gui = SimpleNamespace(
            worker_running=threading.Event(),
            command_queue=queue.Queue(),
            ui_events=queue.Queue(),
            radio=radio,
        )
        gui.worker_running.set()
        gui.command_queue.put(("toggle_vfo", None))
        gui.command_queue.put(None)
        with patch("rt95_core.time.sleep") as sleep:
            RT95GUI._command_worker(gui)
        radio.toggle_vfo.assert_called_once_with()
        sleep.assert_called_once_with(0.35)
        radio.request_status.assert_called_once_with(timeout=2.0)
        self.assertEqual(gui.ui_events.get_nowait()[0], "command_sent")
        self.assertEqual(gui.ui_events.get_nowait(), ("status_request_complete", status))


class ThemePersistenceTests(unittest.TestCase):
    def test_saved_theme_is_restored_and_bad_files_fall_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "theme"
            self.assertEqual(load_lcd_theme(path), "Amber")
            save_lcd_theme(path, "Dark")
            self.assertEqual(load_lcd_theme(path), "Dark")
            path.write_text("Purple", encoding="utf-8")
            self.assertEqual(load_lcd_theme(path), "Amber")
            path.write_bytes(b"\xff")
            self.assertEqual(load_lcd_theme(path), "Amber")


class KeypadLayoutTests(unittest.TestCase):
    def test_window_icon_loads_independently_of_working_directory(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(RT95GUI, "refresh_ports"):
            previous = Path.cwd()
            try:
                os.chdir(folder)
                try:
                    gui = RT95GUI()
                except tk.TclError as exc:
                    self.skipTest(f"Tk is unavailable: {exc}")
            finally:
                os.chdir(previous)
            self.addCleanup(gui.destroy)
            self.assertEqual([icon.width() for icon in gui._window_icons], [64, 32])

    def test_programmable_keys_are_to_the_right_and_ab_is_below(self):
        with patch.object(RT95GUI, "refresh_ports"), patch.object(RT95GUI, "toggle_vfo") as toggle:
            try:
                gui = RT95GUI()
            except tk.TclError as exc:
                self.skipTest(f"Tk is unavailable: {exc}")
            self.addCleanup(gui.destroy)
            gui.withdraw()
            gui.update_idletasks()
            gui.send_key = Mock()

            keys = (gui.a_pa_button, gui.pb_button, gui.pc_button, gui.pd_button)
            self.assertTrue(all(str(button["state"]) == tk.DISABLED for button in keys))
            for row, button in enumerate(keys):
                with self.subTest(button=button["text"]):
                    self.assertIs(button.master, gui.key_buttons[0].master)
                    self.assertEqual((button.grid_info()["row"], button.grid_info()["column"]), (row, 3))
                    self.assertGreater(button.winfo_x(), gui.key_buttons[row * 3 + 2].winfo_x())
            self.assertEqual(
                (gui.ab_button.grid_info()["row"], gui.ab_button.grid_info()["columnspan"]),
                (4, 3),
            )
            self.assertGreater(gui.ab_button.winfo_y(), gui.key_buttons[-1].winfo_y())

            gui._set_keypad_state(tk.NORMAL)
            for button in keys:
                button.invoke()
            gui.ab_button.invoke()
            self.assertEqual(gui.send_key.call_args_list, [
                call(RT95Key.PA), call(RT95Key.PB), call(RT95Key.PC), call(RT95Key.PD),
            ])
            toggle.assert_called_once_with()
            gui._set_keypad_state(tk.DISABLED)
            self.assertTrue(all(str(button["state"]) == tk.DISABLED for button in gui.special_buttons))


if __name__ == "__main__":
    unittest.main()
