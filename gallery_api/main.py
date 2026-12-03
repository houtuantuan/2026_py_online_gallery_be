from os import getenv

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import PyMongoError

from gallery_api.routes.accounts import router as auth_router
from gallery_api.routes.gallery import database_error
from gallery_api.routes.gallery import router as gallery_router
from gallery_api.routes.likes import router as likes_router
from gallery_api.routes.rag import router as rag_router
from gallery_api.routes.semantic_search import VectorCache
from gallery_api.routes.semantic_search import router as semantic_search_router
from gallery_api.database import lifespan

app = FastAPI(title="Online Gallerie", lifespan=lifespan)
app.state.semantic_vectors = VectorCache()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in getenv("FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
        if origin.strip()
    ],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["X-Search-Mode"],
)
app.add_exception_handler(PyMongoError, database_error)
app.include_router(semantic_search_router)
app.include_router(rag_router)
app.include_router(gallery_router)
app.include_router(auth_router)
app.include_router(likes_router)
