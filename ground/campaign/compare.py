"""Compares what the ground believes with what the spacecraft wrote in its own log."""
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from groundstation import ccsds


class Execution(NamedTuple):
    sequence: int
    command: bytes  # service, subtype and arguments
    ok: bool


def read_log(path: Path) -> list[Execution]:
    """The file written by flight --log, described in flight/src/main.cpp."""
    executions = []
    for line in path.read_text().splitlines():
        _, sequence, command, result = line.split(',')
        executions.append(Execution(int(sequence), bytes.fromhex(command), result == '0'))
    return executions


def contradictions(record: list[dict], log: list[Execution]) -> list[str]:
    """Every point where the two disagree. An unknown outcome is no claim, so it cannot be wrong."""
    runs = defaultdict(list)
    for execution in log:
        runs[execution.sequence].append(execution)

    found = []
    for command in record:
        label = f"command {command['sequence']} ({command['name']} {command['value']})"
        state, executions = command['state'], runs.pop(command['sequence'], [])
        if len(executions) > 1:
            found.append(f'{label} was executed {len(executions)} times')
        elif not executions:
            if state in ('completed', 'failed'):
                found.append(f'{label} was reported {state} but never ran')
        elif executions[0].command != ccsds.telecommand_data(command['name'], command['value']):
            found.append(f'{label} was executed with other content')
        elif state == 'completed' and not executions[0].ok:
            found.append(f'{label} was reported completed but failed on board')
        elif state in ('failed', 'rejected') and executions[0].ok:
            found.append(f'{label} was reported {state} but ran')
    found += [f'command {sequence} was executed but never sent' for sequence in runs]
    return found
