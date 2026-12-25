"""The checks of the link test campaign, and proof that it notices a broken spacecraft."""
import os
import xml.etree.ElementTree as ET

import pytest

from campaign.__main__ import main
from campaign import report
from campaign.compare import Execution, contradictions
from campaign.run import HARD_CASES, Case, Result, run
from campaign.system import FLIGHT
from groundstation import ccsds

needs_flight = pytest.mark.skipif('FLIGHT_BIN' not in os.environ and not FLIGHT.exists(),
                                  reason=f'flight binary not found at {FLIGHT}')


def command(sequence, state, name='ping', value=None):
    return {'sequence': sequence, 'name': name, 'value': value, 'state': state}


def execution(sequence, name='ping', value=None, ok=True):
    return Execution(sequence, ccsds.telecommand_data(name, value), ok)


def test_a_consistent_run_has_no_contradictions():
    record = [command(1, 'completed'), command(2, 'unknown'), command(3, 'unknown'),
              command(4, 'rejected', 'set_hk_interval', 100), command(5, 'failed', 'set_mode', 'payload')]
    log = [execution(1), execution(3), execution(5, 'set_mode', 'payload', ok=False)]
    assert contradictions(record, log) == []


@pytest.mark.parametrize('record, log, complaint', [
    ([command(1, 'completed')], [execution(1), execution(1)], 'executed 2 times'),
    ([command(1, 'unknown')], [execution(1), execution(1)], 'executed 2 times'),
    ([command(1, 'completed')], [], 'reported completed but never ran'),
    ([command(1, 'completed')], [execution(1, ok=False)], 'reported completed but failed on board'),
    ([command(1, 'failed')], [execution(1)], 'reported failed but ran'),
    ([command(1, 'rejected')], [execution(1)], 'reported rejected but ran'),
    ([command(1, 'completed')], [execution(1, 'set_mode', 'safe')], 'executed with other content'),
    ([], [execution(9)], 'never sent'),
])
def test_contradictions_are_found(record, log, complaint):
    [found] = contradictions(record, log)
    assert complaint in found


CELL = ['--loss', '0.3', '--corruption', '0.05', '--delay-ms', '20', '--seeds', '1', '--commands', '25',
        '--skip-hard-cases']


@needs_flight
def test_a_campaign_passes_and_writes_both_reports(tmp_path):
    assert main([*CELL, '--out', str(tmp_path)]) == 0
    suite = ET.parse(tmp_path / 'campaign.xml').getroot().find('testsuite')
    assert (suite.get('tests'), suite.get('failures')) == ('1', '0')
    page = (tmp_path / 'campaign.html').read_text()
    assert 'Time to confirmation' in page and 'http' not in page  # self-contained


@needs_flight
def test_a_run_goes_on_through_restarts_of_both_programs():
    result = run(Case(loss=0.2, corruption=0.0, delay_ms=20, ground_restarts=2, flight_reboots=2), seed=1, count=40)
    assert result.problems == []
    newest_first = result.record[:10]  # all issued after the last restart
    assert any(command['state'] == 'completed' for command in newest_first)


def test_hard_cases_get_their_own_table():
    result = Result(HARD_CASES[1], seed=1, record=[{**command(1, 'unknown'), 'attempts': 5}], problems=['it broke'])
    page = report.html([result])
    assert 'Hard cases' in page and 'Sweep' not in page and '4 ground restarts' in page and 'it broke' in page


@needs_flight
def test_the_campaign_catches_a_spacecraft_without_duplicate_detection(tmp_path):
    assert main([*CELL, '--no-duplicate-detection', '--out', str(tmp_path)]) == 1
    failure = ET.parse(tmp_path / 'campaign.xml').getroot().find('testsuite/testcase/failure')
    assert 'executed 2 times' in failure.text or 'executed 3 times' in failure.text
