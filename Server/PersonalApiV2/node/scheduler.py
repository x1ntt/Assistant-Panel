"""Shared monotonic deadlines, parallel collectors, and one report per due batch."""
import math


class BatchScheduler:
    def __init__(self, intervals, executor, collect, epoch):
        self.intervals = intervals
        self.executor = executor
        self.collect = collect
        self.epoch = epoch
        self.expires = {}
        self.deadlines = {}
        self.generations = {}
        self.inflight = {}
        self.batches = []

    def apply_plan(self, plan, now):
        if not isinstance(plan, dict):
            raise ValueError('Server collectors plan must be an object')
        desired = {}
        for cid, lease in plan.items():
            if cid not in self.intervals or not isinstance(lease, dict) or type(lease.get('ttl')) is not int or not 1 <= lease['ttl'] <= 300:
                raise ValueError('Invalid collection lease')
            desired[cid] = now + lease['ttl']
        for cid in set(self.expires) - set(desired):
            self.deadlines.pop(cid, None)
        for cid in desired:
            if cid not in self.expires or self.expires[cid] <= now:
                self.generations[cid] = self.generations.get(cid, 0) + 1
                self.deadlines[cid] = now  # First sample is immediate.
        self.expires = desired

    def active(self, cid, now):
        return self.expires.get(cid, float('-inf')) > now

    def tick(self, now):
        due = []
        for cid, deadline in list(self.deadlines.items()):
            if not self.active(cid, now):
                self.deadlines.pop(cid, None)
                continue
            future = self.inflight.get(cid)
            if now + 1e-6 >= deadline and (future is None or future.done()):
                future = self.executor.submit(self.collect, cid)
                self.inflight[cid] = future
                due.append((cid, future, self.generations[cid]))
                interval = self.intervals[cid]
                # Every collector shares the same epoch. IO/computation time never
                # shifts the 2/30-second boundaries, nor triggers a catch-up burst.
                self.deadlines[cid] = self.epoch + (math.floor((now - self.epoch + 1e-6) / interval) + 1) * interval
        if due:
            self.batches.append(due)

    def ready(self, now):
        pending = []
        result = {}
        for batch in self.batches:
            if not all(future.done() for _, future, _ in batch):
                pending.append(batch)
                continue
            for cid, future, generation in batch:
                if self.active(cid, now) and generation == self.generations[cid]:
                    entry = future.result()
                    if cid not in result or entry['collected_at'] >= result[cid]['collected_at']:
                        result[cid] = entry
        self.batches = pending
        return result
