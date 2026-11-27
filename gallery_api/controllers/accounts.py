from datetime import datetime, timezone
from os import getenv
from typing import Annotated

import bcrypt
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from gallery_api.auth import (
    SignInCredentials,
    SignUpCredentials,
    create_token,
    current_user,
    has_unique_email_index,
    password_matches,
)

from gallery_api.request_body import read_body, request_schema

router = APIRouter(prefix="/auth", tags=["Accounts"])


@router.post(
    "/signup",
    summary="Create an account",
    response_model=dict[str, str],
    responses={409: {"description": "Email already registered"}},
    openapi_extra=request_schema(SignUpCredentials),
)
async def sign_up(request: Request) -> dict[str, str] | JSONResponse:
    credentials = await read_body(request, SignUpCredentials)
    try:
        password = credentials.password.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(400, "Password must be valid UTF-8") from None
    if len(password) > 72:
        raise HTTPException(400, "Password must be at most 72 UTF-8 bytes")

    users = request.app.state.users
    secret = getenv("JWT_SECRET", "")
    if users is None or len(secret.encode("utf-8")) < 32:
        raise HTTPException(503, "Signup is unavailable")
    if not await run_in_threadpool(has_unique_email_index, users):
        raise HTTPException(503, "Signup requires a unique index on users.email")

    password_hash = await run_in_threadpool(bcrypt.hashpw, password, bcrypt.gensalt(rounds=12))
    document = credentials.model_dump(exclude={"password"})
    document["password"] = password_hash.decode("ascii")
    document["createdAt"] = datetime.now(timezone.utc)
    try:
        result = await run_in_threadpool(users.insert_one, document)
    except DuplicateKeyError:
        return JSONResponse(status_code=409, content={"error": "Email already registered"})
    return create_token(result.inserted_id, secret)


@router.post(
    "/signin",
    summary="Sign in to an existing account",
    response_model=dict[str, str],
    responses={401: {"description": "Invalid email or password"}},
    openapi_extra=request_schema(SignInCredentials),
)
async def sign_in(request: Request) -> dict[str, str] | JSONResponse:
    credentials = await read_body(request, SignInCredentials)
    users = request.app.state.users
    secret = getenv("JWT_SECRET", "")
    if users is None or len(secret.encode("utf-8")) < 32:
        raise HTTPException(503, "Sign-in is unavailable")

    user = await run_in_threadpool(
        users.find_one, {"email": credentials.email}, {"password": 1}
    )
    password_hash = user.get("password") if user else None
    if not isinstance(password_hash, str) or not await run_in_threadpool(
        password_matches, credentials.password, password_hash
    ):
        return JSONResponse(status_code=401, content={"error": "Invalid email or password"})

    return create_token(user["_id"], secret)


@router.get(
    "/me",
    summary="Get the signed-in account",
    responses={401: {"description": "Missing or invalid bearer token"}},
)
def get_me(user: Annotated[dict, Depends(current_user)]) -> dict:
    """Return the current account's public profile fields."""
    return jsonable_encoder(user, custom_encoder={ObjectId: str})


@router.delete("/me", summary="Delete the signed-in account and its likes")
def delete_me(
    request: Request,
    user: Annotated[dict, Depends(current_user)],
) -> dict[str, str]:
    user_id = user["_id"]
    users = request.app.state.users
    likes = request.app.state.likes

    def delete_account(session):
        result = users.delete_one({"_id": user_id}, session=session)
        if result.deleted_count == 0:
            raise HTTPException(401, "Account no longer exists", headers={"WWW-Authenticate": "Bearer"})
        likes.delete_many({"userId": str(user_id)}, session=session)

    with users.database.client.start_session() as session:
        session.with_transaction(delete_account)

    return {"success": f"User with id of {user_id} was deleted"}
