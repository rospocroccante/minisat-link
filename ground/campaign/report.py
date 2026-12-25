"""The two reports of a campaign: JUnit XML for the CI, one HTML page for people."""
import xml.etree.ElementTree as ET
from collections import defaultdict
from html import escape
from statistics import mean, median
from typing import Callable, NamedTuple

from .run import HARD_CASES, HOLD_MS, Case, Result

CONFIRMED = ('completed', 'failed', 'rejected')
# One hue from light to dark. Text on the last two steps is white.
RAMP = ('#eef5fe', '#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#1b64be', '#0f4a96')


def name(result: Result) -> str:
    case = result.case
    text = f'loss {case.loss:.0%}, corruption {case.corruption:.0%}, delay {case.delay_ms} ms'
    if case in HARD_CASES:
        text += (f', twice {case.duplication:.0%}, held back {case.reordering:.0%}, '
                 f'{case.ground_restarts} ground restarts, {case.flight_reboots} on-board reboots')
    return f'{text}, seed {result.seed}'


def confirmed(record: list[dict]) -> list[dict]:
    return [command for command in record if command['state'] in CONFIRMED]


def summary(results: list[Result]) -> str:
    record = [command for result in results for command in result.record]
    rejected = sum(command['state'] == 'rejected' for command in record)
    unknown = len(record) - len(confirmed(record))
    return (f'{len(results)} runs, {len(record)} commands, {sum(c["attempts"] for c in record)} telecommand packets '
            f'sent. The spacecraft executed {sum(result.executions for result in results)} commands. The ground has a '
            f'final report for {len(confirmed(record))} ({rejected} of them rejected, so never executed) and marks '
            f'{unknown} as outcome unknown, {sum(result.ran_unconfirmed for result in results)} of which had run. '
            f'Runs where the two records disagree: {sum(bool(result.problems) for result in results)}.')


def junit(results: list[Result], seconds: float) -> str:
    failures = str(sum(bool(result.problems) for result in results))
    root = ET.Element('testsuites')
    suite = ET.SubElement(root, 'testsuite', name='link campaign', tests=str(len(results)), failures=failures,
                          errors='0', skipped='0', time=f'{seconds:.3f}')
    for result in results:
        case = ET.SubElement(suite, 'testcase', classname='campaign', name=name(result), time=f'{result.seconds:.3f}')
        if result.problems:
            failure = ET.SubElement(case, 'failure', message=f'{len(result.problems)} contradictions')
            failure.text = '\n'.join(result.problems)
        ET.SubElement(case, 'system-out').text = summary([result])
    ET.indent(root)
    return ET.tostring(root, encoding='unicode', xml_declaration=True) + '\n'


class Metric(NamedTuple):
    title: str
    explanation: str
    value: Callable[[list[dict]], float | None]
    text: Callable[[float], str]
    best: float
    worst: Callable[[list[float]], float]


METRICS = (
    Metric('Delivery rate', 'Commands with a final report on the ground. The others have an unknown outcome.',
           lambda record: len(confirmed(record)) / len(record) if record else None,
           lambda value: f'{value * 100:.3g}%', 1.0, min),
    Metric('Retries', 'Extra copies sent for each command, on average.',
           lambda record: mean(command['attempts'] - 1 for command in record) if record else None,
           lambda value: f'{value:.2f}', 0.0, max),
    Metric('Time to confirmation', 'From the first copy sent to the final report, median of the confirmed commands.',
           lambda record: median(c['confirmed_after'] for c in confirmed(record)) if confirmed(record) else None,
           lambda value: f'{value:.2f} s', 0.0, max),
)

STYLE = '''
:root { color-scheme: light; }
body { margin: 0 auto; max-width: 1180px; padding: 32px 24px; background: #fff; color: #191919;
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { font-size: 22px; margin: 0 0 8px; }
h2 { font-size: 18px; margin: 36px 0 0; }
h3 { font-size: 15px; margin: 24px 0 0; }
p { margin: 4px 0 12px; max-width: 80ch; }
.verdict { padding: 8px 12px; border: 1px solid #c2c2c2; border-left: 4px solid #0aac23; }
.verdict.failed { border-left-color: #dc3c3d; }
.scale, caption, th { color: #666; font-weight: 400; }
.scale { white-space: nowrap; }
.row { display: flex; flex-wrap: wrap; gap: 24px; }
table { border-collapse: separate; border-spacing: 2px; font-variant-numeric: tabular-nums; }
caption { text-align: left; padding: 0 0 4px 2px; }
th { font-size: 12px; padding: 2px 4px; }
th[scope=row] { text-align: right; }
td { width: 46px; height: 30px; text-align: center; font-size: 12px; padding: 0; }
.cases th { width: 84px; vertical-align: bottom; text-align: right; }
.cases td { text-align: right; padding: 0 4px; border-top: 1px solid #e7e7e7; }
.key { display: inline-block; width: 22px; height: 12px; margin-right: 2px; vertical-align: -1px; }
'''


def grid(metric: Metric, delay_ms: int, cells: dict[Case, list[dict]], worst: float) -> str:
    losses = sorted({case.loss for case in cells})
    head = ''.join(f'<th scope="col">{loss:.0%}</th>' for loss in losses)
    rows = []
    for corruption in sorted({case.corruption for case in cells}):
        row = []
        for loss in losses:
            record = cells[Case(loss, corruption, delay_ms)]
            value = metric.value(record)
            if value is None:
                row.append('<td title="no confirmed command">none</td>')
                continue
            distance = abs(value - metric.best) / abs(worst - metric.best) if worst != metric.best else 0
            step = round(distance * (len(RAMP) - 1))
            ink = '#fff' if step >= len(RAMP) - 2 else '#191919'
            detail = (f'loss {loss:.0%}, corruption {corruption:.0%}, delay {delay_ms} ms: {len(record)} commands, '
                      f'{sum(c["attempts"] for c in record)} packets sent, {len(confirmed(record))} confirmed')
            row.append(f'<td style="background:{RAMP[step]};color:{ink}" title="{escape(detail)}">'
                       f'{metric.text(value)}</td>')
        rows.append(f'<tr><th scope="row">{corruption:.0%}</th>{"".join(row)}</tr>')
    return (f'<table><caption>Delay {delay_ms} ms each way</caption>'
            f'<tr><th></th><th colspan="{len(losses)}">packets lost</th></tr>'
            f'<tr><th>corrupted</th>{head}</tr>{"".join(rows)}</table>')


def heatmaps(results: list[Result]) -> str:
    if not results:
        return ''
    cells = defaultdict(list)
    for result in results:
        cells[result.case] += result.record

    parts = []
    for metric in METRICS:
        values = [value for record in cells.values() if (value := metric.value(record)) is not None]
        worst = metric.worst(values) if values else metric.best
        key = ''.join(f'<span class="key" style="background:{color}"></span>' for color in RAMP)
        parts.append(f'<h3>{metric.title}</h3><p>{metric.explanation} '
                     f'<span class="scale">{metric.text(metric.best)} {key} {metric.text(worst)}</span></p>'
                     f'<div class="row">'
                     + ''.join(grid(metric, delay, cells, worst) for delay in sorted({case.delay_ms for case in cells}))
                     + '</div>')
    seeds = sorted({result.seed for result in results})
    return (f'<h2>Sweep</h2><p>Each cell puts together {len(seeds)} runs (seeds {", ".join(map(str, seeds))}) of '
            f'{len(results[0].record)} commands, with up to {results[0].case.in_flight} in flight. '
            f'Darker is worse.</p>{"".join(parts)}')


def hard_cases(results: list[Result]) -> str:
    if not results:
        return ''
    rows = []
    for case in dict.fromkeys(result.case for result in results):
        runs = [result for result in results if result.case == case]
        record = [command for result in runs for command in result.record]
        cells = (f'{case.loss:.0%}', f'{case.corruption:.0%}', f'{case.delay_ms} ms',
                 f'{case.duplication:.0%}', f'{case.reordering:.0%}', case.ground_restarts,
                 case.flight_reboots, len(runs), len(record), len(record) - len(confirmed(record)),
                 sum(result.ran_unconfirmed for result in runs), sum(bool(result.problems) for result in runs))
        rows.append('<tr>' + ''.join(f'<td>{cell}</td>' for cell in cells) + '</tr>')
    head = ''.join(f'<th scope="col">{title}</th>' for title in (
        'Packets lost', 'Corrupted', 'Average delay', 'Sent twice', 'Held back', 'Ground restarts per run',
        'On-board reboots per run', 'Runs', 'Commands', 'Outcome unknown', 'Unknown, but had run', 'Runs that disagree'))
    return (f'<h2>Hard cases</h2><p>As many commands in flight as the ground allows. Packets held back wait for up to '
            f'{HOLD_MS / 1000:g} s, while newer ones overtake them. The programs are killed and started again during '
            f'the run.</p>'
            f'<table class="cases"><tr>{head}</tr>{"".join(rows)}</table>')


def html(results: list[Result]) -> str:
    problems = [f'{name(result)}: {problem}' for result in results for problem in result.problems]
    listed = ''.join(f'<li>{escape(problem)}</li>' for problem in problems[:50])
    problem_list = f'<ul>{listed}</ul>' if problems else ''
    sweep = heatmaps([result for result in results if result.case not in HARD_CASES])
    hard = hard_cases([result for result in results if result.case in HARD_CASES])
    return f'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Link test campaign</title>
<style>{STYLE}</style>
<h1>Link test campaign</h1>
<p class="verdict{' failed' if problems else ''}">{escape(summary(results))}</p>
{problem_list}
<p>Every run starts the real flight process, the lossy link and the ground station, then compares the ground record
with the log that the flight process wrote. Loss, corruption and delay apply to every packet in both directions, and the
delay varies by half around its average.</p>
{hard}
{sweep}
</html>
'''
