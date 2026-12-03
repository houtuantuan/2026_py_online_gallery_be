import csv
import json
import ssl
from argparse import ArgumentParser
from os import environ, getenv
from re import fullmatch
from urllib.request import urlopen

import certifi
from dotenv import load_dotenv
from pymongo import UpdateOne

from gallery_api.database import connect_database

CHECKED_FIELD = "_metCatalogBackfillId"


def fetch_catalog_fields(object_id: int) -> dict:
    # Read the Met record and keep the fields used by the gallery guide.
    url = f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{object_id}"
    tls = ssl.create_default_context(cafile=certifi.where())
    with urlopen(url, context=tls, timeout=20) as response:
        record = json.load(response)
    if record.get("objectID") != object_id:
        raise ValueError("The Met returned a different object.")

    fields = {}
    for field in ("creditLine", "accessionYear"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            fields[field] = value.strip()
    tags = [
        tag["term"].strip()
        for tag in record.get("tags") or []
        if isinstance(tag, dict) and isinstance(tag.get("term"), str) and tag["term"].strip()
    ]
    if tags:
        fields["tags"] = tags
    return fields


def backfill_painting(collection, object_id: int, *, apply: bool) -> None:
    # Match one existing painting and preview or save its catalog fields.
    # Older records may only have the Met ID in their catalog URL.
    catalog_url = f"https://www.metmuseum.org/art/collection/search/{object_id}"
    identity = {"$or": [
        {"objectId": {"$in": [object_id, str(object_id)]}},
        {"objectURL": catalog_url},
    ]}
    matches = list(collection.find(identity, {"title": 1}).limit(2))
    if len(matches) != 1:
        raise SystemExit(f"Expected exactly one painting with Met ID {object_id}.")
    painting = matches[0]
    fields = fetch_catalog_fields(object_id)
    print(json.dumps({"title": painting.get("title"), **fields}, ensure_ascii=False, indent=2))
    if apply and fields:
        result = collection.update_one(
            {"_id": painting["_id"], **identity},
            {"$set": fields},
        )
        print(f"Paintings updated: {result.modified_count}")


def met_object_id(painting: dict) -> int | None:
    # Read the Met ID from the legacy field or the museum's catalog link.
    stored = str(painting.get("objectId", ""))
    if fullmatch(r"[1-9][0-9]*", stored):
        return int(stored)
    link = fullmatch(
        r"https?://(?:www\.)?metmuseum\.org/art/collection/search/([1-9][0-9]*)/?(?:[?#].*)?",
        str(painting.get("objectURL") or ""),
    )
    return int(link[1]) if link else None


def backfill_catalog(collection, csv_path: str, *, apply: bool) -> int:
    # Join the stored catalog to the Met CSV by object ID and save in batches.
    projection = dict.fromkeys(("objectURL", "objectId", CHECKED_FIELD), 1)
    pending = {}
    counts = dict.fromkeys(("matched", "updated", "no_fields", "already_checked", "no_id", "missing_from_csv"), 0)
    for painting in collection.find({}, projection):
        object_id = met_object_id(painting)
        if object_id is None:
            counts["no_id"] += 1
        elif painting.get(CHECKED_FIELD) == object_id:
            counts["already_checked"] += 1
        else:
            pending.setdefault(str(object_id), []).append(painting)

    updates = []
    with open(csv_path, encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source)
        required = {"Object ID", "Credit Line", "AccessionYear", "Tags"}
        if not required.issubset(rows.fieldnames or []):
            raise SystemExit("The Met CSV is missing required columns.")
        for row in rows:
            object_id = row["Object ID"]
            paintings = pending.pop(object_id, [])
            if not paintings:
                continue
            fields = {}
            for column, field in (("Credit Line", "creditLine"), ("AccessionYear", "accessionYear")):
                if value := (row[column] or "").strip():
                    fields[field] = value
            tags = [tag.strip() for tag in (row["Tags"] or "").split("|") if tag.strip()]
            if tags:
                fields["tags"] = tags
            for painting in paintings:
                counts["matched"] += 1
                counts["no_fields"] += int(not fields)
                identity = {field: painting.get(field) for field in ("objectId", "objectURL")}
                updates.append(UpdateOne(
                    {"_id": painting["_id"], **identity, CHECKED_FIELD: {"$ne": int(object_id)}},
                    {"$set": {**fields, CHECKED_FIELD: int(object_id)}},
                ))

    counts["missing_from_csv"] = sum(map(len, pending.values()))
    if apply:
        for start in range(0, len(updates), 200):
            result = collection.bulk_write(updates[start:start + 200], ordered=False)
            counts["updated"] += result.modified_count
    print(json.dumps(counts), flush=True)
    return int(bool(counts["no_id"] or counts["missing_from_csv"]))


def main() -> None:
    # Process the requested Met IDs in order, writing only with --apply.
    parser = ArgumentParser(description="Backfill catalog metadata for selected Met paintings.")
    parser.add_argument("object_id", type=int, nargs="*", help="The Met object ID or number at the end of its catalog URL.")
    parser.add_argument("--csv", metavar="PATH", help="Backfill the catalog from the official Met Open Access CSV.")
    parser.add_argument("--apply", action="store_true", help="Save the previewed fields to MongoDB.")
    args = parser.parse_args()
    if bool(args.csv) == bool(args.object_id):
        parser.error("Pass Met object IDs or use --csv.")
    if any(object_id <= 0 for object_id in args.object_id):
        parser.error("object_id must be a positive integer.")
    load_dotenv()
    uri = getenv("DB_CONNECTION_STRING")
    if not uri:
        parser.error("Set DB_CONNECTION_STRING before running the backfill.")

    environ.setdefault("SSL_CERT_FILE", certifi.where())
    client, database = connect_database(uri)
    with client:
        collection = database["paintings2"]
        if args.csv:
            raise SystemExit(backfill_catalog(collection, args.csv, apply=args.apply))
        for object_id in dict.fromkeys(args.object_id):
            backfill_painting(collection, object_id, apply=args.apply)


if __name__ == "__main__":
    main()
