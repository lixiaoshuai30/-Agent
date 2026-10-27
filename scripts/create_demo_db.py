"""Create a small, entirely synthetic SQLite dataset without overwriting files.

No application imports, network calls, credentials, or third-party packages required.
"""

import argparse
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Matches the existing UI/API example configuration; all associated rows below are synthetic.
DEMO_PASSENGER_ID = "3442 587242"

SCHEMA = """
CREATE TABLE aircrafts_data (aircraft_code TEXT PRIMARY KEY, model TEXT, range INTEGER);
CREATE TABLE airports_data (
    airport_code TEXT PRIMARY KEY, airport_name TEXT, city TEXT, coordinates TEXT, timezone TEXT
);
CREATE TABLE flights (
    flight_id INTEGER PRIMARY KEY, flight_no TEXT,
    scheduled_departure TEXT, scheduled_arrival TEXT,
    departure_airport TEXT REFERENCES airports_data(airport_code),
    arrival_airport TEXT REFERENCES airports_data(airport_code),
    status TEXT, aircraft_code TEXT REFERENCES aircrafts_data(aircraft_code),
    actual_departure TEXT, actual_arrival TEXT
);
CREATE TABLE bookings (book_ref TEXT PRIMARY KEY, book_date TEXT, total_amount REAL);
CREATE TABLE tickets (
    ticket_no TEXT PRIMARY KEY, book_ref TEXT REFERENCES bookings(book_ref), passenger_id TEXT
);
CREATE TABLE ticket_flights (
    ticket_no TEXT REFERENCES tickets(ticket_no), flight_id INTEGER REFERENCES flights(flight_id),
    fare_conditions TEXT, amount REAL, PRIMARY KEY (ticket_no, flight_id)
);
CREATE TABLE boarding_passes (
    ticket_no TEXT REFERENCES tickets(ticket_no), flight_id INTEGER REFERENCES flights(flight_id),
    boarding_no INTEGER, seat_no TEXT, PRIMARY KEY (ticket_no, flight_id)
);
CREATE TABLE seats (
    aircraft_code TEXT REFERENCES aircrafts_data(aircraft_code), seat_no TEXT, fare_conditions TEXT,
    PRIMARY KEY (aircraft_code, seat_no)
);
CREATE TABLE hotels (
    id INTEGER PRIMARY KEY, name TEXT, location TEXT, price_tier TEXT,
    checkin_date TEXT, checkout_date TEXT, booked INTEGER NOT NULL DEFAULT 0 CHECK(booked IN (0,1))
);
CREATE TABLE car_rentals (
    id INTEGER PRIMARY KEY, name TEXT, location TEXT, price_tier TEXT,
    start_date TEXT, end_date TEXT, booked INTEGER NOT NULL DEFAULT 0 CHECK(booked IN (0,1))
);
CREATE TABLE trip_recommendations (
    id INTEGER PRIMARY KEY, name TEXT, location TEXT, keywords TEXT, details TEXT,
    booked INTEGER NOT NULL DEFAULT 0 CHECK(booked IN (0,1))
);
"""


def create_demo_database(output: Path, base_date: date | None = None) -> Path:
    """Create a new file exclusively; a pre-existing file is always left untouched."""
    output = Path(output).absolute()
    anchor = datetime.combine(base_date or datetime.now(timezone.utc).date(), time(9), timezone.utc)
    stamp = lambda value: value.strftime("%Y-%m-%d %H:%M:%S.%f%z")
    start = (anchor + timedelta(days=7)).date().isoformat()
    end = (anchor + timedelta(days=10)).date().isoformat()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also refuses zero-byte files and existing symbolic links.
    with output.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(output)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(SCHEMA)
            with conn:
                conn.execute("INSERT INTO aircrafts_data VALUES (?,?,?)", ("D01", "Demo Aircraft", 5000))
                conn.executemany("INSERT INTO airports_data VALUES (?,?,?,?,?)", [
                    ("CDG", "Demo Paris Airport", "Paris", "(2.55,49.0)", "Europe/Paris"),
                    ("BSL", "Demo Basel Airport", "Basel", "(7.53,47.6)", "Europe/Zurich"),
                    ("ZRH", "Demo Zurich Airport", "Zurich", "(8.55,47.4)", "Europe/Zurich"),
                ])
                for flight_id, number, offset, departure, arrival in [
                    (1001, "DM0101", 7, "CDG", "BSL"),
                    (1002, "DM0102", 8, "CDG", "BSL"),
                    (1003, "DM0103", 10, "BSL", "ZRH"),
                ]:
                    takeoff = anchor + timedelta(days=offset)
                    conn.execute("INSERT INTO flights VALUES (?,?,?,?,?,?,?,?,?,?)", (
                        flight_id, number, stamp(takeoff), stamp(takeoff + timedelta(hours=2)),
                        departure, arrival, "Scheduled", "D01", None, None,
                    ))
                conn.execute("INSERT INTO bookings VALUES (?,?,?)", ("DEMO01", stamp(anchor), 120.0))
                conn.execute("INSERT INTO tickets VALUES (?,?,?)", ("DEMO-TICKET-0001", "DEMO01", DEMO_PASSENGER_ID))
                conn.execute("INSERT INTO ticket_flights VALUES (?,?,?,?)", ("DEMO-TICKET-0001", 1001, "Economy", 120.0))
                conn.execute("INSERT INTO boarding_passes VALUES (?,?,?,?)", ("DEMO-TICKET-0001", 1001, 1, "1A"))
                conn.execute("INSERT INTO seats VALUES (?,?,?)", ("D01", "1A", "Economy"))
                conn.executemany("INSERT INTO hotels VALUES (?,?,?,?,?,?,?)", [
                    (1, "Demo Riverside Hotel", "Basel", "Economy", start, end, 0),
                    (2, "Demo Old Town Hotel", "Basel", "Upscale", start, end, 0),
                    (3, "Demo Zurich Hotel", "Zurich", "Luxury", start, end, 0),
                ])
                conn.executemany("INSERT INTO car_rentals VALUES (?,?,?,?,?,?,?)", [
                    (1, "Demo Basel Cars", "Basel", "Economy", start, end, 0),
                    (2, "Demo Zurich Cars", "Zurich", "Luxury", start, end, 0),
                ])
                conn.executemany("INSERT INTO trip_recommendations VALUES (?,?,?,?,?,?)", [
                    (1, "Basel History Walk (Demo)", "Basel", "history,walking", "Synthetic walking tour for local tests.", 0),
                    (2, "Zurich Art Tour (Demo)", "Zurich", "art,museum", "Synthetic museum activity for local tests.", 0),
                ])
                if conn.execute("PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError("Synthetic dataset contains broken references")
    except BaseException:
        # The connection is closed before cleanup, including on Windows.
        output.unlink(missing_ok=True)
        raise
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "travel_new.sqlite")
    parser.add_argument("--date", type=date.fromisoformat, help="Optional YYYY-MM-DD anchor for repeatable tests")
    args = parser.parse_args()
    try:
        output = create_demo_database(args.output, args.date)
    except FileExistsError:
        parser.exit(2, "Refusing to overwrite an existing file. Choose a different --output path or preserve your database elsewhere first.\n")
    print(f"Synthetic database created: {output}")
    print(f"Demo passenger: {DEMO_PASSENGER_ID}; demo ticket: DEMO-TICKET-0001")
    print("All rows are synthetic. This creates SQLite demo data only; it does not set up MySQL or call an LLM.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
