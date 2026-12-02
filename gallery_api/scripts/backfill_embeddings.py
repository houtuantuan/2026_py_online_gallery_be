import argparse
from datetime import datetime, timezone
from hashlib import sha256
from itertools import batched
from os import environ, getenv

import certifi
from dotenv import load_dotenv
from pymongo import ReplaceOne
from pymongo.errors import PyMongoError

from gallery_api.database import connect_database
from gallery_api.services.embeddings import MODEL, embed_texts

FIELDS = {
    "artistDisplayName": "Artist",
    "medium": "Medium",
    "period": "Period",
    "objectDate": "Date",
    "classification": "Classification",
}
BATCH_SIZE = 20


def painting_text(painting: dict) -> str | None:
    title = painting.get("title")
    title = title.strip() if isinstance(title, str) else ""
    details = [
        f"{label}: {value.strip()}"
        for field, label in FIELDS.items()
        if isinstance(value := painting.get(field), str) and value.strip()
    ]
    if not title and not details:
        return None
    return f"title: {title or 'none'} | text: {'. '.join(details) or title}"


def backfill(database, api_key: str, limit: int) -> None:
    paintings = database["paintings2"]
    embeddings = database["painting_embeddings"]
    fields = dict.fromkeys(("title", *FIELDS), 1)
    saved = {
        item["_id"]: item["fingerprint"]
        for item in embeddings.find({"model": MODEL, "fingerprint": {"$exists": True}}, {"fingerprint": 1})
    }
    pending = []
    skipped = 0
    for painting in paintings.find({}, fields).sort("_id", 1):
        source = painting_text(painting)
        fingerprint = sha256(source.encode()).hexdigest() if source else None
        if not source or saved.get(painting["_id"]) == fingerprint:
            skipped += 1
            continue
        pending.append((painting["_id"], source, fingerprint))
        if limit and len(pending) == limit:
            break

    written = 0
    for batch in batched(pending, BATCH_SIZE):
        vectors = embed_texts([source for _, source, _ in batch], api_key)
        now = datetime.now(timezone.utc)
        updates = [
            ReplaceOne({"_id": painting_id}, {
                "_id": painting_id,
                "paintingId": painting_id,
                "model": MODEL,
                "fingerprint": fingerprint,
                "vector": vector,
                "updatedAt": now,
            }, upsert=True)
            for (painting_id, _, fingerprint), vector in zip(batch, vectors, strict=True)
        ]
        embeddings.bulk_write(updates, ordered=False)
        written += len(updates)
        print(f"Saved {written}/{len(pending)} embeddings.", flush=True)
    print(f"Finished. Saved {written}; skipped {skipped} unchanged or empty records.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Save Gemini vectors for catalog paintings.")
    parser.add_argument("--limit", type=int, default=0, help="Maximum new or changed paintings to embed.")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit cannot be negative")
    load_dotenv(".env")
    uri = getenv("DB_CONNECTION_STRING")
    api_key = getenv("GEMINI_API_KEY")
    if not uri or not api_key:
        parser.error("Set DB_CONNECTION_STRING and GEMINI_API_KEY in your local .env.")
    environ.setdefault("SSL_CERT_FILE", certifi.where())
    try:
        client, database = connect_database(uri)
        with client:
            backfill(database, api_key, args.limit)
    except RuntimeError as error:
        parser.exit(1, f"{error} Rerun to resume from the last saved batch.\n")
    except PyMongoError as error:
        parser.exit(1, f"MongoDB backfill failed ({type(error).__name__}). Rerun to resume.\n")


if __name__ == "__main__":
    main()
