from os import getenv
from typing import Annotated, Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from gallery_api.routes.gallery import VISIBLE_PAINTINGS, public_painting
from gallery_api.scripts.rag_demo import ask_gallery, guide_painting, recommend_paintings

router = APIRouter()


class GalleryQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=250)
    painting_id: str | None = None
    perspective: Literal["feel", "guide", "decor", "similar"] | None = None
    palette: list[Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]] = Field(
        default_factory=list, max_length=5
    )


@router.post("/gallery/ask", summary="Ask the gallery guide a question")
def ask_paintings(body: GalleryQuestion, request: Request) -> dict:
    # Return the guide's answer and cited catalog links as JSON.
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Enter a question")
    if body.perspective == "feel" and body.painting_id is None:
        raise HTTPException(400, "Choose a painting for the Feel perspective")
    if body.perspective in ("guide", "decor", "similar") and body.painting_id is None:
        raise HTTPException(400, "Choose a painting for the guide")

    api_key = getenv("GEMINI_API_KEY")
    paintings = request.app.state.paintings
    if getenv("RAG_ENABLED") != "1" or not api_key or paintings is None:
        raise HTTPException(503, "Gallery guide is unavailable")

    painting_context = {}
    if body.perspective is not None:
        painting_context["perspective"] = body.perspective
    if body.painting_id is not None:
        if not ObjectId.is_valid(body.painting_id):
            raise HTTPException(400, "Invalid painting ID")
        document = paintings.find_one({**VISIBLE_PAINTINGS, "_id": ObjectId(body.painting_id)})
        if document is None:
            raise HTTPException(404, "Painting not found")
        painting_context["selected_painting"] = public_painting(document)

    try:
        if body.perspective == "similar":
            return recommend_paintings(
                paintings, request.app.state.semantic_vectors,
                painting_context["selected_painting"], api_key,
            )
        if body.perspective in ("guide", "decor"):
            return guide_painting(
                painting_context["selected_painting"], question, api_key,
                palette=body.palette, decor=body.perspective == "decor",
            )
        answer, sources = ask_gallery(
            paintings, request.app.state.semantic_vectors, question, api_key, **painting_context
        )
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(502, "Gallery guide could not answer this question") from None

    return {"answer": answer, "sources": sources}
