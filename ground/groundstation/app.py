"""Ground station: UDP on the space side, REST and WebSocket on the operator side."""
import asyncio
import os
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ccsds
from .commands import WINDOW, CommandTracker, NotNow
from .limits import LIMITS, Monitor
from .link_stats import LinkStats
from .store import Store

WEB_BUILD = Path(__file__).resolve().parents[2] / 'web' / 'dist'
HISTORY_SECONDS = 300
CLIENT_BACKLOG = 1000  # events a browser may fall behind before it is dropped


class CommandRequest(BaseModel):
    name: Literal['ping', 'set_mode', 'set_hk_interval']
    value: str | int | None = None

    def encodable(self) -> bool:
        """Only what is needed to build the packet. The spacecraft has the last word on the rest."""
        if self.name == 'ping':
            return self.value is None
        if self.name == 'set_mode':
            return self.value in ccsds.MODES
        return isinstance(self.value, int) and 0 <= self.value <= 0xFFFF


class GroundStation(asyncio.DatagramProtocol):
    def __init__(self, store: Store, uplink: tuple[str, int], timeout: float, max_attempts: int):
        self.store, self.uplink = store, uplink
        self.link = LinkStats()
        self.monitor = Monitor(LIMITS)
        self.clients: set[asyncio.Queue] = set()
        self.transport = None
        for sample in store.housekeeping(time.time() - HISTORY_SECONDS):
            self.monitor.update(sample)
        self.tracker = CommandTracker(
            send=lambda raw: self.transport.sendto(raw, self.uplink),
            timeout=timeout, max_attempts=max_attempts, on_change=self.command_changed)
        self.tracker.restore(store.commands(WINDOW), time.monotonic(), time.time())

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        try:
            packet = ccsds.decode(data)
            if packet.type != ccsds.TELEMETRY or packet.apid != ccsds.APID:
                raise ccsds.PacketError('not telemetry from our spacecraft')
            message = ccsds.parse_telemetry(packet)
        except ccsds.PacketError:
            self.link.damaged += 1
            self.publish('link', self.link.public())
            return
        late = self.link.accept(packet.sequence, message['time_ms'])
        if message['kind'] == 'verification':
            self.tracker.report(message['request'], message['request_crc'], message['stage'], message['failure'],
                                time.monotonic())
        else:
            self.tracker.follow(message['last_command'])
            message.update(received_at=time.time(), late=late)
            self.store.add_housekeeping(message)
            if not late:
                self.publish('housekeeping', message)
                if self.monitor.update(message):
                    self.publish('alarms', self.monitor.active())
        self.publish('link', self.link.public())

    def command_changed(self, command):
        self.store.save_command(command.public())
        self.publish('command', command.public())

    def snapshot(self) -> dict:
        now = time.time()
        return {'time': now, 'link': self.link.public(), 'history': self.store.housekeeping(now - HISTORY_SECONDS),
                'commands': self.store.commands(), 'alarms': self.monitor.active(),
                'limits': {parameter: asdict(limit) for parameter, limit in LIMITS.items()}}

    def subscribe(self) -> asyncio.Queue:
        """Events for one browser: the whole state first, so that nothing falls between the two."""
        events = asyncio.Queue(CLIENT_BACKLOG)
        events.put_nowait({'type': 'state', 'data': self.snapshot()})
        self.clients.add(events)
        return events

    def publish(self, kind: str, data: dict | list) -> None:
        for events in list(self.clients):
            if events.full():
                # A stuck browser. None tells its sender to hang up; it reconnects and gets the state again.
                self.clients.discard(events)
                while not events.empty():
                    events.get_nowait()
                events.put_nowait(None)
            else:
                events.put_nowait({'type': kind, 'data': data})

    async def watch_timeouts(self):
        while True:
            await asyncio.sleep(0.1)
            self.tracker.check_timeouts(time.monotonic())


async def send_events(events: asyncio.Queue, socket: WebSocket) -> None:
    try:
        while (event := await events.get()) is not None:
            await socket.send_json(event)
        await socket.close()
    except WebSocketDisconnect:
        pass  # the receiving side ends the session


def create_app() -> FastAPI:
    env = os.environ.get

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(env('GROUND_DB', 'ground.sqlite3'))
        station = GroundStation(store, ('127.0.0.1', int(env('TC_PORT', '10026'))),
                                float(env('COMMAND_TIMEOUT', '1.0')), int(env('COMMAND_ATTEMPTS', '5')))
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: station, local_addr=('127.0.0.1', int(env('TM_PORT', '10016'))))
        timeouts = asyncio.create_task(station.watch_timeouts())
        app.state.station = station
        yield
        timeouts.cancel()
        transport.close()
        store.close()

    app = FastAPI(title='minisat-link ground station', lifespan=lifespan)

    @app.get('/api/state')
    async def state():
        return app.state.station.snapshot()

    @app.post('/api/commands', status_code=201)
    async def send_command(request: CommandRequest):
        if not request.encodable():
            raise HTTPException(422, f'bad value for {request.name}')
        try:
            command = app.state.station.tracker.issue(request.name, request.value, time.monotonic(), time.time())
        except NotNow as error:
            raise HTTPException(409, str(error))
        return command.public()

    @app.websocket('/api/events')
    async def events(socket: WebSocket):
        station: GroundStation = app.state.station
        await socket.accept()
        queue = station.subscribe()
        sender = asyncio.create_task(send_events(queue, socket))
        try:
            while True:
                await socket.receive_text()  # browsers send nothing, this waits for the end
        except WebSocketDisconnect:
            pass
        finally:
            station.clients.discard(queue)
            sender.cancel()

    if WEB_BUILD.is_dir():
        app.mount('/', StaticFiles(directory=WEB_BUILD, html=True))
    return app
