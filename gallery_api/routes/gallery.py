import json
from re import escape
from typing import Annotated, Any
from urllib.parse import parse_qs

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool

from gallery_api.services.images import fetch_image

router = APIRouter()

VISIBLE_PAINTINGS = {
    "_imageUnavailable": {"$ne": True},
    "$or": [
        {"primaryImage": {"$type": "string", "$regex": r"\S"}},
        {"primaryImageSmall": {"$type": "string", "$regex": r"\S"}},
    ],
}


async def database_error(request: Request, exc: PyMongoError):
    return JSONResponse(status_code=503, content={"detail": "Gallery database unavailable"})


def public_painting(document: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "_id", "title", "period", "primaryImage", "primaryImageSmall",
        "classification", "objectDate", "objectBeginDate", "objectEndDate",
        "medium", "dimensions", "objectURL", "artistDisplayName",
        "artistDisplayBio", "objectId", "__v", "creditLine", "accessionYear", "tags",
    )
    painting = {field: document[field] for field in fields if field in document}
    return jsonable_encoder(painting, custom_encoder={ObjectId: str})


PAINTINGS = [
    {"_id": "1", "title": "Morning on the River", "objectBeginDate": 1850},
    {"_id": "2", "title": "A Quiet Garden", "objectBeginDate": 1870},
    {"_id": "3", "title": "Evening by the Sea", "objectBeginDate": 1890},
]


@router.get("/", response_class=HTMLResponse)
def root() -> str:
    return "Hello World!"


@router.get("/gallery")
def list_paintings(
    request: Request,
    item_offset: Annotated[int, Query(alias="itemOffset", ge=0)] = 0,
    limit: Annotated[int, Query(ge=0)] = 0,
    begin_year: Annotated[int | None, Query(alias="beginYear")] = None,
    end_year: Annotated[int | None, Query(alias="endYear")] = None,
) -> list[dict[str, Any]]:
    collection = request.app.state.paintings
    if collection is not None:
        filters = dict(VISIBLE_PAINTINGS)
        if begin_year is not None and end_year is not None:
            filters["objectBeginDate"] = {"$gte": begin_year, "$lt": end_year}
        page = collection.find(filters).sort("_id", 1).skip(item_offset).limit(limit)
        return [public_painting(document) for document in page]

    paintings = PAINTINGS
    if begin_year is not None and end_year is not None:
        paintings = [
            painting
            for painting in paintings
            if begin_year <= painting["objectBeginDate"] < end_year
        ]

    if limit == 0:
        return paintings[item_offset:]
    return paintings[item_offset : item_offset + limit]


@router.get("/gallery/search")
def search_paintings(request: Request, q: str) -> list[dict[str, Any]]:
    return title_matches(request, q)


def title_matches(request: Request, q: str, limit: int = 0) -> list[dict[str, Any]]:
    collection = request.app.state.paintings
    if collection is not None:
        matches = collection.find({
            **VISIBLE_PAINTINGS, "title": {"$regex": escape(q), "$options": "i"},
        }).limit(limit)
        return [public_painting(document) for document in matches]

    search_text = q.casefold()
    matches = [
        painting
        for painting in PAINTINGS
        if search_text in painting["title"].casefold()
    ]
    return matches[:limit] if limit else matches


@router.post("/gallery/color", summary="Fetch a catalog image for color extraction")
async def gallery_color(request: Request) -> Response:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 8192:
            raise HTTPException(413, "Image request is too large")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        if not body:
            url = None
        elif content_type == "application/json":
            data = json.loads(body)
            if not isinstance(data, dict):
                raise HTTPException(400, "Expected a JSON object")
            url = data.get("url")
        elif content_type == "application/x-www-form-urlencoded":
            url = parse_qs(body.decode("utf-8"), keep_blank_values=True).get("url", [None])[0]
        else:
            raise HTTPException(415, "Expected JSON or form data")
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid image request body") from None

    if url is None or url == "":
        return PlainTextResponse("OK")
    if not isinstance(url, str):
        raise HTTPException(400, "Image URL must be a string")

    image, media_type = await run_in_threadpool(fetch_image, url)
    return Response(image, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})


@router.get(
    "/gallery/{painting_id}",
    summary="Get a painting by ID",
    responses={
        400: {"description": "Invalid MongoDB painting ID"},
        404: {"description": "Painting not found"},
    },
)
def get_painting(request: Request, painting_id: str) -> dict[str, Any]:
    """Return the painting with the requested gallery ID."""
    collection = request.app.state.paintings
    if collection is not None:
        if not ObjectId.is_valid(painting_id):
            raise HTTPException(status_code=400, detail="Invalid MongoDB painting ID")
        document = collection.find_one({"_id": ObjectId(painting_id)})
        if document is not None:
            return public_painting(document)
    else:
        for painting in PAINTINGS:
            if painting["_id"] == painting_id:
                return painting

    raise HTTPException(status_code=404, detail="Painting not found")
