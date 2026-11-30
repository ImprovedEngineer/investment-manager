from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from .core import DomainError
from .db import Session
from .http import DB
from .services.common import initialize
from .routes import accounts, advisor, workspace


@asynccontextmanager
async def lifespan(app):
    with Session.begin() as db:
        # Migration service completed before startup; no DDL in runtime.
        db.execute(text("SELECT pg_advisory_xact_lock(82476320)"))
        initialize(db)
    yield


app = FastAPI(
    title="Stock Advisor",
    version="2.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


@app.exception_handler(DomainError)
async def domain_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(IntegrityError)
async def constraint_error(request, exc):
    return JSONResponse(
        status_code=409,
        content={
            "detail": "Conflicting or duplicate record; refresh and review the submitted data."
        },
    )


@app.get("/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": "2.1.0"}


app.include_router(accounts.router)
app.include_router(advisor.router)
app.include_router(workspace.router)
