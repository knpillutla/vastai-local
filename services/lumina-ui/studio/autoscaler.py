#!/usr/bin/env python3
"""Lumina Studio GPU FinOps Autoscaler.

Intelligently provisions and destroys ephemeral Vast.ai RTX 5090 workers based on:
  - Pending local image artifacts (FLUX / Z-Image / Qwen) across all active/queued jobs
  - Pending local video shots (LTX-2.5 / Wan) across all active/queued jobs
  - Contention on the Video GPU (never evicts warm LTX-2.5 VRAM when an Image worker can burst)
  - Hard hourly spend cap (`[autoscaler].max_hourly_spend_usd`)
  - Configurable grace cooldown (`[autoscaler].idle_destroy_minutes`, default 5m) with UI Cancel/Hold override

All settings are read live from `config.toml` so changes take effect immediately without restart.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

LOCAL_IMAGE_BACKENDS = {"flux", "zimage", "qwen"}


class GpuAutoscaler:
    def __init__(
        self,
        *,
        repo_root: Path,
        config_path: Path,
        story_worker_url: str,
        load_config_fn,
    ) -> None:
        self.repo_root = repo_root
        self.config_path = config_path
        self.story_worker_url = (story_worker_url or "").rstrip("/")
        self._load_config = load_config_fn

        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

        self._paused = False
        self._hold_until: dict[str, float] = {"image": 0.0, "video": 0.0}
        self._idle_since: dict[str, float | None] = {"image": None, "video": None}
        self._spawning: dict[str, bool] = {"image": False, "video": False}
        self._events: list[dict[str, Any]] = []
        self._last_snapshot: dict[str, Any] = {}
        self._last_spend_ts: float = time.time()
        self._ledger_path: Path = self.repo_root / ".lumina_gpu_spend_ledger.json"
        self._spend_ledger: list[tuple[float, float]] = self._load_spend_ledger()

    def _load_spend_ledger(self) -> list[tuple[float, float]]:
        try:
            if self._ledger_path.exists():
                raw = json.loads(self._ledger_path.read_text(encoding="utf-8"))
                cutoff = time.time() - 14400.0
                return [(float(x[0]), float(x[1])) for x in raw if isinstance(x, list) and len(x) == 2 and float(x[0]) >= cutoff]
        except Exception:
            pass
        return []

    def _record_spend_sample(self, hourly_spend: float, now: float) -> float:
        """Accumulate real rolling 4-hour GPU spend ($/hr * elapsed_hours) and return total USD in last 4h."""
        dt = max(0.0, min(120.0, now - self._last_spend_ts))
        self._last_spend_ts = now
        if hourly_spend > 0 and dt > 0:
            self._spend_ledger.append((now, hourly_spend * (dt / 3600.0)))
        cutoff = now - 14400.0
        self._spend_ledger = [(t, c) for (t, c) in self._spend_ledger if t >= cutoff]
        try:
            self._ledger_path.write_text(json.dumps([[round(t, 1), round(c, 6)] for t, c in self._spend_ledger]), encoding="utf-8")
        except Exception:
            pass
        return round(sum(c for _, c in self._spend_ledger), 3)

    def _log(self, msg: str, level: str = "info") -> None:
        entry = {"ts": time.time(), "level": level, "msg": msg}
        with self._lock:
            self._events.append(entry)
            if len(self._events) > 40:
                self._events = self._events[-40:]
        print(f"[autoscaler] {msg}", flush=True)

    def _get_settings(self) -> dict[str, Any]:
        cfg = {}
        try:
            cfg = self._load_config() or {}
        except Exception:
            cfg = {}
        raw = cfg.get("autoscaler") if isinstance(cfg.get("autoscaler"), dict) else {}
        return {
            "enabled": bool(raw.get("enabled", True)),
            "max_image_workers": max(0, int(raw.get("max_image_workers", 1))),
            "max_video_workers": max(0, int(raw.get("max_video_workers", 4))),
            "min_local_images_to_spawn": max(1, int(raw.get("min_local_images_to_spawn", 8))),
            "idle_destroy_minutes": max(1, int(raw.get("idle_destroy_minutes", 5))),
            "max_hourly_spend_usd": max(0.5, float(raw.get("max_hourly_spend_usd", 2.00))),
            "max_4h_spend_usd": max(0.5, float(raw.get("max_4h_spend_usd", 5.00))),
            "state_file": str((cfg.get("state") or {}).get("state_file") or ".vast_instance_state.json"),
        }

    def _read_state_workers(self, state_file: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (image_workers, video_workers) from `.vast_instance_state.json`."""
        p = Path(state_file)
        if not p.is_absolute():
            p = self.repo_root / p
        if not p.exists():
            return [], []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return [], []
        insts: list[dict[str, Any]] = []
        if isinstance(data, list):
            insts = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            if isinstance(data.get("instances"), list):
                insts = [x for x in data["instances"] if isinstance(x, dict)]
            elif data.get("instance_id"):
                insts = [data]
        img_w: list[dict[str, Any]] = []
        vid_w: list[dict[str, Any]] = []
        for x in insts:
            iid = x.get("id") or x.get("instance_id")
            if not iid:
                continue
            env = str(x.get("env") or x.get("role") or "").lower()
            lbl = str(x.get("label") or "").lower()
            if env == "dev" or "dev-" in lbl:
                continue
            x = dict(x)
            x["instance_id"] = int(iid)
            if env == "image" or "image-" in lbl:
                img_w.append(x)
            elif env in ("prod", "video", "") or "prod-" in lbl:
                vid_w.append(x)
        return img_w, vid_w

    def _inspect_pending_work(self) -> dict[str, Any]:
        """Count pending local images & video shots across all active/queued jobs in lumina-story-worker."""
        pending_local_images = 0
        pending_video_shots = 0
        running_jobs = 0
        video_gpu_busy = False
        if not self.story_worker_url:
            return {
                "running_jobs": 0,
                "pending_local_images": 0,
                "pending_video_shots": 0,
                "video_gpu_busy": False,
            }
        try:
            with urllib.request.urlopen(f"{self.story_worker_url}/jobs", timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            jobs = data.get("jobs") if isinstance(data, dict) else []
        except Exception:
            jobs = []

        for j in jobs or []:
            if str(j.get("status") or "").lower() not in ("running", "queued"):
                continue
            running_jobs += 1
            story_dir = Path(str(j.get("story_dir") or ""))
            if not story_dir.exists():
                continue
            rs: dict[str, Any] = {}
            rs_p = story_dir / "run_settings.json"
            if rs_p.exists():
                try:
                    rs = json.loads(rs_p.read_text(encoding="utf-8"))
                except Exception:
                    rs = {}
            sb: dict[str, Any] = {}
            sb_p = story_dir / "storyboard.json"
            if sb_p.exists():
                try:
                    sb = json.loads(sb_p.read_text(encoding="utf-8"))
                except Exception:
                    sb = {}

            scenes = sb.get("scenes") if isinstance(sb.get("scenes"), list) else []
            vtype = str(rs.get("video_type") or sb.get("video_type") or "documentary").lower()
            is_doc = vtype in ("documentary", "tour")
            img_b = str(rs.get("image_backend") or ("fal_zimage" if str(rs.get("studio_mode") or "").lower() == "test" else "gemini")).lower()
            edit_b = str(rs.get("edit_backend") or img_b).lower()
            uses_local_img = (img_b in LOCAL_IMAGE_BACKENDS) or (not is_doc and edit_b in LOCAL_IMAGE_BACKENDS)

            # Count missing keyframes & shots
            expected_imgs = 0
            expected_shots = 0
            for sc in scenes:
                if not isinstance(sc, dict):
                    continue
                shs = sc.get("shots") if isinstance(sc.get("shots"), list) and sc.get("shots") else [sc]
                expected_imgs += len(shs)
                expected_shots += len(shs)
            if expected_imgs == 0:
                # Still in Pre-Production — estimate from duration
                dur = int(rs.get("total_duration") or 60)
                expected_imgs = max(4, dur // 6)
                expected_shots = expected_imgs

            done_imgs = len([p for p in story_dir.glob("scene_*keyframe.png") if p.stat().st_size > 0])
            done_shots = len([p for p in story_dir.glob("scene_*_shot_*.mp4") if p.stat().st_size > 0])
            if done_shots == 0:
                done_shots = len([p for p in story_dir.glob("scene_*.mp4") if "_shot_" not in p.name and p.stat().st_size > 0])

            rem_imgs = max(0, expected_imgs - done_imgs)
            rem_shots = max(0, expected_shots - done_shots)
            if uses_local_img:
                pending_local_images += rem_imgs
            pending_video_shots += rem_shots
            if (story_dir / ".pending_gpu_job.json").exists() or (rem_imgs == 0 and rem_shots > 0):
                video_gpu_busy = True

        return {
            "running_jobs": running_jobs,
            "pending_local_images": pending_local_images,
            "pending_video_shots": pending_video_shots,
            "video_gpu_busy": video_gpu_busy,
        }

    def _spawn_worker_async(self, role: str, target_workers: int) -> None:
        with self._lock:
            if self._spawning.get(role):
                return
            self._spawning[role] = True

        def _run() -> None:
            try:
                env_arg = "image" if role == "image" else "prod"
                script = self.repo_root / "scripts" / "orchestrate_prod.py"
                cmd = [
                    sys.executable,
                    str(script),
                    "--env", env_arg,
                    "--workers", str(max(1, target_workers)),
                    "--config", str(self.config_path),
                ]
                self._log(f"Auto-provisioning {target_workers}x RTX 5090 ({role} pool) via orchestrate_prod.py...")
                res = subprocess.run(cmd, cwd=str(self.repo_root), capture_output=True, text=True, check=False, timeout=900)
                if res.returncode == 0:
                    self._log(f"Successfully provisioned {role} pool ({target_workers} worker(s))!", "success")
                else:
                    tail = (res.stderr or res.stdout or "").strip().splitlines()[-3:]
                    self._log(f"Provisioning {role} pool exited rc={res.returncode}: {' | '.join(tail)}", "warn")
            except Exception as exc:
                self._log(f"Provisioning {role} pool failed: {exc}", "error")
            finally:
                with self._lock:
                    self._spawning[role] = False

        threading.Thread(target=_run, daemon=True).start()

    def _destroy_pool(self, role: str, workers: list[dict[str, Any]], state_file: str) -> None:
        if not workers:
            return
        ids = [int(w["instance_id"]) for w in workers if w.get("instance_id")]
        if not ids:
            return
        try:
            scripts_dir = str(self.repo_root / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            import vast_client as vc  # noqa: E402

            cfg = vc.load_config(self.config_path)
            api_key = vc.get_api_key(cfg)
            api_base = vc.get_api_base(cfg)
            destroyed: list[int] = []
            for iid in ids:
                try:
                    vc.destroy_instance(api_base, api_key, iid)
                    destroyed.append(iid)
                except Exception as exc:
                    self._log(f"Failed destroying {role} instance {iid}: {exc}", "warn")
            if destroyed:
                st_path = Path(state_file)
                if not st_path.is_absolute():
                    st_path = self.repo_root / st_path
                try:
                    vc.remove_instances_from_state(st_path, destroyed)
                except Exception:
                    pass
                self._log(f"Auto-destroyed idle {role} GPU worker(s) {destroyed} -> $0.00/hr!", "success")
        except Exception as exc:
            self._log(f"Error auto-destroying {role} pool: {exc}", "error")

    def tick(self) -> dict[str, Any]:
        s = self._get_settings()
        img_w, vid_w = self._read_state_workers(s["state_file"])
        work = self._inspect_pending_work()
        now = time.time()
        idle_limit_sec = s["idle_destroy_minutes"] * 60

        # Estimate current hourly spend (~$0.75/hr per RTX 5090 fallback if dph_total not saved)
        hourly_spend = round(
            sum(float(w.get("dph_total") or 0.75) for w in (img_w + vid_w)),
            2,
        )
        spend_4h_usd = self._record_spend_sample(hourly_spend, now)
        budget_cap_hit = False

        # HARD FINOPS CIRCUIT BREAKERS (active whenever enabled, even during running jobs!)
        if s["enabled"] and not self._paused:
            # 1) Rolling 4-hour hard ceiling ($5.00 default): terminate video workers & block all new spawns
            if spend_4h_usd >= s["max_4h_spend_usd"]:
                budget_cap_hit = True
                if vid_w:
                    self._log(
                        f"4-hour spend cap reached (${spend_4h_usd:.2f} >= ${s['max_4h_spend_usd']:.2f}) — terminating {len(vid_w)} video worker(s)!",
                        "warn",
                    )
                    self._destroy_pool("video", vid_w, s["state_file"])
                    vid_w = []
                    hourly_spend = round(sum(float(w.get("dph_total") or 0.75) for w in img_w), 2)
            # 2) Hourly spend ceiling ($2.00/hr default): terminate excess video workers (most expensive first) until <= cap
            if hourly_spend > s["max_hourly_spend_usd"] and vid_w:
                vid_sorted = sorted(vid_w, key=lambda w: float(w.get("dph_total") or 0.75), reverse=True)
                to_kill: list[dict[str, Any]] = []
                sim_spend = hourly_spend
                for w in vid_sorted:
                    if sim_spend <= s["max_hourly_spend_usd"]:
                        break
                    to_kill.append(w)
                    sim_spend -= float(w.get("dph_total") or 0.75)
                if to_kill:
                    self._log(
                        f"Hourly spend (${hourly_spend:.2f}/hr > ${s['max_hourly_spend_usd']:.2f}/hr) — terminating {len(to_kill)} video worker(s)!",
                        "warn",
                    )
                    self._destroy_pool("video", to_kill, s["state_file"])
                    kill_ids = {int(w["instance_id"]) for w in to_kill}
                    vid_w = [w for w in vid_w if int(w["instance_id"]) not in kill_ids]
                    hourly_spend = round(sum(float(w.get("dph_total") or 0.75) for w in (img_w + vid_w)), 2)

        # Evaluate scale-up & idle auto-destroy only if enabled & not paused
        if s["enabled"] and not self._paused:
            # --- IMAGE POOL ---
            need_img = (
                not budget_cap_hit
                and s["max_image_workers"] > 0
                and (
                    work["pending_local_images"] >= s["min_local_images_to_spawn"]
                    or (work["pending_local_images"] >= 1 and work["video_gpu_busy"])
                )
            )
            if need_img:
                self._idle_since["image"] = None
                if len(img_w) < s["max_image_workers"] and (hourly_spend + 0.80) <= s["max_hourly_spend_usd"]:
                    self._spawn_worker_async("image", 1)
            elif img_w:
                if work["pending_local_images"] == 0 and now >= self._hold_until["image"]:
                    if self._idle_since["image"] is None:
                        self._idle_since["image"] = now
                    elif (now - self._idle_since["image"]) >= idle_limit_sec:
                        self._destroy_pool("image", img_w, s["state_file"])
                        self._idle_since["image"] = None
                        img_w = []
                else:
                    self._idle_since["image"] = None
            else:
                self._idle_since["image"] = None

            # --- VIDEO POOL ---
            need_vid = (not budget_cap_hit) and s["max_video_workers"] > 0 and work["pending_video_shots"] > 0
            if need_vid:
                self._idle_since["video"] = None
                if len(vid_w) == 0 and (hourly_spend + 0.80) <= s["max_hourly_spend_usd"]:
                    # Scale 1..max_video_workers based on pending shots (30 shots per worker)
                    desired = min(s["max_video_workers"], max(1, math.ceil(work["pending_video_shots"] / 30)))
                    while desired > 1 and (hourly_spend + desired * 0.80) > s["max_hourly_spend_usd"]:
                        desired -= 1
                    self._spawn_worker_async("video", desired)
            elif vid_w:
                if work["running_jobs"] == 0 and now >= self._hold_until["video"]:
                    if self._idle_since["video"] is None:
                        self._idle_since["video"] = now
                    elif (now - self._idle_since["video"]) >= idle_limit_sec:
                        self._destroy_pool("video", vid_w, s["state_file"])
                        self._idle_since["video"] = None
                        vid_w = []
                else:
                    self._idle_since["video"] = None
            else:
                self._idle_since["video"] = None

        def _countdown(role: str, has_workers: bool) -> int | None:
            if not s["enabled"] or self._paused or not has_workers:
                return None
            since = self._idle_since.get(role)
            if since is None:
                return None
            return max(0, int(round(idle_limit_sec - (now - since))))

        snap = {
            "enabled": s["enabled"],
            "paused": self._paused,
            "settings": s,
            "hourly_spend_usd": hourly_spend,
            "spend_4h_usd": round(spend_4h_usd, 2),
            "budget_cap_hit": budget_cap_hit,
            "pending_local_images": work["pending_local_images"],
            "pending_video_shots": work["pending_video_shots"],
            "running_jobs": work["running_jobs"],
            "image_pool": {
                "workers": len(img_w),
                "instance_ids": [w.get("instance_id") for w in img_w],
                "spawning": self._spawning["image"],
                "idle_destroy_in_sec": _countdown("image", bool(img_w)),
                "held_sec": max(0, int(round(self._hold_until["image"] - now))),
            },
            "video_pool": {
                "workers": len(vid_w),
                "instance_ids": [w.get("instance_id") for w in vid_w],
                "spawning": self._spawning["video"],
                "idle_destroy_in_sec": _countdown("video", bool(vid_w)),
                "held_sec": max(0, int(round(self._hold_until["video"] - now))),
            },
            "events": list(self._events[-12:])[::-1],
            "updated_at": now,
        }
        with self._lock:
            self._last_snapshot = snap
        return snap

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            if self._last_snapshot and (time.time() - float(self._last_snapshot.get("updated_at") or 0)) < 5.0:
                return dict(self._last_snapshot)
        return self.tick()

    def handle_action(self, action: str, role: str = "all", hold_minutes: int = 30) -> dict[str, Any]:
        act = (action or "").strip().lower()
        if act == "pause":
            self._paused = True
            self._idle_since = {"image": None, "video": None}
            self._log("Autoscaler paused by user.")
        elif act == "resume":
            self._paused = False
            self._log("Autoscaler resumed by user.")
        elif act == "cancel_destroy":
            until = time.time() + max(5, int(hold_minutes)) * 60
            targets = ("image", "video") if role == "all" else (role,)
            for r in targets:
                if r in self._hold_until:
                    self._hold_until[r] = until
                    self._idle_since[r] = None
            self._log(f"Auto-destroy cancelled for {role} pool (held for {hold_minutes}m).")
        elif act == "force_check":
            return self.tick()
        return self.tick()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()

        def _loop() -> None:
            time.sleep(5.0)
            while not self._stop_evt.is_set():
                try:
                    self.tick()
                except Exception:
                    pass
                self._stop_evt.wait(15.0)

        self._thread = threading.Thread(target=_loop, name="lumina-gpu-autoscaler", daemon=True)
        self._thread.start()
