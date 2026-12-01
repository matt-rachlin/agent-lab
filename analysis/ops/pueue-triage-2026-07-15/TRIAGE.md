# pueue triage 2026-07-15 — 51 real failed/killed tasks (option A: archive+clean)

Archived: status-full.json.gz (all 167 finished tasks' metadata) + logs/task-<id>.log (last 500 lines each).
Queue cleaned after archiving. 48-h acknowledge-or-clean rule applies going forward (plan-lab-hardening 0.5).

## By label family

- '/data/lab/code/.venv/bin/pyth: 19
- '/usr/bin/bash': 8
- canary: 8
- EXP--BFCL: 3
- steward-daily: 3
- EXP--SMOKE: 2
- /home/user/explorations/: 2
- CONSTRAINT-GATE--D: 1
- python: 1
- /home/user/scripts/run_exp.sh: 1
- /data/lab/code/.venv/bin/pytho: 1
- exp-pilot: 1
- EXP--BFCL-FIRST-EVAL: 1

## Tasks

| id | label | created | group |
|---|---|---|---|
| 4 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-07 | default |
| 5 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-07 | default |
| 7 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-07 | default |
| 45 | CONSTRAINT-GATE-001-D | 2026-07-08 | gpu |
| 51 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-08 | gpu |
| 63 | canary-2026-07-09 | 2026-07-09 | gpu |
| 67 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-09 | default |
| 80 | python script | 2026-07-09 | default |
| 92 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 97 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 99 | canary-2026-07-10 | 2026-07-10 | gpu |
| 102 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 103 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 104 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 135 | EXP-071-SMOKE-001 | 2026-07-10 | gpu |
| 138 | EXP-071-SMOKE-002 | 2026-07-10 | gpu |
| 140 | EXP-071-BFCL | 2026-07-10 | gpu |
| 143 | EXP-071-BFCL | 2026-07-10 | gpu |
| 145 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-10 | default |
| 160 | EXP-071-BFCL | 2026-07-10 | gpu |
| 189 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 190 | canary-2026-07-11 | 2026-07-11 | gpu |
| 198 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 203 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 205 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 207 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 208 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 209 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-11 | default |
| 211 | canary-2026-07-12 | 2026-07-12 | gpu |
| 212 | steward-daily | 2026-07-12 | gpu |
| 214 | /home/user/scripts/run_exp074.sh --n-pairs 8 --seeds 1 --out an | 2026-07-12 | default |
| 215 | /data/lab/code/.venv/bin/python /data/lab/code/scripts/lab_c | 2026-07-12 | default |
| 224 | exp075-pilot | 2026-07-12 | default |
| 225 | canary-2026-07-13 | 2026-07-13 | gpu |
| 226 | steward-daily | 2026-07-13 | gpu |
| 241 | /home/user/explorations/2026-07-12-sdxl-tiled-sscyg/blender/run | 2026-07-13 | default |
| 242 | /home/user/explorations/2026-07-12-sdxl-tiled-sscyg/blender/run | 2026-07-13 | default |
| 306 | canary-2026-07-14 | 2026-07-14 | gpu |
| 307 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-14 | default |
| 309 | steward-daily | 2026-07-14 | gpu |
| 314 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-14 | gpu |
| 318 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-14 | gpu |
| 319 | '/data/lab/code/.venv/bin/python' '/data/lab/code/scripts/la | 2026-07-14 | default |
| 320 | EXP-058-BFCL-FIRST-EVAL | 2026-07-14 | default |
| 327 | canary-2026-07-14 | 2026-07-14 | gpu |
| 328 | canary-2026-07-14 | 2026-07-14 | gpu |
| 334 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-14 | gpu |
| 335 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-14 | gpu |
| 336 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-14 | gpu |
| 337 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-14 | gpu |
| 345 | '/usr/bin/bash' '-c' 'set -a; source /data/lab/code/.env; se | 2026-07-15 | gpu |
