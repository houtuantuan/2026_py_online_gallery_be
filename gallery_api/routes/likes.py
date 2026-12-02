from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, StrictBool
from starlette.concurrency import run_in_threadpool

from gallery_api.auth import current_user
from gallery_api.request_body import read_body, request_schema

router = APIRouter(prefix="/users", tags=["Saved likes"])

LIKE_KEY = [("userId", 1), ("paintingId", 1)]


class LikeInput(BaseModel):
    paintingId: str = Field(min_length=1)
    paintingTitle: str | None = None
    paintingUrl: str | None = None
    liked: StrictBool


def write_like(collection, users, user_id: ObjectId, data: LikeInput) -> None:
    filters = {"userId": str(user_id), "paintingId": data.paintingId}
    if not data.liked:
        collection.delete_many(filters)
        return

    if not data.paintingTitle or not data.paintingUrl:
        raise HTTPException(400, "Saving a like requires paintingTitle and paintingUrl")

    if not any(
        index["key"] == LIKE_KEY and index.get("unique")
        and "partialFilterExpression" not in index and not index.get("sparse")
        for index in collection.index_information().values()
    ):
        raise HTTPException(503, "Saving a like requires a unique index on userId and paintingId")

    update = {"$set": {"paintingTitle": data.paintingTitle, "paintingUrl": data.paintingUrl}}

    def save_like(session):
        # Write to the same account document as delete_me so concurrent changes conflict.
        account = users.update_one({"_id": user_id}, {"$inc": {"likeWriteVersion": 1}}, session=session)
        if account.matched_count == 0:
            raise HTTPException(401, "Account no longer exists", headers={"WWW-Authenticate": "Bearer"})
        collection.update_one(filters, update, upsert=True, session=session)

    with users.database.client.start_session() as session:
        session.with_transaction(save_like)


@router.post(
    "/like",
    summary="Save or remove a painting like",
    response_class=PlainTextResponse,
    openapi_extra=request_schema(LikeInput),
)
async def set_like(
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> str:
    data = await read_body(request, LikeInput, form_booleans=("liked",))
    await run_in_threadpool(
        write_like, request.app.state.likes, request.app.state.users, user["_id"], data
    )
    return "like it!"


def read_likes(request: Request, filters: dict[str, str]) -> list[dict[str, Any]]:
    projection = {
        "_id": 1,
        "userId": 1,
        "paintingId": 1,
        "paintingTitle": 1,
        "paintingUrl": 1,
        "__v": 1,
    }
    return [
        jsonable_encoder(like, custom_encoder={ObjectId: str})
        for like in request.app.state.likes.find(filters, projection)
    ]


@router.get("/like", summary="List the signed-in account's saved likes")
def list_likes(
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> list[dict[str, Any]]:
    return read_likes(request, {"userId": str(user["_id"])})


@router.get("/like/{painting_id}", summary="Find saved likes for one painting")
def get_painting_likes(
    request: Request,
    painting_id: str,
    user: Annotated[dict, Depends(current_user)],
) -> list[dict[str, Any]]:
    return read_likes(request, {"userId": str(user["_id"]), "paintingId": painting_id})
