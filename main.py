import time
import uuid
import threading
import math
from fastapi import FastAPI, Request, Header
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

TOTAL_ORDERS = 60
RATE_LIMIT = 20
WINDOW_SECONDS = 10.0

CATALOG = [
    {"id": i, "item": f"item-{i}", "amount": round(10 + i * 1.5, 2)}
    for i in range(1, TOTAL_ORDERS + 1)
]

_idempotency_store = {}
_idempotency_lock = threading.Lock()

_rate_buckets = {}
_rate_lock = threading.Lock()


def check_rate_limit(client_id: str):
    now = time.monotonic()
    with _rate_lock:
        bucket = _rate_buckets.setdefault(client_id, [])
        cutoff = now - WINDOW_SECONDS
        while bucket and bucket[0] <= cutoff:
            bucket.pop(0)

        if len(bucket) >= RATE_LIMIT:
            retry_after = math.ceil(WINDOW_SECONDS - (now - bucket[0]))
            return False, max(retry_after, 1)

        bucket.append(now)
        return True, 0


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    client_id = request.headers.get("x-client-id", "anonymous")
    allowed, retry_after = check_rate_limit(client_id)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded"},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


@app.post("/orders")
async def create_order(request: Request, idempotency_key: str = Header(default=None, alias="Idempotency-Key")):
    if not idempotency_key:
        return JSONResponse(status_code=400, content={"detail": "Idempotency-Key header required"})

    with _idempotency_lock:
        existing = _idempotency_store.get(idempotency_key)
        if existing:
            return JSONResponse(status_code=200, content=existing)

        body = {}
        try:
            body = await request.json()
        except Exception:
            body = {}

        order = {
            "id": str(uuid.uuid4()),
            "item": body.get("item", "unspecified"),
            "amount": body.get("amount", 0),
            "created_at": time.time(),
        }
        _idempotency_store[idempotency_key] = order

    return JSONResponse(status_code=201, content=order)


@app.get("/orders")
async def list_orders(limit: int = 10, cursor: str = None):
    limit = max(1, min(limit, TOTAL_ORDERS))

    if cursor is None or cursor == "":
        start = 0
    else:
        try:
            start = int(cursor)
        except ValueError:
            start = 0

    start = max(0, min(start, TOTAL_ORDERS))
    end = min(start + limit, TOTAL_ORDERS)

    items = CATALOG[start:end]
    next_cursor = str(end) if end < TOTAL_ORDERS else None

    return JSONResponse(content={
        "items": items,
        "orders": items,
        "next_cursor": next_cursor,
        "next": next_cursor,
    })
