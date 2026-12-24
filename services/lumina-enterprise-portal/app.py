#!/usr/bin/env python3
"""Lumina Enterprise Portal — Standalone Multi-Org Executive Analytics & Governance App (:8780).

Completely decoupled from creator-facing `lumina-ui` (:8765).
Provides Enterprise -> Multi-Org rollup for:
  - Consolidated Billing, Available Balance, AI Credits & Spend across ALL orgs in an Enterprise
  - Cross-Org Usage Analytics (model types, GPU mins, artifacts)
  - Cross-Org Cloud Storage (R2 / AWS S3 / Azure Blob / Local) & SSO configuration
  - Cross-Org Users, Roles, API Keys & Immutable Audit Logs
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

app = FastAPI(title="Lumina Enterprise Portal", version="1.0.0")

APP_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
STORAGE_SERVICE_URL = os.environ.get("STORAGE_SERVICE_URL", "http://lumina-storage:8776").strip().rstrip("/")
GPU_PROVISIONER_URL = os.environ.get("GPU_PROVISIONER_URL", "http://lumina-gpu-provisioner:8767").strip().rstrip("/")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS enterprises (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    billing_email TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'enterprise',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE organizations ADD COLUMN IF NOT EXISTS enterprise_id TEXT NOT NULL DEFAULT 'ent_lumina_default';
ALTER TABLE users ADD COLUMN IF NOT EXISTS division_id TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS divisions (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    parent_division_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    budget_cap_usd DOUBLE PRECISION NOT NULL DEFAULT 50.0,
    allocated_credits INTEGER NOT NULL DEFAULT 5000,
    storage_prefix TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_divisions_org ON divisions(org_id, parent_division_id);
"""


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
            c.execute(
                """
                INSERT INTO enterprises (id, name, billing_email, plan)
                VALUES ('ent_lumina_default', 'Lumina Default Enterprise', 'admin@luminastudio.ai', 'enterprise')
                ON CONFLICT (id) DO NOTHING
                """
            )
        return True
    except Exception:
        return False


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class CreateEnterpriseReq(BaseModel):
    name: str
    billing_email: str = ""
    plan: str = "enterprise"


class CreateOrgUnderEnterpriseReq(BaseModel):
    name: str
    domain: str = ""
    plan: str = "pro"
    storage_provider: str = "r2"  # r2 | aws_s3 | azure_blob | local


class UpdateOrgStorageReq(BaseModel):
    active_provider: str = "r2"
    custom_bucket: str = ""
    key_prefix: str = "lumina/"


class CreateDivisionReq(BaseModel):
    name: str
    parent_division_id: str = ""
    budget_cap_usd: float = 50.0
    storage_prefix: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/", response_class=HTMLResponse)
def portal_home() -> HTMLResponse:
    html_path = APP_DIR / "web" / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-enterprise-portal", "db_ready": _init_db()}


@app.get("/api/enterprises")
def list_enterprises() -> dict[str, Any]:
    if not _init_db():
        return {"ok": False, "enterprises": []}
    with _conn() as c:
        rows = c.execute(
            """
            SELECT e.*,
                   COALESCE((SELECT COUNT(*) FROM organizations o WHERE o.enterprise_id = e.id), 0) AS org_count
            FROM enterprises e
            ORDER BY e.created_at ASC
            """
        ).fetchall()
    return {"ok": True, "enterprises": [dict(r) for r in rows]}


@app.post("/api/enterprises")
def create_enterprise(req: CreateEnterpriseReq) -> dict[str, Any]:
    if not _init_db():
        raise HTTPException(status_code=503, detail="Database unavailable")
    slug = re.sub(r"[^a-z0-9]+", "_", req.name.strip().lower()).strip("_")[:24] or "ent"
    eid = f"ent_{slug}_{int(time.time()) % 10000}"
    with _conn() as c:
        c.execute(
            "INSERT INTO enterprises (id, name, billing_email, plan) VALUES (%s, %s, %s, %s)",
            (eid, req.name.strip(), req.billing_email.strip(), req.plan.strip()),
        )
    return {"ok": True, "enterprise_id": eid, "enterprises": list_enterprises()["enterprises"]}


@app.post("/api/enterprises/{ent_id}/orgs")
def create_org_in_enterprise(ent_id: str, req: CreateOrgUnderEnterpriseReq) -> dict[str, Any]:
    if not _init_db():
        raise HTTPException(status_code=503, detail="Database unavailable")
    slug = re.sub(r"[^a-z0-9]+", "_", req.name.strip().lower()).strip("_")[:24] or "org"
    oid = f"org_{slug}_{int(time.time()) % 10000}"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO organizations (id, name, org_type, plan, domain, enterprise_id)
            VALUES (%s, %s, 'enterprise', %s, %s, %s)
            """,
            (oid, req.name.strip(), req.plan.strip(), req.domain.strip(), ent_id),
        )
        c.execute(
            "INSERT INTO org_wallets (org_id, balance_usd, credits_per_usd, spent_total_usd) VALUES (%s, 25.0, 100, 0.0) ON CONFLICT (org_id) DO NOTHING",
            (oid,),
        )
    try:
        _http_json("PUT", f"{STORAGE_SERVICE_URL}/config", {"org_id": oid, "active_provider": req.storage_provider, "key_prefix": f"{oid}/"}, timeout=5.0)
    except Exception:
        pass
    return {"ok": True, "org_id": oid, "summary": get_enterprise_summary(ent_id)}


@app.put("/api/orgs/{org_id}/storage")
def update_org_storage(org_id: str, req: UpdateOrgStorageReq) -> dict[str, Any]:
    try:
        return _http_json(
            "PUT",
            f"{STORAGE_SERVICE_URL}/config",
            {"org_id": org_id, "active_provider": req.active_provider, "custom_bucket": req.custom_bucket, "key_prefix": req.key_prefix},
            timeout=6.0,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Storage service error: {exc}")


@app.post("/api/orgs/{org_id}/divisions")
def create_division(org_id: str, req: CreateDivisionReq) -> dict[str, Any]:
    if not _init_db():
        raise HTTPException(status_code=503, detail="Database unavailable")
    slug = re.sub(r"[^a-z0-9]+", "_", req.name.strip().lower()).strip("_")[:24] or "div"
    did = f"div_{slug}_{int(time.time() * 1000) % 100000}"
    cap = max(0.0, float(req.budget_cap_usd or 0.0))
    prefix = req.storage_prefix.strip() or f"{org_id}/{slug}/"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO divisions (id, org_id, parent_division_id, name, budget_cap_usd, allocated_credits, storage_prefix)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (did, org_id, req.parent_division_id.strip(), req.name.strip(), cap, int(round(cap * 100)), prefix),
        )
    return {"ok": True, "division_id": did}


@app.delete("/api/divisions/{div_id}")
def delete_division(div_id: str) -> dict[str, Any]:
    if not _init_db():
        raise HTTPException(status_code=503, detail="Database unavailable")
    with _conn() as c:
        # Promote any child divisions up to parent before deleting
        row = c.execute("SELECT parent_division_id FROM divisions WHERE id = %s", (div_id,)).fetchone()
        parent_id = row["parent_division_id"] if row else ""
        c.execute("UPDATE divisions SET parent_division_id = %s WHERE parent_division_id = %s", (parent_id, div_id))
        c.execute("UPDATE users SET division_id = %s WHERE division_id = %s", (parent_id, div_id))
        c.execute("DELETE FROM divisions WHERE id = %s", (div_id,))
    return {"ok": True}


def _build_org_division_tree(c, org_id: str) -> list[dict[str, Any]]:
    rows = c.execute("SELECT * FROM divisions WHERE org_id = %s ORDER BY created_at ASC", (org_id,)).fetchall()
    if not rows:
        return []
    nodes: dict[str, dict[str, Any]] = {}
    for r in rows:
        did = r["id"]
        ucnt = c.execute("SELECT COUNT(*) AS cnt FROM users WHERE org_id = %s AND division_id = %s", (org_id, did)).fetchone()
        prow = c.execute(
            """
            SELECT COUNT(*) AS cnt, COALESCE(SUM(p.total_cost_usd), 0) AS spend
            FROM productions p
            JOIN users u ON u.email = p.user_email
            WHERE u.org_id = %s AND u.division_id = %s
            """,
            (org_id, did),
        ).fetchone()
        nodes[did] = {
            "id": did,
            "org_id": org_id,
            "parent_division_id": r["parent_division_id"] or "",
            "name": r["name"],
            "budget_cap_usd": round(float(r["budget_cap_usd"] or 0.0), 2),
            "allocated_credits": int(r["allocated_credits"] or 0),
            "storage_prefix": r["storage_prefix"] or "",
            "direct_users": int(ucnt["cnt"] or 0) if ucnt else 0,
            "direct_prods": int(prow["cnt"] or 0) if prow else 0,
            "direct_used_usd": round(float(prow["spend"] or 0.0), 2) if prow else 0.0,
            "children": [],
        }

    roots: list[dict[str, Any]] = []
    for n in nodes.values():
        pid = n["parent_division_id"]
        if pid and pid in nodes and pid != n["id"]:
            nodes[pid]["children"].append(n)
        else:
            roots.append(n)

    def _rollup(node: dict[str, Any]) -> tuple[float, int, int, float]:
        r_used = node["direct_used_usd"]
        r_users = node["direct_users"]
        r_prods = node["direct_prods"]
        r_child_cap = 0.0
        for ch in node["children"]:
            cu, cus, cp, cc = _rollup(ch)
            r_used += cu
            r_users += cus
            r_prods += cp
            r_child_cap += cc
        node["rollup_used_usd"] = round(r_used, 2)
        node["rollup_users"] = r_users
        node["rollup_prods"] = r_prods
        node["children_budget_sum_usd"] = round(r_child_cap, 2)
        eff_cap = max(node["budget_cap_usd"], r_child_cap)
        node["rollup_budget_cap_usd"] = round(eff_cap, 2)
        return r_used, r_users, r_prods, eff_cap

    for rt in roots:
        _rollup(rt)
    return roots


@app.get("/api/enterprises/{ent_id}/summary")
def get_enterprise_summary(ent_id: str) -> dict[str, Any]:
    if not _init_db():
        return {"ok": False}
    with _conn() as c:
        ent = c.execute("SELECT * FROM enterprises WHERE id = %s", (ent_id,)).fetchone()
        if not ent:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        orgs = c.execute("SELECT * FROM organizations WHERE enterprise_id = %s ORDER BY created_at ASC", (ent_id,)).fetchall()
        org_ids = [o["id"] for o in orgs]

        org_cards: list[dict[str, Any]] = []
        tot_bal = 0.0
        tot_used = 0.0
        tot_users = 0
        tot_prods = 0
        tot_gpu_mins = 0.0

        for o in orgs:
            oid = o["id"]
            w = c.execute("SELECT balance_usd, credits_per_usd, spent_total_usd FROM org_wallets WHERE org_id = %s", (oid,)).fetchone()
            bal = float(w["balance_usd"]) if w else 0.0
            ucnt = c.execute("SELECT COUNT(*) AS c FROM users WHERE org_id = %s", (oid,)).fetchone()
            n_users = int(ucnt["c"]) if ucnt else 0
            prow = c.execute(
                """
                SELECT COUNT(*) AS cnt, COALESCE(SUM(p.total_cost_usd), 0) AS spend, COALESCE(SUM(p.process_sec)/60.0, 0) AS mins
                FROM productions p
                JOIN users u ON u.email = p.user_email
                WHERE u.org_id = %s
                """,
                (oid,),
            ).fetchone()
            n_prods = int(prow["cnt"]) if prow else 0
            used_usd = max(float(prow["spend"] or 0.0) if prow else 0.0, float(w["spent_total_usd"] or 0.0) if w else 0.0)
            gmins = round(float(prow["mins"] or 0.0), 1) if prow else 0.0

            st_row = None
            try:
                st_row = c.execute("SELECT active_provider, custom_bucket FROM org_storage_configs WHERE org_id = %s", (oid,)).fetchone()
            except Exception:
                pass
            active_storage = st_row["active_provider"] if st_row else "r2"

            tot_bal += bal
            tot_used += used_usd
            tot_users += n_users
            tot_prods += n_prods
            tot_gpu_mins += gmins

            div_tree = _build_org_division_tree(c, oid)
            org_cards.append({
                "id": oid,
                "name": o["name"],
                "org_type": o.get("org_type", "enterprise"),
                "plan": o.get("plan", "pro"),
                "domain": o.get("domain", ""),
                "balance_usd": round(bal, 2),
                "ai_credits": int(round(bal * 100)),
                "used_usd": round(used_usd, 2),
                "used_credits": int(round(used_usd * 100)),
                "user_count": n_users,
                "production_count": n_prods,
                "gpu_mins": gmins,
                "storage_provider": active_storage,
                "custom_bucket": st_row["custom_bucket"] if st_row else "",
                "divisions": div_tree,
            })

        by_type: list[dict[str, Any]] = []
        txs: list[dict[str, Any]] = []
        audits: list[dict[str, Any]] = []
        if org_ids:
            try:
                bt_rows = c.execute(
                    """
                    SELECT a.model_type, COUNT(*) AS artifacts, COALESCE(SUM(a.gpu_mins), 0) AS gpu_mins,
                           COALESCE(SUM(a.total_cost_usd), 0) AS cost_usd, COALESCE(SUM(a.ai_credits), 0) AS ai_credits
                    FROM artifact_usage_metrics a
                    JOIN users u ON u.email = a.user_email
                    WHERE u.org_id = ANY(%s)
                    GROUP BY a.model_type
                    ORDER BY cost_usd DESC
                    """,
                    (org_ids,),
                ).fetchall()
                by_type = [dict(r) for r in bt_rows]
            except Exception:
                pass
            try:
                tx_rows = c.execute(
                    "SELECT * FROM payment_transactions WHERE org_id = ANY(%s) ORDER BY created_at DESC LIMIT 20",
                    (org_ids,),
                ).fetchall()
                txs = [dict(r) for r in tx_rows]
            except Exception:
                pass
            try:
                au_rows = c.execute(
                    "SELECT * FROM audit_logs WHERE org_id = ANY(%s) ORDER BY created_at DESC LIMIT 25",
                    (org_ids,),
                ).fetchall()
                audits = [dict(r) for r in au_rows]
            except Exception:
                pass

    live_hourly_usd = 0.0
    try:
        wd = _http_json("GET", f"{GPU_PROVISIONER_URL}/workers", timeout=2.5)
        live_hourly_usd = round(float(wd.get("hourly_usd") or 0.0), 2)
    except Exception:
        pass

    return {
        "ok": True,
        "enterprise": dict(ent),
        "totals": {
            "org_count": len(org_cards),
            "balance_usd": round(tot_bal, 2),
            "ai_credits": int(round(tot_bal * 100)),
            "used_usd": round(tot_used, 2),
            "used_credits": int(round(tot_used * 100)),
            "user_count": tot_users,
            "production_count": tot_prods,
            "gpu_mins": round(tot_gpu_mins, 1),
            "live_hourly_usd": live_hourly_usd,
        },
        "orgs": org_cards,
        "usage_by_type": by_type,
        "transactions": txs,
        "audit_logs": audits,
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8780"))
    uvicorn.run(app, host="0.0.0.0", port=port)
