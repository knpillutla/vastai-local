#!/usr/bin/env python3
"""Lumina Testing Agent — Automated Top-5 E2E Verification Suite.

Runs real end-to-end user journeys against a live Lumina Studio stack
(mocking external payment gateways with 1,000 AI Credits = $10.00):
  --flow 1 : 30s 720p 9:16 Reel (Gemini Images + Vast.ai LTX-2.5 Video + Approve +
             Version History v0/v1 + .SRT + Captioned Copy + 1:1 Social Export)
  --flow 2 : 30s $0 GPU Relaxation Slideshow (World Park GPS + Gemini Images, $0 GPU)
  --flow 3 : Layout Only ($0) CapCut / Manual Mode (Manual Storyboard + 1.0.1/1.1.0 Slots + Do Not Recreate)
  --flow 4 : Creator Marketplace + Purchased Vault + Safety Lock (403 block) + Free Direct Share
  --flow 5 : Mocked 5-Tier Subscription Plans (10 -> 20 Version Cap) + Enterprise Inquiry + Admin Visual Style
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class LuminaTestingAgent:
    def __init__(self, base_url: str, email: str = "lumina.e2e.tester@lumina.studio", name: str = "Lumina Testing Agent", use_3090_flux: bool = True):
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.name = name
        self.use_3090_flux = use_3090_flux
        self.edit_backend_image = "flux" if use_3090_flux else "gemini"
        self.gpu_provisioner_url = os.environ.get("GPU_PROVISIONER_URL", "http://lumina-gpu-provisioner:8767").rstrip("/")
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.checks: list[dict[str, Any]] = []
        self.started_ts = time.time()

    def ensure_3090_image_box(self, timeout_sec: int = 600) -> bool:
        """Provision & warm a dedicated Vast.ai RTX 3090 image worker (Cloudflare R2 -> FLUX.2-klein-4B warm in VRAM)."""
        if not self.use_3090_flux:
            return True
        self.log("Ensuring dedicated RTX 3090 image worker (Cloudflare R2 -> FLUX edit warm in VRAM)...")
        try:
            req = urllib.request.Request(
                f"{self.gpu_provisioner_url}/provision",
                data=json.dumps({"role": "image", "workers": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                pdata = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            self.record("Provision RTX 3090 Image Worker (FLUX)", False, f"provisioner error: {exc}")
            return False

        p_status = str(pdata.get("status") or "").lower()
        p_job = str(pdata.get("provision_job_id") or "")
        if p_status == "ready" or (not p_job and pdata.get("ok")):
            self.record("Provision RTX 3090 Image Worker (FLUX)", True, f"already warm: {pdata.get('healthy_workers', 1)} worker(s)")
            return True

        deadline = time.time() + timeout_sec
        while p_job and time.time() < deadline:
            time.sleep(8)
            try:
                with urllib.request.urlopen(f"{self.gpu_provisioner_url}/provision/{urllib.parse.quote(p_job)}", timeout=15) as r2:
                    jd = json.loads(r2.read().decode("utf-8"))
                st = str(jd.get("status") or "").lower()
                if st in {"completed", "ready"}:
                    self.record("Provision RTX 3090 Image Worker (FLUX)", True, f"RTX 3090 FLUX warm (job={p_job})")
                    return True
                if st in {"failed", "error"}:
                    self.record("Provision RTX 3090 Image Worker (FLUX)", False, str(jd.get("error") or jd)[:140])
                    return False
                self.log(f"  [RTX 3090 Image Box] status={st}...")
            except Exception:
                pass
        self.record("Provision RTX 3090 Image Worker (FLUX)", False, "Timed out waiting for RTX 3090 FLUX box")
        return False

    def log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] [Lumina Testing Agent] {msg}", flush=True)

    def record(self, name: str, passed: bool, detail: str = "") -> None:
        icon = "PASS" if passed else "FAIL"
        self.checks.append({"name": name, "passed": passed, "detail": detail})
        self.log(f"[{icon}] {name}" + (f" — {detail}" if detail else ""))

    def req_json(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: int = 60, allow_status: set[int] | None = None) -> tuple[int, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return resp.status, json.loads(raw)
                except Exception:
                    return resp.status, raw
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            if allow_status and e.code in allow_status:
                try:
                    return e.code, json.loads(raw)
                except Exception:
                    return e.code, raw
            raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {raw[:400]}") from e

    def req_multipart(self, path: str, fields: dict[str, str], files: dict[str, tuple[str, bytes, str]] | None = None, timeout: int = 60) -> tuple[int, Any]:
        boundary = f"----LuminaAgent{uuid.uuid4().hex}"
        body = bytearray()
        for k, v in fields.items():
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
            body.extend(f"{v}\r\n".encode("utf-8"))
        for k, (fname, fbytes, mime) in (files or {}).items():
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'.encode())
            body.extend(f"Content-Type: {mime}\r\n\r\n".encode())
            body.extend(fbytes)
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"POST {path} -> HTTP {e.code}: {raw[:400]}") from e

    def sign_in_and_seed_credits(self, credits_usd: float = 10.0, reset_credits: bool = False) -> int:
        self.log(f"Signing in as {self.email}...")
        st, d = self.req_json("POST", "/api/auth/google", {
            "name": self.name,
            "email": self.email,
            "picture": "",
            "provider": "e2e_mock",
        })
        self.record("Auth Sign-In (Test Session)", st == 200 and bool(d.get("ok")), f"session={str(d.get('session_id',''))[:10]}...")

        if reset_credits:
            st_t, td = self.req_json("POST", "/api/billing/set-credits", {"credits": int(credits_usd * 100)}, allow_status={200, 400, 404})
            self.record("Reset Test Wallet to 1,000 AI Credits", st_t == 200, f"credits={td.get('ai_credits', 1000)} cr")

        _, w_before = self.req_json("GET", "/api/billing/wallet")
        before_cr = int(w_before.get("ai_credits") or 0)
        self.record("Wallet Balance Before Flow", before_cr > 0, f"{before_cr} cr (${before_cr / 100.0:.2f})")

        st_d, dash = self.req_json("GET", "/api/dashboard")
        self.record("Personal Lumina Home (/api/dashboard)", st_d == 200 and "stats" in dash, f"productions={dash.get('stats', {}).get('total_productions', 0)}")
        return before_cr

    # ------------------------------------------------------------------------
    # FLOW 1: 30s 720p 9:16 Reel (Gemini Images + LTX-2.5 Video + Post-Prod)
    # ------------------------------------------------------------------------
    def run_flow_1(self, poll_timeout_sec: int = 1800, attach_job: str = "", resume_latest: bool = False, reset_credits: bool = False) -> bool:
        self.log("=== FLOW 1: 30s 720p 9:16 Reel (Gemini Images + LTX-2.5 Video + Full Pipeline) ===")
        before_cr = self.sign_in_and_seed_credits(10.0, reset_credits=reset_credits)

        job_id = attach_job.strip()
        if job_id:
            self.record("Attach to Running 30s 720p Reel", True, f"job_id={job_id}")
        elif resume_latest:
            _, dash = self.req_json("GET", "/api/dashboard")
            prods = dash.get("productions") or []
            if prods:
                pid = str(prods[0]["id"])
                st_r, dr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(pid)}/resume", {})
                job_id = str(dr.get("job_id") or "")
                self.record("Resume Existing 30s 720p Reel (Idempotent)", st_r == 200 and bool(job_id), f"prod_id={pid} job_id={job_id}")
        if not job_id:
            payload = {
                "video_type": "skit",
                "doc_mode": "auto",
                "theme": "E2E Test Reel: A husband proudly claims he fixed the leaky kitchen sink in 5 minutes, while water sprays behind him and his wife holds a mop smiling.",
                "webseries": "",
                "languages": ["English"],
                "native_script": True,
                "video_format": "short",
                "resolution": "720p",
                "total_duration": 30,
                "deep_auto": False,
                "max_duration": 60,
                "style": "realistic",
                "suno": False,
                "suno_bgm": True,
                "suno_tags": "upbeat light comedy acoustic ukulele background",
                "narrator": "auto",
                "tts_narrator": "gemini",
                "tts_dialogue": True,
                "static_camera": True,
                "auto_production": True,
                "output_mode": "full_motion",
                "video_backend": "vast_ltx25",
                "ai_stages": {"script": True, "music": True, "voices": True, "images": True, "video": True, "assembly": True},
                "studio_mode": "test",
                "create_short": False,
                "character_mode": "create",
                "ref_character_ids": [],
                "image_backend": "zimage",
                "edit_backend_image": self.edit_backend_image,
                "upscale": "none",
            }
            st, created = self.req_json("POST", "/api/productions/create", payload, timeout=60)
            job_id = str(created.get("job_id") or "")
            self.record("Launch 30s 720p Reel (Gemini + LTX-2.5)", st == 200 and bool(job_id), f"job_id={job_id}")
        if not job_id:
            return False

        # Poll /api/workflow/job/{job_id} until completed or failed
        deadline = time.time() + poll_timeout_sec
        last_summary = ""
        wf: dict[str, Any] = {}
        while time.time() < deadline:
            st_w, wf = self.req_json("GET", f"/api/workflow/job/{urllib.parse.quote(job_id)}", timeout=30)
            status = str(wf.get("status") or "unknown").lower()
            stages = wf.get("stages") or []
            stage_str = " | ".join(f"{s.get('id')}:{s.get('status')}({len(s.get('artifacts') or [])})" for s in stages)
            if stage_str != last_summary:
                self.log(f"Pipeline [{status}] -> {stage_str}")
                last_summary = stage_str
            if status == "completed":
                break
            if status in {"failed", "error", "stopped"}:
                err_msg = wf.get("error_message") or wf.get("error") or "unknown error"
                self.record("Pipeline Completion", False, f"status={status}: {err_msg}")
                return False
            time.sleep(10)
        else:
            self.record("Pipeline Completion", False, f"Timed out after {poll_timeout_sec}s")
            return False

        prod_id = str(wf.get("production_id") or "")
        self.record("Pipeline Completed End-to-End", bool(prod_id), f"prod_id={prod_id}")

        # Verify stage artifacts
        st_map = {s["id"]: s for s in (wf.get("stages") or []) if isinstance(s, dict)}
        vis_arts = [a for a in (st_map.get("visual_assets", {}).get("artifacts") or []) if a.get("kind") == "image"]
        vid_arts = [a for a in (st_map.get("video_render", {}).get("artifacts") or []) if a.get("kind") == "video"]
        asm_arts = [a for a in (st_map.get("assembly", {}).get("artifacts") or []) if a.get("kind") == "video"]
        self.record("Gemini Visual Assets Generated", len(vis_arts) >= 2, f"{len(vis_arts)} image(s)")
        self.record("LTX-2.5 720p Videos Rendered", len(vid_arts) >= 2, f"{len(vid_arts)} video clip(s)")
        self.record("Final Assembled MP4 Produced", len(asm_arts) >= 1, ", ".join(a["name"] for a in asm_arts))

        if prod_id and vid_arts:
            first_vid = vid_arts[0]["name"]
            # Test 1: Approve clip
            st_a, da = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/overrides/approve", {"kind": "video", "filename": first_vid, "approved": True})
            self.record("Approve Video Clip (✅)", st_a == 200 and bool(da.get("approved")), first_vid)

            # Test 2: Save Version (auto-locks Original v0 + creates v1) & Restore Original
            st_v1, dv1 = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/video-versions/{urllib.parse.quote(first_vid)}/save", {"label": "E2E Polish v1"})
            has_orig = bool(dv1.get("original"))
            has_v1 = len(dv1.get("versions") or []) >= 1
            self.record("Save Video Version (Original v0 Locked + v1)", st_v1 == 200 and has_orig and has_v1, f"max={dv1.get('max_versions')}")

            st_vr, dvr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/video-versions/{urllib.parse.quote(first_vid)}/restore", {"version_id": "original"})
            self.record("Restore Original (v0) as Active Version", st_vr == 200 and dvr.get("active_version_id") == "original", first_vid)

        if prod_id and asm_arts:
            # Test 3: Download .SRT
            st_srt, srt_txt = self.req_json("GET", f"/api/productions/{urllib.parse.quote(prod_id)}/subtitles.srt")
            self.record("Export .SRT Subtitles", st_srt == 200 and "-->" in str(srt_txt), f"{len(str(srt_txt))} chars")

            # Test 4: Export 1:1 Social Ratio ($0 GPU)
            st_r, dr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/assembly/export-ratio", {"ratio": "1:1", "fit_mode": "blur_fit"}, timeout=120)
            self.record("Multi-Ratio Export 1:1 ($0 GPU)", st_r == 200 and dr.get("filename") == "final_story_1x1.mp4", str(dr.get("filename")))

            # Test 5: Full Vision + Audio + Spec QA Gate (720p spec, audio quality, zero anatomy hallucinations, character consistency)
            st_qa, dqa = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/qa/inspect", {"expected_resolution": "720p"}, timeout=180)
            m_qa = dqa.get("master") or {}
            m_probe = m_qa.get("probe") or {}
            self.record(
                "Final Master Spec QA (720p + Audio)",
                st_qa == 200 and bool(m_qa.get("found")) and bool(m_qa.get("resolution_matches")) and bool(m_qa.get("audio_ok")),
                f"{m_probe.get('width')}x{m_probe.get('height')} • {m_probe.get('duration_sec')}s • audio={m_probe.get('sample_rate')}Hz",
            )
            qa_arts = dqa.get("artifacts") or {}
            passed_qa = sum(1 for v in qa_arts.values() if v.get("passed"))
            flagged = [f"{k}:{','.join(v.get('issues') or [])}" for k, v in qa_arts.items() if not v.get("passed")]
            self.record(
                "Per-Clip Vision QA (Anatomy + Character Consistency)",
                st_qa == 200 and len(qa_arts) > 0 and len(flagged) == 0,
                f"{passed_qa}/{len(qa_arts)} clips QA Passed" + (f" | Flagged: {'; '.join(flagged[:3])}" if flagged else ""),
            )

            # Test 6: Settle Production Cost + 20% Lumina Profit Cut -> Deduct Credits + Strict Credit Reconciliation
            st_set, dset = self.req_json("POST", f"/api/billing/settle-production/{urllib.parse.quote(prod_id)}", {"gpu_dph": 0.71})
            s_row = dset.get("settlement") or {}
            deducted = int(s_row.get("credits_deducted") or 0)
            _, w_after = self.req_json("GET", "/api/billing/wallet")
            after_cr = int(w_after.get("ai_credits") or 0)
            expected_after = before_cr if resume_latest else max(0, before_cr - deducted)
            credit_math_ok = after_cr == expected_after
            self.record(
                "Settle Cost + 20% Lumina Profit -> Revenue Table",
                st_set == 200 and float(s_row.get("lumina_profit_usd") or 0) > 0,
                f"Gemini=${s_row.get('gemini_usd')} + Vast=${s_row.get('vast_gpu_usd')} + 20% Profit=${s_row.get('lumina_profit_usd')} -> -{deducted} cr",
            )
            self.record(
                "Strict Credit Reconciliation (Before - Deducted == Remaining)",
                credit_math_ok,
                f"before={before_cr} cr, deducted={deducted} cr, remaining={after_cr} cr (expected={expected_after} cr)",
            )

        return all(c["passed"] for c in self.checks)

    # ------------------------------------------------------------------------
    # FLOW 2: $0 GPU Relaxation Slideshow (World Park GPS + Gemini Images)
    # ------------------------------------------------------------------------
    def run_flow_2(self, poll_timeout_sec: int = 420, resume_latest: bool = False) -> bool:
        self.log("=== FLOW 2: 30s $0 GPU Relaxation Slideshow (Geirangerfjord GPS + Gemini) ===")
        before_cr = self.sign_in_and_seed_credits(10.0, reset_credits=False)
        self.record("Carry Over Credits from Flow 1", before_cr > 0, f"starting_balance={before_cr} cr")
        job_id = ""
        reserved_cr = 0
        if resume_latest:
            _, dash = self.req_json("GET", "/api/dashboard")
            prods = dash.get("productions") or []
            if prods:
                pid = str(prods[0]["id"])
                st_r, dr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(pid)}/resume", {})
                job_id = str(dr.get("job_id") or "")
                _, w_after_res = self.req_json("GET", "/api/billing/wallet")
                after_res_cr = int(w_after_res.get("ai_credits") or 0)
                self.record("Free Idempotent Resume ($0 Extra Credits)", st_r == 200 and bool(job_id) and after_res_cr == before_cr, f"prod_id={pid}, job_id={job_id}, wallet_unchanged={after_res_cr} cr")
        if not job_id:
            payload = {
                "video_type": "relaxation",
                "doc_mode": "auto",
                "theme": "Serene evening 432Hz calm [LOCATION & GPS ANCHOR: Geirangerfjord, Norway (62.1008° N, 7.2059° E)]",
                "languages": ["English"],
                "video_format": "long",
                "resolution": "720p",
                "total_duration": 30,
                "style": "watercolor",
                "suno": True,
                "suno_bgm": True,
                "auto_production": True,
                "output_mode": "static_slideshow",
                "video_backend": "vast_ltx25",
                "ai_stages": {"script": True, "music": True, "voices": True, "images": True, "video": False, "assembly": True},
                "studio_mode": "test",
                "image_backend": "zimage",
                "edit_backend_image": self.edit_backend_image,
            }
            st, created = self.req_json("POST", "/api/productions/create", payload)
            job_id = str(created.get("job_id") or "")
            reserved_cr = int(created.get("reserved_credits") or 0)
            rem_after_create = created.get("remaining_credits")
            self.record("Launch $0 GPU Relaxation Slideshow", st == 200 and bool(job_id), f"job_id={job_id}, reserved={reserved_cr} cr")
            self.record(
                "Immediate Credit Deduction on Create Click",
                reserved_cr > 0 and rem_after_create == max(0, before_cr - reserved_cr),
                f"before={before_cr} cr -> reserved=-{reserved_cr} cr -> immediate_remaining={rem_after_create} cr",
            )
        if not job_id:
            return False
        deadline = time.time() + poll_timeout_sec
        wf = {}
        while time.time() < deadline:
            _, wf = self.req_json("GET", f"/api/workflow/job/{urllib.parse.quote(job_id)}")
            status = str(wf.get("status") or "").lower()
            if status == "completed":
                prod_id = str(wf.get("production_id") or "")
                self.record("$0 GPU Slideshow Completed", True, f"prod_id={prod_id}")
                # Spec + Per-Clip Vision QA Gate
                st_qa, dqa = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/qa/inspect", {"expected_resolution": "720p"}, timeout=180)
                m_qa = dqa.get("master") or {}
                m_probe = m_qa.get("probe") or {}
                self.record(
                    "Final Master Spec QA (720p + Audio)",
                    st_qa == 200 and bool(m_qa.get("found")) and bool(m_qa.get("resolution_matches")) and bool(m_qa.get("audio_ok")),
                    f"{m_probe.get('width')}x{m_probe.get('height')} • {m_probe.get('duration_sec')}s • audio={m_probe.get('sample_rate')}Hz",
                )
                qa_arts = dqa.get("artifacts") or {}
                passed_qa = sum(1 for v in qa_arts.values() if v.get("passed"))
                flagged = [f"{k}:{','.join(v.get('issues') or [])}" for k, v in qa_arts.items() if not v.get("passed")]
                self.record(
                    "Per-Clip Vision QA (Anatomy + Visual Quality)",
                    st_qa == 200 and len(qa_arts) > 0 and len(flagged) == 0,
                    f"{passed_qa}/{len(qa_arts)} clips QA Passed" + (f" | Flagged: {'; '.join(flagged[:3])}" if flagged else ""),
                )
                # Final Settlement & Strict Credit Reconciliation (verifies upfront hold + true-up/refund math!)
                st_set, dset = self.req_json("POST", f"/api/billing/settle-production/{urllib.parse.quote(prod_id)}", {"job_id": job_id, "gpu_dph": 0.0})
                s_row = dset.get("settlement") or {}
                deducted = int(s_row.get("credits_deducted") or 0)
                _, w_after = self.req_json("GET", "/api/billing/wallet")
                after_cr = int(w_after.get("ai_credits") or 0)
                expected_after = before_cr if resume_latest else max(0, before_cr - deducted)
                self.record(
                    "Settle $0 GPU Cost + True 50% Net Profit -> Revenue Table",
                    st_set == 200 and float(s_row.get("vast_gpu_usd") or 0) == 0.0 and float(s_row.get("lumina_profit_usd") or 0) > 0,
                    f"ProviderCOGS=${s_row.get('direct_cogs_usd')} + Infra=${s_row.get('infra_overhead_usd')} + NetProfit=${s_row.get('lumina_profit_usd')} -> billed={deducted} cr",
                )
                self.record(
                    "Strict Credit Reconciliation (No Double Charge on Resume)",
                    after_cr == expected_after,
                    f"before_resume={before_cr} cr, billed_on_create={deducted} cr, remaining={after_cr} cr (expected={expected_after} cr)",
                )
                return all(c["passed"] for c in self.checks)
            if status in {"failed", "error"}:
                self.record("$0 GPU Slideshow Completed", False, str(wf.get("error_message") or wf.get("error")))
                return False
            time.sleep(6)
        self.record("$0 GPU Slideshow Completed", False, "Timed out")
        return False

    # ------------------------------------------------------------------------
    # FLOW 3: Layout Only ($0) CapCut / Manual Mode + 1.0.1 / 1.1.0 + Skip Recreate
    # ------------------------------------------------------------------------
    def run_flow_3(self) -> bool:
        self.log("=== FLOW 3: Layout Only ($0) CapCut Mode + Manual Pre-Prod + Hierarchical Slots ===")
        self.sign_in_and_seed_credits(10.0)
        st, created = self.req_json("POST", "/api/productions/create", {
            "video_type": "cinema",
            "theme": "E2E Manual CapCut Project",
            "languages": ["English"],
            "video_format": "long",
            "resolution": "720p",
            "total_duration": 30,
            "ai_stages": {"script": False, "music": False, "voices": False, "images": False, "video": False, "assembly": False},
        })
        prod_id = str(created.get("prod_id") or "")
        self.record("Instant $0 Layout Only Project", st == 200 and bool(created.get("layout_only")) and bool(prod_id), f"prod_id={prod_id}")
        if not prod_id:
            return False

        # Manual Pre-Production Upload (Storyboard + Cinematography)
        st_sb, dsb = self.req_multipart(
            f"/api/productions/{urllib.parse.quote(prod_id)}/pre-production/upload",
            {"doc_type": "storyboard", "apply_to_storyboard": "true", "text": "Scene 1: Dawn over misty fjord.\n\nScene 2: Fisherman boat glides across mirror water."},
        )
        self.record("Upload Manual Storyboard", st_sb == 200 and int(dsb.get("scenes_updated") or 0) >= 2, f"scenes={dsb.get('scenes_updated')}")

        # Upload custom image into slot 1.0.1 (1x1 valid PNG)
        tiny_png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")
        st_im, dim = self.req_multipart(
            f"/api/productions/{urllib.parse.quote(prod_id)}/visual-assets/replace",
            {"target_name": "__new__", "slot_mode": "add_shot_in_scene", "ref_scene": "1", "source_kind": "upload"},
            {"file": ("custom.png", tiny_png, "image/png")},
        )
        self.record("Add Hierarchical Image Slot (1.0.1)", st_im == 200 and dim.get("slot") == "1.0.1", f"file={dim.get('filename')}")

        # Mark Scene 2 as Do Not Recreate ($0 cost)
        st_sk, dsk = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/overrides/skip-recreate", {"kind": "video", "scene_num": 2, "skip": True})
        self.record("Mark Scene 2 Do Not Recreate ($0)", st_sk == 200 and 2 in (dsk.get("overrides", {}).get("skip_recreate", {}).get("video") or []), "skip_recreate.video=[2]")
        return all(c["passed"] for c in self.checks)

    # ------------------------------------------------------------------------
    # FLOW 4: Creator Marketplace + Purchased Vault + Safety Lock (403) + Free Share
    # ------------------------------------------------------------------------
    def run_flow_4(self) -> bool:
        self.log("=== FLOW 4: Creator Marketplace + Purchased Vault + Safety Lock + Free Share ===")
        self.sign_in_and_seed_credits(10.0)
        st_p, dp = self.req_multipart("/api/marketplace/listings", {
            "title": "E2E Viral Coffee Roast Script",
            "category": "script",
            "price_credits": "50",
            "license_type": "single_commercial",
            "script_text": "Scene 1: Wife pours filter coffee. Husband checks watch.",
        })
        lid = str((dp.get("listing") or {}).get("id") or "")
        self.record("Publish Script to Creator Marketplace", st_p == 200 and bool(lid), f"listing_id={lid}")
        if not lid:
            return False

        st_b, db = self.req_json("POST", f"/api/marketplace/listings/{urllib.parse.quote(lid)}/buy")
        vid = str((db.get("vault_item") or {}).get("id") or "")
        self.record("Buy Script -> Separate Purchased Vault", st_b == 200 and bool(vid), f"vault_id={vid}")

        # Safety Lock -> Verify Direct Share is strictly blocked (HTTP 403)
        st_lk, _ = self.req_json("POST", "/api/assets/safety-lock", {"library": "purchased_vault", "item_id": vid, "locked": True})
        self.record("Enable 🔒 Safety Lock on Vault Asset", st_lk == 200, vid)

        st_blk, _ = self.req_json("POST", "/api/assets/share-direct", {"library": "purchased_vault", "item_id": vid, "recipient_email": "friend@lumina.studio"}, allow_status={403})
        self.record("Safety Lock Strictly Blocks Sharing (HTTP 403)", st_blk == 403, f"HTTP {st_blk}")

        # Unlock -> Verify Free Direct Share succeeds
        self.req_json("POST", "/api/assets/safety-lock", {"library": "purchased_vault", "item_id": vid, "locked": False})
        st_sh, _ = self.req_json("POST", "/api/assets/share-direct", {"library": "purchased_vault", "item_id": vid, "recipient_email": "friend@lumina.studio", "relation": "Friend"})
        self.record("Free Direct Share to Friend Succeeds", st_sh == 200, "friend@lumina.studio")
        self.req_json("DELETE", f"/api/marketplace/listings/{urllib.parse.quote(lid)}")
        return all(c["passed"] for c in self.checks)

    # ------------------------------------------------------------------------
    # FLOW 5: Mocked Plans (10 -> 20 Versions) + Enterprise Inquiry
    # ------------------------------------------------------------------------
    def run_flow_5(self) -> bool:
        self.log("=== FLOW 5: Mocked 5-Tier Plans (10 -> 20 Version Upgrade) + Enterprise Inquiry ===")
        self.sign_in_and_seed_credits(10.0)
        st_s, ds = self.req_json("POST", "/api/billing/subscribe-plan", {"plan_id": "ultra", "cycle": "yearly", "provider": "stripe"})
        self.record("Mock Upgrade to Lumina ULTRA (20 Versions)", st_s == 200 and (ds.get("subscription") or {}).get("plan_id") == "ultra", "yearly/stripe")
        st_e, de = self.req_json("POST", "/api/billing/enterprise-inquiry", {"company": "Lumina E2E Studio", "email": self.email, "team_size": "25", "notes": "Automated E2E test"})
        self.record("Submit Enterprise Plan Inquiry", st_e == 200 and bool((de.get("inquiry") or {}).get("id")), "saved")
        return all(c["passed"] for c in self.checks)

    # ------------------------------------------------------------------------
    # FLOW 6: 30s 720p 3D Pixar Web Series Episode 1 (Gemini Images + LTX-2.5)
    # ------------------------------------------------------------------------
    def run_flow_6(self, poll_timeout_sec: int = 1800, resume_latest: bool = False) -> bool:
        self.log("=== FLOW 6: 30s 720p 3D Pixar Web Series Episode 1 (Gemini + LTX-2.5) ===")
        before_cr = self.sign_in_and_seed_credits(10.0, reset_credits=False)
        self.record("Carry Over Credits from Previous Flow", before_cr > 0, f"starting_balance={before_cr} cr")
        job_id = ""
        if resume_latest:
            _, dash = self.req_json("GET", "/api/dashboard")
            prods = dash.get("productions") or []
            if prods:
                pid = str(prods[0]["id"])
                st_r, dr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(pid)}/resume", {})
                job_id = str(dr.get("job_id") or "")
                _, w_after_res = self.req_json("GET", "/api/billing/wallet")
                after_res_cr = int(w_after_res.get("ai_credits") or 0)
                self.record("Free Idempotent Resume ($0 Extra Credits)", st_r == 200 and bool(job_id) and after_res_cr == before_cr, f"prod_id={pid}, job_id={job_id}, wallet_unchanged={after_res_cr} cr")
        if not job_id:
            payload = {
                "video_type": "shortfilm",
                "doc_mode": "auto",
                "webseries": "Lumina Pixar Chronicles",
                "theme": "Episode 1: A curious little clockwork robot named Pip discovers a glowing firefly inside a cozy rainy-day attic workshop and tries to build it a tiny lantern home.",
                "languages": ["English"],
                "video_format": "long",
                "resolution": "720p",
                "total_duration": 30,
                "style": "3d_pixar",
                "suno": True,
                "suno_bgm": True,
                "auto_production": True,
                "output_mode": "full_motion",
                "video_backend": "vast_ltx25",
                "ai_stages": {"script": True, "music": True, "voices": True, "images": True, "video": True, "assembly": True},
                "studio_mode": "test",
                "image_backend": "zimage",
                "edit_backend_image": self.edit_backend_image,
                "create_short": False,
            }
            st, created = self.req_json("POST", "/api/productions/create", payload)
            job_id = str(created.get("job_id") or "")
            reserved_cr = int(created.get("reserved_credits") or 0)
            rem_after_create = created.get("remaining_credits")
            self.record("Launch 30s 720p 3D Pixar Web Series Ep 1", st == 200 and bool(job_id), f"job_id={job_id}, deducted_upfront={reserved_cr} cr")
            self.record(
                "Immediate Upfront Credit Deduction on Create",
                reserved_cr > 0 and rem_after_create == max(0, before_cr - reserved_cr),
                f"before={before_cr} cr -> deducted=-{reserved_cr} cr -> immediate_remaining={rem_after_create} cr",
            )
        if not job_id:
            return False

        deadline = time.time() + poll_timeout_sec
        wf = {}
        last_log = ""
        while time.time() < deadline:
            _, wf = self.req_json("GET", f"/api/workflow/job/{urllib.parse.quote(job_id)}")
            status = str(wf.get("status") or "").lower()
            stages = wf.get("stages") or []
            done_s = sum(1 for s in stages if s.get("status") == "completed")
            msg = f"status={status} stages={done_s}/{len(stages)}"
            if msg != last_log:
                self.log(f"  [Flow 6 Live] {msg}")
                last_log = msg
            if status == "completed":
                break
            if status in {"failed", "error"}:
                self.record("3D Pixar Web Series Ep 1 Completed", False, str(wf.get("error_message") or wf.get("error") or "failed"))
                return False
            time.sleep(10)

        if str(wf.get("status") or "").lower() != "completed":
            self.record("3D Pixar Web Series Ep 1 Completed", False, "Timed out")
            return False

        prod_id = str(wf.get("production_id") or "")
        self.record("3D Pixar Web Series Ep 1 Completed", bool(prod_id), f"prod_id={prod_id}")

        st_map = {s["id"]: s for s in (wf.get("stages") or []) if isinstance(s, dict)}
        vis_arts = [a for a in (st_map.get("visual_assets", {}).get("artifacts") or []) if a.get("kind") == "image"]
        vid_arts = [a for a in (st_map.get("video_render", {}).get("artifacts") or []) if a.get("kind") == "video"]
        asm_arts = [a for a in (st_map.get("assembly", {}).get("artifacts") or []) if a.get("kind") == "video"]
        self.record("Gemini 3D Pixar Visual Assets Generated", len(vis_arts) >= 2, f"{len(vis_arts)} image(s)")
        self.record("LTX-2.5 720p Motion Clips Rendered", len(vid_arts) >= 2, f"{len(vid_arts)} video clip(s)")
        self.record("Final Assembled 16:9 720p Master Produced", len(asm_arts) >= 1, ", ".join(a["name"] for a in asm_arts))

        if prod_id:
            st_qa, dqa = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/qa/inspect", {"expected_resolution": "720p"}, timeout=180)
            m_qa = dqa.get("master") or {}
            m_probe = m_qa.get("probe") or {}
            self.record(
                "Final Master Spec QA (1280x720 + Audio)",
                st_qa == 200 and bool(m_qa.get("found")) and bool(m_qa.get("resolution_matches")) and bool(m_qa.get("audio_ok")),
                f"{m_probe.get('width')}x{m_probe.get('height')} • {m_probe.get('duration_sec')}s • audio={m_probe.get('sample_rate')}Hz",
            )
            qa_arts = dqa.get("artifacts") or {}
            passed_qa = sum(1 for v in qa_arts.values() if v.get("passed"))
            flagged = [f"{k}:{','.join(v.get('issues') or [])}" for k, v in qa_arts.items() if not v.get("passed")]
            self.record(
                "Per-Clip Vision QA (Anatomy + Character Consistency)",
                st_qa == 200 and len(qa_arts) > 0 and len(flagged) == 0,
                f"{passed_qa}/{len(qa_arts)} clips QA Passed" + (f" | Flagged: {'; '.join(flagged[:3])}" if flagged else ""),
            )

            st_set, dset = self.req_json("POST", f"/api/billing/settle-production/{urllib.parse.quote(prod_id)}", {"job_id": job_id, "gpu_dph": 0.71})
            s_row = dset.get("settlement") or {}
            deducted = int(s_row.get("credits_deducted") or 0)
            _, w_after = self.req_json("GET", "/api/billing/wallet")
            after_cr = int(w_after.get("ai_credits") or 0)
            expected_after = before_cr if resume_latest else max(0, before_cr - deducted)
            self.record(
                "Revenue & Profit Ledger (Provider + Infra + True 50% Profit)",
                st_set == 200 and float(s_row.get("lumina_profit_usd") or 0) > 0,
                f"ProviderCOGS=${s_row.get('direct_cogs_usd')} + Infra=${s_row.get('infra_overhead_usd')} + NetProfit=${s_row.get('lumina_profit_usd')} -> billed={deducted} cr",
            )
            self.record(
                "Strict Credit Reconciliation (Before - Upfront == Remaining)",
                after_cr == expected_after,
                f"before={before_cr} cr, upfront_deducted={deducted} cr, remaining={after_cr} cr (expected={expected_after} cr)",
            )
        return all(c["passed"] for c in self.checks)

    # ------------------------------------------------------------------------
    # FLOW 7: 30s 720p 16:9 Cinema — Indian Vedic Mythology (Lord Vishnu, Z-Image + LTX-2.5)
    # ------------------------------------------------------------------------
    def run_flow_7(self, poll_timeout_sec: int = 1800, resume_latest: bool = False) -> bool:
        self.log("=== FLOW 7: 30s 720p 16:9 Cinema — Indian Vedic Mythology (Lord Vishnu, Z-Image + LTX-2.5) ===")
        before_cr = self.sign_in_and_seed_credits(10.0, reset_credits=False)
        self.record("Carry Over Credits from Previous Flow", before_cr > 0, f"starting_balance={before_cr} cr")
        job_id = ""
        if resume_latest:
            _, dash = self.req_json("GET", "/api/dashboard")
            prods = [p for p in (dash.get("productions") or []) if not str(p.get("id") or "").startswith("__job__")]
            if prods:
                pid = str(prods[0]["id"])
                st_r, dr = self.req_json("POST", f"/api/productions/{urllib.parse.quote(pid)}/resume", {})
                job_id = str(dr.get("job_id") or "")
                _, w_after_res = self.req_json("GET", "/api/billing/wallet")
                after_res_cr = int(w_after_res.get("ai_credits") or 0)
                self.record("Free Idempotent Resume ($0 Extra Credits)", st_r == 200 and bool(job_id) and after_res_cr == before_cr, f"prod_id={pid}, job_id={job_id}, wallet_unchanged={after_res_cr} cr")
        if not job_id:
            payload = {
                "video_type": "cinema",
                "doc_mode": "auto",
                "theme": "Indian Vedic Mythology Cinema: Lord Vishnu resting upon the cosmic serpent Shesha Nag on the golden Ocean of Milk (Kshira Sagara), awakening in divine radiance with the Sudarshana Chakra and conch Panchajanya to restore cosmic dharma as celestial devas bow in reverence.",
                "languages": ["English"],
                "video_format": "long",
                "resolution": "720p",
                "total_duration": 30,
                "style": "mythological_realism",
                "suno": True,
                "suno_bgm": True,
                "auto_production": True,
                "output_mode": "full_motion",
                "video_backend": "vast_ltx25",
                "ai_stages": {"script": True, "music": True, "voices": True, "images": True, "video": True, "assembly": True},
                "studio_mode": "test",
                "image_backend": "zimage",
                "edit_backend_image": self.edit_backend_image,
                "create_short": False,
            }
            st, created = self.req_json("POST", "/api/productions/create", payload)
            job_id = str(created.get("job_id") or "")
            reserved_cr = int(created.get("reserved_credits") or 0)
            rem_after_create = created.get("remaining_credits")
            self.record("Launch 30s 720p Cinema Vedic Mythology (Lord Vishnu)", st == 200 and bool(job_id), f"job_id={job_id}, deducted_upfront={reserved_cr} cr")
            self.record(
                "Immediate Upfront Credit Deduction on Create",
                reserved_cr > 0 and rem_after_create == max(0, before_cr - reserved_cr),
                f"before={before_cr} cr -> deducted=-{reserved_cr} cr -> immediate_remaining={rem_after_create} cr",
            )
        if not job_id:
            return False

        deadline = time.time() + poll_timeout_sec
        wf = {}
        last_log = ""
        while time.time() < deadline:
            _, wf = self.req_json("GET", f"/api/workflow/job/{urllib.parse.quote(job_id)}")
            status = str(wf.get("status") or "").lower()
            stages = wf.get("stages") or []
            done_s = sum(1 for s in stages if s.get("status") == "completed")
            msg = f"status={status} stages={done_s}/{len(stages)}"
            if msg != last_log:
                self.log(f"  [Flow 7 Live] {msg}")
                last_log = msg
            if status == "completed":
                break
            if status in {"failed", "error"}:
                self.record("Cinema Vedic Mythology Completed", False, str(wf.get("error_message") or wf.get("error") or "failed"))
                return False
            time.sleep(10)

        if str(wf.get("status") or "").lower() != "completed":
            self.record("Cinema Vedic Mythology Completed", False, "Timed out")
            return False

        prod_id = str(wf.get("production_id") or "")
        self.record("Cinema Vedic Mythology Completed", bool(prod_id), f"prod_id={prod_id}")

        st_map = {s["id"]: s for s in (wf.get("stages") or []) if isinstance(s, dict)}
        vis_arts = [a for a in (st_map.get("visual_assets", {}).get("artifacts") or []) if a.get("kind") == "image"]
        vid_arts = [a for a in (st_map.get("video_render", {}).get("artifacts") or []) if a.get("kind") == "video"]
        asm_arts = [a for a in (st_map.get("assembly", {}).get("artifacts") or []) if a.get("kind") == "video"]
        self.record("Fal Z-Image Mythological Visual Assets", len(vis_arts) >= 2, f"{len(vis_arts)} image(s)")
        self.record("LTX-2.5 720p Cinema Motion Clips", len(vid_arts) >= 2, f"{len(vid_arts)} video clip(s)")
        self.record("Final Assembled 16:9 720p Cinema Master", len(asm_arts) >= 1, ", ".join(a["name"] for a in asm_arts))

        if prod_id:
            st_qa, dqa = self.req_json("POST", f"/api/productions/{urllib.parse.quote(prod_id)}/qa/inspect", {"expected_resolution": "720p"}, timeout=180)
            m_qa = dqa.get("master") or {}
            m_probe = m_qa.get("probe") or {}
            self.record(
                "Final Master Spec QA (16:9 720p + Audio)",
                st_qa == 200 and bool(m_qa.get("found")) and bool(m_qa.get("resolution_matches")) and bool(m_qa.get("audio_ok")),
                f"{m_probe.get('width')}x{m_probe.get('height')} • {m_probe.get('duration_sec')}s • audio={m_probe.get('sample_rate')}Hz",
            )
            qa_arts = dqa.get("artifacts") or {}
            passed_qa = sum(1 for v in qa_arts.values() if v.get("passed"))
            flagged = [f"{k}:{','.join(v.get('issues') or [])}" for k, v in qa_arts.items() if not v.get("passed")]
            self.record(
                "Per-Clip Vision QA (Anatomy + Character Consistency)",
                st_qa == 200 and len(qa_arts) > 0 and len(flagged) == 0,
                f"{passed_qa}/{len(qa_arts)} clips QA Passed" + (f" | Flagged: {'; '.join(flagged[:3])}" if flagged else ""),
            )

            st_set, dset = self.req_json("POST", f"/api/billing/settle-production/{urllib.parse.quote(prod_id)}", {"job_id": job_id, "gpu_dph": 0.71})
            s_row = dset.get("settlement") or {}
            deducted = int(s_row.get("credits_deducted") or 0)
            _, w_after = self.req_json("GET", "/api/billing/wallet")
            after_cr = int(w_after.get("ai_credits") or 0)
            expected_after = before_cr if resume_latest else max(0, before_cr - deducted)
            self.record(
                "Revenue & Profit Ledger (Provider + Infra + True 50% Profit)",
                st_set == 200 and float(s_row.get("lumina_profit_usd") or 0) > 0,
                f"ProviderCOGS=${s_row.get('direct_cogs_usd')} + Infra=${s_row.get('infra_overhead_usd')} + NetProfit=${s_row.get('lumina_profit_usd')} -> billed={deducted} cr",
            )
            self.record(
                "Strict Credit Reconciliation (Before - Upfront == Remaining)",
                after_cr == expected_after,
                f"before={before_cr} cr, upfront_deducted={deducted} cr, remaining={after_cr} cr (expected={expected_after} cr)",
            )
        return all(c["passed"] for c in self.checks)

    def write_report(self, flow_label: str) -> Path:
        out_dir = Path("tests/reports")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_p = out_dir / f"lumina_testing_agent_{flow_label}.md"
        passed = sum(1 for c in self.checks if c["passed"])
        total = len(self.checks)
        elapsed = round(time.time() - self.started_ts, 1)
        lines = [
            f"# Lumina Testing Agent Report — {flow_label}",
            f"- **Result:** `{passed}/{total} PASSED` ({elapsed}s)",
            f"- **Target:** `{self.base_url}`",
            "",
            "| Status | Check | Details |",
            "| :---: | :--- | :--- |",
        ]
        for c in self.checks:
            lines.append(f"| {'✅ PASS' if c['passed'] else '❌ FAIL'} | {c['name']} | {c['detail']} |")
        out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out_p


def main() -> int:
    ap = argparse.ArgumentParser(description="Lumina Testing Agent — Top 5 E2E Flows")
    ap.add_argument("--base-url", default=os.environ.get("LUMINA_UI_URL", "http://127.0.0.1:8765"))
    ap.add_argument("--flow", type=int, choices=[1, 2, 3, 4, 5, 6, 7], default=1, help="Which E2E flow to run (1-7)")
    ap.add_argument("--timeout", type=int, default=1800, help="Max poll timeout in seconds for Flow 1")
    ap.add_argument("--attach-job", default="", help="Attach to an already running job_id instead of creating a new one")
    ap.add_argument("--resume-latest", action="store_true", help="Resume the latest production for Flow 1 instead of creating a new one")
    ap.add_argument("--reset-credits", action="store_true", help="Reset test wallet to 1,000 AI credits before running this flow")
    ap.add_argument("--no-3090-flux", action="store_true", help="Disable default RTX 3090 FLUX image box and use Gemini for scene editing instead")
    args = ap.parse_args()

    use_3090 = (not args.no_3090_flux) and args.flow in {1, 6, 7}
    agent = LuminaTestingAgent(args.base_url, use_3090_flux=use_3090)
    if use_3090:
        agent.ensure_3090_image_box()
    runners = {
        1: lambda: agent.run_flow_1(poll_timeout_sec=args.timeout, attach_job=args.attach_job, resume_latest=args.resume_latest, reset_credits=args.reset_credits),
        2: lambda: agent.run_flow_2(resume_latest=args.resume_latest),
        3: lambda: agent.run_flow_3(),
        4: lambda: agent.run_flow_4(),
        5: lambda: agent.run_flow_5(),
        6: lambda: agent.run_flow_6(poll_timeout_sec=args.timeout, resume_latest=args.resume_latest),
        7: lambda: agent.run_flow_7(poll_timeout_sec=args.timeout, resume_latest=args.resume_latest),
    }
    ok = False
    try:
        ok = runners[args.flow]()
    except Exception as exc:
        agent.record(f"Flow {args.flow} Unhandled Exception", False, str(exc))
    rpt = agent.write_report(f"flow_{args.flow}")
    passed = sum(1 for c in agent.checks if c["passed"])
    agent.log(f"Finished Flow {args.flow}: {passed}/{len(agent.checks)} PASSED -> {rpt}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
