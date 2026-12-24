/**
 * The pipeline, over HTTP.
 *
 * The extraction, the quote verification and every guardrail live in the
 * Python service; this is the only thing that talks to it. On Vercel both
 * halves deploy to one domain, so the base URL is empty and `/api/...` is
 * already correct. Locally it points at uvicorn.
 *
 * Caching lives entirely on the Python side. A cache here as well would be a
 * second answer to the same question, free to disagree with the first.
 */

const BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

/**
 * Where a claim came from. The quote is verbatim from the authors' LaTeX and
 * the service rejects anything it cannot locate, so a claim carrying one has
 * been checked and a claim without one has not. The UI leans on that.
 */
export type Provenance = {
  section: string;
  quote: string;
  char_start?: number;
  char_end?: number;
};

export type Hyperparameter = {
  name: string;
  symbol?: string | null;
  value: string | null;
  confidence: "stated" | "derived" | "conventional" | "guess";
  applies_to?: string | null;
  provenance?: Provenance | null;
};

export type Equation = {
  latex: string;
  description: string;
  implements?: string | null;
  provenance?: Provenance | null;
};

export type Step = { text: string; provenance?: Provenance | null };

export type Component = {
  name: string;
  kind?: string;
  role: string;
  procedure?: Step[];
  depends_on?: string[];
  hyperparameters?: Hyperparameter[];
  equations?: Equation[];
  provenance?: Provenance | null;
};

export type Severity = "blocking" | "significant" | "minor";

export type Unknown = {
  question: string;
  why_it_matters: string;
  severity: Severity;
  conventional_default?: string | null;
  searched?: string[];
  applies_to?: string | null;
  phase?: string | null;
};

export type Training = {
  objective?: string | null;
  optimizer?: string | null;
  schedule?: string | null;
  hyperparameters?: Hyperparameter[];
};

export type Spec = {
  arxiv_id: string;
  title: string;
  summary?: string;
  official_repo?: string | null;
  components: Component[];
  hyperparameters?: Hyperparameter[];
  training?: Training | null;
  unknowns: Unknown[];
  /** False when the search for gaps was cut short. */
  gaps_checked?: boolean;
  extractor: { model: string; schema_version: string; extracted_at: string };
};

export type SpecResult = {
  spec: Spec;
  counts: Record<string, number>;
  cached: boolean;
  stale: boolean;
  report: {
    calls: number;
    quote_accuracy: number | null;
    refuted: unknown[];
    gaps_read: boolean;
    warnings: string[];
  };
};

export type PaperCard = {
  arxiv_id: string;
  title: string;
  authors: string[];
  categories: string[];
  abstract: string;
  published: string;
  pdf_url: string;
};

export type RecentPaper = {
  arxiv_id: string;
  title: string;
  components: string[];
  gaps: number;
  stated: number;
  /** Where its evidence sits, from 0 at the first to 1 at the last. */
  at?: number[];
  stale: boolean;
  extracted_at: string;
};

export type Job = {
  state: "running" | "done" | "error";
  stage: string;
  error: string | null;
  title: string;
  arxiv_id: string;
  parts: { name: string; role?: string; done: boolean }[];
  values: number;
  gaps: { question: string; stands: boolean }[];
  seconds: number;
} & Partial<SpecResult>;

// ----------------------------------------------------------- the paper ---

/** `s` and `e` are offsets into the authors' LaTeX, the same ones a quote has. */
export type Token = {
  t: "x" | "r" | "m" | "cite" | "ref" | "url";
  v: string | string[];
  s: number;
  e: number;
  f?: string;
  p?: 1;
};

export type Block = { s: number; e: number } & (
  | { t: "h"; level: number; title: string; n?: string }
  | { t: "p"; c: Token[] }
  | { t: "math"; v: string; n: string }
  | { t: "list"; ordered: boolean; items: Block[][] }
  | { t: "float"; kind: string; n: string; caption: Token[]; c: Block[] }
  | { t: "table"; rows: { c: Token[]; span?: number }[][] }
  | { t: "pre"; v: string }
);

export type Source = {
  blocks: Block[];
  labels: Record<string, string>;
  bib: Record<string, string>;
  macros: Record<string, string>;
};

// ------------------------------------------------------------- answers ---

export type Choice = { question: string; choice: string; why?: string };

export type Answer = {
  question: string;
  stated: boolean;
  points: { text: string; provenance: Provenance }[];
  silent_on: string | null;
  usual_choice: string | null;
};

export type Verdict = {
  parses: boolean;
  error: string | null;
  error_line: number | null;
  undefined: { name: string; line: number }[];
  traced: { line: number; name: string; value: string; section: string; quote: string }[];
  loose: { line: number; value: string; text: string }[];
  gaps: number[];
  choices: number[];
  unused: { name: string; value: string; section: string; applies_to?: string | null }[];
};

export type Finding = {
  part: string;
  claim: string;
  kind: "value" | "equation" | "step";
  provenance: Provenance;
  verdict: "matches" | "contradicts" | "absent" | "unchecked";
  note: string;
  lacking?: string | null;
  line?: number | null;
  code?: string | null;
};

export type Audit = {
  findings: Finding[];
  silent: { question: string; choice: string | null; line: number; code: string }[];
  counts: Record<Finding["verdict"], number>;
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

async function failure(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const detail = (body as { detail?: unknown } | null)?.detail;
  const message =
    typeof detail === "string"
      ? detail
      : ((detail as { error?: string } | null)?.error ??
        (response.status >= 500
          ? "The reading service is not answering. Check that it is running."
          : `The request failed (${response.status}).`));
  return new ApiError(message, response.status, detail);
}

async function call(path: string, body?: unknown): Promise<Response> {
  const response = await fetch(
    `${BASE}${path}`,
    body === undefined
      ? undefined
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) throw await failure(response);
  return response;
}

const json = async <T>(path: string, body?: unknown) =>
  (await (await call(path, body)).json()) as T;

const q = encodeURIComponent;

export const search = (text: string) =>
  json<{ papers: PaperCard[]; exact: boolean }>(`/api/search?q=${q(text)}`);
export const recent = (limit = 60) =>
  json<{ papers: RecentPaper[] }>(`/api/recent?limit=${limit}`);
export const spec = (id: string) => json<SpecResult>(`/api/spec?id=${q(id)}`);
export const source = (id: string) => json<Source>(`/api/source?id=${q(id)}`);
export const health = () => json<{ demo: boolean }>("/api/health");
export const question = (
  id: string,
  text: string,
  history: { question: string; answer: string }[],
) => json<Answer>("/api/question", { id, question: text, history });
export const verify = (id: string, code: string, parts: string[]) =>
  json<Verdict>("/api/verify", { id, code, parts });
export const audit = (id: string, code: string, parts: string[]) =>
  json<Audit>("/api/audit", { id, code, parts });

async function follow(
  path: string,
  body: unknown,
  onText: (whole: string) => void,
): Promise<string> {
  const reader = (await call(path, body)).body!.getReader();
  const decoder = new TextDecoder();
  let whole = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    whole += decoder.decode(value, { stream: true });
    onText(whole);
  }
  return whole;
}

/**
 * Reads a paper, reporting each thing as it is found. The whole reading is one
 * request, so it is always the same machine that does it and that answers.
 */
export async function read(paper: string, refresh: boolean, onJob: (job: Job) => void) {
  let last: Job | null = null;
  let seen = 0;
  await follow("/api/read", { paper, refresh }, (whole) => {
    const end = whole.lastIndexOf("\n");
    if (end < seen) return;
    const lines = whole.slice(seen, end).trim().split("\n");
    seen = end + 1;
    last = JSON.parse(lines[lines.length - 1]) as Job;
    onJob(last);
  });
  return last as Job | null;
}

/** Streams a module, handing back everything so far on each chunk. */
export const generate = (
  body: {
    id: string;
    parts: string[];
    request?: string;
    alone?: boolean;
    decisions: Choice[];
    framework: string;
    /** A file written earlier and the error it gave, to have it mended. */
    code?: string;
    error?: string;
  },
  onText: (whole: string) => void,
) => follow("/api/generate", body, onText);

export const generateMerge = (
  body: { host: string; donor: string; component: string; replaces?: string; framework?: string },
  onText: (whole: string) => void,
) => follow("/api/merge/generate", body, onText);

/** Downloads the project. */
export async function exportProject(
  id: string,
  files: Record<string, string>,
  decisions: Choice[],
) {
  const response = await call("/api/export", { id, files, decisions });
  const name = response.headers.get("x-project-name") ?? "project.zip";
  const data = await response.arrayBuffer();
  // Better to say so than to save an empty file.
  if (!data.byteLength) {
    throw new Error("The export came back empty. A download manager in your browser may have taken it.");
  }
  const url = URL.createObjectURL(new Blob([data], { type: "application/zip" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

// ------------------------------------------------------------- composing ---

export type MergeResult = {
  host: { id: string; title: string };
  donor: { id: string; title: string };
  donated: string;
  replaced: string | null;
  buildable: boolean;
  components: { name: string; donated: boolean }[];
  conflicts: {
    axis: string;
    host: string;
    donor: string;
    severity: string;
    resolution: string;
    detail: string;
  }[];
  notes: string[];
  precedents: { id: string; title: string; overlap: number }[];
  unknowns: { question: string; severity: string }[];
};

export const componentsOf = (id: string) =>
  json<{
    arxiv_id: string;
    title: string;
    components: {
      name: string;
      role: string;
      modality: string;
      ordering: string;
      regime: string;
      norm_position: string;
    }[];
  }>(`/api/components?id=${encodeURIComponent(id)}`);

export const mergePapers = (
  host: string,
  donor: string,
  component: string,
  replaces?: string,
) =>
  json<MergeResult>(
    `/api/merge?host=${encodeURIComponent(host)}&donor=${encodeURIComponent(
      donor,
    )}&component=${encodeURIComponent(component)}` +
      (replaces ? `&replaces=${encodeURIComponent(replaces)}` : ""),
  );
