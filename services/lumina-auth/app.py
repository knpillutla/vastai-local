#!/usr/bin/env python3
"""Lumina Studio — Enterprise Auth, SSO & Team Invites Microservice (`lumina-auth`, port 8783).

Owns:
  - Enterprise SSO Domain Routing (`sso_providers` — SAML 2.0 / OIDC / Google Workspace)
  - Team Invite Links (`team_invites` — pre-scoped to `org_id`, `division_id`, and `role_code`)
  - Shared by both `lumina-ui` (:8765) and `lumina-enterprise-portal` (:8780)
"""

from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Lumina Auth, Enterprise SSO & Team Invites", version="1.0.0")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sso_providers (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    domain TEXT NOT NULL UNIQUE,
    protocol TEXT NOT NULL DEFAULT 'oidc',
    issuer_url TEXT NOT NULL DEFAULT '',
    client_id TEXT NOT NULL DEFAULT '',
    default_role_code TEXT NOT NULL DEFAULT 'user',
    default_division_id TEXT NOT NULL DEFAULT '',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS team_invites (
    token TEXT PRIMARY KEY,
    org_id TEXT NOT NULL DEFAULT 'org_personal',
    division_id TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL,
    role_code TEXT NOT NULL DEFAULT 'contributor',
    invited_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    accepted_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_invites_org ON team_invites(org_id, created_at DESC);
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
        return True
    except Exception:
        return False


class UpsertSSOReq(BaseModel):
    org_id: str = "org_personal"
    domain: str
    protocol: str = "oidc"  # oidc | saml | google_workspace
    issuer_url: str = ""
    client_id: str = ""
    default_role_code: str = "contributor"
    default_division_id: str = ""
    enabled: bool = True


class CreateInviteReq(BaseModel):
    org_id: str = "org_personal"
    division_id: str = ""
    email: str
    role_code: str = "contributor"
    invited_by: str = ""


@app.on_event("startup")
def _on_startup() -> None:
    _init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lumina-auth", "protocols": ["oidc", "saml", "google_workspace", "team_invites", "password_jwt"]}


class RegisterReq(BaseModel):
    email: str
    password: str
    full_name: str = ""
    org_id: str = "org_personal"


class LoginReq(BaseModel):
    email: str
    password: str


def _ensure_cred_table() -> None:
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_credentials (
                email TEXT PRIMARY KEY,
                full_name TEXT NOT NULL DEFAULT '',
                org_id TEXT NOT NULL DEFAULT 'org_personal',
                salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )


def _sign_token(email: str, org_id: str) -> str:
    import base64, hashlib, hmac, time
    secret = os.environ.get("AUTH_JWT_SECRET", "lumina_dev_jwt_secret_change_in_prod").encode("utf-8")
    payload = base64.urlsafe_b64encode(f"{email}|{org_id}|{int(time.time()) + 86400 * 7}".encode("utf-8")).decode("ascii")
    sig = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


@app.post("/auth/register")
def auth_register(req: RegisterReq) -> dict[str, Any]:
    import hashlib, secrets
    em = req.email.strip().lower()
    if "@" not in em or len(req.password) < 8:
        raise HTTPException(status_code=400, detail="Valid email and password (>= 8 chars) required.")
    _ensure_cred_table()
    salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac("sha256", req.password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()
    with _conn() as c:
        c.execute(
            "INSERT INTO auth_credentials (email, full_name, org_id, salt, pw_hash) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (email) DO NOTHING",
            (em, req.full_name.strip(), req.org_id, salt, pw_hash),
        )
    return {"ok": True, "email": em, "token": _sign_token(em, req.org_id)}


@app.post("/auth/login")
def auth_login(req: LoginReq) -> dict[str, Any]:
    import hashlib, hmac
    em = req.email.strip().lower()
    _ensure_cred_table()
    with _conn() as c:
        row = c.execute("SELECT * FROM auth_credentials WHERE email = %s", (em,)).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    check = hashlib.pbkdf2_hmac("sha256", req.password.encode("utf-8"), row["salt"].encode("utf-8"), 120000).hex()
    if not hmac.compare_digest(check, row["pw_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"ok": True, "email": em, "org_id": row["org_id"], "token": _sign_token(em, row["org_id"])}


@app.get("/auth/verify")
def auth_verify(token: str) -> dict[str, Any]:
    import base64, hashlib, hmac, time
    secret = os.environ.get("AUTH_JWT_SECRET", "lumina_dev_jwt_secret_change_in_prod").encode("utf-8")
    if "." not in token:
        raise HTTPException(status_code=401, detail="Invalid token")
    payload, sig = token.rsplit(".", 1)
    expected = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="Invalid token signature")
    email, org_id, exp = base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8").split("|")
    if int(exp) < int(time.time()):
        raise HTTPException(status_code=401, detail="Token expired")
    return {"ok": True, "email": email, "org_id": org_id}


@app.get("/sso")
def list_sso(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM sso_providers WHERE org_id = %s ORDER BY domain ASC", (oid,)).fetchall()
    return {"ok": True, "providers": [dict(r) for r in rows]}


@app.post("/sso")
def upsert_sso(req: UpsertSSOReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    dom = req.domain.strip().lower().lstrip("@")
    if not dom or "." not in dom:
        raise HTTPException(status_code=400, detail="Valid email domain required (e.g. acme.com)")
    _init_db()
    sid = f"sso_{dom.replace('.', '_')}"
    with _conn() as c:
        c.execute(
            """
            INSERT INTO sso_providers (id, org_id, domain, protocol, issuer_url, client_id, default_role_code, default_division_id, enabled, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (domain) DO UPDATE SET
                org_id = EXCLUDED.org_id,
                protocol = EXCLUDED.protocol,
                issuer_url = EXCLUDED.issuer_url,
                client_id = EXCLUDED.client_id,
                default_role_code = EXCLUDED.default_role_code,
                default_division_id = EXCLUDED.default_division_id,
                enabled = EXCLUDED.enabled,
                updated_at = NOW()
            """,
            (sid, oid, dom, req.protocol, req.issuer_url.strip(), req.client_id.strip(), req.default_role_code, req.default_division_id, req.enabled),
        )
    return list_sso(oid)


@app.get("/sso/resolve")
def resolve_sso(email: str) -> dict[str, Any]:
    if "@" not in email:
        return {"ok": True, "sso_enabled": False}
    dom = email.split("@", 1)[1].strip().lower()
    _init_db()
    with _conn() as c:
        row = c.execute("SELECT * FROM sso_providers WHERE domain = %s AND enabled = TRUE", (dom,)).fetchone()
    if not row:
        return {"ok": True, "sso_enabled": False}
    return {"ok": True, "sso_enabled": True, "provider": dict(row)}


@app.get("/invites")
def list_invites(org_id: str = "org_personal") -> dict[str, Any]:
    oid = str(org_id or "org_personal").strip().lower()
    _init_db()
    with _conn() as c:
        rows = c.execute("SELECT * FROM team_invites WHERE org_id = %s ORDER BY created_at DESC LIMIT 50", (oid,)).fetchall()
    return {"ok": True, "invites": [dict(r) for r in rows]}


@app.post("/invites")
def create_invite(req: CreateInviteReq) -> dict[str, Any]:
    oid = str(req.org_id or "org_personal").strip().lower()
    em = req.email.strip().lower()
    if "@" not in em:
        raise HTTPException(status_code=400, detail="Valid email required")
    _init_db()
    tok = f"inv_{secrets.token_urlsafe(12)}"
    with _conn() as c:
        c.execute(
            "INSERT INTO team_invites (token, org_id, division_id, email, role_code, invited_by) VALUES (%s, %s, %s, %s, %s, %s)",
            (tok, oid, req.division_id, em, req.role_code, req.invited_by),
        )
    return {"ok": True, "token": tok, "invite_url": f"/invite/{tok}", "invites": list_invites(oid)["invites"]}


@app.post("/invites/{token}/accept")
def accept_invite(token: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        inv = c.execute("SELECT * FROM team_invites WHERE token = %s", (token,)).fetchone()
        if not inv:
            raise HTTPException(status_code=404, detail="Invite not found")
        c.execute("UPDATE team_invites SET status = 'accepted', accepted_at = NOW() WHERE token = %s", (token,))
        c.execute(
            """
            INSERT INTO users (email, name, org_id, division_id, role_code)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (email) DO UPDATE SET org_id = EXCLUDED.org_id, division_id = EXCLUDED.division_id, role_code = EXCLUDED.role_code
            """,
            (inv["email"], inv["email"].split("@")[0].title(), inv["org_id"], inv["division_id"], inv["role_code"]),
        )
    return {"ok": True, "email": inv["email"], "org_id": inv["org_id"], "role_code": inv["role_code"]}


@app.delete("/invites/{token}")
def revoke_invite(token: str) -> dict[str, Any]:
    _init_db()
    with _conn() as c:
        c.execute("DELETE FROM team_invites WHERE token = %s", (token,))
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8783"))
    uvicorn.run(app, host="0.0.0.0", port=port)
