from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="Online Gallerie")


@app.get("/", response_class=HTMLResponse)
def root() -> str:
    return "Hello World!"
