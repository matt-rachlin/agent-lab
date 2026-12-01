import { useState } from "react";
import {
  type DiffClass,
  type DiffEntry,
  type ForkResult,
  type RunDiff as RunDiffData,
  api,
} from "./api";
import { navigate } from "./router";

// Run Diff + Fork / Intervention (spec §5 B4 + F1). Two panes:
//  • DIFF — align two runs' event logs (best on a run vs its fork) and read where
//    they diverge: counts per class, the divergence point, and the token delta.
//  • FORK — the what-if intervention primitive: branch a run at a seq. The new run
//    replays the shared prefix from the content-addressed cache (zero token
//    re-spend), the foundation of counterfactual intervention (design §3.9).

// Per-class colour + label. same=dim, changed=warn, only_in_a/b=accent (spec).
const CLASS_META: Record<DiffClass, { label: string; short: string }> = {
  same: { label: "same", short: "=" },
  changed: { label: "changed", short: "≠" },
  only_in_a: { label: "only in A", short: "A◂" },
  only_in_b: { label: "only in B", short: "▸B" },
};

function EntryRow({ e, diverged }: { e: DiffEntry; diverged: boolean }) {
  const meta = CLASS_META[e.kind];
  const seqA = e.a_seq === null ? "·" : String(e.a_seq);
  const seqB = e.b_seq === null ? "·" : String(e.b_seq);
  return (
    <div className={`diff-entry${diverged ? " diverged" : ""}`}>
      <span className="diff-idx mono-dim">{e.index}</span>
      <span className={`diff-class ${e.kind}`}>{meta.short}</span>
      <span className="diff-seqs mono-dim">
        a{seqA}/b{seqB}
      </span>
      <span className="diff-type">{e.type}</span>
      <span className="diff-snippet mono-dim">
        {e.detail ? `${e.detail} — ` : ""}
        {e.snippet}
      </span>
    </div>
  );
}

function SummaryBar({ d }: { d: RunDiffData }) {
  const c = d.counts;
  const div = d.divergence;
  return (
    <div className="diff-summary">
      <span className="diff-chip same">same {c.same}</span>
      <span className="diff-chip changed">changed {c.changed}</span>
      <span className="diff-chip only_in_a">only A {c.only_in_a}</span>
      <span className="diff-chip only_in_b">only B {c.only_in_b}</span>
      <span className="diff-chip divergence">
        {d.identical || !div
          ? "identical — no divergence"
          : `diverges @ index ${div.index} (${CLASS_META[div.kind].label})`}
      </span>
      <span
        className={`diff-chip tokens${d.token_delta === 0 ? "" : " nonzero"}`}
      >
        tokens a{d.tokens_a}/b{d.tokens_b} · Δ{d.token_delta}
      </span>
    </div>
  );
}

export function RunDiff() {
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [diff, setDiff] = useState<RunDiffData | null>(null);
  const [diffMsg, setDiffMsg] = useState<string | null>(null);
  const [diffBusy, setDiffBusy] = useState(false);

  const [forkId, setForkId] = useState("");
  const [forkSeq, setForkSeq] = useState("");
  const [forkResult, setForkResult] = useState<ForkResult | null>(null);
  const [forkMsg, setForkMsg] = useState<string | null>(null);
  const [forkBusy, setForkBusy] = useState(false);

  const runDiff = async () => {
    const ta = a.trim();
    const tb = b.trim();
    if (!ta || !tb) return;
    setDiffBusy(true);
    try {
      const r = await api.diff(ta, tb);
      setDiff(r);
      setDiffMsg(null);
    } catch (e) {
      setDiff(null);
      const s = String(e);
      // A diff 404s when either run has no events in the log (spec) — degrade to
      // a friendly note rather than a raw error. Diffing works best on a run vs
      // its own fork; unrelated runs commonly have nothing to align.
      setDiffMsg(
        s.includes("404")
          ? "No diff — one of these run ids has no events in the log. Diffing works best on a run vs its own fork."
          : `Could not diff: ${s}`,
      );
    } finally {
      setDiffBusy(false);
    }
  };

  const runFork = async () => {
    const id = forkId.trim();
    const seq = Number.parseInt(forkSeq, 10);
    if (!id || Number.isNaN(seq) || seq < 0) {
      setForkMsg("Enter a run id and a non-negative seq to fork at.");
      return;
    }
    if (
      !window.confirm(
        `Fork ${id} at seq ${seq}?\n\nThis creates a NEW run that replays the shared prefix from the content-addressed cache (zero token re-spend), then branches.`,
      )
    )
      return;
    setForkBusy(true);
    try {
      const r = await api.fork(id, seq);
      setForkResult(r);
      setForkMsg(null);
    } catch (e) {
      setForkResult(null);
      setForkMsg(`Could not fork: ${String(e)}`);
    } finally {
      setForkBusy(false);
    }
  };

  // Convenience: after a fork, offer to diff the new run against its parent.
  const diffFork = (r: ForkResult) => {
    setA(r.parent);
    setB(r.forked_run_id);
    setForkResult(null);
    void (async () => {
      setDiffBusy(true);
      try {
        const d = await api.diff(r.parent, r.forked_run_id);
        setDiff(d);
        setDiffMsg(null);
      } catch (e) {
        setDiff(null);
        setDiffMsg(`Could not diff: ${String(e)}`);
      } finally {
        setDiffBusy(false);
      }
    })();
  };

  return (
    <div className="stage">
      <h1>Run Diff + Fork</h1>
      <div className="sub">
        Align two runs' event logs to read where they diverge, and fork a run at
        a seq to branch a counterfactual. A fork replays the shared prefix from
        the content-addressed cache — zero token re-spend — the foundation of
        what-if intervention.
      </div>

      {/* ── DIFF ─────────────────────────────────────────────────────────── */}
      <div className="diff-panel">
        <div className="pane-title">diff two runs</div>
        <div className="diff-inputs">
          <input
            className="dispatch-input"
            type="text"
            value={a}
            placeholder="run id A"
            aria-label="run id A"
            onChange={(e) => setA(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && runDiff()}
          />
          <span className="diff-vs mono-dim">vs</span>
          <input
            className="dispatch-input"
            type="text"
            value={b}
            placeholder="run id B"
            aria-label="run id B"
            onChange={(e) => setB(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && runDiff()}
          />
          <button
            type="button"
            className="steer confirm"
            disabled={diffBusy || !a.trim() || !b.trim()}
            onClick={runDiff}
          >
            {diffBusy ? "diffing…" : "diff"}
          </button>
        </div>

        {diffMsg && <div className="empty">{diffMsg}</div>}

        {diff && (
          <div className="diff-result">
            <div className="diff-heads mono-dim">
              <span className="diff-head-a">A · {diff.run_a}</span>
              <span className="diff-head-b">B · {diff.run_b}</span>
            </div>
            <SummaryBar d={diff} />
            <div className="diff-list">
              {diff.entries.map((e) => (
                <EntryRow
                  key={e.index}
                  e={e}
                  diverged={diff.divergence?.index === e.index}
                />
              ))}
            </div>
          </div>
        )}
      </div>

      {/* ── FORK ─────────────────────────────────────────────────────────── */}
      <div className="diff-panel">
        <div className="pane-title">fork a run (what-if intervention)</div>
        <div className="diff-inputs">
          <input
            className="dispatch-input"
            type="text"
            value={forkId}
            placeholder="run id to fork"
            aria-label="run id to fork"
            onChange={(e) => setForkId(e.target.value)}
          />
          <span className="diff-vs mono-dim">@ seq</span>
          <input
            className="dispatch-input diff-seq-input"
            type="number"
            min={0}
            value={forkSeq}
            placeholder="0"
            aria-label="fork at seq"
            onChange={(e) => setForkSeq(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && runFork()}
          />
          <button
            type="button"
            className="steer confirm"
            disabled={forkBusy || !forkId.trim()}
            onClick={runFork}
          >
            {forkBusy ? "forking…" : "fork"}
          </button>
        </div>

        {forkMsg && <div className="empty">{forkMsg}</div>}

        {forkResult && (
          <div className="fork-result">
            <div className="banner-confirm fork-ok">
              ✔ forked → {forkResult.forked_run_id}
            </div>
            <div className="fork-note mono-dim">
              branched from {forkResult.parent} at seq {forkResult.at_seq}. The
              shared prefix was replayed from the content-addressed cache — zero
              token re-spend.
            </div>
            <div className="fork-actions">
              <button
                type="button"
                className="steer confirm"
                onClick={() => navigate(`run/${forkResult.forked_run_id}`)}
              >
                open cockpit ↗
              </button>
              <button
                type="button"
                className="steer"
                onClick={() => diffFork(forkResult)}
              >
                diff vs parent
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
