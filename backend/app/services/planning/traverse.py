"""Driving a route under partial observability.

The orbital map is not the terrain. A rover sets out on a plan derived from
what an orbiter could resolve, and discovers the rest with its own sensors at a
few tens of metres. This module simulates that: a *true* hazard map the rover
cannot see, a *believed* map it plans against, and a sensor that reveals cells
within a radius as the rover moves.

Two strategies execute the identical scenario so the comparison is controlled:

``dstar``   D* Lite. Repairs the existing search when a discovery invalidates
            part of it.
``replan``  Plain A*, re-run from scratch from the rover's current cell every
            time anything is discovered. This is the honest baseline — it is
            what V1 would have had to do.

Both are optimal with respect to what the rover knows at each step, so both
should drive the *same* route. The interesting difference is how much search
each one paid for it, which is why ``total_expansions`` is the headline metric
rather than wall time: expansions are deterministic and hardware-independent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.services.planning.dstar_lite import DStarLite
from app.services.planning.energy import CostModel
from app.services.planning.grid import Cell, TerrainGrid
from app.services.planning.search import PathNotFoundError, plan_astar


@dataclass(slots=True)
class TraverseResult:
    strategy: str
    reached_goal: bool
    steps: int
    path_taken: list[Cell]
    total_distance_m: float
    total_energy_kwh: float
    replans: int
    total_expansions: int
    cells_discovered: int
    failure_reason: str | None = None
    metadata: dict = field(default_factory=dict)


def hidden_obstacle_map(
    believed_hazard: np.ndarray,
    rng: np.random.Generator,
    *,
    count: int = 6,
    radius: int = 3,
    severity: float = 0.95,
) -> np.ndarray:
    """Ground truth: the believed map plus obstacles the orbiter missed.

    Placed only where the believed map is already benign, so every one of them
    is genuinely a surprise rather than a hazard the planner had priced in.
    """
    true_hazard = believed_hazard.copy()
    rows, cols = believed_hazard.shape
    placed = 0
    attempts = 0

    while placed < count and attempts < count * 200:
        attempts += 1
        r = int(rng.integers(radius, rows - radius))
        c = int(rng.integers(radius, cols - radius))
        if believed_hazard[r, c] > 0.4:
            continue  # already known to be bad; not a surprise
        yy, xx = np.ogrid[-radius : radius + 1, -radius : radius + 1]
        disc = (yy**2 + xx**2) <= radius**2
        true_hazard[r - radius : r + radius + 1, c - radius : c + radius + 1][disc] = severity
        placed += 1

    return true_hazard


def _reveal(
    believed: np.ndarray, truth: np.ndarray, centre: Cell, sensor_radius: int
) -> list[Cell]:
    """Copy truth into the believed map within sensor range.

    Returns only the cells whose value actually changed — re-observing terrain
    that already matched is not a replanning trigger, and treating it as one
    would make D* Lite look artificially busy.
    """
    rows, cols = believed.shape
    r0 = max(0, centre[0] - sensor_radius)
    r1 = min(rows, centre[0] + sensor_radius + 1)
    c0 = max(0, centre[1] - sensor_radius)
    c1 = min(cols, centre[1] + sensor_radius + 1)

    changed: list[Cell] = []
    for r in range(r0, r1):
        for c in range(c0, c1):
            if (r - centre[0]) ** 2 + (c - centre[1]) ** 2 > sensor_radius**2:
                continue
            if believed[r, c] != truth[r, c]:
                believed[r, c] = truth[r, c]
                changed.append((r, c))
    return changed


def simulate_traverse(
    *,
    believed_hazard: np.ndarray,
    true_hazard: np.ndarray,
    elevation: np.ndarray,
    cost_model: CostModel,
    start: Cell,
    goal: Cell,
    energy_per_meter_kwh: float,
    strategy: str = "dstar",
    sensor_radius: int = 6,
    max_steps: int = 20_000,
) -> TraverseResult:
    """Drive from start to goal, discovering terrain en route."""
    if strategy not in {"dstar", "replan"}:
        raise ValueError("strategy must be 'dstar' or 'replan'")

    # The rover plans against its own belief, which it edits as it learns.
    belief = believed_hazard.copy()
    grid = TerrainGrid(belief, elevation, cost_model)

    position = start
    path_taken = [start]
    total_distance = 0.0
    total_energy = 0.0
    replans = 0
    expansions = 0
    discovered = 0

    planner: DStarLite | None = None
    if strategy == "dstar":
        planner = DStarLite(grid, start, goal)
        planner.compute_shortest_path()
        expansions += planner.expansions

    for _ in range(max_steps):
        newly = _reveal(belief, true_hazard, position, sensor_radius)
        discovered += len(newly)

        if newly:
            replans += 1
            if strategy == "dstar":
                assert planner is not None
                before = planner.expansions
                planner.notify_cost_changes(newly)
                expansions += planner.expansions - before

        if position == goal:
            break

        # Choose the next cell.
        if strategy == "dstar":
            assert planner is not None
            planner.move_to(position)
            step = planner.next_step()
            if step is None:
                return TraverseResult(
                    strategy, False, len(path_taken) - 1, path_taken, total_distance,
                    total_energy, replans, expansions, discovered,
                    failure_reason="no traversable route from current position",
                )
        else:
            # Baseline: throw away everything and search again.
            try:
                route = plan_astar(grid, position, goal, energy_per_meter_kwh)
            except (PathNotFoundError, ValueError) as exc:
                return TraverseResult(
                    strategy, False, len(path_taken) - 1, path_taken, total_distance,
                    total_energy, replans, expansions, discovered,
                    failure_reason=str(exc),
                )
            expansions += route.metadata["nodes_expanded"]
            step = route.cells[1]

        leg_distance = grid.step_distance_m(position, step)
        grade = grid.grade(position, step)
        total_distance += leg_distance
        total_energy += cost_model.step_energy_kwh(leg_distance, grade, energy_per_meter_kwh)

        position = step
        path_taken.append(position)
    else:
        return TraverseResult(
            strategy, False, len(path_taken) - 1, path_taken, total_distance,
            total_energy, replans, expansions, discovered,
            failure_reason=f"exceeded {max_steps} steps",
        )

    return TraverseResult(
        strategy=strategy,
        reached_goal=True,
        steps=len(path_taken) - 1,
        path_taken=path_taken,
        total_distance_m=total_distance,
        total_energy_kwh=total_energy,
        replans=replans,
        total_expansions=expansions,
        cells_discovered=discovered,
        metadata={
            "sensor_radius_cells": sensor_radius,
            "sensor_radius_m": round(sensor_radius * cost_model.meters_per_cell, 2),
            "cost_model": cost_model.as_dict(),
        },
    )


def compare_strategies(
    *,
    believed_hazard: np.ndarray,
    true_hazard: np.ndarray,
    elevation: np.ndarray,
    cost_model: CostModel,
    start: Cell,
    goal: Cell,
    energy_per_meter_kwh: float,
    sensor_radius: int = 6,
) -> dict:
    """Run both strategies on an identical scenario and diff them."""
    common = {
        "believed_hazard": believed_hazard,
        "true_hazard": true_hazard,
        "elevation": elevation,
        "cost_model": cost_model,
        "start": start,
        "goal": goal,
        "energy_per_meter_kwh": energy_per_meter_kwh,
        "sensor_radius": sensor_radius,
    }
    incremental = simulate_traverse(**common, strategy="dstar")
    baseline = simulate_traverse(**common, strategy="replan")

    saved = (
        1.0 - incremental.total_expansions / baseline.total_expansions
        if baseline.total_expansions
        else 0.0
    )
    return {
        "dstar": incremental,
        "replan": baseline,
        "same_route": incremental.path_taken == baseline.path_taken,
        "expansion_reduction": saved,
        "distance_delta_m": abs(incremental.total_distance_m - baseline.total_distance_m),
        "both_reached_goal": incremental.reached_goal and baseline.reached_goal,
    }


def summarise(result: TraverseResult) -> dict:
    """JSON-safe view for the API and the structured report context."""
    return {
        "strategy": result.strategy,
        "reached_goal": result.reached_goal,
        "steps": result.steps,
        "total_distance_m": round(result.total_distance_m, 3),
        "total_energy_kwh": round(result.total_energy_kwh, 6),
        "replans": result.replans,
        "total_nodes_expanded": result.total_expansions,
        "cells_discovered": result.cells_discovered,
        "failure_reason": result.failure_reason,
        **({"waypoints": [{"row": r, "col": c} for r, c in result.path_taken]}
           if len(result.path_taken) <= 2000 else {}),
        **result.metadata,
    }


__all__ = [
    "TraverseResult",
    "compare_strategies",
    "hidden_obstacle_map",
    "simulate_traverse",
    "summarise",
]
