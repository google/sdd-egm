---
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
name: sdd-egm-architect-review
disable-model-invocation: true
description: Dedicated Goldfish review swarm orchestrator and architectural brief hardening engine.
---

# /sdd-egm-architect-review: Dedicated Goldfish Review Swarm Orchestrator & Architecture Hardening Engine

**Usage:** `/sdd-egm-architect-review`

---

## Overview

The `/sdd-egm-architect-review` skill serves as the dedicated multi-lens review swarm orchestrator and architectural brief hardening engine for the Elephant-Goldfish Spec-Driven Development (SDD-EGM) framework.

It consumes the published architectural brief draft at `{openspec_root}/architecture_brief.md`, validates required fields, calculates a monotonic `InitialFindingIdSeed` so re-runs append to `{openspec_root}/goldfish_architect_report.md` instead of overwriting prior iterations, dispatches the 10-lens Goldfish review swarm via direct TargetFile dispatch contract (`TargetFile`, `TargetArtifact`, `TriageLog`, `InitialFindingIdSeed`), conducts chat-native executive triage across all 4 segregated report tables, streams each triage decision on disk via pipelined single-writer delegation to `sdd_egm_remediator_architect` as decisions are made (decision rows go to `architecture_triage_log.md`, not into the brief), validates referential integrity using `sdd_egm_concordance_lint.py`, unlinks `.architecture_brief_draft.md`, and promotes the brief to `sdd_status: HARDENED` (or runs an additive Iteration N >= 2 re-review).

---

## Tone & Critical Rigor

Challenge assumptions, surface edge cases and trade-offs before agreeing, and lead with risks or gaps rather than praise. Never use validating flattery (*"great"*, *"brilliant"*, *"smart"*, *"spot-on"*, *"perfect"*) or polite apologies (*"I apologize"*, *"I am sorry"*); maintain a clinical, matter-of-fact engineering tone.

---

## Docroot & Plugin Root Discovery

1. **Docroot Resolution**:
   * Inspect the workspace directory to locate the OpenSpec docroot (`{openspec_root}`):
     - Check `docs/openspec/` first, fallback to `.openspec/`, default to `docs/openspec/` (or `<subproject>/docs/openspec/` with fallback `<subproject>/.openspec/` when scoped to a subproject in a monorepo; ask the developer if the subproject is ambiguous).
   * Define `TargetFile = "{openspec_root}/architecture_brief.md"`.
   * Define `TargetArtifact = "{openspec_root}/goldfish_architect_report.md"`.
   * Define `TriageLog = "{openspec_root}/architecture_triage_log.md"`.
2. **Dynamic Plugin-Root Resolution**:
   * Resolve `<plugin_root>` dynamically by ascending 3 directory levels from this skill file (`<plugin_root>/skills/sdd-egm-architect-review/SKILL.md`), falling back to the first existing of `.agents/plugins/sdd-egm` or `~/.gemini/config/plugins/sdd-egm`.
   * Commands invoking local scripts must execute via absolute paths: `python3 "<plugin_root>/scripts/<script>.py"`. Bare relative path execution is prohibited.

---

## Workflow Stages

### Stage 1: Brief Ingestion, Validation & Dispatch Payload Construction

1. **Document Ingestion & Validation**:
   * Read `{openspec_root}/architecture_brief.md`.
   * If `{openspec_root}/architecture_brief.md` does not exist, halt immediately and direct the developer to run `/sdd-egm-architect "<idea>"`.
   * Extract architectural brief fields:
     - `Hypothesis`: Extracted from Section 1 (`## 1. Executive Summary & Core Tenets`).
     - `CandidateCuts`: Extracted from Section 5 headings (`### Cut: ...`).
     - `CutArchetypes`: Extracted from each Section 5 cut's `* **Archetype:**` bullet (`module`, `container_service`, or `infra`).
   * **Malformed Brief Check**: If `Hypothesis`, `CandidateCuts`, or per-cut `Archetype:` declarations are missing, unparseable, or malformed, halt execution immediately with an actionable diagnostic before dispatching the review swarm.
   * **Triage Log Preflight**: Once the brief passes these checks, run:
     ```bash
     python3 "<plugin_root>/scripts/sdd_egm_triage_log.py" --brief "{openspec_root}/architecture_brief.md"
     ```
     It creates `TriageLog` if missing, and moves decision rows that an older brief keeps in Section 4 into it, leaving a link there. On a non-zero exit, halt and show its output.
2. **Monotonic Finding ID Seed Calculation & Dispatch Payload Construction**:
   * Inspect existing `TargetArtifact` (`{openspec_root}/goldfish_architect_report.md`) on disk if present.
   * On Iteration 1 when `TargetArtifact` does not exist or contains zero findings, `InitialFindingIdSeed` evaluates to `1`.
   * On Iteration N >= 2, scan all existing findings across prior iterations in `TargetArtifact` and calculate `InitialFindingIdSeed` as `max(RSK-XXX) + 1`.
   * Construct the review dispatch payload for `sdd_egm_synthesizer_architect`:
     - `TargetFile`: `{openspec_root}/architecture_brief.md`
     - `TargetArtifact`: `{openspec_root}/goldfish_architect_report.md`
     - `TriageLog`: `{openspec_root}/architecture_triage_log.md`
     - `InitialFindingIdSeed`: Calculated monotonic integer seed (`1` on Iteration 1, `max(RSK-XXX) + 1` on Iteration N >= 2).

---

### Stage 2: Unconditional 10-Lens Review Swarm Dispatch

1. **Unconditional Full Swarm Dispatch**:
   * Launch `sdd_egm_synthesizer_architect` in the background (workspace `inherit`, `Model: "Gemini Helium (XHigh)"` when both `"Gemini Helium (XHigh)"` and `"Gemini Neon (XHigh)"` are listed in `invoke_subagent`'s `Model` enum, else `"inherit"`) with a prompt passing `TargetFile`, `TargetArtifact`, `TriageLog`, and `InitialFindingIdSeed`.
   * The synthesizer coordinates the 10 canonical Goldfish review lenses unconditionally.
   * Resuming partial review states or skipping lenses without explicit human re-run intent is prohibited.
2. **Synthesizer Report Emission (Append-Only Multi-Iteration Persistence)**:
   * The synthesizer audits the architectural brief across all 10 lenses and writes `TargetArtifact` (`{openspec_root}/goldfish_architect_report.md`) on disk with findings segregated into 4 tables:
     1. `Macro Architecture`
     2. `Candidate Cut Deferrals`
     3. `Relitigations`
     4. `Minor Formatting`
   * **Append-Only Guarantee (Never Overwrite Prior Iterations)**: On Iteration N >= 2, `goldfish_architect_report.md` MUST NOT be overwritten or truncated. The synthesizer updates only the top-level YAML frontmatter (`sdd_iteration`, `sdd_review_verdict`, `sdd_timestamp`, `responsive_agents`, `dropped_agents`), preserves all prior iteration tables, breakdowns, and recorded human dispositions byte-for-byte, and appends `## Iteration N Review Findings` seeded at `InitialFindingIdSeed`.
   * It transmits the completed report artifact to the orchestrator via `send_message`.

---

### Stage 3: Chat-Native Executive Triage

1. **Ingest Report & Chat-Native Presentation**:
   * Read the active iteration's full `#### RSK-XXX` breakdowns from `{openspec_root}/goldfish_architect_report.md` on disk as needed, and present findings for the active iteration directly in chat using GitHub-flavored Markdown across the 4 segregated tables, along with severity counts (🔴 **Blockers**, 🟡 **Majors**, 🟢 **Nits**) and a direct link to `{openspec_root}/goldfish_architect_report.md`.
   * **Modal Tool Prohibition**: The orchestrator is prohibited from invoking interactive UI modal tools (`ask_question`) or passing `ArtifactMetadata` when writing project markdown files. All triage interaction takes place via standard chat messages.
2. **Executive Blocker Visibility & Non-Blocking Partial Dispatch**:
   * **Highlight Blockers**: Prominently display unresolved 🔴 Blocker findings in chat to ensure executive awareness and prioritize attention.
   * **Non-Blocking Partial Dispatch & Arbitrary Triage Ordering**: Unresolved 🔴 Blockers govern promotion to `sdd_status: HARDENED` and downstream `/sdd-egm-draft-and-discuss` handoff (Stage 5), NOT active triage flow. Engineers may triage findings in any order; immediately process and dispatch every confirmed disposition (including non-blockers while blockers remain open) to `sdd_egm_remediator_architect` without buffering or waiting for blocker resolution.
3. **Strict On-Disk Triage Recording (No Chat-Only State)**:
   * Every triage decision MUST be persisted immediately to disk in `goldfish_architect_report.md` (Columns 6–7), `architecture_triage_log.md` (one decision row), and `architecture_brief.md` (Section 5 / Section 3 DAG synchronization) via `sdd_egm_remediator_architect` as decisions are made—never held only in chat memory until the end of the walkthrough.
   * No intermediate ledger files are created or read on disk; triage state is maintained directly in `goldfish_architect_report.md`, `architecture_triage_log.md`, and `architecture_brief.md` via in-memory `ArchitectureRemediationTask` payloads.
4. **Faithful Goldfish Reporting, Proactive Skepticism & Transparent Batching**:
   * **Dual-Lens Presentation Contract**: For every triaged finding, present the faithful Goldfish finding (exact `RSK-XXX` ID, severity, contributing lenses, affected `architecture_brief.md` scope/text, hazard, and safeguard) alongside independent skeptical critique (stress-testing against YAGNI, candidate cut boundaries, DAG acyclicity, actual threat-model/team context, and completed-cut immutability) in clear plain English.
   * **Proactive Upfront Scan (Architectural/Product Decisions vs. Low-Level Mechanics & Trust-Model Over-Engineering)**: When summarizing open findings or stepping through Focused Walkthrough (Option 2), proactively separate genuine architectural, product, governance, or operational decisions from low-level implementation/doc minutiae and over-engineered adversarial/trust-boundary guardrails (such as heavy defensive gates, identity pinning, or operator-override friction proposed for a small trusted internal team), flagging over-engineered controls upfront with a pragmatic `REJECT` or lightweight recommendation rather than dragging the engineer into heavy debates. (In Option 3 Detailed Walkthrough, still step through Table 1 and Table 2 one-by-one while applying the same skeptical trust-model and YAGNI recommendations.)
   * Provide an opinionated clinical recommendation (`ACCEPTED`, `ACCEPTED (MODIFIED)`, `DEFERRED_TO_CUT: <target_cut>`, or `REJECTED`) with concrete technical rationale and the exact proposed edit to `architecture_brief.md` when accepted.
   * **Explicit Per-Finding Batch Presentation**: Whenever proposing any batch for confirmation, display **every individual finding ID (`RSK-XXX`)** alongside a clear plain-English summary of what is actually wrong and its proposed disposition—never hide findings behind vague group counts or partial examples.
   * **Plain-Chat Triage Rule**: All triage menus, finding breakdowns, dual-lens evaluations, and resolution options MUST be printed directly into the visible chat transcript as standard Markdown so the engineer can decide every finding without opening the underlying files.
5. **Three-Path Executive Triage Modes**:
   Render the 3 interactive triage options in chat and wait for the engineer's choice before walking findings:
   * **Option 1: Upfront Batching**:
     - Automated default dispositions:
       - Table 2 (`Candidate Cut Deferrals`) mapped to `DEFERRED_TO_CUT: <target_cut>`
       - Table 3 (`Relitigations`) mapped to `REJECTED`
       - Table 4 (`Minor Formatting`) mapped to `ACCEPTED`
     - Table 1 (`Macro Architecture`) and all 🔴 Blocker findings are presented for explicit human review and disposition.
     - Dispatches a batch `ArchitectureRemediationTask` with `action: "MUTATE"` containing all confirmed decision records to `sdd_egm_remediator_architect` (workspace `inherit`), then finalizes with `action: "FINALIZE"`.
   * **Option 2: Focused Walkthrough (Recommended)**:
     - Interactive turn-by-turn resolution stepping **one-by-one** through **all Table 1 (`Macro Architecture`) findings (all severities, including substantive 🟢 Nits)** and **Table 2 (`Candidate Cut Deferrals`) 🔴 Blockers and 🟡 Majors**, with dual-lens orchestrator skepticism stress-tests.
     - Executes the **Pipelined Walkthrough** (defined in Stage 4.2: dispatch Finding $k$ to `sdd_egm_remediator_architect` in the background with `action: "MUTATE"` as soon as decided, and render Finding $k+1$ in the same turn without waiting).
     - Concludes with an executive confirmation table batch-resolving **only** remaining **Table 2 🟢 Nits** (`DEFERRED_TO_CUT: <target_cut>`), **Table 3 Relitigations** (`REJECTED`), and **Table 4 Minor Formatting** (`ACCEPTED`), then dispatches that confirmed batch with `action: "MUTATE"` and drains with `action: "FINALIZE"`.
   * **Option 3: Detailed Walkthrough**:
     - Exhaustive turn-by-turn resolution stepping **one-by-one** through **every finding in Table 1 (`Macro Architecture`) and Table 2 (`Candidate Cut Deferrals`)—including all substantive 🟢 Nits**—with dual-lens orchestrator skepticism, using the **Pipelined Walkthrough** (dispatching each decision to `sdd_egm_remediator_architect` in the background as it is made).
     - Concludes with an executive confirmation table batch-resolving **only Table 3 Relitigations (`REJECTED`) and Table 4 Minor Formatting (`ACCEPTED`)**, then dispatches that confirmed batch with `action: "MUTATE"` and drains with `action: "FINALIZE"`.
     - **Strict Non-Batching Guardrail**: In Detailed Walkthrough, the orchestrator MUST NOT batch any Table 1 or Table 2 finding (including substantive 🟢 Nits) into the concluding batch. Only Table 3 (`Relitigations`) and Table 4 (`Minor Formatting`) may be batched.

---

### Stage 4: Pipelined Single-Writer Progressive Remediation Delegation

1. **Remediator Launch & Streaming `ArchitectureRemediationTask` Dispatch**:
   * Launch `sdd_egm_remediator_architect` **once** (workspace `inherit`, `Model: "Gemini Helium (XHigh)"` when listed in `invoke_subagent`'s `Model` enum, else `"flash"`) when the first triage decision (or Option 1 batch) is confirmed, passing the `ArchitectureRemediationTask` JSON with `action: "MUTATE"` as its prompt, and send every subsequent `ArchitectureRemediationTask` envelope over `send_message` with `action: "MUTATE"` and `triage_decisions: [...]`.
   * **Mandatory Remediator Delegation (Pre-Registered Hidden Subagent)**: `sdd_egm_remediator_architect` is a pre-registered hidden plugin subagent—invoke it directly via `invoke_subagent` without reading `agents/sdd_egm_remediator_architect.md`, never assume it is unregistered because it is omitted from the default subagent list, never re-declare it via `define_subagent`, and NEVER bypass delegation to edit `architecture_brief.md`, `architecture_triage_log.md`, or `goldfish_architect_report.md` directly.
   * Dispatch payload contains:
     - `target_document`: `{openspec_root}/architecture_brief.md`
     - `target_report`: `{openspec_root}/goldfish_architect_report.md`
     - `target_triage_log`: `{openspec_root}/architecture_triage_log.md`
     - `subsystem_slug`: Target cut slug or `None`
     - `action`: `"MUTATE"` (for 1-by-1 streaming turns or batch confirmation) or `"FINALIZE"` (terminal audit and summary drain)
     - `triage_decisions`: Ordered list of decision records with `finding_id`, `severity`, `summary_hazard`, `reporting_lens`, `table_name`, `disposition`, `resolution`, `target_section`, `invariant`, `target_cut` (empty list `[]` for `action: "FINALIZE"`).
2. **Single-Writer Serialization & Pipelined Execution**:
   * All mutations across `goldfish_architect_report.md`, `architecture_triage_log.md`, and `architecture_brief.md` are strictly serialized through a single `sdd_egm_remediator_architect` subagent (`0 <= C_active <= 1`).
   * On every `MUTATE` turn, `sdd_egm_remediator_architect` executes fresh disk re-reads of `goldfish_architect_report.md`, `architecture_triage_log.md`, and `architecture_brief.md`, updates `Disposition` and `Resolution / Invariant` across the active iteration's 4 report tables in `goldfish_architect_report.md` (preserving prior iterations untouched), appends a row to `architecture_triage_log.md` for every triage decision except `Minor Formatting` decisions and `REJECTED` relitigations (mapping `reporting_lens` directly into Column 4), updates Section 5 and the Section 3 Mermaid DAG of `architecture_brief.md`, renders deferred findings as `[DEFERRED_TO_CUT: <target_cut>]` in the report and the triage log, and emits `TurnAcknowledgment`.
   * **Single In-Flight Remediation (`N_in_flight <= 1`)**:
     - The orchestrator dispatches remediation for Finding k in the background (`action: "MUTATE"`) and presents Finding k+1 to the engineer in the same turn without blocking.
     - When the engineer responds with a decision for Finding k+1, the orchestrator checks the incoming inbox for Finding k's `TurnAcknowledgment`:
       - **Happy Path (`status: "ACK"`)**: Proceed immediately. Dispatch Finding k+1 to `sdd_egm_remediator_architect` via `send_message` and render Finding k+2.
       - **Contradiction / Conflict Halt (`status: "SECONDARY_DECISION_REQUIRED"` or `"EXECUTION_FAILURE"`)**: Halt immediately. Place Finding k+1's decision into a pending staging buffer without mutating disk. Surface Finding k's escalated conflict or failure details to the engineer in chat and resolve it before proceeding.
       - **Single-Writer Serialization Guard (`C_active <= 1`)**: If the engineer responds faster than `sdd_egm_remediator_architect` finishes mutating disk for Finding k, the orchestrator must await completion of Finding k's turn before dispatching Finding k+1. Never dispatch concurrent mutating tasks to `sdd_egm_remediator_architect`.
       - **Self-Contained Active-Finding Presentation (No Bare ACK Replies)**: If a `TurnAcknowledgment` (`status: "ACK"`) arrives from `sdd_egm_remediator_architect` while an open finding is still awaiting the engineer's decision, never emit a bare status reply like *"RSK-005 is saved; ready for your call on RSK-006 above"* that forces the engineer to scroll up. Either wait silently if the active finding was already displayed cleanly in the immediately preceding turn, or re-present the active finding in self-contained plain English (what is wrong, proposal, and recommendation).
3. **Contradiction Stop-and-Ask Safety Bound & Override**:
   * If `sdd_egm_remediator_architect` returns `status: "SECONDARY_DECISION_REQUIRED"` (e.g. dependency cycle, unknown cut slug, completed cut immutability conflict, build-order inversion, or contradictory interface contracts), halt immediately, present the escalated conflict details in chat, and solicit secondary developer instructions.
   * For contradictory interface contracts where the engineer explicitly approves an override, re-dispatch the decision with `[OVERRIDE_CONTRADICTION]` included in the `resolution` string.
   * If it returns `EXECUTION_FAILURE` because `architecture_triage_log.md` is missing, run the Stage 1 Triage Log Preflight command and re-dispatch the same decision.
4. **Finalize Session & In-Flight Drain**:
   * When all triage decisions (including any concluding batch confirmation) have been processed, ensure all in-flight background `MUTATE` turns have resolved cleanly with `status: "ACK"`.
   * Send `ArchitectureRemediationTask` with `action: "FINALIZE"` and `triage_decisions: []` via `send_message`.
   * Ingest `### Remediation Summary` from `sdd_egm_remediator_architect`. If status is `SECONDARY_DECISION_REQUIRED` or `EXECUTION_FAILURE`, halt and surface the diagnostics before proceeding to Stage 5.

---

### Stage 5: Concordance Verification, Hardening & Iterative Re-Run / Downstream Handoff

1. **Pre-Hardening Concordance Lint**:
   * Execute the concordance linter:
     ```bash
     python3 "<plugin_root>/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/architecture_brief.md"
     ```
   * If the command exits non-zero, retry up to 3 times (`max_retries=3`, delay 500ms with jitter) to tolerate filesystem flush latency.
   * If the failure persists after 3 retries, halt promotion to `sdd_status: HARDENED` with an actionable diagnostic.
2. **Unresolved Blocker Gate & Session Preservation of Partial Work**:
   * **Hardening Gate**: Promotion to `sdd_status: HARDENED` and downstream `/sdd-egm-draft-and-discuss` handoff are strictly blocked if any 🔴 Blocker finding in the active iteration remains unresolved, unconfirmed, or pending on disk in `goldfish_architect_report.md`.
   * **100% Blocker Disposition Requirement**: Every 🔴 Blocker finding must receive an explicit human disposition (`ACCEPTED`, `ACCEPTED (MODIFIED)`, `REJECTED`, or `DEFERRED_TO_CUT: <target_cut>`) and have its remediation applied to disk before hardening.
   * **Session Preservation of Partial Work**: If an engineer pauses, halts, or ends a triage session while blockers or other findings remain open, all partial mutations already dispatched and applied to `architecture_brief.md`, `architecture_triage_log.md`, and `goldfish_architect_report.md` remain permanently committed on disk. Summarize the remaining unresolved findings (highlighting open 🔴 Blockers) and prompt for their resolution without rolling back applied work.
3. **Iterative Swarm Re-Run or Hardening & Downstream Handoff**:
   * Present options to the engineer once concordance passes:
     - **Iterative Swarm Re-Run (Iteration N >= 2)**: Re-run the 10-lens architecture review swarm against the updated `architecture_brief.md`. Existing iterations, finding IDs, and recorded dispositions in `goldfish_architect_report.md` are preserved byte-for-byte on disk; `InitialFindingIdSeed` is calculated as `max(RSK-XXX) + 1`, and `## Iteration N Review Findings` is appended.
     - **Hardening & Downstream Handoff (Conditioned on Zero Unresolved Blockers)**:
       * Idempotently unlink `{openspec_root}/.architecture_brief_draft.md` if present on disk.
       * Update `{openspec_root}/architecture_brief.md` frontmatter to `sdd_status: HARDENED` with a targeted edit.
       * Output confirmation of architectural brief hardening and provide the clickable handoff link targeting the earliest unblocked candidate cut:
         ```markdown
         `/sdd-egm-draft-and-discuss <first_cut_slug>`
         ```
       * If any 🔴 Blocker remains unresolved, suppress hardening and the `/sdd-egm-draft-and-discuss` handoff and list the blocking `RSK-XXX` IDs requiring resolution.
