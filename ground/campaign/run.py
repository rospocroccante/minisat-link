"""One run: one case, one seed, a fixed list of commands."""
import random
import tempfile
import time
import urllib.error
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from groundstation.store import Store

from .compare import contradictions, read_log
from .system import System, wait_for

PENDING = ('sent', 'accepted')


@dataclass(frozen=True)
class Case:
    loss: float
    corruption: float
    delay_ms: int  # average, each packet gets from half to one and a half times this
    duplication: float = 0.0
    reordering: float = 0.0  # packets held back for up to HOLD_MS, so that newer ones overtake them
    in_flight: int = 8  # commands pending at the same time, when the ground allows as many
    ground_restarts: int = 0
    flight_reboots: int = 0


HOLD_MS = 4500
HARD_COMMANDS = 200
_BAD = {'delay_ms': 50, 'duplication': 0.2, 'reordering': 0.2, 'in_flight': 32}
HARD_CASES = (
    # No loss: many commands per second, so that dozens of newer ones overtake a copy held back.
    Case(0.0, 0.0, 50, duplication=0.5, reordering=0.05, in_flight=32),
    # The programs are killed, not asked to stop.
    Case(0.1, 0.0, **_BAD, ground_restarts=4),
    Case(0.1, 0.0, **_BAD, flight_reboots=4),
    Case(0.1, 0.0, **_BAD, ground_restarts=4, flight_reboots=4),
    Case(0.3, 0.05, **_BAD, ground_restarts=4, flight_reboots=4),
)


@dataclass
class Result:
    case: Case
    seed: int
    seconds: float = 0.0
    record: list[dict] = field(default_factory=list)  # the commands as the ground knows them
    executions: int = 0
    ran_unconfirmed: int = 0  # executed on board, but the ground never heard of it
    problems: list[str] = field(default_factory=list)


def commands(count: int) -> list[tuple]:
    """Valid commands that change something on board, and one that the spacecraft must reject."""
    pattern = [('set_mode', 'nominal'), ('ping', None), ('set_mode', 'safe'), ('set_hk_interval', 1000),
               ('set_hk_interval', 100)]
    return [pattern[number % len(pattern)] for number in range(count)]


def restarts(case: Case, count: int) -> dict[int, list[str]]:
    """Which programs to kill and start again after how many commands."""
    schedule = defaultdict(list)
    for program, times in (('ground', case.ground_restarts), ('flight', case.flight_reboots)):
        for number in range(times):
            schedule[(number + 1) * count // (times + 1)].append(program)
    return schedule


def run(case: Case, seed: int, count: int, detect_duplicates: bool = True) -> Result:
    started = time.monotonic()
    result = Result(case, seed)
    with tempfile.TemporaryDirectory() as folder:
        options = {'loss': case.loss, 'corrupt': case.corruption, 'delay-ms': case.delay_ms,
                   'duplicate': case.duplication, 'reorder': case.reordering, 'hold-ms': HOLD_MS, 'seed': seed}
        flight_options = () if detect_duplicates else ('--no-duplicate-detection',)
        try:
            with System(Path(folder), options, flight_options=flight_options) as system:
                def room(limit: int) -> bool:
                    pending = sum(command['state'] in PENDING for command in system.state()['commands'])
                    return pending < limit

                schedule = restarts(case, count)
                rng = random.Random(seed)
                for number, (name, value) in enumerate(commands(count)):
                    for program in schedule[number]:
                        # Some copies of the last commands have arrived by then, and others are under way.
                        time.sleep(rng.uniform(0, 3 * case.delay_ms / 1000))
                        system.restart(program)
                    wait_for(lambda: room(case.in_flight))
                    wait_for(lambda: accepted_by_ground(system, name, value))
                wait_for(lambda: room(1))
                # Copies still in the link may reach the spacecraft.
                time.sleep((1.5 * case.delay_ms + (HOLD_MS if case.reordering else 0)) / 1000 + 0.2)
            store = Store(str(system.database))
            result.record = store.commands(limit=count)
            store.close()
            log = read_log(system.log)
            result.executions = len(log)
            executed = {execution.sequence for execution in log}
            result.ran_unconfirmed = sum(command['state'] == 'unknown' and command['sequence'] in executed
                                         for command in result.record)
            result.problems = contradictions(result.record, log)
            if len(result.record) != count:
                result.problems.append(f'{count} commands issued, {len(result.record)} in the ground record')
        except (OSError, ValueError) as error:  # a run that breaks is a failed run, the campaign goes on
            result.problems.append(f'the run did not finish: {error}')
    result.seconds = time.monotonic() - started
    return result


def accepted_by_ground(system: System, name: str, value) -> bool:
    try:
        system.send(name, value)
    except urllib.error.HTTPError as error:
        if error.code == 409:  # an old command still waits for its report, or no telemetry yet
            return False
        raise
    return True
