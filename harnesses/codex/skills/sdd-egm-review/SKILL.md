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
name: sdd-egm-review
disable-model-invocation: true
description: 8-Goldfish technical design review swarm. Dispatches parallel specialist reviewers across macro architecture, execution details, and operability, aggregating prioritized findings into structured executive triage (fast-path batching or interactive multi-turn walkthroughs).
---

# $sdd-egm-review: Concurrent 8-Goldfish Review Swarm & Executive Triage

**Codex invocation & subagent dispatch**: Invoke this skill via `$sdd-egm-review` (or run `/skills` to pick it from the skills menu). Resolve `<plugin_root>` as the absolute directory 3 levels above this `SKILL.md` (`<plugin_root>/skills/sdd-egm-review/SKILL.md`). Launch each subagent this skill names via `spawn_agent` as a general-purpose subagent with fresh-context isolation: inspect the active `spawn_agent` schema and pass `fork_context: false` when `fork_context` is present or `fork_turns: "none"` when `fork_turns` is present (never inherit parent conversation turns), and when `task_name` is present pass a unique lowercase `task_name` on every spawn (for example `<agent_name>_1`, `<agent_name>_2`—never reuse a `task_name` in the same session). Begin every subagent prompt with: `"Read and follow your role persona in <plugin_root>/agents/<agent_name>.md (for example <plugin_root>/agents/sdd_egm_synthesizer_review.md; PluginRoot: <plugin_root>) before inspecting any target files."` Call `wait_agent` matching its active schema (`targets` in V1, or `{timeout_ms}` only in V2 where final replies arrive via `<inter_agent_message>`), read the subagent\'s final reply, and close it via `close_agent` when exposed.

**Usage:** `$sdd-egm-review [subsystem_id or filesystem_path]`

---

## Overview

The `$sdd-egm-review` skill orchestrates multi-perspective architectural, implementation, and operational design reviews for the SDD-EGM Spec-Driven Development (SDD) framework.

It operates polymorphically over both canonical OpenSpec cut specifications (`{openspec_root}/specs/<subsystem_id>/design.md`) and arbitrary architecture plan documents (such as saved plan files). It enforces symlink-resolved physical workspace root containment, constructs the canonical `ReviewDispatchPayload`, delegates review to `sdd_egm_synthesizer_review`, renders executive triage, and applies plan remediation either via `sdd_egm_remediator_design` (for OpenSpec cuts) or direct bottom-up conversational plan editing (for arbitrary plans).

---

## Tone & Critical Rigor

Challenge assumptions, surface edge cases and trade-offs before agreeing, and lead with risks or gaps rather than praise. Never use validating flattery (*"great"*, *"brilliant"*, *"smart"*, *"spot-on"*, *"perfect"*) or polite apologies (*"I apologize"*, *"I am sorry"*); maintain a clinical, matter-of-fact engineering tone.

---

## Workflow Stages

### Stage 1: Target Resolution, Plugin Root, Workspace Jail Verification & Mode Branching

0. **Dynamic Plugin-Root Resolution**:
   * Resolve `<plugin_root>` by ascending 3 directory levels from the discovered absolute path of this skill file (`<plugin_root>/skills/sdd-egm-review/SKILL.md`); never substitute files from the user's repository for bundled plugin personas or scripts. Always invoke scripts via `python3 "<plugin_root>/scripts/<script>.py"`.

1. **Target Resolution Order**:
   * **Tier 1 (Omitted Target)**: If `target` is omitted, prompt the user or infer the current cut from active workspace context.
   * **Tier 2 (Bare Cut Slug)**: Discover `{openspec_root}` at `docs/openspec/` with fallback `.openspec/` (or `<subproject>/docs/openspec/` with fallback `<subproject>/.openspec/` in a monorepo). If `target` matches a cut directory `{openspec_root}/specs/<target>/`:
     * Verify whether `design.md` physically exists on disk.
     * If `design.md` does NOT exist (e.g. only `.design_draft.md` or directory exists), emit a `DESIGN_NOT_FOUND` diagnostic instructing the user to complete or promote drafting via `$sdd-egm-draft-and-discuss <target>` before reviewing:
       ```markdown
       DESIGN_NOT_FOUND: Canonical design document not found at `{openspec_root}/specs/<target>/design.md`.
       If drafting is in-progress, please complete and promote the draft via `$sdd-egm-draft-and-discuss <target>`.
       ```
     * If `design.md` exists, resolve `target` to `{openspec_root}/specs/<target>/design.md` and activate **OpenSpec Cut Mode**.
   * **Tier 3 (Filesystem Path)**: Otherwise, canonicalize and resolve `target` as an absolute filesystem path. If file does not exist, halt with `FileNotFoundError`.

2. **Symlink-Resolved Workspace Boundary Check**:
   * Verify that the canonicalized target path and report output path reside within the repository workspace root (`CWD`), resolving all intermediate symlinks on both the target path and `workspace_root` to physical paths (`Path.resolve()`).
   * If any path traversal attempts or symlink escapes outside the repository root boundary are detected, immediately halt execution with an `OUT_OF_BOUNDS_TARGET` exception prior to reading or writing any files:
     ```markdown
     OUT_OF_BOUNDS_TARGET: Target path escapes repository boundary.
     ```

3. **Mode Branching & Pre-Flight Check**:
   * **Branch A: OpenSpec Cut Mode**:
     * Activated when resolved path is located within `{openspec_root}/specs/` or contains canonical OpenSpec frontmatter (`sdd_spec_id`).
     * `TargetFile`: `{openspec_root}/specs/<subsystem_id>/design.md`.
     * `TargetArtifact`: `{openspec_root}/specs/<subsystem_id>/goldfish_review_report.md`.
     * Pre-flight concordance check: execute `python3 "<plugin_root>/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/specs/<subsystem_id>/design.md"`. If exit code is 1, halt review dispatch and display broken link diagnostics.
     * `ContextDocuments`: List `{openspec_root}/architecture_brief.md` and `{openspec_root}/architecture_triage_log.md`, each only if present; `[]` if neither exists.
     * Triage remediation: Delegated to `sdd_egm_remediator_design`.
   * **Branch B: Arbitrary Plan Mode**:
     * Activated when resolved path is outside `{openspec_root}/specs/` and lacks OpenSpec frontmatter (e.g. `plans/auth.md`).
     * `TargetFile`: `<resolved_plan_path>`.
     * `TargetArtifact`: `<target_dir>/<plan_stem>_goldfish_review_report.md`.
     * Pre-flight concordance check: **Bypassed entirely** (arbitrary plans are not required to follow OpenSpec markdown link schemas).
     * `ContextDocuments`: Pass `[]` (empty collection).
     * Triage remediation: **Bypass `sdd_egm_remediator_design`**. Dispositions are recorded directly into `TargetArtifact` triage columns, and accepted changes are applied directly to the plan file with targeted line edits, applied bottom-up or after a fresh re-read, to prevent coordinate drift and avoid full-document rewriting.

4. **Document Loading & Frontmatter Ingestion**:
   * Read `TargetFile`.
   * In OpenSpec Cut Mode, extract `sdd_cut_archetype` from Line-1 frontmatter metadata. In Arbitrary Plan Mode, set `TargetArchetype: null`.

---

### Stage 2: Swarm Delegation to Synthesizer

1. **Monotonic Finding ID Seed Calculation**:
   * Inspect existing `TargetArtifact` on disk if present.
   * On Iteration 1 when `TargetArtifact` does not exist or contains zero findings, `InitialFindingIdSeed` evaluates to `1`.
   * On Iteration N >= 2, inspect existing findings in `TargetArtifact` and calculate `InitialFindingIdSeed` as `max(REV-XXX) + 1`.
   * On Iteration N >= 2, also run `python3 "<plugin_root>/scripts/sdd_egm_triage_log.py" --review-report "<TargetArtifact>"`. It writes `review_triage_log.md` next to the report (`<plan_stem>_review_triage_log.md` in Arbitrary Plan Mode): one row for every finding that already has a decision. When that file exists afterwards, add its path to `ContextDocuments`, so that the reviewers see the earlier decisions of this review and do not re-argue them.

2. **Invoke Review Synthesizer**:
   * Launch `sdd_egm_synthesizer_review` via fresh-context `spawn_agent`, prepending the `<plugin_root>/agents/sdd_egm_synthesizer_review.md` persona preamble ahead of the canonical `ReviewDispatchPayload` JSON payload:
     ```json
     {
       "PluginRoot": "<plugin_root>",
       "TargetFile": "<resolved_target_file>",
       "TargetArtifact": "<resolved_target_artifact>",
       "TargetArchetype": "<sdd_cut_archetype_or_null>",
       "ContextDocuments": ["<architecture_brief_triage_log_and_review_triage_log_or_empty>"],
       "InitialFindingIdSeed": 1
     }
     ```
   * State in chat that the review swarm is running before you launch `sdd_egm_synthesizer_review` via `spawn_agent`, then wait for it to finish with `wait_agent` (and close it via `close_agent` when exposed).

---

### Stage 3: Ingest 4-Table Report & Present 3-Path Executive Triage Menu

1. **Ingest Review Report Artifact**:
   * Ingest findings from `sdd_egm_synthesizer_review` and read the active iteration's full `#### REV-XXX` breakdowns from `{openspec_root}/specs/<subsystem_id>/goldfish_review_report.md` on disk, segregated into four distinct report tables:
     - **Table 1: Macro Architecture Findings** (critical structural, contract, and architectural issues)
     - **Table 2: Implementation Deferrals** (`[DEFERRED_TO_IMPLEMENTATION]` or deferred to cut)
     - **Table 3: Relitigations** (relitigations of previously established concepts or rejected proposals)
     - **Table 4: Minor Formatting & Mechanical Quality** (nits, styling, layout polish)

2. **Executive Blocker Visibility & Non-Blocking Triage**:
   * **Highlight Blockers**: Prominently display unresolved 🔴 Blocker findings in chat to ensure executive awareness and prioritize attention.
   * **Non-Blocking Partial Dispatch & Arbitrary Triage Ordering**: Unresolved 🔴 Blockers govern milestone completion and downstream `$sdd-egm-build` handoff (Stage 5), NOT active triage flow. Engineers may triage findings in any order; immediately process and dispatch every received disposition (including non-blockers while blockers remain open) to `sdd_egm_remediator_design` without buffering or waiting for blocker resolution.

3. **Display Consolidated Triage Breakdown**:
   * Present finding counts categorized by severity in chat:
     * 🔴 **Blockers**: `<count>` critical issues blocking progression.
     * 🟡 **Majors**: `<count>` significant maintainability or architectural risks.
     * 🟢 **Nits**: `<count>` minor formatting or polish items.
   * Provide a direct link to `{openspec_root}/specs/<subsystem_id>/goldfish_review_report.md`.

4. **Three-Path Executive Triage Orchestration**:
   Render the 3 interactive triage options in chat:
   * **Option 1: Upfront Batching**:
     - Automated default dispositions:
       - Table 2 (Implementation Deferrals) mapped to `DEFERRED_TO_IMPLEMENTATION`
       - Table 3 (Relitigations) mapped to `REJECTED`
       - Table 4 (Minor Formatting) mapped to `ACCEPTED`
     - Table 1 (Macro Architecture) and all 🔴 Blocker findings are presented for explicit human review and disposition.
     - Dispatches a batch `DesignRemediationTask` with `action: "MUTATE"` containing all staged decision records to `sdd_egm_remediator_design`.
   * **Option 2: Focused Walkthrough (Recommended)**:
     - Interactive turn-by-turn resolution stepping through Table 1, 🔴 Blockers, and 🟡 Majors with orchestrator skepticism stress-tests.
     - Executes the **Sequential Walkthrough** (defined in Stage 4.3: dispatch Finding k to `sdd_egm_remediator_design`, wait for its `TurnAcknowledgment`, then render Finding k+1).
     - Concludes with an executive confirmation table batch-resolving remaining Table 2 Implementation Deferrals (`DEFERRED_TO_IMPLEMENTATION`), Table 3 Relitigations (`REJECTED`), and Table 4 🟢 Nits (`ACCEPTED`).
   * **Option 3: Detailed Walkthrough**:
     - Exhaustive turn-by-turn resolution stepping through every individual finding across all 4 tables one-by-one using the **Sequential Walkthrough**.

5. **Faithful Goldfish Reporting, Proactive Skepticism & Transparent Batching**:
   * **Dual-Lens Presentation Contract**: Present faithful Goldfish findings (exact ID, severity, lens, hazard, safeguard) alongside independent skeptical critique in clear plain English.
   * **Proactive Upfront Scan (Business Decisions vs. Coding Minutiae & Trust-Model Over-Engineering)**: Before walking open findings one-by-one (including when resuming Focused Walkthrough mid-report), proactively scan ALL remaining open findings and surface the distinction upfront—without waiting for the user to push back:
     - **Isolate genuine product, business, governance, or operational decisions first**: Surface the real decisions that require human judgment (such as scope/goal strictness, multi-environment coexistence or rollout behavior, breaking interface contracts, or real operational risks) with plain-English trade-offs and a concrete recommendation.
     - **Call out coding/implementation/doc-cleanup minutiae upfront**: Proactively flag low-level engineering or doc-polish items (such as internal module splits, helper signatures, internal skip-list or log-field mechanics, idempotency wording tweaks, or doc typos) as non-business engineering details and recommend pragmatic handling (`DEFERRED_TO_IMPLEMENTATION` or concise doc cleanup) as a transparent batch rather than dragging the user into heavy one-by-one debates.
     - **Challenge over-engineered adversarial/trust-boundary controls**: Stress-test every security and hardening finding against the system's actual threat model and team context. When Goldfish reviewers propose heavy defensive gates, identity pinning, drift-comparison checks, or operator-override friction for a small trusted internal team, proactively flag them as over-engineered upfront and recommend `REJECT` (or a lightweight pragmatic alternative) instead of treating them as heavy architectural debates.
   * Stress-test against Single-SUT Purity, YAGNI, and declarative invariants. Prohibit literal language-specific snippets in `design.md`.
   * Provide an opinionated clinical recommendation (`ACCEPT`, `MODIFY`, `DEFERRED_TO_IMPLEMENTATION`, or `REJECT`) with concrete technical rationale. Recommend `DEFERRED_TO_IMPLEMENTATION` whenever a finding concerns low-level implementation or test-harness mechanics that should be recorded in `goldfish_review_report.md` without bloating `design.md`.
   * **Explicit Per-Finding Batch Presentation**: Whenever proposing any batch for user confirmation (Option 1 Upfront Batching, Option 2 concluding batch, or a proposed minutiae/doc-cleanup batch), display **every individual finding ID (`REV-XXX`)** alongside a clear plain-English summary of what is actually wrong and its proposed disposition—never hide findings behind vague group counts or partial examples (e.g. *"Three are small coding details, e.g. ..."*).
   * **Plain-Chat Triage Rule**: All triage menus, finding breakdowns, dual-lens evaluations, and resolution options MUST be printed directly into the visible chat transcript as standard Markdown.

---

### Stage 4: Dual-Artifact Remediation & Design Purity

1. **Design Purity & Triage Log Isolation**:
   * All review findings, dispositions, and triage decision histories are confined to `goldfish_review_report.md`.
   * The review orchestrator and remediator MUST NOT inject markdown review tables, intermediate JSON ledger references, or paired comment delimiters into `design.md`.

2. **Elimination of Intermediate On-Disk Ledgers in Design Review**:
   * No intermediate ledger files are created or read on disk, and external ledger scripts are never invoked.
   * Triage state is maintained directly between `goldfish_review_report.md` on disk and in-memory `DesignDecisionRecord` payloads dispatched to `sdd_egm_remediator_design`.

3. **Delegation to `sdd_egm_remediator_design` & Sequential Execution**:
   * Launch a fresh `sdd_egm_remediator_design` via `spawn_agent` for each `DesignRemediationTask` envelope (`action: "MUTATE"` and `decisions: [...]`), wait via `wait_agent` for its final reply, and close it via `close_agent` when exposed.
   * **Mandatory Remediator Delegation (Pre-Registered Hidden Subagent)**: In OpenSpec Cut Mode, `sdd_egm_remediator_design` runs as a fresh-context `spawn_agent` subagent (`fork_context: false` or `fork_turns: "none"`, reading `<plugin_root>/agents/sdd_egm_remediator_design.md`)—invoke it directly via `spawn_agent`, and NEVER bypass delegation to edit `design.md` or `goldfish_review_report.md` directly.
   * `sdd_egm_remediator_design` executes fresh disk re-reads of `goldfish_review_report.md`, updates triage columns (`Disposition`, `Resolution / Invariant`), updates `design.md` with targeted line edits, reconciles cross-section ripples live on disk, and emits `TurnAcknowledgment`.
   * **Single In-Flight Remediation (`N_in_flight <= 1`)**:
     - The orchestrator dispatches remediation for Finding k and waits for its `TurnAcknowledgment` before presenting Finding k+1 to the user.
     - The orchestrator reads Finding k's `TurnAcknowledgment` from the remediator's final reply:
       - **Happy Path (`status: "ACK"`)**: Proceed. Render Finding k+1 and collect the user's decision.
       - **Contradiction / Conflict Halt (`status: "SECONDARY_DECISION_REQUIRED"` or `EXECUTION_FAILURE`)**: Halt immediately. Surface Finding k's contradiction or failure to the user in chat and resolve it before rendering Finding k+1.
       - **Single-Writer Serialization Guard (`C_active <= 1`)**: Never dispatch concurrent mutating tasks to `sdd_egm_remediator_design`. Each dispatch waits for the reply to the one before it.
       - **Self-Contained Active-Finding Presentation (No Bare ACK Replies)**: If a `TurnAcknowledgment` (`status: "ACK"`) arrives from `sdd_egm_remediator_design` while an open finding is still awaiting the user's decision, never emit a bare status reply like *"REV-029 is saved; ready for your call on REV-030 above"* that forces the user to scroll up. Either wait silently if the active finding was already displayed cleanly in the immediately preceding turn, or re-present the active finding in self-contained plain English (what is wrong, proposal, and recommendation).

4. **Contradiction Stop-and-Ask Safety Bound**:
   * If `sdd_egm_remediator_design` returns `status: "SECONDARY_DECISION_REQUIRED"`, the orchestrator halts immediately, prints the conflicting architectural choices in chat, and prompts the engineer for resolution before proceeding.
   * If the engineer approves an override, re-dispatch the decision with `[OVERRIDE_CONTRADICTION]` included in the resolution string to override the conflict.

5. **Finalize Session**:
   * When all triage decisions have been processed, confirm that every remediation turn resolved cleanly with `status: "ACK"`.
   * Launch a fresh `sdd_egm_remediator_design` with a `DesignRemediationTask` (`action: "FINALIZE"`, `decisions: []`), and append the `TurnAcknowledgment` replies collected in this session so that it can aggregate them.
   * Remediator performs a final referential audit and emits `RemediationCascadeSummary` with `status: "SUCCESS"`.

---

### Stage 5: Post-Remediation Verification & Downstream Handoff

1. **Post-Remediation Concordance Check**:
   * Following completion of triage remediation, re-execute `scripts/sdd_egm_concordance_lint.py` against `design.md` using the dynamically resolved plugin-root path:
     `python3 "<plugin_root>/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/specs/<subsystem_id>/design.md"`
   * If the post-remediation lint exits with code 1, the orchestrator halts and displays the diagnostic errors in chat for engineer remediation.
   * If the post-remediation lint exits with code 0, proceed to handoff options.

2. **Unresolved Blocker Check for Build Progression**:
   * **Downstream Implementation Check**: The orchestrator MUST NOT offer, grant, or recommend downstream implementation (`$sdd-egm-build <subsystem_id>`) while any 🔴 Blocker finding remains in an unresolved state on disk in `goldfish_review_report.md`.
   * **100% Blocker Disposition Requirement**: All 🔴 Blocker findings must receive an explicit human disposition (`ACCEPTED`, `REJECTED`, or `DEFERRED_TO_IMPLEMENTATION`) and have their remediations applied before `$sdd-egm-build` can be invoked.
   * **Session Preservation of Partial Work**: If an engineer pauses, halts, or ends a triage session with blockers still open, all partial mutations previously dispatched and applied to `design.md` and `goldfish_review_report.md` remain permanently committed to disk. The orchestrator summarizes the remaining unresolved blockers and prompts for their resolution, but never rolls back or invalidates previously applied partial mutations.

3. **Iterative Swarm Re-Run or Build Handoff**:
   * Present options to the engineer:
     * **Swarm Re-Run**: Re-run the review swarm (Iteration N >= 2). Existing finding IDs are preserved in `goldfish_review_report.md`, `InitialFindingIdSeed` is calculated as `max(REV-XXX) + 1`, and a new review iteration is dispatched.
     * **Implementation Handoff (Conditioned on Zero Unresolved Blockers)**: If all 🔴 Blockers are resolved and post-remediation concordance passes, print the next command for implementation: `$sdd-egm-build <subsystem_id>`. If any blockers remain unresolved, suppress the `$sdd-egm-build` recommendation and list the blocking IDs requiring resolution.
