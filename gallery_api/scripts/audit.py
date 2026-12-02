import json
from os import environ, getenv

import certifi
from dotenv import load_dotenv
from pymongo.errors import PyMongoError

from gallery_api.database import connect_database


def duplicate_groups(collection, key, *stages) -> int:
    results = collection.aggregate([
        *stages,
        {"$group": {"_id": key, "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}},
        {"$count": "groups"},
    ])
    return next(results, {}).get("groups", 0)


def audit_database(database) -> dict:
    users = database["users"]
    likes = database["usersTaste"]
    paintings = database["paintings2"]
    met_id_types = paintings.aggregate([
        {"$group": {"_id": {"$type": "$objectId"}, "count": {"$sum": 1}}},
    ])
    orphan_likes = likes.aggregate([
        {"$set": {"accountId": {
            "$convert": {"input": "$userId", "to": "objectId", "onError": None, "onNull": None},
        }}},
        {"$lookup": {"from": "users", "localField": "accountId", "foreignField": "_id", "as": "account"}},
        {"$match": {"account": {"$size": 0}}},
        {"$count": "count"},
    ])
    return {
        "users": {
            "documents": users.count_documents({}),
            "missing_or_null_emails": users.count_documents({"email": None}),
            "duplicate_email_groups": duplicate_groups(users, "$email", {"$match": {"email": {"$type": "string"}}}),
            "indexes": list(users.index_information()),
        },
        "likes": {
            "documents": likes.count_documents({}),
            "missing_or_null_keys": likes.count_documents({"$or": [{"userId": None}, {"paintingId": None}]}),
            "duplicate_user_painting_pairs": duplicate_groups(
                likes, {"userId": "$userId", "paintingId": "$paintingId"},
                {"$match": {"userId": {"$type": "string"}, "paintingId": {"$type": "string"}}},
            ),
            "likes_without_account": next(orphan_likes, {}).get("count", 0),
            "indexes": list(likes.index_information()),
        },
        "paintings": {
            "documents": paintings.count_documents({}),
            "object_id_types": {row["_id"]: row["count"] for row in met_id_types},
            "duplicate_met_id_groups": duplicate_groups(
                paintings, "$metId",
                {"$match": {"objectId": {"$type": ["int", "long", "string"]}}},
                {"$set": {"metId": {
                    "$convert": {"input": "$objectId", "to": "long", "onError": None, "onNull": None},
                }}},
                {"$match": {"metId": {"$gt": 0}}},
            ),
            "indexes": list(paintings.index_information()),
        },
    }


def main() -> None:
    load_dotenv(".env")
    uri = getenv("DB_CONNECTION_STRING")
    if not uri:
        raise SystemExit("Set DB_CONNECTION_STRING before running the audit.")
    environ.setdefault("SSL_CERT_FILE", certifi.where())
    try:
        client, database = connect_database(uri)
        with client:
            print(json.dumps(audit_database(database), indent=2, sort_keys=True))
    except (PyMongoError, ValueError) as error:
        raise SystemExit(f"Database audit failed ({type(error).__name__}).") from None


if __name__ == "__main__":
    main()
