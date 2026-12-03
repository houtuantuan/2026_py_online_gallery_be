import unittest
from unittest.mock import Mock, patch

from fastapi import Response

from gallery_api.main import app
from gallery_api.routes.rag import GalleryQuestion, ask_paintings
from gallery_api.routes.semantic_search import semantic_search
from gallery_api.scripts.rag_demo import cited_source_numbers, extract_answer


class GalleryTests(unittest.TestCase):
    def test_api_registers_search_and_guide(self):
        # Check that both gallery endpoints are included in FastAPI.
        paths = app.openapi()["paths"]
        self.assertIn("get", paths["/gallery/semantic-search"])
        self.assertIn("post", paths["/gallery/ask"])

    def test_semantic_search_falls_back_to_title(self):
        # Check that sample mode works without Gemini or MongoDB.
        request = Mock()
        request.app.state.paintings = None
        response = Response()

        results = semantic_search(request, response, "quiet", 1)

        self.assertEqual(response.headers["X-Search-Mode"], "title")
        self.assertEqual(results[0]["title"], "A Quiet Garden")

    def test_guide_returns_answer_and_sources(self):
        # Check the data the guide returns to React.
        request = Mock()
        sources = [{"number": 1, "title": "River Scene", "url": "https://example.test/river"}]
        with patch.dict("os.environ", {"RAG_ENABLED": "1", "GEMINI_API_KEY": "test-key"}):
            with patch("gallery_api.routes.rag.ask_gallery", return_value=("River Scene [1].", sources)) as ask:
                result = ask_paintings(GalleryQuestion(question="  Find a river painting.  "), request)

        ask.assert_called_once_with(
            request.app.state.paintings, request.app.state.semantic_vectors,
            "Find a river painting.", "test-key",
        )
        self.assertEqual(result, {"answer": "River Scene [1].", "sources": sources})

    def test_citations_must_reference_retrieved_records(self):
        # Check that repeated citations are deduplicated and invalid numbers are rejected.
        self.assertEqual(cited_source_numbers("See [2], then [1], then [2].", 2), [2, 1])
        with self.assertRaises(ValueError):
            cited_source_numbers("See [3].", 2)

    def test_extract_answer_handles_empty_reply(self):
        # Check both a missing response and a successful text response.
        self.assertIsNone(extract_answer({"candidates": [{"content": {"parts": []}}]}))
        reply = {"candidates": [{"content": {"parts": [{"text": "River Scene [1]."}]}}]}
        self.assertEqual(extract_answer(reply), "River Scene [1].")
