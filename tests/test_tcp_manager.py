import asyncio
from types import SimpleNamespace

from pycync.tcp.tcp_manager import CyncTcpProtocol
from tests import TEST_USER_ID


ONE_MIB = 1024 * 1024


def probe_reply(device_id, payload=b"abc"):
    body = device_id.to_bytes(4, "big") + payload
    return b"\xa8" + len(body).to_bytes(4, "big") + body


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


def sized_probe(device_id, size):
    # Total wire size includes the five-byte header and four-byte device ID.
    packet = probe_reply(device_id, bytes([device_id]) * (size - 9))
    assert len(packet) == size
    return packet


def check_complete_probe(size):
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    packet = sized_probe(1, size)
    protocol.data_received(packet)
    assert queue.qsize() == 1
    reply = queue.get_nowait()
    assert reply.device_id == 1
    assert reply.data == packet[9:]


def test_packet_one_byte_below_one_mib():
    check_complete_probe(ONE_MIB - 1)


def test_packet_exactly_one_mib():
    check_complete_probe(ONE_MIB)


def test_packet_one_byte_above_one_mib():
    check_complete_probe(ONE_MIB + 1)


def test_multiple_packets_over_one_mib_in_one_read():
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    first = sized_probe(1, ONE_MIB // 2)
    second = sized_probe(2, ONE_MIB // 2 + 1)
    protocol.data_received(first + second)
    assert queue.qsize() == 2
    for device_id, packet in enumerate((first, second), start=1):
        reply = queue.get_nowait()
        assert reply.device_id == device_id
        assert reply.data == packet[9:]


def test_fragmented_packet_over_one_mib():
    queue = asyncio.Queue()
    protocol = CyncTcpProtocol(queue, SimpleNamespace(user_id=TEST_USER_ID))
    packet = sized_probe(1, ONE_MIB + 1)
    protocol.data_received(packet[:ONE_MIB])
    assert queue.empty()
    protocol.data_received(packet[ONE_MIB:])
    assert queue.qsize() == 1
    reply = queue.get_nowait()
    assert reply.device_id == 1
    assert reply.data == packet[9:]
