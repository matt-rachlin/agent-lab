# `scripts/`

One-off operator scripts that haven't earned a home in a `lab.*` package yet.

- New per-experiment analyzers must follow
  [`docs/sops/SOP-analyzer-stats-reuse.md`](../docs/sops/SOP-analyzer-stats-reuse.md):
  import `bootstrap_ci` / `pass_caret_k` from `lab.analyze.stats` and prefer
  `lab analyze report <slug>` over standalone scripts.
- Closed-experiment analyzers live under [`_archive/`](_archive/README.md).
  Those files are FROZEN — do not modify, do not refactor — to preserve
  bit-for-bit reproducibility of historical findings.
