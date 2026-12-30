import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from rt95_gui import RT95GUI, format_channel_details
from rt95_protocol import (
    RT95ChannelDetails, RT95Identity, RT95LiveState, RT95Protocol, RT95Settings,
    decode_bcd_frequency,
)


def channel_record():
    record = bytearray(32)
    record[:8] = bytes.fromhex("14 55 25 00 00 06 00 00")
    record[9] = 0x0A
    record[11] = 0x09
    record[13] = 8
    record[14] = 0o23
    record[24:30] = b"\x00LOCAL"
    return bytes(record)


class MonitorDecodingTests(unittest.TestCase):
    def test_decodes_frequency_and_channel_settings(self):
        details = RT95ChannelDetails.from_record(channel_record())
        self.assertEqual(details.frequency_hz, 145525000)
        self.assertEqual(details.offset_hz, 600000)
        self.assertEqual((details.duplex, details.bandwidth, details.power),
                         ("-", "12.5 kHz", "High"))
        self.assertEqual(details.rx_tone, "DCS 023")
        self.assertEqual(details.tx_tone, "CTCSS 85.4 Hz")
        self.assertIn("TX power setting: High", format_channel_details(details))

    def test_handles_disabled_tx_and_unknown_or_custom_tones(self):
        record = bytearray(channel_record())
        record[10] = 1
        record[11] = 0x07
        record[12] = 0x33
        record[13] = 0xFF
        record[16] = 0o25
        record[17] = 2
        details = RT95ChannelDetails.from_record(record)
        self.assertTrue(details.tx_disabled)
        self.assertEqual(details.rx_tone, "CTCSS custom")
        self.assertEqual(details.tx_tone, "CTCSS unknown (0xff) + DCS 025 inverted")

    def test_invalid_frequency_is_not_displayed_as_plausible_value(self):
        record = bytearray(channel_record())
        record[0] = 0xFF
        details = RT95ChannelDetails.from_record(record)
        self.assertIsNone(details.frequency_hz)
        self.assertIn("Frequency: Unavailable", format_channel_details(details))
        record[4] = 0xFF
        self.assertIsNone(RT95ChannelDetails.from_record(record).offset_hz)
        with self.assertRaises(ValueError):
            decode_bcd_frequency(b"\x01")

    def test_radio_settings_use_both_squelch_fields(self):
        block = bytearray(16)
        block[4], block[5], block[6], block[12] = 0xA3, 0xB7, 0xD4, 1
        self.assertEqual(RT95Settings.from_block(block), RT95Settings(20, 3, 7, True))
        block[4] = 15
        with self.assertRaises(ValueError):
            RT95Settings.from_block(block)

    def test_record_address_follows_each_slot_and_memory_mode(self):
        radio = RT95Protocol()
        record = channel_record()
        radio.read_block = Mock(side_effect=[record[:16], record[16:],
                                             record[:16], record[16:]])
        self.assertEqual(radio.read_channel_details("A", 32).name, "LOCAL")
        self.assertIsNone(radio.read_channel_details("B", None).name)
        self.assertEqual(radio.read_block.call_args_list,
                         [call(0x03E0), call(0x03F0), call(0x1920), call(0x1930)])

    def test_identification_handles_fragmented_echo_and_status(self):
        radio = RT95Protocol()
        radio._serial = SimpleNamespace(is_open=True)
        response = b"I" + b"RT95\x00\x00\x00" + b"\x01" + b"V1.23\x00" + b"\x06"
        status = bytes.fromhex("53 54 00 00 00 00 00 00 00 00 00 00 00 06")

        def send(frame, label):
            for byte in frame + status + response:
                radio._rx_buffer.append(byte)
                radio._parse_buffer(0)

        radio._send_frame = send
        self.assertEqual(radio.request_identity(timeout=0.1, retries=0),
                         RT95Identity("RT95", "V1.23"))
        self.assertEqual(radio.get_stats().valid_status_frames, 1)

    def test_identification_failure_does_not_reuse_prior_value(self):
        radio = RT95Protocol()
        radio._serial = SimpleNamespace(is_open=True)
        radio._last_identity = RT95Identity("RT95", "old")
        radio._send_frame = Mock()
        with self.assertRaises(TimeoutError):
            radio.request_identity(timeout=0.01, retries=0)

    def test_invalid_identification_is_not_accepted(self):
        response = b"I" + b"RT95\x00\x00\x00" + b"\x01" + b"V1.23\x00" + b"\x00"
        with self.assertRaises(ValueError):
            RT95Identity.from_frame(response)


class MonitorSchedulingTests(unittest.TestCase):
    def run_monitor(self, radio, snapshot):
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        events = queue.Queue()
        gui = SimpleNamespace(
            radio=radio, command_queue=tasks, worker_running=running, ui_events=events,
        )
        tasks.put(("monitor", ("A", snapshot)))
        worker = threading.Thread(target=RT95GUI._command_worker, args=(gui,))
        worker.start()
        received = []
        try:
            while True:
                event = events.get(timeout=2)
                received.append(event)
                if event[0] == "monitor_done":
                    break
        finally:
            running.clear()
            tasks.put(None)
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        return received

    def test_reads_both_sides_and_settings(self):
        snapshot = RT95LiveState(32, None)
        details = RT95ChannelDetails.from_record(channel_record(), include_name=True)
        settings = RT95Settings(20, 3, 7, True)
        radio = SimpleNamespace(
            connected=True, read_channel_details=Mock(return_value=details),
            request_live_state=Mock(return_value=snapshot),
            read_settings=Mock(return_value=settings),
        )
        events = self.run_monitor(radio, snapshot)
        self.assertEqual(radio.read_channel_details.call_args_list, [call("A", 32), call("B", None)])
        self.assertIn(("channel_details", radio, "A", 32, details), events)
        self.assertIn(("channel_name", radio, 32, "LOCAL"), events)
        self.assertIn(("channel_details", radio, "B", None, details), events)
        self.assertIn(("radio_settings", radio, settings), events)

    def test_channel_change_during_read_discards_old_details(self):
        snapshot = RT95LiveState(31, None)
        latest = RT95LiveState(32, None)
        details = RT95ChannelDetails.from_record(channel_record())
        radio = SimpleNamespace(
            connected=True, read_channel_details=Mock(return_value=details),
            request_live_state=Mock(return_value=latest),
            read_settings=Mock(return_value=RT95Settings(1, 1, 1, False)),
        )
        events = self.run_monitor(radio, snapshot)
        self.assertNotIn(("channel_details", radio, "A", 31, details), events)
        self.assertIn(("live_state", latest, radio), events)
        self.assertIn(("channel_details", radio, "B", None, details), events)

    def test_failed_side_does_not_stop_remaining_monitor(self):
        snapshot = RT95LiveState(31, 32)
        details = RT95ChannelDetails.from_record(channel_record())
        radio = SimpleNamespace(
            connected=True, read_channel_details=Mock(side_effect=[TimeoutError("timeout"), details]),
            request_live_state=Mock(return_value=snapshot),
            read_settings=Mock(return_value=RT95Settings(1, 1, 1, False)),
        )
        events = self.run_monitor(radio, snapshot)
        self.assertIn(("monitor_error", radio, "A", snapshot, "timeout"), events)
        self.assertIn(("channel_details", radio, "B", 32, details), events)
        radio.read_settings.assert_called_once_with()

    def test_monitor_scheduling_does_not_build_a_backlog(self):
        tasks = queue.Queue()
        gui = SimpleNamespace(connected=True, monitor_pending=False, command_queue=tasks)
        snapshot = RT95LiveState(31, 32)
        RT95GUI._schedule_monitor(gui, snapshot)
        RT95GUI._schedule_monitor(gui, snapshot)
        self.assertEqual(tasks.get_nowait(), ("monitor", ("A", snapshot)))
        self.assertTrue(tasks.empty())

    def test_monitor_yields_to_queued_key(self):
        running = threading.Event()
        running.set()
        tasks = queue.Queue()
        snapshot = RT95LiveState(31, 32)
        details = RT95ChannelDetails.from_record(channel_record())

        def read_details(slot, channel):
            tasks.put(("key", "3"))
            return details

        radio = SimpleNamespace(
            connected=True, read_channel_details=Mock(side_effect=read_details),
            request_live_state=Mock(return_value=snapshot),
            send_key=Mock(side_effect=lambda key: running.clear()),
        )
        gui = SimpleNamespace(
            radio=radio, command_queue=tasks, worker_running=running,
            ui_events=queue.Queue(), _key_label=lambda key: key,
        )
        tasks.put(("monitor", ("A", snapshot)))
        RT95GUI._command_worker(gui)
        radio.send_key.assert_called_once_with("3")
        self.assertEqual(tasks.get_nowait(), ("monitor", ("B", snapshot)))

    def test_dual_watch_off_shows_only_the_selected_vfo(self):
        screens = {"A": Mock(), "B": Mock()}
        gui = SimpleNamespace(
            screens=screens, screen_divider=Mock(),
            vfo_text=Mock(get=Mock(return_value="B")),
            dual_watch=Mock(get=Mock(return_value=False)),
        )
        RT95GUI._layout_screens(gui)
        screens["A"].grid_remove.assert_called_once_with()
        screens["B"].grid.assert_called_once_with(row=0, column=0, columnspan=3, sticky="nsew")
        gui.vfo_text.get.return_value = "Unavailable"
        RT95GUI._layout_screens(gui)
        screens["A"].grid.assert_not_called()
        gui.dual_watch.get.return_value = True
        RT95GUI._layout_screens(gui)
        screens["A"].grid.assert_called_once()
        self.assertEqual(screens["B"].grid.call_args.kwargs["column"], 2)

    def test_stale_channel_details_are_not_displayed(self):
        radio = object()
        events = queue.Queue()
        gui = SimpleNamespace(
            radio=radio, connected=True, ui_events=events,
            live_state=RT95LiveState(32, None), detail_a_text=Mock(), detail_b_text=Mock(),
            after=Mock(), _process_ui_events=Mock(), channel_details={},
        )
        details = RT95ChannelDetails.from_record(channel_record())
        events.put(("channel_details", radio, "A", 31, details))
        RT95GUI._process_ui_events(gui)
        gui.detail_a_text.set.assert_not_called()
        events.put(("channel_details", radio, "A", 32, details))
        RT95GUI._process_ui_events(gui)
        gui.detail_a_text.set.assert_called_once_with(format_channel_details(details))


if __name__ == "__main__":
    unittest.main()
