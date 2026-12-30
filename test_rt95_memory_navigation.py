import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from rt95_gui import RT95GUI, next_memory_channel
from rt95_protocol import RT95LiveState


class MemoryNavigationTests(unittest.TestCase):
    def run_step(self, radio, direction=1):
        tasks = queue.Queue()
        events = queue.Queue()
        running = threading.Event()
        running.set()
        gui = SimpleNamespace(
            radio=radio, command_queue=tasks, worker_running=running, ui_events=events,
        )
        tasks.put(("memory_step", ((1, 31, 32, 100), direction)))
        tasks.put(None)
        with patch("rt95_core.time.sleep"):
            RT95GUI._command_worker(gui)
        result = []
        while not events.empty():
            result.append(events.get_nowait())
        return result

    def test_selects_programmed_neighbors_and_wraps(self):
        channels = (1, 31, 32, 100)
        self.assertEqual(next_memory_channel(channels, 31, 1), 32)
        self.assertEqual(next_memory_channel(channels, 32, -1), 31)
        self.assertEqual(next_memory_channel(channels, 32, 1), 100)
        self.assertEqual(next_memory_channel(channels, 100, 1), 1)
        self.assertEqual(next_memory_channel(channels, 1, -1), 100)
        self.assertEqual(next_memory_channel(channels, 33, -1), 32)
        with self.assertRaises(ValueError):
            next_memory_channel((), 1, 1)

    def test_uses_fresh_radio_channel_and_confirms_selection(self):
        status = SimpleNamespace(selected_vfo="A")
        radio = SimpleNamespace(
            connected=True, request_status=Mock(return_value=status),
            request_live_state=Mock(side_effect=[
                RT95LiveState(31, 100), RT95LiveState(32, 100),
            ]), send_key=Mock(),
        )
        events = self.run_step(radio)
        self.assertEqual(radio.send_key.call_args_list, [call("0"), call("3"), call("2")])
        self.assertEqual(events[-1], ("memory_step_done", radio, 32))
        self.assertEqual(events[-2], ("live_state", RT95LiveState(32, 100), radio))

    def test_down_uses_selected_b_channel(self):
        status = SimpleNamespace(selected_vfo="B")
        radio = SimpleNamespace(
            connected=True, request_status=Mock(return_value=status),
            request_live_state=Mock(side_effect=[
                RT95LiveState(100, 32), RT95LiveState(100, 31),
            ]), send_key=Mock(),
        )
        events = self.run_step(radio, -1)
        self.assertEqual(radio.send_key.call_args_list, [call("0"), call("3"), call("1")])
        self.assertEqual(events[-1], ("memory_step_done", radio, 31))

    def test_vfo_mode_does_not_send_digits(self):
        radio = SimpleNamespace(
            connected=True, request_status=Mock(return_value=SimpleNamespace(selected_vfo="A")),
            request_live_state=Mock(return_value=RT95LiveState(None, 31)), send_key=Mock(),
        )
        events = self.run_step(radio)
        radio.send_key.assert_not_called()
        self.assertEqual(events, [("memory_step_error", radio, "VFO A is not in memory mode")])

    def test_mismatch_reports_failure_instead_of_success(self):
        status = SimpleNamespace(selected_vfo="A")
        radio = SimpleNamespace(
            connected=True, request_status=Mock(return_value=status),
            request_live_state=Mock(side_effect=[
                RT95LiveState(31, None), RT95LiveState(100, None),
            ]), send_key=Mock(),
        )
        events = self.run_step(radio)
        self.assertEqual(events[-1], ("memory_step_error", radio, "Radio did not confirm channel 032"))

    def test_selecting_from_list_enters_that_channel_once(self):
        status = SimpleNamespace(selected_vfo="A")
        radio = SimpleNamespace(
            connected=True, request_status=Mock(return_value=status),
            request_live_state=Mock(side_effect=[
                RT95LiveState(1, None), RT95LiveState(100, None),
            ]), send_key=Mock(),
        )
        gui = SimpleNamespace(
            connected=True, memory_channels=(1, 100), memory_step_pending=False,
            command_queue=queue.Queue(), activity_text=Mock(), _update_memory_buttons=Mock(),
            radio=radio, worker_running=threading.Event(), ui_events=queue.Queue(),
        )
        RT95GUI.select_memory(gui, 2)
        self.assertTrue(gui.command_queue.empty())
        RT95GUI.select_memory(gui, 100)
        RT95GUI.select_memory(gui, 1)
        gui.command_queue.put(None)
        gui.worker_running.set()
        with patch("rt95_core.time.sleep"):
            RT95GUI._command_worker(gui)
        self.assertEqual(radio.send_key.call_args_list, [call("1"), call("0"), call("0")])
        events = list(gui.ui_events.queue)
        self.assertEqual(events[-1], ("memory_step_done", radio, 100))

    def test_navigation_waits_for_bitmap_and_disables_during_request(self):
        gui = SimpleNamespace(
            connected=True, memory_channels=(), memory_step_pending=False,
            memory_down_button=Mock(), memory_up_button=Mock(), command_queue=queue.Queue(),
            activity_text=Mock(), memory_list=Mock(),
        )
        gui._update_memory_buttons = lambda: RT95GUI._update_memory_buttons(gui)
        RT95GUI.step_memory(gui, 1)
        self.assertTrue(gui.command_queue.empty())
        gui.memory_channels = (31, 32)
        RT95GUI.step_memory(gui, 1)
        RT95GUI.step_memory(gui, 1)
        self.assertEqual(gui.command_queue.get_nowait(), ("memory_step", ((31, 32), 1)))
        self.assertTrue(gui.command_queue.empty())
        gui.memory_up_button.configure.assert_called_with(state="disabled")


if __name__ == "__main__":
    unittest.main()
