"""SQLite archive of housekeeping telemetry and telecommands."""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS housekeeping (received REAL NOT NULL, late INTEGER NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS housekeeping_received ON housekeeping (received);
CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY, sequence INTEGER NOT NULL, created REAL NOT NULL, data TEXT NOT NULL,
    UNIQUE (sequence, created));
"""


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def add_housekeeping(self, sample: dict) -> None:
        with self.db:
            self.db.execute('INSERT INTO housekeeping VALUES (?, ?, ?)',
                            (sample['received_at'], sample['late'], json.dumps(sample)))

    def housekeeping(self, since: float) -> list[dict]:
        """Samples received from then on, or just the last one when they are all older. Late ones are left out."""
        rows = self.db.execute(
            'SELECT data FROM housekeeping WHERE NOT late'
            ' AND received >= min(?, (SELECT max(received) FROM housekeeping WHERE NOT late))'
            ' ORDER BY received', (since,))
        return [json.loads(data) for (data,) in rows]

    def save_command(self, command: dict) -> None:
        with self.db:
            self.db.execute(
                'INSERT INTO commands (sequence, created, data) VALUES (?, ?, ?)'
                ' ON CONFLICT (sequence, created) DO UPDATE SET data = excluded.data',
                (command['sequence'], command['created'], json.dumps(command)))

    def commands(self, limit: int = 50) -> list[dict]:
        rows = self.db.execute('SELECT data FROM commands ORDER BY id DESC LIMIT ?', (limit,))
        return [json.loads(data) for (data,) in rows]
