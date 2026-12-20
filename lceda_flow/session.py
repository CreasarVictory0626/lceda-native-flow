"""Non-blocking headless lceda-pro CLI session manager and safe invoke wrapper."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


def find_lceda_bin(explicit: str | None = None) -> str:
    """Locate lceda-pro / easyeda-pro binary across Linux, macOS, and Windows."""
    if explicit and Path(explicit).exists():
        return explicit
    candidates = [
        shutil.which("lceda-pro"),
        shutil.which("easyeda-pro"),
        str(Path.home() / ".local/bin/lceda-pro"),
        "/mnt/linux113/lceda-pro/lceda-pro",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise FileNotFoundError("未找到 lceda-pro / easyeda-pro 客户端命令行，请确认已安装专业版 v4.1.70+")


def _run_json(cmd: list[str], timeout_s: float = 120.0) -> dict[str, Any]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError(f"CLI 无输出 (rc={proc.returncode}): {' '.join(cmd)} | stderr={proc.stderr.strip()}")
    # Parse last JSON object line in case client prints a notice line
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            return json.loads(line)
    raise RuntimeError(f"CLI 输出非 JSON: {out[:400]} | stderr={proc.stderr.strip()[:200]}")


class LcedaSession:
    """Manage a headless lceda-pro session safely (prevents stdout-pipe hang & stale sockets)."""

    def __init__(self, binary: str | None = None, ext_uuid: str = "eda") -> None:
        self.binary = find_lceda_bin(binary)
        self.ext_uuid = ext_uuid
        self.session_id: str | None = None

    def doctor(self) -> dict[str, Any]:
        return _run_json([self.binary, "doctor"], timeout_s=15.0)

    def version_header(self) -> str:
        proc = subprocess.run([self.binary, "--help"], capture_output=True, text=True, timeout=15.0)
        return (proc.stdout or "").splitlines()[0].strip() if proc.stdout else "unknown"

    def is_connected(self) -> bool:
        try:
            res = self.doctor()
            return bool(res.get("ok") and res.get("value", {}).get("connected"))
        except Exception:
            return False

    def _cleanup_stale_sockets(self) -> None:
        if os.name == "nt":
            return
        # Only remove stale sockets when no lceda-pro daemon is running
        chk = subprocess.run(["pgrep", "-f", "lceda-pro/lceda-pro"], capture_output=True, text=True)
        if chk.returncode != 0:
            for sock in Path("/tmp").glob("JLCEDAPro*.sock"):
                try:
                    sock.unlink()
                except OSError:
                    pass

    def open_headless(self, project_path: str | Path | None = None, boot_timeout_s: float = 35.0) -> str:
        """Start headless lceda-pro without pipe inheritance hang and return session id."""
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0")
        self._cleanup_stale_sockets()

        cmd = [self.binary, "open", "--headless", "true"]
        if project_path is not None:
            cmd.extend(["--path", str(Path(project_path).resolve())])

        # Write to a temp file + stdin=DEVNULL so the spawned --owner daemon never holds stdout pipe open.
        with tempfile.NamedTemporaryFile(prefix="lceda_boot_", suffix=".json", delete=False) as tf:
            boot_path = Path(tf.name)
        try:
            with boot_path.open("wb") as out_f:
                subprocess.Popen(
                    cmd,
                    stdout=out_f,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    env=env,
                )
            deadline = time.time() + boot_timeout_s
            data: dict[str, Any] | None = None
            while time.time() < deadline:
                txt = boot_path.read_text(encoding="utf-8", errors="ignore").strip()
                if txt and '"ok":' in txt:
                    for line in reversed(txt.splitlines()):
                        line = line.strip()
                        if line.startswith("{") and line.endswith("}"):
                            data = json.loads(line)
                            break
                    if data is not None:
                        break
                time.sleep(0.4)
            if data is None:
                raw = boot_path.read_text(encoding="utf-8", errors="ignore")
                raise TimeoutError(f"等待 lceda-pro 启动超时 ({boot_timeout_s}s): {raw[:400]}")
            if not data.get("ok"):
                raise RuntimeError(f"打开 lceda-pro 会话失败: {data}")
            val = data.get("value")
            if isinstance(val, dict):
                sid = val.get("sessionId") or val.get("session") or val.get("id")
            else:
                sid = val
            if sid is None:
                raise RuntimeError(f"未在返回值中找到 sessionId: {data}")
            self.session_id = str(sid)
            return self.session_id
        finally:
            try:
                boot_path.unlink()
            except OSError:
                pass

    def invoke(
        self,
        js_code: str,
        args: dict[str, Any] | None = None,
        timeout_ms: int = 120000,
    ) -> Any:
        """Execute JS source via --code-file (avoids OS argv length limits) and unwrap value."""
        if not self.session_id:
            raise RuntimeError("尚未建立 lceda-pro 会话，请先调用 open_headless()")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="lceda_inv_", suffix=".js", delete=False) as tf:
            tf.write(js_code)
            code_file = Path(tf.name)
        try:
            cmd = [
                self.binary,
                "invoke",
                "--session",
                self.session_id,
                "--code-file",
                str(code_file),
                "--timeout",
                str(timeout_ms),
            ]
            if self.ext_uuid:
                cmd.extend(["--ext-uuid", self.ext_uuid])
            if args is not None:
                cmd.extend(["--args", json.dumps(args, ensure_ascii=False)])
            res = _run_json(cmd, timeout_s=max(timeout_ms / 1000.0 + 30.0, 60.0))
            if not res.get("ok"):
                raise RuntimeError(f"lceda-pro invoke 失败: {json.dumps(res, ensure_ascii=False)[:1000]}")
            return res.get("value")
        finally:
            try:
                code_file.unlink()
            except OSError:
                pass

    def stop(self) -> dict[str, Any]:
        self.session_id = None
        try:
            return _run_json([self.binary, "stop"], timeout_s=20.0)
        except Exception as e:
            return {"ok": False, "error": str(e)}
