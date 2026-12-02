from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from os import environ, getenv

import certifi
from dotenv import load_dotenv
from pymongo import UpdateOne
from pymongo.errors import PyMongoError

from gallery_api.database import connect_database
from gallery_api.services.images import image_available

IMAGE_FIELDS = ("primaryImageSmall", "primaryImage")


def sources(painting: dict) -> set[str]:
    return {
        url.strip()
        for field in IMAGE_FIELDS
        if isinstance(url := painting.get(field), str) and url.strip()
    }


def check_catalog(collection, *, apply: bool) -> dict[str, int]:
    paintings = list(collection.find({}, {**dict.fromkeys(IMAGE_FIELDS, 1), "_imageUnavailable": 1}))
    catalog_urls = set().union(*(sources(painting) for painting in paintings))
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = dict(zip(catalog_urls, pool.map(image_available, catalog_urls), strict=True))

    counts = dict.fromkeys(("available", "unavailable", "no_url", "inconclusive"), 0)
    updates = []
    for painting in paintings:
        urls = sources(painting)
        results = {statuses[url] for url in urls}
        if not urls:
            counts["no_url"] += 1
            continue
        if True in results:
            counts["available"] += 1
            update = {"$unset": {"_imageUnavailable": ""}}
            if not painting.get("_imageUnavailable"):
                continue
        elif results == {False}:
            counts["unavailable"] += 1
            update = {"$set": {"_imageUnavailable": True}}
            if painting.get("_imageUnavailable") is True:
                continue
        else:
            counts["inconclusive"] += 1
            continue

        # A result only applies to the exact URLs that were checked.
        filters = {"_id": painting["_id"], **{field: painting.get(field) for field in IMAGE_FIELDS}}
        updates.append(UpdateOne(filters, update))

    counts["flags_changed"] = 0
    if apply and updates:
        counts["flags_changed"] = collection.bulk_write(updates, ordered=False).modified_count
    return counts


def main() -> None:
    parser = ArgumentParser(description="Check the stored gallery image URLs.")
    parser.add_argument("--apply", action="store_true", help="Update image availability flags.")
    args = parser.parse_args()
    load_dotenv(".env")
    uri = getenv("DB_CONNECTION_STRING")
    if not uri:
        raise SystemExit("Set DB_CONNECTION_STRING before checking images.")
    environ.setdefault("SSL_CERT_FILE", certifi.where())
    try:
        client, database = connect_database(uri)
        with client:
            print(check_catalog(database["paintings2"], apply=args.apply))
    except (PyMongoError, ValueError) as error:
        raise SystemExit(f"Image check failed ({type(error).__name__}).") from None


if __name__ == "__main__":
    main()
