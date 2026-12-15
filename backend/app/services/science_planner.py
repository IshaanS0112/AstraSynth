from dataclasses import dataclass, field
from typing import Any
import numpy as np

from app.models.mission import ScienceTarget
from app.services.planning.search import AStarPlanner

@dataclass
class TourStop:
    target: ScienceTarget
    arrival_time: float
    departure_time: float
    energy_cost: float

@dataclass
class ScienceTour:
    stops: list[TourStop]
    total_energy: float
    total_time: float
    science_yield: float

class ScienceTourPlanner:
    """Plans a multi-target science tour for a rover.

    Implements a greedy value-per-unit-cost heuristic for target selection and ordering.
    """
    def __init__(self, path_planner: AStarPlanner):
        self.path_planner = path_planner

    def plan_tour(self, start_pos: tuple[int, int], targets: list[ScienceTarget], rover_config: Any) -> ScienceTour:
        current_pos = start_pos
        unvisited = list(targets)
        tour_stops = []
        total_energy = 0.0
        total_time = 0.0
        total_science = 0.0

        while unvisited:
            best_target = None
            best_score = -1.0
            best_path = None
            best_energy = 0.0

            for target in unvisited:
                target_pos = (int(target.pos_x), int(target.pos_y))
                path = self.path_planner.plan(current_pos, target_pos, rover_config)

                if path:
                    # Score = Scientific Value / Energy Cost
                    energy = path.total_energy_cost_kwh
                    score = target.scientific_value / (energy + 1e-6)
                    if score > best_score:
                        best_score = score
                        best_target = target
                        best_path = path
                        best_energy = energy

            if not best_target:
                break  # No more reachable targets

            # Update state
            arrival_time = total_time + (best_path.total_distance_m / 0.5) # Assume 0.5 m/s
            departure_time = arrival_time + best_target.observation_duration_s

            tour_stops.append(TourStop(
                target=best_target,
                arrival_time=arrival_time,
                departure_time=departure_time,
                energy_cost=best_energy
            ))

            total_energy += best_energy
            total_time = departure_time
            total_science += best_target.scientific_value
            current_pos = (int(best_target.pos_x), int(best_target.pos_y))
            unvisited.remove(best_target)

        return ScienceTour(
            stops=tour_stops,
            total_energy=total_energy,
            total_time=total_time,
            science_yield=total_science
        )
