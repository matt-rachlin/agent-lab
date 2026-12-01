import { useEffect, useMemo, useState } from "react";
import { type Prompt, type SideEffect, type Tool, api } from "./api";

// Tool Composer + Prompt Lab (spec §5 C4 + C3). Read-only inventory of the two
// content-addressed surfaces that arm a body: the 22 registered agent tools
// (each carrying a declared side-effect class that drives the ADR-013 gate) and
// the ADR-034 prompt registry. The security point of the tool table is to make
// the `irreversible` class (shell_exec) impossible to overlook — arming a body
// with it is a real security decision, not a convenience. Both pulls degrade to
// empty rather than throwing into render.

// Risk order, dim → red. Drives both the filter-bar order and the row sort so
// the dangerous tools cluster at the bottom of the table.
const RISK_ORDER: SideEffect[] = [
  "read",
  "external_read",
  "write_local",
  "exec",
  "irreversible",
  "unknown",
];

function riskRank(se: SideEffect): number {
  const i = RISK_ORDER.indexOf(se);
  return i === -1 ? RISK_ORDER.length : i;
}

// Short-form sha256 for the registry table — enough to recognise, not to read.
function shortSha(sha: string): string {
  return sha ? sha.slice(0, 12) : "—";
}

export function ToolCatalog() {
  const [tools, setTools] = useState<Tool[]>([]);
  const [prompts, setPrompts] = useState<Prompt[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [seFilter, setSeFilter] = useState<SideEffect | "all">("all");

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      const [t, p] = await Promise.allSettled([api.tools(), api.prompts()]);
      if (!alive) return;
      if (t.status === "fulfilled") setTools(t.value);
      if (p.status === "fulfilled") setPrompts(p.value);
      setError(
        [t, p].some((r) => r.status === "rejected")
          ? "one or more pulls degraded"
          : null,
      );
      setLoaded(true);
    };
    void pull();
    return () => {
      alive = false;
    };
  }, []);

  // Distinct side-effect classes present, counted for the filter bar and ordered
  // by risk so the buttons read dim → red left to right.
  const seCounts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const t of tools) c[t.side_effect] = (c[t.side_effect] ?? 0) + 1;
    return c;
  }, [tools]);
  const seClasses = useMemo(
    () =>
      (Object.keys(seCounts) as SideEffect[]).sort(
        (a, b) => riskRank(a) - riskRank(b),
      ),
    [seCounts],
  );

  const irreversibleCount = seCounts.irreversible ?? 0;

  // Filtered + risk-sorted (name-tiebroken) rows.
  const rows = useMemo(() => {
    let r = tools;
    if (seFilter !== "all") r = r.filter((t) => t.side_effect === seFilter);
    return [...r].sort(
      (a, b) =>
        riskRank(a.side_effect) - riskRank(b.side_effect) ||
        a.name.localeCompare(b.name),
    );
  }, [tools, seFilter]);

  return (
    <div className="stage">
      <h1>Tool Catalog</h1>
      <div className="sub">
        The tool inventory and prompt registry that arm a body — {tools.length}{" "}
        tools, {prompts.length} prompt{prompts.length === 1 ? "" : "s"}.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {/* ── Tool catalog (C4) ─────────────────────────────────────────────── */}
      <div className="lane-title">tools · {rows.length} shown</div>
      <div className="sub tc-security-note">
        Side-effect class arms the ADR-013 gate. Arming a body with an{" "}
        <span className="side-effect irreversible">irreversible</span>-class
        tool (shell_exec) is a security decision, not a convenience.
      </div>

      <div className="filters">
        <button
          type="button"
          className={seFilter === "all" ? "active" : ""}
          onClick={() => setSeFilter("all")}
        >
          all · {tools.length}
        </button>
        {seClasses.map((se) => (
          <button
            type="button"
            key={se}
            className={seFilter === se ? "active" : ""}
            onClick={() => setSeFilter(se)}
          >
            {se} · {seCounts[se]}
          </button>
        ))}
      </div>

      {irreversibleCount > 0 && seFilter !== "irreversible" && (
        <div className="tc-danger-banner">
          ⚠ {irreversibleCount} irreversible-class tool
          {irreversibleCount === 1 ? "" : "s"} in this catalog — highlighted
          below.
        </div>
      )}

      {rows.length === 0 ? (
        <div className="empty">no tools{loaded ? "" : " — connecting…"}</div>
      ) : (
        <div className="tc-scroll">
          <table className="fleet">
            <thead>
              <tr>
                <th>tool</th>
                <th>side-effect</th>
                <th>module</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr
                  key={t.name}
                  className={
                    t.side_effect === "irreversible" ? "tc-irreversible" : ""
                  }
                >
                  <td className="tc-tool-name">{t.name}</td>
                  <td>
                    <span className={`side-effect ${t.side_effect}`}>
                      {t.side_effect}
                    </span>
                  </td>
                  <td className="mono-dim">{t.module}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ── Prompt registry (C3) ──────────────────────────────────────────── */}
      <div className="lane-title">
        prompt registry · ADR-034 · {prompts.length}
      </div>
      {prompts.length === 0 ? (
        <div className="empty">
          {loaded
            ? "the prompt registry is empty — prompts are content-addressed on first registration (ADR-034)."
            : "connecting…"}
        </div>
      ) : (
        <>
          {prompts.length < 3 && (
            <div className="sub">
              The registry is sparse — most prompts are still inline; only
              content-addressed ones (ADR-034) appear here.
            </div>
          )}
          <div className="tc-scroll">
            <table className="fleet">
              <thead>
                <tr>
                  <th>name</th>
                  <th>version</th>
                  <th>sha256</th>
                  <th>body len</th>
                </tr>
              </thead>
              <tbody>
                {prompts.map((p) => (
                  <tr key={`${p.name}@${p.version}:${p.sha256}`}>
                    <td>{p.name}</td>
                    <td className="mono-dim">{p.version}</td>
                    <td className="mono-dim" title={p.sha256}>
                      {shortSha(p.sha256)}
                    </td>
                    <td className="mono-dim">{p.body_len}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
