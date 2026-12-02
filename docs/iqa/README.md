# PixelScope IQA — documentation map

**Current authority:** [Issue #253 operating policy](IQA_OWNERSHIP.md). MAIN owns generic Core/host and public contracts; Enterprise development is downstream-only. Reference is a compatibility-only canary. The Handoff branch is frozen; earlier transfer plans are historical. **Do not use the historical P5 / Remote-IQA specifications below to implement the new IQA client.**

## Current MAIN contracts (implemented)

- [IQA ownership / dependency boundary](IQA_OWNERSHIP.md) — PUBLIC MAIN Base/Reference vs PRIVATE SUB Enterprise, immutable MAIN/SUB path ownership
- [IQA handoff and public conformance](IQA_HANDOFF.md) — stable host/provider API and conformance; historical transfer validation
- [Downstream contract](IQA_DOWNSTREAM_CONTRACT.md) — SUB peer extension, public port semantics and exact MAIN SHA
- [Enterprise SUB setup guide](IQA_ENTERPRISE_SUB_GUIDE.md) — company-neutral bootstrap, legacy test recovery, internal integration
- [Current Reference implementation guide](reference/README.md) — *as implemented* Slice 8 optional public mock; not the final IQA UX

## Historical design and server negotiation references

- [MAIN Host/Reference Lite cutoff](IQA_MAIN_HOST_PLAN.md) — Issue #139; historical Reference Lite scope
- [Server Result/JSON/NPZ interface request](IQA_SERVER_RESULT_REQUEST.md) — Issue #140; **server negotiation proposal**, not a frozen wire/storage schema
- [Temporary public-safe IQA Window implementation/handoff plan](IQA_HANDOFF_WINDOW_PLAN.md) — Issue #141; historical plan, no further branch updates or imports

These documents preserve earlier design intent, not an authorization for new Reference features, Handoff branch work or server changes. Future generic Core needs are separate issues.

## Historical records — DO NOT treat as live contract

[Legacy P5/Remote-IQA archive](legacy/README.md) contains immutable-history-oriented migration references such as `REMOTE_IQA_V1_SPEC.md`, `REMOTE_IQA_V2_SPEC.md`, Remote-IQA Viewer/History/Integration characterization, and early #121 boundary characterization. Their original terms like "current", "normative", "production", or "server owns..." mean **the P5 baseline at that historical moment**, *not* the current public runtime or future Enterprise server contract.

Historical implementation and tests have been retired from PUBLIC MAIN source; inspect the exact historical SHAs from the handoff guide only for archaeology. Do not reintroduce historical storage trees, schema v1/v2 rules, Viewer mutation, client-owned production UI, Reference-dependent computation or internal endpoint assumptions without a new explicit design decision.

## Related documentation

- [Repository-wide documentation index](../index.md) (minimal root routing only)
- [User Guide IQA Reference feature](../user-guide/features/iqa-workspace.md) — documents the currently shipped optional Reference UI; Enterprise product UX is downstream-owned; only compatibility maintenance of the public example is allowed
- [Historical execution plans](../exec-plans/completed/p5-remote-iqa-platform-through-p5f.md) — retained development rationale, not new implementation instructions
