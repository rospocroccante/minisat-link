"""Tracks every telecommand until the spacecraft confirms it, resending it when nothing comes back.

No sockets and no clock in here: the caller passes the time and a send function.
"""
from dataclasses import dataclass, field
from typing import Callable

from . import ccsds

PENDING = ('sent', 'accepted')
WINDOW = 32  # sequence counts the spacecraft still answers for, kRememberedCommands in flight/src/command_memory.hpp


class NotNow(Exception):
    """The ground station cannot send this command yet."""


@dataclass
class Command:
    sequence: int
    name: str
    value: str | int | None
    raw: bytes = field(repr=False)
    created: float  # date, for people
    issued: float  # on the clock that measures the timeouts, like last_sent
    last_sent: float
    attempts: int = 1
    acceptance: str | None = None  # ok, failed, or no report yet
    completion: str | None = None
    reason: str | None = None
    confirmed_after: float | None = None  # seconds from the first copy sent to the final report
    given_up: bool = False

    @property
    def crc(self) -> int:
        return ccsds.crc_of(self.raw)

    @property
    def state(self) -> str:
        if self.completion:
            return 'completed' if self.completion == 'ok' else 'failed'
        if self.acceptance == 'failed':
            return 'rejected'
        if self.given_up:
            return 'unknown'  # it may have been executed or not
        return 'accepted' if self.acceptance else 'sent'

    def public(self) -> dict:
        names = ('sequence', 'name', 'value', 'created', 'attempts', 'state', 'acceptance', 'completion',
                 'reason', 'confirmed_after')
        return {name: getattr(self, name) for name in names}


class CommandTracker:
    """The spacecraft alone makes sure that a command does not run twice. The tracker gives every command its own
    sequence count, resends it, and collects the reports."""

    def __init__(self, send: Callable[[bytes], None], timeout: float = 1.0, max_attempts: int = 5,
                 on_change: Callable[[Command], None] = lambda command: None):
        self.send, self.timeout, self.max_attempts, self.on_change = send, timeout, max_attempts, on_change
        self.commands: dict[int, Command] = {}
        self.next_sequence: int | None = None
        self.heard_spacecraft = False

    def restore(self, records: list[dict], now: float, created_now: float) -> None:
        """Takes over the last commands of a ground station that stopped, newest first as Store.commands() has them.

        The pending ones are not sent again, but a late report still settles them.
        """
        for record in reversed(records):
            pending = record['state'] in PENDING
            command = Command(raw=ccsds.telecommand(record['sequence'], record['name'], record['value']),
                              issued=now - (created_now - record['created']), last_sent=now,
                              given_up=pending or record['state'] == 'unknown',
                              **{name: value for name, value in record.items() if name != 'state'})
            self.commands[command.sequence] = command
            self.next_sequence = (command.sequence + 1) & ccsds.SEQUENCE_MASK
            if pending:
                command.reason = 'the ground station restarted'
                self.on_change(command)

    def follow(self, last_command: int | None) -> None:
        """Goes on after the last count the spacecraft reports, when it is ahead of ours or we have none.

        This is how a ground station with a new or an old database finds counts that the spacecraft accepts.
        """
        self.heard_spacecraft = True
        if last_command is None:
            self.next_sequence = self.next_sequence or 0  # a new spacecraft takes any count
        elif self.next_sequence is None or (
                (last_command - self.next_sequence) & ccsds.SEQUENCE_MASK) <= (ccsds.SEQUENCE_MASK + 1) // 2:
            self.next_sequence = (last_command + 1) & ccsds.SEQUENCE_MASK

    def issue(self, name: str, value, now: float, created: float = 0.0) -> Command:
        if not self.heard_spacecraft:  # our own record can be an old one, with counts that were used since
            raise NotNow('no telemetry yet, so the next sequence count is not known')
        # The spacecraft refuses a count WINDOW behind the newest: a command still being sent must not get there.
        if any(command.state in PENDING and (self.next_sequence - sequence) & ccsds.SEQUENCE_MASK >= WINDOW
               for sequence, command in self.commands.items()):
            raise NotNow('too many commands wait for a report')
        raw = ccsds.telecommand(self.next_sequence, name, value)
        command = Command(self.next_sequence, name, value, raw, created=created, issued=now, last_sent=now)
        self.commands[command.sequence] = command
        self.next_sequence = (command.sequence + 1) & ccsds.SEQUENCE_MASK
        self.on_change(command)  # on record before it leaves: after a restart the count must not be used again
        self.send(raw)
        return command

    def report(self, request: int, request_crc: int, stage: str, failure: str | None, now: float) -> None:
        command = self.commands.get(request)
        if command is None or command.crc != request_crc:
            return  # not ours, or about another command sent under the same count
        if command.completion or command.acceptance == 'failed':
            return  # a repeated report
        outcome = 'failed' if failure else 'ok'
        if stage == 'completion':
            command.acceptance, command.completion = 'ok', outcome  # only accepted commands are executed
        elif command.acceptance != outcome:
            command.acceptance = outcome
        else:
            return
        if command.completion or failure:
            command.reason, command.confirmed_after = failure, now - command.issued
        self.on_change(command)

    def check_timeouts(self, now: float) -> None:
        for command in self.commands.values():
            if command.state not in PENDING or now - command.last_sent < self.timeout:
                continue
            if command.attempts >= self.max_attempts:
                command.given_up, command.reason = True, 'no final report from the spacecraft'
                self.on_change(command)
            else:
                command.attempts += 1
                command.last_sent = now
                self.on_change(command)
                self.send(command.raw)  # same sequence count: the spacecraft will not run it twice
