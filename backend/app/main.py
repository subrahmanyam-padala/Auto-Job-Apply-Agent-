from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.api.v1.router import api_router
from backend.app.core.config import get_settings
from backend.app.core.http import RequestControls
from backend.app.db.session import engine

settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    debug=settings.DEBUG,
)

app.include_router(api_router, prefix=settings.API_V1_PREFIX)
app.add_middleware(RequestControls, settings=settings)

web_dir = Path(settings.WEB_DIST_DIR)
if (web_dir / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    index = web_dir / "index.html"
    if not index.is_file():
        raise HTTPException(404, "Build the dashboard or run its Vite dev server.")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
def readiness() -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable.") from exc
    return {"status": "ready"}
