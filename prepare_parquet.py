#!/usr/bin/env python3
"""Convert validated CSV fixtures into typed and sorted Parquet files for S3."""
import argparse
import json
from pathlib import Path

from benchmark import SCHEMA, sha256, write_json


def convert(source, destination):
    import duckdb

    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    for name in SCHEMA:
        if sha256(source / f"{name}.csv") != manifest["tables"][name]["sha256"]:
            raise ValueError(f"{name}.csv checksum differs from manifest")
    destination.mkdir(parents=True, exist_ok=False)
    tables = {}
    with duckdb.connect(config={"threads": "1"}) as connection:
        for name, columns in SCHEMA.items():
            column_types = ", ".join(f"'{column}': 'BIGINT'" for column in columns)
            sort_columns = "sale_day, line_id" if name == "sales" else columns[0]
            relation = connection.sql(
                f"SELECT * FROM read_csv(?, header=true, columns={{{column_types}}}) "
                f"ORDER BY {sort_columns}",
                params=[str(source / f"{name}.csv")],
            )
            path = destination / f"{name}.parquet"
            relation.write_parquet(str(path), compression="zstd", row_group_size=122_880)
            row_count, = connection.sql("SELECT COUNT(*) FROM read_parquet(?)", params=[str(path)]).fetchone()
            if row_count != manifest["tables"][name]["rows"]:
                raise ValueError(f"{path.name} has an unexpected row count")
            tables[name] = {"sha256": sha256(path), "rows": row_count}
    write_json(destination / "manifest.json", {
        "source_manifest_sha256": sha256(source / "manifest.json"),
        "duckdb_version": duckdb.__version__, "tables": tables,
        "compression": "zstd", "row_group_size": 122_880,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        convert(args.source, args.destination)
    except (OSError, ValueError, ImportError, KeyError) as error:
        parser.exit(2, f"{error}\n")
