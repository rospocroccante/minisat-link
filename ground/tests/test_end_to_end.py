"""Flight binary, lossy link and ground station together, as separate processes.

Needs the flight build (make build). Skipped when the binary is not there, unless FLIGHT_BIN asks for it.
"""
import os
import urllib.error

import pytest

from campaign.system import FLIGHT, System, wait_for

pytestmark = pytest.mark.skipif('FLIGHT_BIN' not in os.environ and not FLIGHT.exists(),
                                reason=f'flight binary not found at {FLIGHT}')


@pytest.fixture
def system(tmp_path):
    link = {'loss': 0.3, 'corrupt': 0.1, 'delay-ms': 20, 'seed': 1}
    with System(tmp_path, link, ground_env={'COMMAND_TIMEOUT': '0.2', 'COMMAND_ATTEMPTS': '40'}) as system:
        yield system


def run(system, name, value=None):
    """Sends a command and waits for its final state."""
    sequence = system.send(name, value)['sequence']

    def final():
        command = next(c for c in system.state()['commands'] if c['sequence'] == sequence)
        return command if command['state'] not in ('sent', 'accepted') else None

    return wait_for(final)


def test_commands_run_exactly_once_over_a_bad_link(system):
    results = [run(system, 'set_mode', mode) for mode in ['nominal', 'payload', 'nominal', 'safe'] * 3]
    assert [r['state'] for r in results] == ['completed'] * len(results)
    assert any(r['attempts'] > 1 for r in results), 'the link lost nothing, the test proves nothing'

    def latest():
        sample = system.state()['history'][-1]
        return sample if sample['accepted'] >= len(results) else None

    # The spacecraft counted each command once, however many times it was sent.
    assert wait_for(latest)['accepted'] == len(results)
    assert system.state()['link']['missing'] > 0


def test_the_spacecraft_has_the_last_word(system):
    refused = run(system, 'set_mode', 'payload')  # not allowed straight from safe mode
    assert (refused['state'], refused['reason']) == ('failed', 'not allowed in the current state')
    rejected = run(system, 'set_hk_interval', 100)
    assert (rejected['state'], rejected['reason']) == ('rejected', 'bad argument')
    with pytest.raises(urllib.error.HTTPError) as error:
        system.send('set_mode', 'warp')
    assert error.value.code == 422
