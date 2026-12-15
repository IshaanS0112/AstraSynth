"""Grid primitives shared by every V2 planner.

Holds the terrain arrays and the cost model together, so a planner is handed one
object that can answer "what does this move cost" and "is it legal" without
each planner re-deriving the geometry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from app.services.planning.energy import CostModel
from app.services.belief import BeliefState

# 8-connected. Diagonals fall out correctly because distance is computed in
# metres rather than counted in cells.
NEIGHBOURS: tuple[tuple[int, int], ...] = (
    (-1, 0), (1, 0), (0, -1), (0, 1),
    (-1, -1), (-1, 1), (1, -1), (1, 1),
)

Cell = tuple[int, int]


@dataclass(slots=True)
class SegmentResult:
    """Outcome of traversing a straight line between two cells."""

    traversable: bool
    cost: float
    distance_m: float
    max_abs_grade: float
    max_hazard: float


@dataclass(slots=True)
class TerrainGrid:
    """Hazard + elevation over a common grid, priced by a cost model."""

    hazard: np.ndarray
    elevation: np.ndarray
    cost_model: CostModel
    belief: BeliefState | None = None
    stats: dict = field(default_factory=dict)


    def __post_init__(self) -> None:
        if self.hazard.shape != self.elevation.shape:
            raise ValueError("hazard and elevation grids must have the same shape")

    @property
    def shape(self) -> tuple[int, int]:
        return self.hazard.shape  # type: ignore[return-value]

    def in_bounds(self, cell: Cell) -> bool:
        rows, cols = self.hazard.shape
        return 0 <= cell[0] < rows and 0 <= cell[1] < cols

    def grade(self, a: Cell, b: Cell) -> float:
        """Signed rise/run between two cells. Positive is uphill."""
        run = math.hypot(b[0] - a[0], b[1] - a[1]) * self.cost_model.meters_per_cell
        if run == 0.0:
            return 0.0
        return float(self.elevation[b] - self.elevation[a]) / run

    def step_distance_m(self, a: Cell, b: Cell) -> float:
        return math.hypot(b[0] - a[0], b[1] - a[1]) * self.cost_model.meters_per_cell

    def edge_cost(self, a: Cell, b: Cell, payload_mass_kg: float = 0.0) -> float:
        """Cost of one grid move, or ``inf`` if the lethal layer blocks it.

        ``inf`` rather than an exception because the incremental planners treat
        an untraversable edge as an ordinary infinite-cost edge, which is what
        lets D* Lite handle a newly discovered obstacle as a cost change rather
        than a special case.
        """
        grade = self.grade(a, b)

        # Use belief state if available, otherwise fallback to static hazard map
        if self.belief:
            # This is where we'd calculate E[hazard] based on current belief
            # For now, we'll just use the static map but structure it for the future
            hazard = float(self.hazard[b])
        else:
            hazard = float(self.hazard[b])

        if not self.cost_model.traversable(hazard, grade):
            return math.inf

        # We need roughness for the new energy model
        # In a real system, roughness is derived from the DEM/Belief
        # For now, we'll use a placeholder or pull from a (not yet existing) roughness map
        roughness = 0.0

        return self.cost_model.step_cost(self.step_distance_m(a, b), hazard, grade, payload_mass_kg, roughness)

    def neighbours(self, cell: Cell) -> list[Cell]:
        rows, cols = self.hazard.shape
        out = []
        for dr, dc in NEIGHBOURS:
            nr, nc = cell[0] + dr, cell[1] + dc
            if 0 <= nr < rows and 0 <= nc < cols:
                out.append((nr, nc))
        return out

    def heuristic(self, a: Cell, b: Cell) -> float:
        return self.cost_model.heuristic(a[0] - b[0], a[1] - b[1])

    # --- any-angle support -------------------------------------------------

    def supercover_line(self, a: Cell, b: Cell) -> list[Cell]:
        """Every cell a straight segment passes through, endpoints included.

        Plain Bresenham is not enough for traversability checking: it draws a
        thin line and can slip diagonally between two blocked cells that a
        physical rover could not pass. The supercover variant includes both
        cells at a diagonal crossing, so a diagonal gap reads as blocked.
        """
        (r0, c0), (r1, c1) = a, b
        dr, dc = abs(r1 - r0), abs(c1 - c0)
        sr = 1 if r1 > r0 else -1
        sc = 1 if c1 > c0 else -1
        r, c = r0, c0
        cells = [(r, c)]

        if dc >= dr:
            err = 2 * dr - dc
            for _ in range(dc):
                if err > 0:
                    # Diagonal move: include the orthogonal neighbour too.
                    cells.append((r + sr, c))
                    r += sr
                    err -= 2 * dc
                c += sc
                err += 2 * dr
                cells.append((r, c))
        else:
            err = 2 * dc - dr
            for _ in range(dr):
                if err > 0:
                    cells.append((r, c + sc))
                    c += sc
                    err -= 2 * dr
                r += sr
                err += 2 * dc
                cells.append((r, c))
        return cells

    def segment(self, a: Cell, b: Cell, payload_mass_kg: float = 0.0) -> SegmentResult:
        """Price a straight line between two arbitrary cells.

        Two different geometries are needed here and conflating them is a real
        bug, not a rounding detail:

        * **Traversability** is checked over the *supercover* cells — every cell
          the line touches, including both cells at a diagonal crossing, so the
          line cannot squeeze between two blocked cells.
        * **Distance** is the true Euclidean length of the segment. Walking the
          supercover cells and summing step distances would decompose a diagonal
          into two orthogonal moves and report a length of 2 where the real
          answer is sqrt(2).

        A single grid step is handled by the direct edge computation rather than
        by sampling, so A* prices its moves exactly and Theta* reduces to A*
        when no shortcut is taken.
        """
        if not self.in_bounds(a) or not self.in_bounds(b):
            return SegmentResult(False, math.inf, 0.0, math.inf, 1.0)
        if a == b:
            return SegmentResult(True, 0.0, 0.0, 0.0, float(self.hazard[a]))

        chebyshev = max(abs(b[0] - a[0]), abs(b[1] - a[1]))

        # Adjacent cells: exactly one grid move. Use the edge cost directly so
        # the A* path and the route it is turned into agree to the last bit.
        if chebyshev == 1:
            grade = self.grade(a, b)
            hazard = float(self.hazard[b])
            if not self.cost_model.traversable(hazard, grade):
                return SegmentResult(False, math.inf, 0.0, abs(grade), hazard)
            distance = self.step_distance_m(a, b)
            return SegmentResult(
                True,
                self.cost_model.step_cost(distance, hazard, grade, payload_mass_kg, 0.0),
                distance,
                abs(grade),
                hazard,
            )

        # Longer shortcut: reject on any touched cell, then integrate.
        max_hazard = float(self.hazard[a])
        for cell in self.supercover_line(a, b):
            hazard = float(self.hazard[cell])
            max_hazard = max(max_hazard, hazard)
            if hazard >= self.cost_model.lethal_hazard:
                return SegmentResult(False, math.inf, 0.0, 0.0, max_hazard)

        total_distance = self.step_distance_m(a, b)
        samples = chebyshev  # roughly one sample per cell of extent
        total_cost = 0.0
        max_grade = 0.0
        previous_point = (float(a[0]), float(a[1]))

        for index in range(1, samples + 1):
            t = index / samples
            point = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            run = math.hypot(point[0] - previous_point[0], point[1] - previous_point[1])
            run_m = run * self.cost_model.meters_per_cell
            cell = (int(round(point[0])), int(round(point[1])))
            previous_cell = (int(round(previous_point[0])), int(round(previous_point[1])))
            rise = float(self.elevation[cell] - self.elevation[previous_cell])
            grade = rise / run_m if run_m > 0 else 0.0

            # The slope limit binds on every sub-leg, not just end to end: a
            # segment whose endpoints are level can still cross a ridge.
            if abs(grade) > self.cost_model.max_slope_tan:
                return SegmentResult(False, math.inf, 0.0, abs(grade), max_hazard)

            total_cost += self.cost_model.step_cost(run_m, float(self.hazard[cell]), grade, payload_mass_kg, 0.0)
            max_grade = max(max_grade, abs(grade))
            previous_point = point

        return SegmentResult(True, total_cost, total_distance, max_grade, max_hazard)

    def line_of_sight(self, a: Cell, b: Cell) -> bool:
        return self.segment(a, b).traversable


def to_cell(point: dict, scale: float, shape: tuple[int, int]) -> Cell:
    """Image-pixel ``{x, y}`` to a clamped grid ``(row, col)``."""
    rows, cols = shape
    col = int(round(point["x"] / scale))
    row = int(round(point["y"] / scale))
    return max(0, min(rows - 1, row)), max(0, min(cols - 1, col))
