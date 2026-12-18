# IQA downstream consumer and transfer contract

> **Current policy (2026-12-02, #253):** See [IQA ownership](IQA_OWNERSHIP.md)
> for the authoritative Core-only upstream policy. The final Handoff is frozen at
> `854653639d4be2be10bd410ce7f7813bdc644e68`; no further transfer or sync.
> Downstream consumes exact Core SHAs directly. Public port and conformance rules below remain binding.

Historical basis: Issue #121 revised Slice 6–8 plan. Public conformance remains in `docs/iqa/IQA_HANDOFF.md`; the current operating policy above supersedes transfer procedures.
Checkpoint C baseline: `main@037fda2dc3e79475b5ba1841e8308bbbe5d0cd07`.

The original Slice 5 contract was written before the architecture was revised. Its
useful semantic rules remain: exact MAIN pinning, public port semantics, same-instance
concurrency, lifecycle discipline, path ownership and upstream-first correction of
generic gaps. Earlier assumptions that SUB only supplies a provider beneath a
MAIN-owned final IQA Client, or that real Enterprise proof must precede MAIN cleanup,
are superseded.

## Downstream role

SUB builds an Enterprise IQA extension as a peer consumer of the same MAIN host/public
contracts used by the public reference extension.

```text
MAIN Base/Core + stable host/contracts
          ^                    ^
          |                    |
MAIN reference IQA        SUB Enterprise IQA
(example/mock)            (real product feature)
```

The Enterprise extension may replace every reference-specific UI/workflow choice. It
must not import private helpers from `pixelscope_iqa_reference`.

## Permanent SUB ownership

SUB owns:

```text
src/pixelscope_enterprise/**
tests/enterprise/**
docs/enterprise/**
enterprise/**
```

Those namespaces are reserved from MAIN. SUB may repeatedly merge newer MAIN commits
without an upstream deletion taking ownership of its production files.

SUB should avoid permanent modifications to MAIN-owned files. A required generic
change is requested upstream, implemented in MAIN with public evidence, then consumed
through a newer exact MAIN SHA.

## MAIN surfaces consumed by SUB

The intended dependency surface is small:

- generic `WindowContribution` composition for prepare/dock/action/shutdown;
- optional generic runtime contribution phase when post-window installation is needed;
- bounded `WindowHostAccess` for product-generic selection/source and dock hosting;
  comparison-source access preserves one `Path | None` slot per current page member so
  consumers can enforce exact-cardinality/native-source rules without lossy filtering;
- generic `SettingsWindowContribution` / `SettingsPageHost` for extension-owned
  settings pages and validate/save/reset hooks;
- Qt-free `IqaExecutionPort` and `IqaResultAccessPort`;
- normalized public IQA result/job/source/availability types;
- Base worker/lifecycle primitives only when they are genuinely product-generic.

No SUB implementation is required to reuse the MAIN reference widget/controller.
Reference-private symbols are non-contractual.

## Execution and artifact semantics

`IqaExecutionPort` owns the Client-visible control plane: submit, status, terminal
state, optional cancellation and stable result reference. Acceptance-unknown submit
failures must remain explicit and must not be blindly retried.

`IqaResultAccessPort` owns provider-neutral artifact/data access: materialization,
normalized result opening and source resolution. Public locators and diagnostics must
not expose internal storage topology or credentials.

Execution lifetime and result lifetime remain separable. A published result may remain
openable after the live execution controller/process no longer exists.

One provider instance may receive concurrent execution/result/resolution calls. SUB
owns safety for internal sessions, caches, transfers and adapters; the public Client
does not promise per-instance serialization.

## UI and host composition

SUB owns the final detailed IQA panel, controls, job/history presentation, model/server
configuration UX and enterprise diagnostics.

MAIN owns only generic host behavior and public contracts. The MAIN reference IQA
extension is an executable example of menu/dock/lifecycle composition, not a final UI
specification.

An explicit SUB launcher/composition root is sufficient. The public default launcher is
Core-only; the MAIN Reference launcher is a separate explicit composition. Dynamic
plugin discovery, hot loading and version negotiation are not required by Issue #121.

## Enterprise configuration

Real Enterprise configuration remains entirely downstream-owned, including server
URLs, storage roots, credentials, SSO/security objects, model configuration, retention
policy and internal path mapping.

MAIN Base schema v7 contains only product-generic settings. Legacy public P5 keys are
ignored and preserved by Base migration/reset, but current MAIN ships no production
interpreter for them. Any downstream migration of historical extension data is
downstream-owned. MAIN must not gain environment keys or settings schemas merely to
support SUB. If a generic settings contribution point is missing, request that generic
host capability upstream.

## Exact MAIN pin and provenance

Each internal integration/release should record at least:

```text
MAIN_SHA
SUB_SHA_or_revision
public contract/host revision when applicable
internal configuration revision
```

A branch name is not a deployment pin. SUB should merge/fetch the exact approved MAIN
commit and keep its own changes in SUB-owned paths.

The Slice 6 public reference implementation snapshot is identified by its exact merged
MAIN/PR commit history. A separate release tag is optional and must follow the normal
repository tag/release policy; it is not required for architectural transfer.

## Downstream conformance

SUB should maintain internal conformance evidence for its own extension/provider. At a
minimum, validation should cover public state transitions, cancellation capability,
published-result access, normalized result semantics, source resolution, overlapping
same-instance calls, stale callback rejection and clean shutdown.

Real model/server/storage/auth smoke remains an internal release responsibility. Its
success is no longer a prerequisite for MAIN Slice 6–8 architecture work and its
confidential details do not flow back into MAIN.

If real data exposes a semantic gap that the current normalized public contract cannot
represent, report the requirement only. MAIN then decides whether the gap is generic
and adds a public/synthetic regression before SUB consumes the new SHA.

## Reusable provider conformance (Issue #156 / U8)

PUBLIC MAIN exports the **Qt-free acceptance harness**
`pixelscope.remote.iqa_provider_conformance.run_provider_conformance`.
It runs exactly the same execution, concurrent-status, bounded-terminal,
result-readiness, materialize/open/spatial/source-resolution checks for the
public fixture and an injected synthetic or downstream provider.
`IQA_PUBLIC_CONTRACT_REVISION` remains **1**; these are tests, not a protocol
change. MAIN's `tests/conformance/test_iqa_provider_handoff.py` and fixture
tests retain their own fixture-specific checks for cancellation/failure.

The caller provides `factory(workspace: Path)`, an ordinary
`IqaSubmissionIntent`, and (only for deterministic simulated providers) a
`drive_to_terminal(provider, job_reference)` callback that drives **one step
per bounded status poll**. For async providers, omit the driver and let
`get_status` advance naturally. `ConformanceBudget(max_polls=12,
timeout_seconds=5, interval_seconds=0.02)` bounds terminal polling by count
and wall time. Once terminal is observed, **one additional status read** verifies
stability; the total number of status reads is at most
`overlap_calls + max_polls + 1`. Each synchronous provider method must enforce
its own transport timeout. Optimized Python (`python -O` /
`PYTHONOPTIMIZE`) is rejected rather than falsely certified, since the
acceptance runner relies on diagnostic assertions.

When terminal `COMPLETED` is observed, the published result reference must
already be ready for materialization/open. A `FAILED` expectation instead
requires `get_result_reference` to reject the job with `IqaProviderError`.
The generic runner covers **status/results, not cancellation**: the PUBLIC
fixture-specific `test_iqa_provider_handoff.py` keeps its cancellation checks.
PRIVATE SUB must separately verify `can_cancel=True` semantics for its own
authorized provider; a passing generic result does not certify cancellation.

Example for a downstream-owned, **synthetic** provider (not a real SUB server):

```python
from pixelscope.remote.iqa_provider_conformance import (
    ConformanceBudget, run_provider_conformance,
)

report = run_provider_conformance(
    factory=my_synthetic_provider_factory,
    workspace=tmp_path / "provider",
    intent=public_test_intent,
    budget=ConformanceBudget(max_polls=8, timeout_seconds=2),
)
assert report.result_id is not None
```

MAIN runnable proof (no Enterprise services, auth, real storage or GPU):

```powershell
& $py -m pytest -q tests/conformance/test_iqa_provider_handoff.py tests/conformance/test_iqa_provider_runner.py
```

PRIVATE SUB may call the same function with its authorized provider factory
from its own tests, under a controlled fixture/environment. No live server or
credential is required or permitted in routine PUBLIC MAIN CI; private smoke
should be separately opted into PRIVATE SUB infrastructure. This helper is
a source-level conformance interface and does **not** discover external
providers, select an enterprise runtime, manage Qt workers, or disclose
private internals.

## Lifecycle and resource ownership

Providers remain Qt-free where practical. MAIN host contributions follow existing Qt
ownership and shutdown rules. A SUB extension must not create a new unbounded worker
or thread-pool model merely because it is external.

Issue #81 lifecycle rules remain authoritative. Normal cyclic GC stays enabled for
acceptance validation; GC disabling, arbitrary sleeps, timeout inflation and exception
suppression are not valid fixes.

## Communication boundary

MAIN may flow to SUB with full public source/history/tests/docs.

SUB-to-MAIN feedback contains only company-neutral requirements or observed contract
semantics. It must not include proprietary payloads, credentials, endpoints, private
storage topology, model internals or internal source.

This contract therefore permits MAIN to complete the public host/reference architecture
without inspecting or waiting for the real Enterprise implementation.
