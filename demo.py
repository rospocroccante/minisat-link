"""Runs the flight process, the lossy link and the ground station until Ctrl+C. Used by `make demo`."""
import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='8000', help='of the dashboard')
    args, link_options = parser.parse_known_args()  # the rest goes to link/lossy_link.py

    commands = {
        'flight': [str(ROOT / 'flight' / 'build' / 'flight'), '--memory', str(ROOT / 'flight' / 'flight.nvm')],
        'link': [sys.executable, str(ROOT / 'link' / 'lossy_link.py'), *link_options],
        'ground': [sys.executable, '-m', 'uvicorn', 'groundstation.app:create_app', '--factory',
                   '--port', args.port, '--log-level', 'warning'],
    }
    env = {'GROUND_DB': str(ROOT / 'ground' / 'ground.sqlite3'), **os.environ}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    processes = {}
    try:
        for name, command in commands.items():
            processes[name] = subprocess.Popen(command, cwd=ROOT / 'ground', env=env)
        print(f'dashboard: http://127.0.0.1:{args.port} (Ctrl+C stops everything)', flush=True)
        while True:
            for name, process in processes.items():
                if process.poll() is not None:
                    print(f'{name} stopped with code {process.returncode}, stopping the rest', file=sys.stderr)
                    return 1
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes.values():
            process.terminate()
        for process in processes.values():
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == '__main__':
    sys.exit(main())
