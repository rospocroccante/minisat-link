from groundstation.limits import Limit, Monitor

BATTERY = {'battery_mv': Limit(critical_low=6900, warning_low=7200)}


def sample(received_at, battery_mv):
    return {'received_at': received_at, 'battery_mv': battery_mv}


def test_levels_on_both_sides():
    limit = Limit(critical_low=-10, warning_low=0, warning_high=35, critical_high=45)
    assert [limit.check(value) for value in (-11, -10, -0.1, 0, 35, 35.1, 45.1)] == [
        ('critical', -10), ('warning', 0), ('warning', 0), None, None, ('warning', 35), ('critical', 45)]


def test_an_alarm_keeps_the_time_it_started_and_reports_only_changes():
    monitor = Monitor(BATTERY)
    assert monitor.update(sample(1.0, 7300)) is False
    assert monitor.update(sample(2.0, 7100)) is True
    assert monitor.update(sample(3.0, 7050)) is False
    assert monitor.active() == [{'parameter': 'battery_mv', 'level': 'warning', 'limit': 7200, 'since': 2.0}]


def test_an_alarm_gets_worse_and_then_clears():
    monitor = Monitor(BATTERY)
    monitor.update(sample(1.0, 7100))
    assert monitor.update(sample(2.0, 6800)) is True
    assert monitor.active() == [{'parameter': 'battery_mv', 'level': 'critical', 'limit': 6900, 'since': 2.0}]
    assert monitor.update(sample(3.0, 7200)) is True
    assert monitor.active() == []
