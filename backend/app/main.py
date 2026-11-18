import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import ensure_indexes, get_db
from .invoiceflow.routes import router as invoiceflow_router
from .learn.routes import router as learn_router
from .learn.impact import router as impact_router
from .llm.endpoint import router as llm_router
from .packs.routes import router as packs_router
from .packs.seed import seed
from .session.routes import router as session_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_indexes()
    if not await get_db().packs.find_one({"_id": "invoiceflow"}):
        await seed()
    yield


app = FastAPI(title="AI Implementation Engineer", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().frontend_base_url, "http://localhost:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def tunnel_guard(request, call_next):
    """The public tunnel exists only so Agora can reach /llm (meeting agent and phone agent). Everything else stays local."""
    host = request.headers.get("host", "")
    public = get_settings().public_base_url
    if (host.endswith(".trycloudflare.com") or (public and host and host in public)) and not request.url.path.startswith("/llm/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "not found"}, status_code=404)
    return await call_next(request)


app.include_router(llm_router)
app.include_router(session_router)
app.include_router(packs_router)
app.include_router(invoiceflow_router)
app.include_router(learn_router)
app.include_router(impact_router)


@app.get("/health")
async def health():
    ping = await get_db().command("ping")
    return {"ok": True, "mongo": ping.get("ok") == 1.0}


@app.post("/api/demo/reset")
async def demo_reset():
    """Re-seed packs and re-plant the InvoiceFlow bug, for a repeatable demo."""
    return await seed(reset_invoiceflow=True)
