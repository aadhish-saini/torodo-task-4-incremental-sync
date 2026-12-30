"""Incremental Sync Service for Task 4 (Certificate Level).

Reads machine CSV files one visible_day at a time, stores readings in SQLite
with unique reading_id enforcement, applies revision-aware updates so only
newer revisions replace older ones, and reports unusually high temperatures.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "readings.db"
HIGH_TEMP_THRESHOLD_C = 30.0


def read_machine_readings(csv_path: str | Path, visible_day: int) -> list[dict[str, Any]]:
    """Read one machine's CSV file and return rows matching visible_day."""
    path = Path(csv_path)
    machine_id = path.stem
    readings: list[dict[str, Any]] = []

    with path.open(mode="r", newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        for row in reader:
            row_day = int(row["visible_day"])
            if row_day != visible_day:
                continue

            readings.append(
                {
                    "machine_id": machine_id,
                    "seq": int(row["seq"]),
                    "visible_day": row_day,
                    "reading_id": row["reading_id"].strip(),
                    "revision": int(row["revision"]),
                    "ts": row["ts"].strip(),
                    "temp_c": float(row["temp_c"]),
                    "load_kg": float(row["load_kg"]),
                    "fan_on": int(row["fan_on"]),
                    "power": row["power"].strip(),
                }
            )

    return readings


def init_db(db_path: str | Path = DB_PATH) -> sqlite3.Connection:
    """Open the SQLite database and create the readings table if needed."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS readings (
            reading_id TEXT PRIMARY KEY,
            machine_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            visible_day INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            ts TEXT NOT NULL,
            temp_c REAL NOT NULL,
            load_kg REAL NOT NULL,
            fan_on INTEGER NOT NULL,
            power TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def upsert_reading(conn: sqlite3.Connection, reading: dict[str, Any]) -> str:
    """Insert a new reading or update only if the incoming revision is higher.

    Returns one of: "new", "corrected", or "unchanged".
    """
    insert_cursor = conn.execute(
        """
        INSERT OR IGNORE INTO readings (
            reading_id, machine_id, seq, visible_day, revision,
            ts, temp_c, load_kg, fan_on, power
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            reading["reading_id"],
            reading["machine_id"],
            reading["seq"],
            reading["visible_day"],
            reading["revision"],
            reading["ts"],
            reading["temp_c"],
            reading["load_kg"],
            reading["fan_on"],
            reading["power"],
        ),
    )
    if insert_cursor.rowcount == 1:
        return "new"

    update_cursor = conn.execute(
        """
        UPDATE readings
        SET machine_id = ?,
            seq = ?,
            visible_day = ?,
            revision = ?,
            ts = ?,
            temp_c = ?,
            load_kg = ?,
            fan_on = ?,
            power = ?
        WHERE reading_id = ? AND revision < ?
        """,
        (
            reading["machine_id"],
            reading["seq"],
            reading["visible_day"],
            reading["revision"],
            reading["ts"],
            reading["temp_c"],
            reading["load_kg"],
            reading["fan_on"],
            reading["power"],
            reading["reading_id"],
            reading["revision"],
        ),
    )
    if update_cursor.rowcount == 1:
        return "corrected"

    return "unchanged"


def sync_machine_day(
    conn: sqlite3.Connection, csv_path: str | Path, visible_day: int
) -> dict[str, int]:
    """Load one visible_day from a machine CSV file into the database."""
    readings = read_machine_readings(csv_path, visible_day)
    counts = {"new": 0, "corrected": 0, "unchanged": 0}

    for reading in readings:
        status = upsert_reading(conn, reading)
        counts[status] += 1

    conn.commit()
    return counts


def find_high_temperatures(
    conn: sqlite3.Connection, threshold_c: float = HIGH_TEMP_THRESHOLD_C
) -> list[sqlite3.Row]:
    """Return current readings strictly above threshold_c degrees Celsius."""
    cursor = conn.execute(
        """
        SELECT machine_id, reading_id, ts, temp_c, revision
        FROM readings
        WHERE temp_c > ?
        ORDER BY machine_id, ts, reading_id
        """,
        (threshold_c,),
    )
    return cursor.fetchall()


def run_pass(
    conn: sqlite3.Connection, csv_files: list[Path], visible_day: int, label: str
) -> dict[str, int]:
    """Process all machines for a given visible_day and print per-machine counts."""
    print(f"\n=== {label} (visible_day={visible_day}) ===")
    totals = {"new": 0, "corrected": 0, "unchanged": 0}

    for csv_file in csv_files:
        machine_id = csv_file.stem
        counts = sync_machine_day(conn, csv_file, visible_day)
        totals["new"] += counts["new"]
        totals["corrected"] += counts["corrected"]
        totals["unchanged"] += counts["unchanged"]
        print(
            f"{machine_id}: new={counts['new']}, "
            f"corrected={counts['corrected']}, unchanged={counts['unchanged']}"
        )

    print(
        f"Pass total: new={totals['new']}, "
        f"corrected={totals['corrected']}, unchanged={totals['unchanged']}"
    )
    return totals


def main() -> None:
    csv_files = sorted(DATA_DIR.glob("LS*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No machine CSV files found in {DATA_DIR}")

    conn = init_db(DB_PATH)
    try:
        overall = {"new": 0, "corrected": 0, "unchanged": 0}
        passes = [
            (1, "Day 1 initial load"),
            (1, "Day 1 reload (duplicate check)"),
            (2, "Day 2 incremental load"),
            (3, "Day 3 incremental load (corrections)"),
        ]

        for visible_day, label in passes:
            pass_totals = run_pass(conn, csv_files, visible_day, label)
            overall["new"] += pass_totals["new"]
            overall["corrected"] += pass_totals["corrected"]
            overall["unchanged"] += pass_totals["unchanged"]

        total_rows = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        unique_ids = conn.execute(
            "SELECT COUNT(DISTINCT reading_id) FROM readings"
        ).fetchone()[0]

        print("\n=== Summary ===")
        print(f"Machines processed: {len(csv_files)}")
        print(f"Total new rows inserted: {overall['new']}")
        print(f"Total corrected rows: {overall['corrected']}")
        print(f"Total unchanged rows: {overall['unchanged']}")
        print(f"Final database row count: {total_rows}")
        print(f"Unique reading_id count: {unique_ids}")

        hot_readings = find_high_temperatures(conn, HIGH_TEMP_THRESHOLD_C)
        print(
            f"\n=== High-Temperature Readings (> {HIGH_TEMP_THRESHOLD_C:.1f} C) ==="
        )
        print(f"Total high-temperature readings: {len(hot_readings)}")
        for row in hot_readings:
            print(
                f"{row['machine_id']} | {row['reading_id']} | "
                f"{row['ts']} | {row['temp_c']:.1f} C"
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
