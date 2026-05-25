"""Application-Level Chaos Engineering module.

Simulates degraded states, infrastructure partitions, and latency spikes
locally so fail-open patterns and resilience can be verified without
requiring a full LitmusChaos K8s integration.
"""

from __future__ import annotations

import logging
import random
import time
from enum import Enum

logger = logging.getLogger(__name__)


class ChaosExperiment(Enum):
    NONE = "none"
    LATENCY_SPIKE = "latency_spike"
    DB_DROP = "db_drop"
    REDIS_TIMEOUT = "redis_timeout"


class ChaosMonkey:
    """Injects random faults into the application flow."""

    def __init__(self, probability: float = 0.0):
        self.probability = max(0.0, min(1.0, probability))
        self.active_experiment = ChaosExperiment.NONE
        self._is_enabled = probability > 0

    def enable(self, probability: float = 0.1, experiment: ChaosExperiment = ChaosExperiment.LATENCY_SPIKE) -> None:
        self.probability = probability
        self.active_experiment = experiment
        self._is_enabled = True
        logger.warning(f"ChaosMonkey ENABLED: {experiment.value} @ {probability * 100}% probability")

    def disable(self) -> None:
        self._is_enabled = False
        self.active_experiment = ChaosExperiment.NONE
        logger.info("ChaosMonkey disabled")

    def inject(self) -> None:
        """Hook this into the middleware or DB layer to occasionally blow things up."""
        if not self._is_enabled or self.active_experiment == ChaosExperiment.NONE:
            return

        if random.random() > self.probability:
            return

        exp = self.active_experiment
        logger.error(f"CHAOS INJECTION: Executing {exp.value}")

        if exp == ChaosExperiment.LATENCY_SPIKE:
            # Sleep 1s to 5s to simulate network contention or heavy GC
            delay = random.uniform(1.0, 5.0)
            time.sleep(delay)
        elif exp == ChaosExperiment.DB_DROP:
            # Raise a generic exception to simulate a lost DB connection
            raise ConnectionError("ChaosMonkey: Database connection forcefully dropped.")
        elif exp == ChaosExperiment.REDIS_TIMEOUT:
            # Simulate a read timeout
            from redis.exceptions import TimeoutError as RedisTimeoutError

            raise RedisTimeoutError("ChaosMonkey: Redis read timeout.")
