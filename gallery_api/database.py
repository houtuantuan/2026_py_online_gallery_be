from contextlib import asynccontextmanager
from os import getenv

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool


@asynccontextmanager
async def lifespan(app):
    app.state.paintings = None
    app.state.users = None
    app.state.likes = None
    uri = getenv("DB_CONNECTION_STRING")
    if not uri:
        yield
        return

    def connect():
        client = MongoClient(uri, timeoutMS=5000, tz_aware=True)
        try:
            name = getenv("DB_NAME")
            database = client[name] if name else client.get_default_database("test")
            client.admin.command("ping")
            return client, database
        except BaseException:
            client.close()
            raise

    try:
        client, database = await run_in_threadpool(connect)
    except (PyMongoError, ValueError):
        raise RuntimeError("MongoDB startup failed. Check the connection settings.") from None

    try:
        app.state.paintings = database["paintings2"]
        app.state.users = database["users"]
        app.state.likes = database["usersTaste"]
        yield
    finally:
        await run_in_threadpool(client.close)
        app.state.paintings = None
        app.state.users = None
        app.state.likes = None
