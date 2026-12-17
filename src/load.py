"""Load the raw files once and cache them as Parquet.

Every flights column is read as text first, so codes such as '0005' (a time)
or '10141' (an October airport number) are kept exactly as written. Typing
happens later, in clean.py, where each conversion is checked.
"""
import time

import duckdb

from src import config


def connect() -> duckdb.DuckDBPyConnection:
    """Open an in-memory DuckDB connection with a memory cap that suits 8 GB machines."""
    con = duckdb.connect()
    con.execute("SET memory_limit='3GB'")
    con.execute("SET preserve_insertion_order=true")
    con.execute("SET enable_progress_bar=false")
    # Work in UTC so time zone conversions never depend on this computer's setting.
    con.execute("SET TimeZone='UTC'")
    return con


def raw_to_parquet(force: bool = False) -> None:
    """Convert flights.csv to an all-text Parquet file, once."""
    if config.RAW_PARQUET.exists() and not force:
        print(f"[load] cached: {config.RAW_PARQUET.name}")
        return
    config.DATA_INTERIM.mkdir(parents=True, exist_ok=True)
    start = time.time()
    con = connect()
    con.execute(f"""
        COPY (
            SELECT row_number() OVER () AS ROW_ID, *
            FROM read_csv('{config.RAW_FLIGHTS.as_posix()}', all_varchar=true, header=true)
        ) TO '{config.RAW_PARQUET.as_posix()}' (FORMAT parquet, COMPRESSION zstd)
    """)
    print(f"[load] wrote {config.RAW_PARQUET.name} in {time.time() - start:.1f}s")


def register_raw(con: duckdb.DuckDBPyConnection) -> None:
    """Create views raw_flights, airlines and airports (all text) on a connection."""
    raw_to_parquet()
    con.execute(f"CREATE OR REPLACE VIEW raw_flights AS SELECT * FROM '{config.RAW_PARQUET.as_posix()}'")
    con.execute(f"CREATE OR REPLACE VIEW airlines AS SELECT * FROM read_csv('{config.RAW_AIRLINES.as_posix()}', all_varchar=true)")
    con.execute(f"CREATE OR REPLACE VIEW airports AS SELECT * FROM read_csv('{config.RAW_AIRPORTS.as_posix()}', all_varchar=true)")
