"""D* Lite: incremental replanning under partial observability.

V1 planned once, before the mission, against terrain visible from orbit. A real
rover discovers things its orbital map did not show — a boulder field, a scarp,
a patch of soft regolith — and has to react without stopping to recompute the
whole route from scratch.

D* Lite (Koenig and Likhachev, 2002) is the standard answer. Two ideas carry it:

**Search backwards from the goal.** ``g(s)`` is then cost-to-*goal* rather than
cost-from-start. When the rover moves, every ``g`` value stays valid, because the
goal has not moved. A forward search would invalidate everything on each step.

**Repair, don't recompute.** Each state carries ``g`` (last computed cost-to-goal)
and ``rhs`` (a one-step-lookahead estimate). Where they disagree the state is
*locally inconsistent* and sits in the queue. A newly discovered obstacle makes a
handful of states inconsistent, and the repair propagates only as far as the
change actually reaches — usually a small neighbourhood, not the whole map.

The ``km`` trick
----------------
Heuristics are measured from the rover, which moves, so every key in the queue
would need rewriting on each step. Instead a running offset ``km`` accumulates
the heuristic distance travelled and is added to new keys. Old keys stay
comparable without being touched. This is the piece that makes the algorithm
practical, and it is the piece most implementations get subtly wrong.

Asymmetric costs
----------------
This project's edge costs are directional: ``c(a,b) != c(b,a)``, because grade
flips sign and climbing costs more than descending. The neighbour *relation* is
still symmetric on an 8-connected grid, so ``Pred(u) = Succ(u)`` as sets, but
every cost must be evaluated in the correct direction. ``rhs(u)`` looks forward
along ``u -> s'``; when ``g(u)`` changes, the states re-examined are those that
can step *into* ``u``. Getting this backwards yields paths that look plausible
and are wrong on any sloped terrain.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

from app.services.planning.grid import Cell, TerrainGrid
from app.services.belief import BeliefState

Key = tuple[float, float]
_REMOVED = object()


class _PriorityQueue:
    """Binary heap with decrease-key, via lazy deletion.

    ``heapq`` has no decrease-key. The standard fix is to leave the stale entry
    in the heap, mark it removed in a side table, and skip it on pop.
    """

    def __init__(self) -> None:
        self._heap: list[list] = []
        self._entries: dict[Cell, list] = {}
        self._counter = itertools.count()

    def __contains__(self, cell: Cell) -> bool:
        return cell in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def insert(self, cell: Cell, key: Key) -> None:
        if cell in self._entries:
            self.remove(cell)
        entry = [key, next(self._counter), cell]
        self._entries[cell] = entry
        heapq.heappush(self._heap, entry)

    def remove(self, cell: Cell) -> None:
        entry = self._entries.pop(cell, None)
        if entry is not None:
            entry[-1] = _REMOVED

    def top_key(self) -> Key:
        self._prune()
        if not self._heap:
            return (math.inf, math.inf)
        return self._heap[0][0]

    def pop(self) -> Cell:
        self._prune()
        if not self._heap:
            raise KeyError("pop from an empty priority queue")
        _, _, cell = heapq.heappop(self._heap)
        del self._entries[cell]  # type: ignore[arg-type]
        return cell  # type: ignore[return-value]

    def _prune(self) -> None:
        while self._heap and self._heap[0][-1] is _REMOVED:
            heapq.heappop(self._heap)


@dataclass
class DStarLite:
    """Incremental shortest path from a moving start to a fixed goal."""

    grid: TerrainGrid
    start: Cell
    goal: Cell
    belief: BeliefState | None = None

    g: dict[Cell, float] = field(default_factory=dict)
    rhs: dict[Cell, float] = field(default_factory=dict)
    km: float = 0.0
    expansions: int = 0
    replans: int = 0

    def __post_init__(self) -> None:
        self._queue = _PriorityQueue()
        self._last = self.start
        self.g = {}
        self.rhs = {}
        self.rhs[self.goal] = 0.0
        self._queue.insert(self.goal, self._key(self.goal))

    # --- helpers -----------------------------------------------------------

    def _g(self, cell: Cell) -> float:
        return self.g.get(cell, math.inf)

    def _rhs(self, cell: Cell) -> float:
        return self.rhs.get(cell, math.inf)

    def _h(self, cell: Cell) -> float:
        """Heuristic from the *rover* to a state. Backward search, so this is
        measured from the current start, which is why ``km`` exists."""
        return self.grid.heuristic(self.start, cell)

    def _key(self, cell: Cell) -> Key:
        best = min(self._g(cell), self._rhs(cell))
        return (best + self._h(cell) + self.km, best)

    # --- core --------------------------------------------------------------

    def _update_vertex(self, cell: Cell) -> None:
        if cell != self.goal:
            # Forward direction: cost of stepping u -> s', plus s' cost-to-goal.
            best = math.inf
            for successor in self.grid.neighbours(cell):
                cost = self.grid.edge_cost(cell, successor)
                if cost == math.inf:
                    continue
                candidate = cost + self._g(successor)
                if candidate < best:
                    best = candidate
            self.rhs[cell] = best

        if cell in self._queue:
            self._queue.remove(cell)
        if self._g(cell) != self._rhs(cell):
            self._queue.insert(cell, self._key(cell))

    def compute_shortest_path(self) -> None:
        """Repair until the rover's own state is consistent and no queued state
        could still improve it."""
        while self._queue and (
            self._queue.top_key() < self._key(self.start)
            or self._rhs(self.start) != self._g(self.start)
        ):
            old_key = self._queue.top_key()
            cell = self._queue.pop()
            self.expansions += 1
            new_key = self._key(cell)

            if old_key < new_key:
                # Key was stale because km moved on; reinsert at its true key.
                self._queue.insert(cell, new_key)
            elif self._g(cell) > self._rhs(cell):
                # Overconsistent: the cheap case. Accept the improvement and
                # tell everything that can step into this cell.
                self.g[cell] = self._rhs(cell)
                for predecessor in self.grid.neighbours(cell):
                    self._update_vertex(predecessor)
            else:
                # Underconsistent: a cost went up. Invalidate and re-derive.
                self.g[cell] = math.inf
                self._update_vertex(cell)
                for predecessor in self.grid.neighbours(cell):
                    self._update_vertex(predecessor)

    def next_step(self) -> Cell | None:
        """The rover's best next cell, or ``None`` when no route exists."""
        if self._g(self.start) == math.inf and self._rhs(self.start) == math.inf:
            return None
        best_cell = None
        best_cost = math.inf
        for successor in self.grid.neighbours(self.start):
            cost = self.grid.edge_cost(self.start, successor)
            if cost == math.inf:
                continue
            candidate = cost + self._g(successor)
            if candidate < best_cost:
                best_cost = candidate
                best_cell = successor
        return best_cell if best_cost < math.inf else None

    def move_to(self, cell: Cell) -> None:
        self.start = cell

    def notify_cost_changes(self, changed: list[Cell] | None = None, observation: np.ndarray | None = None, variance: np.ndarray | None = None, mask: np.ndarray | None = None) -> None:
        """Terrain was re-observed. Update belief and repair if cost changes significantly.

        If observation/variance/mask are provided, update the belief state first.
        """
        if self.belief and observation is not None and variance is not None and mask is not None:
            self.belief.update_belief(observation, variance, mask)
            # Identify cells where expected cost changed significantly
            # For now, we'll mark all masked cells as changed
            changed = [
                (r, c) for r in range(self.grid.shape[0])
                for c in range(self.grid.shape[1])
                if mask[r, c]
            ]

        if not changed:
            return
        self.km += self.grid.heuristic(self._last, self.start)
        self._last = self.start
        self.replans += 1

        touched: set[Cell] = set()
        for cell in changed:
            touched.add(cell)
            touched.update(self.grid.neighbours(cell))
        for cell in touched:
            self._update_vertex(cell)

        self.compute_shortest_path()

    def extract_path(self, limit: int = 100_000) -> list[Cell] | None:
        """Current best route from the rover to the goal, following ``g``."""
        path = [self.start]
        cursor = self.start
        seen = {cursor}
        while cursor != self.goal:
            if len(path) > limit:
                return None
            best_cell = None
            best_cost = math.inf
            for successor in self.grid.neighbours(cursor):
                cost = self.grid.edge_cost(cursor, successor)
                if cost == math.inf:
                    continue
                candidate = cost + self._g(successor)
                if candidate < best_cost:
                    best_cost = candidate
                    best_cell = successor
            if best_cell is None or best_cell in seen:
                return None
            path.append(best_cell)
            seen.add(best_cell)
            cursor = best_cell
        return path
