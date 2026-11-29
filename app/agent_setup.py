import logging
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, StoreBackend, StateBackend, FilesystemBackend
from langgraph.store.postgres import PostgresStore
from langgraph.checkpoint.postgres import PostgresSaver

from .config import MODEL_NAME, LOCAL_SKILLS_DIR
from .context_type import MemoryContext
from .namespace_router import user_namespace
from .prompts import AGENTS_MEMORY, AGENTS_PERSONA
from .sandbox import _OrgScopedSandboxBackendProxy, get_sandbox_manager

logger = logging.getLogger(__name__)


# AGENTS.md 是全局配置，与用户无关，统一存放在此命名空间（数据库仅一份）
AGENTS_NAMESPACE = ("global",)
AGENTS_KEY = "/AGENTS.md"


class _GlobalAgentsStore:
    """把 composite 剥离出的 "/" 归一化回 "/AGENTS.md" 的 Store 包装。

    CompositeBackend 对路由前缀与文件路径完全相等的路径（"/memories/AGENTS.md"）
    会把传入后端的 key 剥成 "/"，这里统一还原，保证全局只存一份 key="/AGENTS.md"。
    """

    def __init__(self, store: Any):
        self._store = store

    @staticmethod
    def _key(key: str) -> str:
        return AGENTS_KEY if key == "/" else key

    def get(self, namespace, key, *args, **kwargs):
        return self._store.get(namespace, self._key(key), *args, **kwargs)

    def aget(self, namespace, key, *args, **kwargs):
        return self._store.aget(namespace, self._key(key), *args, **kwargs)

    def put(self, namespace, key, value, *args, **kwargs):
        return self._store.put(namespace, self._key(key), value, *args, **kwargs)

    def aput(self, namespace, key, value, *args, **kwargs):
        return self._store.aput(namespace, self._key(key), value, *args, **kwargs)

    def delete(self, namespace, key, *args, **kwargs):
        return self._store.delete(namespace, self._key(key), *args, **kwargs)

    def adelete(self, namespace, key, *args, **kwargs):
        return self._store.adelete(namespace, self._key(key), *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._store, name)


def _ensure_agents_memory(store: PostgresStore):
    """确保全局 AGENTS.md（记忆段，内容来自 prompts/AGENTS_MEMORY.md）已存在且为当前版本，内容不一致时更新。"""
    current = {"content": AGENTS_MEMORY, "encoding": "utf-8"}
    existing = store.get(AGENTS_NAMESPACE, AGENTS_KEY)
    if existing:
        value = getattr(existing, "value", None) or {}
        stored_content = value.get("content") if isinstance(value, dict) else None
        if stored_content == AGENTS_MEMORY:
            return
        logger.info("Global /AGENTS.md differs from current version, updating.")
        store.put(AGENTS_NAMESPACE, AGENTS_KEY, current)
        return

    store.put(AGENTS_NAMESPACE, AGENTS_KEY, current)
    logger.info("Created global /AGENTS.md")


def _remove_per_user_agents_memory(store: PostgresStore):
    """清理历史遗留的按用户命名空间存储的 /AGENTS.md 副本。

    旧版设计为每个用户各存一份 AGENTS.md；现在它是全局配置，
    数据库中仅保留 ("global",) 命名空间下的唯一一份。
    """
    removed = 0
    try:
        namespaces = store.list_namespaces()
    except Exception as e:
        logger.warning(f"Failed to list namespaces for AGENTS.md cleanup: {e}")
        return
    for namespace in namespaces:
        if tuple(namespace) == AGENTS_NAMESPACE:
            continue
        try:
            if store.get(namespace, AGENTS_KEY) is not None:
                store.delete(namespace, AGENTS_KEY)
                removed += 1
        except Exception as e:
            logger.warning(f"Failed to remove legacy /AGENTS.md in namespace {namespace}: {e}")
    if removed:
        logger.info(f"Removed {removed} legacy per-user /AGENTS.md copies.")

def _ensure_user_habits(store: PostgresStore, user_id: str):
    HABITS_KEY = "/habits.md"
    NAMESPACE = (user_id,)

    existing = store.get(NAMESPACE, HABITS_KEY)
    if existing:
        return

    initial_content = """# 用户习惯记录

_此文件由 Agent 自动维护，持续记录用户的偏好、习惯和特点。_

## 能力圈与关注行业
<!-- 用户关注的行业与公司、明确不看的方向 -->

## 估值习惯
<!-- 常用折现率、安全边际幅度、绝对/相对估值偏好 -->

## 研究深度与形式
<!-- 一页纸摘要 / 完整备忘录 / 数据附表 / 反面观点 -->

## 持仓与观察名单
<!-- 仅记录用户主动提到的，不推断、不猜测仓位 -->

## 沟通偏好
<!-- 语言、是否先反问确认、反感的行为 -->

---

_记录格式：_  
_## [类别名称]_  
_- [具体习惯描述] (来源：YYYY-MM-DD 对话)_
"""

    store.put(NAMESPACE, HABITS_KEY, {
        "content": initial_content,
        "encoding": "utf-8",
    })
    logger.info(f"Created /habits.md for user: {user_id}")


def create_agent(checkpointer: PostgresSaver, store: PostgresStore) -> Any:
    manager = get_sandbox_manager()
    if manager and manager.available:
        default_backend = _OrgScopedSandboxBackendProxy(manager)
        logger.info("Sandbox manager initialized (per-org container, 10-min idle recycle).")
    else:
        default_backend = StateBackend()
        logger.warning("Sandbox unavailable, running in degraded mode (no code execution).")

    agent = create_deep_agent(
        model=MODEL_NAME,
        system_prompt=AGENTS_PERSONA,
        context_schema=MemoryContext,
        memory=["/memories/AGENTS.md", "/memories/habits.md"],
        skills=["/skills/"],
        checkpointer=checkpointer,
        backend=CompositeBackend(
            default=default_backend,
            routes={
                # AGENTS.md 是全局配置：单独路由到全局命名空间（仅存一份），
                # habits.md 仍按用户命名空间隔离。
                "/memories/AGENTS.md": StoreBackend(
                    namespace=lambda _rt: AGENTS_NAMESPACE,
                    store=_GlobalAgentsStore(store),
                ),
                "/memories/": StoreBackend(
                    namespace=user_namespace,
                    store=store,
                ),
                "/skills/": FilesystemBackend(
                    root_dir=str(LOCAL_SKILLS_DIR),
                    virtual_mode=True,
                ),
            },
        ),
    )
    return agent

