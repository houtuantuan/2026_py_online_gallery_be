# Online Gallerie Python backend

Online Gallerie is migrating its Express API to Python while preserving the React frontend contract and MongoDB artwork IDs. The rebuild will add semantic artwork search and recommendations from saved paintings.

## Run the first milestone

With Python 3.12, run the following from this directory.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

For later sessions, activate `.venv` and run `python run.py` from the project directory. The development server reloads when you save Python changes.

## Read from MongoDB

The gallery listing, title search, and detail endpoints use sample paintings when no `DB_CONNECTION_STRING` is set. To use a staging MongoDB database, add its connection string to your local `.env` and run `python run.py --mongo`. See `.env.example` for the format. The app reads from `paintings2` in the database named in the URI. Set `DB_NAME` if you need to override that name. When neither is specified, the default database is `test`.

Start with `GET /gallery?limit=2`, then copy an `_id` from the response and try `GET /gallery/{painting_id}` in the interactive docs. MongoDB IDs are returned as strings so React can put them in URLs.

Run `curl -i http://127.0.0.1:4000/` from another terminal. Expect HTTP 200 and the body `Hello World!`. Interactive API documentation is available at http://127.0.0.1:4000/docs.

## Lesson 1 · From Express to FastAPI

In Express, `app.get('/', handler)` registers a handler for GET requests to the root URL. In Python, `@app.get("/")` is a decorator that registers the function directly below it. The `-> str` return annotation describes the Python value. The `response_class` controls how FastAPI sends that value over HTTP. We use `HTMLResponse` to match Express's content type for a string response.

In `run.py`, `gallery_api.main:app` tells Uvicorn to import `gallery_api/main.py` and serve its `app` object.

The route handlers live in `gallery_api/routes.py`. They use `@router.get(...)` and `@router.post(...)`, and `main.py` attaches them to the app with `app.include_router(router)`.

Try changing the greeting locally, saving the file, and inspecting the response with curl. Restore the original greeting and check that the response matches again.

## Rebuild milestones

1. Capture the Express contract and port the first route. Source inspection confirmed that the React frontend uses `itemOffset`, `limit`, and both year bounds for browsing, and MongoDB `_id` for detail and like lookups. Staging checks still need to confirm response fields, pagination edge cases, and browser behavior.
2. Port gallery listing, title search, detail, and image fetching. Learn request validation, MongoDB queries, and response serialization.
3. Port accounts and likes. Learn password verification, JWTs, and retry-safe writes.
4. Rehearse data migrations and port the Met importer. Verify ID preservation and safe retries.
5. Add semantic search, followed by recommendations. Learn how embeddings represent artwork metadata, how similarity ranks results, and how to evaluate relevance and fallbacks.
6. Run the React smoke tests and prepare a portfolio demo with sample data, setup instructions, and measured results.
