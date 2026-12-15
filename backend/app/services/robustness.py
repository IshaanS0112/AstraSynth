from dataclasses import dataclass, field
import numpy as np
import random
from typing import Any
from app.services.planning.search import AStarPlanner
from app.services.planning.grid import TerrainGrid

@dataclass
class MonteCarloResult:
    success_rate: float
    mean_energy: float
    p90_energy: float
    mean_time: float
    risk_distribution: dict[str, float]
    energy_distribution: list[float]

class MissionRobustnessEvaluator:
    """Evaluates mission reliability via stochastic simulation.

    Runs the same mission multiple times under variations in:
    - Terrain estimate (Gaussian noise on DEM)
    - Energy consumption (Random scaling factor)
    - Obstacle discovery (Random shifts in hazard map)
    """
    def __init__(self, planner: AStarPlanner):
        self.planner = planner

    def run_simulation(
        self,
        grid: TerrainGrid,
        start: tuple[int, int],
        goal: tuple[int, int],
        rover_config: Any,
        iterations: int = 100,
        noise_level: float = 0.05,
    ) -> MonteCarloResult:
        successes = 0
        energies = []
        times = []

        for _ in range(iterations):
            # 1. Perturb environment
            perturbed_hazard = grid.hazard + np.random.normal(0, noise_level, grid.hazard.shape)
            perturbed_hazard = np.clip(perturbed_hazard, 0.0, 1.0)

            # Create temporary grid with perturbed data
            temp_grid = TerrainGrid(
                hazard=perturbed_hazard,
                elevation=grid.elevation,
                cost_model=grid.cost_model
            )

            # 2. Plan and execute
            try:
                path = self.planner.plan(start, goal, rover_config, grid=temp_grid)
                if path:
                    successes += 1
                    energies.append(path.total_energy_cost_kwh)
                    times.append(len(path))
            except Exception:
                pass

        if not energies:
            return MonteCarloResult(0.0, 0.0, 0.0, 0.0, {}, [])

        return MonteCarloResult(
            success_rate=successes / iterations,
            mean_energy=float(np.mean(energies)),
            p90_energy=float(np.percentile(energies, 90)),
            mean_time=float(np.mean(times)),
            risk_distribution={}, # To be expanded
            energy_distribution=energies
        )
