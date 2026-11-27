from typing import Annotated, Any

from bson import ObjectId
from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder

from gallery_api.auth import current_user

router = APIRouter(prefix="/users", tags=["Saved likes"])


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
