import json
import logging
from collections import deque
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import uuid4

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from sellerpilot.config import IST, Mode, Settings
from sellerpilot.amc_api import create_amc_router
from sellerpilot.assistant_api import create_assistant_router
from sellerpilot.autopilot import create_autopilot_router
from sellerpilot.campaign_api import create_campaign_router
from sellerpilot.planning_api import create_planning_router
from sellerpilot.dashboard import Dashboard, dashboard
from sellerpilot.daypart_api import create_daypart_router
from sellerpilot.daypart_service import DaypartService, background_tick
from sellerpilot.db import open_engine
from sellerpilot.import_api import create_import_router
from sellerpilot.integrations_api import create_integration_router
from sellerpilot.integrations_contracts import IntegrationProviders
from sellerpilot.integrations_local import integration_providers as build_integration_providers
from sellerpilot.keyword_api import create_keyword_router
from sellerpilot.listing_api import create_listing_router
from sellerpilot.operations_api import create_operations_router
from sellerpilot.profit_api import create_profit_router
from sellerpilot.reporting_api import create_reporting_router
from sellerpilot.recommendation_api import create_recommendation_router
from sellerpilot.reporting_service import ReportsService, reporting_tick
from sellerpilot.report_parser import MAX_FILE
from sellerpilot.seed import seed_all
from sellerpilot.secret_vault import VaultUnavailable
from sellerpilot.security_api import Security, create_security_router
from sellerpilot.security_identity import AUDIT_ACTOR
from sellerpilot.service import Overview, overview

log = logging.getLogger("uvicorn.error")
SCHEMA_REVISION = "0012_account_recovery"


def create_app(settings: Settings | None = None, *, security_guard=None,
               integration_providers: IntegrationProviders | None = None, integration_probe_policy=None) -> FastAPI:
    settings = settings or Settings()
    engine = open_engine(settings.database_url)
    security = Security(engine, settings)
    guard = security_guard if security_guard is not None else security.guard
    integration_providers = integration_providers or build_integration_providers(engine, settings)
    if integration_probe_policy is None and settings.enable_production_adapters:
        integration_probe_policy = lambda family, scope: settings.mode is Mode.PRODUCTION
    repository = integration_providers.demo
    manual = integration_providers.manual if settings.mode is Mode.MANUAL else None
    advertising_provider = integration_providers.advertising(settings.mode)
    requests: deque[float] = deque()
    daypart = DaypartService(engine, settings)
    reporting = ReportsService(engine, settings)
    rate_lock = Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        scheduler = None
        seed_jobs = settings.enable_jobs and settings.mode is Mode.DEMO
        schedule_jobs = settings.enable_dayparting_jobs and settings.mode in {Mode.DEMO, Mode.MANUAL}
        report_jobs = settings.enable_report_jobs and settings.mode in {Mode.DEMO, Mode.MANUAL}
        if seed_jobs or schedule_jobs or report_jobs:
            scheduler = BackgroundScheduler(timezone=IST)
        if seed_jobs:
            scheduler.add_job(
                lambda: seed_all(repository, settings.attribution_days, datetime.now(IST).date()),
                "cron", hour=0, minute=5, id="demo_facts", max_instances=1, coalesce=True
            )
        if schedule_jobs:
            scheduler.add_job(background_tick, "interval", seconds=30, args=[daypart], id="daypart",
                              max_instances=1, coalesce=True, next_run_time=datetime.now(IST))
        if report_jobs:
            scheduler.add_job(reporting_tick, "interval", seconds=60, args=[reporting], id="reporting",
                              max_instances=1, coalesce=True, next_run_time=datetime.now(IST))
        if scheduler:
            scheduler.start()
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=True)
            engine.dispose()

    app = FastAPI(title="SellerPilot AI", version="0.1.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def normalize_vercel_api_prefix(request: Request, call_next):
        # The browser uses /local-api in local Next.js and Vercel deployments.
        # Vercel service rewrites can forward that prefix to FastAPI, while the
        # local Next rewrite removes it before reaching uvicorn. Normalize both
        # forms without changing the public API paths.
        path = request.scope.get("path", "")
        if path == "/local-api" or path.startswith("/local-api/"):
            request.scope["path"] = path[len("/local-api"):] or "/"
        return await call_next(request)

    app.include_router(create_security_router(security))
    app.add_api_route("/api/v1/security/status", security.controls, methods=["GET"], tags=["Local security"])
    app.include_router(create_import_router(engine, settings.mode, repository=manual))
    def approved_discovery(family, scope):
        return integration_providers.discoverable(family) if integration_probe_policy(family, scope) else None

    app.include_router(create_integration_router(engine, settings, integration_providers,
                      discover=approved_discovery if integration_probe_policy is not None else None))
    app.include_router(create_profit_router(engine, settings))
    recommendation_actions = {}
    app.include_router(create_autopilot_router(engine, settings, actions=recommendation_actions))
    app.include_router(create_planning_router(engine, settings, actions=recommendation_actions))
    app.include_router(create_campaign_router(engine, settings, actions=recommendation_actions))
    app.include_router(create_recommendation_router(engine, settings, recommendation_actions))
    app.include_router(create_keyword_router(engine, settings))
    app.include_router(create_daypart_router(engine, settings, daypart))
    app.include_router(create_listing_router(engine, settings))
    app.include_router(create_operations_router(engine, settings))
    app.include_router(create_assistant_router(engine, settings))
    app.include_router(create_reporting_router(engine, settings, reporting))
    app.include_router(create_amc_router(engine, settings))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        if request.url.path.startswith("/api/v1/auth/"):
            return JSONResponse({"detail": "Check the required authentication fields."}, 422)
        fields = [{key: issue[key] for key in ("loc", "msg", "type")} for issue in error.errors()]
        return JSONResponse({"detail": fields}, 422)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = uuid4().hex
        start = monotonic()
        limited = False
        if request.url.path.startswith("/api/v1/"):
            with rate_lock:
                while requests and requests[0] <= start - 60:
                    requests.popleft()
                limited = len(requests) >= settings.requests_per_minute
                if not limited:
                    requests.append(start)
        try:
            size = request.headers.get("content-length", "")
            if limited:
                response = JSONResponse({"detail": "Request limit exceeded"}, 429, headers={"Retry-After": "60"})
            elif request.url.path in {"/api/v1/imports/preview", "/api/v1/imports/commit"} and size.isdigit() and int(size) > MAX_FILE + 65_536:
                response = JSONResponse({"detail": "Maximum file size is 8 MiB"}, 413)
            else:
                response = await run_in_threadpool(guard, request)
                if response is None:
                    identity = getattr(request.state, "identity", None)
                    actor = AUDIT_ACTOR.set(f"operator:{identity.user}" if identity else "local-operator")
                    try:
                        response = await call_next(request)
                    finally:
                        AUDIT_ACTOR.reset(actor)
        except VaultUnavailable:
            response = JSONResponse({"detail": "The local security vault is unavailable."}, 503)
        except SQLAlchemyError:
            response = JSONResponse({"detail": "Local datastore unavailable"}, 503)
        except Exception as exc:
            log.error(json.dumps({"event": "request_error", "type": type(exc).__name__, "request_id": request_id}))
            response = JSONResponse({"detail": "Internal server error"}, 500)
        route = request.scope.get("route")
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        log.info(json.dumps({
            "event": "request", "request_id": request_id, "method": request.method,
            "route": getattr(route, "path", None), "status": response.status_code,
            "duration_ms": round((monotonic() - start) * 1000, 2),
        }))
        return response

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        with engine.connect() as connection:
            revisions = set(connection.scalars(text("SELECT version_num FROM alembic_version")))
        if revisions != {SCHEMA_REVISION}:
            return JSONResponse({"status": "unavailable", "reason": "schema_revision"}, 503)
        return {"status": "ready", "database": engine.dialect.name, "mode": settings.mode}

    @app.get("/api/v1/overview", response_model=Overview)
    def get_overview(days: Annotated[int, Query(ge=1, le=90)] = 14):
        end = datetime.now(IST).date()
        start = end - timedelta(days=days - 1)
        window = settings.attribution_days
        rows = advertising_provider.daily_rows(start, end, window) if advertising_provider else []
        return overview(rows, settings.mode, start, end, window)

    @app.get("/api/v1/dashboard", response_model=Dashboard)
    def get_dashboard(
        days: Annotated[int, Query(ge=1, le=90)] = 30,
        start: date | None = None,
        end: date | None = None,
    ):
        today = datetime.now(IST).date()
        if (start is None) != (end is None):
            raise HTTPException(422, "Supply both start and end dates")
        if start is None or end is None:
            end = today
            start = end - timedelta(days=days - 1)
        if not date(2000, 1, 1) <= start <= end <= today or (end - start).days >= 90:
            raise HTTPException(422, "Select an inclusive range of 1–90 days ending no later than today in India")
        window = settings.attribution_days
        first = start - (end - start) - timedelta(days=1)
        rows = advertising_provider.daily_rows(first, end, window) if advertising_provider else []
        latest = repository.latest_fact_day(window) if settings.mode is Mode.DEMO else None
        if manual:
            latest = manual.latest_fact_day()
        result = dashboard(rows, settings.mode, start, end, window, latest)
        return manual.add_business(result, rows, start, end) if manual else result

    return app


app = create_app()
