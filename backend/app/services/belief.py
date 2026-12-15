from dataclasses import dataclass, field
import numpy as np
from typing import Any, Optional

@dataclass
class TerrainState:
    """Represents a snapshot of terrain properties (elevation, hazard, etc)."""
    elevation: np.ndarray
    hazard: np.ndarray
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass
class BeliefState:
    """
    Maintains the system's belief about the environment.
    Distinguishes between:
    - Observation: Raw sensor data.
    - Belief: Processed, filtered, or inferred state (with uncertainty).
    - Reality: The true simulated state (used for validation/metrics).
    """
    belief_elevation: np.ndarray
    belief_variance: np.ndarray
    observed_mask: np.ndarray  # binary mask of where the rover has actually seen

    reality_elevation: Optional[np.ndarray] = None

    def update_belief(self, observation: np.ndarray, variance: np.ndarray, mask: np.ndarray):
        """Update belief using a simple Bayesian filter (or weighted average)."""
        # Simplified: Replace unknown/uncertain with observation
        # In V3, this will evolve into a full Kalman/Gaussian Process update
        self.belief_elevation[mask] = observation[mask]
        self.belief_variance[mask] = variance[mask]
        self.observed_mask |= mask

    def get_expected_hazard(self, hazard_func) -> np.ndarray:
        """Calculate hazard based on current belief and uncertainty."""
        # Return E[hazard]
        return hazard_func(self.belief_elevation, self.belief_variance)
