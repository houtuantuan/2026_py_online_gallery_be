import json
from urllib.parse import parse_qs

from fastapi import HTTPException, Request
from pydantic import BaseModel


async def read_body[T: BaseModel](
    request: Request, model: type[T], *, form_booleans: tuple[str, ...] = ()
) -> T:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise HTTPException(413, "Request body is too large")
        body.extend(chunk)

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        if content_type == "application/json":
            data = json.loads(body)
        elif content_type == "application/x-www-form-urlencoded":
            fields = parse_qs(body.decode("utf-8"), keep_blank_values=True)
            data = {key: values[0] for key, values in fields.items()}
            for key in form_booleans:
                if data.get(key) in ("true", "false"):
                    data[key] = data[key] == "true"
        else:
            raise HTTPException(415, "Expected JSON or form data")
        return model.model_validate(data)
    except (ValueError, RecursionError):
        fields = ", ".join(model.model_fields)
        raise HTTPException(400, f"Expected nonempty fields: {fields}") from None


def request_schema(model: type[BaseModel]) -> dict:
    return {
        "requestBody": {
            "required": True,
            "content": {
                media_type: {"schema": model.model_json_schema()}
                for media_type in ("application/json", "application/x-www-form-urlencoded")
            },
        },
    }
