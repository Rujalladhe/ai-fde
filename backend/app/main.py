import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import accounts, vectors
from .config import get_settings
from .db import ensure_indexes, get_db
from .invoiceflow.routes import router as invoiceflow_router
from .learn.routes import router as learn_router
from .llm.endpoint import router as llm_router
from .packs.routes import router as packs_router
from .packs.seed import ensure_guides, seed, sync_all
from .session.assist import router as assist_router
from .session.routes import router as session_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_indexes()
    await accounts.ensure()      # sign-in: the token secret and the test account
    if not await get_db().packs.find_one({"_id": "invoiceflow"}):
        await seed()
    else:
        await ensure_guides()   # new seed guides (and the product demos' latest script) without wiping learned ones
        await sync_all()        # the Agora + Murf knowledge base (packs/seed/kb/*.md), only files that changed
    vectors.start()     # meaning search: loads the model in the background; keyword search until it's ready
    yield


app = FastAPI(title="AI Implementation Engineer", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().frontend_base_url, "http://localhost:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def tunnel_guard(request, call_next):
    """Public tunnels: Agora may reach /llm; team phones (On-call page) need the team key; signed-in visitors reach
    their onboarding and their own calls. Local is open."""
    from .publicaccess import allowed_async
    if not await allowed_async(request.headers, request.url.path, request.query_params.get("key"),
                               request.query_params.get("auth"), request.method):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "not found"}, status_code=404)
    return await call_next(request)


app.include_router(llm_router)
app.include_router(session_router)
app.include_router(assist_router)
app.include_router(packs_router)
app.include_router(invoiceflow_router)
app.include_router(learn_router)
app.include_router(accounts.router)


@app.get("/health")
async def health():
    ping = await get_db().command("ping")
    return {"ok": True, "mongo": ping.get("ok") == 1.0, "search": vectors.status()}


@app.post("/api/demo/reset")
async def demo_reset():
    """Re-seed packs and re-plant the InvoiceFlow bug, for a repeatable demo."""
    from .agora import connector
    connector.reset()                  # forget the PizzaCo bot setup seen on screen (the console itself is reset by hand)
    return await seed(reset_invoiceflow=True)
