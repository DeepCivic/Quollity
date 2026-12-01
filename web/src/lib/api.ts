// Shapes returned by src/quollity/surface. Kept by hand: the BFF is small and its tests pin these fields.

export type Kind = "training" | "evaluation" | "quantisation" | "performance" | "other";

export interface RunSummary {
  run_id: string;
  name: string;
  experiment: string;
  kind: Kind;
  status: string;
  start_time: number | null;
  end_time: number | null;
  model_id: string | null;
  dataset_hash: string | null;
  energy_measured: boolean | null;
  energy_instrument: string | null;
  metrics: Record<string, number>;
  eval?: {
    model: string | null;
    dataset_path: string | null;
    dataset_tracking: string | null;
    adjudicated: boolean | null;
    tools: string | null;
    failures: Record<string, number> | null;
    rates: Record<string, number>;
    compared_to: string | null;
  };
  perf?: { model: string | null; url: string | null; concurrency: string | null; requests: string | null; tool: string | null };
}

export interface RunDetail extends RunSummary {
  params: Record<string, string>;
  all_metrics: Record<string, number>;
  tags: Record<string, string>;
  artifacts: string[];
}

export interface Model {
  model_id: string;
  name: string;
  experiment: string;
  kind: "base" | "finetuned" | "quantised" | null;
  parent: string | null;
  parent_name: string | null;
  parent_unresolved: boolean;
  created: number | null;
  status: string;
  hf_id: string | null;
  hf_revision: string | null;
  dataset_hash: string | null;
  quant: { method: string | null; build: string | null; gguf_bytes: number | null; gguf_sha256: string | null } | null;
  tags: Record<string, string>;
  evaluations: RunSummary[];
  performance: RunSummary[];
}

export interface Sample {
  sample_id: string;
  epoch: number;
  scores: Record<string, number | string>;
  failure: string;
  explanation: string | null;
  trace_ref: string | null;
  tool_calls: number;
  tokens: Record<string, number>;
  duration_seconds: number | null;
  error: string | null;
}

export interface Annotation {
  sample_id: string;
  epoch: number;
  judgement: "agree" | "scorer_wrong" | "case_wrong";
  reviewer: string;
  note: string | null;
  at: string;
  case_set: string | null;
}

export interface Evaluation {
  run_id: string;
  schema_version: number;
  created_at: string;
  model: { model: string; hf_id: string | null; mlflow_model_id: string | null; lineage_kind: string | null };
  dataset: { name: string; path: string; hash: string; tracking: string; n_cases: number; adjudicated: boolean | null };
  tools: { server: string; version: string; tools: string[]; schema_digest: string }[];
  framework: { name: string; version: string; eval_id: string | null; log_file: string | null };
  scorers: { name: string; version: string; dimension: string }[];
  samples: Sample[];
  aggregates: { scorer: string; metric: string; value: number; n: number }[];
  execution: { resource?: Record<string, number | string | boolean | null> } & Record<string, unknown>;
  failure_counts: Record<string, number>;
  annotations: Annotation[];
}

export interface ScorerComparison {
  n: number;
  rate_a?: number;
  rate_b?: number;
  diff_b_minus_a?: number;
  ci95?: [number, number];
  mcnemar_p?: number;
  discordant_a_only?: number;
  discordant_b_only?: number;
}

export interface Comparison {
  a: { run: string | null; model: string; failures: Record<string, number> };
  b: { run: string | null; model: string; failures: Record<string, number> };
  aligned_samples: number;
  unaligned: { only_a: number; only_b: number };
  scorers: Record<string, ScorerComparison>;
}

export interface SetStatus {
  n_cases: number;
  n_accepted: number;
  n_edited: number;
  n_flagged: number;
  n_pending: number;
  n_rejected: number;
  meta_adjudicated: boolean | null;
  complete: boolean;
  pending_ids: string[];
  flagged_ids: string[];
  error?: string | null;
}

export interface Case {
  id: string;
  input: string;
  servers: string[];
  dimension: string;
  expected: Record<string, unknown>;
  adjudicated?: boolean;
  metadata: { adjudication?: { verdict: string; reviewer: string; date: string; note?: string | null; flags?: { reviewer: string; note: string | null }[] } };
}

export interface EvalSet {
  name: string;
  meta: Record<string, unknown>;
  status: SetStatus;
  cases: Case[];
  findings: { level: "error" | "warn" | "info"; check: string; message: string; case_id: string | null }[];
  dvc_tracked: boolean;
}

export interface Health {
  versions: Record<string, string>;
  upstream: Record<string, { commit?: string }>;
  tracking_uri: string;
  evalsets_dir: string;
}

// The team workspace the person chose (decision 54), remembered in this browser and sent with
// every call so the surface asks MLflow about that team. Absent off the team server.
const WORKSPACE_KEY = "quollity.workspace";
export const workspace = {
  get: (): string | null => {
    try {
      return localStorage.getItem(WORKSPACE_KEY);
    } catch {
      return null;
    }
  },
  set: (name: string) => {
    try {
      localStorage.setItem(WORKSPACE_KEY, name);
    } catch {
      /* storage blocked: the choice lasts until reload */
    }
  },
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const ws = workspace.get();
  const headers = new Headers(init?.headers);
  if (ws) headers.set("X-MLFLOW-WORKSPACE", ws);
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* a non-JSON error body: the status text is all there is */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export type Team = { team: false } | { team: true; user: string; is_admin: boolean; workspaces: string[] };

export interface Project {
  experiment_id: string;
  name: string;
  created: number | null;
  updated: number | null;
}

export interface Connection {
  name: string;
  kind: "local" | "s3" | "gs" | "azure";
  url: string;
  options: Record<string, string>;
  env: { name: string; set: boolean }[];
}

export interface ConnectionTest {
  name: string;
  reachable: boolean;
  detail: string;
}

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface Job {
  id: string;
  backend: string;
  kind: "train" | "eval" | "quantise" | "perf";
  args: string[];
  state: JobState;
  submitted_by: string;
  created: string | null;
  started: string | null;
  finished: string | null;
  exit_code: number | null;
  detail: string;
  runs: string[];
}

export interface DatasetRow {
  name: string;
  kind: "sft" | "evalsets" | "datasets" | "other";
  path: string;
  dvc_file: string;
  hash: string | null;
  size: number | null;
  nfiles: number | null;
  in_checkout: boolean;
  error: string | null;
  // null: not looked up in MLflow. []: looked up, none found.
  runs: { run_id: string; name: string; experiment: string | null; start_time: number | null }[] | null;
}

export interface Listing {
  data_dir: string;
  datasets: DatasetRow[];
  remote: { name: string | null; url: string | null; connection: boolean; error: string | null };
  contracts: {
    ref: string;
    name?: string;
    version?: number;
    producer?: string;
    producer_schema?: string | null;
    keys?: string[];
    columns?: Record<string, string>;
    error: string | null;
  }[];
}

export interface NotebookListing {
  hub: string | null;
  folder: string;
  // built null: podman could not be asked from the machine serving this page.
  image: { tag: string; built: boolean | null } | null;
  notebooks: { path: string; size: number; modified: number; url: string | null }[];
  truncated: boolean;
}

export const api = {
  health: () => request<Health>("/api/health"),
  runs: (kind?: Kind) => request<RunSummary[]>(`/api/runs${kind ? `?kind=${kind}` : ""}`),
  run: (id: string) => request<RunDetail>(`/api/runs/${encodeURIComponent(id)}`),
  models: () => request<Model[]>("/api/models"),
  evaluation: (id: string) => request<Evaluation>(`/api/evaluations/${encodeURIComponent(id)}`),
  compare: (a: string, b: string) => request<Comparison>(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
  annotate: (id: string, body: { sample_id: string; epoch: number; judgement: string; reviewer: string; note?: string }) =>
    post<Annotation>(`/api/evaluations/${encodeURIComponent(id)}/annotations`, body),
  evalsets: () => request<{ name: string; status: SetStatus; dvc_tracked: boolean }[]>("/api/evalsets"),
  evalset: (name: string) => request<EvalSet>(`/api/evalsets/${encodeURIComponent(name)}`),
  verdicts: (name: string, reviewer: string, verdicts: { id: string; verdict: string; note?: string }[]) =>
    post<SetStatus>(`/api/evalsets/${encodeURIComponent(name)}/verdicts`, { reviewer, verdicts }),
  finalise: (name: string, reviewer: string) => post<SetStatus>(`/api/evalsets/${encodeURIComponent(name)}/finalise`, { reviewer }),
  team: () => request<Team>("/api/team"),
  projects: () => request<Project[]>("/api/projects"),
  createProject: (name: string) => post<{ experiment_id: string; name: string }>("/api/projects", { name }),
  datasets: () => request<Listing>("/api/datasets"),
  notebooks: () => request<NotebookListing>("/api/notebooks"),
  connections: () => request<Connection[]>("/api/connections"),
  testConnection: (name: string) => request<ConnectionTest>(`/api/connections/${encodeURIComponent(name)}/test`),
  jobs: () => request<Job[]>("/api/jobs"),
  submitJob: (body: { kind: string; args: string; backend: "local" | "cloud"; gpus?: string; infra?: string; spot?: boolean }) =>
    post<Job>("/api/jobs", body),
  cancelJob: (id: string) => post<Job>(`/api/jobs/${encodeURIComponent(id)}/cancel`, {}),
  jobLog: (id: string, tail?: number) => request<{ id: string; log: string }>(`/api/jobs/${encodeURIComponent(id)}/log${tail ? `?tail=${tail}` : ""}`),
};
