from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from . import account, administration, analysis, auth, harvests, registry, reports, surveys
from .database import connect, prepare
from .engine import FruitEngine
from .local_tree import LocalTreeProvider
from .settings import Settings
from .tree_counting import provider_for


def create_app(settings=None, engine=None):
    settings = settings or Settings()
    local_tree = LocalTreeProvider(settings.tree_local_dir, settings.tree_local_python)

    @asynccontextmanager
    async def lifespan(app):
        if len(settings.secret) < 32 or settings.secret.lower().startswith("replace"):
            raise RuntimeError("Set JWT_SECRET_KEY to a random secret of at least 32 characters in backend/.env.")
        try:
            with connect(settings) as client, ThreadPoolExecutor(max_workers=1) as executor:
                client.admin.command("ping")
                app.state.db = client[settings.database]
                app.state.bucket = prepare(app.state.db)
                app.state.executor = executor
                app.state.jobs = app.state.db.jobs
                app.state.jobs.update_many({"active": True}, {"$set": {"active": False, "status": "interrupted"}})
                app.state.db.surveys.update_many({"running_job": {"$exists": True}}, {"$unset": {"running_job": ""}, "$inc": {"revision": 1}})
                if app.state.tree and app.state.tree.name == "gemini":
                    local_tree.prewarm()
                yield
        finally:
            local_tree.close()

    app = FastAPI(title="Plantation Intelligence", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.assignment_lock = Lock()
    app.state.analysis_stops = {}
    app.state.engine = engine or FruitEngine()
    tree_key = settings.tree_gemini_api_key
    if settings.tree_provider == "gemini" and not tree_key:
        tree_key = app.state.engine.settings().api_key
    app.state.tree = provider_for(settings.tree_provider, tree_key,
                                  preferred_verifier=settings.tree_gemini_verification_model)
    app.state.local_tree = local_tree
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.origins), allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], allow_headers=["*"])
    for router in (auth.router, surveys.router, analysis.router, harvests.router, registry.router, reports.router, administration.router, account.router):
        app.include_router(router, prefix="/api/v1")

    @app.exception_handler(PyMongoError)
    def database_error(request: Request, error: PyMongoError):
        return JSONResponse({"detail": "Application storage is temporarily unavailable."}, status_code=503)

    @app.get("/api/v1/health", tags=["System"])
    def health():
        app.state.db.command("ping")
        return {"status": "ok"}

    return app


app = create_app()
