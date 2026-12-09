import { useState } from "react";
import {
  API_URL,
  DISCLAIMER,
  type JobResults,
  type PreviewMesh,
  loadPreview,
  loadResults,
  pollJob,
  submitJob,
} from "./api";
import { Viewer } from "./Viewer";

type Part = "beam" | "bracket";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function numberField(value: string): number {
  return Number(value);
}

export function App() {
  const [part, setPart] = useState<Part>("beam");
  const [length, setLength] = useState("40");
  const [width, setWidth] = useState("10");
  const [height, setHeight] = useState("10");
  const [force, setForce] = useState("100");
  const [elementSize, setElementSize] = useState("8");
  const [direction, setDirection] = useState("0, 0, -1");
  const [thickness, setThickness] = useState("5");
  const [fillet, setFillet] = useState("3");
  const [jobId, setJobId] = useState<string | null>(null);
  const [stage, setStage] = useState("idle");
  const [failure, setFailure] = useState<string | null>(null);
  const [results, setResults] = useState<JobResults | null>(null);
  const [preview, setPreview] = useState<PreviewMesh | null>(null);
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    setJobId(null);
    setFailure(null);
    setResults(null);
    setPreview(null);
    setStage("submitting");
    const vector = direction.split(",").map((part) => Number(part.trim()));
    try {
      const created =
        part === "beam"
          ? await submitJob("/jobs/beam", {
              schema_version: 1,
              length_mm: numberField(length),
              width_mm: numberField(width),
              height_mm: numberField(height),
              force_N: numberField(force),
              element_size_mm: numberField(elementSize),
              direction: vector,
            })
          : await submitJob("/jobs", {
              schema_version: 1,
              part_family: "l_bracket",
              geometry: {
                length_mm: numberField(length),
                height_mm: numberField(height),
                width_mm: numberField(width),
                thickness_mm: numberField(thickness),
                fillet_radius_mm: numberField(fillet),
                holes: [],
              },
              material_id: "aluminum_6061_t6",
              load_case: {
                type: "normal_pressure_on_face",
                face_role: "horizontal_top",
                force_N: numberField(force),
                direction: vector,
                gravity: false,
              },
              boundary_condition: {
                type: "encastre_mounting_face",
                face_role: "mounting_outer",
                dofs: [1, 2, 3],
              },
              target_safety_factor: 2,
              search: null,
            });
      setJobId(created.job_id);
      let status = created;
      while (status.status !== "completed" && status.status !== "failed") {
        setStage(status.status);
        await sleep(400);
        status = await pollJob(created.job_id);
      }
      setStage(status.status);
      if (status.status === "failed") {
        setFailure(status.failure_code ?? "solver_failed");
        return;
      }
      setResults(await loadResults(created.job_id));
      setPreview(await loadPreview(created.job_id));
    } catch (error) {
      setStage("failed");
      setFailure(error instanceof Error ? error.message : "request_invalid");
    } finally {
      setBusy(false);
    }
  }

  const disclaimer = results?.disclaimer ?? DISCLAIMER;
  const showComparison = (preview?.stored_iteration_count ?? 0) >= 2;

  return (
    <main className="min-h-screen lg:grid lg:grid-cols-[22rem_1fr]">
      <section className="space-y-4 p-4">
        <header>
          <h1 className="text-2xl font-semibold">LoadCAD</h1>
          <p className="text-sm">Local pre-MVP viewer. One job runs at a time.</p>
        </header>
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            void run();
          }}
        >
          <label className="block text-sm">
            Part
            <select
              className="mt-1 w-full rounded border border-stone-400 bg-white p-2"
              value={part}
              onChange={(event) => setPart(event.target.value as Part)}
            >
              <option value="beam">Cantilever benchmark</option>
              <option value="bracket">L-bracket</option>
            </select>
          </label>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Length, mm" value={length} onChange={setLength} />
            <Field label="Width, mm" value={width} onChange={setWidth} />
            <Field label="Height, mm" value={height} onChange={setHeight} />
            <Field label="Force, N" value={force} onChange={setForce} />
            {part === "beam" ? (
              <Field label="Element size, mm" value={elementSize} onChange={setElementSize} />
            ) : (
              <>
                <Field label="Thickness, mm" value={thickness} onChange={setThickness} />
                <Field label="Fillet, mm" value={fillet} onChange={setFillet} />
              </>
            )}
          </div>
          <label className="block text-sm">
            Direction
            <input
              className="mt-1 w-full rounded border border-stone-400 bg-white p-2"
              value={direction}
              onChange={(event) => setDirection(event.target.value)}
            />
          </label>
          <button
            className="rounded bg-stone-900 px-4 py-2 text-white disabled:opacity-50"
            type="submit"
            disabled={busy}
          >
            {busy ? "Running" : "Run job"}
          </button>
        </form>
        <p className="text-sm">
          Status: <span data-testid="status">{stage}</span>
        </p>
        {stage === "completed" && jobId ? (
          <p className="flex flex-wrap gap-4 text-sm" data-testid="downloads">
            <a href={`${API_URL}/jobs/${jobId}/artifacts/step`}>STEP file</a>
            <a href={`${API_URL}/jobs/${jobId}/artifacts/stl`}>STL file (mm)</a>
            <a href={`${API_URL}/jobs/${jobId}/artifacts/results`}>Results JSON</a>
            <a href={`${API_URL}/jobs/${jobId}/artifacts/summary`}>Results summary</a>
          </p>
        ) : null}
        {failure ? (
          <p className="text-sm" data-testid="failure-code">
            Failure code: {failure}
          </p>
        ) : null}
        <dl className="space-y-1 text-sm">
          <Row label="Stored nodal peak" value={formatMpa(results?.max_nodal_von_mises_mpa)} />
          <Row label="Decision metric" value={formatOptional(results?.decision_metric)} />
          <Row label="Safety factor" value={formatOptional(results?.estimated_safety_factor)} />
          <Row label="Element size" value={results?.element_size_mm === undefined ? "not stored" : `${results.element_size_mm} mm`} />
          <Row label="Modulus" value={results?.youngs_modulus_mpa === undefined ? "not stored" : `${results.youngs_modulus_mpa} MPa`} />
          <Row label="Poisson ratio" value={formatOptional(results?.poissons_ratio)} />
        </dl>
        {results?.material_note ? <p className="text-sm">{results.material_note}</p> : null}
        {results?.load_model ? <p className="text-sm">{results.load_model}</p> : null}
        {part === "bracket" ? (
          <p className="text-sm">The server meshes an L-bracket at 5 mm. This page cannot choose a finer size.</p>
        ) : null}
        <p className="text-sm" data-testid="disclaimer">
          {disclaimer}
        </p>
        {showComparison ? (
          <p className="text-sm" data-testid="comparison">
            Two stored iterations are available.
          </p>
        ) : (
          <p className="text-sm">A before/after view appears only when two stored iterations exist.</p>
        )}
      </section>
      <section className="min-h-80 bg-[#f6f3ec]">
        {preview ? <Viewer preview={preview} /> : <p className="p-4 text-sm">No stress plot.</p>}
      </section>
    </main>
  );
}

function Field({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="block text-sm">
      {label}
      <input
        className="mt-1 w-full rounded border border-stone-400 bg-white p-2"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function formatOptional(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "not stored";
  }
  return String(value);
}

function formatMpa(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "not stored";
  }
  return `${value} MPa`;
}
