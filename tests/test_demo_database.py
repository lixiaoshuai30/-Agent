"""Offline checks for dataset compatibility and protection of existing files."""

import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts.create_demo_db import DEMO_PASSENGER_ID, PROJECT_ROOT, create_demo_database


class DemoDatabaseTests(unittest.TestCase):
    def setUp(self):
        # Keep local test artifacts on the project drive; all connections close before cleanup.
        local_logs = PROJECT_ROOT / "logs"
        local_logs.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="demo-dataset-test-", dir=local_logs)
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "sample.sqlite"

    def test_dataset_supports_passenger_flight_join_and_integrity_checks(self):
        create_demo_database(self.output, date(2030, 1, 1))
        with closing(sqlite3.connect(self.output)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            rows = conn.execute("""
                SELECT t.ticket_no, f.flight_no, bp.seat_no
                FROM tickets t JOIN ticket_flights tf ON t.ticket_no=tf.ticket_no
                JOIN flights f ON f.flight_id=tf.flight_id
                JOIN boarding_passes bp ON bp.ticket_no=t.ticket_no AND bp.flight_id=f.flight_id
                WHERE t.passenger_id=?
            """, (DEMO_PASSENGER_ID,)).fetchall()
            self.assertEqual(rows, [("DEMO-TICKET-0001", "DM0101", "1A")])

    def test_existing_database_is_never_overwritten(self):
        create_demo_database(self.output, date(2030, 1, 1))
        before = hashlib.sha256(self.output.read_bytes()).digest()
        with self.assertRaises(FileExistsError):
            create_demo_database(self.output, date(2040, 1, 1))
        self.assertEqual(hashlib.sha256(self.output.read_bytes()).digest(), before)

    def test_preexisting_non_database_file_is_not_removed(self):
        self.output.write_bytes(b"preserve this existing file")
        with self.assertRaises(FileExistsError):
            create_demo_database(self.output)
        self.assertEqual(self.output.read_bytes(), b"preserve this existing file")

    def test_generation_error_closes_and_removes_only_new_file(self):
        with patch("scripts.create_demo_db.sqlite3.connect", side_effect=sqlite3.OperationalError("test failure")):
            with self.assertRaises(sqlite3.OperationalError):
                create_demo_database(self.output)
        self.assertFalse(self.output.exists())

    def test_dates_are_ordered_and_compatible_with_flight_tool_parser(self):
        create_demo_database(self.output, date(2030, 1, 1))
        with closing(sqlite3.connect(self.output)) as conn:
            for departure, arrival in conn.execute("SELECT scheduled_departure,scheduled_arrival FROM flights"):
                start = datetime.strptime(departure, "%Y-%m-%d %H:%M:%S.%f%z")
                finish = datetime.strptime(arrival, "%Y-%m-%d %H:%M:%S.%f%z")
                self.assertGreater(start, datetime(2030, 1, 1, tzinfo=timezone.utc))
                self.assertGreater(finish, start)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM hotels WHERE checkout_date<=checkin_date").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM car_rentals WHERE end_date<=start_date").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
