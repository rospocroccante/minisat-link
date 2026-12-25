"""A command runs at most once: the real flight program, and the ground station code in front of it.

The tests play the link and the clock. They decide which packet arrives and when, so every run is the same.
"""
import os
import select
import socket
import subprocess
import time
from collections import deque
from types import SimpleNamespace

import pytest

from campaign.compare import read_log
from campaign.system import FLIGHT, free_ports
from groundstation import app as ground_app
from groundstation import ccsds
from groundstation.commands import WINDOW, NotNow
from groundstation.store import Store

pytestmark = pytest.mark.skipif('FLIGHT_BIN' not in os.environ and not FLIGHT.exists(),
                                reason=f'flight binary not found at {FLIGHT}')


class Spacecraft:
    """The flight program, one packet at a time."""

    def __init__(self, folder):
        self.log = folder / 'flight.csv'
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 0))
        self.socket.settimeout(5)
        self.port = free_ports(socket.SOCK_DGRAM, 1)[0]
        self.command_line = [str(FLIGHT), '--tc-port', str(self.port),
                             '--tm-port', str(self.socket.getsockname()[1]), '--log', str(self.log),
                             '--memory', str(folder / 'flight.nvm')]
        self.boot()

    def boot(self):
        self.process = subprocess.Popen(self.command_line, stdout=subprocess.DEVNULL)
        self.first_telemetry = self.socket.recv(2048)  # it is ready for commands

    def stop(self):
        self.process.kill()
        self.process.wait()
        while select.select([self.socket], [], [], 0)[0]:
            self.socket.recv(2048)  # telemetry nobody read

    def deliver(self, raw):
        self.socket.sendto(raw, ('127.0.0.1', self.port))

    def receive(self, raw):
        """Delivers one telecommand and returns the packets that report on it."""
        request = ccsds.decode(raw).sequence
        self.deliver(raw)
        reports, deadline = [], time.monotonic() + 5
        while time.monotonic() < deadline:  # telemetry goes on, so the timeout of the socket is not enough
            packet = self.socket.recv(2048)
            message = ccsds.parse_telemetry(ccsds.decode(packet))
            if message['kind'] == 'verification' and message['request'] == request:
                reports.append(packet)
                if message['stage'] == 'completion':
                    return reports
        pytest.fail(f'no completion report for command {request}')

    def executions(self, sequence):
        return sum(execution.sequence == sequence for execution in read_log(self.log))


@pytest.fixture
def spacecraft(tmp_path):
    spacecraft = Spacecraft(tmp_path)
    yield spacecraft
    spacecraft.stop()
    spacecraft.socket.close()


NEWER = range(1, WINDOW + 1)
ARRIVALS = {
    # Sent once and confirmed. The link then delivers a second copy, after 32 newer commands.
    'a second copy of a confirmed command': [0, *NEWER, 0],
    # Command 31 overtakes the older ones, its report gets lost, and the ground sends it again.
    'a retry of a command that overtook others': [31, *range(31), *range(32, 63), 31],
}


def runs_with_the_first_rule(arrivals, count):
    """The first version of the spacecraft recognised the last 32 commands in the order they arrived."""
    memory, runs = deque(maxlen=32), 0
    for arrived in arrivals:
        if arrived not in memory:
            memory.append(arrived)
            runs += arrived == count
    return runs


@pytest.mark.parametrize('arrivals', ARRIVALS.values(), ids=ARRIVALS.keys())
def test_no_order_of_arrival_runs_a_command_twice(spacecraft, arrivals):
    *others, repeated = arrivals
    for count in others:
        spacecraft.receive(ccsds.telecommand(count, 'ping'))
    spacecraft.deliver(ccsds.telecommand(repeated, 'ping'))
    spacecraft.receive(ccsds.telecommand(100, 'ping'))  # answered, so the one before it was handled too

    assert [spacecraft.executions(count) for count in others] == [1] * len(others)
    assert runs_with_the_first_rule(arrivals, repeated) == 2


def test_the_spacecraft_recognises_a_command_after_a_reboot(spacecraft):
    ping, nominal = ccsds.telecommand(1, 'ping'), ccsds.telecommand(2, 'set_mode', 'nominal')
    assert len(spacecraft.receive(ping)) == len(spacecraft.receive(nominal)) == 2
    spacecraft.stop()
    spacecraft.boot()
    assert len(spacecraft.receive(ping)) == len(spacecraft.receive(nominal)) == 2  # reported again, not run again
    assert (spacecraft.executions(1), spacecraft.executions(2)) == (1, 1)


def start_ground(database, uplink):
    """A ground station that puts what it sends in a list."""
    station = ground_app.GroundStation(Store(str(database)), ('127.0.0.1', 9), timeout=1.0, max_attempts=5)
    station.connection_made(SimpleNamespace(sendto=lambda raw, address: uplink.append(raw)))
    return station


def issue_and_confirm(station, spacecraft, uplink):
    command = station.tracker.issue('ping', None, now=0.0)
    for report in spacecraft.receive(uplink.pop()):
        station.datagram_received(report, None)
    assert command.state == 'completed' and spacecraft.executions(command.sequence) == 1
    return command.sequence


def test_a_ground_restart_with_a_copy_in_the_link(spacecraft, tmp_path):
    uplink = []
    station = start_ground(tmp_path / 'ground.sqlite3', uplink)
    station.datagram_received(spacecraft.first_telemetry, None)
    command = station.tracker.issue('ping', None, now=0.0)
    in_the_link = uplink.pop()
    station.store.close()

    station = start_ground(tmp_path / 'ground.sqlite3', uplink)
    station.datagram_received(spacecraft.first_telemetry, None)
    assert issue_and_confirm(station, spacecraft, uplink) == command.sequence + 1  # the count was not used again
    for report in spacecraft.receive(in_the_link):
        station.datagram_received(report, None)
    assert spacecraft.executions(command.sequence) == 1
    assert station.store.commands()[-1]['state'] == 'completed'  # the late report still settles it


@pytest.mark.parametrize('database', ['new', 'old'])
def test_a_ground_station_with_a_new_or_old_database_finds_the_count(spacecraft, tmp_path, database):
    uplink = []
    path = tmp_path / 'ground.sqlite3'
    if database == 'old':
        station = start_ground(path, uplink)
        station.datagram_received(spacecraft.first_telemetry, None)
        issue_and_confirm(station, spacecraft, uplink)
        station.store.close()
    spacecraft.receive(ccsds.telecommand(1, 'ping'))  # from another ground station
    spacecraft.receive(ccsds.telecommand(8000, 'ping'))
    spacecraft.stop()
    spacecraft.boot()

    station = start_ground(path, uplink)
    with pytest.raises(NotNow):
        station.tracker.issue('ping', None, now=0.0)
    station.datagram_received(spacecraft.first_telemetry, None)
    assert issue_and_confirm(station, spacecraft, uplink) == 8001


def test_a_report_to_another_ground_station_confirms_nothing(spacecraft, tmp_path):
    uplink = []
    station = start_ground(tmp_path / 'ground.sqlite3', uplink)
    station.datagram_received(spacecraft.first_telemetry, None)
    command = station.tracker.issue('set_mode', 'nominal', now=0.0)
    for report in spacecraft.receive(ccsds.telecommand(command.sequence, 'ping')):
        station.datagram_received(report, None)
    assert command.state == 'sent'
