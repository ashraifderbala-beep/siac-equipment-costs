import sqlite3
import tempfile
import unittest
from pathlib import Path

import db
from migrate_sqlite_to_postgres import (
    _hash_cursor,
    _normalize_value,
    _source_snapshot,
)


class DictRow(dict):
    def __init__(self, values):
        self.values_by_index = tuple(values)
        super().__init__((str(index), value) for index, value in enumerate(values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self.values_by_index[key]
        return super().__getitem__(key)


class SequenceCursor:
    def __init__(self, rows):
        self.rows = iter(rows)

    def fetchmany(self, size):
        batch = []
        for _ in range(size):
            try:
                batch.append(next(self.rows))
            except StopIteration:
                break
        return batch


class RecordingCursor:
    def __init__(self):
        self.query = None
        self.parameters = None

    def executemany(self, query, parameters):
        self.query = query
        self.parameters = parameters
        return self


class RecordingConnection:
    def __init__(self):
        self.recording_cursor = RecordingCursor()

    def cursor(self):
        return self.recording_cursor


class MigrationTests(unittest.TestCase):
    def test_postgres_batch_adapter_translates_placeholders(self):
        raw_connection = RecordingConnection()
        adapter = db.PostgresConnection(raw_connection)
        parameters = [(1, "one"), (2, "two")]

        adapter.executemany("INSERT INTO sample VALUES (?, ?)", parameters)

        self.assertEqual(
            raw_connection.recording_cursor.query,
            "INSERT INTO sample VALUES (%s, %s)",
        )
        self.assertEqual(raw_connection.recording_cursor.parameters, parameters)

    def test_row_hash_matches_sqlite_and_mapping_rows(self):
        sqlite_connection = sqlite3.connect(":memory:")
        sqlite_connection.execute("CREATE TABLE sample(id INTEGER, amount REAL)")
        sqlite_connection.executemany(
            "INSERT INTO sample VALUES(?, ?)", [(1, 1.0), (2, 2.5)]
        )
        sqlite_cursor = sqlite_connection.execute(
            "SELECT id,amount FROM sample ORDER BY id"
        )
        postgres_cursor = SequenceCursor(
            [DictRow((1, 1.0)), DictRow((2, 2.5))]
        )
        self.assertEqual(_hash_cursor(sqlite_cursor), _hash_cursor(postgres_cursor))
        self.assertEqual(_normalize_value(1), _normalize_value(1.0))
        sqlite_connection.close()

    def test_source_snapshot_reads_expected_app_tables_without_changes(self):
        old_path = db.DB_PATH
        old_postgres_setting = db.IS_POSTGRES
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                db.DB_PATH = Path(temp_dir) / "source.db"
                db.IS_POSTGRES = False
                db.init_db(seed_default_admin=False)
                writable = sqlite3.connect(db.DB_PATH)
                writable.execute(
                    "INSERT INTO projects(id,name,source) VALUES(1,'Project A','manual')"
                )
                writable.commit()
                writable.close()

                source = sqlite3.connect(
                    db.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True
                )
                source.row_factory = sqlite3.Row
                before = source.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
                snapshot = _source_snapshot(source)
                after = source.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
                source.close()

                self.assertEqual(snapshot["projects"]["count"], 1)
                self.assertEqual(before, after)
                self.assertEqual(len(snapshot), 9)
        finally:
            db.DB_PATH = old_path
            db.IS_POSTGRES = old_postgres_setting


if __name__ == "__main__":
    unittest.main()
