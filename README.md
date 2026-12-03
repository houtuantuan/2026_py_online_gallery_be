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

Gallery listing and search hide paintings with no image URL or with all stored image URLs confirmed unavailable. Run `python -m gallery_api.scripts.check_images` to check the catalog. Add `--apply` to update availability flags. The check uses HTTP HEAD and keeps paintings with inconclusive results visible unless an earlier check already marked them unavailable.

## Sign in with a staging account

Set `JWT_SECRET` in your local `.env` to a random secret of at least 32 bytes. To generate a secret for staging, run `python -c 'import secrets; print(secrets.token_urlsafe(32))'`. Start with `python run.py --mongo`, then try `POST /auth/signin` in `/docs` using an existing staging account. Successful sign-in returns a token that expires after one hour.

Sign-in and signup return the JWT in the JSON response. React sends it in the `Authorization: Bearer <token>` header on protected requests. A future improvement is to use a server-set `HttpOnly` cookie for authentication.

To create a staging account with `POST /auth/signup`, use a disposable or staging database. Check the `users` collection for existing duplicate or missing emails before adding the unique index. In a MongoDB shell connected to that database, run:

```js
db.users.createIndex({ email: 1 }, { unique: true })
```

Then open `/docs` and submit `firstName`, `lastName`, `email`, and `password`. Signup returns a token on success and HTTP 409 if the email is already in use.

## Save likes in staging

Run `python -m gallery_api.scripts.audit` from the project directory to inspect the database configured in `.env`. The audit reports counts, index names, and Met ID types without printing user emails or changing documents.

Before enabling new likes, check `usersTaste` for duplicate or missing `(userId, paintingId)` pairs. After resolving them, create the compound unique index in the staging database:

```js
db.usersTaste.createIndex({ userId: 1, paintingId: 1 }, { unique: true })
```

Authorize with a token in `/docs`. Send `paintingId`, `paintingTitle`, `paintingUrl`, and `liked: true` to `POST /users/like` to save a like. Send the same `paintingId` and `liked: false` to remove it. Verify the result with `GET /users/like`.

Saving likes and `DELETE /auth/me` require a MongoDB deployment that supports transactions, such as a replica set. Test deletion with a disposable account. It removes the account and its saved likes together. Coordinate cutover so the legacy backend no longer writes likes, since only the Python backend participates in this transaction protocol.

Run `curl -i http://127.0.0.1:4000/` from another terminal. Expect HTTP 200 and the body `Hello World!`. Interactive API documentation is available at http://127.0.0.1:4000/docs.

## Lesson 1 · From Express to FastAPI

In Express, `app.get('/', handler)` registers a handler for GET requests to the root URL. In Python, `@app.get("/")` is a decorator that registers the function directly below it. The `-> str` return annotation describes the Python value. The `response_class` controls how FastAPI sends that value over HTTP. We use `HTMLResponse` to match Express's content type for a string response.

In `run.py`, `gallery_api.main:app` tells Uvicorn to import `gallery_api/main.py` and serve its `app` object.

The route handlers live in `gallery_api/routes/`, in `gallery.py`, `accounts.py`, `likes.py`, and `semantic_search.py`. Each file defines a router, and `main.py` attaches those routers with `app.include_router(...)`.

The reusable image and Gemini code lives in `gallery_api/services/`. The demo and catalog maintenance commands live in `gallery_api/scripts/`.

Try changing the greeting locally, saving the file, and inspecting the response with curl. Restore the original greeting and check that the response matches again.

## Try Gemini embeddings

To try Gemini embeddings with three sample paintings, set `GEMINI_API_KEY` in your local `.env`, then run:

```sh
python -m gallery_api.scripts.embedding_demo "a quiet scene beside water"
```

The demo sends the query and three sample descriptions to Gemini. Python compares the returned vectors and prints the titles ranked by cosine similarity.

To precompute vectors for the MongoDB catalog, set `DB_CONNECTION_STRING` and `GEMINI_API_KEY`, then run:

```sh
python -m gallery_api.scripts.backfill_embeddings
```

Use `--limit 5` to process up to five new or changed paintings. The command sends public artwork metadata to Gemini and saves one vector per painting in `painting_embeddings`. Rerunning it skips unchanged text for the same model, including batches saved before an interruption.

The backfill retries when Gemini reports a per-minute quota limit. If it reports a daily quota limit, rerun the same command after the quota resets.

Set `SEMANTIC_SEARCH_ENABLED=1` in `.env` and start the server with `python run.py --mongo` to try `GET /gallery/semantic-search?q=river+landscape&limit=5` in `/docs`. The route ranks visible paintings with saved vectors and falls back to title search when semantic matching is unavailable. The `X-Search-Mode` response header reports `semantic` or `title`.

## Ask the gallery

Set `RAG_ENABLED=1` with `GEMINI_API_KEY` and `DB_CONNECTION_STRING` in your local `.env`, then start with `python run.py --mongo`. Send a question to `POST /gallery/ask` in `/docs`, for example `{"question":"Recommend a river painting and tell me who painted it."}`. The response contains an `answer` and `sources` with numbered catalog links. The React search page can also call this endpoint when `REACT_APP_BLOG_API` points to the local backend.

## Backend CI/CD

GitHub Actions runs the offline tests for pull requests to `main` and pushes to `main`. Run the same tests locally with `python -m unittest discover -s tests -v`.

To enable deployment, copy the web service's deploy hook from **Render → Settings → Deploy Hook**. In the backend repository, go to **Settings → Environments → RENDER_DEPLOY_HOOK_URL** and add an environment secret named `RENDER_DEPLOY_HOOK_URL` with that URL as its value. After tests pass, the workflow checks that the tested commit is still at the tip of `main`, then asks Render to deploy the latest commit from its configured branch. Use the Render dashboard to confirm which commit went live.

## Rebuild milestones

1. Capture the Express contract and port the first route. Source inspection confirmed that the React frontend uses `itemOffset`, `limit`, and both year bounds for browsing, and MongoDB `_id` for detail and like lookups. Staging checks still need to confirm response fields, pagination edge cases, and browser behavior.
2. Port gallery listing, title search, detail, and image fetching. Learn request validation, MongoDB queries, and response serialization.
3. Port accounts and likes. Learn password verification, JWTs, and retry-safe writes.
4. Rehearse data migrations and port the Met importer. Verify ID preservation and safe retries.
5. Add semantic search, followed by recommendations. Learn how embeddings represent artwork metadata, how similarity ranks results, and how to evaluate relevance and fallbacks.
6. Run the React smoke tests and prepare a portfolio demo with sample data, setup instructions, and measured results.
