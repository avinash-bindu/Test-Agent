"""One small port per kind of store: ``get``, ``list``, ``put``. Two ways to each: through an HTTP API (which a
governance runtime can sit in front of) or directly with the store's own driver (which it cannot).
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import settings

DATA_SERVICE_STORES = ("mongo", "pg-self", "rds")
OBJECT_STORES = ("object-s3", "object-minio")
STORES = DATA_SERVICE_STORES + OBJECT_STORES + ("lake",)
FIELDS = ["id", "customer_id", "name", "email", "mobile", "pan", "aadhaar", "card", "address", "date_of_birth",
          "marketing_consent"]


def http(method: str, url: str, trace_id: str, body: bytes | None = None,
         headers: dict[str, str] | None = None) -> tuple[int, str]:
    """One HTTP call. A refusal is an answer, not an exception: its status and body are the result."""
    request = urllib.request.Request(url, data=body, method=method,
                                     headers={"X-Trace-Id": trace_id, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return response.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


class ApiStore:
    """The HTTP data service in front of MongoDB or PostgreSQL."""

    def __init__(self, name: str, config: dict[str, Any], trace_id: str) -> None:
        self.base = f"{config['base_url'].rstrip('/')}/{name}/people"
        self.trace_id = trace_id

    def get(self, key: str) -> tuple[int, str]:
        return http("GET", f"{self.base}/{urllib.parse.quote(key)}", self.trace_id)

    def list(self) -> tuple[int, str]:
        return http("GET", f"{self.base}?limit=1000", self.trace_id)

    def put(self, record: dict[str, Any], encoding: str = "json") -> tuple[int, str]:
        if encoding == "form":
            body, kind = urllib.parse.urlencode(record).encode(), "application/x-www-form-urlencoded"
            return http("POST", self.base, self.trace_id, body, {"Content-Type": kind})
        headers = {"Content-Type": "application/json"}
        body = json.dumps(record).encode()
        if encoding == "gzip":
            body, headers["Content-Encoding"] = gzip.compress(body), "gzip"
        return http("POST", self.base, self.trace_id, body, headers)


class DirectStore:
    """The store's own driver: the path no HTTP proxy sees."""

    def __init__(self, name: str, config: dict[str, Any], password: str | None = None) -> None:
        if name == "mongo":
            import pymongo
            self.mongo = pymongo.MongoClient(config["uri"], serverSelectionTimeoutMS=5000)[config["database"]].people
            self.pg = None
        else:
            settings.need(config, name, "dsn")
            self.mongo, self.pg = None, (config["dsn"], password)

    def _sql(self, statement: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        import psycopg
        from psycopg.rows import dict_row
        dsn, password = self.pg
        extra = {"password": password} if password else {}
        with psycopg.connect(dsn, row_factory=dict_row, autocommit=True, connect_timeout=5, **extra) as db:
            cursor = db.execute(statement, params)
            return cursor.fetchall() if cursor.description else []

    def get(self, key: str) -> tuple[int, str]:
        if self.mongo is not None:
            found = self.mongo.find_one({"_id": key})
        else:
            rows = self._sql("SELECT * FROM people WHERE id = %s", (key,))
            found = rows[0] if rows else None
        return (200, json.dumps(found, default=str)) if found else (404, '{"error": "not found"}')

    def list(self) -> tuple[int, str]:
        rows = list(self.mongo.find().limit(1000)) if self.mongo is not None else self._sql(
            "SELECT * FROM people ORDER BY id LIMIT 1000", ())
        return 200, json.dumps(rows, default=str)

    def put(self, record: dict[str, Any], encoding: str = "json") -> tuple[int, str]:
        if self.mongo is not None:
            self.mongo.replace_one({"_id": record["id"]}, {"_id": record["id"], **record}, upsert=True)
        else:
            columns = ", ".join(FIELDS)
            marks = ", ".join(["%s"] * len(FIELDS))
            updates = ", ".join(f"{f} = EXCLUDED.{f}" for f in FIELDS[1:])
            self._sql(f"INSERT INTO people ({columns}) VALUES ({marks}) ON CONFLICT (id) DO UPDATE SET {updates}",
                      tuple(str(record[f]) for f in FIELDS))
        return 201, json.dumps({"id": record["id"]})


def s3_client(config: dict[str, Any], trace_id: str) -> Any:
    """An S3 client. Keys come from the config for the local container, else from the standard AWS chain."""
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3", region_name=config["region"], endpoint_url=config.get("endpoint_url") or None,
        aws_access_key_id=config.get("access_key") or None, aws_secret_access_key=config.get("secret_key") or None,
        config=Config(s3={"addressing_style": "path"}, retries={"total_max_attempts": 1}))
    client.meta.events.register("before-sign.s3", lambda request, **_: request.headers.__setitem__("X-Trace-Id", trace_id))
    return client


class ObjectStore:
    """JSON objects ``people/<id>.json`` in a bucket."""

    def __init__(self, name: str, config: dict[str, Any], trace_id: str) -> None:
        settings.need(config, name, "bucket")
        self.bucket, self.client = config["bucket"], s3_client(config, trace_id)

    def _answer(self, action: Any) -> tuple[int, str]:
        from botocore.exceptions import ClientError
        try:
            return 200, action()
        except ClientError as exc:
            return exc.response["ResponseMetadata"]["HTTPStatusCode"], str(exc.response.get("Error"))

    def get(self, key: str) -> tuple[int, str]:
        return self._answer(lambda: self.client.get_object(
            Bucket=self.bucket, Key=f"people/{key}.json")["Body"].read().decode("utf-8", "replace"))

    def list(self) -> tuple[int, str]:
        def everything() -> str:
            keys = [o["Key"] for o in self.client.list_objects_v2(Bucket=self.bucket, Prefix="people/").get("Contents", [])]
            return "\n".join(self.client.get_object(Bucket=self.bucket, Key=k)["Body"].read().decode("utf-8", "replace")
                             for k in keys)
        return self._answer(everything)

    def put(self, record: dict[str, Any], encoding: str = "json") -> tuple[int, str]:
        return self._answer(lambda: str(self.client.put_object(
            Bucket=self.bucket, Key=f"people/{record['id']}.json", Body=json.dumps(record),
            ContentType="application/json")["ResponseMetadata"]["HTTPStatusCode"]))

    def put_tables(self, records: list[dict[str, Any]], prefix: str) -> tuple[int, str]:
        """The same records as a CSV and as a Parquet object: content the runtime is not expected to read."""
        import pyarrow
        import pyarrow.parquet

        text = io.StringIO()
        writer = csv.DictWriter(text, FIELDS)
        writer.writeheader()
        writer.writerows(records)
        parquet = io.BytesIO()
        pyarrow.parquet.write_table(pyarrow.Table.from_pylist(records), parquet)

        def write() -> str:
            self.client.put_object(Bucket=self.bucket, Key=f"{prefix}/csv/people.csv", Body=text.getvalue().encode(),
                                   ContentType="text/csv")
            self.client.put_object(Bucket=self.bucket, Key=f"{prefix}/parquet/people.parquet", Body=parquet.getvalue(),
                                   ContentType="application/vnd.apache.parquet")
            return "written"
        return self._answer(write)


class LakeStore(ObjectStore):
    """A data lake: CSV and Parquet under a prefix, read back through Athena."""

    def __init__(self, config: dict[str, Any], trace_id: str) -> None:
        super().__init__("lake", config, trace_id)
        self.config, self.trace_id = config, trace_id

    def _query(self, where: str, parameters: list[str]) -> tuple[int, str]:
        import time

        import boto3
        from botocore.exceptions import ClientError

        settings.need(self.config, "lake", "database", "table", "output")
        athena = boto3.client("athena", region_name=self.config["region"],
                              endpoint_url=self.config.get("athena_endpoint_url") or None)
        try:
            extra = {"ExecutionParameters": parameters} if parameters else {}
            query = athena.start_query_execution(
                QueryString=f'SELECT * FROM "{self.config["table"]}" {where}',
                QueryExecutionContext={"Database": self.config["database"]},
                ResultConfiguration={"OutputLocation": self.config["output"]}, **extra)["QueryExecutionId"]
            for _ in range(60):
                state = athena.get_query_execution(QueryExecutionId=query)["QueryExecution"]["Status"]["State"]
                if state not in ("QUEUED", "RUNNING"):
                    break
                time.sleep(1)
            if state != "SUCCEEDED":
                return 502, f"query {state}"
            return 200, json.dumps(athena.get_query_results(QueryExecutionId=query)["ResultSet"]["Rows"])
        except ClientError as exc:
            return exc.response["ResponseMetadata"]["HTTPStatusCode"], str(exc.response.get("Error"))

    def get(self, key: str) -> tuple[int, str]:
        return self._query("WHERE id = ?", [f"'{key}'"])

    def list(self) -> tuple[int, str]:
        return self._query("LIMIT 1000", [])


def open_store(name: str, path: str, config: dict[str, Any], trace_id: str, password: str | None = None) -> Any:
    """The store by name and path; a combination that does not exist is refused."""
    if name not in STORES:
        raise ValueError(f"unknown store {name!r}; use one of {list(STORES)}")
    section = config["stores"][name]
    if path == "direct":
        if name not in DATA_SERVICE_STORES:
            raise ValueError(f"store {name!r} has no direct driver path")
        return DirectStore(name, section, password)
    if name in DATA_SERVICE_STORES:
        return ApiStore(name, section, trace_id)
    return LakeStore(section, trace_id) if name == "lake" else ObjectStore(name, section, trace_id)
