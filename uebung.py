import json

paintings = [
    {"title": "River Scene", "year": 1870},
    {"title": "Old Town", "year": 1820},
    {"title": "Quiet Garden", "year": 1890},
]

# title= []

# for painting in paintings:
#     if painting["year"] >= 1850:
#         title.append(painting["title"])

# title =[
#     painting["title"]
#     for painting in paintings
#     if painting["year"] >= 1850
# ]
# print(title)


# def get_painting_titles(paintings, begin_year):

#     new_title = []
#     for painting in paintings:
#         if painting["year"] >= begin_year:
#             new_title.append(painting["title"])
#     return new_title


# print(get_painting_titles(paintings, 1850))


def build_sources(paintings) -> list[dict]:
    sources = []
    for source_number, painting in enumerate(paintings, start=1):
        sources.append(
            {
                "source": source_number,
                "title": painting.get("title"),
                "year": painting.get("year"),
            }
        )
    return sources


# print(build_sources(paintings))

def build_context(paintings, question) -> dict:
    return {
        "question": question,
        "paintings": build_sources(paintings),
    }

# print(build_context(paintings, "What is the title of the painting from 1870?"))

def build_prompt(context:dict) -> str:
    prompt = "Answer using only these records. If a detail is missing, name it and say the supplied catalog information does not include it.\n"
    prompt += "Cite the records you use by their source number, for example [1].\n"
    prompt += json.dumps(context, ensure_ascii=False)
    return prompt

# print(build_prompt(build_context(paintings, "What is the title of the painting from 1870?")))

def extract_answer(response: dict) -> str | None:
    
    if response.get("candidates") is None or len(response["candidates"]) == 0:
        return None
    if response["candidates"][0]["content"].get("parts") is None or len(response["candidates"][0]["content"]["parts"]) == 0:
        return None
    return response["candidates"][0]["content"]["parts"][0]["text"]

# print(extract_answer({}))

# assert extract_answer({"candidates": []}) is None
# print("Test passed")

reply = {"candidates": [{"content": {"parts": []}}]}
assert extract_answer(reply) is None
print("Test passed")