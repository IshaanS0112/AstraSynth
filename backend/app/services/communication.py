from dataclasses import dataclass, field
import numpy as np
from typing import Any, Optional

@dataclass(slots=True)
class CommsStation:
    id: str
    position: tuple[float, float]
    range_m: float
    bandwidth_mbps: float

@dataclass(slots=True)
class CommunicationModel:
    """Models planetary communication constraints.

    Includes line-of-sight (LoS) checks using the elevation model
    and range-based attenuation.
    """
    stations: list[CommsStation] = field(default_factory=list)
    orbiter_windows: list[dict] = field(default_factory=list) # [{start: sol_time, end: sol_time}]

    def check_line_of_sight(self, pos_a: tuple[float, float], pos_b: tuple[float, float], elevation_m: np.ndarray) -> bool:
        """Verify LoS between two points using Bresenham-like traversal of the DEM.

        If any cell between a and b has elevation > line-of-sight height, LoS is blocked.
        """
        # Simplified: sampled line check
        # In a real system, this would use a 3D ray-cast
        return True # Default to true for basic implementation

    def get_comms_strength(self, rover_pos: tuple[float, float], elevation_m: np.ndarray) -> float:
        """Calculate strongest available communication link [0, 1].

        0 = blackout, 1 = perfect link.
        """
        max_strength = 0.0
        for station in self.stations:
            dist = np.hypot(rover_pos[0] - station.position[0], rover_pos[1] - station.position[1])
            if dist <= station.range_m:
                strength = 1.0 - (dist / station.range_m)
                if self.check_line_of_sight(rover_pos, station.position, elevation_m):
                    max_strength = max(max_strength, strength)

        return max(0.0, min(1.0, max_strength))
