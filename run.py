import uvicorn


if __name__ == "__main__":
    uvicorn.run("gallery_api.main:app", port=4000, reload=True)
