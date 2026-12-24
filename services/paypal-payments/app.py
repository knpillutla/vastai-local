#!/usr/bin/env python3
"""Lumina Studio — Isolated PayPal Payment Adapter (`paypal-payments`, port 8772).

Zero shared business logic with Stripe or Lumina core.
Implements the standard Lumina Payment Provider HTTP contract:
  GET  /health
  POST /checkout              — Create PayPal Orders v2 order (live/sandbox if creds set, else local sandbox)
  POST /capture/{external_id} — Capture PayPal order payment (idempotent)
  POST /webhook               — Receive PayPal webhook events (`PAYMENT.CAPTURE.COMPLETED`)
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

app = FastAPI(title="PayPal Payments Adapter", version="1.0.0")

_ORDERS: dict[str, dict[str, Any]] = {}


class CheckoutReq(BaseModel):
    transaction_id: str
    org_id: str = "org_personal"
    user_email: str = ""
    amount_usd: float
    currency: str = "USD"
    target_pool: str = "wallet"
    success_url: str = "http://127.0.0.1:8765/?payment=success"
    cancel_url: str = "http://127.0.0.1:8765/?payment=cancelled"
    description: str = "Lumina Studio AI Credits"


def _paypal_creds() -> tuple[str, str, str]:
    cid = os.environ.get("PAYPAL_CLIENT_ID", "").strip()
    sec = os.environ.get("PAYPAL_CLIENT_SECRET", "").strip()
    env = os.environ.get("PAYPAL_ENV", "sandbox").strip().lower()
    base = "https://api-m.paypal.com" if env == "live" else "https://api-m.sandbox.paypal.com"
    return cid, sec, base


def _paypal_token() -> tuple[str, str] | None:
    cid, sec, base = _paypal_creds()
    if not cid or not sec:
        return None
    auth = base64.b64encode(f"{cid}:{sec}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        f"{base}/v1/oauth2/token",
        data=b"grant_type=client_credentials",
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data.get("access_token") or ""), base


@app.get("/health")
def health() -> dict[str, Any]:
    cid, sec, _ = _paypal_creds()
    configured = bool(cid and sec)
    env = os.environ.get("PAYPAL_ENV", "sandbox").strip().lower()
    return {
        "ok": True,
        "service": "paypal-payments",
        "provider": "paypal",
        "mode": env if configured else "sandbox",
        "configured": configured,
    }


@app.post("/checkout")
def create_checkout(req: CheckoutReq) -> dict[str, Any]:
    if req.amount_usd <= 0:
        raise HTTPException(status_code=400, detail="amount_usd must be > 0")
    tok_info = None
    try:
        tok_info = _paypal_token()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"PayPal OAuth error: {exc}")

    if tok_info:
        token, base = tok_info
        body = json.dumps({
            "intent": "CAPTURE",
            "purchase_units": [{
                "reference_id": req.transaction_id,
                "description": req.description,
                "amount": {"currency_code": req.currency.upper(), "value": f"{req.amount_usd:.2f}"},
            }],
            "application_context": {"return_url": req.success_url, "cancel_url": req.cancel_url},
        }).encode("utf-8")
        try:
            http_req = urllib.request.Request(
                f"{base}/v2/checkout/orders",
                data=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ext_id = str(data.get("id") or "")
            approve_url = next((l.get("href") for l in (data.get("links") or []) if l.get("rel") == "approve"), None)
            _ORDERS[ext_id] = {
                "external_id": ext_id,
                "transaction_id": req.transaction_id,
                "amount_usd": req.amount_usd,
                "status": "pending",
                "mode": os.environ.get("PAYPAL_ENV", "sandbox"),
                "checkout_url": approve_url,
                "created_ts": time.time(),
            }
            return {
                "ok": True,
                "provider": "paypal",
                "mode": _ORDERS[ext_id]["mode"],
                "external_id": ext_id,
                "status": "pending",
                "checkout_url": approve_url,
            }
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"PayPal API error: {exc}")

    # Local sandbox mode
    ext_id = f"PP_ORD_{int(time.time() * 1000)}"
    _ORDERS[ext_id] = {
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
        "provider": "paypal",
        "mode": "sandbox",
        "external_id": ext_id,
        "status": "pending",
        "checkout_url": None,
        "message": "PayPal sandbox order created (set PAYPAL_CLIENT_ID & PAYPAL_CLIENT_SECRET for live Orders v2).",
    }


@app.post("/capture/{external_id}")
def capture_order(external_id: str) -> dict[str, Any]:
    ord_obj = _ORDERS.get(external_id)
    if not ord_obj:
        raise HTTPException(status_code=404, detail="PayPal order not found")
    tok_info = _paypal_token()
    if tok_info and not external_id.startswith("PP_ORD_"):
        token, base = tok_info
        http_req = urllib.request.Request(
            f"{base}/v2/checkout/orders/{external_id}/capture",
            data=b"{}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(http_req, timeout=10.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        completed = str(data.get("status") or "").upper() == "COMPLETED"
        ord_obj["status"] = "completed" if completed else "pending"
        return {"ok": True, "provider": "paypal", "external_id": external_id, "status": ord_obj["status"], "paid": completed}

    ord_obj["status"] = "completed"
    return {"ok": True, "provider": "paypal", "mode": "sandbox", "external_id": external_id, "status": "completed", "paid": True}


@app.post("/webhook")
async def paypal_webhook(request: Request) -> dict[str, Any]:
    payload = await request.json()
    ev_type = str(payload.get("event_type") or "")
    res = payload.get("resource") or {}
    ext_id = str(res.get("id") or "")
    if ev_type == "PAYMENT.CAPTURE.COMPLETED" and ext_id in _ORDERS:
        _ORDERS[ext_id]["status"] = "completed"
    return {"ok": True, "received": ev_type, "external_id": ext_id}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8772"))
    uvicorn.run(app, host="0.0.0.0", port=port)
