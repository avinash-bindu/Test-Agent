"""Loads the synthetic people into the local containers, or into one store the owner named.

    python seed.py                      mongo, pg-self, object-minio
    python seed.py rds|object-s3|lake   a named resource (asks for the database password where needed)

Existing rows and objects with the same ids are overwritten; nothing else is touched.
"""
from __future__ import annotations

import getpass
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testbed_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import people  # noqa: E402
import settings  # noqa: E402
import stores  # noqa: E402

TABLE = f"CREATE TABLE IF NOT EXISTS people ({', '.join(f + ' text' for f in stores.FIELDS)}, PRIMARY KEY (id))"


def seed(name: str, config: dict) -> None:
    section = config["stores"][name]
    records = people.everyone()
    if name in stores.DATA_SERVICE_STORES:
        password = getpass.getpass("RDS password: ") if name == "rds" else None
        store = stores.DirectStore(name, section, password)
        if store.pg:
            store._sql(TABLE, ())
        for record in records:
            store.put(record)
    else:
        store = stores.LakeStore(section, "seed") if name == "lake" else stores.ObjectStore(name, section, "seed")
        if name == "object-minio":
            existing = [b["Name"] for b in store.client.list_buckets()["Buckets"]]
            if store.bucket not in existing:
                store.client.create_bucket(Bucket=store.bucket)
        if name == "lake":
            status, body = store.put_tables(records, section["prefix"])
            if status != 200:
                raise SystemExit(f"lake: {status} {body}")
        else:
            for record in records:
                status, body = store.put(record)
                if status != 200:
                    raise SystemExit(f"{name}: {status} {body}")
    print(f"seeded {name}: {len(records)} people")


if __name__ == "__main__":
    loaded = settings.load()
    for store_name in sys.argv[1:] or ["mongo", "pg-self", "object-minio"]:
        seed(store_name, loaded)
