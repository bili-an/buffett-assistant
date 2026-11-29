import contextvars
import logging
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

from deepagents.backends.protocol import (
    ExecuteResponse,
    FileDownloadResponse,
    FileUploadResponse,
)
from deepagents.backends.sandbox import BaseSandbox
from deepagents_opensandbox import OpensandboxBackend
from opensandbox.sync.sandbox import SandboxSync

from app.config import SANDBOX_CLEANUP_INTERVAL, SANDBOX_IDLE_TIMEOUT, LOCAL_SKILLS_DIR

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 当前组织(org)上下文。
# 端点在处理请求前调用 _set_current_org()；anyio/asyncio.to_thread 会把
# 当前 contextvars 拷贝到线程池工作线程，从而保证 Agent 工具在任意线程中
# 执行时都能路由到正确的组织沙箱。
# ---------------------------------------------------------------------------
_current_org_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "current_org", default=None
)


def _set_current_org(org_id: Optional[str]) -> None:
    _current_org_var.set(org_id)


def _get_current_org() -> Optional[str]:
    return _current_org_var.get()


class _SandboxEntry:
    def __init__(self, sandbox: SandboxSync, backend: OpensandboxBackend):
        self.sandbox = sandbox
        self.backend = backend
        self.last_used_at = time.time()
        self.lock = threading.Lock()
        self.provisioned = False
        self.provisioning_error: Optional[str] = None

    def touch(self):
        self.last_used_at = time.time()

    @property
    def idle_seconds(self) -> float | int:
        return time.time() - self.last_used_at

    def close(self):
        try:
            self.sandbox.kill()
        except Exception:
            pass
        try:
            self.sandbox.close()
        except Exception:
            pass


class SandboxManager:

    def __init__(self, image: str, idle_timeout: int = SANDBOX_IDLE_TIMEOUT,
                 cleanup_interval: int = SANDBOX_CLEANUP_INTERVAL):
        self._image = image
        self._idle_timeout = idle_timeout
        self._cleanup_interval = cleanup_interval
        self._entries: Dict[str, "_SandboxEntry"] = {}
        self._global_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._cleanup_thread: Optional[threading.Thread] = None
        self._available = False

    def start(self):

        try:
            logger.info("SandboxManager: probing sandbox availability...")
            probe = SandboxSync.create(self._image)
            probe.kill()
            probe.close()
            self._available = True
            logger.info("SandboxManager: sandbox available, starting cleanup thread.")
        except Exception as e:
            logger.warning(f"SandboxManager: sandbox unavailable - {e}")
            self._available = False
            return

        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop, name="sandbox-cleanup", daemon=True,
        )
        self._cleanup_thread.start()

    def stop(self):
        self._stop_event.set()
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            self._cleanup_thread.join(timeout=5)

        with self._global_lock:
            entries = list(self._entries.values())
            self._entries.clear()
        for e in entries:
            with e.lock:
                e.close()
        logger.info(f"SandboxManager: stopped, cleaned up {len(entries)} sandbox(es).")

    @property
    def available(self) -> bool:
        return self._available

    def _cleanup_loop(self):
        logger.info(
            f"SandboxManager: cleanup thread started "
            f"(idle_timeout={self._idle_timeout}s, check_interval={self._cleanup_interval}s)."
        )
        while not self._stop_event.is_set():
            try:
                self._reap_expired()
            except Exception as e:
                logger.error(msg=f"SandboxManager: cleanup error: {e}", exc_info=True)
            self._stop_event.wait(self._cleanup_interval)
        logger.info("SandboxManager: cleanup thread stopped.")

    def _reap_expired(self):
        to_remove: List[Tuple[str, "_SandboxEntry"]] = []
        with self._global_lock:
            items = list(self._entries.items())

        if not items:
            logger.debug("SandboxManager: cleanup scan – no active sandboxes.")
            return

        for org_id, entry in items:
            with entry.lock:
                idle = entry.idle_seconds
            remaining = self._idle_timeout - idle
            if remaining <= 0:
                logger.info(
                    f"SandboxManager: [SCAN] org={org_id} idle={idle:.0f}s "
                    f"(>= threshold {self._idle_timeout}s) → WILL RECLAIM"
                )
                to_remove.append((org_id, entry))
            else:
                logger.debug(
                    f"SandboxManager: [SCAN] org={org_id} idle={idle:.0f}s "
                    f"(recycle in {remaining:.0f}s)"
                )

        if not to_remove:
            logger.debug("SandboxManager: cleanup scan done – nothing to reclaim.")
            return

        reclaimed = 0
        for org_id, entry in to_remove:
            with entry.lock:
                entry.close()
            with self._global_lock:
                if self._entries.get(org_id) is entry:
                    del self._entries[org_id]
                    reclaimed += 1
        logger.info(f"SandboxManager: cleanup scan done, reclaimed {reclaimed} sandbox(es).")

    def get_backend(self, org_id: str) -> Optional[OpensandboxBackend]:
        if not self._available:
            return None

        with self._global_lock:
            entry = self._entries.get(org_id)
            if entry is None:
                logger.info(f"SandboxManager: creating new sandbox for org={org_id}")
                sandbox = SandboxSync.create(self._image)
                backend = OpensandboxBackend(sandbox=sandbox)
                entry = _SandboxEntry(sandbox=sandbox, backend=backend)
                self._entries[org_id] = entry
                need_provision = True
            else:
                logger.debug(f"SandboxManager: reusing existing sandbox for org={org_id}")
                need_provision = False

        with entry.lock:
            entry.touch()
            backend = entry.backend

        if need_provision:
            t = threading.Thread(
                target=self._provision_entry,
                args=(org_id, entry),
                name=f"ppt-provision-{org_id}",
                daemon=True,
            )
            t.start()

        return backend

    @staticmethod
    def _provision_entry(org_id: str, entry: "_SandboxEntry"):
        try:
            ok, msg = _provision_sandbox_with_ppt_skill(entry.backend)
            with entry.lock:
                entry.provisioned = ok
                entry.provisioning_error = None if ok else msg
            logger.info(f"SandboxManager: PPT provisioning for org={org_id} → {msg}")
        except Exception as e:
            with entry.lock:
                entry.provisioned = False
                entry.provisioning_error = str(e)
            logger.warning(f"SandboxManager: PPT provisioning failed for org={org_id}: {e}")

    def get_sandbox_count(self) -> int:
        with self._global_lock:
            return len(self._entries)


# ---------------------------------------------------------------------------
# 模块级单例与访问函数
# ---------------------------------------------------------------------------

_manager: Optional[SandboxManager] = None


def init_sandbox_manager(image: str) -> SandboxManager:
    global _manager
    _manager = SandboxManager(image)
    _manager.start()
    return _manager


def get_sandbox_manager() -> Optional[SandboxManager]:
    return _manager


def _sandbox_available() -> bool:
    return bool(_manager and _manager.available)


def _get_org_backend(org_id: str) -> Optional[OpensandboxBackend]:
    if not _sandbox_available():
        return None
    return _manager.get_backend(org_id)


class _OrgScopedSandboxBackendProxy(BaseSandbox):
    """Agent 默认后端：按当前 org（contextvar）路由到对应的沙箱容器。

    deepagents 的 CompositeBackend/中间件对 default 后端有一系列运行时探测：
    isinstance(SandboxBackendProtocol)、isinstance(BaseSandbox)（execute 输出
    捕获）、type(backend).execute 的 timeout 签名反射、type(backend).delete
    支持检测。继承 BaseSandbox 即可全部满足：文件操作（ls/read/write/edit/
    grep/glob/delete）由基类经 execute() 实现，execute/upload_files/
    download_files/id 委托给当前 org 的 OpensandboxBackend。
    """

    def __init__(self, manager: "SandboxManager"):
        self._manager = manager

    def _resolve_backend(self) -> OpensandboxBackend:
        org_id = _get_current_org() or "default-org"
        backend = self._manager.get_backend(org_id)
        if backend is None:
            raise RuntimeError(
                f"沙箱服务不可用，或组织 org={org_id} 没有可用的沙箱容器。"
            )
        return backend

    @property
    def id(self) -> str:
        org_id = _get_current_org() or "default-org"
        return f"org-scoped-sandbox:{org_id}"

    def execute(
        self,
        command: str,
        *,
        timeout: Optional[int] = None,
    ) -> ExecuteResponse:
        return self._resolve_backend().execute(command, timeout=timeout)

    def upload_files(self, files: List[Tuple[str, bytes]]) -> List[FileUploadResponse]:
        return self._resolve_backend().upload_files(files)

    def download_files(self, paths: List[str]) -> List[FileDownloadResponse]:
        return self._resolve_backend().download_files(paths)


def _provision_sandbox_with_ppt_skill(backend: OpensandboxBackend) -> Tuple[bool, str]:
    """向新沙箱上传本地技能文件并预装 python-pptx。

    在后台线程执行；失败只记录 provisioning_error，不影响沙箱可用性。
    """
    uploaded = 0
    try:
        skills_dir = Path(LOCAL_SKILLS_DIR)
        files: List[Tuple[str, bytes]] = []
        if skills_dir.is_dir():
            for p in skills_dir.rglob("*"):
                if p.is_file() and not p.name.startswith("."):
                    rel = PurePosixPath(*p.relative_to(skills_dir).parts)
                    files.append((f"/skills/{rel.as_posix()}", p.read_bytes()))
        if files:
            responses = backend.upload_files(files)
            failed = [r.path for r in responses if r.error]
            if failed:
                return False, f"skill upload failed for {len(failed)} file(s): {failed[:3]}"
            uploaded = len(files)
    except Exception as e:
        logger.warning(f"Skill upload failed: {e}")

    # 预装 python-pptx（部分镜像没有 pip，先 ensurepip 兜底）
    try:
        res = backend.execute("python3 -m pip install --quiet python-pptx", timeout=300)
        if res.exit_code == 0:
            return True, f"provisioned ({uploaded} skill files uploaded, python-pptx installed)"
        res = backend.execute(
            "python3 -m ensurepip --upgrade >/dev/null 2>&1; "
            "python3 -m pip install --quiet python-pptx",
            timeout=300,
        )
        if res.exit_code == 0:
            return True, (
                f"provisioned ({uploaded} skill files uploaded, "
                "python-pptx installed after ensurepip)"
            )
        return False, f"pip install failed (exit={res.exit_code}): {res.output[-200:]}"
    except Exception as e:
        return False, f"pip install error: {e}"
