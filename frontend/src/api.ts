export const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

export const DISCLAIMER =
  "Simulated linear-elastic candidate under the stated assumptions. Not a certified, physically tested, or guaranteed-safe design.";

export type PreviewMesh = {
  scalar_name: string;
  scalar_unit: string;
  unit_length: string;
  positions_mm: number[][];
  triangles: number[];
  nodal_von_mises_mpa: number[];
  surface_min_mpa: number;
  surface_max_mpa: number;
  stored_iteration_count: number;
};

export type JobResults = {
  disclaimer?: string;
  decision_metric?: string | null;
  estimated_safety_factor?: number | null;
  max_nodal_von_mises_mpa?: number | null;
  element_size_mm?: number;
  youngs_modulus_mpa?: number;
  poissons_ratio?: number;
  material_note?: string;
  load_model?: string;
  model?: string;
};

export type JobStatus = {
  job_id: string;
  status: string;
  failure_code: string | null;
};

export function failureCode(payload: unknown): string {
  if (!payload || typeof payload !== "object") {
    return "request_invalid";
  }
  const record = payload as { failure_code?: unknown; detail?: { failure_code?: unknown } };
  if (typeof record.failure_code === "string") {
    return record.failure_code;
  }
  if (typeof record.detail?.failure_code === "string") {
    return record.detail.failure_code;
  }
  return "request_invalid";
}

export async function submitJob(path: string, body: unknown): Promise<JobStatus> {
  const response = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const payload: unknown = await response.json();
  if (!response.ok) {
    throw new Error(failureCode(payload));
  }
  return payload as JobStatus;
}

export async function pollJob(jobId: string): Promise<JobStatus> {
  const response = await fetch(`${API_URL}/jobs/${jobId}`);
  return (await response.json()) as JobStatus;
}

export async function loadResults(jobId: string): Promise<JobResults> {
  const response = await fetch(`${API_URL}/jobs/${jobId}/artifacts/results`);
  return (await response.json()) as JobResults;
}

export async function loadPreview(jobId: string): Promise<PreviewMesh> {
  const response = await fetch(`${API_URL}/jobs/${jobId}/artifacts/preview`);
  if (!response.ok) {
    const payload: unknown = await response.json();
    throw new Error(failureCode(payload));
  }
  return (await response.json()) as PreviewMesh;
}
