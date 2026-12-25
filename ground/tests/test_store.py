import pytest

from groundstation.store import Store


@pytest.fixture
def store():
    return Store(':memory:')


def command(sequence, created=0.0, state='sent'):
    return {'sequence': sequence, 'created': created, 'state': state, 'reason': None}


def test_history_is_limited_by_time_but_never_hides_the_last_sample(store):
    for received_at in (100.0, 200.0, 300.0):
        store.add_housekeeping({'received_at': received_at, 'late': False})
    assert [s['received_at'] for s in store.housekeeping(since=150.0)] == [200.0, 300.0]
    assert [s['received_at'] for s in store.housekeeping(since=900.0)] == [300.0]


def test_a_late_sample_is_archived_but_is_not_history(store):
    store.add_housekeeping({'received_at': 100.0, 'late': False})
    store.add_housekeeping({'received_at': 101.0, 'late': True})
    assert [s['received_at'] for s in store.housekeeping(since=0.0)] == [100.0]
    assert store.db.execute('SELECT count(*) FROM housekeeping').fetchone() == (2,)


def test_a_command_is_updated_in_place(store):
    store.save_command(command(5))
    store.save_command(command(5, state='completed'))
    assert store.commands() == [command(5, state='completed')]


def test_a_reused_sequence_count_is_another_command(store):
    store.save_command(command(5, created=1.0))
    store.save_command(command(5, created=2.0))
    assert [c['created'] for c in store.commands()] == [2.0, 1.0]
