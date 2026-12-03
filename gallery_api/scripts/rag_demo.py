import json
import ssl
from os import environ, getenv
from re import findall
from urllib.request import Request, urlopen

import certifi
from dotenv import load_dotenv

from gallery_api.database import connect_database
from gallery_api.routes.semantic_search import VectorCache, semantic_matches


def cited_source_numbers(answer: str, source_count: int) -> list[int]:
    # Collect valid citation numbers once, in the order they appear.
    citations = []
    for number in findall(r"\[([0-9]+)\]", answer):
        citation = int(number)
        if not 1 <= citation <= source_count:
            raise ValueError("Gemini cited a source number outside the retrieved records.")
        if citation not in citations:
            citations.append(citation)
    return citations

def extract_answer(response: dict) -> str | None:
    # Read the first text part when Gemini returns one.
    candidates = response.get("candidates")
    if not candidates:
        return None
    parts = candidates[0].get("content", {}).get("parts")
    if not parts:
        return None
    return parts[0].get("text")

def generate_answer(context: dict, api_key: str) -> str | None:
    # Ask Gemini to answer the question using the retrieved catalog records.
    prompt = (
        "You are a gallery guide speaking to a visitor in front of a painting. "
        "Answer in two or three conversational sentences. Open with a specific detail that gives "
        "the visitor a reason to pause. Use plain text with no Markdown. Avoid stock openings, "
        "generic praise, and sentimental language that could fit any painting.\n"
        "When selected_source is present, it identifies the painting the visitor is asking about. "
        "Use only facts supported by the records and cite the records by number, for example [1]. "
        "If a detail needed to answer the question is missing, say so briefly.\n"
        "For questions about what to spot, start with one or two subjects named in the catalog tags. "
        "When those details suggest a personal connection, offer one brief invitation to look again, "
        "imagine being there, or notice what the scene brings to mind. Ground the invitation in those "
        "specific subjects. Leave the feeling open instead of assigning a mood to the painting or "
        "telling the visitor what to feel. Only describe positions, colors, lighting, or brushwork "
        "when the records explicitly support those details. For factual questions such as how a work "
        "entered the collection, answer directly without forcing a reflective question.\n"
    )
    prompt += json.dumps(context, ensure_ascii=False)
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    request = Request(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    tls = ssl.create_default_context(cafile=certifi.where())
    with urlopen(request, context=tls, timeout=35) as response:
        result = json.load(response)
    return extract_answer(result)


def ask_gallery(
    collection, cache: VectorCache, question: str, api_key: str, *, selected_painting: dict | None = None
) -> tuple[str, list[dict]]:
    # Retrieve relevant paintings and return Gemini's answer with its cited sources.
    paintings = semantic_matches(collection, cache, question, 3, api_key) or []
    if selected_painting is not None:
        related = [painting for painting in paintings if painting["_id"] != selected_painting["_id"]]
        paintings = [selected_painting, *related[:2]]
    if not paintings:
        raise ValueError("No painting records found for this question.")

    catalog_records = []
    for source_number, painting in enumerate(paintings, start=1):
        record = {
            "source": source_number,
            "title": painting.get("title"),
            "artistDisplayName": painting.get("artistDisplayName"),
            "medium": painting.get("medium"),
            "date": painting.get("objectDate"),
        }
        # Include extra catalog details when the painting has them.
        for field in ("artistDisplayBio", "classification", "period", "creditLine", "accessionYear"):
            value = painting.get(field)
            if isinstance(value, str) and value.strip():
                record[field] = value.strip()
        if painting.get("tags"):
            record["tags"] = painting["tags"]
        catalog_records.append(record)
    context = {"question": question, "paintings": catalog_records}
    if selected_painting is not None:
        context["selected_source"] = 1
    answer = generate_answer(context, api_key)
    if answer is None:
        raise ValueError("Gemini did not return an answer.")
    sources = []
    for source_number in cited_source_numbers(answer, len(paintings)):
        painting = paintings[source_number - 1]
        sources.append({
            "number": source_number,
            "title": painting.get("title"),
            "url": painting.get("objectURL"),
        })
    return answer, sources


if __name__ == "__main__":
    load_dotenv()
    api_key = getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("Set GEMINI_API_KEY in .env to run the demo.")
    uri = getenv("DB_CONNECTION_STRING")
    if not uri:
        raise SystemExit("Set DB_CONNECTION_STRING in .env to read the gallery.")

    question = input("What would you like to know about the paintings? ").strip()
    if not question:
        raise SystemExit("Please enter a question.")
    environ.setdefault("SSL_CERT_FILE", certifi.where())
    client, database = connect_database(uri)
    try:
        with client:
            answer, sources = ask_gallery(database["paintings2"], VectorCache(), question, api_key)
    except ValueError as error:
        raise SystemExit(str(error)) from None

    print(answer)
    if sources:
        print("\nCited sources:")
        for source in sources:
            title = source["title"] or "Untitled"
            url = source["url"] or "No catalog URL"
            print(f"[{source['number']}] {title}: {url}")
