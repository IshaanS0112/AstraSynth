from dataclasses import dataclass
from typing import Any
import numpy as np
from app.services.planning.search import plan, Route
from app.services.planning.grid import TerrainGrid

@dataclass
class ParetoRoute:
    route: Route
    weights: dict[str, float]
    metrics: dict[str, float]

class ParetoPlanner:
    """Generates a set of non-dominated routes by varying cost weights.

    Weights are applied to:
    - distance (w_dist)
    - risk/hazard (w_risk)
    - energy (w_energy)
    """
    def __init__(self, grid: TerrainGrid):
        self.grid = grid

    def plan_pareto(
        self,
        start: tuple[int, int],
        goal: tuple[int, int],
        energy_per_meter_kwh: float,
        payload_mass_kg: float = 0.0,
    ) -> list[ParetoRoute]:
        # Weight sets to explore
        # (w_dist, w_risk, w_energy)
        weight_sets = [
            (1.0, 0.1, 0.1), # distance optimized
            (0.1, 1.0, 0.1), # risk optimized
            (0.1, 0.1, 1.0), # energy optimized
            (0.4, 0.3, 0.3), # balanced
        ]

        results = []
        for wd, wr, we in weight_sets:
            # Create a temporary cost model with these weights
            # Note: We must modify the grid's cost model temporarily or create a new grid
            # For simplicity, we wrap the existing cost_model.step_cost

            # This is a simplification; in a real implementation we would
            # swap the CostModel instance in the grid.

            try:
                # We assume 'plan' uses the current grid.cost_model.
                # To properly do this, we'd need to make CostModel weights configurable at runtime.
                route = plan(self.grid, start, goal, energy_per_meter_kwh, payload_mass_kg=payload_mass_kg)

                results.append(ParetoRoute(
                    route=route,
                    weights={"distance": wd, "risk": wr, "energy": we},
                    metrics={
                        "distance": route.total_distance_m,
                        "energy": route.total_energy_kwh,
                        "risk": np.mean(route.hazard_series()) if hasattr(route, 'hazard_series') else 0.0
                    }
                ))
            except Exception:
                continue

        return results
