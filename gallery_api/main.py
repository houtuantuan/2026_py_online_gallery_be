from re import escape
from typing import Annotated, Any

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse
from pymongo.errors import PyMongoError

from gallery_api.database import lifespan

app = FastAPI(title="Online Gallerie", lifespan=lifespan)


@app.exception_handler(PyMongoError)
async def database_error(request: Request, exc: PyMongoError):
    return JSONResponse(status_code=503, content={"detail": "Gallery database unavailable"})


def public_painting(document: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "_id", "title", "period", "primaryImage", "primaryImageSmall",
        "classification", "objectDate", "objectBeginDate", "objectEndDate",
        "medium", "dimensions", "objectURL", "artistDisplayName",
        "artistDisplayBio", "objectId", "__v",
    )
    painting = {field: document[field] for field in fields if field in document}
    return jsonable_encoder(painting, custom_encoder={ObjectId: str})

PAINTINGS = [
    {"_id": "1", "title": "Morning on the River", "objectBeginDate": 1850},
    {"_id": "2", "title": "A Quiet Garden", "objectBeginDate": 1870},
    {"_id": "3", "title": "Evening by the Sea", "objectBeginDate": 1890},
]


@app.get("/", response_class=HTMLResponse)
def root() -> str:
    return "Hello World!"


@app.get("/gallery")
def list_paintings(
    request: Request,
    item_offset: Annotated[int, Query(alias="itemOffset", ge=0)] = 0,
    limit: Annotated[int, Query(ge=0)] = 0,
    begin_year: Annotated[int | None, Query(alias="beginYear")] = None,
    end_year: Annotated[int | None, Query(alias="endYear")] = None,
) -> list[dict[str, Any]]:
    collection = request.app.state.paintings
    if collection is not None:
        filters = {}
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


@app.get("/gallery/search")
def search_paintings(request: Request, q: str) -> list[dict[str, Any]]:
    collection = request.app.state.paintings
    if collection is not None:
        matches = collection.find({"title": {"$regex": escape(q), "$options": "i"}})
        return [public_painting(document) for document in matches]

    search_text = q.casefold()
    return [
        painting
        for painting in PAINTINGS
        if search_text in painting["title"].casefold()
    ]


@app.get(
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
