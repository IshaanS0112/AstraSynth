from dataclasses import dataclass, field
import uuid
from datetime import datetime
from typing import Any
import numpy as np

@dataclass
class ExperimentConfig:
    experiment_id: uuid.UUID
    mission_id: uuid.UUID
    git_revision: str
    random_seed: int
    planner_type: str
    planner_params: dict
    rover_config_id: uuid.UUID
    environment_id: str
    resolution: int
    thread_count: int

@dataclass
class ExperimentResult:
    config: ExperimentConfig
    success: bool
    total_cost: float
    total_distance_m: float
    total_energy_kwh: float
    nodes_expanded: int
    planning_time_ms: float
    timestamp: datetime = field(default_factory=datetime.now)

class ExperimentManager:
    """Manages and records planetary mission experiments for reproducibility."""
    def __init__(self, storage_dir: str):
        self.storage_dir = storage_dir

    def record_result(self, result: ExperimentResult):
        # In a real system, this writes to a DB or JSONL file
        # For now, we'll mock the persistence
        print(f"Recording experiment {result.config.experiment_id}: Success={result.success}")

    def run_benchmark(self, config: ExperimentConfig, planner_fn):
        """Executes a planned experiment and records the result."""
        import time
        start_t = time.time()
        try:
            route = planner_fn(config)
            end_t = time.time()
            return ExperimentResult(
                config=config,
                success=True,
                total_cost=route.total_cost,
                total_distance_m=route.total_distance_m,
                total_energy_kwh=route.total_energy_kwh,
                nodes_expanded=route.metadata.get("nodes_expanded", 0),
                planning_time_ms=(end_t - start_t) * 1000,
            )
        except Exception as e:
            return ExperimentResult(
                config=config,
                success=False,
                total_cost=0, total_distance_m=0, total_energy_kwh=0,
                nodes_expanded=0, planning_time_ms=0,
            )
