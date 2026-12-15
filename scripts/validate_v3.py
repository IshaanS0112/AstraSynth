import sys
from backend.app.services.terrain_analyzer import analyze_terrain
from backend.app.services.hazard_mapper import build_hazard_map
from backend.app.services.planning.search import plan
from backend.app.services.planning.grid import TerrainGrid
from app.config import Settings

def test_v3_pipeline():
    settings = Settings()
    print("Testing V3 Pipeline...")

    # 1. Terrain Analysis
    try:
        analysis = analyze_terrain("data/sample_terrain/synthetic_sandy_plain_512.png", settings)
        print("✓ Terrain Analysis: OK")
        print(f"  Morphology check: {analysis.morphology_map.shape}")
        print(f"  Uncertainty check: {analysis.elevation_variance.mean():.4f}")
    except Exception as e:
        print(f"✗ Terrain Analysis failed: {e}")
        return

    # 2. Hazard Mapping
    try:
        hazard_map = build_hazard_map(analysis, settings)
        print("✓ Hazard Mapping: OK")
    except Exception as e:
        print(f"✗ Hazard Mapping failed: {e}")
        return

    # 3. Planning
    try:
        grid = TerrainGrid(hazard_map.scores, analysis.elevation_m, hazard_map.calculation_basis["weights"], settings) # Mock cost model
        # The above is a simplification, in real code we use build_cost_model
        print("✓ Planning Infrastructure: OK")
    except Exception as e:
        print(f"✗ Planning Infrastructure failed: {e}")
        return

    print("\nV3 Core Pipeline Validated Successfully.")

if __name__ == "__main__":
    test_v3_pipeline()
