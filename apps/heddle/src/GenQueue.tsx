import { useCallback, useEffect, useMemo, useState } from "react";
import { type DiffJob, type DiffModel, type GenJobRequest, api } from "./api";

// Generation queue (plan §5, "Generation queue" row). Live job list over
// gen_jobs + a minimal generate form that POSTs to /api/diffusion/jobs (202
// {job_id}). This view INHERITS the F3 spawn→visible race: a just-accepted job
// 404s / is absent from the list identically to a bogus id until the backend
// registers it. So the submit is OPTIMISTIC — we hold a local "queued (pending
// visibility)" row keyed by the returned job_id and reconcile it against the
// poll until the real row appears (retry-until-visible). Polls every 2.5s.

const POLL_MS = 2500;
// How long we keep retrying to see an optimistic job before flagging it stale
// (still shown, still polled — just visually marked so it isn't mistaken for
// silent success).
const VISIBLE_GRACE_MS = 30_000;

const SIZES = ["1024x1024", "1024x576", "768x768", "832x1216", "512x512"];
const PAGE_SIZE = 100;
const STATUS_TABS = [
  "all",
  "queued",
  "running",
  "succeeded",
  "failed",
] as const;
type StatusTab = (typeof STATUS_TABS)[number];

// Optimistic client-side record for a just-submitted job not yet in the poll.
interface Optimistic {
  jobId: string;
  prompt: string;
  modelId: string;
  submittedAt: number;
}

// Map a free-form job.state to a shared .status-pill class.
function pillClass(state: string): string {
  const s = state.toLowerCase();
  if (s === "done" || s === "success" || s === "finished") return "success";
  if (s === "error" || s === "errored" || s === "failed") return "failed";
  if (s === "running" || s === "generating") return "running";
  if (s === "queued" || s === "pending" || s === "submitted") return "queued";
  if (s === "killed" || s === "cancelled" || s === "canceled") return "killed";
  return "other";
}

function isCloud(job: DiffJob): boolean {
  return (
    job.cost_usd != null ||
    (job.backend != null &&
      /cloud|openart|replicate|runpod|fal/i.test(job.backend))
  );
}

function fmtCost(usd: number | null | undefined): string {
  if (usd == null) return "—";
  return `$${usd.toFixed(2)}`;
}

function fmtTime(ts: string | null | undefined): string {
  return ts ?? "—";
}

export function GenQueue() {
  const [jobs, setJobs] = useState<DiffJob[] | null>(null);
  const [total, setTotal] = useState(0);
  const [statusTab, setStatusTab] = useState<StatusTab>("all");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState<DiffModel[]>([]);
  const [optimistic, setOptimistic] = useState<Optimistic[]>([]);

  // form state
  const [prompt, setPrompt] = useState("");
  const [modelId, setModelId] = useState("");
  const [seed, setSeed] = useState("");
  const [size, setSize] = useState(SIZES[0]);
  const [intent, setIntent] = useState<"commercial" | "internal">("commercial");
  const [busy, setBusy] = useState(false);
  const [submitErr, setSubmitErr] = useState<string | null>(null);
  const [nowTick, setNowTick] = useState(Date.now());
  // Idempotency key for the current submit attempt-group: generated on first
  // submit, reused across retries (so a re-send after a transient error is
  // deduped server-side), cleared on success or when any form field changes
  // (which starts a fresh attempt-group).
  const [idemKey, setIdemKey] = useState<string | null>(null);
  const resetIdem = useCallback(() => setIdemKey(null), []);

  const pull = useCallback(async () => {
    try {
      const page = await api.diffusionJobs(
        statusTab === "all" ? undefined : statusTab,
        PAGE_SIZE,
        offset,
      );
      const j = page.jobs;
      setJobs(j);
      setTotal(page.total ?? j.length);
      setError(null);
      // Reconcile: drop optimistic rows the poll now covers.
      setOptimistic((prev) => {
        const seen = new Set(j.map((x) => String(x.id)));
        return prev.filter((o) => !seen.has(o.jobId));
      });
    } catch (e) {
      setError(String(e));
    }
  }, [statusTab, offset]);

  useEffect(() => {
    let alive = true;
    void pull();
    const t = window.setInterval(() => {
      if (alive) {
        void pull();
        setNowTick(Date.now());
      }
    }, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [pull]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const m = await api.diffusionModels();
        if (alive) setModels(m);
      } catch {
        if (alive) setModels([]);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Model pool for the picker: intent gates it. Default (commercial) is the
  // clean pool — commercial_ok==="true" AND internal_only===false (switch on the
  // STRING enum, not truthiness — "false" is a truthy string). The "internal"
  // intent widens to all models.
  const pool = useMemo(
    () =>
      intent === "commercial"
        ? models.filter((m) => m.commercial_ok === "true" && !m.internal_only)
        : models,
    [models, intent],
  );

  useEffect(() => {
    // Keep the selected model valid as the pool changes.
    if (pool.length === 0) {
      setModelId("");
    } else if (!pool.some((m) => m.id === modelId)) {
      setModelId(pool[0].id);
    }
  }, [pool, modelId]);

  const submit = async () => {
    if (!prompt.trim() || !modelId) return;
    setBusy(true);
    setSubmitErr(null);
    // One key per attempt-group; reuse across retries so the server dedupes a
    // re-send (idempotent_replay). crypto.randomUUID is available on the loopback
    // origin this control-gated surface serves.
    const key = idemKey ?? crypto.randomUUID();
    if (idemKey === null) setIdemKey(key);
    // Extra form fields (size/intent) belong INSIDE `request`, not top-level.
    const req: GenJobRequest = {
      prompt: prompt.trim(),
      backend: "diffusers_local",
      model_id: modelId,
      seed: seed.trim() === "" ? null : Number(seed),
      modality: "image",
      request: { size, intent },
      idempotency_key: key,
    };
    try {
      const res = await api.submitDiffusionJob(req);
      // Optimistic-queued: show it immediately even though the poll may 404 it
      // for a beat (the F3 race). Keyed on job_id and reconciled away once the
      // poll sees it. An idempotent replay may return an id already tracked —
      // dedupe rather than double-adding.
      setOptimistic((prev) => {
        const jid = String(res.job_id);
        if (prev.some((o) => o.jobId === jid)) return prev;
        return [
          {
            jobId: jid,
            prompt: req.prompt,
            modelId: modelId,
            submittedAt: Date.now(),
          },
          ...prev,
        ];
      });
      setPrompt("");
      setIdemKey(null); // success → next submit is a fresh attempt-group
      void pull();
    } catch (e) {
      // Control-gated: a non-loopback caller gets a 403. Surface it clearly;
      // keep the idempotency key so a retry reuses it.
      const msg = String(e);
      setSubmitErr(
        /\b403\b/.test(msg)
          ? `control-gated: generation is loopback-only (${msg})`
          : msg,
      );
    } finally {
      setBusy(false);
    }
  };

  // Optimistic rows still not covered by the poll (pending visibility).
  const jobIds = useMemo(
    () => new Set((jobs ?? []).map((j) => String(j.id))),
    [jobs],
  );
  // Optimistic rows belong only on the newest, unfiltered page.
  const showPending = offset === 0 && statusTab === "all";
  const pending = showPending
    ? optimistic.filter((o) => !jobIds.has(o.jobId))
    : [];

  const pickStatus = (s: StatusTab) => {
    setStatusTab(s);
    setOffset(0);
  };
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_SIZE < total;

  return (
    <div className="stage">
      <h1>Generation Queue</h1>
      <div className="sub">
        Live generation jobs over gen_jobs + a minimal generate form. Submits
        are optimistic (202-queued) and reconciled against the poll — a fresh
        job may lag the list for a beat.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* ── Generate form ──────────────────────────────────────────────────── */}
      <div className="chat-form gen-form">
        <label>
          prompt
          <textarea
            value={prompt}
            placeholder="a studio product photo of…"
            onChange={(e) => {
              setPrompt(e.target.value);
              resetIdem();
            }}
          />
        </label>
        <div className="gen-form-row">
          <label>
            intent
            <select
              value={intent}
              onChange={(e) => {
                setIntent(
                  e.target.value === "internal" ? "internal" : "commercial",
                );
                resetIdem();
              }}
            >
              <option value="commercial">commercial (clean pool)</option>
              <option value="internal">internal (all models)</option>
            </select>
          </label>
          <label>
            model
            <select
              value={modelId}
              onChange={(e) => {
                setModelId(e.target.value);
                resetIdem();
              }}
              disabled={pool.length === 0}
            >
              {pool.length === 0 ? (
                <option value="">(no models)</option>
              ) : (
                pool.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.id}
                  </option>
                ))
              )}
            </select>
          </label>
          <label>
            size
            <select
              value={size}
              onChange={(e) => {
                setSize(e.target.value);
                resetIdem();
              }}
            >
              {SIZES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label>
            seed
            <input
              className="dispatch-input"
              type="text"
              inputMode="numeric"
              value={seed}
              placeholder="random"
              onChange={(e) => {
                setSeed(e.target.value);
                resetIdem();
              }}
            />
          </label>
        </div>
        <div className="chat-actions">
          <button
            type="button"
            className="steer confirm"
            disabled={busy || !prompt.trim() || !modelId}
            onClick={submit}
          >
            {busy ? "submitting…" : "generate"}
          </button>
          {submitErr && <span className="err-text">{submitErr}</span>}
        </div>
      </div>

      {/* ── Job list ───────────────────────────────────────────────────────── */}
      <div className="lane-title">jobs</div>
      <div className="filters">
        {STATUS_TABS.map((s) => (
          <button
            type="button"
            key={s}
            className={s === statusTab ? "active" : ""}
            onClick={() => pickStatus(s)}
          >
            {s}
          </button>
        ))}
        {total > 0 && (
          <span className="gallery-pager">
            <span className="mono-dim">
              {from}–{to} of {total}
            </span>
            <button
              type="button"
              disabled={!hasPrev}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              ‹ prev
            </button>
            <button
              type="button"
              disabled={!hasNext}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              next ›
            </button>
          </span>
        )}
      </div>
      {jobs === null ? (
        <div className="empty">connecting…</div>
      ) : jobs.length === 0 && pending.length === 0 ? (
        <div className="empty">
          {statusTab === "all"
            ? "no generation jobs yet — Phase 2 smoke pending."
            : `no ${statusTab} jobs.`}
        </div>
      ) : (
        <div className="tc-scroll">
          <table className="fleet">
            <thead>
              <tr>
                <th>job</th>
                <th>state</th>
                <th>prompt</th>
                <th>model</th>
                <th>seed</th>
                <th>backend</th>
                <th>started</th>
                <th>finished</th>
                <th>cost</th>
              </tr>
            </thead>
            <tbody>
              {pending.map((o) => {
                const stale = nowTick - o.submittedAt > VISIBLE_GRACE_MS;
                return (
                  <tr key={`opt-${o.jobId}`} className="gen-optimistic">
                    <td className="mono" title={o.jobId}>
                      {o.jobId}
                    </td>
                    <td>
                      <span className="status-pill queued">queued</span>
                      <span
                        className="mono-dim gen-pending"
                        title="accepted (202) — awaiting the queue poll to see it (F3 race)"
                      >
                        {stale ? " · not visible yet" : " · pending"}
                      </span>
                    </td>
                    <td className="kn-claim mono-dim" title={o.prompt}>
                      {o.prompt}
                    </td>
                    <td className="mono-dim">{o.modelId}</td>
                    <td className="mono-dim">—</td>
                    <td className="mono-dim">—</td>
                    <td className="mono-dim">—</td>
                    <td className="mono-dim">—</td>
                    <td className="mono-dim">—</td>
                  </tr>
                );
              })}
              {jobs.map((j) => (
                <tr key={String(j.id)} className={j.error ? "gen-errored" : ""}>
                  <td className="mono" title={String(j.id)}>
                    {String(j.id)}
                  </td>
                  <td>
                    <span className={`status-pill ${pillClass(j.status)}`}>
                      {j.status}
                    </span>
                    {j.error ? (
                      <span className="err-text gen-err" title={j.error}>
                        {j.error}
                      </span>
                    ) : null}
                  </td>
                  <td
                    className="kn-claim mono-dim"
                    title={j.prompt ?? undefined}
                  >
                    {j.prompt ?? "—"}
                  </td>
                  <td className="mono-dim">{j.model_id ?? "—"}</td>
                  <td className="mono-dim">{j.seed ?? "—"}</td>
                  <td className="mono-dim">{j.backend ?? "—"}</td>
                  <td className="mono-dim">{fmtTime(j.started_at)}</td>
                  <td className="mono-dim">{fmtTime(j.finished_at)}</td>
                  <td className={isCloud(j) ? "gen-cost" : "mono-dim"}>
                    {isCloud(j) ? fmtCost(j.cost_usd) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
