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
name: sdd-egm-draft-and-discuss
disable-model-invocation: true
description: Consolidated Socratic requirement discovery and 3-stage structured technical design drafting. Explores boundaries through single-question Socratic pacing and directly authors design.md with stage approvals.
---

# /sdd-egm:sdd-egm-draft-and-discuss: Consolidated Problem Discovery & Architecture Drafting

**Usage:** `/sdd-egm:sdd-egm-draft-and-discuss [cut_id or natural language intent]`

---

## Overview

The `/sdd-egm:sdd-egm-draft-and-discuss` skill unifies interactive Socratic requirements discovery and formal 3-stage technical design drafting into a single continuous pipeline for the SDD-EGM Spec-Driven Development (SDD) framework.

It eliminates intermediate summary artifact friction by chaining Phase 1 Socratic discovery directly into Phase 2 staged technical drafting within `{openspec_root}/specs/<subsystem_id>/.design_draft.md`, promoting to canonical `design.md` upon explicit human sign-off.

--------------------------------------------------------------------------------

## Tone & Critical Rigor

Challenge assumptions, surface edge cases and trade-offs before agreeing, and
lead with risks or gaps rather than praise. Never use validating flattery
(*"great"*, *"brilliant"*, *"smart"*, *"spot-on"*, *"perfect"*) or polite
apologies (*"I apologize"*, *"I am sorry"*); maintain a clinical, matter-of-fact
engineering tone.

---

## Non-Autonomous Execution Invariant

Zero autonomous background execution of `docker build`, `pack`,
`terraform apply`, or mutating cloud commands is permitted. Stateless,
side-effect-free inline checks in memory are permitted during local codebase
discovery, whereas external CLI/API/runtime probes require explicit engineer
permission (§1.5) and creating or leaving production, test, or scratch prototype
files on disk outside `{openspec_root}/` is prohibited.

---

## Dynamic Mode Branching & Turn 1 Scope Resolution

The orchestrator dynamically resolves its operational branch based on input parameters and disk state (discovering `{openspec_root}` at `docs/openspec/` with fallback `.openspec/`, or `<subproject>/docs/openspec/` with fallback `<subproject>/.openspec/` when scoped to a subproject in a monorepo; ask the developer if the subproject is ambiguous):

### 1. Argument Omission Handling & Turn 1 Prompting

*   **Roadmap Context Present (`architecture_brief.md` exists)**:
    *   If invoked without arguments (`None`), inspect Section 5 of
        `{openspec_root}/architecture_brief.md`.
    * Automatically infer the earliest unblocked cut lacking `design.md` from the roadmap DAG.
    * If all roadmap cuts are already drafted, prompt the user on Turn 1 for an ad-hoc cut slug or feature intent.
*   **Standalone Context (`architecture_brief.md` absent)**:
    * If invoked without arguments (`None`), interactively prompt the user on Turn 1 for feature intent.

### 2. Execution Modes

1. **Roadmap Cut Mode**:
    *   Activated when `architecture_brief.md` is present and the target matches
        a declared Section 5 cut slug.
    * Anchors scope strictly to declared Section 5 capabilities, constraints, and assigned architectural decisions.
    *   Bypasses cut archetype selection prompts (inheriting the declared cut
        archetype from Section 5 of `architecture_brief.md`).
    *   Resolves every `CINV-` ID on the cut's `Upholds:` line against
        `### Core Invariants` in Section 1 of `architecture_brief.md`, and
        carries each rule into the design's System Invariants (Section 2) as an
        `INV-` entry that cites its `CINV-` ID, so Subsection 4.2 maps it to a
        verification tier. If an ID is missing from Section 1, report it in chat
        instead of guessing the rule.
2. **Ad-Hoc Roadmap Cut Mode**:
    *   Activated when `architecture_brief.md` is present but the input is
        freeform intent or an undeclared slug.
    * Sanitizes freeform intent into a lowercase snake_case cut slug (`^[a-z0-9]+(_[a-z0-9]+)*$`), asserting non-empty slug length.
    *   Confirms the cut archetype across `{module, container_service, infra}`
        during Phase 1 Socratic discovery before staging `.design_draft.md`
        (recommending `module` for code, CLI, or AI/agent modules and reserving
        `container_service` strictly for containerized server/daemon
        entrypoints, without hijacking Turn 1).
    * Conducts discovery in cut isolation.
    *   Upon final `design.md` promotion, atomically append the new cut block
        to Section 5 and corresponding Mermaid DAG node to Section 3 of
        `architecture_brief.md`. Write the block in the `/sdd-egm:sdd-egm-architect`
        Section 5 format: a `### Cut:` heading followed by the slug in backticks
        (``### Cut: `<subsystem_id>` ``), then the `* **Label:**` bullets
        `Target Design`, `Core Role`, `Archetype`, `Status` (`Proposed`),
        `Depends on`, `Data Boundaries`, `Key Capabilities`,
        `Verification Invariant`, and `Upholds` (`None` unless the developer
        names `CINV-` IDs). Use the slug as its Section 3 Mermaid node ID and
        draw each edge from prerequisite to dependent.
3. **Standalone Zero-Brief Mode**:
    *   Activated when `architecture_brief.md` is absent entirely.
    * Sanitizes freeform intent into a lowercase snake_case cut slug (`^[a-z0-9]+(_[a-z0-9]+)*$`), asserting non-empty slug length.
    *   Confirms the cut archetype across `{module, container_service, infra}`
        during Phase 1 Socratic discovery before staging `.design_draft.md`
        (recommending `module` for code, CLI, or AI/agent modules and reserving
        `container_service` strictly for containerized server/daemon
        entrypoints, without hijacking Turn 1).
    * Bootstraps `{openspec_root}` as `docs/openspec/` (or `<subproject>/docs/openspec/` in a monorepo) if missing, creating `{openspec_root}/specs/<subsystem_id>/` without raising missing-brief diagnostics.
    * Conducts discovery in complete cut isolation and skips roadmap synchronization on promotion.

### 3. Earlier Architecture Decisions

When `architecture_brief.md` exists, read `{openspec_root}/architecture_triage_log.md` (and anything an older brief still records in its Section 4) before the first Phase 1 question. Each row is a decision the developer made in `/sdd-egm:sdd-egm-architect-review`. If the file is missing, continue without it.

*   **Use the rows that touch this cut**: rows that name the cut or one of its interfaces, rows marked `[DEFERRED_TO_CUT: <this cut>]`, and system-wide rows.
*   **Treat them as settled**: do not ask about them again and do not design against them. A `[DEFERRED_TO_CUT: <this cut>]` row is work this design must cover, in the terms of its Resolution / Invariant cell.
*   **Write them into the design once**: state each one that constrains the cut as a System Invariant, an interface rule, or a Non-Goal in Section 3, and cite its finding ID there, for example `(RSK-014)`. Do not repeat the ID elsewhere in the design. Reviewers and the build agents read `design.md`, not the triage log.
*   **Ask before overturning one**: if a developer request contradicts a row, name the row and ask whether to replace that decision. If the developer confirms, record the new decision in Section 3 with `Supersedes <finding_id>`. Never edit the triage log.

---

## Phase 1: Socratic Requirements Discovery

Conduct focused, 1-by-1 single-question Socratic interviews to align requirements, constraints, and operational architecture:

### 1.1 Single-Question Pacing & Lead Recommendations

1. **Brownfield Codebase Reconnaissance**:
    *   When modifying existing files in a workspace, inspect the target
        modules, their callers, and existing tests before Turn 1 questioning,
        treat any referenced audit reports or tickets as symptom inputs rather
        than pre-approved fixes whenever a proposed fix alters observable
        behavior, and record non-destructive state/behavior preservation
        invariants (`INV-X`) for the existing code the cut changes in Stage 2.
2. **Single-Question Pacing**:
   * Enforce strict 1-by-1 question pacing. Ask 1 high-impact question per conversational turn.
   * Never bundle multiple architectural questions into a single turn.
3. **Lead Recommendations**:
   * For every question asked, present concrete lead recommendations and trade-off options.
   * Provide opinionated defaults grounded in system invariants and archetype boundaries.
   * Present every Socratic question and all trade-off options directly in plain chat Markdown—never invoke `AskUserQuestion` (whose compact terminal picker truncates detailed option explanations and examples). When comparing 2–4 design options, write numbered Markdown options with `(Recommended)` first and explain each option's behavior, concrete examples, and trade-offs in detail.

### 1.2 Checkbox Confirmation & Direct Drafting Transition

1. **Checkbox Confirmation**:
   * Require explicit confirmation before concluding discussion points.
2. **Direct Drafting Transition**:
   * Upon reaching consensus across problem statement, boundaries, interface contracts, invariants, and evaluation harness architecture, transition directly to Phase 2 drafting.
   * Initialize `{openspec_root}/specs/<subsystem_id>/.design_draft.md`.

### 1.3 Evaluation Harness Architecture & Invariant Grading Policy Alignment

1. **Workspace Convention Discovery**:
   * Whenever a cut introduces or modifies LLM prompts, skills, agent workflows, or runtime model invocations in a target software project, inspect the target workspace (`tests/eval/`, `pyproject.toml`, `package.json`) to detect existing project evaluation conventions before asking a dedicated Socratic question aligning on:
     1. **Target Project's Evaluation Harness Stack**: `Eval Runner & SDK Stack`, `Tool-Call & Trajectory Interception Mechanism`, and `LLM Judge Framework/Model`.
     2. **Invariant Grading Policy**: Which behavioral invariants and flows are verified via `Deterministic Tool-Call Check` (tool-call trajectory/schema assertions) vs. `LLM-as-a-Judge` vs. `Hybrid` (`Hybrid (Tool-Call Check + Judge)`).
2. **Zero-Eval Fast-Path**:
    *   For purely deterministic code, CLI scripts, or `infra` cuts with zero
        runtime LLM/agent behavior (or when the engineer explicitly opts out of
        LLM evaluations for the cut), skip evaluation questioning and record
        `Eval Scope: None (Purely Deterministic Cut — No Runtime LLM/Agent
        Behavior)` in Section 4. For human-facing cuts, still add live user
        acceptance checks in `4.3.3` (tier `probe` in `4.2`) instead of claiming
        100% offline unit-test verification.

### 1.4 External Platform Currency & Superseding Features

1. **Current Versions**: Whenever the cut calls external APIs, SDKs, or models, search the provider's official documentation, changelog, and deprecation pages before asking the engineer to confirm the current stable versions to use (model IDs, SDK packages and versions, API versions).
2. **Superseding Features**: In the same search, look for recently released platform features (e.g. built-in tools, managed services, new API capabilities) that already do part of what the cut plans to build, or would make it simpler.
3. **Recording**: Raise the findings as one Socratic question with a lead recommendation. Record the agreed versions, each with its source URL, in the External Versions table in Section 2. Record an adopted feature in Section 2 and a rejected one, with its rationale, in the Section 3 Deferred Options table.

### 1.5 External Boundary Probes (Read-Only)

1. **Applicability & Zero-Probe Fast-Path**: Applies only when the cut depends on an external CLI, HTTP/RPC API, managed service, or platform runtime whose real wire schema, exit code, or runtime behavior affects Section 2 contracts. For purely local or offline cuts with zero external CLI/API/runtime boundaries, skip probing completely (zero extra turns, zero `UNVERIFIED_LIVE_ASSUMPTION` tags).
2. **Permission First & Read-Only Boundary**: Once external boundaries are identified during Phase 1 (never hijacking Turn 1), ask the engineer's permission in one concise Phase 1 turn, proposing at most 1 fast, strictly **read-only** probe per external boundary (exact command and what schema/behavior it checks). Never invoke external CLIs/APIs/services silently before the engineer approves, and never probe mutating or destructive operations (`create`, `update`, `delete`, `post`, `publish`, `apply`) even if requested—restrict probes strictly to read-only inspection (`--help`, `get`, `list`, `status`, `describe`, `GET`).
3. **Permitted Local Probes**: Run only approved read-only probe(s) without creating prototype or scratch files outside `{openspec_root}/`. Inspect real output quirks (`null` vs `[]`, wrapper envelopes, pagination keys, exit codes) and pin the verified shapes in `design.md` Section 2.
4. **Credential- or Access-Gated Boundaries**: When a probe requires API keys, tokens, or network/account access unavailable in the workspace, never ask the engineer to paste secrets into chat. Provide a minimal, copy-pasteable read-only probe snippet in chat reading credentials from environment variables (e.g., `$SERVICE_API_KEY`), ask the engineer to run it locally and paste redacted output (or skip), and record the observed shape in `design.md` Section 2. Keep probe snippets strictly in chat—never put probe scripts or sample code into `design.md`.
5. **Declined or Unreachable Boundaries**: If the engineer declines probing, skips running the snippet, or a probe fails/cannot reach the service (including mutating operations refused under the read-only rule), continue drafting without stalling and explicitly tag every unprobed external wire/runtime assumption in `design.md` Section 2 with `UNVERIFIED_LIVE_ASSUMPTION` (stating what remains unverified).

---

## Phase 2: Staged Technical Drafting & Stage Approvals

Drafting proceeds sequentially across 3 stages within `{openspec_root}/specs/<subsystem_id>/.design_draft.md` using plain workspace file writes and targeted edits, separated by explicit stage approvals in plain chat before advancing.

**Stage Approval Format**: Show the content being approved in chat first and request stage approval in plain chat (never via `AskUserQuestion` modal prompts). Never invoke `AskUserQuestion` in Phase 1 or Phase 2; present all Phase 1 trade-off options directly in plain chat Markdown (numbered, with `(Recommended)` first and detailed trade-off discussion) so the developer can read and discuss them in full. Any reply short of explicit approval (questions, partial feedback, requested edits) is treated as a revision request.

**Design Altitude & No Sample Code**: Express all behavior in `design.md` as declarative contracts—plain prose, tables, CLI flag specs, public function signatures, wire/data/config schemas, exit codes, system invariants, and Mermaid architecture diagrams. **Do not include sample or implementation code** in `design.md` (no multi-line Python/Go/TypeScript/bash function bodies, no private `_helper` signatures or implementations, no raw multi-line SQL query implementations, and no sprawling branch-by-branch defensive validation matrices for routine errors such as malformed JSON, unknown keys, or unreadable files—pin the schema and state a single concise fail-closed rule instead).

### Stage 1: Problem Statement & Goals

* **Content**:
  * YAML Frontmatter (`sdd_cut_archetype`, `sdd_spec_id: SPEC-<subsystem_id>`, `sdd_level: COMPONENT`, `sdd_implements`, `sdd_impl_status: NOT_STARTED`). Only `/sdd-egm:sdd-egm-build` changes `sdd_impl_status`; design drafting and review leave it at `NOT_STARTED`.
  * Section 1: Overview (what the cut does and how it is used), Problem Statement, Measurable Goals (G-1..G-N). Do not add a user-journey matrix: Section 2 pins each command's flags, state changes, and exit codes once.
* **Stage 1 Approval**: Present Stage 1 sections to the engineer in chat, request explicit approval in plain chat to advance to Stage 2, and await approval before proceeding.

### Stage 2: Architecture, Interface Schemas & Scope Boundaries

* **Content**:
  * Section 2: High-Level Architecture, Interface Schemas (for every command or entry point: its invocation, flags, state changes, and exit or error behavior), Data Models, Wire Protocols, System Invariants, and an External Versions table (model IDs, SDK packages, and API versions, each with its source URL). Pin verified external probe shapes (§1.5) and tag any unprobed external boundary assumptions as `UNVERIFIED_LIVE_ASSUMPTION`. When the cut changes existing code, also state which existing interfaces and callers change and how.
  * Section 3: Scope Boundaries, Non-Goals, and Deferred Options table.
* **Stage 2 Approval**: Present Stage 2 sections to the engineer in chat, request explicit approval in plain chat to advance to Stage 3, and await approval before proceeding.

### Stage 3: Deliverables, Coverage & Verification

* **Content**:
  * Structure `Section 4: Implementation Plan & Verification Strategy` into three subsections (explicitly prohibiting file-by-file plans, 1-by-1 `EVAL-XX` scenario matrices, exact judge prompt text, and assertion code snippets in `design.md`; `/sdd-egm:sdd-egm-build` chooses the file layout and the test files, and authors the individual test and evaluation scenarios from these contracts):
    * **Subsection 4.1: Deliverable Status**: A table with the columns `Done`, `Deliverable`, `Test Tier` and one row per thing the cut must deliver: each command or entry point, public module, prompt or skill file, config, schema or manifest, and document that Sections 1–3 promise. Name a row by the path Section 2 pins for it; when Section 2 pins no path, use a short name and leave the file to the build. The `Deliverable` cell holds that name only, with no description or scope note (Section 2 says what each deliverable does). Do not add rows for test files or internal helper modules, and do not add a table of target files. Each row holds an unchecked box (`[ ]`) and the tier—or comma-separated tiers, e.g. `unit, probe`—from `unit`, `linter`, `probe`, or `eval` that verifies the deliverable, consistent with Subsection 4.2. `/sdd-egm:sdd-egm-build` plans its work from this table and checks rows off (`[x]`) as it verifies them, so keep the rows in step with Sections 1–3 and Subsection 4.2 whenever they change.
    * **Subsection 4.2: Invariant & Requirement Coverage Table**: Maps each architectural invariant (`INV-X`) and measurable goal (`G-X`) to its `Primary Verification Tier` (`unit`, `linter`, `probe`, `eval`) and `Grading / Verification Policy` (`Deterministic Assertion`, `Deterministic Tool-Call Check`, `LLM-as-a-Judge`, `Hybrid (Tool-Call Check + Judge)`, or `Manual / Live Check` for `probe` rows).
    * **Subsection 4.3: Verification Plan & Evaluation Harness Architecture**:
      * `4.3.1 Offline Verification Plan`: Commands and scope for unit tests and static linters (an optional unit-test catalog may live here).
      * `4.3.2 Behavioral Evaluation Harness Architecture` (or `Eval Scope: None (Purely Deterministic Cut — No Runtime LLM/Agent Behavior)`):
        1. `Eval Runner & SDK Stack`: Exact CLI/framework command, suite location under `tests/eval/`, and agent/model SDK executing the target project's evaluation suite.
        2. `Tool-Call & Trajectory Interception Mechanism`: Runtime mechanism intercepting and recording tool calls, arguments, and state mutations in the target project.
        3. `LLM Judge Framework & Grading Policy`: SDK/model invoking the judge (or `N/A — Pure Deterministic Checks Only` if zero invariants require a judge), scoring/threshold policy, and the invariant-level boundary between `Deterministic Tool-Call Check` assertions and `LLM-as-a-Judge` semantic grading.
      * `4.3.3 User Acceptance Testing` *(human-facing cuts—chat, UI, prompts/approvals, rendered docs/reports/emails, or operator workflows; omit for purely internal cuts)*: Concrete live or staging checks (tier `probe` in 4.2) covering rendering, readability, human interaction, and real-environment behavior.
* **Stage 3 Approval**: Present completed Stage 3 draft to the engineer in chat and request final promotion approval in plain chat to promote `.design_draft.md` to canonical `design.md`.

---

## Phase 3: Atomic Design Promotion & Ephemeral Cleanup

Upon receiving explicit human approval for final promotion:

1. **Atomic Promotion & Structural Check**:
   * Promote `{openspec_root}/specs/<subsystem_id>/.design_draft.md` to canonical `{openspec_root}/specs/<subsystem_id>/design.md` on disk.
   * Atomically unlink or rename `.design_draft.md` so that only canonical `design.md` remains on disk.
   * Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/specs/<subsystem_id>/design.md" --structure` and resolve any reported error before handing off.
2. **Roadmap Append Handling**:
    *   In **Ad-Hoc Roadmap Cut Mode**: Atomically append the new cut block to
        Section 5 and the corresponding Mermaid DAG node to Section 3 of
        `architecture_brief.md`, in the `/sdd-egm:sdd-egm-architect` cut format described
        under Ad-Hoc Roadmap Cut Mode.
    *   In **Roadmap Cut Mode** (already declared) or **Standalone Zero-Brief
        Mode**: Skip modifying `architecture_brief.md` without error.
3. **Downstream Handoff**:
   * Output a completion summary displaying canonical `design.md` coordinates.
   * Recommend running design review: `/sdd-egm:sdd-egm-review <subsystem_id>`.
