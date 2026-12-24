#!/usr/bin/env python3
"""Lumina Studio — Billing & Credits Orchestrator Microservice (`lumina-billing`, port 8769).

Owns:
  - PostgreSQL `org_wallets`, `billing_ledger`, `payment_transactions`
  - Unified Available Balance & Equivalent AI Credits (`100 cr = $1.00`)
  - Multi-provider credit allocations (`wallet`, `vast`, `gemini`, `fal`, `suno`)
  - Pluggable payment provider routing (`PAYMENT_PROVIDERS=stripe=...,paypal=...`)
    with idempotent checkout & capture so no payment can ever double-credit a wallet.
"""

from __future__ import annotations

import json
import os
import time
import tomllib
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Lumina Billing Service", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
GPU_PROVISIONER_URL = os.environ.get("GPU_PROVISIONER_URL", "http://lumina-gpu-provisioner:8767").strip().rstrip("/")
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", "/app/config.toml"))
_VAST_CREDIT_CACHE: dict[str, Any] = {"ts": 0.0, "credit": None}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS org_wallets (
    org_id TEXT PRIMARY KEY,
    balance_usd DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    credits_per_usd INTEGER NOT NULL DEFAULT 100,
    spent_total_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    provider_allocations JSONB NOT NULL DEFAULT '{"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS billing_ledger (
    id BIGSERIAL PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_email TEXT NOT NULL DEFAULT '',
    entry_type TEXT NOT NULL DEFAULT 'topup',
    provider TEXT NOT NULL DEFAULT 'wallet',
    amount_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ai_credits INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_org ON billing_ledger(org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS payment_transactions (
    transaction_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_email TEXT NOT NULL DEFAULT '',
    payment_provider TEXT NOT NULL,
    external_id TEXT NOT NULL DEFAULT '',
    target_pool TEXT NOT NULL DEFAULT 'wallet',
    amount_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ai_credits INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    mode TEXT NOT NULL DEFAULT 'sandbox',
    checkout_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_payment_tx_org ON payment_transactions(org_id, created_at DESC);

CREATE TABLE IF NOT EXISTS model_cost_matrix (
    model_key TEXT PRIMARY KEY,
    model_type TEXT NOT NULL,
    model_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'per_unit',
    cogs_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    markup_multiplier DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS billing_deductions (
    deduction_key TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    production_id TEXT NOT NULL DEFAULT '',
    model_key TEXT NOT NULL,
    quantity DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    cogs_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    billed_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ai_credits INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS org_subscriptions (
    org_id TEXT PRIMARY KEY,
    plan_code TEXT NOT NULL DEFAULT 'free',
    monthly_price_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    monthly_credits INTEGER NOT NULL DEFAULT 200,
    auto_topup_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_topup_threshold_credits INTEGER NOT NULL DEFAULT 500,
    auto_topup_amount_usd DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    auto_topup_provider TEXT NOT NULL DEFAULT 'stripe',
    monthly_spend_cap_usd DOUBLE PRECISION NOT NULL DEFAULT 250.0,
    alert_pct INTEGER NOT NULL DEFAULT 80,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS promo_codes (
    code TEXT PRIMARY KEY,
    bonus_credits INTEGER NOT NULL DEFAULT 500,
    description TEXT NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS promo_redemptions (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    code TEXT NOT NULL,
    bonus_credits INTEGER NOT NULL DEFAULT 0,
    redeemed_by TEXT NOT NULL DEFAULT '',
    redeemed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

_DEFAULT_PROMOS = [
    ("LAUNCH500", 500, "Launch Bonus — 500 Free AI Credits ($5.00)"),
    ("CREATOR250", 250, "Creator Welcome — 250 Free AI Credits ($2.50)"),
    ("ENTERPRISE1000", 1000, "Enterprise Trial — 1,000 Free AI Credits ($10.00)"),
]

_SUBSCRIPTION_PLANS = [
    {"code": "free", "name": "Free Starter", "monthly_price_usd": 0.0, "monthly_credits": 200, "features": ["200 AI Credits/mo", "720p & 1080p", "2 Cultures / 3 Languages"]},
    {"code": "creator", "name": "Creator", "monthly_price_usd": 29.0, "monthly_credits": 3500, "features": ["3,500 AI Credits/mo", "1080p + 4K Upscale", "Voice Cloning + Brand Kit", "Kinetic Captions"]},
    {"code": "pro", "name": "Pro Studio", "monthly_price_usd": 79.0, "monthly_credits": 10000, "features": ["10,000 AI Credits/mo", "10 Cultures / 10 Languages", "Multi-Platform Scheduler", "Client Review Links"]},
    {"code": "enterprise", "name": "Enterprise", "monthly_price_usd": 299.0, "monthly_credits": 45000, "features": ["45,000+ AI Credits/mo", "SSO + Custom RBAC Roles", "Public API Keys & Webhooks", "Audit Logs & Spend Caps"]},
]

_DEFAULT_COST_MATRIX = [
    ("gemini_flash_image", "image", "Gemini 3.1 Flash Image", "google-gemini", "per_image", 0.039, 1.0),
    ("fal_zimage", "image", "fal.ai Z-Image / FLUX", "fal.ai", "per_image", 0.008, 1.0),
    ("flux_gpu_image", "image", "FLUX.1 Dev (GPU)", "vast.ai", "per_image", 0.012, 1.0),
    ("ltx25_1080p_lipsync", "lipsync", "LTX-2.5 1080p A2Vid (Lip-Sync)", "vast.ai", "per_gpu_sec", 0.00016, 1.0),
    ("ltx25_1080p_motion", "motion", "LTX-2.5 1080p I2V Cinema", "vast.ai", "per_gpu_sec", 0.00016, 1.0),
    ("suno_music", "music", "Suno AI Music", "suno", "per_track", 0.050, 1.0),
    ("edge_tts", "tts", "Edge-TTS Neural", "edge-tts", "per_clip", 0.000, 1.0),
    ("gemini_tts", "tts", "Gemini Studio TTS", "google-gemini", "per_clip", 0.004, 1.0),
    ("gemini_llm_run", "llm", "Gemini 2.5 Flash (Script & Scan)", "google-gemini", "per_run", 0.015, 1.0),
]


@contextmanager
def _conn():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True) as c:
        yield c


def _init_db() -> bool:
    if not DATABASE_URL:
        return False
    try:
        with _conn() as c:
            c.execute(_SCHEMA_SQL)
            for row in _DEFAULT_COST_MATRIX:
                c.execute(
                    """
                    INSERT INTO model_cost_matrix (model_key, model_type, model_name, provider, unit, cogs_usd, markup_multiplier)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (model_key) DO NOTHING
                    """,
                    row,
                )
            for pcode, pcr, pdesc in _DEFAULT_PROMOS:
                c.execute(
                    "INSERT INTO promo_codes (code, bonus_credits, description) VALUES (%s, %s, %s) ON CONFLICT (code) DO NOTHING",
                    (pcode, pcr, pdesc),
                )
        return True
    except Exception:
        return False


def _payment_providers() -> dict[str, str]:
    raw = os.environ.get(
        "PAYMENT_PROVIDERS",
        "stripe=http://stripe-payments:8771,paypal=http://paypal-payments:8772",
    ).strip()
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip().lower()
            v = v.strip().rstrip("/")
            if k and v:
                out[k] = v
    return out


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _provider_statuses() -> list[dict[str, Any]]:
    statuses: list[dict[str, Any]] = []
    for name, url in _payment_providers().items():
        st = {"provider": name, "url": url, "online": False, "mode": "unknown", "configured": False}
        try:
            res = _http_json("GET", f"{url}/health", timeout=3.0)
            st["online"] = bool(res.get("ok"))
            st["mode"] = str(res.get("mode") or "sandbox")
            st["configured"] = bool(res.get("configured"))
        except Exception as exc:
            st["error"] = str(exc)
        statuses.append(st)
    return statuses


def _fetch_vast_live_balance() -> float | None:
    now = time.time()
    if now - float(_VAST_CREDIT_CACHE.get("ts") or 0.0) < 45.0:
        return _VAST_CREDIT_CACHE.get("credit")
    val: float | None = None
    try:
        api_key = os.getenv("VAST_API_KEY", "").strip()
        if not api_key and CONFIG_PATH.exists():
            cfg = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            api_key = str((cfg.get("vast") or {}).get("api_key") or "").strip()
        if api_key:
            req = urllib.request.Request(
                "https://console.vast.ai/api/v0/users/current/",
                headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "credit" in data and data["credit"] is not None:
                    val = round(float(data["credit"]), 2)
    except Exception:
        pass
    _VAST_CREDIT_CACHE["ts"] = now
    _VAST_CREDIT_CACHE["credit"] = val
    return val


def _get_wallet_row(org_id: str) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    default_alloc = {"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0}
    if not _init_db():
        return {
            "org_id": oid,
            "balance_usd": 25.0,
            "credits_per_usd": 100,
            "ai_credits": 2500,
            "spent_total_usd": 0.0,
            "provider_allocations": default_alloc,
            "ledger": [],
        }
    with _conn() as c:
        c.execute(
            """
            INSERT INTO org_wallets (org_id, balance_usd, credits_per_usd, spent_total_usd, provider_allocations)
            VALUES (%s, 25.0, 100, 0.0, %s::jsonb)
            ON CONFLICT (org_id) DO NOTHING
            """,
            (oid, json.dumps(default_alloc)),
        )
        row = c.execute("SELECT * FROM org_wallets WHERE org_id = %s", (oid,)).fetchone()
        led_rows = c.execute(
            "SELECT id, user_email, entry_type, provider, amount_usd, ai_credits, description, created_at FROM billing_ledger WHERE org_id = %s ORDER BY created_at DESC LIMIT 30",
            (oid,),
        ).fetchall()
        tx_rows = c.execute(
            "SELECT transaction_id, user_email, payment_provider, external_id, target_pool, amount_usd, ai_credits, status, mode, created_at, completed_at FROM payment_transactions WHERE org_id = %s ORDER BY created_at DESC LIMIT 30",
            (oid,),
        ).fetchall()
        used_usd = 0.0
        try:
            u_row = c.execute("SELECT COALESCE(SUM(total_cost_usd), 0) AS s FROM productions").fetchone()
            used_usd = float(u_row["s"] or 0.0) if u_row else 0.0
        except Exception:
            used_usd = float(row["spent_total_usd"] or 0.0) if row else 0.0
    bal = float(row["balance_usd"]) if row else 25.0
    cpu = int(row["credits_per_usd"]) if row else 100
    alloc = dict(default_alloc)
    if row and isinstance(row.get("provider_allocations"), dict):
        for k, v in row["provider_allocations"].items():
            alloc[str(k)] = round(float(v or 0.0), 4)
    ledger = [
        {
            "id": int(r["id"]),
            "user_email": r["user_email"],
            "entry_type": r["entry_type"],
            "provider": r["provider"],
            "amount_usd": round(float(r["amount_usd"] or 0.0), 4),
            "ai_credits": int(r["ai_credits"] or 0),
            "description": r["description"],
            "created_at": r["created_at"].isoformat() if r.get("created_at") else "",
        }
        for r in led_rows
    ]
    transactions = [
        {
            "transaction_id": r["transaction_id"],
            "user_email": r["user_email"],
            "payment_provider": r["payment_provider"],
            "external_id": r["external_id"],
            "target_pool": r["target_pool"],
            "amount_usd": round(float(r["amount_usd"] or 0.0), 2),
            "ai_credits": int(r["ai_credits"] or 0),
            "status": r["status"],
            "mode": r["mode"],
            "created_at": r["created_at"].isoformat() if r.get("created_at") else "",
            "completed_at": r["completed_at"].isoformat() if r.get("completed_at") else "",
        }
        for r in tx_rows
    ]
    return {
        "org_id": oid,
        "balance_usd": round(bal, 4),
        "credits_per_usd": cpu,
        "ai_credits": int(round(bal * cpu)),
        "spent_total_usd": round(max(used_usd, float(row["spent_total_usd"] or 0.0) if row else 0.0), 4),
        "used_balance_usd": round(used_usd, 4),
        "used_ai_credits": int(round(used_usd * cpu)),
        "provider_allocations": alloc,
        "ledger": ledger,
        "transactions": transactions,
    }


def _credit_wallet(org_id: str, user_email: str, amount_usd: float, target_pool: str, desc: str) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    pool = str(target_pool or "wallet").strip().lower()
    amt = round(max(0.0, float(amount_usd or 0.0)), 4)
    w = _get_wallet_row(oid)
    cpu = int(w.get("credits_per_usd") or 100)
    credits = int(round(amt * cpu))
    alloc = dict(w.get("provider_allocations") or {"vast": 0.0, "gemini": 0.0, "fal": 0.0, "suno": 0.0})
    new_bal = round(float(w["balance_usd"]) + amt, 4)
    entry_type = "topup" if pool == "wallet" else "provider_topup"
    if pool != "wallet":
        alloc[pool] = round(float(alloc.get(pool, 0.0)) + amt, 4)
    with _conn() as c:
        c.execute(
            "UPDATE org_wallets SET balance_usd = %s, provider_allocations = %s::jsonb, updated_at = NOW() WHERE org_id = %s",
            (new_bal, json.dumps(alloc), oid),
        )
        c.execute(
            """
            INSERT INTO billing_ledger (org_id, user_email, entry_type, provider, amount_usd, ai_credits, description)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (oid, str(user_email or ""), entry_type, pool, amt, credits, desc),
        )
    return _get_wallet_row(oid)


class CheckoutCreateReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    payment_provider: str = "stripe"  # "stripe" | "paypal"
    target_pool: str = "wallet"       # "wallet" | "vast" | "gemini" | "fal" | "suno"
    amount_usd: float
    auto_complete_sandbox: bool = True


class TopupReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    amount_usd: float
    provider: str = "wallet"
    note: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "lumina-billing",
        "payment_providers": _provider_statuses(),
    }


@app.get("/providers")
def list_providers() -> dict[str, Any]:
    return {"payment_providers": _provider_statuses()}


@app.get("/wallet")
def get_wallet(org_id: str = "org_personal") -> dict[str, Any]:
    w = _get_wallet_row(org_id)
    live_hourly_usd = 0.0
    healthy_workers = 0
    if GPU_PROVISIONER_URL:
        try:
            wd = _http_json("GET", f"{GPU_PROVISIONER_URL}/workers", timeout=3.0)
            live_hourly_usd = round(float(wd.get("hourly_usd") or 0.0), 2)
            healthy_workers = int(wd.get("healthy_count") or 0)
        except Exception:
            pass
    w["live_hourly_usd"] = live_hourly_usd
    w["healthy_workers"] = healthy_workers
    w["vast_live_balance_usd"] = _fetch_vast_live_balance()
    w["payment_providers"] = _provider_statuses()
    return w


@app.post("/topup")
def direct_topup(req: TopupReq) -> dict[str, Any]:
    if req.amount_usd <= 0 or req.amount_usd > 10000:
        raise HTTPException(status_code=400, detail="amount_usd must be between 0.01 and 10000")
    if req.provider not in ("wallet", "vast", "gemini", "fal", "suno"):
        raise HTTPException(status_code=400, detail="Unsupported target pool")
    desc = req.note or f"Direct top-up ${req.amount_usd:.2f} to {req.provider.upper()}"
    w = _credit_wallet(req.org_id, req.user_email, req.amount_usd, req.provider, desc)
    w["payment_providers"] = _provider_statuses()
    w["vast_live_balance_usd"] = _fetch_vast_live_balance()
    return {"ok": True, "wallet": w}


@app.post("/checkout")
def start_checkout(req: CheckoutCreateReq) -> dict[str, Any]:
    if req.amount_usd <= 0 or req.amount_usd > 10000:
        raise HTTPException(status_code=400, detail="amount_usd must be between 0.01 and 10000")
    if req.target_pool not in ("wallet", "vast", "gemini", "fal", "suno"):
        raise HTTPException(status_code=400, detail="Unsupported target pool")
    providers = _payment_providers()
    p_name = req.payment_provider.strip().lower()
    if p_name not in providers:
        raise HTTPException(status_code=400, detail=f"Payment provider '{p_name}' not configured")

    tx_id = f"tx_{p_name}_{int(time.time() * 1000)}"
    credits = int(round(req.amount_usd * 100))
    res = _http_json(
        "POST",
        f"{providers[p_name]}/checkout",
        {
            "transaction_id": tx_id,
            "org_id": req.org_id,
            "user_email": req.user_email,
            "amount_usd": req.amount_usd,
            "target_pool": req.target_pool,
            "description": f"Lumina Studio {credits:,} AI Credits ({req.target_pool.upper()})",
        },
        timeout=12.0,
    )
    ext_id = str(res.get("external_id") or "")
    mode = str(res.get("mode") or "sandbox")
    checkout_url = res.get("checkout_url")
    _init_db()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO payment_transactions (transaction_id, org_id, user_email, payment_provider, external_id, target_pool, amount_usd, ai_credits, status, mode, checkout_url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)
            """,
            (tx_id, req.org_id, req.user_email, p_name, ext_id, req.target_pool, req.amount_usd, credits, mode, checkout_url),
        )

    # In sandbox mode (no live redirect URL), optionally capture & credit immediately for 1-click testing
    if mode == "sandbox" and not checkout_url and req.auto_complete_sandbox:
        return complete_checkout(tx_id)

    return {
        "ok": True,
        "transaction_id": tx_id,
        "payment_provider": p_name,
        "external_id": ext_id,
        "mode": mode,
        "status": "pending",
        "checkout_url": checkout_url,
    }


@app.post("/checkout/{transaction_id}/complete")
def complete_checkout(transaction_id: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        tx = c.execute("SELECT * FROM payment_transactions WHERE transaction_id = %s", (transaction_id,)).fetchone()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx["status"] == "completed":
        return {"ok": True, "already_completed": True, "transaction_id": transaction_id, "wallet": get_wallet(tx["org_id"])}

    providers = _payment_providers()
    p_name = str(tx["payment_provider"])
    cap = _http_json("POST", f"{providers[p_name]}/capture/{tx['external_id']}", {}, timeout=12.0)
    if not cap.get("paid"):
        return {"ok": False, "status": cap.get("status", "pending"), "transaction_id": transaction_id}

    with _conn() as c:
        # Atomic idempotency guard: only credit if transitioning pending -> completed
        updated = c.execute(
            "UPDATE payment_transactions SET status = 'completed', completed_at = NOW() WHERE transaction_id = %s AND status != 'completed' RETURNING transaction_id",
            (transaction_id,),
        ).fetchone()
    if updated:
        desc = f"Paid ${float(tx['amount_usd']):.2f} via {p_name.upper()} ({tx['mode']}) → {str(tx['target_pool']).upper()} [{tx['external_id']}]"
        _credit_wallet(tx["org_id"], tx["user_email"], float(tx["amount_usd"]), str(tx["target_pool"]), desc)

    return {
        "ok": True,
        "transaction_id": transaction_id,
        "payment_provider": p_name,
        "external_id": tx["external_id"],
        "mode": tx["mode"],
        "status": "completed",
        "wallet": get_wallet(tx["org_id"]),
    }


class CheckBalanceReq(BaseModel):
    org_id: str = "org_personal"
    min_credits: int = 10


class DeductReq(BaseModel):
    deduction_key: str
    org_id: str = "org_personal"
    user_email: str = ""
    production_id: str = ""
    model_key: str
    quantity: float = 1.0
    description: str = ""


class CostMatrixUpdateReq(BaseModel):
    model_key: str
    cogs_usd: float
    markup_multiplier: float = 1.0


@app.get("/cost-matrix")
def get_cost_matrix() -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM model_cost_matrix ORDER BY model_type ASC, model_key ASC").fetchall()
    out = []
    for r in rows:
        cogs = float(r["cogs_usd"] or 0.0)
        mult = float(r["markup_multiplier"] or 1.0)
        billed = round(cogs * mult, 6)
        out.append({
            "model_key": r["model_key"],
            "model_type": r["model_type"],
            "model_name": r["model_name"],
            "provider": r["provider"],
            "unit": r["unit"],
            "cogs_usd": cogs,
            "markup_multiplier": mult,
            "billed_usd": billed,
            "credits_per_unit": round(billed * 100, 3),
        })
    return {"ok": True, "items": out}


@app.put("/cost-matrix")
def update_cost_matrix(req: CostMatrixUpdateReq) -> dict[str, Any]:
    _init_db()
    if req.cogs_usd < 0 or req.markup_multiplier <= 0:
        raise HTTPException(status_code=400, detail="Invalid cogs_usd or markup_multiplier")
    with _conn() as c:
        c.execute(
            "UPDATE model_cost_matrix SET cogs_usd = %s, markup_multiplier = %s, updated_at = NOW() WHERE model_key = %s",
            (round(req.cogs_usd, 6), round(req.markup_multiplier, 3), req.model_key),
        )
    return get_cost_matrix()


@app.post("/check-balance")
def check_balance(req: CheckBalanceReq) -> dict[str, Any]:
    w = _get_wallet_row(req.org_id)
    avail_cr = int(w.get("ai_credits") or 0)
    ok = avail_cr >= max(0, int(req.min_credits))
    return {
        "ok": True,
        "sufficient": ok,
        "org_id": w["org_id"],
        "available_usd": w["balance_usd"],
        "available_credits": avail_cr,
        "required_min_credits": req.min_credits,
    }


@app.post("/deduct")
def deduct_credits(req: DeductReq) -> dict[str, Any]:
    """Idempotently meter & deduct AI Credits from org_wallets based on `model_cost_matrix`."""
    _init_db()
    oid = str(req.org_id or "org_personal").strip().lower()
    w = _get_wallet_row(oid)
    cpu = int(w.get("credits_per_usd") or 100)
    with _conn() as c:
        existing = c.execute("SELECT * FROM billing_deductions WHERE deduction_key = %s", (req.deduction_key,)).fetchone()
        if existing:
            return {
                "ok": True,
                "already_deducted": True,
                "deduction_key": req.deduction_key,
                "billed_usd": round(float(existing["billed_usd"]), 4),
                "ai_credits": int(existing["ai_credits"]),
                "remaining_credits": w["ai_credits"],
            }
        m = c.execute("SELECT * FROM model_cost_matrix WHERE model_key = %s", (req.model_key,)).fetchone()
        if not m:
            raise HTTPException(status_code=400, detail=f"Unknown model_key '{req.model_key}'")
        qty = max(0.0, float(req.quantity or 0.0))
        cogs = round(float(m["cogs_usd"] or 0.0) * qty, 6)
        billed = round(cogs * float(m["markup_multiplier"] or 1.0), 4)
        credits = int(round(billed * cpu))
        new_bal = round(max(0.0, float(w["balance_usd"]) - billed), 4)
        new_spent = round(float(w["spent_total_usd"]) + billed, 4)

        c.execute(
            """
            INSERT INTO billing_deductions (deduction_key, org_id, production_id, model_key, quantity, cogs_usd, billed_usd, ai_credits)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (req.deduction_key, oid, req.production_id, req.model_key, qty, cogs, billed, credits),
        )
        c.execute(
            "UPDATE org_wallets SET balance_usd = %s, spent_total_usd = %s, updated_at = NOW() WHERE org_id = %s",
            (new_bal, new_spent, oid),
        )
        if billed > 0 or credits > 0:
            desc = req.description or f"Usage: {m['model_name']} ({qty:.1f} {m['unit']})"
            c.execute(
                """
                INSERT INTO billing_ledger (org_id, user_email, entry_type, provider, amount_usd, ai_credits, description)
                VALUES (%s, %s, 'usage', %s, %s, %s, %s)
                """,
                (oid, req.user_email, m["provider"], -billed, -credits, desc),
            )
    return {
        "ok": True,
        "deduction_key": req.deduction_key,
        "model_key": req.model_key,
        "cogs_usd": round(cogs, 4),
        "billed_usd": billed,
        "ai_credits": credits,
        "remaining_usd": new_bal,
        "remaining_credits": int(round(new_bal * cpu)),
    }


class SubscriptionUpdateReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    plan_code: str = "creator"
    payment_provider: str = "stripe"


class BillingControlsReq(BaseModel):
    org_id: str = "org_personal"
    auto_topup_enabled: bool = False
    auto_topup_threshold_credits: int = 500
    auto_topup_amount_usd: float = 25.0
    auto_topup_provider: str = "stripe"
    monthly_spend_cap_usd: float = 250.0
    alert_pct: int = 80


def _get_subscription(org_id: str) -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        c.execute(
            "INSERT INTO org_subscriptions (org_id) VALUES (%s) ON CONFLICT (org_id) DO NOTHING",
            (oid,),
        )
        row = c.execute("SELECT * FROM org_subscriptions WHERE org_id = %s", (oid,)).fetchone()
    return dict(row) if row else {"org_id": oid, "plan_code": "free", "monthly_price_usd": 0.0, "monthly_credits": 200}


@app.get("/plans")
def get_plans(org_id: str = "org_personal") -> dict[str, Any]:
    sub = _get_subscription(org_id)
    w = _get_wallet_row(org_id)
    cap = float(sub.get("monthly_spend_cap_usd") or 250.0)
    used = float(w.get("used_balance_usd") or 0.0)
    pct = round((used / cap) * 100.0, 1) if cap > 0 else 0.0
    return {
        "ok": True,
        "plans": _SUBSCRIPTION_PLANS,
        "subscription": sub,
        "spend_cap_status": {
            "used_usd": round(used, 2),
            "cap_usd": cap,
            "used_pct": pct,
            "alert_triggered": pct >= int(sub.get("alert_pct") or 80),
            "cap_reached": pct >= 100.0,
        },
    }


@app.post("/subscribe")
def subscribe_plan(req: SubscriptionUpdateReq) -> dict[str, Any]:
    plan = next((p for p in _SUBSCRIPTION_PLANS if p["code"] == req.plan_code.strip().lower()), None)
    if not plan:
        raise HTTPException(status_code=400, detail="Unknown plan_code")
    oid = str(req.org_id or "org_personal").strip().lower()
    _get_subscription(oid)
    with _conn() as c:
        c.execute(
            "UPDATE org_subscriptions SET plan_code = %s, monthly_price_usd = %s, monthly_credits = %s, updated_at = NOW() WHERE org_id = %s",
            (plan["code"], plan["monthly_price_usd"], plan["monthly_credits"], oid),
        )
    if plan["monthly_credits"] > 0:
        credit_usd = round(plan["monthly_credits"] / 100.0, 2)
        _credit_wallet(oid, req.user_email, credit_usd, "wallet", f"Subscription '{plan['name']}' monthly credit grant ({plan['monthly_credits']:,} cr via {req.payment_provider.upper()})")
    return get_plans(oid)


@app.put("/controls")
def update_billing_controls(req: BillingControlsReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    _get_subscription(oid)
    with _conn() as c:
        c.execute(
            """
            UPDATE org_subscriptions
            SET auto_topup_enabled = %s,
                auto_topup_threshold_credits = %s,
                auto_topup_amount_usd = %s,
                auto_topup_provider = %s,
                monthly_spend_cap_usd = %s,
                alert_pct = %s,
                updated_at = NOW()
            WHERE org_id = %s
            """,
            (
                bool(req.auto_topup_enabled),
                max(50, int(req.auto_topup_threshold_credits)),
                max(5.0, float(req.auto_topup_amount_usd)),
                req.auto_topup_provider.strip().lower(),
                max(10.0, float(req.monthly_spend_cap_usd)),
                max(10, min(100, int(req.alert_pct))),
                oid,
            ),
        )
    return get_plans(oid)


class PromoRedeemReq(BaseModel):
    org_id: str = "org_personal"
    user_email: str = ""
    code: str


@app.get("/referrals")
def get_referrals(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    ref_code = f"LUMINA-{oid.replace('org_', '').upper()[:10]}"
    with _conn() as c:
        redeemed = c.execute("SELECT code, bonus_credits, redeemed_at FROM promo_redemptions WHERE org_id = %s ORDER BY redeemed_at DESC", (oid,)).fetchall()
    return {
        "ok": True,
        "org_id": oid,
        "referral_code": ref_code,
        "referral_link": f"http://127.0.0.1:8765/?ref={ref_code}",
        "bonus_per_referral_credits": 500,
        "sample_promos": [p[0] for p in _DEFAULT_PROMOS],
        "redeemed": [dict(r) for r in redeemed],
    }


@app.post("/promo/redeem")
def redeem_promo(req: PromoRedeemReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    code = req.code.strip().upper()
    _init_db()
    with _conn() as c:
        promo = c.execute("SELECT * FROM promo_codes WHERE code = %s AND active = TRUE", (code,)).fetchone()
        if not promo:
            raise HTTPException(status_code=404, detail=f"Promo code '{code}' is invalid or expired")
        rid = f"{oid}:{code}"
        already = c.execute("SELECT id FROM promo_redemptions WHERE id = %s", (rid,)).fetchone()
        if already:
            raise HTTPException(status_code=400, detail=f"Promo code '{code}' has already been redeemed for this workspace")
        cr = int(promo["bonus_credits"] or 0)
        usd = round(cr / 100.0, 2)
        c.execute(
            "INSERT INTO promo_redemptions (id, org_id, code, bonus_credits, redeemed_by) VALUES (%s, %s, %s, %s, %s)",
            (rid, oid, code, cr, req.user_email),
        )
    w = _credit_wallet(oid, req.user_email, usd, "wallet", f"Promo Code '{code}' redeemed (+{cr:,} AI Credits)")
    return {"ok": True, "code": code, "bonus_credits": cr, "wallet": w}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8769"))
    uvicorn.run(app, host="0.0.0.0", port=port)
