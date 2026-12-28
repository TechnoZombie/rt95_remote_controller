import unittest
import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock

from rt95_protocol import (
    LIVE_READ_REQUEST,
    LIVE_REPLY_HEADER,
    RT95LiveState,
    RT95Protocol,
    decode_channel_name,
    programmed_channels,
)


def live_reply(data):
    body = LIVE_REPLY_HEADER[1:] + bytes(data)
    return b"W" + body + bytes((sum(body) & 0xFF, 0x06))


def block_reply(address, data):
    body = address.to_bytes(2, "big") + bytes((16,)) + bytes(data)
    return b"W" + body + bytes((sum(body) & 0xFF, 0x06))


class MemoryBankTests(unittest.TestCase):
    def test_programmed_channel_bitmap_includes_boundary_channels(self):
        bitmap = bytearray(32)
        for channel in (1, 8, 9, 129, 200):
            index = channel - 1
            bitmap[index // 8] |= 1 << (index % 8)
        self.assertEqual(programmed_channels(bitmap), [1, 8, 9, 129, 200])
        with self.assertRaises(ValueError):
            programmed_channels(bitmap[:24])

    def test_decodes_five_and_six_character_names_and_blanks(self):
        block = bytearray(16)
        for raw, expected in (
            (b"\x00ABC  ", "ABC"),
            (b"ABC123", "ABC123"),
            (b"\x00     ", ""),
        ):
            block[8:14] = raw
            self.assertEqual(decode_channel_name(block), expected)
        block[8] = 0xFF
        with self.assertRaises(ValueError):
            decode_channel_name(block)

    def test_name_uses_second_block_of_channel_record(self):
        protocol = RT95Protocol()
        block = bytearray(16)
        block[8:14] = b"\x00LOCAL"
        protocol.read_block = Mock(return_value=block)
        self.assertEqual(protocol.read_channel_name(32), "LOCAL")
        protocol.read_block.assert_called_once_with(0x03F0)
        with self.assertRaises(ValueError):
            protocol.read_channel_name(201)

    def test_fragmented_block_read_validates_address_and_checksum(self):
        protocol = RT95Protocol()
        protocol._serial = SimpleNamespace(is_open=True)
        data = bytes(range(16))
        good = block_reply(0x1940, data)
        bad = good[:-2] + bytes((good[-2] ^ 1, good[-1]))
        unrelated = block_reply(0x1950, bytes(16))

        def send(frame, label):
            stream = frame + unrelated + bad + frame + good
            for byte in stream:
                protocol._rx_buffer.append(byte)
                protocol._parse_buffer(0)

        protocol._send_frame = send
        self.assertEqual(protocol.read_block(0x1940, timeout=0.1, retries=0), data)
        self.assertEqual(protocol.get_stats().malformed_frames, 1)

    def test_block_timeout_does_not_reuse_prior_result(self):
        protocol = RT95Protocol()
        protocol._serial = SimpleNamespace(is_open=True)
        protocol._last_block_data = bytes(16)
        protocol._send_frame = Mock()
        with self.assertRaises(TimeoutError):
            protocol.read_block(0x1950, timeout=0.01, retries=0)

    def test_block_read_through_receive_thread(self):
        data = bytes(range(16))

        class FakeSerial:
            is_open = True

            def __init__(self):
                self.received = queue.Queue()

            def write(self, frame):
                address = int.from_bytes(frame[1:3], "big")
                for byte in frame + block_reply(address, data):
                    self.received.put(bytes((byte,)))
                return len(frame)

            def flush(self):
                pass

            def read(self, size):
                try:
                    return self.received.get(timeout=0.01)
                except queue.Empty:
                    return b""

        protocol = RT95Protocol(min_tx_interval=0)
        protocol._serial = FakeSerial()
        thread = threading.Thread(target=protocol._receive_loop)
        thread.start()
        try:
            self.assertEqual(protocol.read_block(0x1950, timeout=1, retries=0), data)
        finally:
            protocol._stop_event.set()
            thread.join(timeout=1)
        self.assertFalse(thread.is_alive())


class LiveStateTests(unittest.TestCase):
    def test_decodes_both_channels_and_vfo_mode(self):
        data = bytearray(16)
        data[0], data[7] = 31, 199
        self.assertEqual(RT95LiveState.from_frame(live_reply(data)), RT95LiveState(32, 200))
        data[1] = 1
        data[0] = 255
        self.assertEqual(RT95LiveState.from_frame(live_reply(data)), RT95LiveState(None, 200))
        data[8] = 1
        self.assertEqual(RT95LiveState.from_frame(live_reply(data)), RT95LiveState(None, None))

    def test_rejects_bad_checksum_and_invalid_memory_channel(self):
        data = bytearray(16)
        frame = bytearray(live_reply(data))
        frame[-2] ^= 1
        with self.assertRaises(ValueError):
            RT95LiveState.from_frame(frame)
        data[7] = 200
        with self.assertRaises(ValueError):
            RT95LiveState.from_frame(live_reply(data))

    def test_parser_handles_fragmented_echo_status_and_binary_reply(self):
        protocol = RT95Protocol()
        data = bytearray(16)
        data[0], data[7] = 31, 4
        data[2:4] = b"ST"
        status = bytes.fromhex("53 54 00 00 00 00 00 00 01 00 00 00 00 06")
        stream = LIVE_READ_REQUEST + status + live_reply(data)
        for byte in stream:
            protocol._rx_buffer.append(byte)
            protocol._parse_buffer(0)
        self.assertEqual(protocol._last_live_state, RT95LiveState(32, 5))
        self.assertEqual(protocol.get_stats().valid_status_frames, 1)
        self.assertEqual(protocol._rx_buffer, bytearray())

    def test_request_retries_read_after_corrupt_reply(self):
        protocol = RT95Protocol()
        protocol._serial = SimpleNamespace(is_open=True)
        frame = live_reply(bytearray(16))
        corrupt = frame[:-2] + bytes((frame[-2] ^ 1, frame[-1]))
        send = Mock(side_effect=lambda *args, **kwargs: (
            protocol._rx_buffer.extend(corrupt if send.call_count == 1 else frame),
            protocol._parse_buffer(0),
        ))
        protocol._send_frame = send
        self.assertEqual(protocol.request_live_state(timeout=0.01, retries=1), RT95LiveState(1, 1))
        self.assertEqual(send.call_count, 2)
        self.assertEqual(protocol.get_stats().malformed_frames, 1)

    def test_request_timeout_does_not_return_old_state(self):
        protocol = RT95Protocol()
        protocol._serial = SimpleNamespace(is_open=True)
        protocol._last_live_state = RT95LiveState(32, 10)
        protocol._send_frame = Mock()
        with self.assertRaises(TimeoutError):
            protocol.request_live_state(timeout=0.01, retries=0)

    def test_request_through_receive_thread(self):
        data = bytearray(16)
        data[0], data[7] = 31, 41

        class FakeSerial:
            is_open = True

            def __init__(self):
                self.received = queue.Queue()

            def write(self, frame):
                for byte in frame + live_reply(data):
                    self.received.put(bytes((byte,)))
                return len(frame)

            def flush(self):
                pass

            def read(self, size):
                try:
                    return self.received.get(timeout=0.01)
                except queue.Empty:
                    return b""

        protocol = RT95Protocol(min_tx_interval=0)
        protocol._serial = FakeSerial()
        thread = threading.Thread(target=protocol._receive_loop)
        thread.start()
        try:
            self.assertEqual(protocol.request_live_state(timeout=1, retries=0), RT95LiveState(32, 42))
        finally:
            protocol._stop_event.set()
            thread.join(timeout=1)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
