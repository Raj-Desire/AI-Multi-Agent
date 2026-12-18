import os
import asyncio
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from app.core.file_logging import attach_file_logging

attach_file_logging()  # only when APP_LOG_FILE is set

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from app.api.v1.twilio import router as twilio_router
from app.api.v1.plivo import router as plivo_router
from app.api.v1.telephony import router as telephony_router
from app.api.v1.calls import router as calls_router
from app.api.v1.auth import router as auth_router
from app.api.v1.admin import router as admin_router
from app.api.v1.superadmin import router as superadmin_router
from app.api.v1.voice_profiles import superadmin_router as voice_profiles_superadmin_router, org_router as voice_profile_org_router
from app.api.v1.theme import router as theme_router
from app.api.v1.activity import router as activity_router
from app.api.v1.agents import router as agents_router
from app.api.v1.voice import router as voice_router
from app.api.v1.prospects import router as prospects_router
from app.api.v1.campaigns import router as campaigns_router, ws_router as campaigns_ws_router
from app.api.v1.lead_intelligence import router as lead_intelligence_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.think_proxy import router as think_proxy_router
from app.api.v1.credits import router as credits_router, superadmin_credits_router
from app.voice.gateway import router as gateway_router
from app.core.cosmos import init_cosmos_db
from app.services.campaign_dialer import campaign_dialer_engine

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run Cosmos DB container setup and admin user seeding in a background thread
    try:
        await asyncio.to_thread(init_cosmos_db)
    except Exception as e:
        print(f"[Main Startup Error] Cosmos DB init failed: {e}")

    # Start automated outbound dialer engine (opt-in via ENABLE_CAMPAIGN_BACKGROUND_DIALER)
    # Default is false to preserve free tier quota and prevent 24/7 database querying when idle
    dialer_enabled = os.getenv("ENABLE_CAMPAIGN_BACKGROUND_DIALER", "false").lower() in ("true", "1", "yes")
    if dialer_enabled:
        try:
            campaign_dialer_engine.start()
        except Exception as e:
            print(f"[Main Startup Error] Campaign dialer start failed: {e}")
    else:
        print("[CampaignDialer] Continuous background polling disabled (ENABLE_CAMPAIGN_BACKGROUND_DIALER=false). Dialing operates on-demand.")

    # A restart can interrupt post-call analysis; finish those calls so their leads and calendar bookings still appear.
    async def _recover_pending_analytics():
        await asyncio.sleep(20)
        try:
            from app.services.call_session_service import CallSessionService
            await CallSessionService().recover_pending_analytics()
        except Exception as e:
            print(f"[Main Startup] Pending call analytics recovery skipped: {e}")

    recovery_task = asyncio.create_task(_recover_pending_analytics())

    # Keep the platform's Cartesia voice agent pre-built and switch every call to it before the speech credits run out
    # (CARTESIA_BALANCE_MONITOR=false turns this off).
    monitor_task = None
    if os.getenv("CARTESIA_BALANCE_MONITOR", "true").lower() not in ("false", "0", "no"):
        from app.services.cartesia_balance_monitor import run_forever as _cartesia_monitor
        monitor_task = asyncio.create_task(_cartesia_monitor())

    # Check concurrency warning for in-process think proxy registry
    think_proxy_flag = os.getenv("ORCHESTRATOR_THINK_PROXY", "false").lower() in ("true", "1", "yes")
    workers_str = os.getenv("WEB_CONCURRENCY") or os.getenv("WORKERS") or "1"
    try:
        concurrency = int(workers_str)
    except ValueError:
        concurrency = 1
    if think_proxy_flag and concurrency > 1:
        print(
            f"[Startup Warning] ORCHESTRATOR_THINK_PROXY is enabled with multi-worker concurrency ({concurrency} workers). "
            f"The Think Proxy call registry is in-process and requires a single worker or routing requests to the process that holds the call."
        )

    yield

    if monitor_task is not None:
        monitor_task.cancel()

    # Graceful shutdown of dialer worker
    try:
        await campaign_dialer_engine.stop()
    except Exception as e:
        print(f"[Main Shutdown Error] Campaign dialer stop failed: {e}")

    # Close shared think proxy HTTP client
    try:
        from app.api.v1.think_proxy import close_shared_http_client
        await close_shared_http_client()
    except Exception as e:
        print(f"[Main Shutdown] Think proxy client cleanup: {e}")

app = FastAPI(
    title="AI Voice Platform API",
    version="0.3.0",
    description="AI Voice Calling Agent Platform API with Real-Time Spoken Voice Engine",
    lifespan=lifespan
)

# Compress JSON responses (agent lists, call lists, theme ...): ~80% smaller over the network
app.add_middleware(GZipMiddleware, minimum_size=1024)
# Explicit origins only. ALLOWED_ORIGINS is a comma-separated list (e.g. https://app.example.com). Local development
# hosts and the Azure Static Web Apps domain are always allowed. Authentication is a bearer header, not a cookie, so
# credentialed CORS is not needed.
_extra_origins = [o.strip().rstrip("/") for o in (os.getenv("ALLOWED_ORIGINS") or "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_extra_origins,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|https://([a-z0-9-]+\.)+azurestaticapps\.net)$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "ngrok-skip-browser-warning"],
    max_age=86400,
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response

app.include_router(auth_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(superadmin_router, prefix="/api/v1")
app.include_router(voice_profiles_superadmin_router, prefix="/api/v1")
app.include_router(voice_profile_org_router, prefix="/api/v1")
app.include_router(twilio_router, prefix="/api/v1")
app.include_router(plivo_router, prefix="/api/v1")
app.include_router(telephony_router, prefix="/api/v1")
app.include_router(calls_router, prefix="/api/v1")
app.include_router(theme_router, prefix="/api/v1")
app.include_router(activity_router, prefix="/api/v1")
app.include_router(agents_router, prefix="/api/v1")
app.include_router(voice_router, prefix="/api/v1")
app.include_router(prospects_router, prefix="/api/v1")
app.include_router(campaigns_router, prefix="/api/v1")
app.include_router(campaigns_ws_router, prefix="/api/v1")
app.include_router(lead_intelligence_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(gateway_router, prefix="/api/v1")
app.include_router(think_proxy_router, prefix="/api/v1")
app.include_router(credits_router, prefix="/api/v1")
app.include_router(superadmin_credits_router, prefix="/api/v1")


from fastapi.responses import Response

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)

_LAST_HEALTH_TICK = 0.0
HEALTH_TICK_MIN_INTERVAL_SECONDS = 30.0


@app.get("/health/live")
async def health_live():
    # A cron ping still wakes sleeping/free-tier servers and evaluates campaign queues, but this public endpoint
    # can start a dialer cycle at most once per interval, so repeated hits cannot force extra database/dial work.
    global _LAST_HEALTH_TICK
    import time as _time
    now = _time.monotonic()
    if now - _LAST_HEALTH_TICK >= HEALTH_TICK_MIN_INTERVAL_SECONDS:
        _LAST_HEALTH_TICK = now
        try:
            from app.services.campaign_dialer import campaign_dialer_engine
            asyncio.create_task(campaign_dialer_engine.tick())
        except Exception:
            pass
    return {"status": "ok"}

