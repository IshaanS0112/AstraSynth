"""Conflict-Based Search: collision-free routes for several rovers.

Planning each rover independently and hoping is not a plan — two of them will
occupy the same cell, or swap through each other, and on real hardware that is
a collision. Searching the joint state space instead is correct but the branching
factor is 8^n, which is hopeless past two or three rovers.

CBS (Sharon et al., 2015) sits between the two, with a two-level search:

**Low level** plans one rover at a time with space-time A*, respecting a set of
constraints of the form "agent *i* may not be in cell *v* at time *t*".

**High level** searches a binary *constraint tree*. Plan everyone, look for the
first conflict, and branch: one child forbids agent *i* from that cell at that
time, the other forbids agent *j*. Only the constrained agent is replanned. Both
children are still admissible, so expanding the cheapest leaf first yields an
optimal solution.

CBS is optimal and complete for solvable instances. It is also worst-case
exponential in the number of conflicts — which is a property of the problem, not
the implementation, and why ``max_expansions`` exists.

Time discretisation
-------------------
Conflicts need a shared clock, so one grid move is one timestep and all rovers
move at the same rate. That is the standard MAPF formulation, and it is a real
simplification here: this project's edge *costs* vary with hazard and grade, so
a rover crossing rough ground would in reality take longer than one crossing a
plain. The search still minimises true cost — only the collision clock is
uniform. Modelling that properly needs continuous-time CBS, which is noted as
out of scope rather than quietly ignored.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

from app.services.planning.grid import Cell, TerrainGrid

TimedCell = tuple[Cell, int]


@dataclass(frozen=True, slots=True)
class VertexConstraint:
    """Agent may not occupy ``cell`` at ``time``."""

    agent: int
    cell: Cell
    time: int


@dataclass(frozen=True, slots=True)
class EdgeConstraint:
    """Agent may not traverse ``frm -> to`` arriving at ``time``.

    Needed because two rovers can swap places without ever sharing a cell: at
    time t agent A is at u and B at v, at t+1 A is at v and B at u. No vertex
    conflict, but they drove through each other.
    """

    agent: int
    frm: Cell
    to: Cell
    time: int


Constraint = VertexConstraint | EdgeConstraint


@dataclass(slots=True)
class AgentSpec:
    agent_id: int
    start: Cell
    goal: Cell
    rover_config_id: uuid.UUID
    name: str = ""


@dataclass(slots=True)
class Conflict:
    kind: str  # "vertex" | "edge"
    agent_a: int
    agent_b: int
    time: int
    cell: Cell
    other_cell: Cell | None = None

    def as_dict(self) -> dict:
        out = {
            "kind": self.kind,
            "agents": [self.agent_a, self.agent_b],
            "time": self.time,
            "cell": {"row": self.cell[0], "col": self.cell[1]},
        }
        if self.other_cell is not None:
            out["other_cell"] = {"row": self.other_cell[0], "col": self.other_cell[1]}
        return out


@dataclass(slots=True)
class CBSSolution:
    paths: dict[int, list[Cell]]
    costs: dict[int, float]
    total_cost: float
    high_level_expansions: int
    low_level_calls: int
    conflicts_resolved: int
    makespan: int
    metadata: dict = field(default_factory=dict)


class NoSolutionError(RuntimeError):
    """No collision-free assignment exists, or the search budget ran out."""


# --- low level -------------------------------------------------------------


def space_time_astar(
    grid: TerrainGrid,
    start: Cell,
    goal: Cell,
    constraints: list[Constraint],
    agent_id: int,
    *,
    wait_cost_per_step: float,
    max_time: int,
    payload_mass_kg: float = 0.0,
) -> tuple[list[Cell], float]:
    """A* over ``(cell, time)`` honouring this agent's constraints.

    Waiting is a legal move and is charged ``wait_cost_per_step``. Free waiting
    would let CBS resolve every conflict by stalling, which is both unrealistic
    (an idling rover still draws power) and degenerate as a search.
    """
    vertex_blocked: set[TimedCell] = {
        (c.cell, c.time) for c in constraints
        if isinstance(c, VertexConstraint) and c.agent == agent_id
    }
    edge_blocked: set[tuple[Cell, Cell, int]] = {
        (c.frm, c.to, c.time) for c in constraints
        if isinstance(c, EdgeConstraint) and c.agent == agent_id
    }

    # After arriving, an agent still occupies its goal. It must therefore stay
    # past the last moment anyone is forbidden to be there, or the "solution"
    # would park it on top of a later constraint.
    last_constrained = max(
        (c.time for c in constraints
         if getattr(c, "agent", None) == agent_id and getattr(c, "cell", None) == goal),
        default=0,
    )

    def h(cell: Cell) -> float:
        return grid.heuristic(cell, goal)

    counter = itertools.count()
    open_heap: list[tuple[float, int, TimedCell]] = [(h(start), next(counter), (start, 0))]
    g: dict[TimedCell, float] = {(start, 0): 0.0}
    parent: dict[TimedCell, TimedCell] = {}
    closed: set[TimedCell] = set()

    while open_heap:
        _, _, state = heapq.heappop(open_heap)
        if state in closed:
            continue
        closed.add(state)
        cell, time = state

        if cell == goal and time >= last_constrained:
            path = [cell]
            cursor = state
            while cursor in parent:
                cursor = parent[cursor]
                path.append(cursor[0])
            path.reverse()
            return path, g[state]

        if time >= max_time:
            continue

        # Candidate moves: every neighbour, plus staying put.
        for successor in [*grid.neighbours(cell), cell]:
            step_time = time + 1
            if (successor, step_time) in vertex_blocked:
                continue
            if (cell, successor, step_time) in edge_blocked:
                continue

            if successor == cell:
                step_cost = wait_cost_per_step
            else:
                step_cost = grid.edge_cost(cell, successor, payload_mass_kg=payload_mass_kg)
                if step_cost == math.inf:
                    continue

            next_state = (successor, step_time)
            tentative = g[state] + step_cost
            if tentative < g.get(next_state, math.inf):
                g[next_state] = tentative
                parent[next_state] = state
                heapq.heappush(open_heap, (tentative + h(successor), next(counter), next_state))

    raise NoSolutionError(
        f"agent {agent_id}: no space-time path from {start} to {goal} within {max_time} steps"
    )


# --- conflict detection ----------------------------------------------------


def _at(path: list[Cell], time: int) -> Cell:
    """Where an agent is at ``time``; it holds its goal after arriving."""
    return path[time] if time < len(path) else path[-1]


def find_first_conflict(paths: dict[int, list[Cell]]) -> Conflict | None:
    """Earliest conflict between any pair, or ``None``.

    Earliest-first matters: resolving the first conflict often removes later
    ones for free, so branching on a late conflict wastes high-level nodes.
    """
    agents = sorted(paths)
    horizon = max(len(p) for p in paths.values())

    for time in range(horizon):
        for i in range(len(agents)):
            for j in range(i + 1, len(agents)):
                a, b = agents[i], agents[j]
                a_now, b_now = _at(paths[a], time), _at(paths[b], time)

                if a_now == b_now:
                    return Conflict("vertex", a, b, time, a_now)

                if time + 1 < horizon:
                    a_next, b_next = _at(paths[a], time + 1), _at(paths[b], time + 1)
                    if a_now == b_next and b_now == a_next:
                        return Conflict("edge", a, b, time + 1, a_now, b_now)
    return None


# --- high level ------------------------------------------------------------


@dataclass(order=True)
class _TreeNode:
    cost: float
    tiebreak: int
    constraints: list[Constraint] = field(compare=False, default_factory=list)
    paths: dict[int, list[Cell]] = field(compare=False, default_factory=dict)
    costs: dict[int, float] = field(compare=False, default_factory=dict)


def plan_multi_rover(
    grid: TerrainGrid,
    agents: list[AgentSpec],
    *,
    wait_cost_per_step: float | None = None,
    max_time: int = 512,
    max_expansions: int = 2_000,
    payload_mass_kg: float = 0.0,
) -> CBSSolution:
    """Optimal collision-free routes for every agent, or raise."""
    if not agents:
        raise ValueError("at least one agent is required")
    if len({a.agent_id for a in agents}) != len(agents):
        raise ValueError("agent ids must be unique")

    # Default idle charge: one cell of flat driving. Cheap enough that waiting
    # is a real option, expensive enough that it is not free.
    if wait_cost_per_step is None:
        wait_cost_per_step = grid.cost_model.meters_per_cell

    tiebreak = itertools.count()
    low_level_calls = 0

    root = _TreeNode(0.0, next(tiebreak))
    for agent in agents:
        path, cost = space_time_astar(
            grid, agent.start, agent.goal, [], agent.agent_id,
            wait_cost_per_step=wait_cost_per_step, max_time=max_time,
            payload_mass_kg=payload_mass_kg,
        )
        low_level_calls += 1
        root.paths[agent.agent_id] = path
        root.costs[agent.agent_id] = cost
    root.cost = sum(root.costs.values())

    open_nodes: list[_TreeNode] = [root]
    heapq.heapify(open_nodes)
    expansions = 0
    conflicts_resolved = 0

    while open_nodes:
        if expansions >= max_expansions:
            raise NoSolutionError(
                f"CBS exceeded {max_expansions} high-level expansions; "
                f"{conflicts_resolved} conflicts resolved before giving up"
            )
        node = heapq.heappop(open_nodes)
        expansions += 1

        conflict = find_first_conflict(node.paths)
        if conflict is None:
            return CBSSolution(
                paths=node.paths,
                costs=node.costs,
                total_cost=node.cost,
                high_level_expansions=expansions,
                low_level_calls=low_level_calls,
                conflicts_resolved=conflicts_resolved,
                makespan=max(len(p) for p in node.paths.values()) - 1,
                metadata={
                    "algorithm": "conflict_based_search",
                    "agents": len(agents),
                    "wait_cost_per_step": round(wait_cost_per_step, 4),
                    "time_discretisation": "one grid move per timestep",
                    "cost_model": grid.cost_model.as_dict(),
                },
            )

        conflicts_resolved += 1

        # Branch: forbid the conflicting move for one agent, then the other.
        for agent_id in (conflict.agent_a, conflict.agent_b):
            if conflict.kind == "vertex":
                extra: Constraint = VertexConstraint(agent_id, conflict.cell, conflict.time)
            else:
                # Each agent is forbidden its own direction of the swap.
                if agent_id == conflict.agent_a:
                    extra = EdgeConstraint(
                        agent_id, conflict.cell, conflict.other_cell, conflict.time
                    )
                else:
                    extra = EdgeConstraint(
                        agent_id, conflict.other_cell, conflict.cell, conflict.time
                    )

            child = _TreeNode(
                0.0,
                next(tiebreak),
                [*node.constraints, extra],
                dict(node.paths),
                dict(node.costs),
            )
            spec = next(a for a in agents if a.agent_id == agent_id)
            try:
                path, cost = space_time_astar(
                    grid, spec.start, spec.goal, child.constraints, agent_id,
                    wait_cost_per_step=wait_cost_per_step, max_time=max_time,
                    payload_mass_kg=payload_mass_kg,
                )
            except NoSolutionError:
                continue  # this branch is infeasible; the sibling may not be
            low_level_calls += 1
            child.paths[agent_id] = path
            child.costs[agent_id] = cost
            child.cost = sum(child.costs.values())
            heapq.heappush(open_nodes, child)

    raise NoSolutionError("constraint tree exhausted: no collision-free solution exists")


def summarise(solution: CBSSolution) -> dict:
    return {
        "total_cost": round(solution.total_cost, 4),
        "makespan_steps": solution.makespan,
        "high_level_expansions": solution.high_level_expansions,
        "low_level_calls": solution.low_level_calls,
        "conflicts_resolved": solution.conflicts_resolved,
        "per_agent": {
            str(agent_id): {
                "cost": round(cost, 4),
                "steps": len(solution.paths[agent_id]) - 1,
                "waypoints": [{"row": r, "col": c} for r, c in solution.paths[agent_id]],
            }
            for agent_id, cost in solution.costs.items()
        },
        **solution.metadata,
    }
