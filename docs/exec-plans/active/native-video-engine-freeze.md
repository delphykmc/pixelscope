# Native video engine PoC freeze and integration — Issue #265

ChatGPT-assisted. Scope approved by the owner on 2026-12-29: complete the
independent native engine, integrate verification and freeze before merge.
The precise qualified source candidate is
[`aca5e5a8ae947f9b371175759228abdb5af884ed`](https://github.com/delphykmc/pixelscope/commit/aca5e5a8ae947f9b371175759228abdb5af884ed).
The main baseline is `05bbe42a8896f9d65312681dd86fdf0cc6edac05`. Preserve #266/#267 as historical Python
candidates: their tree is NOT the native integration baseline.

## Scope and provenance

- Import all 53 native/video_probe source, build, tests and documentation files
  initially by exact Git blob identity at the qualified SHA (53/53 verified).
  The integrated Qt diagnostic host has one Ruff-format-only line wrap change;
  Python AST identity was verified, C++ and DLL sources remain byte-identical. One public synthetic H.264
  fixture is copied from the earlier stack to the isolated native fixture
  directory, without importing the old Python player or tests.
- Consolidate the ten stage-only CI workflows into a single path-scoped Windows
  native workflow (PR and main push). It retains the qualified MSVC x64 Release
  /MT build, CTest, locked SDK and substantive cumulative SW smoke validation.
  No automatic artifact-branch mutation from the integrated PR or main; the
  verified owner distribution branch remains available independently.
- No source change under src/, Python production UI, application packaging,
  A/B product routing, analysis, Enterprise IQA or frozen Handoff.
- Preserve source history and all historical stacked PRs; the prior branch
  ancestry includes unqualified UI, so do not merge it directly into main.
  Record the final integration commit and close superseded native PRs only
  after successful isolated main integration. Do not merge #266 or #267.

## Qualification and limits

- Original staged Windows build/CTest and cumulative software smoke plus
  direct-file publication: [run 52427619825](https://github.com/delphykmc/pixelscope/actions/runs/52427619825).
- Owner report on #277: about 500 ms initial load (prior 20–30 s), expected
  measurement fields all matched. Prior stage owner reports include 1800 sets,
  approximately 30 fps, zero drops at 4×4K30, queue depth 2; reports are
  observations, not universal throughput or optical cadence guarantees.
  Exact 500 ms field, raw report, four distinct actual 4K source GPU coverage
  and iGPU/software-render fallback were not explicitly supplied.
- Input gate: H.264/HEVC, equal supported dimensions and nominal 30/29.97 fps,
  progressive SDR, verified CFR. Exact PTS and reference SW luma checks;
  initial one-set verification then bounded progressive indexing. Late invalid
  row faults before publication; distant unverified seek must extend prefix.
  Cooperative cancellation; no forced interrupt of blocked native I/O.
- No auto SW renderer fallback, HDR/VFR product support, arbitrary mixed
  dimensions/rates, audio, pan/zoom integration, analysis or production UI.
  Hardware support and device-loss recovery remain future integration work.

## Merge gate

1. Cumulative independent source review and dispositions; no unresolved blocking
   findings. Verify exact frozen file identity in the clean integration tree.
2. New integration PR Windows native build/CTest/cumulative software smoke,
   applicable change-scoped checks; no full repository pytest in hosted CI.
3. Owner/local Windows CPython 3.10 full pytest and docs check at the clean
   integration candidate, with existing still-image smoke and native owner
   performance reports. No claim of full validation without that evidence.
4. Merge the isolated PR (not the historical Python ancestry); record main
   SHA and native source SHA, retain artifact provenance. No release or tag
   publication. Issue #265 remains open for subsequent UI integration.

Owner commands in the clean source checkout (pinned Windows environment):

```powershell
git switch --track origin/integration/native-video-engine
$env:PYTHONPATH = (Resolve-Path .\src).Path
.\.venv\Scripts\python.exe scripts\check_docs.py
.\.venv\Scripts\python.exe -m pytest -q
```

Native owner binary remains the previously qualified artifact from the separate
`artifacts/native-video-nstream-probe` branch; no Visual Studio required for
that executable. See [QT_HOST.md](../../../native/video_probe/QT_HOST.md).

## Closeout (2026-12-29)

PR #278 merged into MAIN as `c383138d1125d5ba65c6194be1df94811161440f`.
The initial 53/53 exact import became 52/53 plus one AST-identical Qt script
format-only change; all C++ files remained exact. Owner reported final full
Windows pytest rerun PASS after three intermittent UI failures (#279); raw
count/log not supplied. Pre- and post-merge native, change-scoped and User Guide
CI all passed. The historical native stage PRs were closed as superseded;
#266/#267 remain preserved. No release or tag. Next: [native Viewer integration](native-video-viewer-integration.md).
