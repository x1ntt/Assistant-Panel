import sys
from pathlib import Path
from concurrent.futures import Future
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'node'))
from scheduler import BatchScheduler


class Immediate:
    def submit(self, function, cid):
        future = Future()
        future.set_result(function(cid))
        return future


class SchedulerTests(unittest.TestCase):
    def test_common_deadlines_merge_two_and_thirty_seconds(self):
        counts = {'system': 0, 'gold': 0}
        def collect(cid):
            counts[cid] += 1
            return {'collected_at': counts[cid], 'data': cid}
        scheduler = BatchScheduler({'system': 2, 'gold': 30}, Immediate(), collect, 0)
        scheduler.apply_plan({'system': {'ttl': 300}, 'gold': {'ttl': 300}}, 0)
        batches = {}
        for second in range(61):
            scheduler.tick(second)
            ready = scheduler.ready(second)
            if ready:
                batches[second] = set(ready)
        self.assertEqual(batches[30], {'system', 'gold'})
        self.assertEqual(batches[60], {'system', 'gold'})
        self.assertEqual(batches[28], {'system'})
        self.assertEqual(counts, {'system': 31, 'gold': 3})

    def test_expiration_stops_without_a_successful_poll(self):
        calls = []
        scheduler = BatchScheduler({'system': 2}, Immediate(), lambda cid: calls.append(cid) or {'collected_at': 0}, 0)
        scheduler.apply_plan({'system': {'ttl': 5}}, 0)
        for tick in range(12):
            scheduler.tick(tick)
            scheduler.ready(tick)
        self.assertEqual(len(calls), 3)  # 0,2,4 only

    def test_cancel_discards_inflight_results_and_reactivation_is_new(self):
        pending = []
        class Delayed:
            def submit(self, function, cid):
                future = Future()
                pending.append(future)
                return future
        scheduler = BatchScheduler({'gold': 30}, Delayed(), None, 0)
        scheduler.apply_plan({'gold': {'ttl': 60}}, 0)
        scheduler.tick(0)
        scheduler.apply_plan({}, 1)
        scheduler.apply_plan({'gold': {'ttl': 60}}, 2)
        pending[0].set_result({'collected_at': 0})
        self.assertEqual(scheduler.ready(2), {})
        scheduler.tick(2)
        pending[1].set_result({'collected_at': 2})
        self.assertEqual(scheduler.ready(2), {'gold': {'collected_at': 2}})

    def test_slow_collector_does_not_block_later_system_batches(self):
        pending = Future()
        class Mixed:
            def submit(self, function, cid):
                if cid == 'gold':
                    return pending
                future = Future()
                future.set_result({'collected_at': 2})
                return future
        scheduler = BatchScheduler({'system': 2, 'gold': 30}, Mixed(), None, 0)
        scheduler.apply_plan({'system': {'ttl': 60}, 'gold': {'ttl': 60}}, 0)
        scheduler.tick(0)
        self.assertEqual(scheduler.ready(0), {})
        scheduler.tick(2)
        self.assertEqual(set(scheduler.ready(2)), {'system'})
        pending.set_result({'collected_at': 0})

    def test_skip_missed_ticks_without_drift_or_catchup(self):
        scheduler = BatchScheduler({'system': 2}, Immediate(), lambda _: {'collected_at': 0}, 0)
        scheduler.apply_plan({'system': {'ttl': 60}}, 0)
        scheduler.tick(0)
        scheduler.ready(0)
        scheduler.tick(9.3)
        self.assertEqual(scheduler.deadlines['system'], 10)
        self.assertEqual(len(scheduler.ready(9.3)), 1)


if __name__ == '__main__':
    unittest.main()
