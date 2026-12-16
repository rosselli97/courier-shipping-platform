from __future__ import annotations

import hmac
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from travelbox.api import app as travelbox_app

from .config import CORS_ORIGIN_REGEX, CORS_ORIGINS, SESSION_COOKIE
from .database import Base, SessionLocal, engine
from .models import User
from .routers import admin, auth, contacts, geo, moovexpress, notifications, payments, quotes, rate_lists, reseller, search, tickets, tracking, travelbox_checkout
from .security import read_session_token
from .seed import seed

logger = logging.getLogger("muvpack")


def apply_migrations() -> None:
    """Aggiunge colonne nuove ai database gia' esistenti (Render Postgres)."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "users" in tables:
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        user_migrations = {
            "must_set_password": "BOOLEAN DEFAULT FALSE",
            "password_token_hash": "VARCHAR(64)",
            "password_token_kind": "VARCHAR(16)",
            "password_token_expires": "TIMESTAMP",
            "account_type": "VARCHAR(16) DEFAULT 'azienda'",
            "rate_lists_customized": "BOOLEAN DEFAULT FALSE",
        }
        for column, sql_type in user_migrations.items():
            if column not in user_columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {column} {sql_type}"))
    if "shipments" not in tables:
        return
    columns = {column["name"] for column in inspector.get_columns("shipments")}
    if "label_token" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE shipments ADD COLUMN label_token VARCHAR(255)"))
    if "pickup_code" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE shipments ADD COLUMN pickup_code VARCHAR(64)"))
    if "provider" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE shipments ADD COLUMN provider VARCHAR(16) DEFAULT 'local'"))
    if "provider_ref" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE shipments ADD COLUMN provider_ref VARCHAR(64)"))


def init_database(attempts: int = 30) -> None:
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
            apply_migrations()
            seed()
            return
        except Exception:
            if attempt == attempts:
                raise
            logger.exception("Database not ready (attempt %s/%s), retrying in 2s", attempt, attempts)
            time.sleep(2)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_database()
    yield


app = FastAPI(title="MUVPACK API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(geo.router, prefix="/api")
app.include_router(quotes.router, prefix="/api")
app.include_router(tracking.router, prefix="/api")
app.include_router(contacts.router, prefix="/api")
app.include_router(reseller.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(search.router, prefix="/api")
app.include_router(payments.router, prefix="/api")
app.include_router(tickets.router, prefix="/api")
app.include_router(travelbox_checkout.router, prefix="/api")
app.include_router(moovexpress.router, prefix="/api")
app.include_router(rate_lists.router, prefix="/api")


@app.middleware("http")
async def travelbox_guard(request: Request, call_next):
    if not request.url.path.startswith("/api/travelbox") or request.method == "OPTIONS":
        return await call_next(request)

    is_checkout = request.url.path == "/api/travelbox/checkout"
    allowed = False
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        user_id = read_session_token(token)
        if user_id:
            db = SessionLocal()
            try:
                user = db.get(User, user_id)
                if user is not None:
                    allowed = user.role == "admin" or (
                        is_checkout and user.role == "reseller" and user.status == "active"
                    )
            finally:
                db.close()

    if not allowed:
        expected = os.getenv("TRAVELBOX_API_KEY", "")
        provided = request.headers.get("X-TravelBox-Key", "")
        if expected and provided and hmac.compare_digest(expected.encode(), provided.encode()):
            allowed = True

    if not allowed:
        return JSONResponse(status_code=403, content={"detail": "Accesso riservato all'amministrazione"})
    return await call_next(request)


app.mount("/api/travelbox", travelbox_app)


@app.get("/api/health")
def health():
    return {"ok": True}


STATIC_DIR = Path(
    os.getenv("MUVPACK_STATIC_DIR", str(Path(__file__).resolve().parent.parent / "static"))
)

if STATIC_DIR.is_dir():
    static_root = STATIC_DIR.resolve()
    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (static_root / full_path).resolve()
        if candidate.is_file() and static_root in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(
            static_root / "index.html",
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
