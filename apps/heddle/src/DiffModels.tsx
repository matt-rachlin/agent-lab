import { useEffect, useMemo, useState } from "react";
import { type DiffModel, api } from "./api";

// Diffusion model / LoRA registry (plan §5, "Model/LoRA registry" row). A
// read-only table over gen_models that makes the ADR-D3 licensing policy VISIBLE:
// the license badge column is the point of the view. Polls /api/diffusion/models
// off the GpuModels skeleton; a failed pull degrades to the last snapshot.

const POLL_MS = 5000;

type BadgeTier = "commercial" | "community" | "non-commercial";

// Badge tier derivation — driven by the authoritative `commercial_ok` STRING
// enum ("true"|"false"|"conditional"), `internal_only`, and the presence of a
// `revenue_or_mau_gate`. Ordering: an explicit "false" is non-commercial (red);
// a "conditional" grant, a revenue/MAU gate, or an internal-only flag is
// community/gated (amber); a clean "true" is commercial (green). NB: switch on
// the STRING, never truthiness — "false" is a truthy string.
function badgeTier(m: DiffModel): BadgeTier {
  if (m.commercial_ok === "false") return "non-commercial";
  // Fail SAFE: only a clean, ungated, non-internal "true" is commercial-green.
  // Anything else — "conditional", a revenue/MAU gate, internal-only, OR an
  // unexpected/null value — is community/gated (amber), never silently green.
  if (
    m.commercial_ok === "true" &&
    m.revenue_or_mau_gate == null &&
    !m.internal_only
  )
    return "commercial";
  return "community";
}

const BADGE_LABEL: Record<BadgeTier, string> = {
  commercial: "commercial",
  community: "community / gated",
  "non-commercial": "non-commercial",
};

function LicenseBadge({ m }: { m: DiffModel }) {
  const tier = badgeTier(m);
  const title = [
    m.license_id ?? "unknown license",
    m.revenue_or_mau_gate ? `gate: ${m.revenue_or_mau_gate}` : null,
    m.internal_only ? "internal-only" : null,
    m.output_rights ? `output: ${m.output_rights}` : null,
    m.jurisdiction_exclusions.length > 0
      ? `excluded: ${m.jurisdiction_exclusions.join(", ")}`
      : null,
    m.scanned ? null : "unscanned",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <span className="lic-cell">
      <span className={`lic-badge ${tier}`} title={title}>
        {BADGE_LABEL[tier]}
        {m.license_id ? (
          <span className="lic-id mono-dim"> · {m.license_id}</span>
        ) : null}
      </span>
      {m.internal_only ? (
        <span className="lic-flag" title="internal-only pool (intent-gated)">
          internal
        </span>
      ) : null}
      {m.jurisdiction_exclusions.length > 0 ? (
        <span
          className="lic-flag"
          title={`excluded jurisdictions: ${m.jurisdiction_exclusions.join(", ")}`}
        >
          geo
        </span>
      ) : null}
    </span>
  );
}

export function DiffModels() {
  const [models, setModels] = useState<DiffModel[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const m = await api.diffusionModels();
        if (!alive) return;
        setModels(m);
        setError(null);
      } catch (e) {
        if (alive) setError(String(e));
      }
    };
    void pull();
    const t = window.setInterval(pull, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  const tally = useMemo(() => {
    const t: Record<BadgeTier, number> = {
      commercial: 0,
      community: 0,
      "non-commercial": 0,
    };
    for (const m of models ?? []) t[badgeTier(m)] += 1;
    return t;
  }, [models]);

  return (
    <div className="stage">
      <h1>Diffusion Models</h1>
      <div className="sub">
        License-aware model + LoRA registry (ADR-D3). The badge is the policy:
        commercial-clean pools are agent-selectable by default; internal-only
        and non-commercial models require an explicit intent flag.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      {models && models.length > 0 && (
        <div className="lic-tally">
          <span className="lic-badge commercial">
            commercial <b>{tally.commercial}</b>
          </span>
          <span className="lic-badge community">
            community <b>{tally.community}</b>
          </span>
          <span className="lic-badge non-commercial">
            non-commercial <b>{tally["non-commercial"]}</b>
          </span>
        </div>
      )}

      {models === null ? (
        <div className="empty">connecting…</div>
      ) : models.length === 0 ? (
        <div className="empty">
          registry empty — Phase 1 registry load pending.
        </div>
      ) : (
        <div className="tc-scroll">
          <table className="fleet">
            <thead>
              <tr>
                <th>model</th>
                <th>family</th>
                <th>VRAM class</th>
                <th>format</th>
                <th>license</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.id}>
                  <td className="tc-tool-name">
                    {m.id}
                    {m.params ? (
                      <span className="mono-dim"> · {m.params}</span>
                    ) : null}
                    {m.quant ? (
                      <span className="mono-dim"> · {m.quant}</span>
                    ) : null}
                  </td>
                  <td className="mono-dim">{m.family ?? "—"}</td>
                  <td>
                    {m.vram_class ? (
                      <span className="vram-class">{m.vram_class}</span>
                    ) : (
                      <span className="mono-dim">—</span>
                    )}
                  </td>
                  <td>
                    <span className="fmt-chip" title="loadable format">
                      {m.format ?? "—"}
                    </span>
                  </td>
                  <td>
                    <LicenseBadge m={m} />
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
