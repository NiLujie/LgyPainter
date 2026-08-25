"""在多个批次之间公平分配随 Key 池变化的全局生成执行位。"""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable


class FairExecutionSlots:
    """单批次可独占容量，多批次按实时容量尽量平均分配。"""

    def __init__(self, capacity_provider: Callable[[], int], hard_limit: int = 0):
        self._capacity_provider = capacity_provider
        self._hard_limit = max(0, hard_limit)
        self._condition = threading.Condition()
        self._batches: OrderedDict[str, bool] = OrderedDict()
        self._running: dict[str, int] = {}
        self._rotation = 0

    def capacity(self) -> int:
        capacity = max(0, int(self._capacity_provider()))
        return min(capacity, self._hard_limit) if self._hard_limit else capacity

    def worker_limit(self) -> int:
        """返回可创建的工作线程上限；Key 冷却不应让线程数降为零。"""
        return max(1, self._hard_limit or max(1, int(self._capacity_provider())))

    def register(self, batch_id: str) -> None:
        with self._condition:
            self._batches[batch_id] = True
            self._running.setdefault(batch_id, 0)
            self._rotation %= max(1, len(self._batches))
            self._condition.notify_all()

    def set_demand(self, batch_id: str, has_pending_items: bool) -> None:
        with self._condition:
            if batch_id in self._batches:
                self._batches[batch_id] = has_pending_items
                self._condition.notify_all()

    def unregister(self, batch_id: str) -> None:
        with self._condition:
            self._batches.pop(batch_id, None)
            self._running.pop(batch_id, None)
            self._rotation %= max(1, len(self._batches))
            self._condition.notify_all()

    def _quotas(self, capacity: int) -> dict[str, int]:
        demand = [batch_id for batch_id, pending in self._batches.items() if pending]
        if not demand or capacity <= 0:
            return {batch_id: 0 for batch_id in self._batches}
        base, extras = divmod(capacity, len(demand))
        quotas = {batch_id: base for batch_id in self._batches}
        start = self._rotation % len(demand)
        for offset in range(extras):
            quotas[demand[(start + offset) % len(demand)]] += 1
        return quotas

    def acquire(self, batch_id: str, should_continue: Callable[[], bool]) -> bool:
        """等待当前批次公平获得一个执行位；取消时返回 False。"""
        with self._condition:
            while True:
                if not should_continue() or batch_id not in self._batches:
                    return False
                capacity = self.capacity()
                quotas = self._quotas(capacity)
                total_running = sum(self._running.values())
                if (capacity > total_running
                        and self._batches.get(batch_id)
                        and self._running.get(batch_id, 0) < quotas.get(batch_id, 0)):
                    self._running[batch_id] = self._running.get(batch_id, 0) + 1
                    self._rotation += 1
                    return True
                # 定时唤醒以感知 Key 冷却结束或容量变化。
                self._condition.wait(timeout=0.5)

    def release(self, batch_id: str) -> None:
        with self._condition:
            self._running[batch_id] = max(0, self._running.get(batch_id, 0) - 1)
            self._condition.notify_all()

    def snapshot(self) -> dict[str, int]:
        with self._condition:
            return {
                "global_capacity": self.capacity(),
                "global_running": sum(self._running.values()),
                "active_batches": len(self._batches),
                "batches_waiting_for_slots": sum(
                    1 for batch_id, pending in self._batches.items()
                    if pending and self._running.get(batch_id, 0) == 0
                ),
            }
