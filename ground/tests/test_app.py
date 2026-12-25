"""The HTTP and WebSocket side, with a fake spacecraft on a real UDP socket."""
import socket
import struct
import time

import pytest
from fastapi.testclient import TestClient

from groundstation import app as ground_app
from groundstation import ccsds
from groundstation.commands import WINDOW


class FakeSpacecraft:
    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 0))
        self.socket.settimeout(5)
        self.port = self.socket.getsockname()[1]
        self.ground = None
        self.sequence = 0

    def send(self, service, subtype, body):
        data = struct.pack('>BBI', service, subtype, self.sequence * 1000) + body
        self.socket.sendto(ccsds.encode(ccsds.Packet(ccsds.TELEMETRY, ccsds.APID, self.sequence, data)), self.ground)
        self.sequence += 1

    def housekeeping(self, battery_mv=7900, storage_errors=0, last_command=0xFFFF):
        self.send(3, 25, struct.pack('>BHhIHHHHH', 1, battery_mv, 2100, 42, 3, 1, 1000,
                                       storage_errors, last_command))


@pytest.fixture
def spacecraft():
    fake = FakeSpacecraft()
    yield fake
    fake.socket.close()


@pytest.fixture
def client(spacecraft, tmp_path, monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(('127.0.0.1', 0))
        spacecraft.ground = probe.getsockname()
    monkeypatch.setenv('GROUND_DB', str(tmp_path / 'ground.sqlite3'))
    monkeypatch.setenv('TM_PORT', str(spacecraft.ground[1]))
    monkeypatch.setenv('TC_PORT', str(spacecraft.port))
    with TestClient(ground_app.create_app()) as client:
        yield client


def next_of(events, kind):
    while (event := events.receive_json())['type'] != kind:
        pass
    return event['data']


def test_a_browser_gets_the_state_and_then_what_changes(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        first = events.receive_json()
        assert first['type'] == 'state'
        assert first['data'].keys() == client.get('/api/state').json().keys() == {
            'time', 'link', 'history', 'commands', 'alarms', 'limits'}

        spacecraft.housekeeping()
        sample = next_of(events, 'housekeeping')
        assert (sample['mode'], sample['battery_mv']) == ('nominal', 7900)
        assert next_of(events, 'link')['received'] == 1


def test_a_command_goes_out_and_its_report_comes_back(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        assert client.post('/api/commands', json={'name': 'ping'}).status_code == 409  # no telemetry yet
        spacecraft.housekeeping(last_command=41)
        next_of(events, 'housekeeping')
        issued = client.post('/api/commands', json={'name': 'set_mode', 'value': 'nominal'})
        assert issued.status_code == 201
        sequence = issued.json()['sequence']
        assert sequence == 42
        assert abs(issued.json()['created'] - time.time()) < 5  # a date, for the log
        raw = spacecraft.socket.recv(2048)
        assert ccsds.decode(raw) == ccsds.Packet(
            ccsds.TELECOMMAND, ccsds.APID, sequence, bytes([8, 1, 1]))

        spacecraft.send(1, 7, struct.pack('>HHH', ccsds.APID, sequence, ccsds.crc_of(raw)))
        assert next_of(events, 'command')['state'] == 'sent'
        assert next_of(events, 'command')['state'] == 'completed'


def test_a_low_battery_raises_an_alarm_and_a_good_one_clears_it(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        spacecraft.housekeeping(battery_mv=7000)
        [alarm] = next_of(events, 'alarms')
        assert (alarm['parameter'], alarm['level'], alarm['limit']) == ('battery_mv', 'warning', 7200)
        assert client.get('/api/state').json()['alarms'] == [alarm]
        spacecraft.housekeeping(battery_mv=7900)
        assert next_of(events, 'alarms') == []


def test_failing_storage_on_board_raises_an_alarm(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        spacecraft.housekeeping(storage_errors=1)
        [alarm] = next_of(events, 'alarms')
        assert (alarm['parameter'], alarm['level']) == ('storage_errors', 'critical')


def test_a_late_sample_does_not_replace_the_current_one(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        spacecraft.housekeeping()
        spacecraft.sequence = 2
        spacecraft.housekeeping()
        spacecraft.sequence = 1
        spacecraft.housekeeping(battery_mv=6000)
        while next_of(events, 'link')['received'] < 3:
            pass
        state = client.get('/api/state').json()
        assert [sample['battery_mv'] for sample in state['history']] == [7900, 7900]
        assert state['alarms'] == []


def test_a_damaged_packet_is_counted_and_nothing_else(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        spacecraft.socket.sendto(b'noise that is not a packet', spacecraft.ground)
        assert next_of(events, 'link') == {'received': 0, 'missing': 0, 'damaged': 1, 'quality': None}
    assert client.get('/api/state').json()['history'] == []


@pytest.mark.parametrize('command', [
    {'name': 'self_destruct'}, {'name': 'set_mode', 'value': 'warp'}, {'name': 'set_mode'},
    {'name': 'set_hk_interval', 'value': 70000}, {'name': 'set_hk_interval', 'value': 'fast'},
    {'name': 'ping', 'value': 1}])
def test_what_cannot_be_encoded_is_refused(client, command):
    assert client.post('/api/commands', json=command).status_code == 422


def test_too_many_pending_commands_are_refused(client, spacecraft):
    with client.websocket_connect('/api/events') as events:
        spacecraft.housekeeping()
        next_of(events, 'housekeeping')
    codes = [client.post('/api/commands', json={'name': 'ping'}).status_code for _ in range(WINDOW + 1)]
    assert codes == [201] * WINDOW + [409]


def test_a_stuck_browser_is_dropped_and_the_others_go_on(monkeypatch):
    monkeypatch.setattr(ground_app, 'CLIENT_BACKLOG', 3)
    station = ground_app.GroundStation(ground_app.Store(':memory:'), ('127.0.0.1', 9), timeout=1.0, max_attempts=1)
    stuck, healthy = station.subscribe(), station.subscribe()
    received = []
    for number in range(5):
        station.publish('link', {'number': number})
        while not healthy.empty():
            received.append(healthy.get_nowait()['type'])
    assert received == ['state'] + ['link'] * 5
    assert stuck.get_nowait() is None  # hang up: the browser reconnects and starts from a fresh state
    assert station.clients == {healthy}
