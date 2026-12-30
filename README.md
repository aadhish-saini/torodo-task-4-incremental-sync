# Task 4: Incremental Sync Service

This program implements a certificate-level incremental sync service that loads machine sensor readings into a local SQLite database without creating duplicates or losing newer corrections. It loops through all eight machine CSV files (`LS01.csv` through `LS08.csv`) inside the `data/` folder using Python's built-in `csv.DictReader`. A reusable `read_machine_readings` function filters rows so that only readings matching the requested `visible_day` value (day 1, day 2, or day 3) are returned, while preserving every original CSV field alongside the machine ID derived from the filename. Using Python's built-in `sqlite3` module, the program creates `readings.db` with a `readings` table where `reading_id` is the `PRIMARY KEY`. To keep ingestion idempotent and prevent duplicate records, every incoming row is first written with `INSERT OR IGNORE`, so running day 1 a second time leaves the stored row count unchanged. If a `reading_id` already exists, a conditional `UPDATE ... WHERE reading_id = ? AND revision < ?` statement replaces the stored record only when the incoming revision number is strictly higher, ensuring equal or older revisions never overwrite newer data. Each database call returns whether the row was `new`, `corrected`, or `unchanged` based on SQLite's actual `rowcount`, and the program prints accurate per-machine totals separately for each pass: day 1 initial load, day 1 reload, day 2 load, and day 3 load. Although the dataset's day 2 rows contain only new `revision=1` readings, `LS06.csv` publishes 19 `revision=2` corrections (and 3 stale `revision=1` replays) on `visible_day=3`, so the day 3 pass is what exercises real revision replacement against the source CSVs. After syncing, `find_high_temperatures` queries the current values stored in `readings.db`—so the corrected `LS06` readings are reflected—and prints the machine ID, reading ID, timestamp, and temperature for readings above 30.0°C. The 30.0°C limit is a practical alert threshold chosen for this exercise to flag readings significantly above normal shed temperatures (around 22°C in the dataset), not an official scientific or equipment safety limit. To run the sync service from inside `task-4-incremental-sync/`, execute `python incremental_sync.py`, and to run the four assert-based tests against temporary SQLite databases, execute `python test_incremental_sync.py`.

## Actual Execution Results

Results recorded from a fresh run of `python incremental_sync.py` (Days 1, 1 reload, 2, and 3):

- **Machines processed:** 8 (`LS01`–`LS08`)
- **Day 1 initial load (`visible_day=1`):** `new=2,273`, `corrected=0`, `unchanged=0`
- **Day 1 reload (`visible_day=1`):** `new=0`, `corrected=0`, `unchanged=2,273`
- **Day 2 incremental load (`visible_day=2`):** `new=2,329`, `corrected=0`, `unchanged=0`
- **Day 3 incremental load (`visible_day=3`):** `new=2,304`, `corrected=19`, `unchanged=3`
- **Total across all 4 passes:** `new=6,906`, `corrected=19`, `unchanged=2,276`
- **Final database row count:** `6,906` (`6,906` unique `reading_id` values)
- **High-temperature readings (`temp_c > 30.0°C`):** `60` (`LS01`: 3, `LS02`: 13, `LS03`: 2, `LS04`: 13, `LS07`: 16, `LS08`: 13; `LS05`: 0, `LS06`: 0)

## Why Corrections Appear on Day 3

In the original source CSV files (`mock_gateway/data/LS01.csv`–`LS08.csv`), all `visible_day=1` and `visible_day=2` rows carry `revision=1`, so loading only days 1 and 2 produces `corrected=0`. On `visible_day=3`, `LS06.csv` includes:

- **19 `revision=2` corrections** for `LS06-000319` through `LS06-000337` (originally loaded on day 2 at 30.4–30.6°C, corrected down to 21.9–22.1°C).
- **3 stale `revision=1` replays** for `LS06-000327`, `LS06-000328`, and `LS06-000329` arriving later in day 3 after their `revision=2` updates.

Because the sync enforces `WHERE reading_id = ? AND revision < ?`, all 19 corrections replace their older `revision=1` values and all 3 stale replays are ignored as `unchanged`. As a result, `LS06` drops from `19` high-temperature readings before day 3 to `0` after day 3.

## Running the Program and Tests

```bash
cd task-4-incremental-sync
python incremental_sync.py
python test_incremental_sync.py
```

The test suite (`test_incremental_sync.py`) runs four assert-based tests using temporary SQLite databases so `readings.db` is never modified:

1. `test_no_duplicate_rows` — inserting the same reading twice leaves 1 row (`new`, then `unchanged`).
2. `test_higher_revision_wins` — revision 2 arriving after revision 1 updates the stored record to revision 2.
3. `test_older_revision_does_not_win` — revision 1 arriving after revision 2 leaves revision 2 intact.
4. `test_ls06_day3_corrections` — loads `LS06.csv` across days 1, 1 reload, 2, and 3, confirming 19 `revision=2` corrections replace `revision=1`, the 3 stale replays remain at `revision=2`, row count stays `864`, and `LS06` readings above 30.0°C drop from `19` to `0`.
