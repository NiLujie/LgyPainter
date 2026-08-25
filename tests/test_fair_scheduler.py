import unittest

from fair_scheduler import FairExecutionSlots


class FairExecutionSlotsTests(unittest.TestCase):
    def test_single_batch_can_consume_full_key_capacity(self):
        slots = FairExecutionSlots(lambda: 10)
        slots.register("batch-a")
        for _ in range(10):
            self.assertTrue(slots.acquire("batch-a", lambda: True))
        self.assertEqual(slots.snapshot()["global_running"], 10)
        self.assertFalse(slots.acquire("batch-a", lambda: False))

    def test_two_batches_split_capacity_evenly(self):
        slots = FairExecutionSlots(lambda: 10)
        slots.register("batch-a")
        slots.register("batch-b")
        for _ in range(5):
            self.assertTrue(slots.acquire("batch-a", lambda: True))
        for _ in range(5):
            self.assertTrue(slots.acquire("batch-b", lambda: True))
        self.assertEqual(slots.snapshot()["global_running"], 10)
        self.assertFalse(slots.acquire("batch-a", lambda: False))
        self.assertFalse(slots.acquire("batch-b", lambda: False))

    def test_hard_limit_can_cap_automatic_key_capacity(self):
        slots = FairExecutionSlots(lambda: 10, hard_limit=5)
        slots.register("batch-a")
        for _ in range(5):
            self.assertTrue(slots.acquire("batch-a", lambda: True))
        self.assertEqual(slots.snapshot()["global_capacity"], 5)
        self.assertFalse(slots.acquire("batch-a", lambda: False))
