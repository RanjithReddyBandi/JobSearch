import { FormEvent, useEffect, useMemo, useState } from "react";

type Job = {
  title?: string;
  company?: string;
  location?: string;
  posted_date?: string;
  employment_type?: string;
  seniority?: string;
  category?: string;
  score?: number | string;
  summary?: string;
  description?: string;
  source?: string;
  [key: string]: unknown;
};

type RunResult = {
  run_id: string;
  started_at: string;
  run_info: { rows_exported?: number; [key: string]: unknown };
  jobs: Job[];
  pipeline_warnings: string[];
  pipeline_errors: string[];
  scrape_errors: string[];
  export: { filename: string; download_url: string };
};

type FormValues = {
  role_title: string;
  description: string;
  location: string;
  remote: boolean;
  date_window: number;
  max_results: number;
  max_active_sources: number;
  country: string;
  sources_exclude: string;
};

const initialForm: FormValues = {
  role_title: "Forward Deployed Engineer - Acme Corp (Remote)",
  description:
    "We are looking for a Forward Deployed Engineer with experience in distributed systems. Must be comfortable working with GenAI models and cloudinfrastructure and collaborative development tools.",
  location: "New York, NY",
  remote: true,
  date_window: 14,
  max_results: 100,
  max_active_sources: 20,
  country: "us",
  sources_exclude: "",
};

/** Format an optional date for display, preserving values the browser cannot parse. */
const dateLabel = (value?: string) => {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(parsed);
};

/** Render an optional API field as text, using a dash for missing values. */
const text = (value: unknown) => (value == null || value === "" ? "—" : String(value));

/** Check the API response shape before it is stored and rendered as a run result. */
function isRunResult(value: unknown): value is RunResult {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  const runInfo = candidate.run_info;
  const exportInfo = candidate.export;
  return (
    typeof candidate.run_id === "string" &&
    typeof candidate.started_at === "string" &&
    typeof runInfo === "object" &&
    runInfo !== null &&
    Array.isArray(candidate.jobs) &&
    Array.isArray(candidate.pipeline_warnings) &&
    Array.isArray(candidate.pipeline_errors) &&
    Array.isArray(candidate.scrape_errors) &&
    typeof exportInfo === "object" &&
    exportInfo !== null &&
    "filename" in exportInfo &&
    typeof exportInfo.filename === "string" &&
    "download_url" in exportInfo &&
    typeof exportInfo.download_url === "string"
  );
}

/** Render the search form, pipeline status, results table, and job detail panel. */
export default function App() {
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState<RunResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [source, setSource] = useState("all");
  const [minScore, setMinScore] = useState("");
  const [sortKey, setSortKey] = useState<"score" | "title" | "company" | "location" | "posted_date">("score");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selectedJob, setSelectedJob] = useState<Job | null>(null);

  useEffect(() => {
    if (!selectedJob) return;
    /** Dismiss the selected job details when the user presses Escape. */
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelectedJob(null);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [selectedJob]);

  const jobs = result?.jobs ?? [];
  const categories = useMemo(
    () => [...new Set(jobs.map((job) => String(job.category ?? "")).filter(Boolean))].sort(),
    [jobs],
  );
  const sources = useMemo(
    () => [...new Set(jobs.map((job) => String(job.source ?? "")).filter(Boolean))].sort(),
    [jobs],
  );
  const filteredJobs = useMemo(() => {
    // Apply the active text/category/source/score filters, then sort the matches.
    const term = query.trim().toLowerCase();
    return jobs
      .filter((job) => {
        const searchable = [
          job.title,
          job.company,
          job.location,
          job.category,
          job.source,
          job.summary,
          job.description,
        ]
          .map((value) => String(value ?? ""))
          .join(" ")
          .toLowerCase();
        const score = Number(job.score ?? 0);
        return (
          (!term || searchable.includes(term)) &&
          (category === "all" || job.category === category) &&
          (source === "all" || job.source === source) &&
          (minScore === "" || score >= Number(minScore))
        );
      })
      .sort((left, right) => {
        const a = left[sortKey];
        const b = right[sortKey];
        const comparison =
          sortKey === "score"
            ? Number(a ?? 0) - Number(b ?? 0)
            : String(a ?? "").localeCompare(String(b ?? ""), undefined, {
                numeric: true,
                sensitivity: "base",
              });
        return sortDirection === "asc" ? comparison : -comparison;
      });
  }, [jobs, query, category, source, minScore, sortKey, sortDirection]);
  const pageCount = Math.max(1, Math.ceil(filteredJobs.length / pageSize));
  const visibleJobs = filteredJobs.slice((page - 1) * pageSize, page * pageSize);

  /** Update one typed search-form field without replacing the other values. */
  const updateForm = <K extends keyof FormValues,>(key: K, value: FormValues[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  /** Submit the search request and expose loading, result, and error states. */
  const submitRun = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    setResult(null);
    setSelectedJob(null);
    setPage(1);
    try {
      console.info("Starting local job-search pipeline run.");
      const response = await fetch("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        throw new Error("The local API returned an invalid response. Check backend logs.");
      }
      if (!response.ok) {
        const detail =
          typeof payload === "object" && payload !== null && "detail" in payload &&
          typeof payload.detail === "string"
            ? payload.detail
            : "The pipeline could not complete this run.";
        throw new Error(detail);
      }
      if (!isRunResult(payload)) {
        throw new Error("The local API response is missing expected run data. Check backend logs.");
      }
      setResult(payload);
      console.info("Job-search pipeline run completed.", {
        runId: payload.run_id,
        jobCount: payload.jobs.length,
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Unable to connect to the local API.";
      console.error("Job-search pipeline request failed.", {
        errorType: reason instanceof Error ? reason.name : "UnknownError",
      });
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  /** Change the selected table sort, reversing direction for the active column. */
  const changeSort = (key: typeof sortKey) => {
    if (sortKey === key) setSortDirection((current) => (current === "asc" ? "desc" : "asc"));
    else {
      setSortKey(key);
      setSortDirection(key === "score" ? "desc" : "asc");
    }
  };

  /** Clear all table filters and return the results view to its first page. */
  const resetFilters = () => {
    setQuery("");
    setCategory("all");
    setSource("all");
    setMinScore("");
    setPage(1);
  };

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#" aria-label="Job Search Studio home">
          <span className="brand-mark">J</span>
          <span>job search <strong>studio</strong></span>
        </a>
        <div className="topbar-right">
          <span className="local-pill"><span className="pulse-dot" /> Local workspace</span>
          <span className="avatar">JS</span>
        </div>
      </header>

      <section className="hero">
        <div className="hero-copy">
          <div className="eyebrow"><span className="eyebrow-line" /> YOUR CAREER, IN FOCUS</div>
          <h1>Find the work<br /><span>that moves you.</span></h1>
          <p>One thoughtful search. The right opportunities, brought together.</p>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="orbit orbit-one" /><div className="orbit orbit-two" />
          <div className="orbit-core"><span>✳</span></div>
          <div className="orbit-spark spark-one">✦</div><div className="orbit-spark spark-two">✧</div>
        </div>
      </section>

      <section className="workspace-grid">
        <aside className="search-card">
          <div className="card-heading">
            <div>
              <span className="step-label">01 / SET YOUR INTENT</span>
              <h2>Search brief</h2>
            </div>
            <span className="heading-icon">⌕</span>
          </div>
          <form onSubmit={submitRun}>
            <label className="field-label" htmlFor="role-title">Role title</label>
            <input id="role-title" required maxLength={200} value={form.role_title} onChange={(event) => updateForm("role_title", event.target.value)} />

            <label className="field-label field-label-spaced" htmlFor="role-description">What are you looking for?</label>
            <textarea id="role-description" required maxLength={12000} rows={5} value={form.description} onChange={(event) => updateForm("description", event.target.value)} />

            <div className="form-row">
              <div className="form-cell">
                <label className="field-label" htmlFor="location">Location</label>
                <input id="location" maxLength={200} value={form.location} onChange={(event) => updateForm("location", event.target.value)} />
              </div>
              <div className="form-cell">
                <label className="field-label" htmlFor="country">Country</label>
                <input id="country" required maxLength={2} minLength={2} value={form.country} onChange={(event) => updateForm("country", event.target.value.toLowerCase())} />
              </div>
            </div>

            <label className="remote-toggle">
              <span><strong>Remote-friendly roles</strong><small>Include remote opportunities</small></span>
              <input type="checkbox" checked={form.remote} onChange={(event) => updateForm("remote", event.target.checked)} />
              <span className="toggle-track" aria-hidden="true"><span /></span>
            </label>

            <div className="form-row numeric-row">
              <div className="form-cell">
                <label className="field-label" htmlFor="date-window">Posted within</label>
                <div className="number-input"><input id="date-window" type="number" min={1} max={365} value={form.date_window} onChange={(event) => updateForm("date_window", Number(event.target.value))} /><span>days</span></div>
              </div>
              <div className="form-cell">
                <label className="field-label" htmlFor="max-results">Max results</label>
                <input id="max-results" type="number" min={1} max={500} value={form.max_results} onChange={(event) => updateForm("max_results", Number(event.target.value))} />
              </div>
            </div>
            <div className="form-row">
              <div className="form-cell">
                <label className="field-label" htmlFor="max-sources">Active sources</label>
                <input id="max-sources" type="number" min={1} max={50} value={form.max_active_sources} onChange={(event) => updateForm("max_active_sources", Number(event.target.value))} />
              </div>
              <div className="form-cell">
                <label className="field-label" htmlFor="exclude-sources">Exclude sources</label>
                <input id="exclude-sources" placeholder="Comma-separated" value={form.sources_exclude} onChange={(event) => updateForm("sources_exclude", event.target.value)} />
              </div>
            </div>

            <button className="run-button" type="submit" disabled={loading}>
              {loading ? <><span className="button-spinner" /> Searching your next move…</> : <>Generate opportunities <span aria-hidden="true">↗</span></>}
            </button>
            <p className="privacy-note"><span>◈</span> Your search runs locally on this machine.</p>
          </form>
        </aside>

        <section className="results-column" aria-live="polite">
          <div className="results-heading">
            <div>
              <span className="step-label">02 / EXPLORE THE POSSIBILITIES</span>
              <h2>Your opportunities <span className="count-badge">{result ? jobs.length : "—"}</span></h2>
            </div>
            {result && (
              <a className="export-button" href={result.export.download_url} download>
                <span aria-hidden="true">↓</span> Export JSON
              </a>
            )}
          </div>

          {loading && (
            <div className="state-card loading-state">
              <div className="loader-orbit"><span /></div>
              <h3>Good things take a moment.</h3>
              <p>Your search is moving through each pipeline step now.</p>
              <div className="loading-steps"><span>Normalize</span><i /><span>Discover</span><i /><span>Rank</span><i /><span>Summarize</span></div>
            </div>
          )}

          {!loading && error && (
            <div className="state-card error-state">
              <span className="state-icon">!</span>
              <h3>We hit a snag.</h3>
              <p>{error}</p>
              <button className="text-button" onClick={() => setError("")}>Dismiss</button>
            </div>
          )}

          {!loading && !error && !result && (
            <div className="state-card welcome-state">
              <div className="welcome-illustration" aria-hidden="true"><span className="welcome-sun">✳</span><span className="welcome-card card-back" /><span className="welcome-card card-front">✦</span></div>
              <h3>Your next chapter starts here.</h3>
              <p>Shape your search brief and we'll bring the opportunities into one clear view.</p>
              <span className="welcome-hint">Results will appear here after your first search</span>
            </div>
          )}

          {!loading && result && (
            <>
              <div className="run-summary">
                <div className="run-id-block"><span className="summary-icon">✓</span><span><strong>Search complete</strong><small>Run {result.run_id} · {dateLabel(result.started_at)} {new Date(result.started_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</small></span></div>
                <div className="summary-stat"><strong>{jobs.length}</strong><span>opportunities</span></div>
                <div className="summary-stat"><strong>{result.run_info.rows_exported ?? jobs.length}</strong><span>in export</span></div>
              </div>
              {(result.pipeline_warnings.length > 0 || result.pipeline_errors.length > 0 || result.scrape_errors.length > 0) && (
                <details className="notice-box">
                  <summary>Pipeline notes ({result.pipeline_warnings.length + result.pipeline_errors.length + result.scrape_errors.length})</summary>
                  {[...result.pipeline_warnings, ...result.pipeline_errors, ...result.scrape_errors].map((note, index) => <p key={`${index}-${note}`}>{note}</p>)}
                </details>
              )}
              {jobs.length === 0 ? (
                <div className="state-card empty-state">
                  <span className="empty-icon">⌕</span>
                  <h3>No opportunities this time.</h3>
                  <p>Try a wider date window, another location, or fewer excluded sources.</p>
                </div>
              ) : (
                <div className="table-card">
                  <div className="filter-toolbar">
                    <label className="search-control"><span>⌕</span><input aria-label="Search opportunities" placeholder="Search title, company, skills…" value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} /></label>
                    <select aria-label="Filter by category" value={category} onChange={(event) => { setCategory(event.target.value); setPage(1); }}><option value="all">All categories</option>{categories.map((item) => <option key={item}>{item}</option>)}</select>
                    {sources.length > 0 && <select aria-label="Filter by source" value={source} onChange={(event) => { setSource(event.target.value); setPage(1); }}><option value="all">All sources</option>{sources.map((item) => <option key={item}>{item}</option>)}</select>}
                    <label className="score-filter"><span>Min score</span><input aria-label="Minimum score" type="number" min={0} max={100} placeholder="0" value={minScore} onChange={(event) => { setMinScore(event.target.value); setPage(1); }} /></label>
                    {(query || category !== "all" || source !== "all" || minScore) && <button className="clear-filter" onClick={resetFilters}>Clear</button>}
                  </div>
                  <div className="table-scroll">
                    <table>
                      <thead><tr>
                        <th><button onClick={() => changeSort("title")}>Role <SortMark active={sortKey === "title"} direction={sortDirection} /></button></th>
                        <th><button onClick={() => changeSort("company")}>Company <SortMark active={sortKey === "company"} direction={sortDirection} /></button></th>
                        <th><button onClick={() => changeSort("location")}>Location <SortMark active={sortKey === "location"} direction={sortDirection} /></button></th>
                        <th><button onClick={() => changeSort("posted_date")}>Posted <SortMark active={sortKey === "posted_date"} direction={sortDirection} /></button></th>
                        <th>Type</th><th>Category</th>
                        <th><button onClick={() => changeSort("score")}>Match <SortMark active={sortKey === "score"} direction={sortDirection} /></button></th>
                        <th className="action-heading"> </th>
                      </tr></thead>
                      <tbody>
                        {visibleJobs.map((job, index) => (
                          <tr key={`${job.title ?? "role"}-${job.company ?? "company"}-${(page - 1) * pageSize + index}`}>
                            <td><div className="role-cell"><strong title={text(job.title)}>{text(job.title)}</strong><small>{text(job.seniority)}</small></div></td>
                            <td><span className="company-cell">{text(job.company)}</span></td>
                            <td><span className="muted-cell">{text(job.location)}</span></td>
                            <td><span className="muted-cell">{dateLabel(job.posted_date)}</span></td>
                            <td><span className="type-pill">{text(job.employment_type)}</span></td>
                            <td><span className="category-pill">{text(job.category)}</span></td>
                            <td><div className="match-cell"><span className="match-score">{Number(job.score ?? 0).toFixed(0)}</span><span className="match-track"><span style={{ width: `${Math.min(100, Math.max(0, Number(job.score ?? 0)))}%` }} /></span></div></td>
                            <td className="action-cell"><button className="view-button" onClick={() => setSelectedJob(job)}>View <span aria-hidden="true">↗</span></button></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {filteredJobs.length === 0 && <div className="no-match">No roles match these filters. <button onClick={resetFilters}>Reset filters</button></div>}
                  </div>
                  <footer className="table-footer">
                    <span>Showing <strong>{filteredJobs.length ? (page - 1) * pageSize + 1 : 0}–{Math.min(page * pageSize, filteredJobs.length)}</strong> of <strong>{filteredJobs.length}</strong></span>
                    <div className="pagination">
                      <label className="page-size"><span>Rows</span><select value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(1); }}><option value={10}>10</option><option value={25}>25</option><option value={50}>50</option></select></label>
                      <button aria-label="Previous page" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>‹</button>
                      <span className="page-number">{page} / {pageCount}</span>
                      <button aria-label="Next page" disabled={page >= pageCount} onClick={() => setPage((value) => Math.min(pageCount, value + 1))}>›</button>
                    </div>
                  </footer>
                </div>
              )}
            </>
          )}
          <footer className="page-footer"><span>Made for a more intentional search.</span><span>Private by design <b>·</b> Runs on your machine</span></footer>
        </section>
      </section>

      {selectedJob && (
        <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedJob(null); }}>
          <section className="detail-panel" role="dialog" aria-modal="true" aria-labelledby="detail-title">
            <div className="detail-topline"><span className="step-label">OPPORTUNITY DETAILS</span><button className="close-button" aria-label="Close details" onClick={() => setSelectedJob(null)}>×</button></div>
            <span className="detail-category">{text(selectedJob.category)}</span>
            <h2 id="detail-title">{text(selectedJob.title)}</h2>
            <p className="detail-company">{text(selectedJob.company)} <span>·</span> {text(selectedJob.location)}</p>
            <div className="detail-meta"><span>{text(selectedJob.employment_type)}</span><span>{text(selectedJob.seniority)}</span><span>Posted {dateLabel(selectedJob.posted_date)}</span></div>
            <div className="detail-divider" />
            <h3>About the role</h3>
            <div className="job-description">{text(selectedJob.description) === "—" ? "No description was included in this listing." : String(selectedJob.description)}</div>
            {selectedJob.summary && <><h3 className="summary-heading">A quick summary</h3><p className="detail-summary">{String(selectedJob.summary)}</p></>}
            <div className="detail-bottom"><span>Match score</span><strong>{Number(selectedJob.score ?? 0).toFixed(0)}<small> / 100</small></strong></div>
          </section>
        </div>
      )}
    </main>
  );
}

/** Render the active sort direction or the neutral sort indicator. */
function SortMark({ active, direction }: { active: boolean; direction: "asc" | "desc" }) {
  return <span className={`sort-mark ${active ? "sort-active" : ""}`}>{active ? (direction === "asc" ? "↑" : "↓") : "↕"}</span>;
}
