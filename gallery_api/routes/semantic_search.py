from array import array
from heapq import nlargest
from math import hypot, sumprod
from os import getenv
from threading import Lock
from time import monotonic
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pymongo.errors import PyMongoError

from gallery_api.routes.gallery import VISIBLE_PAINTINGS, public_painting, title_matches
from gallery_api.services.embeddings import MODEL, embed_text

router = APIRouter()


class VectorCache:
    def __init__(self) -> None:
        self._lock = Lock()
        self._expires_at = 0.0
        self._vectors = {}

    def load(self, collection) -> dict:
        with self._lock:
            if monotonic() < self._expires_at:
                return self._vectors

            vectors = {}
            for document in collection.find({"model": MODEL}, {"vector": 1}):
                vector = array("f", document["vector"])
                magnitude = hypot(*vector)
                if magnitude:
                    vectors[document["_id"]] = (vector, magnitude)
            self._vectors = vectors
            self._expires_at = monotonic() + (120 if vectors else 10)
            return vectors


def semantic_matches(request: Request, query: str, limit: int, api_key: str) -> list[dict[str, Any]] | None:
    paintings = request.app.state.paintings
    vectors = request.app.state.semantic_vectors.load(paintings.database["painting_embeddings"])
    if not vectors:
        return None

    eligible = [
        painting["_id"]
        for painting in paintings.find(VISIBLE_PAINTINGS, {"_id": 1})
        if painting["_id"] in vectors
    ]
    if not eligible:
        return None

    query_vector = embed_text(f"task: search result | query: {query}", api_key, timeout=4)
    query_length = hypot(*query_vector)
    if not query_length:
        return None

    scores = (
        (sumprod(query_vector, vector) / (query_length * magnitude), painting_id)
        for painting_id in eligible
        for vector, magnitude in (vectors[painting_id],)
        if len(vector) == len(query_vector)
    )
    ranked_ids = [painting_id for _, painting_id in nlargest(limit, scores)]
    if not ranked_ids:
        return None

    matches = {
        painting["_id"]: public_painting(painting)
        for painting in paintings.find({**VISIBLE_PAINTINGS, "_id": {"$in": ranked_ids}})
    }
    return [matches[painting_id] for painting_id in ranked_ids if painting_id in matches]


@router.get("/gallery/semantic-search", summary="Search paintings by meaning")
def semantic_search(
    request: Request,
    response: Response,
    q: Annotated[str, Query(min_length=1, max_length=250)],
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> list[dict[str, Any]]:
    query = q.strip()
    if not query:
        raise HTTPException(400, "Enter a search query")

    paintings = request.app.state.paintings
    api_key = getenv("GEMINI_API_KEY")
    if paintings is not None and api_key and getenv("SEMANTIC_SEARCH_ENABLED") == "1":
        try:
            matches = semantic_matches(request, query, limit, api_key)
        except (RuntimeError, PyMongoError):
            matches = None
        if matches is not None:
            response.headers["X-Search-Mode"] = "semantic"
            return matches

    response.headers["X-Search-Mode"] = "title"
    return title_matches(request, query, limit)
