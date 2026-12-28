import asyncio
from types import SimpleNamespace

from pycync.tcp.tcp_manager import CyncTcpProtocol
from tests import TEST_USER_ID


def probe_reply(device_id):
    return b"\xa8\x00\x00\x00\x07" + device_id.to_bytes(4, "big") + b"abc"


def test_split_packet():
    packet = probe_reply(1)
    for split in range(1, len(packet)):
        queue = asyncio.Queue()
        protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
        protocol.data_received(packet[:split])
        assert queue.empty()
        protocol.data_received(packet[split:])
        assert queue.qsize() == 1, split
        reply = queue.get_nowait()
        assert reply.device_id == 1
        assert reply.data == b"abc"
        assert isinstance(reply.data, bytes)


def test_packet_one_byte_at_a_time():
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    for byte in probe_reply(2):
        protocol.data_received(bytes([byte]))
    assert queue.qsize() == 1
    assert queue.get_nowait().device_id == 2


def test_complete_packets_and_partial_header():
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    tail = probe_reply(3)
    protocol.data_received(probe_reply(1) + probe_reply(2) + tail[:4])
    assert queue.qsize() == 2
    assert queue.get_nowait().device_id == 1
    assert queue.get_nowait().device_id == 2
    protocol.data_received(tail[4:])
    assert queue.qsize() == 1
    assert queue.get_nowait().device_id == 3


def test_unsupported_packet_before_split_packet():
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    packet = probe_reply(4)
    protocol.data_received(b"\xf0\x00\x00\x00\x00" + packet[:6])
    assert queue.empty()
    protocol.data_received(packet[6:])
    assert queue.qsize() == 1
    assert queue.get_nowait().device_id == 4
