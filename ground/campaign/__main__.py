"""python -m campaign: sweeps the link, adds the hard cases, checks every run, writes campaign.html and campaign.xml.

Exits with 1 when the ground record and the log of the spacecraft disagree in any run.
"""
import argparse
import itertools
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import report
from .run import HARD_CASES, HARD_COMMANDS, Case, run


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog='campaign', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--loss', type=float, nargs='+', default=[0, 0.1, 0.2, 0.3, 0.4, 0.5])
    parser.add_argument('--corruption', type=float, nargs='+', default=[0, 0.05, 0.1])
    parser.add_argument('--delay-ms', type=int, nargs='+', default=[50, 250, 600])
    parser.add_argument('--seeds', type=int, nargs='+', default=[1, 2, 3])
    parser.add_argument('--commands', type=int, default=40, help='in each run of the sweep')
    parser.add_argument('--skip-sweep', action='store_true', help='run the hard cases only')
    parser.add_argument('--skip-hard-cases', action='store_true', help='run the sweep only')
    parser.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) // 2), help='runs at the same time')
    parser.add_argument('--out', type=Path, default=Path('campaign-report'))
    parser.add_argument('--no-duplicate-detection', action='store_true',
                        help='breaks the spacecraft on purpose: the campaign must fail')
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    plan = []
    if not args.skip_sweep:
        plan += [(Case(*values), args.commands)
                 for values in itertools.product(args.loss, args.corruption, args.delay_ms)]
    if not args.skip_hard_cases:
        plan += [(case, HARD_COMMANDS) for case in HARD_CASES]
    started = time.monotonic()
    results = []
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(run, case, seed, count, not args.no_duplicate_detection)
                   for case, count in plan for seed in args.seeds]
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            print(f'[{len(results)}/{len(futures)}] {report.name(result)}: '
                  f'{"ok" if not result.problems else "; ".join(result.problems)}', flush=True)
    order = [case for case, _ in plan]
    results.sort(key=lambda result: (order.index(result.case), result.seed))
    seconds = time.monotonic() - started
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'campaign.xml').write_text(report.junit(results, seconds))
    (args.out / 'campaign.html').write_text(report.html(results))
    print(report.summary(results))
    print(f'{seconds:.0f} s, reports in {args.out.resolve()}')
    return 1 if any(result.problems for result in results) else 0


if __name__ == '__main__':
    sys.exit(main())
