import argparse
from math import hypot
from os import getenv

from dotenv import load_dotenv

from gallery_api.services.embeddings import embed_text

PAINTINGS = [
    ("Morning on the River", "Oil on canvas. A quiet landscape with trees along the water."),
    ("A Quiet Garden", "Watercolor. Flowers and shrubs beside a winding garden path."),
    ("Evening by the Sea", "Oil on canvas. A stormy coast with waves breaking against rocks."),
]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Compare how closely two vectors point in the same direction."""
    magnitude = hypot(*left) * hypot(*right)
    if not magnitude:
        raise ValueError("Cannot compare a zero-length vector.")
    dot_product = sum(a * b for a, b in zip(left, right, strict=True))
    return dot_product / magnitude


def main() -> None:
    parser = argparse.ArgumentParser(description="Rank three sample paintings with Gemini.")
    parser.add_argument("query", help="Describe the kind of painting you want to find.")
    args = parser.parse_args()
    load_dotenv(".env")
    api_key = getenv("GEMINI_API_KEY")
    if not api_key:
        parser.exit(1, "Set GEMINI_API_KEY in your local .env before running the demo.\n")

    try:
        query_vector = embed_text(f"task: search result | query: {args.query}", api_key)
        matches = []
        for title, description in PAINTINGS:
            painting_vector = embed_text(f"title: {title} | text: {description}", api_key)
            score = cosine_similarity(query_vector, painting_vector)
            matches.append((score, title))
    except (RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    for score, title in sorted(matches, reverse=True):
        print(f"{score:.3f}  {title}")


if __name__ == "__main__":
    main()
