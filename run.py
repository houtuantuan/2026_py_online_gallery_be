from argparse import ArgumentParser
from os import environ, getenv

import certifi
import uvicorn
from dotenv import load_dotenv


if __name__ == "__main__":
    parser = ArgumentParser(description="Run the gallery development server.")
    parser.add_argument("--mongo", action="store_true", help="Load MongoDB settings from .env.")
    args = parser.parse_args()
    if args.mongo:
        load_dotenv(".env")
        if not getenv("DB_CONNECTION_STRING"):
            parser.error("--mongo requires DB_CONNECTION_STRING")
        environ.setdefault("SSL_CERT_FILE", certifi.where())
    uvicorn.run("gallery_api.main:app", port=4000, reload=True)
