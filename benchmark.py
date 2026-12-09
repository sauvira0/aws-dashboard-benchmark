#!/usr/bin/env python3
"""Generate synthetic data and replay dashboard requests on SQLite or through ODBC."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import sqlite3
import tempfile
from threading import Barrier, BrokenBarrierError
import time

KIT = Path(__file__).resolve().parent
SCHEMA = {
    "accounts": ("account_id", "region_id", "segment_id"),
    "products": ("product_id", "category_id"),
    "sales": ("line_id", "sale_day", "account_id", "product_id", "stage_id", "net_cents"),
}
DASHBOARDS = {
    "overview": ("overview_totals", "overview_regions"),
    "products": ("products_categories", "products_top"),
    "pipeline": ("pipeline_stages", "pipeline_segments"),
}
WINDOWS = (0, 30, 60, 90, 120, 150, 180, 245)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*")


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def generate(args):
    rng = random.Random(args.seed)
    account_count = min(10_000, max(10, args.rows // 20))
    product_count = min(1_000, max(10, args.rows // 50))
    output = args.directory
    output.mkdir(parents=True, exist_ok=False)
    tables = {}
    accounts = ((i, i % 8 + 1, (i // 8) % 3 + 1) for i in range(1, account_count + 1))
    products = ((i, i % 10 + 1) for i in range(1, product_count + 1))

    def sales():
        for line_id in range(1, args.rows + 1):
            day = rng.randrange(365)
            account = rng.randint(1, account_count)
            available = max(1, product_count // 5) if rng.randrange(100) < 65 else product_count
            product = rng.randint(1, available)
            stage = rng.randrange(100)
            yield (line_id, day, account, product, 1 if stage < 60 else 2 if stage < 85 else 3,
                   rng.randint(1, 12) * rng.randint(500, 30_000))

    for name, rows, count in (
        ("accounts", accounts, account_count),
        ("products", products, product_count),
        ("sales", sales(), args.rows),
    ):
        path = output / f"{name}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(SCHEMA[name])
            writer.writerows(rows)
        tables[name] = {"sha256": sha256(path), "rows": count}
    write_json(output / "manifest.json", {
        "dataset_version": 1, "seed": args.seed, "sales_rows": args.rows,
        "python": platform.python_version(), "tables": tables,
    })


def make_reference(directory, database):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    with closing(sqlite3.connect(database)) as connection, connection:
        for name, columns in SCHEMA.items():
            path = directory / f"{name}.csv"
            if sha256(path) != manifest["tables"][name]["sha256"]:
                raise ValueError(f"{name}.csv checksum differs from manifest")
            column_types = ", ".join(f"{name} INTEGER NOT NULL" for name in columns)
            connection.execute(f"CREATE TABLE {name} ({column_types})")
            placeholders = ", ".join("?" for _ in columns)
            with path.open(encoding="utf-8", newline="") as handle:
                reader = csv.reader(handle)
                if tuple(next(reader)) != columns:
                    raise ValueError(f"{path.name} has an unexpected header")
                cursor = connection.executemany(
                    f"INSERT INTO {name} VALUES ({placeholders})",
                    (tuple(map(int, row)) for row in reader),
                )
                if cursor.rowcount != manifest["tables"][name]["rows"]:
                    raise ValueError(f"{path.name} has an unexpected row count")


def templates():
    return {
        name: (KIT / "queries" / f"{name}.sql").read_text(encoding="utf-8")
        for queries in DASHBOARDS.values() for name in queries
    }


def statements(queries, start_day, prefix):
    tables = {name: f"{prefix}.{name}" if prefix else name for name in SCHEMA}
    return {name: sql.format(**tables, start_day=start_day, end_day=start_day + 120)
            for name, sql in queries.items()}


def fetch_rows(cursor, sql):
    cursor.execute(sql)
    return cursor.fetchall()


def result_hash(rows):
    canonical = []
    for row in rows:
        normalized = []
        for value in row:
            if value is None:
                normalized.append(None)
            else:
                integer = int(value)
                if value != integer:
                    raise ValueError("Expected integer SQL result")
                normalized.append(integer)
        canonical.append(normalized)
    payload = json.dumps(canonical, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def nearest_rank(samples, percentile):
    if not samples:
        return None
    ordered = sorted(samples)
    return round(ordered[math.ceil(len(ordered) * percentile) - 1], 3)


def run(args):
    if args.engine != "sqlite" and not args.allow_remote:
        raise ValueError("Remote execution requires --allow-remote")
    if args.prefix and not IDENTIFIER.fullmatch(args.prefix):
        raise ValueError("Use a dot-separated unquoted identifier for --prefix")
    if args.engine == "sqlite" and args.prefix:
        raise ValueError("--prefix is only supported for remote engines")
    if args.output.exists():
        raise ValueError("Output directory already exists")
    if args.engine != "sqlite":
        dsn = os.environ.get("BENCHMARK_ODBC")
        if not dsn:
            raise ValueError("Set BENCHMARK_ODBC in the environment for the selected engine")
        if not args.config:
            raise ValueError("Provide --config with the frozen configuration and cache procedure")
        if not args.config.is_file():
            raise ValueError("--config must name an existing file")
        import pyodbc

        def connect(_database):
            connection = pyodbc.connect(dsn, autocommit=True, timeout=30)
            connection.timeout = args.timeout_seconds
            return connection
    else:
        connect = sqlite3.connect

    with tempfile.TemporaryDirectory() as scratch:
        database = Path(scratch) / "reference.sqlite"
        make_reference(args.directory, database)
        queries = templates()
        remote_sql = {day: statements(queries, day, args.prefix) for day in WINDOWS}
        with closing(sqlite3.connect(database)) as reference:
            expected = {
                day: {name: result_hash(fetch_rows(reference.cursor(), sql)) for name, sql in statements(queries, day, "").items()}
                for day in WINDOWS
            }
        barrier = Barrier(args.users, timeout=120)
        utc_start = datetime.now(timezone.utc).isoformat()
        wall_start = time.perf_counter()

        def replay(user):
            try:
                connection = connect(database)
            except Exception:
                barrier.abort()
                raise ValueError("A worker could not connect. Check the engine, credentials and driver.") from None
            with closing(connection):
                cursor = connection.cursor()
                try:
                    barrier.wait()
                except BrokenBarrierError:
                    raise ValueError("Workers did not connect and reach the start barrier together.") from None
                dashboards = tuple(DASHBOARDS)
                events = []
                for index in range(args.rounds):
                    dashboard = dashboards[(user + index) % len(dashboards)]
                    day = WINDOWS[(user * 3 + index * 5) % len(WINDOWS)]
                    hashes = {}
                    started_at = time.perf_counter()
                    status = "ok"
                    try:
                        rows = {name: fetch_rows(cursor, remote_sql[day][name])
                                for name in DASHBOARDS[dashboard]}
                        elapsed = (time.perf_counter() - started_at) * 1000
                        hashes = {name: result_hash(result) for name, result in rows.items()}
                        if any(hashes[name] != expected[day][name] for name in hashes):
                            status = "mismatch"
                    except Exception as error:
                        elapsed = (time.perf_counter() - started_at) * 1000
                        status = f"error:{type(error).__name__}"
                    events.append({
                        "user": user + 1, "round": index + 1, "dashboard": dashboard,
                        "start_day": day, "end_day": day + 120,
                        "start_offset_ms": round((started_at - wall_start) * 1000, 3),
                        "duration_ms": round(elapsed, 3), "status": status, "result_hashes": hashes,
                    })
                    if index + 1 < args.rounds and args.think_ms:
                        time.sleep(args.think_ms / 1000)
                return events

        with ThreadPoolExecutor(max_workers=args.users) as pool:
            # Materialize every worker before reading results so the start barrier can release.
            workers = [pool.submit(replay, user) for user in range(args.users)]
            events = [event for worker in workers for event in worker.result()]
        utc_end = datetime.now(timezone.utc).isoformat()

    def metrics(items):
        passes = [event["duration_ms"] for event in items if event["status"] == "ok"]
        return {"attempted": len(items), "passed": len(passes),
                "failed": len(items) - len(passes),
                "p50_ms": nearest_rank(passes, 0.50), "p95_ms": nearest_rank(passes, 0.95)}

    summary = {
        **metrics(events),
        "engine": args.engine, "phase": args.phase, "users": args.users, "rounds": args.rounds,
        "think_ms": args.think_ms, "timeout_seconds": args.timeout_seconds if args.engine != "sqlite" else None,
        "started_utc": utc_start, "finished_utc": utc_end,
        "dataset_manifest_sha256": sha256(args.directory / "manifest.json"),
        "harness_sha256": sha256(Path(__file__).resolve()),
        "query_sha256": {name: sha256(KIT / "queries" / f"{name}.sql") for name in queries},
        "python": platform.python_version(),
        "by_dashboard": {name: metrics([event for event in events if event["dashboard"] == name])
                         for name in DASHBOARDS},
    }
    configuration = args.config.read_text(encoding="utf-8") if args.config else None
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / "events.jsonl").open("w", encoding="utf-8") as handle:
        for event in sorted(events, key=lambda item: (item["start_offset_ms"], item["user"])):
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    if configuration is not None:
        (args.output / "configuration.md").write_text(configuration, encoding="utf-8")
    write_json(args.output / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return 1 if summary["failed"] else 0


def integer_at_least(minimum):
    def parse(text):
        value = int(text)
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be at least {minimum}")
        return value
    return parse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    data = commands.add_parser("generate")
    data.add_argument("directory", type=Path)
    data.add_argument("--rows", type=integer_at_least(1), default=20_000)
    data.add_argument("--seed", type=int, default=20261209)

    load = commands.add_parser("run")
    load.add_argument("directory", type=Path)
    load.add_argument("output", type=Path)
    load.add_argument("--engine", choices=("sqlite", "snowflake", "dremio"), default="sqlite")
    load.add_argument("--allow-remote", action="store_true")
    load.add_argument("--prefix", default="")
    load.add_argument("--config", type=Path)
    load.add_argument("--phase", choices=("smoke", "warmup", "cold", "warm"), default="smoke")
    load.add_argument("--users", type=integer_at_least(1), default=5)
    load.add_argument("--rounds", type=integer_at_least(1), default=12)
    load.add_argument("--think-ms", type=integer_at_least(0), default=250)
    load.add_argument("--timeout-seconds", type=integer_at_least(1), default=120)
    args = parser.parse_args()
    try:
        if args.command == "generate":
            generate(args)
            return 0
        return run(args)
    except (OSError, ValueError, ImportError, KeyError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
