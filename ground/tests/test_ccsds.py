import struct
from pathlib import Path

import pytest

from groundstation import ccsds

VECTORS = Path(__file__).resolve().parents[2] / 'protocol' / 'vectors.txt'


def vectors():
    lines = [line.split() for line in VECTORS.read_text().splitlines() if line and not line.startswith('#')]
    return [pytest.param(kind, int(sequence), bytes.fromhex(data), bytes.fromhex(packet), id=name)
            for name, kind, sequence, data, packet in lines]


def test_crc_check_value():
    assert ccsds.crc16(b'123456789') == 0x29B1


@pytest.mark.parametrize('kind, sequence, data, raw', vectors())
def test_shared_vectors(kind, sequence, data, raw):
    packet_type = ccsds.TELECOMMAND if kind == 'tc' else ccsds.TELEMETRY
    packet = ccsds.Packet(packet_type, ccsds.APID, sequence, data)
    assert ccsds.encode(packet) == raw
    assert ccsds.decode(raw) == packet


def test_any_single_bit_error_is_detected():
    raw = ccsds.telecommand(5, 'set_hk_interval', 500)
    for position in range(len(raw)):
        for bit in range(8):
            damaged = bytearray(raw)
            damaged[position] ^= 1 << bit
            with pytest.raises(ccsds.PacketError):
                ccsds.decode(bytes(damaged))


def test_truncated_packet_is_rejected():
    raw = ccsds.telecommand(5, 'ping')
    for size in range(len(raw)):
        with pytest.raises(ccsds.PacketError):
            ccsds.decode(raw[:size])


@pytest.mark.parametrize('position, flipped', [(0, 0x20), (0, 0x08), (2, 0x40)],
                         ids=['version', 'secondary header flag', 'sequence flags'])
def test_header_we_do_not_use_is_rejected(position, flipped):
    raw = bytearray(ccsds.telecommand(5, 'ping')[:-2])
    raw[position] ^= flipped
    with pytest.raises(ccsds.PacketError, match='header'):
        ccsds.decode(bytes(raw) + struct.pack('>H', ccsds.crc16(raw)))


def telemetry(service, subtype, body):
    data = struct.pack('>BBI', service, subtype, 1234) + body
    return ccsds.Packet(ccsds.TELEMETRY, ccsds.APID, 0, data)


def test_housekeeping_is_parsed():
    body = struct.pack('>BHhIHHHHH', 2, 7900, -125, 42, 3, 1, 1000, 5, 77)
    assert ccsds.parse_telemetry(telemetry(3, 25, body)) == {
        'kind': 'housekeeping', 'time_ms': 1234, 'mode': 'payload', 'battery_mv': 7900, 'temperature_c': -1.25,
        'uptime_s': 42, 'accepted': 3, 'rejected': 1, 'hk_interval_ms': 1000, 'storage_errors': 5, 'last_command': 77}


def test_failed_verification_names_the_reason():
    report = ccsds.parse_telemetry(telemetry(1, 8, struct.pack('>HHHB', 100, 9, 0xBEEF, 3)))
    assert report == {'kind': 'verification', 'time_ms': 1234, 'request': 9, 'request_crc': 0xBEEF, 'stage': 'completion',
                      'failure': 'not allowed in the current state'}


@pytest.mark.parametrize('service, subtype, body', [
    (3, 25, b'short'), (1, 7, b''), (9, 9, b''),
    (3, 25, struct.pack('>BHhIHHHHH', 3, 7900, 0, 42, 3, 1, 1000, 0, 0)),  # there is no mode 3
    (1, 7, struct.pack('>HHH', ccsds.APID + 1, 9, 0)),  # a report about somebody else's command
])
def test_malformed_telemetry_is_rejected(service, subtype, body):
    with pytest.raises(ccsds.PacketError):
        ccsds.parse_telemetry(telemetry(service, subtype, body))
