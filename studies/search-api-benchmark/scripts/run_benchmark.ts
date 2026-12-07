/**
 * Standalone LinkedIn person-resolution benchmark runner.
 *
 * A self-contained port of the harness that produced the 2026-09-17 run
 * (5 search configurations x 3 query masks, exact-username scoring). No
 * dependencies; runs on Node >= 22.18 (native type stripping) or Deno.
 *
 *   node scripts/run_benchmark.ts --input data/synthetic_sample.json --dry-run
 *   node scripts/run_benchmark.ts --self-test
 *   EXA_API_KEY=... node scripts/run_benchmark.ts --input data/synthetic_sample.json \
 *       --out results/run.jsonl [--providers exa_people,parallel_fast]
 *
 * API keys come from the environment only (never flags, never output):
 *   RAPIDAPI_KEY, APIFY_API_TOKEN, EXA_API_KEY, TAVILY_API_KEY, PARALLEL_API_KEY
 * A provider whose key is missing is skipped and reported.
 *
 * Output: one JSON line per call, appended as each call completes, in the
 * schema of data/results_anonymized.jsonl (data/SCHEMA.md). Returned URLs are
 * reduced to categorical outcomes unless --keep-urls is given.
 */
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
import process from "node:process";

// ---------------------------------------------------------------------------
// Input
// ---------------------------------------------------------------------------

type SetName = "positives" | "pairs" | "negatives";
type Mask = "name+company" | "name+title+company" | "name+prev-company";
const MASKS: readonly Mask[] = ["name+company", "name+title+company", "name+prev-company"];

interface Person {
  id: string;
  name: string;
  title?: string | null;
  company?: string | null;
  previous_company?: string | null;
  linkedin_username?: string | null;
}
interface Pair {
  id: string;
  name: string;
  members: [Omit<Person, "id" | "name">, Omit<Person, "id" | "name">];
}
interface Input {
  positives: Person[];
  pairs: Pair[];
  negatives: Person[];
}

// ---------------------------------------------------------------------------
// Masks (identical to the 2026-09-17 harness)
// ---------------------------------------------------------------------------

const clean = (v: string): string => v.trim().replace(/\s+/g, " ");
const cleanOrNull = (v: string | null | undefined): string | null =>
  v == null || clean(v) === "" ? null : clean(v);

const CREDENTIALS = new Set(["MBA", "PHD", "CMP", "CPA", "MD", "SCP", "CFA", "PMP", "CAE", "MPH", "MSC", "BSC"]);

/** Cut at the first comma, drop (parentheses), emoji and quotes, then trailing credentials. */
export function cleanPersonName(raw: string): string {
  const cut = raw.split(",", 1)[0] ?? "";
  const kept = cut.replace(/\([^()]*\)/g, " ").replace(/[^\p{L}'’\-.\s]/gu, "");
  const tokens = clean(kept).split(" ").filter((t) => t !== "");
  while (tokens.length > 2 && CREDENTIALS.has(tokens[tokens.length - 1].replace(/\./g, "").toUpperCase())) {
    tokens.pop();
  }
  return tokens.join(" ");
}

interface MaskPerson {
  name: string;
  title: string | null;
  company: string | null;
  prevCompany: string | null;
}

/** `"<name>" <company>` / `"<name>" <title> <company>` / `"<name>" <prev company>`; null when a field is missing. */
export function buildQuery(mask: Mask, p: MaskPerson): string | null {
  const name = clean(p.name);
  if (name === "") return null;
  if (mask === "name+company") return p.company ? `"${name}" ${p.company}` : null;
  if (mask === "name+title+company") return p.title && p.company ? `"${name}" ${p.title} ${p.company}` : null;
  return p.prevCompany ? `"${name}" ${p.prevCompany}` : null;
}

const titleCase = (s: string): string =>
  s.split(/\s+/).filter(Boolean).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");

// ---------------------------------------------------------------------------
// Scoring
// ---------------------------------------------------------------------------

function isLinkedInHost(url: string): boolean {
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h === "linkedin.com" || h.endsWith(".linkedin.com");
  } catch {
    return false;
  }
}

/** Lower-cased `/in/<id>` (or `/mwlite/in/<id>`) username, else null. */
export function linkedInUsername(url: string): string | null {
  if (!isLinkedInHost(url)) return null;
  const m = /^\/(?:mwlite\/)?in\/([^/?#]+)/.exec(new URL(url).pathname);
  if (m === null) return null;
  try {
    return decodeURIComponent(m[1]).toLowerCase() || null;
  } catch {
    return null;
  }
}

const numericSuffix = (u: string): string | null => {
  const m = /-([0-9a-z]*[0-9][0-9a-z]*)$/.exec(u);
  return m && m[1].length >= 6 ? m[1] : null;
};

export type Outcome =
  | "exact_match" | "twin_profile" | "suffix_match_profile" | "other_linkedin_profile"
  | "linkedin_post" | "linkedin_pub_dir" | "linkedin_company" | "linkedin_other" | "non_linkedin_url";

export function classify(url: string, truth: string | null, other: string | null): Outcome {
  if (!isLinkedInHost(url)) return "non_linkedin_url";
  const user = linkedInUsername(url);
  if (user !== null) {
    if (truth !== null && user === truth) return "exact_match";
    if (other !== null && user === other) return "twin_profile";
    const s = truth === null ? null : numericSuffix(truth);
    if (s !== null && numericSuffix(user) === s) return "suffix_match_profile";
    return "other_linkedin_profile";
  }
  const path = new URL(url).pathname.toLowerCase();
  if (path.includes("/posts/")) return "linkedin_post";
  if (path.startsWith("/pub/dir")) return "linkedin_pub_dir";
  if (/^\/(company|school|showcase)\//.test(path)) return "linkedin_company";
  return "linkedin_other";
}

// ---------------------------------------------------------------------------
// Providers (the five 2026-09-17 configurations, LinkedIn-scoped)
// ---------------------------------------------------------------------------

type ProviderId = "google_rapidapi" | "google_apify" | "exa_people" | "tavily_basic" | "parallel_fast";
const PROVIDERS: readonly ProviderId[] = ["google_rapidapi", "google_apify", "exa_people", "tavily_basic", "parallel_fast"];
const ENV_VAR: Record<ProviderId, string> = {
  google_rapidapi: "RAPIDAPI_KEY",
  google_apify: "APIFY_API_TOKEN",
  exa_people: "EXA_API_KEY",
  tavily_basic: "TAVILY_API_KEY",
  parallel_fast: "PARALLEL_API_KEY",
};
/** List prices verified 2026-09-16 (USD per call; Apify per result page; RapidAPI plan-priced). */
const LIST_USD: Record<ProviderId, number | null> = {
  google_rapidapi: null, google_apify: 0.0005, exa_people: 0.007, tavily_basic: 0.008, parallel_fast: 0.001,
};

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
interface Hit { url: string }
interface ProviderResult { results: Hit[]; usd: number | null; basis: "provider" | "list" | null }

class HttpError extends Error {
  status: number;
  constructor(status: number, body: string) {
    super(`HTTP ${status}: ${body.slice(0, 200)}`);
    this.status = status;
  }
}

async function postJson(fetchImpl: Fetch, url: string, headers: Record<string, string>, body: unknown, timeoutMs: number): Promise<unknown> {
  const res = await fetchImpl(url, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const text = await res.text();
  if (!res.ok) throw new HttpError(res.status, text);
  return JSON.parse(text);
}

function urls(list: unknown, where: string): Hit[] {
  if (!Array.isArray(list)) throw new Error(`malformed response: ${where} is not an array`);
  return list.map((r, i) => {
    if (typeof r?.url !== "string") throw new Error(`malformed response: ${where}[${i}].url`);
    return { url: r.url };
  });
}

export async function search(
  id: ProviderId, query: string, key: string, n: number, timeoutMs: number, fetchImpl: Fetch,
): Promise<ProviderResult> {
  switch (id) {
    case "google_rapidapi": {
      // Google SERP via RapidAPI (google-search116); the 2026-09-17 baseline.
      const host = "google-search116.p.rapidapi.com";
      const res = await fetchImpl(`https://${host}/?query=${encodeURIComponent(`${query} site:linkedin.com/in`)}`, {
        method: "GET",
        headers: { "x-rapidapi-key": key, "x-rapidapi-host": host },
        signal: AbortSignal.timeout(timeoutMs),
      });
      const text = await res.text();
      if (!res.ok) throw new HttpError(res.status, text);
      return { results: urls((JSON.parse(text) as { results?: unknown }).results, "results").slice(0, n), usd: null, basis: null };
    }
    case "google_apify": {
      // Google SERP via Apify actor scraperlink/google-search-results-serp-scraper.
      const body = await postJson(
        fetchImpl,
        "https://api.apify.com/v2/acts/scraperlink~google-search-results-serp-scraper/run-sync-get-dataset-items?timeout=60&memory=512",
        { Authorization: `Bearer ${key}` },
        { keyword: `${query} site:linkedin.com/in`, limit: "10", include_merged: false, country: "US" },
        timeoutMs,
      );
      if (!Array.isArray(body)) throw new Error("malformed response: top level is not an array");
      const all = body.flatMap((page, i) => urls((page as { results?: unknown }).results, `items[${i}].results`));
      return { results: all.slice(0, n), usd: 0.0005 * body.length, basis: "list" };
    }
    case "exa_people": {
      // Exa people search. A quoted name returns zero results here, so quotes are stripped.
      const body = await postJson(fetchImpl, "https://api.exa.ai/search", { "x-api-key": key }, {
        query: query.replace(/"/g, "").replace(/\s+/g, " ").trim(),
        numResults: n,
        type: "auto",
        contents: { highlights: { maxCharacters: 300 } },
        category: "people",
        includeDomains: ["linkedin.com"],
      }, timeoutMs) as { results?: unknown; costDollars?: { total?: unknown } };
      const total = body.costDollars?.total;
      return typeof total === "number"
        ? { results: urls(body.results, "results").slice(0, n), usd: total, basis: "provider" }
        : { results: urls(body.results, "results").slice(0, n), usd: LIST_USD.exa_people, basis: "list" };
    }
    case "tavily_basic": {
      const body = await postJson(fetchImpl, "https://api.tavily.com/search", { Authorization: `Bearer ${key}` }, {
        query, max_results: n, search_depth: "basic", include_answer: false, include_domains: ["linkedin.com"],
      }, timeoutMs) as { results?: unknown };
      return { results: urls(body.results, "results").slice(0, n), usd: LIST_USD.tavily_basic, basis: "list" };
    }
    case "parallel_fast": {
      const body = await postJson(fetchImpl, "https://api.parallel.ai/v1/search", { "x-api-key": key }, {
        objective: `Find the LinkedIn profile of ${query}`,
        search_queries: [query],
        mode: "fast",
        advanced_settings: {
          max_results: n,
          excerpt_settings: { max_chars_per_result: 600 },
          source_policy: { include_domains: ["linkedin.com"] },
        },
      }, timeoutMs) as { results?: unknown };
      return { results: urls(body.results, "results").slice(0, n), usd: LIST_USD.parallel_fast, basis: "list" };
    }
  }
}

// ---------------------------------------------------------------------------
// Plan and run
// ---------------------------------------------------------------------------

interface Planned {
  set: SetName; entityId: string; mask: Mask; provider: ProviderId; query: string;
  truth: string | null; other: string | null;
}

export function plan(input: Input, providers: readonly ProviderId[]): Planned[] {
  const out: Planned[] = [];
  const lc = (u: string | null | undefined) => (u ? u.trim().toLowerCase() : null);
  for (const provider of providers) {
    for (const p of input.positives ?? []) {
      const mp = { name: cleanPersonName(p.name), title: cleanOrNull(p.title), company: cleanOrNull(p.company), prevCompany: cleanOrNull(p.previous_company) };
      for (const mask of MASKS) {
        const query = buildQuery(mask, mp);
        if (query) out.push({ set: "positives", entityId: p.id, mask, provider, query, truth: lc(p.linkedin_username), other: null });
      }
    }
    for (const pair of input.pairs ?? []) {
      const [a, b] = pair.members;
      for (const [tag, m, o] of [["a", a, b], ["b", b, a]] as const) {
        const query = buildQuery("name+company", { name: cleanPersonName(titleCase(pair.name)), title: null, company: cleanOrNull(m.company), prevCompany: null });
        if (query) out.push({ set: "pairs", entityId: `${pair.id}_${tag}`, mask: "name+company", provider, query, truth: lc(m.linkedin_username), other: lc(o.linkedin_username) });
      }
    }
    for (const n of input.negatives ?? []) {
      const mp = { name: cleanPersonName(n.name), title: cleanOrNull(n.title), company: cleanOrNull(n.company), prevCompany: null };
      for (const mask of MASKS) {
        const query = buildQuery(mask, mp);
        if (query) out.push({ set: "negatives", entityId: n.id, mask, provider, query, truth: null, other: null });
      }
    }
  }
  return out;
}

interface Opts {
  numResults: number; timeoutMs: number; vendorRpm: number; keepUrls: boolean;
  fetchImpl: Fetch; env: Record<string, string | undefined>; emit: (row: Record<string, unknown>) => void;
}

/** Vendors run concurrently; calls within a vendor run sequentially, at most vendorRpm starts per minute. */
export async function run(calls: Planned[], opts: Opts): Promise<{ rows: number; skipped: ProviderId[] }> {
  const byProvider = new Map<ProviderId, Planned[]>();
  for (const c of calls) byProvider.set(c.provider, [...(byProvider.get(c.provider) ?? []), c]);
  const skipped: ProviderId[] = [];
  let rows = 0;
  let k = 0;
  const interval = 60000 / opts.vendorRpm;
  await Promise.all([...byProvider].map(async ([provider, list]) => {
    const key = opts.env[ENV_VAR[provider]]?.trim();
    if (!key) {
      skipped.push(provider);
      return;
    }
    const seen = new Set<string>();
    let last = -Infinity;
    for (const c of list) {
      const wait = last + interval - performance.now();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      last = performance.now();
      const start = performance.now();
      let row: Record<string, unknown>;
      try {
        const res = await search(provider, c.query, key, opts.numResults, opts.timeoutMs, opts.fetchImpl);
        const latency = performance.now() - start;
        const results = res.results.map((r, i) => ({
          rank: i + 1,
          outcome: classify(r.url, c.truth, c.other),
          domain_is_linkedin: isLinkedInHost(r.url),
          ...(opts.keepUrls ? { url: r.url } : {}),
        }));
        row = {
          ok: true, error_class: null, http_status: null, latency_ms: Math.round(latency * 10) / 10,
          estimated_usd: res.usd, cost_basis: res.basis, result_count: results.length,
          row_outcome: results.length === 0 ? "empty" : results[0].outcome,
          truth_rank: results.find((r) => r.outcome === "exact_match")?.rank ?? null,
          linkedin_profile_count: res.results.filter((r) => linkedInUsername(r.url) !== null).length,
          results,
        };
      } catch (err) {
        const status = err instanceof HttpError ? err.status : null;
        const cls = status !== null ? "http" : (err as Error)?.name === "TimeoutError" ? "timeout"
          : err instanceof SyntaxError || /malformed/.test(String(err)) ? "malformed" : "other";
        row = {
          ok: false, error_class: cls, http_status: status, latency_ms: Math.round((performance.now() - start) * 10) / 10,
          estimated_usd: null, cost_basis: null, result_count: 0, row_outcome: "empty", truth_rank: null,
          linkedin_profile_count: 0, results: [],
        };
      }
      opts.emit({
        call_id: `call_${String(++k).padStart(4, "0")}`, set: c.set, entity_id: c.entityId, mask: c.mask,
        provider, cached: seen.has(c.query), ...row,
      });
      seen.add(c.query);
      rows++;
    }
  }));
  return { rows, skipped };
}

// ---------------------------------------------------------------------------
// Self-test (offline: stubbed fetch through every adapter)
// ---------------------------------------------------------------------------

function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(`self-test failed: ${msg}`);
}

async function selfTest(): Promise<void> {
  assert(cleanPersonName("Ada Example, MBA") === "Ada Example", "comma cut");
  assert(cleanPersonName("Ada B. Example PhD") === "Ada B. Example", "credential strip");
  assert(cleanPersonName("Li Md") === "Li Md", "two-token surname kept");
  assert(buildQuery("name+title+company", { name: "Ada Example", title: "CTO", company: "Example Corp", prevCompany: null }) === '"Ada Example" CTO Example Corp', "query");
  assert(buildQuery("name+prev-company", { name: "Ada Example", title: null, company: "X", prevCompany: null }) === null, "missing field");
  assert(linkedInUsername("https://uk.linkedin.com/in/Ada-Example-1/?x=1") === "ada-example-1", "normalise");
  assert(linkedInUsername("https://example.com/in/ada") === null, "non-linkedin");
  assert(classify("https://www.linkedin.com/posts/ada_x", "a", null) === "linkedin_post", "post");
  assert(classify("https://www.linkedin.com/in/ada-new-12345678", "ada-old-12345678", null) === "suffix_match_profile", "suffix");
  assert(classify("https://www.linkedin.com/in/twin", "me", "twin") === "twin_profile", "twin");

  const truth = "ada-example-synthetic-000001";
  const hits = [{ url: `https://www.linkedin.com/in/${truth}` }, { url: "https://example.com/about" }];
  const stub: Fetch = (url) => {
    const json = url.includes("apify") ? [{ results: hits.map((h) => ({ ...h, title: "t" })) }]
      : { results: hits.map((h) => ({ ...h, title: "t" })), costDollars: { total: 0.005 } };
    return Promise.resolve(new Response(JSON.stringify(json), { status: 200 }));
  };
  const input: Input = {
    positives: [{ id: "p1", name: "Ada Example", title: "CTO", company: "Example Corp", previous_company: "Sample Labs", linkedin_username: truth }],
    pairs: [], negatives: [],
  };
  const env = Object.fromEntries(Object.values(ENV_VAR).map((v) => [v, "test-key"]));
  const rows: Record<string, unknown>[] = [];
  const res = await run(plan(input, PROVIDERS), { numResults: 10, timeoutMs: 1000, vendorRpm: 60000, keepUrls: false, fetchImpl: stub, env, emit: (r) => rows.push(r) });
  assert(res.rows === 15 && res.skipped.length === 0, "15 calls across 5 providers");
  assert(rows.every((r) => r.ok === true && r.truth_rank === 1 && r.row_outcome === "exact_match"), "every adapter scores rank 1");
  assert(rows.every((r) => !JSON.stringify(r).includes("://")),"no URLs leak without --keep-urls");
  const failing: Fetch = () => Promise.resolve(new Response("nope", { status: 429 }));
  const errs: Record<string, unknown>[] = [];
  await run(plan(input, ["exa_people"]), { numResults: 10, timeoutMs: 1000, vendorRpm: 60000, keepUrls: false, fetchImpl: failing, env, emit: (r) => errs.push(r) });
  assert(errs.length === 3 && errs.every((r) => r.ok === false && r.http_status === 429 && r.error_class === "http"), "HTTP errors recorded, not thrown");
  console.log("self-test ok");
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------

function flag(argv: string[], name: string): string | null {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 && i + 1 < argv.length ? argv[i + 1] : null;
}

async function main(argv: string[]): Promise<void> {
  if (argv.includes("--self-test")) return selfTest();
  const inputPath = flag(argv, "input");
  if (!inputPath) throw new Error("usage: run_benchmark.ts --input <sample.json> [--out results.jsonl] [--providers a,b] [--dry-run] [--self-test] [--keep-urls]");
  const input = JSON.parse(readFileSync(inputPath, "utf8")) as Input;
  const providers = (flag(argv, "providers")?.split(",") ?? [...PROVIDERS]) as ProviderId[];
  for (const p of providers) if (!PROVIDERS.includes(p)) throw new Error(`unknown provider ${p}; known: ${PROVIDERS.join(",")}`);
  const calls = plan(input, providers);
  if (argv.includes("--dry-run")) {
    for (const c of calls) console.log(`${c.provider}\t${c.set}\t${c.entityId}\t${c.mask}\t${c.query}`);
    console.log(`${calls.length} planned calls; keys present: ${providers.filter((p) => process.env[ENV_VAR[p]]?.trim()).join(",") || "none"}`);
    return;
  }
  const out = flag(argv, "out") ?? `results-${new Date().toISOString().replace(/[:.]/g, "-")}.jsonl`;
  writeFileSync(out, "");
  const { rows, skipped } = await run(calls, {
    numResults: Number(flag(argv, "num-results") ?? 10),
    timeoutMs: Number(flag(argv, "timeout-ms") ?? 45000),
    vendorRpm: Number(flag(argv, "vendor-rpm") ?? 60),
    keepUrls: argv.includes("--keep-urls"),
    fetchImpl: fetch,
    env: process.env,
    emit: (row) => appendFileSync(out, JSON.stringify(row) + "\n"), // persisted per call
  });
  console.log(`${rows} calls written to ${out}${skipped.length ? `; skipped (no key): ${skipped.join(",")}` : ""}`);
}

main(process.argv.slice(2)).catch((err) => {
  console.error(String(err?.message ?? err));
  process.exit(1);
});
