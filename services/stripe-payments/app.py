#!/usr/bin/env python3
"""Lumina Studio — Isolated Stripe Payment Adapter (`stripe-payments`, port 8771).

Zero shared business logic with other payment providers or Lumina core.
Implements the standard Lumina Payment Provider HTTP contract:
  GET  /health
  POST /checkout              — Create Stripe Checkout Session (live if STRIPE_SECRET_KEY set, else sandbox)
  POST /capture/{external_id} — Verify/confirm session payment status (idempotent)
  POST /webhook               — Receive Stripe webhook events (`checkout.session.completed`)
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

app = FastAPI(title="Stripe Payments Adapter", version="1.0.0")

_SESSIONS: dict[str, dict[str, Any]] = {}


class CheckoutReq(BaseModel):
    transaction_id: str
    org_id: str = "org_personal"
    user_email: str = ""
    amount_usd: float
    currency: str = "usd"
    target_pool: str = "wallet"
    success_url: str = "http://127.0.0.1:8765/?payment=success"
    cancel_url: str = "http://127.0.0.1:8765/?payment=cancelled"
    description: str = "Lumina Studio AI Credits"


def _stripe_key() -> str:
    return os.environ.get("STRIPE_SECRET_KEY", "").strip()


@app.get("/health")
def health() -> dict[str, Any]:
    live = bool(_stripe_key())
    return {
        "ok": True,
        "service": "stripe-payments",
        "provider": "stripe",
        "mode": "live" if live else "sandbox",
        "configured": live,
    }


@app.post("/checkout")
def create_checkout(req: CheckoutReq) -> dict[str, Any]:
    if req.amount_usd <= 0:
        raise HTTPException(status_code=400, detail="amount_usd must be > 0")
    key = _stripe_key()
    cents = int(round(req.amount_usd * 100))

    if key:
        # Live Stripe Checkout Sessions REST API (no external SDK bloat required)
        auth = base64.b64encode(f"{key}:".encode("utf-8")).decode("ascii")
        form = urllib.parse.urlencode({
            "mode": "payment",
            "success_url": req.success_url,
            "cancel_url": req.cancel_url,
            "client_reference_id": req.transaction_id,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": req.currency.lower(),
            "line_items[0][price_data][unit_amount]": str(cents),
            "line_items[0][price_data][product_data][name]": req.description,
            "metadata[org_id]": req.org_id,
            "metadata[target_pool]": req.target_pool,
            "metadata[transaction_id]": req.transaction_id,
        }).encode("utf-8")
        try:
            http_req = urllib.request.Request(
                "https://api.stripe.com/v1/checkout/sessions",
                data=form,
                headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ext_id = str(data.get("id") or "")
            _SESSIONS[ext_id] = {
                "external_id": ext_id,
                "transaction_id": req.transaction_id,
                "amount_usd": req.amount_usd,
                "status": "pending",
                "mode": "live",
                "checkout_url": data.get("url"),
                "created_ts": time.time(),
            }
            return {
                "ok": True,
                "provider": "stripe",
                "mode": "live",
                "external_id": ext_id,
                "status": "pending",
                "checkout_url": data.get("url"),
            }
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Stripe API error: {exc}")

    # Sandbox / local development mode
    ext_id = f"cs_test_{int(time.time() * 1000)}"
    _SESSIONS[ext_id] = {
        "external_id": ext_id,
        "transaction_id": req.transaction_id,
        "amount_usd": req.amount_usd,
        "status": "pending",
        "mode": "sandbox",
        "checkout_url": None,
        "created_ts": time.time(),
    }
    return {
        "ok": True,
        "provider": "stripe",
        "mode": "sandbox",
        "external_id": ext_id,
        "status": "pending",
        "checkout_url": None,
        "message": "Stripe sandbox session created (set STRIPE_SECRET_KEY for live Checkout).",
    }


@app.post("/capture/{external_id}")
def capture_session(external_id: str) -> dict[str, Any]:
    sess = _SESSIONS.get(external_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Stripe session not found")
    key = _stripe_key()
    if key and sess.get("mode") == "live":
        auth = base64.b64encode(f"{key}:".encode("utf-8")).decode("ascii")
        http_req = urllib.request.Request(
            f"https://api.stripe.com/v1/checkout/sessions/{external_id}",
            headers={"Authorization": f"Basic {auth}"},
            method="GET",
        )
        with urllib.request.urlopen(http_req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        paid = str(data.get("payment_status") or "").lower() == "paid"
        sess["status"] = "completed" if paid else "pending"
        return {"ok": True, "provider": "stripe", "external_id": external_id, "status": sess["status"], "paid": paid}

    sess["status"] = "completed"
    return {"ok": True, "provider": "stripe", "mode": "sandbox", "external_id": external_id, "status": "completed", "paid": True}


@app.post("/webhook")
async def stripe_webhook(request: Request) -> dict[str, Any]:
    import hashlib, hmac
    raw_body = await request.body()
    wh_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
    if wh_secret:
        sig_hdr = request.headers.get("stripe-signature", "")
        parts = dict(p.split("=", 1) for p in sig_hdr.split(",") if "=" in p)
        ts, v1 = parts.get("t", ""), parts.get("v1", "")
        expected = hmac.new(wh_secret.encode("utf-8"), f"{ts}.{raw_body.decode('utf-8')}".encode("utf-8"), hashlib.sha256).hexdigest()
        if not v1 or not hmac.compare_digest(expected, v1):
            raise HTTPException(status_code=400, detail="Invalid Stripe-Signature")
    payload = json.loads(raw_body.decode("utf-8") or "{}")
    ev_type = str(payload.get("type") or "")
    obj = (payload.get("data") or {}).get("object") or {}
    ext_id = str(obj.get("id") or "")
    if ev_type == "checkout.session.completed" and ext_id in _SESSIONS:
        _SESSIONS[ext_id]["status"] = "completed"
    return {"ok": True, "received": ev_type, "external_id": ext_id}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8771"))
    uvicorn.run(app, host="0.0.0.0", port=port)
