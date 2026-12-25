"""The link has to misbehave as promised, or the campaign proves nothing."""
import asyncio
import importlib.util
import random
from types import SimpleNamespace

from campaign.system import ROOT

spec = importlib.util.spec_from_file_location('lossy_link', ROOT / 'link' / 'lossy_link.py')
lossy_link = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lossy_link)


def arrivals(**options):
    """Numbers that come out of the link when 0 to 199 go in at once."""
    args = SimpleNamespace(**{'loss': 0, 'corrupt': 0, 'delay_ms': 0, 'duplicate': 0, 'reorder': 0, 'hold_ms': 50,
                              **options})
    received = []

    async def send_all():
        relay = lossy_link.Relay(('127.0.0.1', 9), args, random.Random(1))
        relay.connection_made(SimpleNamespace(sendto=lambda data, address: received.append(data[0])))
        for number in range(200):
            relay.datagram_received(bytes([number]), None)
        await asyncio.sleep(0.1)

    asyncio.run(send_all())
    return received


def test_a_perfect_link_changes_nothing():
    assert arrivals() == list(range(200))


def test_a_link_can_send_packets_twice():
    received = arrivals(duplicate=0.5)
    assert set(received) == set(range(200)) and 260 < len(received) < 340


def test_a_link_can_hold_packets_back():
    received = arrivals(reorder=0.2)
    assert sorted(received) == list(range(200))
    overtaken = sum(newer > number for position, number in enumerate(received) for newer in received[:position])
    assert overtaken > 200
