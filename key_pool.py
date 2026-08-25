"""用于单进程部署的线程安全 API Key 池。"""
from __future__ import annotations

import hashlib
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator


class KeyPoolError(RuntimeError):
    """Key 池不可用或获取超时。"""


@dataclass
class KeyState:
    key_id: str
    secret: str
    max_concurrency: int
    inflight: int = 0
    acquired: int = 0
    successes: int = 0
    failures: int = 0
    disabled: bool = False
    cooldown_until: float = 0.0
    last_error: str = ""


class KeyLease:
    """一次任务对 Key 的租约；任务完成后必须 release。"""

    def __init__(self, pool: "KeyPool", state: KeyState):
        self._pool = pool
        self._state = state
        self._released = False

    @property
    def key_id(self) -> str:
        return self._state.key_id

    @property
    def secret(self) -> str:
        return self._state.secret

    def release(self, success: bool = True, error: Exception | None = None) -> None:
        if self._released:
            return
        self._released = True
        self._pool._release(self._state, success, error)

    def __enter__(self) -> "KeyLease":
        return self

    def __exit__(self, exc_type, exc, _tb) -> None:
        self.release(success=exc is None, error=exc)


class KeyPool:
    """按最少使用优先选择 Key，并对无效/限流 Key 做简单熔断。"""

    def __init__(self, keys: tuple[str, ...] | list[str], max_concurrency: int = 1,
                 cooldown_seconds: int = 60):
        unique_keys = list(dict.fromkeys(key.strip() for key in keys if key.strip()))
        self._condition = threading.Condition()
        self._cooldown_seconds = cooldown_seconds
        self._states: list[KeyState] = []
        self._by_id: dict[str, KeyState] = {}
        for secret in unique_keys:
            fingerprint = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:8]
            # 只使用指纹生成稳定 ID，调整 Key 配置顺序不会破坏旧任务绑定。
            state = KeyState(f"key-{fingerprint}", secret, max_concurrency)
            self._states.append(state)
            self._by_id[state.key_id] = state

    def __len__(self) -> int:
        return len(self._states)

    def usable_capacity(self) -> int:
        """返回未禁用、未冷却 Key 的总并发容量。"""
        now = time.time()
        with self._condition:
            return sum(
                state.max_concurrency for state in self._states
                if not state.disabled and state.cooldown_until <= now
            )

    def total_capacity(self) -> int:
        with self._condition:
            return sum(state.max_concurrency for state in self._states)

    def acquire(self, timeout: float = 30, key_id: str | None = None) -> KeyLease:
        deadline = time.monotonic() + timeout
        with self._condition:
            if key_id is not None and key_id not in self._by_id:
                raise KeyPoolError(f"任务绑定的 API Key {key_id} 已不在当前配置中")
            while True:
                now = time.time()
                candidates = self._states if key_id is None else [self._by_id.get(key_id)]
                candidates = [
                    state for state in candidates
                    if state is not None
                    and not state.disabled
                    and state.cooldown_until <= now
                    and state.inflight < state.max_concurrency
                ]
                if candidates:
                    state = min(candidates, key=lambda item: (item.inflight, item.acquired))
                    state.inflight += 1
                    state.acquired += 1
                    return KeyLease(self, state)

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    target = f" {key_id}" if key_id else ""
                    raise KeyPoolError(f"等待可用 API Key{target} 超时")
                self._condition.wait(timeout=min(remaining, 1.0))

    @contextmanager
    def lease(self, timeout: float = 30, key_id: str | None = None) -> Iterator[KeyLease]:
        lease = self.acquire(timeout=timeout, key_id=key_id)
        try:
            yield lease
        except Exception as exc:
            lease.release(success=False, error=exc)
            raise
        else:
            lease.release(success=True)

    def get_secret(self, key_id: str) -> str | None:
        state = self._by_id.get(key_id)
        return state.secret if state else None

    def _release(self, state: KeyState, success: bool, error: Exception | None) -> None:
        with self._condition:
            state.inflight = max(0, state.inflight - 1)
            if success:
                state.successes += 1
                state.last_error = ""
            else:
                state.failures += 1
                state.last_error = str(error or "未知错误")[:200]
                status_code = getattr(error, "status_code", None)
                retry_after = getattr(error, "retry_after", None)
                if status_code in (401, 403):
                    state.disabled = True
                elif status_code in (402, 429):
                    wait_seconds = retry_after or self._cooldown_seconds
                    state.cooldown_until = time.time() + max(1, wait_seconds)
            self._condition.notify_all()

    def snapshot(self) -> list[dict]:
        now = time.time()
        with self._condition:
            return [
                {
                    "key_id": state.key_id,
                    "enabled": not state.disabled,
                    "cooling_down": state.cooldown_until > now,
                    "inflight": state.inflight,
                    "max_concurrency": state.max_concurrency,
                    "successes": state.successes,
                    "failures": state.failures,
                    "last_error": state.last_error,
                }
                for state in self._states
            ]
