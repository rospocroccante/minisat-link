"""CCSDS Space Packet encoding and the telemetry layouts. See docs/protocol.md."""
import struct
from dataclasses import dataclass

APID = 100
SEQUENCE_MASK = 0x3FFF
NO_SEQUENCE = 0xFFFF  # the spacecraft has received no command yet
TELEMETRY, TELECOMMAND = 0, 1
MODES = ('safe', 'nominal', 'payload')
FAILURES = {1: 'unknown command', 2: 'bad argument', 3: 'not allowed in the current state'}


class PacketError(ValueError):
    pass


@dataclass(frozen=True)
class Packet:
    type: int
    apid: int
    sequence: int
    data: bytes  # secondary header and user data, without the CRC


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def encode(packet: Packet) -> bytes:
    header = struct.pack('>HHH',
                         (packet.type << 12) | (1 << 11) | (packet.apid & 0x07FF),
                         0xC000 | (packet.sequence & SEQUENCE_MASK),
                         len(packet.data) + 2 - 1)
    body = header + packet.data
    return body + struct.pack('>H', crc16(body))


def crc_of(raw: bytes) -> int:
    """The CRC at the end of an encoded packet."""
    return struct.unpack('>H', raw[-2:])[0]


def decode(raw: bytes) -> Packet:
    if len(raw) < 8:
        raise PacketError('too short')
    identifier, sequence, length = struct.unpack_from('>HHH', raw)
    if length + 1 != len(raw) - 6:
        raise PacketError('wrong length')
    if crc16(raw[:-2]) != struct.unpack('>H', raw[-2:])[0]:
        raise PacketError('wrong CRC')
    if identifier & 0xE800 != 0x0800 or sequence & 0xC000 != 0xC000:
        raise PacketError('not a header of this protocol')  # version 0, secondary header, unsegmented
    return Packet((identifier >> 12) & 1, identifier & 0x07FF, sequence & SEQUENCE_MASK, raw[6:-2])


def telecommand_data(name: str, value=None) -> bytes:
    if name == 'ping':
        return bytes([17, 1])
    if name == 'set_mode':
        return bytes([8, 1, MODES.index(value)])
    if name == 'set_hk_interval':
        return struct.pack('>BBH', 3, 31, value)
    raise ValueError(f'unknown command {name}')


def telecommand(sequence: int, name: str, value=None) -> bytes:
    return encode(Packet(TELECOMMAND, APID, sequence, telecommand_data(name, value)))


def parse_telemetry(packet: Packet) -> dict:
    if len(packet.data) < 6:
        raise PacketError('telemetry without a header')
    service, subtype, time_ms = struct.unpack_from('>BBI', packet.data)
    body = packet.data[6:]
    if (service, subtype) == (3, 25) and len(body) == 19:
        mode, battery, temperature, uptime, accepted, rejected, interval, storage_errors, last_command = (
            struct.unpack('>BHhIHHHHH', body))
        if mode >= len(MODES):
            raise PacketError('unknown mode')
        return {'kind': 'housekeeping', 'time_ms': time_ms, 'mode': MODES[mode], 'battery_mv': battery,
                'temperature_c': temperature / 100, 'uptime_s': uptime, 'accepted': accepted,
                'rejected': rejected, 'hk_interval_ms': interval, 'storage_errors': storage_errors,
                'last_command': None if last_command == NO_SEQUENCE else last_command}
    if service == 1 and subtype in (1, 2, 7, 8) and len(body) == (7 if subtype in (2, 8) else 6):
        apid, request, request_crc = struct.unpack_from('>HHH', body)
        if apid != APID:
            raise PacketError('a report about another application')
        return {'kind': 'verification', 'time_ms': time_ms, 'request': request,
                'request_crc': request_crc, 'stage': 'acceptance' if subtype in (1, 2) else 'completion',
                'failure': FAILURES.get(body[6], 'unknown failure') if subtype in (2, 8) else None}
    raise PacketError(f'unknown telemetry {service},{subtype}')
