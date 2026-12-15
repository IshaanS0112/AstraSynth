import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError, api } from "../api/client";
import type {
  Mission,
  RiskReport,
  RoverConfig,
  RoverPath,
  TerrainAnalysis,
} from "../api/types";
import RiskReportView from "../components/RiskReportView";
import { MissionControl3D } from "../components/MissionControl3D";

type Busy = "analyze" | "plan" | "assess" | "report" | null;

const STAGES = ["PENDING", "ANALYZED", "PATH_PLANNED", "RISK_ASSESSED", "REPORT_GENERATED"];

export default function MissionDetail() {
  const { missionId = "" } = useParams();

  const [mission, setMission] = useState<Mission | null>(null);
  const [analysis, setAnalysis] = useState<TerrainAnalysis | null>(null);
  const [path, setPath] = useState<RoverPath | null>(null);
  const [report, setReport] = useState<RiskReport | null>(null);
  const [rovers, setRovers] = useState<RoverConfig[]>([]);
  const [activeLayer, setActiveLayer] = useState("Elevation");

  const [start, setStart] = useState<{ x: number; y: number }>(null);
  const [end, setEnd] = useState<{ x: number; y: number }>(null);
  const [pickMode, setPickMode] = useState<"start" | "end" | null>(null);
  const [roverId, setRoverId] = useState("");
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    const [missionData, roverList] = await Promise.all([
      api.getMission(missionId),
      api.listRoverConfigs(),
    ]);
    setMission(missionData);
    setRovers(roverList);
    setRoverId((current) => current || roverList[0]?.id || "");

    const optional = async <T,>(loader: () => Promise<T>): Promise<T | null> => {
      try {
        return await loader();
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 404) return null;
        throw caught;
      }
    };

    setAnalysis(await optional(() => api.getTerrainAnalysis(missionId)));
    const existingPath = await optional(() => api.getPath(missionId));
    setPath(existingPath);
    if (existingPath) {
      setStart(existingPath.start_point);
      setEnd(existingPath.end_point);
    }
    setReport(await optional(() => api.getRiskReport(missionId)));
  }, [missionId]);

  useEffect(() => {
    loadAll().catch((caught) => setError(String(caught.message ?? caught)));
  }, [loadAll]);

  const run = async (stage: Busy, action: () => Promise<void>) => {
    setBusy(stage);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  };

  const handlePick = (point: { x: number; y: number }) => {
    if (pickMode === "start") setStart(point);
    if (pickMode === "end") setEnd(point);
    setPickMode(null);
  };

  if (error && !mission) {
    return <div className="p-6 text-sm text-rose-400">{error}</div>;
  }
  if (!mission) {
    return <div className="p-6 text-sm text-slate-500">Loading mission…</div>;
  }

  const stageIndex = STAGES.indexOf(mission.status);

  return (
    <div className="flex h-screen w-full overflow-hidden bg-zinc-950 text-slate-200">
      {/* Sidebar - Mission Control */}
      <aside className="w-96 border-r border-zinc-800 bg-zinc-900 flex flex-col overflow-y-auto">
        <div className="p-4 border-b border-zinc-800">
          <Link to="/" className="text-xs text-slate-500 hover:text-accent">
            ← all missions
          </Link>
          <h1 className="text-lg font-bold text-slate-100">{mission.name}</h1>
          <p className="text-xs text-slate-500">
            {mission.terrain_source || "source unspecified"} · {analysis?.terrain_classification ?? "unclassified"}
          </p>
          <div className="mt-3 flex items-center gap-1.5">
            {STAGES.map((stage, index) => (
              <div
                key={stage}
                title={stage}
                className={`h-1 w-full rounded-full ${
                  index <= stageIndex ? "bg-accent" : "bg-zinc-800"
                }`}
              />
            ))}
          </div>
        </div>

        <div className="p-4 space-y-6">
          {error && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
              {error}
            </div>
          )}

          <section className="space-y-3">
            <h2 className="text-xs uppercase tracking-widest text-slate-500 font-semibold">1 · Terrain</h2>
            <button
              className="btn-primary w-full text-xs"
              disabled={busy !== null}
              onClick={() =>
                run("analyze", async () => {
                  setAnalysis(await api.analyzeTerrain(missionId));
                  setMission(await api.getMission(missionId));
                })
              }
            >
              {busy === "analyze" ? "Analysing…" : analysis ? "Re-run analysis" : "Analyse terrain"}
            </button>
            {analysis?.analysis_metadata && (
              <div className="grid grid-cols-2 gap-2">
                <Metric label="Mean slope" value={`${analysis.analysis_metadata.slope?.mean_deg}°`} />
                <Metric label="Max slope" value={`${analysis.analysis_metadata.slope?.max_deg}°`} />
                <Metric label="Obstacles" value={`${analysis.analysis_metadata.obstacle_count}`} />
                <Metric label="Mean hazard" value={`${analysis.analysis_metadata.hazard_calculation_basis?.aggregate?.mean_hazard}`} />
              </div>
            )}
          </section>

          <section className="space-y-3">
            <h2 className="text-xs uppercase tracking-widest text-slate-500 font-semibold">2 · Navigation</h2>
            <div className="grid grid-cols-2 gap-2">
              <button
                className={`btn-ghost text-xs ${pickMode === "start" ? "border-accent text-accent" : ""}`}
                onClick={() => setPickMode(pickMode === "start" ? null : "start")}
                disabled={!analysis}
              >
                {start ? `Start ${start.x},${start.y}` : "Set start"}
              </button>
              <button
                className={`btn-ghost text-xs ${pickMode === "end" ? "border-accent text-accent" : ""}`}
                onClick={() => setPickMode(pickMode === "end" ? null : "end")}
                disabled={!analysis}
              >
                {end ? `Goal ${end.x},${end.y}` : "Set goal"}
              </button>
            </div>
            <select
              className="field text-xs w-full"
              value={roverId}
              onChange={(event) => setRoverId(event.target.value)}
            >
              {rovers.map((rover) => (
                <option key={rover.id} value={rover.id}>
                  {rover.name} ({rover.battery_capacity_kwh} kWh)
                </option>
              ))}
            </select>
            <button
              className="btn-primary w-full text-xs"
              disabled={!analysis || !start || !end || !roverId || busy !== null}
              onClick={() =>
                run("plan", async () => {
                  setPath(await api.planPath(missionId, { start: start!, end: end!, rover_config_id: roverId }));
                  setMission(await api.getMission(missionId));
                })
              }
            >
              {busy === "plan" ? "Planning…" : "Plan path (A*)"}
            </button>
          </section>

          <section className="space-y-3">
            <h2 className="text-xs uppercase tracking-widest text-slate-500 font-semibold">3 · Risk</h2>
            <button
              className="btn-primary w-full text-xs"
              disabled={!path || busy !== null}
              onClick={() =>
                run("assess", async () => {
                  setReport(await api.assessRisk(missionId));
                  setMission(await api.getMission(missionId));
                })
              }
            >
              {busy === "assess" ? "Assessing…" : "Assess mission risk"}
            </button>
          </section>
        </div>
      </aside>

      <main className="flex-1 relative flex flex-col overflow-hidden">
        <div className="flex-1 relative">
          <MissionControl3D
            terrainData={analysis}
            rovers={rovers}
            plannedPaths={[path].filter(Boolean)}
            activeLayer={activeLayer}
          />

          <div className="absolute top-4 right-4 flex flex-col gap-2">
            {["Elevation", "Slope", "Hazard", "Uncertainty", "Comms"].map(layer => (
              <button
                key={layer}
                onClick={() => setActiveLayer(layer)}
                className={`px-3 py-1 text-xs rounded border ${
                  activeLayer === layer ? "bg-accent border-accent text-zinc-900" : "bg-zinc-900/80 border-zinc-700 text-zinc-400"
                }`}
              >
                {layer}
              </button>
            ))}
          </div>
        </div>

        <div className="h-1/3 border-t border-zinc-800 bg-zinc-950 overflow-y-auto p-4">
          {report && (
            <RiskReportView
              report={report}
              generating={busy === "report"}
              onGenerateNarrative={() =>
                run("report", async () => {
                  setReport(await api.generateReport(missionId));
                  setMission(await api.getMission(missionId));
                })
              }
            />
          )}
        </div>
      </main>
    </div>
  );
}

function Metric({ label, value, wide }: { label: string; value: string; wide?: boolean }) {
  return (
    <div className={`rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 ${wide ? "col-span-2" : ""}`}>
      <dt className="text-[10px] uppercase tracking-wider text-slate-500">{label}</dt>
      <dd className="font-mono text-xs text-slate-200">{value}</dd>
    </div>
  );
}
