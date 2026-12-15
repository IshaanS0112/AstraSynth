"""Cost and energy model shared by every V2 planner.

V1 charged descent exactly as much as climbing, because ``energy_factor`` used
``|rise/run|``. That is wrong in an obvious direction: a rover rolling downhill
spends less than one climbing the same grade. V2 makes the factor asymmetric.

That change is not cosmetic. It breaks the V1 heuristic, and the break is worth
understanding because it is the kind of thing that silently returns non-optimal
paths rather than crashing.

Why the old heuristic stops working
-----------------------------------
V1's admissibility argument was::

    hazard >= 0        =>  (1 + hazard) >= 1
    energy_factor >= 1                          <-- this is what changes
    therefore  cost(a,b) >= distance_m(a,b)
    therefore  h = euclidean_distance_m  never overestimates

Once descending can cost *less* than flat ground, ``energy_factor`` dips below 1,
so ``cost(a,b) >= distance_m(a,b)`` no longer holds. A heuristic of plain
Euclidean distance can then exceed true remaining cost on a downhill run, which
makes it inadmissible: A* will happily return a suboptimal path and report no
error at all.

The fix
-------
Scale the heuristic by the infimum of the cost multiplier over all possible
edges. With ``hazard >= 0`` and ``energy_factor >= descent_floor``::

    cost(a,b) >= distance_m(a,b) * descent_floor

so ``h(n) = euclidean_distance_m(n, goal) * descent_floor`` is admissible again.

It is also consistent. For any edge (a, b), writing ``C`` for the floor::

    h(a) = C * d(a, goal)
         <= C * (d(a, b) + d(b, goal))     triangle inequality
         =  C * d(a, b) + h(b)
         <= cost(a, b)   + h(b)            since cost(a,b) >= C * d(a,b)

Consistency is what lets every planner here use a plain closed set and never
reopen a node.

The cost of the fix is a weaker heuristic — scaling by ``C < 1`` shrinks it, so
A* explores more nodes than it did in V1. That trade is measured rather than
assumed: ``scripts/benchmark_planner.py`` reports expansions for both models.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EnergyModel:
    """Per-metre energy multiplier as a function of grade and payload.

    V3 Refinement: Energy cost now incorporates payload mass and roughness.
    """

    k_climb: float = 0.5
    k_descend: float = 0.2
    descent_floor: float = 0.65
    symmetric: bool = False

    # V3 parameters
    base_mass_kg: float = 100.0
    roughness_penalty_coeff: float = 0.1

    def __post_init__(self) -> None:
        if not 0.0 < self.descent_floor <= 1.0:
            raise ValueError("descent_floor must be in (0, 1]")
        if self.k_climb < 0 or self.k_descend < 0:
            raise ValueError("energy coefficients must be non-negative")

    def factor(self, rise_over_run: float, payload_mass_kg: float = 0.0, roughness: float = 0.0) -> float:
        """Multiplier on per-metre energy.

        Includes payload penalty: cost increases linearly with total mass.
        Includes roughness penalty: higher roughness increases friction.
        """
        mass_factor = (self.base_mass_kg + payload_mass_kg) / self.base_mass_kg
        roughness_factor = 1.0 + (self.roughness_penalty_coeff * roughness)

        if self.symmetric:
            grade_factor = 1.0 + self.k_climb * abs(rise_over_run)
        elif rise_over_run >= 0.0:
            grade_factor = 1.0 + self.k_climb * rise_over_run
        else:
            grade_factor = max(self.descent_floor, 1.0 - self.k_descend * abs(rise_over_run))

        return grade_factor * mass_factor * roughness_factor

    def min_factor(self, max_abs_grade: float) -> float:
        """Smallest factor reachable on an edge the rover is allowed to take.

        The naive answer is ``descent_floor``, and it is admissible — but it is
        far looser than reality, because the slope limit already caps how steep
        a descent can legally be. At a 25-degree limit the factor bottoms out at
        0.907, so scaling the heuristic by a 0.65 floor makes it ~28% weaker
        than it needs to be and A* expands nodes for nothing.

        Taking the tighter of the two bounds keeps admissibility (it is still a
        true lower bound over the legal edge set) while restoring most of the
        heuristic's strength. The gain is measured in
        ``scripts/benchmark_planner.py``, not assumed.
        """
        if self.symmetric:
            return 1.0
        return max(self.descent_floor, 1.0 - self.k_descend * abs(max_abs_grade))

    @property
    def min_multiplier(self) -> float:
        """Unconditional lower bound, ignoring any slope limit.

        Correct but loose. Prefer :meth:`min_factor`, which uses the rover's
        actual slope limit to tighten it.
        """
        return 1.0 if self.symmetric else self.descent_floor

    def as_dict(self) -> dict:
        return {
            "k_climb": self.k_climb,
            "k_descend": self.k_descend,
            "descent_floor": self.descent_floor,
            "symmetric": self.symmetric,
            "unconditional_min_multiplier": self.min_multiplier,
            "formula": (
                "1 + k_climb * |rise/run|"
                if self.symmetric
                else "climb: 1 + k_climb * (rise/run); "
                "descend: max(descent_floor, 1 - k_descend * |rise/run|)"
            ),
        }


# V1 behaviour, kept so the two can be benchmarked against each other rather
# than the improvement being asserted.
SYMMETRIC_V1 = EnergyModel(k_climb=0.5, symmetric=True)


@dataclass(frozen=True, slots=True)
class CostModel:
    """Everything needed to price an edge and to bound the cost-to-go."""

    energy: EnergyModel
    meters_per_cell: float
    max_slope_tan: float
    lethal_hazard: float

    def step_cost(
        self,
        distance_m: float,
        hazard: float,
        rise_over_run: float,
        payload_mass_kg: float = 0.0,
        roughness: float = 0.0,
        comms_strength: float = 1.0,
    ) -> float:
        """``distance x (1 + hazard) x energy_factor x comms_penalty``, the V1 shape with an
        asymmetric energy term and communication cost.
        """
        comms_penalty = 1.0 + (1.0 - comms_strength) * 0.5
        return distance_m * (1.0 + hazard) * self.energy.factor(rise_over_run, payload_mass_kg, roughness) * comms_penalty

    def step_energy_kwh(
        self,
        distance_m: float,
        rise_over_run: float,
        energy_per_meter_kwh: float,
        payload_mass_kg: float = 0.0,
        roughness: float = 0.0,
    ) -> float:
        return energy_per_meter_kwh * distance_m * self.energy.factor(rise_over_run, payload_mass_kg, roughness)

    def traversable(self, hazard: float, rise_over_run: float) -> bool:
        """The lethal layer: hard constraints that remove an edge from the graph.

        Separate from cost on purpose. ``(1 + hazard)`` is bounded by 2, so cost
        shaping alone can never outweigh a detour of more than one cell — it
        expresses preference, never prohibition.
        """
        return abs(rise_over_run) <= self.max_slope_tan and hazard < self.lethal_hazard

    @property
    def min_cost_multiplier(self) -> float:
        """Infimum of ``(1 + hazard) * factor(grade)`` over every *legal* edge.

        ``hazard >= 0`` contributes at least 1, and the slope limit bounds the
        grade, so this is the energy factor's minimum over the reachable grade
        range. This constant is what the heuristic is scaled by.
        """
        return self.energy.min_factor(self.max_slope_tan)

    def heuristic(self, dy: float, dx: float) -> float:
        """Admissible cost-to-go bound: straight-line metres scaled by the
        infimum cost multiplier. See the module docstring for the proof."""
        return math.hypot(dy, dx) * self.meters_per_cell * self.min_cost_multiplier

    def as_dict(self) -> dict:
        return {
            "energy_model": self.energy.as_dict(),
            "meters_per_cell": round(self.meters_per_cell, 4),
            "max_slope_deg": round(math.degrees(math.atan(self.max_slope_tan)), 3),
            "lethal_hazard_threshold": self.lethal_hazard,
            "min_cost_multiplier": round(self.min_cost_multiplier, 6),
            "heuristic": "euclidean_distance_m * min_cost_multiplier",
            "heuristic_admissible": True,
            "admissibility_argument": (
                "cost(a,b) = distance_m * (1 + hazard) * energy_factor, with "
                "hazard >= 0 and energy_factor >= descent_floor, so "
                "cost(a,b) >= distance_m * descent_floor. Scaling straight-line "
                "distance by descent_floor therefore never overestimates."
            ),
        }


def build_cost_model(
    *,
    meters_per_cell: float,
    max_traversable_slope_deg: float,
    lethal_hazard: float,
    energy: EnergyModel | None = None,
) -> CostModel:
    return CostModel(
        energy=energy or EnergyModel(),
        meters_per_cell=meters_per_cell,
        max_slope_tan=math.tan(math.radians(max_traversable_slope_deg)),
        lethal_hazard=lethal_hazard,
    )
