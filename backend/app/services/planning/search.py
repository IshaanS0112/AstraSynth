"""A* and Theta* over a :class:`TerrainGrid`.

Both are in one module deliberately: Theta* *is* A* with one method changed.
Keeping them in separate files would duplicate the expansion loop and make the
comparison between them a comparison of two codebases rather than of two
algorithms. Here the only difference between the two runs is a boolean.

A*        parent of a node is always the neighbour it was expanded from, so
          every path follows grid edges and turns in 45-degree increments.
Theta*    when relaxing a node, first test line of sight to the *grandparent*.
          If the straight segment is traversable and cheaper, attach the node
          to the grandparent instead. Paths then take any angle.

The Theta* shortcut is only sound because :meth:`TerrainGrid.segment` prices the
straight line properly — integrating cost cell by cell along it and applying the
traversability rule at every cell it crosses. Approximating that segment by its
Euclidean length, which is what a uniform-cost Theta* does, would let the
planner "shortcut" straight through expensive ground for free.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from app.services.planning.grid import Cell, TerrainGrid


class PathNotFoundError(RuntimeError):
    """No traversable route exists between start and goal.

    Raised when the open set empties. The message reports how many candidate
    moves each hard constraint rejected, because "no path" is far less useful
    than "no path, and the slope limit is what blocked it".
    """


@dataclass(slots=True)
class RouteNode:
    index: int
    row: int
    col: int
    hazard: float
    grade: float
    slope_deg: float
    step_distance_m: float
    step_energy_kwh: float
    cumulative_energy_kwh: float


@dataclass(slots=True)
class Route:
    nodes: list[RouteNode]
    total_cost: float
    total_distance_m: float
    total_energy_kwh: float
    metadata: dict = field(default_factory=dict)

    @property
    def cells(self) -> list[Cell]:
        return [(n.row, n.col) for n in self.nodes]

    def hazard_series(self) -> list[float]:
        return [n.hazard for n in self.nodes]


def _build_route(
    grid: TerrainGrid,
    cells: list[Cell],
    energy_per_meter_kwh: float,
    total_cost: float,
    metadata: dict,
    payload_mass_kg: float = 0.0,
) -> Route:
    """Turn a cell sequence into a priced route.

    Consecutive cells may be far apart when the planner is Theta*, so each leg
    is measured with :meth:`TerrainGrid.segment` rather than assumed to be one
    grid step. For A* the segment is a single step and this reduces to the same
    arithmetic.
    """
    nodes: list[RouteNode] = []
    cumulative_energy = 0.0
    total_distance = 0.0

    for index, cell in enumerate(cells):
        if index == 0:
            distance = grade = step_energy = 0.0
        else:
            previous = cells[index - 1]
            leg = grid.segment(previous, cell)
            distance = leg.distance_m
            grade = grid.grade(previous, cell)
            step_energy = grid.cost_model.step_energy_kwh(
                distance, grade, energy_per_meter_kwh, payload_mass_kg=payload_mass_kg
            )

        total_distance += distance
        cumulative_energy += step_energy
        nodes.append(
            RouteNode(
                index=index,
                row=cell[0],
                col=cell[1],
                hazard=round(float(grid.hazard[cell]), 4),
                grade=round(grade, 5),
                slope_deg=round(math.degrees(math.atan(grade)), 3),
                step_distance_m=round(distance, 3),
                step_energy_kwh=round(step_energy, 6),
                cumulative_energy_kwh=round(cumulative_energy, 6),
            )
        )

    # Aggregates are kept at full precision. V1 rounded them inside the domain
    # object, which meant an equality check against another planner's exact
    # value failed by ~1e-5 and looked like an algorithmic disagreement rather
    # than a display decision. Rounding belongs at the serialization boundary,
    # not in the value the planners are compared on.
    return Route(
        nodes=nodes,
        total_cost=total_cost,
        total_distance_m=total_distance,
        total_energy_kwh=cumulative_energy,
        metadata=metadata,
    )


def plan(
    grid: TerrainGrid,
    start: Cell,
    goal: Cell,
    energy_per_meter_kwh: float,
    *,
    any_angle: bool = False,
    use_heuristic: bool = True,
    payload_mass_kg: float = 0.0,
) -> Route:
    """A* (``any_angle=False``) or Theta* (``any_angle=True``).

    ``use_heuristic=False`` zeroes the heuristic, reducing the identical search
    to Dijkstra. Used by the benchmark to check that A* and Dijkstra agree on
    optimal cost, which is the empirical test that the heuristic is admissible.
    """
    if start == goal:
        raise ValueError("start and goal are the same cell")
    if not grid.in_bounds(start) or not grid.in_bounds(goal):
        raise ValueError("start and goal must lie inside the grid")

    def h(cell: Cell) -> float:
        return grid.heuristic(cell, goal) if use_heuristic else 0.0

    g: dict[Cell, float] = {start: 0.0}
    parent: dict[Cell, Cell] = {start: start}
    closed: set[Cell] = set()
    counter = 0
    open_heap: list[tuple[float, int, Cell]] = [(h(start), counter, start)]

    expanded = 0
    blocked_slope = 0
    blocked_hazard = 0
    los_checks = 0
    los_accepted = 0

    while open_heap:
        _, _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        closed.add(current)
        expanded += 1

        if current == goal:
            cells: list[Cell] = [goal]
            while cells[-1] != start:
                cells.append(parent[cells[-1]])
            cells.reverse()
            metadata = {
                "algorithm": ("theta_star" if any_angle else "a_star")
                if use_heuristic
                else "dijkstra",
                "connectivity": 8,
                "nodes_expanded": expanded,
                "moves_blocked_by_slope_limit": blocked_slope,
                "moves_blocked_by_lethal_hazard": blocked_hazard,
                "grid_shape": {"rows": grid.shape[0], "cols": grid.shape[1]},
                "waypoint_count": len(cells),
                **({"line_of_sight_checks": los_checks,
                    "line_of_sight_accepted": los_accepted} if any_angle else {}),
                "cost_model": grid.cost_model.as_dict(),
            }
            return _build_route(grid, cells, energy_per_meter_kwh, g[goal], metadata, payload_mass_kg=payload_mass_kg)

        for neighbour in grid.neighbours(current):
            if neighbour in closed:
                continue

            grade = grid.grade(current, neighbour)
            hazard = float(grid.hazard[neighbour])
            if abs(grade) > grid.cost_model.max_slope_tan:
                blocked_slope += 1
                continue
            if hazard >= grid.cost_model.lethal_hazard:
                blocked_hazard += 1
                continue

            # --- the one difference between A* and Theta* --------------------
            candidate_parent = current
            step = grid.edge_cost(current, neighbour, payload_mass_kg=payload_mass_kg)
            tentative = g[current] + step

            if any_angle:
                grandparent = parent[current]
                if grandparent != current:
                    los_checks += 1
                    leg = grid.segment(grandparent, neighbour, payload_mass_kg=payload_mass_kg)
                    if leg.traversable and g[grandparent] + leg.cost < tentative:
                        los_accepted += 1
                        candidate_parent = grandparent
                        tentative = g[grandparent] + leg.cost

            if tentative < g.get(neighbour, math.inf):
                g[neighbour] = tentative
                parent[neighbour] = candidate_parent
                counter += 1
                heapq.heappush(open_heap, (tentative + h(neighbour), counter, neighbour))

    raise PathNotFoundError(
        f"No traversable path from {start} to {goal} after expanding {expanded} nodes: "
        f"{blocked_slope} moves exceeded the slope limit and {blocked_hazard} were at "
        f"or above the lethal hazard threshold."
    )


def plan_astar(grid: TerrainGrid, start: Cell, goal: Cell, energy_per_meter_kwh: float, payload_mass_kg: float = 0.0) -> Route:
    return plan(grid, start, goal, energy_per_meter_kwh, any_angle=False, payload_mass_kg=payload_mass_kg)


def plan_theta_star(
    grid: TerrainGrid, start: Cell, goal: Cell, energy_per_meter_kwh: float, payload_mass_kg: float = 0.0
) -> Route:
    return plan(grid, start, goal, energy_per_meter_kwh, any_angle=True, payload_mass_kg=payload_mass_kg)


def plan_dijkstra(grid: TerrainGrid, start: Cell, goal: Cell, energy_per_meter_kwh: float, payload_mass_kg: float = 0.0) -> Route:
    return plan(grid, start, goal, energy_per_meter_kwh, any_angle=False, use_heuristic=False, payload_mass_kg=payload_mass_kg)
