import { useEffect, useMemo, useState } from "react";
import {
  type ArtifactLineage,
  type ArtifactScore,
  type GalleryArtifact,
  api,
} from "./api";
import { navigate } from "./router";

// Generated-artifact gallery (plan §5, "Gallery" row). A masonry grid of
// thumbnails with modality filter tabs; clicking a tile opens a detail pane
// (full image, prompt, seeds, scores, C2PA badge, lineage chain). Polls
// /api/diffusion/gallery every 3s off the GpuModels skeleton — a failed pull
// degrades to the last snapshot rather than throwing into render. Reads only;
// the Phase-2 smoke has not produced pixels yet, hence the explicit empty state.

const POLL_MS = 3000;

// Modality tabs. `all` is the default; the rest mirror the gen_artifacts
// modality domain. Filtering is client-side so tab switches are instant.
const MODALITIES = ["all", "image", "video", "audio", "3d"] as const;
type ModalityTab = (typeof MODALITIES)[number];

function idKey(id: string | number): string {
  return String(id);
}

// scores is a LIST of score objects (§5). Sorted by value desc (nulls last),
// top-N shown on the tile / all shown in the detail pane.
function sortedScores(scores: ArtifactScore[]): ArtifactScore[] {
  return [...(scores ?? [])].sort(
    (a, b) =>
      (b.value ?? Number.NEGATIVE_INFINITY) -
      (a.value ?? Number.NEGATIVE_INFINITY),
  );
}

function scoreKey(s: ArtifactScore): string {
  return `${s.metric}·${s.metric_version ?? ""}·${s.judge_model ?? ""}`;
}

function fmtScore(v: number | null): string {
  return v != null && Number.isFinite(v) ? v.toFixed(2) : "—";
}

function shortSha(sha: string): string {
  return sha ? sha.slice(0, 10) : "—";
}

function fmtBytes(b: number | null): string | null {
  if (b == null) return null;
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(1)} MB`;
}

function fmtDuration(d: number | null): string | null {
  return d == null ? null : `${d.toFixed(1)}s`;
}

// ── Lineage chain (ancestry → selected) ─────────────────────────────────────
// gen_lineage is a DAG; refine loops / i2v chains are near-linear. The lineage
// endpoint returns `parents`/`children` edge lists ({artifact_id (child side),
// parent_artifact_id, edge_kind}), not node objects — so we derive the ancestry
// path (root → … → selected) from the parent edges and render an id-based chain
// (no per-node thumbnails on the wire). This is the deliverable-#4 "simple chain
// in the detail pane" choice: TrajectoryViewer renders event-log STEPS, a poor
// fit for an artifact PARENT DAG. Workflow (refine-loop) runs that ARE substrate
// runs still reuse TrajectoryViewer via the run_ref deep-link below.
function ancestryChain(
  lin: ArtifactLineage,
  selectedId: string | number,
): { id: string; edgeKind: string | null }[] {
  const parentOf = new Map<string, { parent: string; kind: string }>();
  for (const e of lin.parents ?? [])
    parentOf.set(idKey(e.artifact_id), {
      parent: idKey(e.parent_artifact_id),
      kind: e.edge_kind,
    });

  // Walk parents up from the selected artifact, guarding against cycles.
  const rev: { id: string; edgeKind: string | null }[] = [];
  let cur = idKey(selectedId);
  const seen = new Set<string>();
  rev.push({ id: cur, edgeKind: null });
  seen.add(cur);
  while (parentOf.has(cur)) {
    const step = parentOf.get(cur);
    if (!step || seen.has(step.parent)) break;
    rev.push({ id: step.parent, edgeKind: step.kind });
    seen.add(step.parent);
    cur = step.parent;
  }
  // rev is selected→root; reverse to root→selected, carrying the edge kind that
  // links each node to its child (the next node in display order).
  const forward = rev.reverse();
  return forward.map((step, i) => ({
    id: step.id,
    // the edge kind belongs between this node and the NEXT one
    edgeKind: i < forward.length - 1 ? forward[i + 1].edgeKind : null,
  }));
}

function LineagePane({ artifactId }: { artifactId: string | number }) {
  const [lin, setLin] = useState<ArtifactLineage | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLin(null);
    setErr(null);
    (async () => {
      try {
        const l = await api.artifactLineage(artifactId);
        if (alive) setLin(l);
      } catch (e) {
        if (alive) setErr(String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [artifactId]);

  if (err) return <div className="mono-dim gd-lineage-note">no lineage</div>;
  if (!lin) return <div className="mono-dim gd-lineage-note">loading…</div>;

  const chain = ancestryChain(lin, artifactId);
  const childCount = lin.children?.length ?? 0;
  if (chain.length <= 1 && childCount === 0)
    return (
      <div className="mono-dim gd-lineage-note">
        root artifact — no parents or children recorded
      </div>
    );

  return (
    <div className="lineage-chain">
      {chain.map((step, i) => (
        <span className="pl-chain-step" key={`${step.id}-${i}`}>
          <span
            className={`lineage-node ${step.id === idKey(artifactId) ? "current" : ""}`}
            title={`artifact ${step.id}`}
          >
            <span className="lineage-ph">#{step.id}</span>
          </span>
          {step.edgeKind && (
            <span className="pl-arrow mono-dim" title={step.edgeKind}>
              {step.edgeKind} →
            </span>
          )}
        </span>
      ))}
      {childCount > 0 && (
        <span className="pl-arrow mono-dim" title="descendant edges">
          +{childCount} child{childCount === 1 ? "" : "ren"}
        </span>
      )}
    </div>
  );
}

// ── Media rendering ─────────────────────────────────────────────────────────
// Only an IMAGE renders in an <img>. The server advertises `thumb_url` solely
// for artifacts with an image-renderable thumb (a video/audio/3d artifact with
// no generated still gets null), so the placeholder below is the normal, correct
// path for those modalities — not a failure. `onError` additionally catches an
// artifact whose file has gone away (URL 404s), degrading to the same
// placeholder rather than a broken-image glyph.
function ModalityPlaceholder({
  art,
  className,
  note,
}: {
  art: GalleryArtifact;
  className: string;
  note?: string;
}) {
  return (
    <div className={className}>
      <span className={`modality-tag ${art.modality}`}>{art.modality}</span>
      {note ? <span className="mono-dim">{note}</span> : null}
    </div>
  );
}

function GalleryThumb({ art }: { art: GalleryArtifact }) {
  const [failed, setFailed] = useState(false);
  if (!art.thumb_url || failed)
    return <ModalityPlaceholder art={art} className="gallery-ph" />;
  return (
    <img
      className="gallery-thumb"
      src={art.thumb_url}
      alt={`${art.modality} artifact ${art.id}`}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

// Detail-pane media. `image_url` serves the artifact's real bytes with its true
// content-type (accept-ranges enabled), so video/audio play in place; an <img>
// pointed at those bytes would simply break.
function DetailMedia({ art }: { art: GalleryArtifact }) {
  const [failed, setFailed] = useState(false);
  const src = art.image_url ?? art.thumb_url;
  if (!src || failed)
    return (
      <ModalityPlaceholder
        art={art}
        className="gd-image-ph"
        note="no preview"
      />
    );
  if (art.modality === "video")
    return (
      <video
        className="gd-media"
        src={src}
        controls
        muted
        loop
        playsInline
        onError={() => setFailed(true)}
      />
    );
  if (art.modality === "audio")
    return (
      // biome-ignore lint/a11y/useMediaCaption: a generated waveform has no dialogue to caption.
      <audio
        className="gd-media gd-audio"
        src={src}
        controls
        onError={() => setFailed(true)}
      />
    );
  if (art.modality === "image")
    return (
      <img
        src={src}
        alt={`${art.modality} artifact ${art.id}`}
        onError={() => setFailed(true)}
      />
    );
  // 3d (.glb) and any future modality: no inline renderer — link out instead.
  return (
    <ModalityPlaceholder art={art} className="gd-image-ph" note="no preview" />
  );
}

// ── Detail pane ─────────────────────────────────────────────────────────────
function DetailPane({ art }: { art: GalleryArtifact }) {
  const dims = art.width && art.height ? `${art.width}×${art.height}` : null;
  const duration = fmtDuration(art.duration);
  const bytes = fmtBytes(art.bytes);
  const scores = sortedScores(art.scores);

  return (
    <aside className="gallery-detail">
      <div className="pane-title">artifact detail</div>
      <div className="gd-image">
        <DetailMedia art={art} />
      </div>

      <div className="gd-badges">
        <span className={`modality-tag ${art.modality}`}>{art.modality}</span>
        {art.exp_slug && (
          <span className="gd-model mono-dim" title="sourcing experiment">
            {art.exp_slug}
          </span>
        )}
      </div>

      <div className="gd-meta">
        {dims && (
          <div className="gd-row">
            <span className="gd-key">size</span>
            <span className="mono">{dims}</span>
          </div>
        )}
        {duration && (
          <div className="gd-row">
            <span className="gd-key">duration</span>
            <span className="mono">{duration}</span>
          </div>
        )}
        {bytes && (
          <div className="gd-row">
            <span className="gd-key">bytes</span>
            <span className="mono-dim">{bytes}</span>
          </div>
        )}
        <div className="gd-row">
          <span className="gd-key">sha256</span>
          <span className="mono-dim" title={art.sha256}>
            {shortSha(art.sha256)}
          </span>
        </div>
        {art.created_at && (
          <div className="gd-row">
            <span className="gd-key">created</span>
            <span className="mono-dim">{art.created_at}</span>
          </div>
        )}
      </div>

      {scores.length > 0 && (
        <div className="gd-field">
          <div className="gd-label">scores</div>
          <div className="gd-scores">
            {scores.map((s) => (
              <span
                className="score-pill"
                key={scoreKey(s)}
                title={
                  s.judge_model
                    ? `${s.judge_model}${s.metric_version ? ` · ${s.metric_version}` : ""}`
                    : (s.metric_version ?? undefined)
                }
              >
                {s.metric} <b>{fmtScore(s.value)}</b>
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="gd-field">
        <div className="gd-label">lineage</div>
        <LineagePane artifactId={art.id} />
      </div>

      {art.run_ref && (
        <button
          type="button"
          className="traj-link gd-traj"
          onClick={() => navigate(`trajectory/${art.run_ref}`)}
        >
          open workflow trajectory →
        </button>
      )}
    </aside>
  );
}

const PAGE_SIZE = 120;

export function Gallery() {
  const [items, setItems] = useState<GalleryArtifact[] | null>(null);
  const [total, setTotal] = useState(0);
  const [modCounts, setModCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<ModalityTab>("all");
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  // Server-side filter + page: the client used to load only the newest 120 and
  // filter them locally, so 98% of artifacts and every non-image modality were
  // unreachable. Now the active tab is the server `modality` and offset pages.
  useEffect(() => {
    let alive = true;
    const pull = async () => {
      try {
        const page = await api.diffusionGallery(
          PAGE_SIZE,
          offset,
          tab === "all" ? undefined : tab,
        );
        if (!alive) return;
        setItems(page.artifacts ?? []);
        setTotal(page.total ?? 0);
        if (page.modality_counts) setModCounts(page.modality_counts);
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
  }, [tab, offset]);

  const allCount = useMemo(
    () => Object.values(modCounts).reduce((a, b) => a + b, 0),
    [modCounts],
  );

  const shown = items ?? [];
  const selected = useMemo(
    () => shown.find((a) => idKey(a.id) === selectedId) ?? null,
    [shown, selectedId],
  );

  const pick = (m: ModalityTab) => {
    setTab(m);
    setOffset(0);
    setSelectedId(null);
  };
  const goPage = (next: number) => {
    setOffset(Math.max(0, next));
    setSelectedId(null);
  };
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_SIZE < total;

  return (
    <div className="stage">
      <h1>Gallery</h1>
      <div className="sub">
        Generated artifacts across image / video / audio / 3D —
        content-addressed on /home, scored + C2PA-provenanced. Read-only.
        {error ? " — degraded, showing last snapshot." : ""}
      </div>

      <div className="filters">
        {MODALITIES.map((m) => {
          const n = m === "all" ? allCount : (modCounts[m] ?? 0);
          return (
            <button
              type="button"
              key={m}
              className={m === tab ? "active" : ""}
              onClick={() => pick(m)}
            >
              {m}
              <span className="mono-dim"> · {n}</span>
            </button>
          );
        })}
      </div>

      {total > 0 && (
        <div className="filters gallery-pager">
          <span className="mono-dim">
            showing {from}–{to} of {total}
          </span>
          <button
            type="button"
            disabled={!hasPrev}
            onClick={() => goPage(offset - PAGE_SIZE)}
          >
            ‹ prev
          </button>
          <button
            type="button"
            disabled={!hasNext}
            onClick={() => goPage(offset + PAGE_SIZE)}
          >
            next ›
          </button>
        </div>
      )}

      {items === null ? (
        <div className="empty">connecting…</div>
      ) : shown.length === 0 ? (
        <div className="empty">
          {allCount === 0
            ? "no artifacts yet — Phase 2 smoke pending."
            : `no ${tab} artifacts yet.`}
        </div>
      ) : (
        <div className={`gallery-layout ${selected ? "with-detail" : ""}`}>
          <div className="gallery-grid">
            {shown.map((a) => {
              const top = sortedScores(a.scores)[0];
              const isSel = idKey(a.id) === selectedId;
              const label = a.exp_slug ?? idKey(a.id);
              return (
                <button
                  type="button"
                  key={idKey(a.id)}
                  className={`gallery-cell ${isSel ? "selected" : ""}`}
                  onClick={() => setSelectedId(isSel ? null : idKey(a.id))}
                  title={label}
                >
                  <GalleryThumb art={a} />
                  <div className="gallery-cell-meta">
                    <span className={`modality-tag ${a.modality}`}>
                      {a.modality}
                    </span>
                    {top ? (
                      <span className="score-pill sm">
                        {top.metric} <b>{fmtScore(top.value)}</b>
                      </span>
                    ) : null}
                  </div>
                </button>
              );
            })}
          </div>

          {selected && <DetailPane art={selected} />}
        </div>
      )}
    </div>
  );
}
