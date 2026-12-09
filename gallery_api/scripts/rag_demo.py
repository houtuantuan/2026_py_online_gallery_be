import json
import ssl
from base64 import b64encode
from os import environ, getenv
from re import findall
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

import certifi
from dotenv import load_dotenv
from fastapi import HTTPException

from gallery_api.database import connect_database
from gallery_api.routes.semantic_search import VectorCache, semantic_matches
from gallery_api.services.images import fetch_image


def cited_source_numbers(answer: str, source_count: int) -> list[int]:
    # Collect valid citation numbers once, in the order they appear.
    citations = []
    for number in findall(r"\[([0-9]+)\]", answer):
        citation = int(number)
        if not 1 <= citation <= source_count:
            raise ValueError(
                "Gemini cited a source number outside the retrieved records."
            )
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
        "Answer the question first in two or three conversational sentences. For factual or yes/no "
        "questions, state what the records establish or leave uncertain before offering a looking tip. "
        "For questions about fame, say 'The catalog doesn't tell us how widely known this work is' "
        "when the evidence is missing. Then, if helpful, invite the visitor to notice one specific "
        "detail grounded in the records. Use plain text with no Markdown. Avoid stock openings, "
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
    if context.get("perspective") == "feel":
        prompt += (
            "For this Feel response, focus on the selected painting. Start with one catalog detail "
            "and cite it. Then ask one open question that invites the visitor to imagine being there "
            "or reflect on a feeling or memory. Let the visitor decide what they feel. "
            "If subject tags are missing, use the title or another available detail.\n"
        )
    prompt += json.dumps(context, ensure_ascii=False)
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    return extract_answer(request_generation(payload, api_key))


def request_generation(payload: dict, api_key: str) -> dict:
    # Send the Gemini request and return its full response.
    request = Request(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    tls = ssl.create_default_context(cafile=certifi.where())
    with urlopen(request, context=tls, timeout=35) as response:
        return json.load(response)


def analyze_palette(palette: list[str]) -> dict:
    # Rank the swatches by perceived brightness and find the nearest pair.
    #     {
    #     "darkest": "#444a3b",
    #     "lightest": "#c7b58a",
    #     "closest_in_brightness": ["#444a3b", "#72805a"],
    # }
    swatches = []
    for color in dict.fromkeys(color.lower() for color in palette):
        red, green, blue = (int(color[start : start + 2], 16) for start in (1, 3, 5))
        brightness = 0.299 * red + 0.587 * green + 0.114 * blue
        swatches.append((brightness, color))
    swatches.sort()
    result = {"darkest": swatches[0][1], "lightest": swatches[-1][1]}
    if len(swatches) > 1:
        first, second = min(
            zip(swatches, swatches[1:]), key=lambda pair: pair[1][0] - pair[0][0]
        )
        result["closest_in_brightness"] = [first[1], second[1]]
    return result


def request_decor_answer(
    contents: list[dict], palette: list[str], api_key: str
) -> dict:
    # Run the palette function Gemini requests and return its result in a second turn.
    result = request_generation(
        {
            "contents": contents,
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "analyze_palette",
                            "description": "Analyze the extracted swatches supplied with this request.",
                        }
                    ]
                }
            ],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
        },
        api_key,
    )
    candidate = (result.get("candidates") or [{}])[0].get("content", {})
    calls = [
        part["functionCall"]
        for part in candidate.get("parts", [])
        if "functionCall" in part
    ]
    if len(calls) != 1 or calls[0].get("name") != "analyze_palette":
        raise ValueError("Gemini did not request palette analysis.")
    tool_response = {"name": "analyze_palette", "response": analyze_palette(palette)}
    if "id" in calls[0]:
        tool_response["id"] = calls[0]["id"]
    return request_generation(
        {
            "contents": [
                *contents,
                candidate,
                {"role": "user", "parts": [{"functionResponse": tool_response}]},
            ]
        },
        api_key,
    )


def guide_painting(
    painting: dict,
    question: str,
    api_key: str,
    *,
    palette: list[str] | None = None,
    decor: bool = False,
) -> dict:
    # Guide the visitor using the image, available palette, and catalog facts.
    parts = []
    for field in ("primaryImageSmall", "primaryImage"):
        url = painting.get(field)
        if not isinstance(url, str) or not url.strip():
            continue
        try:
            image, mime_type = fetch_image(url.strip())
        except HTTPException:
            continue
        parts.append(
            {
                "inlineData": {
                    "mimeType": mime_type,
                    "data": b64encode(image).decode("ascii"),
                }
            }
        )
        break

    catalog = {
        field: painting.get(field)
        for field in (
            "title",
            "artistDisplayName",
            "objectDate",
            "medium",
            "objectURL",
            "tags",
            "artistDisplayBio",
            "period",
            "classification",
            "dimensions",
            "creditLine",
            "accessionYear",
        )
    }
    prompt = (
        "Guide a visitor who is new to art. Answer their exact question first in plain language. "
        "For factual or yes/no questions, state what the catalog establishes or leaves uncertain "
        "before offering a looking tip. For questions about fame, say the catalog does not establish "
        "how widely known the work is when that information is missing. "
        "Use the image for visual observations and the supplied catalog for facts about the work. "
        "Help the visitor slow down and notice something specific. For color questions, describe one "
        "or two colors in everyday words and invite the visitor to compare how they appear together. "
        "Use extracted_palette as approximate swatches from a digital reproduction. Use the actual "
        "image to locate colors on the canvas. A swatch alone does not establish location, pigment, "
        "or the artist's intention. If the catalog lacks a requested historical fact, say so briefly. "
        "Distinguish documented facts, visible details, and possible interpretations. "
        "Give the visitor one concrete thing to look for when an image is attached. "
        "If there is no image, say so when visual details are requested. "
        "Do not invent source links or add numbered citations yourself.\n"
    )
    context = {"painting": catalog, "question": question}
    if palette:
        context["extracted_palette"] = palette
    if decor:
        prompt += (
            "Suggest a website palette inspired by the painting. Explain how the colors work "
            "together, then suggest a background, a content surface, and an accent when enough "
            "colors are available. Reserve the accent for small elements and explain one concrete "
            "use, such as a button or highlight. Treat readability as more important than using every "
            "swatch, and do not claim accessibility compliance from brightness alone. Keep it brief "
            "and use plain text without Markdown headings, bullets, or code formatting. When tool results "
            "are available, use their brightness relationships and quote the exact HEX swatches. "
            "Otherwise use visible colors if an image is available and skip exact HEX values. "
            "When neither is available, explain that you need the image or swatches to suggest colors.\n"
        )
    parts.append({"text": prompt + json.dumps(context, ensure_ascii=False)})
    contents = [{"role": "user", "parts": parts}]
    if decor and palette:
        result = request_decor_answer(contents, palette, api_key)
    else:
        result = request_generation({"contents": contents}, api_key)
    candidates = result.get("candidates") or [{}]
    candidate = candidates[0]
    answer = "\n".join(
        part["text"]
        for part in candidate.get("content", {}).get("parts", [])
        if part.get("text") and not part.get("thought")
    ).strip()
    if not answer:
        raise ValueError("Gemini did not return a guide answer.")

    sources = []
    catalog_url = catalog["objectURL"]
    if catalog_url and urlsplit(catalog_url).scheme == "https":
        sources.append({"number": 1, "title": catalog["title"], "url": catalog_url})
    return {
        "answer": answer,
        "sources": sources,
        "image_used": any("inlineData" in part for part in parts),
        "search_grounded": False,
        "search_entry_point": None,
    }


def recommend_paintings(collection, cache: VectorCache, painting: dict, api_key: str) -> dict:
    # Retrieve related catalog records and ask Gemini for one reason per result.
    fields = ("title", "artistDisplayName", "period", "objectDate", "medium", "tags")
    selected = {field: painting.get(field) for field in fields}
    details = [value for value in selected.values() if isinstance(value, str) and value.strip()]
    tags = selected["tags"]
    if isinstance(tags, list):
        details.extend(tag for tag in tags if isinstance(tag, str) and tag.strip())
    query = " ".join(details)
    matches = semantic_matches(collection, cache, query, 4, api_key) if query else []
    related = [match for match in matches or [] if match["_id"] != painting["_id"]][:3]
    if not related:
        return {"answer": "No similar paintings found.", "sources": [], "recommendations": []}

    context = {
        "selected": selected,
        "candidates": [{field: match.get(field) for field in fields} for match in related],
    }
    prompt = (
        "For each candidate, explain in one short sentence why a visitor who likes the selected "
        "painting might enjoy it. Keep the candidate order. Use only the supplied catalog details. "
        "Mention a shared subject, period, artist, or material when supported. "
        "If there is no clear similarity, give a concrete reason to compare the two. "
        "Do not infer colors or visual details from missing data.\n"
    )
    result = request_generation({
        "contents": [{"parts": [{"text": prompt + json.dumps(context, ensure_ascii=False)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "ARRAY", "items": {"type": "STRING"},
                "minItems": len(related), "maxItems": len(related),
            },
        },
    }, api_key)
    reasons = json.loads(extract_answer(result) or "null")
    if not isinstance(reasons, list) or len(reasons) != len(related) or any(
        not isinstance(reason, str) or not reason.strip() for reason in reasons
    ):
        raise ValueError("Gemini did not return a reason for each painting.")

    cards = [
        {
            "painting_id": match["_id"],
            "title": match.get("title"),
            "image_url": match.get("primaryImageSmall") or match.get("primaryImage"),
            "reason": reason.strip(),
        }
        for match, reason in zip(related, reasons, strict=True)
    ]
    return {"answer": "Related paintings from the collection", "sources": [], "recommendations": cards}


def ask_gallery(
    collection,
    cache: VectorCache,
    question: str,
    api_key: str,
    *,
    selected_painting: dict | None = None,
    perspective: str | None = None,
) -> tuple[str, list[dict]]:
    # Retrieve relevant paintings and return Gemini's answer with its cited sources.
    paintings = semantic_matches(collection, cache, question, 3, api_key) or []
    if selected_painting is not None:
        related = [
            painting
            for painting in paintings
            if painting["_id"] != selected_painting["_id"]
        ]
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
        for field in (
            "artistDisplayBio",
            "classification",
            "period",
            "creditLine",
            "accessionYear",
        ):
            value = painting.get(field)
            if isinstance(value, str) and value.strip():
                record[field] = value.strip()
        if painting.get("tags"):
            record["tags"] = painting["tags"]
        catalog_records.append(record)
    context = {"question": question, "paintings": catalog_records}
    if selected_painting is not None:
        context["selected_source"] = 1
    if perspective is not None:
        context["perspective"] = perspective
    answer = generate_answer(context, api_key)
    if answer is None:
        raise ValueError("Gemini did not return an answer.")
    sources = []
    for source_number in cited_source_numbers(answer, len(paintings)):
        painting = paintings[source_number - 1]
        sources.append(
            {
                "number": source_number,
                "title": painting.get("title"),
                "url": painting.get("objectURL"),
            }
        )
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
            answer, sources = ask_gallery(
                database["paintings2"], VectorCache(), question, api_key
            )
    except ValueError as error:
        raise SystemExit(str(error)) from None

    print(answer)
    if sources:
        print("\nCited sources:")
        for source in sources:
            title = source["title"] or "Untitled"
            url = source["url"] or "No catalog URL"
            print(f"[{source['number']}] {title}: {url}")
