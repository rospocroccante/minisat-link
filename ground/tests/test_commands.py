import pytest

from groundstation import ccsds
from groundstation.commands import WINDOW, CommandTracker, NotNow


def tracker(**options):
    sent = []
    commands = CommandTracker(sent.append, timeout=1.0, max_attempts=3, **options)
    commands.follow(None)  # a new spacecraft
    return commands, sent


def test_retries_send_the_same_bytes_then_the_outcome_is_unknown():
    commands, sent = tracker()
    command = commands.issue('ping', None, now=0.0)
    for now in (0.5, 1.0, 2.0, 3.0, 4.0):
        commands.check_timeouts(now)
    assert len(sent) == 3 and len(set(sent)) == 1
    assert (command.state, command.attempts) == ('unknown', 3)
    assert command.reason == 'no final report from the spacecraft'


def test_acceptance_then_completion():
    commands, sent = tracker()
    command = commands.issue('set_mode', 'nominal', now=0.0)
    commands.report(command.sequence, command.crc, 'acceptance', None, now=0.25)
    assert (command.state, command.acceptance, command.completion) == ('accepted', 'ok', None)
    commands.report(command.sequence, command.crc, 'completion', None, now=0.5)
    assert (command.state, command.acceptance, command.completion) == ('completed', 'ok', 'ok')
    assert command.confirmed_after == 0.5
    commands.check_timeouts(10.0)
    assert len(sent) == 1


def test_accepted_without_completion_is_sent_again_and_ends_unknown():
    commands, sent = tracker()
    command = commands.issue('ping', None, now=0.0)
    commands.report(command.sequence, command.crc, 'acceptance', None, now=0.25)
    for now in (1.0, 2.0, 3.0):
        commands.check_timeouts(now)
    assert len(sent) == 3
    assert (command.state, command.acceptance, command.completion) == ('unknown', 'ok', None)


def test_completion_is_enough_when_acceptance_was_lost():
    commands, _ = tracker()
    command = commands.issue('ping', None, now=0.0)
    commands.report(command.sequence, command.crc, 'completion', None, now=0.5)
    assert (command.state, command.acceptance) == ('completed', 'ok')


def test_refusals_keep_the_reason():
    commands, _ = tracker()
    rejected = commands.issue('set_hk_interval', 100, now=0.0)
    failed = commands.issue('set_mode', 'payload', now=0.0)
    commands.report(rejected.sequence, rejected.crc, 'acceptance', 'bad argument', now=0.5)
    commands.report(failed.sequence, failed.crc, 'completion', 'not allowed in the current state', now=0.5)
    assert (rejected.state, rejected.acceptance, rejected.completion) == ('rejected', 'failed', None)
    assert rejected.reason == 'bad argument'
    assert (failed.state, failed.acceptance, failed.completion) == ('failed', 'ok', 'failed')
    assert failed.reason == 'not allowed in the current state'


def test_repeated_reports_change_nothing():
    changes = []
    commands, _ = tracker(on_change=lambda command: changes.append(command.state))
    command = commands.issue('ping', None, now=0.0)
    for now in (0.1, 0.2, 0.3):
        commands.report(command.sequence, command.crc, 'acceptance', None, now)
        commands.report(command.sequence, command.crc, 'completion', None, now)
    assert changes == ['sent', 'accepted', 'completed']
    assert command.confirmed_after == 0.1


def test_a_report_about_another_command_with_the_same_count_is_ignored():
    commands, _ = tracker()
    command = commands.issue('set_mode', 'nominal', now=0.0)
    other = ccsds.telecommand(command.sequence, 'ping')
    commands.report(command.sequence, ccsds.crc_of(other), 'completion', None, now=0.5)
    assert (command.state, command.acceptance) == ('sent', None)


def test_a_late_report_settles_an_unknown_outcome():
    commands, _ = tracker()
    command = commands.issue('ping', None, now=0.0)
    for now in (1.0, 2.0, 3.0):
        commands.check_timeouts(now)
    commands.report(command.sequence, command.crc, 'completion', None, now=3.5)
    assert (command.state, command.reason, command.confirmed_after) == ('completed', None, 3.5)


def test_a_pending_command_never_leaves_the_memory_of_the_spacecraft():
    commands, sent = tracker()
    oldest = commands.issue('ping', None, now=0.0)
    for _ in range(WINDOW - 1):
        command = commands.issue('ping', None, now=0.0)
        commands.report(command.sequence, command.crc, 'completion', None, now=0.0)
    with pytest.raises(NotNow):
        commands.issue('ping', None, now=0.0)
    assert len(sent) == WINDOW

    commands.report(oldest.sequence, oldest.crc, 'completion', None, now=0.0)
    commands.issue('ping', None, now=0.0)
    assert len(sent) == WINDOW + 1


def test_every_copy_is_on_record_before_it_leaves():
    events = []
    commands = CommandTracker(send=lambda raw: events.append('sent'), timeout=1.0,
                              on_change=lambda command: events.append(command.attempts))
    commands.follow(None)
    commands.issue('ping', None, now=0.0)
    commands.check_timeouts(1.0)
    assert events == [1, 'sent', 2, 'sent']


def test_a_restarted_ground_takes_over_the_open_commands():
    before, _ = tracker()
    confirmed, repeated, pending = [before.issue('ping', None, now=0.0, created=1000.0) for _ in range(3)]
    before.report(confirmed.sequence, confirmed.crc, 'completion', None, now=0.5)
    before.check_timeouts(1.0)
    before.report(repeated.sequence, repeated.crc, 'completion', None, now=1.5)

    sent, changes = [], []
    after = CommandTracker(sent.append, on_change=changes.append)
    after.restore([command.public() for command in (pending, repeated, confirmed)], now=50.0, created_now=1002.0)
    assert [(c.sequence, c.state, c.reason) for c in changes] == [(2, 'unknown', 'the ground station restarted')]
    after.check_timeouts(60.0)
    assert sent == []  # nobody asked this ground station to send it
    with pytest.raises(NotNow):  # the record can be an old one: the spacecraft has to tell first
        after.issue('ping', None, now=60.0)
    after.follow(2)
    assert after.issue('ping', None, now=60.0).sequence == 3

    after.report(pending.sequence, pending.crc, 'completion', None, now=51.0)  # a late report still settles it
    assert (after.commands[2].state, after.commands[2].confirmed_after) == ('completed', 3.0)


def test_a_ground_without_a_record_waits_for_the_count_of_the_spacecraft():
    commands = CommandTracker(lambda raw: None)
    with pytest.raises(NotNow):
        commands.issue('ping', None, now=0.0)
    commands.follow(0x3FFF)
    assert commands.issue('ping', None, now=0.0).sequence == 0


@pytest.mark.parametrize('ours, last_command, expected', [
    (10, 9, 10),        # nothing new
    (10, 3, 10),        # our last commands are still in the link
    (10, None, 10),     # the spacecraft lost its memory
    (10, 200, 201),     # our database is an old one
    (0x3FFE, 5, 6),     # the same, after a wrap
    (2, 0x3FFE, 2),     # the count wrapped, and the last commands are still in the link
])
def test_the_ground_follows_the_spacecraft_only_forward(ours, last_command, expected):
    commands = CommandTracker(lambda raw: None)
    commands.next_sequence = ours
    commands.follow(last_command)
    assert commands.issue('ping', None, now=0.0).sequence == expected


def test_the_spacecraft_never_locks_the_ground_out():
    """The spacecraft takes a count as new when it is 1 to 8191 ahead of the last one: number_of in the flight code."""
    for ours in range(0x4000):
        commands = CommandTracker(lambda raw: None)
        commands.next_sequence = ours
        commands.follow(5000)
        assert 1 <= (commands.next_sequence - 5000) & 0x3FFF <= 8191


def test_sequence_count_wraps():
    commands, _ = tracker()
    commands.next_sequence = 0x3FFF
    assert [commands.issue('ping', None, now=0.0).sequence for _ in range(2)] == [0x3FFF, 0]
