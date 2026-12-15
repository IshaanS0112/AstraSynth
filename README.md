# AstraSynth: Planetary Mission Autonomy & Digital Mission Control

A professional research platform for planetary exploration mission planning, autonomous navigation, and mission control visualization.

[![CI](https://github.com/IshaanS0112/AstraSynth/actions/workflows/ci.yml/badge.svg)](https://github.com/IshaanS0112/AstraSynth/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/tests-90%20passing-brightgreen)](backend/tests)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.13-blue)](backend/requirements.txt)
[![License](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

`FastAPI` · `OpenCV` · `PostgreSQL` · `React + Three.js` · `Docker`

---

## Vision
AstraSynth is a digital twin for planetary missions. It shifts the focus from simple path-finding to a systemic approach to planetary autonomy: combining terrain perception, uncertainty-aware planning, and multi-objective optimization into a professional mission-control interface.

The system is designed around a strict pipeline:
**Mission Definition** $\to$ **Planetary Dataset** $\to$ **Terrain Perception** $\to$ **Hazard & Uncertainty Engine** $\to$ **Mission Planning** $\to$ **Simulation** $\to$ **Telemetry** $\to$ **Mission Control UI**.

---

## Core Capabilities

### 1. Advanced Terrain Perception
- **Morphology Detection**: Uses Laplacian analysis to identify craters, ridges, and plains.
- **Uncertainty Engine**: Models elevation variance and sensor noise, transforming the DEM from a "perfect truth" to a probabilistic belief state.
- **Decomposed Hazards**: Replaces scalar scores with hazard vectors (Slope, Roughness, Obstacle, Uncertainty) for explainable risk assessment.

### 2. Autonomous Navigation & Planning
- **Algorithmic Suite**: Implements A*, Theta*, D* Lite (incremental repair), and CBS (Conflict-Based Search) for multi-rover coordination.
- **Risk-Averse Planning**: Incorporates expected cost $\mathbb{E}[\text{cost}]$ and variance penalties to avoid highly uncertain terrain.
- **Communication-Aware**: Models orbiter visibility and relay windows, integrating communication penalties into route optimization.
- **Science Tour Planning**: Moves beyond point-to-point navigation to objective-driven tours, optimizing for scientific value under power and time constraints.

### 3. Mission Simulation & Robustness
- **Rover Digital Twins**: Stateful rover models tracking battery, orientation, and payload mass.
- **Asymmetric Energy Model**: Models the physics of planetary traverses, including asymmetric climbing/descending and payload penalties.
- **Monte Carlo Evaluation**: Runs stochastic simulations under sensor noise and terrain perturbations to calculate mission success probability.
- **Pareto Optimization**: Generates a frontier of non-dominated routes, allowing operators to trade off between energy, risk, and science yield.

### 4. Digital Mission Control
- **3D Planetary View**: Interactive WebGL visualization of the terrain, hazard heatmaps, and rover telemetry.
- **Mission Timeline**: High-level scheduling of Travel, Science, and Communication activities.
- **Real-time Telemetry**: Visualizes rover state, belief updates, and D* Lite replanning events.
- **Experiment Lab**: Reproducible benchmarking framework for comparing planners and rover configurations.

---

## System Architecture

| Layer | Component | Responsibility |
|---|---|---|
| **Perception** | `TerrainAnalyzer` | DEM $\to$ Slope, Roughness, Morphology, Uncertainty |
| **Analysis** | `HazardMapper` | Terrain $\to$ Decomposed Hazard Vectors |
| **Planning** | `RoutePlanner` | A*/Theta*/D*/CBS $\to$ Optimal/Robust Paths |
| **Execution** | `MissionSim` | Rover State $\to$ Telemetry $\to$ Belief Updates |
| **Interface** | `MissionControlUI` | 3D Visualization $\to$ Operator Control |

---

## Quick Start

> [`docs/SETUP.md`](docs/SETUP.md) has the full walkthrough.

```bash
git clone https://github.com/IshaanS0112/AstraSynth.git && cd AstraSynth

# Generate sample terrain
pip install opencv-python-headless numpy
python scripts/generate_terrain.py

# Bring up the stack
export ANTHROPIC_API_KEY=sk-...
docker compose up --build
```

- **Mission Control** $\to$ http://localhost:5173
- **API Docs** $\to$ http://localhost:8000/docs

---

## Engineering Discipline
AstraSynth prioritizes **traceability** and **determinism**:
- **No "Black Box" Safety**: AI assists in classification and narration, but deterministic safety constraints (slope limits, battery capacity) are enforced by the core engine.
- **Reproducibility**: Every experiment is recorded with its git revision and random seed.
- **Validation**: A comprehensive suite of 90+ tests verifies algorithmic optimality and API contracts.

## License
MIT — see [LICENSE](LICENSE).
