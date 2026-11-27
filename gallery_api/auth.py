from datetime import datetime, timedelta, timezone
from os import getenv
from typing import Annotated

import bcrypt
import jwt
from bson import ObjectId
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

bearer = HTTPBearer(auto_error=False)


class SignInCredentials(BaseModel):
    email: str = Field(min_length=1)
    password: str = Field(min_length=1)


class SignUpCredentials(SignInCredentials):
    firstName: str = Field(min_length=1)
    lastName: str = Field(min_length=1)


def create_token(user_id, secret: str) -> dict[str, str]:
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    token = jwt.encode({"id": str(user_id), "exp": expires_at}, secret, algorithm="HS256")
    return {"token": token}


def has_unique_email_index(users) -> bool:
    return any(
        index["key"] == [("email", 1)]
        and index.get("unique")
        and "partialFilterExpression" not in index
        and not index.get("sparse")
        for index in users.index_information().values()
    )


def password_matches(password: str, password_hash: str) -> bool:
    try:
        # Existing Node bcrypt accounts use only the first 72 UTF-8 bytes.
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("ascii"))
    except ValueError:
        return False


async def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict:
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or missing authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    users = request.app.state.users
    secret = getenv("JWT_SECRET", "")
    if users is None or len(secret.encode("utf-8")) < 32:
        raise HTTPException(503, "Account lookup is unavailable")

    try:
        claims = jwt.decode(
            credentials.credentials, secret, algorithms=["HS256"],
            options={"require": ["id", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise unauthorized from None

    user_id = claims["id"]
    if not isinstance(user_id, str) or not ObjectId.is_valid(user_id):
        raise unauthorized

    user = await run_in_threadpool(
        users.find_one,
        {"_id": ObjectId(user_id)},
        {"_id": 1, "firstName": 1, "lastName": 1, "email": 1, "createdAt": 1, "__v": 1},
    )
    if user is None:
        raise unauthorized
    return user
