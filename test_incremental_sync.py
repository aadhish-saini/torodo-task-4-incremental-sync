"""Tests for incremental_sync.py using temporary SQLite databases."""

from pathlib import Path
import tempfile

from incremental_sync import DATA_DIR, init_db, sync_machine_day, upsert_reading


def make_reading(revision: int = 1, temp_c: float = 22.5, load_kg: float = 1300.0) -> dict:
    return {
        "machine_id": "LS01",
        "seq": revision,
        "visible_day": revision,
        "reading_id": "LS01-TEST-001",
        "revision": revision,
        "ts": "2026-11-19T10:00:00+05:30",
        "temp_c": temp_c,
        "load_kg": load_kg,
        "fan_on": 1,
        "power": "grid",
    }


def test_no_duplicate_rows() -> None:
    """Inserting the same reading twice must leave only one database row."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn = init_db(Path(tmp_dir) / "test.db")
        try:
            reading = make_reading(revision=1, temp_c=22.5)
            first = upsert_reading(conn, reading)
            second = upsert_reading(conn, reading)
            conn.commit()

            row_count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            assert first == "new", f"Expected 'new', got {first!r}"
            assert second == "unchanged", f"Expected 'unchanged', got {second!r}"
            assert row_count == 1, f"Expected 1 row, got {row_count}"
        finally:
            conn.close()


def test_higher_revision_wins() -> None:
    """A higher revision must replace the older stored revision and values."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn = init_db(Path(tmp_dir) / "test.db")
        try:
            rev1 = make_reading(revision=1, temp_c=31.4, load_kg=1500.0)
            rev2 = make_reading(revision=2, temp_c=22.1, load_kg=1520.0)

            first = upsert_reading(conn, rev1)
            second = upsert_reading(conn, rev2)
            conn.commit()

            row_count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            stored = conn.execute(
                "SELECT revision, temp_c, load_kg, seq, visible_day "
                "FROM readings WHERE reading_id = ?",
                (rev1["reading_id"],),
            ).fetchone()

            assert first == "new", f"Expected 'new', got {first!r}"
            assert second == "corrected", f"Expected 'corrected', got {second!r}"
            assert row_count == 1, f"Expected 1 row, got {row_count}"
            assert stored["revision"] == 2, f"Expected revision 2, got {stored['revision']}"
            assert stored["temp_c"] == 22.1, f"Expected temp_c 22.1, got {stored['temp_c']}"
            assert stored["load_kg"] == 1520.0, f"Expected load_kg 1520.0, got {stored['load_kg']}"
            assert stored["seq"] == 2, f"Expected seq 2, got {stored['seq']}"
            assert stored["visible_day"] == 2, (
                f"Expected visible_day 2, got {stored['visible_day']}"
            )
        finally:
            conn.close()


def test_older_revision_does_not_win() -> None:
    """An older revision arriving after a newer revision must not overwrite it."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn = init_db(Path(tmp_dir) / "test.db")
        try:
            rev2 = make_reading(revision=2, temp_c=22.0, load_kg=1860.0)
            rev1 = make_reading(revision=1, temp_c=30.5, load_kg=1859.0)

            first = upsert_reading(conn, rev2)
            second = upsert_reading(conn, rev1)
            conn.commit()

            row_count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            stored = conn.execute(
                "SELECT revision, temp_c, load_kg, seq, visible_day "
                "FROM readings WHERE reading_id = ?",
                (rev2["reading_id"],),
            ).fetchone()

            assert first == "new", f"Expected 'new', got {first!r}"
            assert second == "unchanged", f"Expected 'unchanged', got {second!r}"
            assert row_count == 1, f"Expected 1 row, got {row_count}"
            assert stored["revision"] == 2, f"Expected revision 2, got {stored['revision']}"
            assert stored["temp_c"] == 22.0, f"Expected temp_c 22.0, got {stored['temp_c']}"
            assert stored["load_kg"] == 1860.0, f"Expected load_kg 1860.0, got {stored['load_kg']}"
            assert stored["seq"] == 2, f"Expected seq 2, got {stored['seq']}"
            assert stored["visible_day"] == 2, (
                f"Expected visible_day 2, got {stored['visible_day']}"
            )
        finally:
            conn.close()


def test_ls06_day3_corrections() -> None:
    """Day 3 of LS06.csv must apply 19 rev-2 corrections and ignore 3 stale replays."""
    ls06_csv = DATA_DIR / "LS06.csv"
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn = init_db(Path(tmp_dir) / "test.db")
        try:
            d1 = sync_machine_day(conn, ls06_csv, 1)
            d1_reload = sync_machine_day(conn, ls06_csv, 1)
            d2 = sync_machine_day(conn, ls06_csv, 2)

            before_319 = conn.execute(
                "SELECT revision, temp_c FROM readings WHERE reading_id = ?",
                ("LS06-000319",),
            ).fetchone()
            hot_before = conn.execute(
                "SELECT COUNT(*) FROM readings WHERE temp_c > 30.0"
            ).fetchone()[0]

            d3 = sync_machine_day(conn, ls06_csv, 3)

            total_rows = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            after_319 = conn.execute(
                "SELECT revision, temp_c FROM readings WHERE reading_id = ?",
                ("LS06-000319",),
            ).fetchone()
            replayed = conn.execute(
                "SELECT reading_id, revision, temp_c FROM readings "
                "WHERE reading_id IN ('LS06-000327', 'LS06-000328', 'LS06-000329') "
                "ORDER BY reading_id"
            ).fetchall()
            hot_after = conn.execute(
                "SELECT COUNT(*) FROM readings WHERE temp_c > 30.0"
            ).fetchone()[0]

            assert d1 == {"new": 288, "corrected": 0, "unchanged": 0}, d1
            assert d1_reload == {"new": 0, "corrected": 0, "unchanged": 288}, d1_reload
            assert d2 == {"new": 288, "corrected": 0, "unchanged": 0}, d2
            assert before_319["revision"] == 1 and before_319["temp_c"] == 30.4
            assert hot_before == 19, f"Expected 19 hot readings before day 3, got {hot_before}"

            assert d3 == {"new": 288, "corrected": 19, "unchanged": 3}, d3
            assert total_rows == 864, f"Expected 864 rows, got {total_rows}"
            assert after_319["revision"] == 2 and after_319["temp_c"] == 21.9
            assert [(r["reading_id"], r["revision"], r["temp_c"]) for r in replayed] == [
                ("LS06-000327", 2, 22.0),
                ("LS06-000328", 2, 21.9),
                ("LS06-000329", 2, 21.9),
            ]
            assert hot_after == 0, f"Expected 0 hot readings after day 3, got {hot_after}"
        finally:
            conn.close()


if __name__ == "__main__":
    tests = [
        test_no_duplicate_rows,
        test_higher_revision_wins,
        test_older_revision_does_not_win,
        test_ls06_day3_corrections,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"\nAll {len(tests)} tests passed.")
