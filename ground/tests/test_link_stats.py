from groundstation.link_stats import LinkStats


def feed(stats, *packets):
    for sequence, time_ms in packets:
        stats.accept(sequence, time_ms)
    return stats.public()['missing']


def test_gaps_are_counted():
    assert feed(LinkStats(), (0, 0), (1, 1000), (4, 4000)) == 2


def test_a_late_packet_was_not_lost():
    assert feed(LinkStats(), (0, 0), (2, 2000), (1, 1000)) == 0


def test_late_packets_are_recognised():
    stats = LinkStats()
    assert [stats.accept(*packet) for packet in ((0, 0), (2, 2000), (1, 1000), (3, 3000))] == [
        False, False, True, False]


def test_the_counter_wraps_without_false_losses():
    assert feed(LinkStats(), (16382, 0), (16383, 1000), (0, 2000), (1, 3000)) == 0


def test_a_spacecraft_restart_is_not_a_loss():
    stats = LinkStats()
    assert feed(stats, (9000, 500_000), (9001, 501_000), (0, 20), (1, 1020)) == 0
    assert feed(stats, (3, 3020)) == 1


def test_quality_covers_the_recent_packets():
    stats = LinkStats()
    assert stats.public()['quality'] is None
    feed(stats, (0, 0), (1, 100), (3, 300))
    assert stats.public()['quality'] == 0.75
    feed(stats, *((n, n * 100) for n in range(4, 200)))
    assert stats.public()['quality'] == 1.0


def test_an_old_gap_is_forgotten_when_the_counter_comes_round():
    stats = LinkStats()
    feed(stats, *((n & 0x3FFF, n * 100) for n in range(0x4000 + 50) if n != 10))
    assert stats.public() == {'received': 0x4000 + 49, 'missing': 1, 'damaged': 0, 'quality': 1.0}


def test_a_second_copy_does_not_count():
    stats = LinkStats()
    assert [stats.accept(*packet) for packet in ((0, 0), (0, 0), (1, 1000), (0, 0))] == [False, True, False, True]
    assert (stats.received, stats.missing) == (2, 0)
