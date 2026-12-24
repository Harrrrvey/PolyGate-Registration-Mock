"""Independent in-memory copies of the registration demo, one per review group."""

import asyncio
import logging

from .planning import Scheduler
from .registration import Registration
from .store import Store, timestamp

MAX_DEMO_GROUP = 32
AUTO_TOP_UP_SECONDS = 15


class DemoGroup:
    def __init__(self, number=0, *, seed=None, auto_top_up=False):
        self.store = Store(seed=seed, demo_group=number)
        self.reg = Registration(self.store)
        self.scheduler = Scheduler(self.store, self.reg)
        self.auto_top_up = auto_top_up
        self.pending = None

    def schedule_if_waiting(self, group_id):
        # Only unattended demos use a timer. Coalesce releases into one scheduled round.
        if self.auto_top_up and self.pending is None and self.reg.waiting(group_id=group_id):
            self.pending = asyncio.get_running_loop().call_later(AUTO_TOP_UP_SECONDS, self._next_round)

    def _next_round(self):
        self.pending = None
        scenario = self.store.scenario
        target = scenario["next_top_up_at"]
        try:
            self.store.command("demo-scheduler", "ADVANCE_CLOCK", scenario["scenario_id"], target,
                               {"to_business_time": target}, lambda: self.scheduler.advance(timestamp(target)))
        except Exception:
            logging.getLogger("polygate").exception("Automatic demo top-up failed")
