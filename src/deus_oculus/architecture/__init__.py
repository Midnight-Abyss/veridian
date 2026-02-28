"""High-level service architecture scaffolding for Deus Oculus.

These modules define the intended boundaries of the runtime architecture
so implementation can be evolved component-by-component.
"""

from .contracts import DecisionEnvelope, DecisionResult
from .orchestrator import DecisionOrchestrator

__all__ = [
    "DecisionEnvelope",
    "DecisionResult",
    "DecisionOrchestrator",
]
