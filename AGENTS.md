# PixelScope Agent Guide

Use this file as a map, not a complete manual. Start from the current repository
state, read only the documents relevant to the task, then inspect the related
source and tests before changing behavior.

## Start here

- Current implementation and verified backlog: `docs/CURRENT_STATE.md`
- Documentation ownership and task-based reading paths: `docs/index.md`
- Reusable implementation/review harness lessons: `docs/AGENT_HARNESS_NOTES.md`
- End-user Help / agent lookup: `docs/user-guide/llms.txt` and `scripts/search_user_guide.py` (canonical User Guide Markdown, not the roadmap).
- Product behavior: `docs/PRODUCT_SPEC.md`
- Architecture and lifecycle invariants: `docs/ARCHITECTURE.md`
- Base / IQA Client / Enterprise repository ownership: `docs/iqa/IQA_OWNERSHIP.md`
- Durable engineering decisions: `docs/DECISIONS.md`
- Phase-level scope: `docs/ROADMAP.md`
- Validation and completion evidence: `docs/QUALITY.md`
- Packaging constraints: `docs/PACKAGING_CONSTRAINTS.md`
- Long or multi-session work: `docs/exec-plans/TEMPLATE.md`

## Non-negotiable constraints

- Target CPython 3.10 x64. Do not use Python 3.11+ syntax or APIs.
- Keep PyInstaller fixed at exactly 5.7 `onedir`; do not install or run
  packaging tools unless explicitly requested.
- Keep numerical algorithms out of Qt widgets and expensive work off the UI
  thread.
- Do not make Qt/PySide object lifetime depend on Python cyclic-GC timing.
  Avoid runtime instance-method replacement that stores bound originals or
  closures back into the same QObject/QWidget ownership graph; prefer explicit
  hooks, delegates/strategies, stable signals, or owned helpers. If a runtime
  install is unavoidable, provide deterministic idempotent teardown and cover
  the lifetime contract with regression tests.
- Preserve source dtype, channel meaning, strides, endianness, bit alignment,
  and image bounds explicitly.
- Promote operands before difference, squared-error, or other overflow-prone
  arithmetic.
- Inspect related source, call sites, tests, product behavior, and architecture
  notes before changing public behavior.
- PUBLIC MAIN owns Core/generic host and public IQA contracts; Enterprise IQA is
  downstream-owned and depends only on public Core/host/contracts. Reference is a
  peer synthetic compatibility canary, not a downstream dependency. No Enterprise
  feature work or Reference feature parity in MAIN. Freeze the Handoff branch at
  `854653639d4be2be10bd410ce7f7813bdc644e68`: no further sync/import/update.
  MAIN must remain runnable and deterministically testable using public/synthetic
  inputs; never depend on SUB-only source, services, credentials, models, datasets,
  proprietary payloads or internal infrastructure. Read `docs/iqa/IQA_OWNERSHIP.md`
  for the current Issue #253 policy, including pre-merge notice for consumed API/
  contract changes and explicit downstream acknowledgment for incompatible changes.
  Preserve public contract tests and ownership/import guards.
- Add or update tests with every functional change.
- **Do not run or add the complete repository pytest suite in CI.** Full `pytest`
  validation is an owner/local merge-readiness gate. CI exists for fast pre-merge
  feedback: broad cheap static checks plus small durable tests selected for the
  changed contract. Hosted durable pytest groups must remain deterministic and
  must not depend on Qt widget timing, geometry, event-loop teardown, or native
  UI lifecycle behavior. Applicable Qt/UI tests remain required, with owner/local
  Windows validation authoritative; keep those tests and fix their contracts
  rather than weakening assertions, suppressing lifecycle errors, or inflating
  arbitrary timeouts merely to make a hosted runner green. Temporary PR-specific
  focused tests may be added while a feature is active and removed after that
  coverage is no longer needed in CI. Unknown/shared changes may require broader
  **local** validation, but must not automatically promote CI to the full pytest
  suite.
- Do not preserve temporary integration scripts, compatibility bridges, or
  workarounds as permanent architecture without a recorded decision.
- Durable documents are cumulative system-of-record contracts. Do not replace or
  condense them into a phase-centric summary unless the owner explicitly requests a
  documentation restructure. Start from current merged content, make narrow edits,
  and inspect base-to-head diff statistics for unexpected deletions before commit or
  merge review.
- Never log credentials, image content, or unnecessary sensitive paths.
- Do not modify files outside this repository or perform destructive Git
  operations.
- Keep agent-generated Git and GitHub activity explicitly attributable. Prefer
  a verified OpenAI bot identity; when owner-authenticated tooling is used, add
  `Co-authored-by: ChatGPT <noreply@openai.com>` to agent commits and mark PR
  bodies/comments as ChatGPT-assisted. Never rewrite existing human commits.

## Working method

1. Express the task as observable behavior and explicit scope exclusions.
2. Read `docs/CURRENT_STATE.md`, then the smallest relevant document set from
   `docs/index.md`. Consult the relevant lessons in
   `docs/AGENT_HARNESS_NOTES.md` for implementation/review work; do not treat the
   harness notes as a requirement to reread unrelated sections.
3. Inspect implementation, call sites, and tests before editing.
4. For work spanning components, multiple commits, or sessions, create and
   maintain an execution plan.
5. Prefer small, reviewable slices with explicit invariants over broad rewrites.
6. Run the checks in `docs/QUALITY.md`; run `scripts/check_docs.py` whenever
   Markdown or repository guidance changes.
7. Update durable docs in the same PR when behavior, architecture, constraints,
   decisions, or backlog state changes. For durable-doc edits, preserve the current
   merged baseline, inspect semantic diff scope and deletion counts, and stop on
   unexplained broad contractions before committing or merge review.
8. Report only validation output that was actually observed.

Final reports must list changed files, observable behavior, validation commands
and exact results, manual checks, known constraints, deferred work, and the
actual agent-attribution method used for commits and GitHub activity.
