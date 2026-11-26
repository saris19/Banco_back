"""Entry point: Thesis Project Bank (FastAPI)."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import config
from .database import SessionLocal, create_schema
from .routers import admin, ai, applications, auth, milestones, topics
from .seed import seed_demo_data

# Local development: serve the web interface from FRONTEND_DIR, or from a sibling "frontend" folder.
FRONTEND_DIR = Path(config.FRONTEND_DIR) if config.FRONTEND_DIR else Path(__file__).resolve().parent.parent / "frontend"

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_schema()
    if config.SEED_DEMO_DATA:
        with SessionLocal() as db:
            seed_demo_data(db)
    yield


app = FastAPI(
    title="Thesis Project Bank",
    description=(
        "University thesis-topic bank: professors publish topics, students apply without "
        "duplicating taken topics, and advisors track progress milestones. Includes an "
        "optional AI assistant powered by the Claude API."
    ),
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    same_site="lax",
    https_only=config.COOKIE_SECURE,
    max_age=60 * 60 * 8,
)


@app.middleware("http")
async def disable_api_caching(request: Request, call_next):
    """API responses depend on the logged-in user: no proxy or CDN may cache them."""
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health", include_in_schema=False)
def health_check():
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(topics.router)
app.include_router(applications.router)
app.include_router(milestones.router)
app.include_router(ai.router)
app.include_router(admin.router)

# Serves the web interface locally (in production it is deployed separately on Vercel).
# Mounted last so it never shadows the /api routes.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
