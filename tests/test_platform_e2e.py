#!/usr/bin/env python3
"""Lumina Studio — Automated End-to-End Microservices Contract & Integration Test Suite.

Run with:
    python tests/test_platform_e2e.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from typing import Any


def _req(method: str, url: str, payload: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"Content-Type": "application/json"} if data is not None else {}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def main() -> int:
    passed = 0
    failed = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  [PASS] {name}" + (f" ({detail})" if detail else ""))
        else:
            failed += 1
            print(f"  [FAIL] {name}" + (f" -> {detail}" if detail else ""))

    print("=== Lumina Platform E2E Microservices Verification ===")

    # 1) Gateway 30-service health matrix
    st, mat = _req("GET", "http://127.0.0.1:8080/api/matrix")
    check("Gateway /api/matrix (30/30)", st == 200 and isinstance(mat, dict) and mat.get("online", 0) >= 30, f"{mat.get('online')}/{mat.get('total')} healthy" if isinstance(mat, dict) else str(st))

    # 2) Public API Gateway auth guard (must reject missing API key with 401)
    st, _ = _req("GET", "http://127.0.0.1:8080/api/v1/wallet")
    check("Gateway API-Key 401 guard", st == 401, f"HTTP {st}")

    # 3) Multi-Cloud GPU Provisioner
    st, gp = _req("GET", "http://127.0.0.1:8767/health")
    check("lumina-gpu-provisioner -> vast", st == 200 and gp.get("ok") and any(p.get("name") == "vast" and p.get("online") for p in gp.get("providers", [])))

    # 4) Billing Cost Matrix, Plans & Balance Check
    st, cm = _req("GET", "http://127.0.0.1:8769/cost-matrix")
    check("lumina-billing Cost Matrix", st == 200 and len(cm.get("items", [])) >= 9, f"{len(cm.get('items', []))} models")
    st, pl = _req("GET", "http://127.0.0.1:8769/plans")
    check("lumina-billing Subscription Plans", st == 200 and len(pl.get("plans", [])) == 4, f"plan={pl.get('subscription',{}).get('plan_code')}")
    st, chk = _req("POST", "http://127.0.0.1:8769/check-balance", {"org_id": "org_personal", "min_credits": 10})
    check("lumina-billing Pre-Flight Balance Check", st == 200 and chk.get("ok") and chk.get("available_credits", 0) >= 0, f"{chk.get('available_credits')} cr")

    # 5) Payment Providers (Stripe & PayPal)
    st1, sp = _req("GET", "http://127.0.0.1:8771/health")
    st2, pp = _req("GET", "http://127.0.0.1:8772/health")
    check("stripe-payments & paypal-payments", st1 == 200 and st2 == 200 and sp.get("ok") and pp.get("ok"))

    # 6) Analytics (Benchmarks + Hourly/Daily/Weekly Usage)
    st, an = _req("GET", "http://127.0.0.1:8770/benchmarks")
    check("lumina-analytics /benchmarks", st == 200 and an.get("ok"), f"{len(an.get('production_costs', []))} prods")
    st, us = _req("GET", "http://127.0.0.1:8770/usage?granularity=daily")
    check("lumina-analytics /usage?granularity=daily", st == 200 and us.get("ok"), f"{us.get('summary',{}).get('total_artifacts')} artifacts")

    # 7) Multi-Cloud Storage Orchestrator (R2 + AWS S3 + Azure Blob)
    st, sto = _req("GET", "http://127.0.0.1:8776/health")
    provs = {p["provider"]: p["online"] for p in sto.get("providers", [])} if isinstance(sto, dict) else {}
    check("lumina-storage -> r2, aws_s3, azure_blob", st == 200 and all(provs.get(k) for k in ("r2", "aws_s3", "azure_blob")), str(provs))

    # 8) Enterprise Portal + Nested Divisions
    st, ent = _req("GET", "http://127.0.0.1:8780/api/enterprises/ent_lumina_default/summary")
    check("lumina-enterprise-portal rollup", st == 200 and ent.get("ok") and isinstance(ent.get("orgs"), list), f"{len(ent.get('orgs', []))} org(s)")

    # 9) Brand/Voice/SFX, Publishing Scheduler, Collab, Repurposer, Notifications, Auth
    for name, url in [
        ("lumina-brand-voice", "http://127.0.0.1:8773/health"),
        ("lumina-publishing", "http://127.0.0.1:8774/health"),
        ("lumina-collab", "http://127.0.0.1:8775/health"),
        ("lumina-repurposer", "http://127.0.0.1:8781/health"),
        ("lumina-notifications", "http://127.0.0.1:8782/health"),
        ("lumina-auth", "http://127.0.0.1:8783/health"),
    ]:
        st, d = _req("GET", url)
        check(name, st == 200 and isinstance(d, dict) and d.get("ok") is True)

    # 10) RBAC 9 Built-in Roles & 23 Studio Tabs
    st, rb = _req("GET", "http://127.0.0.1:8765/api/admin/rbac")
    check("lumina-ui RBAC 9 roles", st == 200 and len(rb.get("roles", [])) >= 9, f"{len(rb.get('roles', []))} roles")
    st, acc = _req("GET", "http://127.0.0.1:8765/api/me/access")
    check("lumina-ui 23 Studio Tabs", st == 200 and len(acc.get("allowed_tabs", [])) >= 23, f"{len(acc.get('allowed_tabs', []))} tabs")

    # 11) Self-Learning Languages + Mobile PWA Manifests
    st, lgs = _req("GET", "http://127.0.0.1:8765/api/languages")
    check("Self-Learning Languages API", st == 200 and len(lgs.get("languages", [])) >= 12, f"{len(lgs.get('languages', []))} langs")
    st_m1, _ = _req("GET", "http://127.0.0.1:8765/manifest.json")
    st_m2, _ = _req("GET", "http://127.0.0.1:8791/manifest.json")
    check("Installable Mobile PWA Manifests (Studio & Room)", st_m1 == 200 and st_m2 == 200)

    # 12) Next-Gen Platform Services (Ingest/Dub, Enhancer, Video Router, Personalization, Marketplace, Governance, Cloud Media, Room Studio)
    for name, url in [
        ("lumina-ingest-dub", "http://127.0.0.1:8784/health"),
        ("lumina-footage-enhancer", "http://127.0.0.1:8785/health"),
        ("lumina-video-router", "http://127.0.0.1:8786/health"),
        ("lumina-personalization", "http://127.0.0.1:8787/health"),
        ("lumina-marketplace", "http://127.0.0.1:8788/health"),
        ("lumina-governance", "http://127.0.0.1:8789/health"),
        ("lumina-cloud-media", "http://127.0.0.1:8790/health"),
        ("lumina-room-studio", "http://127.0.0.1:8791/health"),
        ("lumina-cinema-director", "http://127.0.0.1:8792/health"),
        ("lumina-family", "http://127.0.0.1:8793/health"),
        ("lumina-business", "http://127.0.0.1:8794/health"),
    ]:
        st, d = _req("GET", url)
        check(name, st == 200 and isinstance(d, dict) and d.get("ok") is True)

    # 13) Commercial Auth Register + Login + Verify
    st_reg, r_reg = _req("POST", "http://127.0.0.1:8783/auth/register", {"email": "e2e_check@lumina.studio", "password": "StrongPassword123!", "full_name": "E2E Tester"})
    st_log, r_log = _req("POST", "http://127.0.0.1:8783/auth/login", {"email": "e2e_check@lumina.studio", "password": "StrongPassword123!"})
    tok = r_log.get("token", "") if isinstance(r_log, dict) else ""
    st_ver, r_ver = _req("GET", f"http://127.0.0.1:8783/auth/verify?token={tok}") if tok else (0, {})
    check("lumina-auth Password + Signed Token Flow", st_reg == 200 and st_log == 200 and st_ver == 200 and r_ver.get("ok") is True)

    # 14) Idempotency-Key Replay Verification (Cinema Director must return exact same project ID on retry)
    ikey = "e2e-idem-cinema-001"
    st_i1, r_i1 = _req("POST", "http://127.0.0.1:8792/projects", {"org_id": "org_personal", "title": "Idempotency Test Film"}, headers={"Idempotency-Key": ikey})
    st_i2, r_i2 = _req("POST", "http://127.0.0.1:8792/projects", {"org_id": "org_personal", "title": "Idempotency Test Film"}, headers={"Idempotency-Key": ikey})
    p1 = (r_i1.get("project") or {}).get("id") if isinstance(r_i1, dict) else None
    p2 = (r_i2.get("project") or {}).get("id") if isinstance(r_i2, dict) else None
    check("Idempotency-Key Replay (zero duplicate creation)", st_i1 == 200 and st_i2 == 200 and bool(p1) and p1 == p2, f"id={p1}")

    # 15) Self-Healing Watchdog active on Gateway
    st_sh, sh = _req("GET", "http://127.0.0.1:8080/api/self-heal/status")
    check("Gateway Self-Healing Watchdog", st_sh == 200 and isinstance(sh, dict) and sh.get("watchdog") == "active")

    print(f"\n=== RESULT: {passed} PASSED, {failed} FAILED ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
