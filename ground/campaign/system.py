"""Flight process, lossy link and ground station as separate processes on free ports."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLIGHT = Path(os.environ.get('FLIGHT_BIN', ROOT / 'flight' / 'build' / 'flight'))


def free_ports(kind: socket.SocketKind, count: int) -> list[int]:
    probes = [socket.socket(socket.AF_INET, kind) for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(('127.0.0.1', 0))
        return [probe.getsockname()[1] for probe in probes]
    finally:
        for probe in probes:
            probe.close()


def wait_for(probe, timeout: float = 30.0):
    """Calls probe until it returns something true. An unreachable ground station counts as not yet."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = probe()
        except (urllib.error.URLError, ConnectionError):
            result = None
        if result:
            return result
        time.sleep(0.05)
    raise TimeoutError('nothing happened in time')


class System:
    def __init__(self, folder: Path, link: dict, ground_env: dict | None = None, flight_options: tuple = ()):
        self.log, self.database = folder / 'flight.csv', folder / 'ground.sqlite3'
        flight_tc, link_tm, link_tc, ground_tm = map(str, free_ports(socket.SOCK_DGRAM, 4))
        [http] = map(str, free_ports(socket.SOCK_STREAM, 1))
        self.url = f'http://127.0.0.1:{http}'
        link_options = [text for name, value in link.items() for text in (f'--{name}', str(value))]
        self._commands = {
            'flight': [str(FLIGHT), '--tc-port', flight_tc, '--tm-port', link_tm, '--log', str(self.log),
                       '--memory', str(folder / 'flight.nvm'), *flight_options],
            'link': [sys.executable, str(ROOT / 'link' / 'lossy_link.py'), *link_options, '--tm-in', link_tm,
                     '--ground-port', ground_tm, '--tc-in', link_tc, '--flight-port', flight_tc],
            'ground': [sys.executable, '-m', 'uvicorn', 'groundstation.app:create_app', '--factory', '--port', http,
                       '--log-level', 'warning'],
        }
        self._env = {**os.environ, 'TM_PORT': ground_tm, 'TC_PORT': link_tc, 'GROUND_DB': str(self.database),
                     **(ground_env or {})}
        self._processes: dict[str, subprocess.Popen] = {}

    def __enter__(self):
        try:
            for program in self._commands:
                self._start(program)
            wait_for(lambda: self.state()['history'])  # telemetry on the ground: all three are up
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        for process in self._processes.values():
            process.terminate()
        for process in self._processes.values():
            process.wait(timeout=10)

    def _start(self, program: str) -> None:
        self._processes[program] = subprocess.Popen(self._commands[program], cwd=ROOT / 'ground', env=self._env,
                                                    stdout=subprocess.DEVNULL)

    def restart(self, program: str) -> None:
        """Kills a program, with no chance to put anything in order, and starts it again on the same files."""
        self._processes[program].kill()
        self._processes[program].wait()
        self._start(program)
        wait_for(self.state)

    def state(self) -> dict:
        with urllib.request.urlopen(f'{self.url}/api/state', timeout=5) as response:
            return json.load(response)

    def send(self, name: str, value=None) -> dict:
        body = json.dumps({'name': name, 'value': value}).encode()
        request = urllib.request.Request(f'{self.url}/api/commands', body, {'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)
