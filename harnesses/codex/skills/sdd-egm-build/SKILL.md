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
name: sdd-egm-build
disable-model-invocation: true
description: Automated test-driven code implementation engine. Converts approved design contracts (design.md) into native unit tests, writes the production code to make them pass, runs tests using local project build tools, and verifies test assertions and coverage.
---

# $sdd-egm-build: Red-Green TDD Engine & SHA-256 Test Lock

**Codex invocation & subagent dispatch**: Invoke this skill via `$sdd-egm-build` (or run `/skills` to pick it from the skills menu). Resolve `<plugin_root>` as the absolute directory 3 levels above this `SKILL.md` (`<plugin_root>/skills/sdd-egm-build/SKILL.md`). Launch each subagent this skill names via `spawn_agent` as a general-purpose subagent with fresh-context isolation: inspect the active `spawn_agent` schema and pass `fork_context: false` when `fork_context` is present or `fork_turns: "none"` when `fork_turns` is present (never inherit parent conversation turns), and when `task_name` is present pass a unique lowercase `task_name` on every spawn (for example `<agent_name>_1`, `<agent_name>_2`—never reuse a `task_name` in the same session). Begin every subagent prompt with: `"Read and follow your role persona in <plugin_root>/agents/<agent_name>.md (for example <plugin_root>/agents/sdd_egm_red_implementer.md; PluginRoot: <plugin_root>) before inspecting any target files."` Call `wait_agent` matching its active schema (`targets` in V1, or `{timeout_ms}` only in V2 where final replies arrive via `<inter_agent_message>`), read the subagent\'s final reply, and close it via `close_agent` when exposed.

**Usage:** `$sdd-egm-build <subsystem_id>`

Where `<subsystem_id>` is a required positional argument matching regex `^[a-zA-Z0-9_-]+$`.

---

## Overview

The `$sdd-egm-build` skill orchestrates the offline Red-Green Test-Driven Development (TDD) implementation lifecycle across three delivery tracks (`module`, `container_service`, and `infra`) resolved from `sdd_cut_archetype`.

---

## Execution Rules

1. **SHA-256 Test Lock (`scripts/sdd_egm_test_lock.py`)**:
   * Define `<lock_args>` as `--test-dir tests` (or `--test-dir <dir> --test-glob '<pattern>'` for co-located tests like `*_test.go` / `*.test.ts`). After Confirmation 1 approval, snapshot locked test files and fixtures via `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" snapshot <lock_args> --lock-file .test_lock.json` (saves backups in `.test_lock.json.backup/`).
   * `sdd_egm_green_implementer` is write-locked from creating, editing, or deleting any locked test file.
   * Any mismatch, edit, or unauthorized addition detected by `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" verify <lock_args> --expected-digest <LOCK_DIGEST> --lock-file .test_lock.json` exits 1 (`TAMPERING_DETECTED`), restores backups, quarantines tampered copies to `.test_lock_quarantine/`, and halts Green on Iteration 1 as `BLOCKED`.
   * Record `LOCK_DIGEST` from every `snapshot` and pass it via `--expected-digest` to `verify`; any digest mismatch is tampering.
2. **Fix Delegation**:
   * The root orchestrator MUST NOT directly edit production or test files during triage remediation.
   * The orchestrator MUST strictly delegate test fixes to `sdd_egm_red_implementer` (followed by Test Rigor re-audit, path-scoped commit amendment, and baseline hash update) and production code fixes to `sdd_egm_green_implementer` (followed by test immutability check and native test run).
3. **Bounded Native Execution & 32KB Log Bounding**:
   * All build, compilation, and test commands (`pytest`, `npm test`, `cargo test`, `go test ./...`) are executed with `CI=true` and `PYTHONUNBUFFERED=1` in a bounded loop (max 10 iterations).
   * Console outputs exceeding 32KB are clamped to first 16KB and last 16KB to prevent context saturation.
4. **True Red State & Failure Reporting**:
   * **True Red Requirement (Zero False-Positive Tests)**: For procedural tracks, verify that the test suite fails (`exit code != 0` on net-new/delta requirement assertions or unimplemented stubs; pre-existing baseline/preservation tests in a modified test file may pass). If all assertions pass (`exit code 0`) or a net-new capability test passes *before* production code is implemented, reject as a **False Positive Red State** and delegate fixes back to `sdd_egm_red_implementer`.
   * **No Silent Failures / Transparent Diagnostic Reporting**: Never swallow, hide, or silently bypass failed tests at any phase (Red, Green iterations, or final verification). Explicitly output in chat: the exact command executed, failure count, exit code, failing test names, and tracebacks.
5. **Offline Scope & Live Eval Verification**:
   * **Mandatory Red & Green Execution Across All Eval Modes**: Choosing `EVAL_PENDING` (skipping live LLM evaluation calls) MUST NEVER skip Step 2 (Red Phase), Step 3 (Test Rigor Audit), Step 4 (Green Phase), or Step 5 (Code Critic Audit) on initial cuts.
   * **Anti-Fabrication of Eval Verification**: When `eval_pending_requirements > 0`, `eval`-tier requirements in Section 4.2 MUST remain unchecked; Step 6.1 applies the full checkbox and `sdd_impl_status` rules.
   * Upon terminal failure (`BLOCKED` or `HOST_TOOLCHAIN_MISSING`), deliverable checkboxes in `design.md` Section 4 remain `[ ]` and `design.md` frontmatter retains `sdd_impl_status: NOT_STARTED`.
6. **Confirmation Checkpoints**:
   * For procedural tracks (`module`, `container_service`), the orchestrator is STRICTLY FORBIDDEN from autonomously bypassing Confirmation 1, Confirmation 2, or Confirmation 3 without stopping to present interactive options and receiving explicit user confirmation in chat.
   * For `infra`, Confirmations 1, 2, and 3 are bypassed, flowing directly to the Step 6 Interactive Staging Menu.
   * For `container_service`, Step 6 completes autonomously without an interactive staging pause.
7. **Offline Execution Scope**:
   * The orchestrator and all dispatched subagents MUST NOT execute mutating cloud commands (`terraform apply`, `gcloud`), container builds (`docker build`, `podman build`, `pack`), or background daemon processes during automated workflow phases. Verification is bounded strictly to local filesystem inspection, static linting, offline unit tests, and declared `tests/eval/` behavioral evaluation harnesses.
8. **Fresh Worker Spawns, Handover Context & Serial Barrier**:
    * **Fresh Worker Spawns**: Spawn a **fresh** `sdd_egm_red_implementer` or `sdd_egm_green_implementer` via `spawn_agent` (`fork_context: false` or `fork_turns: "none"`, reading `<plugin_root>/agents/<role>.md`) for every Red or Green turn: the first dispatch, each repair turn in Step 2–3/4.5 and Step 4's inner loop, every Step 5 repair round, and Step 6 remediation. Spawn a fresh audit synthesizer (`sdd_egm_synthesizer_test_audit`, `sdd_egm_synthesizer_code_critic`) on every audit/re-audit, wait via `wait_agent`, and close finished threads via `close_agent` when exposed.
    * **Single-Writer Serial Execution Barrier**: Never execute `sdd_egm_red_implementer` and `sdd_egm_green_implementer` concurrently. Wait for the active worker's 4-Part Worker Verification Report (`Outcome`, `What changed`, `Verification`, `Open items`) before transitioning phases or mutating `.test_lock.json`.
    * **Handover Context**: A fresh worker has no memory of earlier turns. On every turn after the first dispatch of a worker role, repeat that role's first-dispatch inputs (`design.md`, the active contracts and Section 4 deliverables, and target file paths; for Green also the read-only test paths) and add a structured **4-Part Handover Context** (`Prior Diff`, `Failed Command`, `Exact Error Trace`, `Prior Hypothesis`).
9. **Path-Scoped Test Commit Amendment & Batch Intake**:
    * **Path-Scoped Test Commit Amendment**: When a test assertion bug is remediated in Step 3.5 or 4.5, run `amend_files(<target_test_files>)` (Step 1.1) before re-sealing `.test_lock.json`, keeping dirty production files out of the Red test commit.
    * **Batch Questioning & Confirmations**: Use `request_user_input` (when available in the active Codex mode; otherwise pause and present the numbered options in chat and wait for an explicit user reply) for intake disambiguation or confirmation.

---

## Workflow Steps

### Step 1: Ingest & Pre-Flight Toolchain Discovery

1. **Subsystem Validation, Docroot, Plugin-Root & VCS Resolution**:
   * Validate `<subsystem_id>` against regex pattern `^[a-zA-Z0-9_-]+$`.
   * Discover `{openspec_root}` at `docs/openspec/` (fallback `.openspec/`), or `<subproject>/docs/openspec/` (fallback `<subproject>/.openspec/`) in a monorepo.
   * Resolve `<plugin_root>` by ascending 3 directory levels from the discovered absolute path of this skill file (`<plugin_root>/skills/sdd-egm-build/SKILL.md`); never substitute files from the user's repository for bundled plugin personas or scripts.
   * Inspect `{openspec_root}/specs/<subsystem_id>/design.md`. Halt with an actionable error if `design.md` is missing. (`design.md` is the sole normative contract.)
   * Detect workspace VCS (check `.jj` **before** `.git` so colocated Jujutsu repos use `jj`: `jj` via `.jj`, else `git` via `.git` / `git rev-parse --is-inside-work-tree`, else `hg` via `.hg`, else `none`—no VCS is required; preserve the engineer's configured VCS identity) and bind three path-scoped VCS helpers used across Steps 2–5:
     - `commit_files(<files>, <msg>)`: `jj`: `jj commit <files> -m <msg>`; `git`: `git add <files> && git commit --no-verify -m <msg>`; `hg`: `hg commit <files> -m <msg>`; `none`: no-op (`.test_lock.json.backup/` serves as baseline).
     - `amend_files(<files>)`: `jj`: `jj squash <files>`; `git`: `git add <files> && git commit --amend --no-edit --no-verify --only -- <files>`; `hg`: `hg amend <files>`; `none`: no-op.
     - `changed_files()`: `jj`: `jj diff --name-only`; `git`: union of `git diff --name-only HEAD` and `git ls-files --others --exclude-standard`; `hg`: `hg status --modified --added --unknown --no-status`; `none`: active `<target_production_files>` and `<target_test_files>`.
   * When starting a fresh cut (and NOT entering the `EVAL_PENDING` Resume / Promotion Fast-Path below), clear any stale `.test_lock.json` remaining in workspace root or subsystem directory from prior runs via `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" unlock --lock-file .test_lock.json`.
2. **Archetype Ingestion & Toolchain Pre-Flight**:
   * Parse `sdd_cut_archetype` from opening frontmatter lines 1–10 of `design.md` (stripping enclosing quotes and whitespace, `.lower()`), defaulting to `module`.
   * Route across `{module, container_service, infra}`, read the matching track reference once, and verify required host binaries before Step 2:
     - `module`: read `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"`.
     - `container_service`: if `design.md` Section 4 lists a `Dockerfile` or `Containerfile` deliverable, verify `command -v hadolint` succeeds (else halt immediately with `HOST_TOOLCHAIN_MISSING`); then read `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"`.
     - `infra`: if `design.md` declares zero cloud resource blocks, halt immediately with `SPEC_NO_DECLARATIVE_DIRECTIVES`; if `design.md` Section 4 lists `*.tf` or `*.tofu` manifest deliverables, verify `command -v terraform || command -v tofu` succeeds (else halt immediately with `HOST_TOOLCHAIN_MISSING`); then read `"<plugin_root>/skills/sdd-egm-build/references/infra.md"`.
3. **Eval Execution Mode Selection & `EVAL_PENDING` Resume / Promotion Fast-Path**:
   * **Engineer Eval Mode Choice**: When `design.md` Section 4 declares one or more `eval`-tier deliverables, Step 1 captures the engineer's choice to either **Run Live LLM Evaluations** (default when credentials are available) or **Skip Live LLM Evaluations (`EVAL_PENDING`)**. Initial cuts (`sdd_impl_status: NOT_STARTED`) still run Steps 2–5.
   * **Step 1 `EVAL_PENDING` Resume / Promotion Fast-Path**: When `$sdd-egm-build <subsystem_id>` is re-invoked on a cut at `sdd_impl_status: EVAL_PENDING` with live evaluations enabled:
     1. **Bypass Stale Lock Cleanup & Verify Test Lock Integrity**: Step 1 MUST bypass pre-flight stale lock cleanup (`sdd_egm_test_lock.py unlock`). Verify `.test_lock.json` via `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" verify <lock_args> --lock-file .test_lock.json` (`TEST_LOCK_VERIFIED`; record its `LOCK_DIGEST`), or snapshot a fresh `.test_lock.json` if superseded by an intervening cut when `<target_test_files>` do not appear in `changed_files()` (require a Test Rigor re-audit if `<target_test_files>` have uncommitted edits or no VCS is active).
     2. **Offline Sanity Check (`Step 4a`)**: Execute `Step 4a` offline unit tests + static linters asserting `100%` pass.
     3. **Bypass Step 2 True Red Enforcement & Transition to `Step 4b`**: Bypass Step 2 True Red failure enforcement (preventing `False Positive Red State` deadlocks against already-implemented production code) and transition directly to `Step 4b` live evaluation verification (and Step 5 Code Critic Audit if any repair occurs) before Step 6 promotion to `sdd_impl_status: VERIFIED` (`eval_status: LIVE_VERIFIED`).

---

### Step 2: Red Phase (Test Compilation & Baseline Verification)

#### Track A: Procedural Tracks (`module`, `container_service`)
* Execute §Step 2 of `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"` (read if not loaded): unlock `.test_lock.json`, run `sdd_egm_red_implementer`, verify True Red (`exit code != 0`, rejecting any `False Positive Red State`), commit baseline via `commit_files(<target_test_files>, "test: red-phase test baseline for <subsystem_id>")`, and print the Red summary.

#### Track B: Infrastructure Track (`infra`)
* Execute §Step 2 of `"<plugin_root>/skills/sdd-egm-build/references/infra.md"` (read if not loaded).

---

### Step 3: Pre-Green Test Rigor Audit & Baseline Snapshot

#### Track A: Procedural Tracks (`module`, `container_service`)
1. **Test Rigor Audit & Remediation (Step 3.5)**:
   * Execute §Step 3 of `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"`: run delta-scoped `sdd_egm_synthesizer_test_audit`, escalate on `ESCALATE_SPEC_CONFLICT` (see `procedural.md` §Mid-Build Design Amendment), remediate `CHANGES_REQUESTED` via `sdd_egm_red_implementer`, `amend_files(<modified_test_files>)` (Rule 9), and re-audit until `APPROVED`.
2. **Present Confirmation 1 & STOP**:
   * Present interactive options in chat and wait for user response:
     - `1. Proceed to Green Phase (Recommended)`
     - `2. Re-run Test Rigor Audit`
     - `3. Re-compile Tests (Red Phase)`
3. **Test Immutability Snapshot**:
   * Run `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" snapshot <lock_args> --lock-file .test_lock.json` and record `LOCK_DIGEST`. Exits 1 (`EMPTY_TEST_LOCK`, `INVALID_TEST_DIR_BOUNDARY`, `INVALID_BACKUP_DIR`, or `TEST_LOCK_SYMLINK_REJECTED`) on unsafe trees or symlinks.

#### Track B: Infrastructure Track (`infra`)
* The Test Rigor audit, Confirmation 1, and test locking are bypassed.

---

### Step 4: Green Phase (Production Code Implementation & Verification)

#### Track A: Procedural Tracks (`module`, `container_service`)
1. **Green Implementation, Tampering Interception & Verification (`Step 4a` / `Step 4b`)**:
   * Execute §Step 4 of `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"`: spawn `sdd_egm_green_implementer` and iterate `Step 4a` (unit tests, linters, `hadolint` on `container_service`) and `Step 4b` (live evals if enabled).
2. **Orchestrator Impasse, Broken-Test Amendment (Step 4.5) & Tampering Interception**:
   * On `IMPASSE_BROKEN_TEST`: if a test/eval bug is confirmed, unlock `.test_lock.json`, spawn a fresh `sdd_egm_red_implementer` (Rule 8 handover), re-run Test Rigor audit, `amend_files(<target_test_files>)`, and re-snapshot `.test_lock.json`. If unresolvable, halt immediately as `BLOCKED`.
   * On `IMPASSE_SPEC_AMBIGUITY` (from Red or Green) or `ESCALATE_SPEC_CONFLICT` (from Test Audit): follow `procedural.md` §Mid-Build Design Amendment (halt without editing `design.md` first; redirect cross-cut or `architecture_brief.md` changes upstream; after explicit engineer approval of a cut-local amendment, update `design.md`, run `sdd_egm_concordance_lint.py`, re-compile/audit/re-lock only affected tests, and resume).
   * Run `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" verify <lock_args> --expected-digest <LOCK_DIGEST> --lock-file .test_lock.json`. On exit 1 (`TEST_LOCK_RESTORED` or digest mismatch), print diagnostic (and VCS diff stat if digest differs; list affected files on `RESTORE_INCOMPLETE`) and halt Green on Iteration 1 as `BLOCKED`.
3. **Confirmation 2 & STOP**:
   * Present interactive options in chat:
     - `1. Proceed to Code Critic Swarm (Recommended)`
     - `2. Re-run Native Tests`
     - `3. Refine Production Implementation (Green Phase)`

#### Track B: Infrastructure Track (`infra`)
* Execute §Step 4 of `"<plugin_root>/skills/sdd-egm-build/references/infra.md"`.

---

### Step 5: Post-Green Code Critic Swarm & Inline Hygiene

#### Track A: Procedural Tracks (`module`, `container_service`)
1. **Critic Swarm & Track Hygiene**:
   * Execute §Step 5 of `"<plugin_root>/skills/sdd-egm-build/references/procedural.md"` to run `sdd_egm_synthesizer_code_critic` (asymmetric delta scoping on Iteration >= 2, plus Mock Trap exemption & 4-point container hygiene on `container_service`).
2. **Executive Triage Menu**:
   * If the report has zero findings, skip to Confirmation 3. Otherwise present 3 options:
     - `Option 1: Fast Path`: one table of all findings with a recommended disposition for each. 🔴 Blockers need an explicit decision; the engineer confirms or edits the rest in one reply.
     - `Option 2: Focused Walkthrough (Recommended)`: one turn per 🔴 Blocker and 🟡 Major, then one confirmation table for the 🟢 Nits.
     - `Option 3: Detailed Walkthrough`: one turn per finding, Nits included.
   * In every option, show each finding as reported (ID, severity, lens, symbol, safeguard) next to the orchestrator's recommendation and rationale. Dispositions: `ACCEPTED`, `ACCEPTED (MODIFIED)`, `REJECTED` (with rationale), or `DEFERRED` (recorded, not fixed in this cut).
   * After the last decision, print the disposition table in chat and send all accepted fixes through one Strict Fix Delegation pass (item 3).
3. **Fix Delegation (Additive Regression Tests, Fresh Green & Regression Guard)**:
   * Existing-test fixes (editing/relaxing an existing assertion): run Step 4.5 (unlock `.test_lock.json` -> `sdd_egm_red_implementer` -> Test Rigor re-audit -> path-scoped amend -> snapshot `.test_lock.json`).
   * Behavioral production fixes (new/changed logic, guards, state transitions, or parser branches): unlock `.test_lock.json` -> `sdd_egm_red_implementer` appends failing test(s) for both the failure case and a valid neighbor without editing existing tests -> verify True Red and zero edits to existing tests -> path-scoped amend -> snapshot `.test_lock.json` (no Test Rigor re-audit when strictly additive). Skip Red for mechanical fixes (docstrings, renames, formatting, non-branching prompts).
   * Production implementation: spawn a **fresh** `sdd_egm_green_implementer` via `spawn_agent` in one pass by default, or split into sequential dependency-grouped batches per `procedural.md` §Step 5.4 when it will not fit cleanly in one context window; then verify `.test_lock.json` (passing `--expected-digest <LOCK_DIGEST>`) -> full `Step 4a` `100%` pass -> `Step 4b` when enabled.
4. **Confirmation 3 & STOP**:
   * Present options: `1. Proceed to Finalization (Recommended)`, `2. Re-run Code Critic Swarm`, `3. Re-run Native Tests`, `4. Run Final Full-Cut Sweep (optional; procedural.md §Step 5.3)`.

#### Track B: Infrastructure Track (`infra`)
* Execute §Step 5 of `"<plugin_root>/skills/sdd-egm-build/references/infra.md"` (read it if not already loaded in Step 1.2).

---

### Step 6: Finalization & Interactive Staging Menu

#### Shared Finalization Sequence (Executed Upon Verification)
1. **Specification Checkbox & Status Finalization**:
   * When `eval_pending_requirements == 0` (`eval_status: LIVE_VERIFIED` or `eval_status: NOT_APPLICABLE`): mark completed deliverable rows in `design.md` Section 4 as `[x]`, set `sdd_impl_status: VERIFIED` in `design.md` frontmatter, and if `{openspec_root}/architecture_brief.md` exists, mark the cut's `* **Status:**` entry in Section 5 as `Completed`.
   * When `eval_pending_requirements > 0` (`eval_status: EVAL_SKIPPED`): mark verified `unit`, `linter`, and `probe` deliverable rows in `design.md` Section 4 as `[x]`, leave `eval`-tier rows unchecked `[ ]` in `design.md` Section 4, set `design.md` frontmatter `sdd_impl_status: EVAL_PENDING`, and output the copy-pasteable live evaluation command in chat.
2. Retain `{openspec_root}/specs/<subsystem_id>/code_critic_report.md` on disk as an immutable milestone artifact (do NOT delete).
3. **Conditional `.test_lock.json` Retention & Unlock**:
   * When `eval_pending_requirements == 0`: unlock and remove `.test_lock.json` via `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" unlock --lock-file .test_lock.json` (on Procedural tracks).
   * When `eval_pending_requirements > 0` (`sdd_impl_status: EVAL_PENDING`): retain `.test_lock.json` on disk without unlocking or removing it so the Step 1 `EVAL_PENDING` Resume / Promotion Fast-Path can verify `TEST_LOCK_VERIFIED`.
4. Unlink and delete all Tier 1 Disposable Implementation Probes (`scratch/` or `.tmp_probes/`) and any remaining Tier 2 Transient Structural Scaffolding.

#### Track A: Code Module (`module`)
* Execute the Shared Finalization Sequence.

#### Track B: Container Service (`container_service`)
* Execute the Shared Finalization Sequence.
* Render Plane 2 operational runbooks (local build, container run, health probes) prominently inside a dedicated markdown code block in chat.

#### Track C: Cloud Infrastructure (`infra`)
* Render complete copy-pasteable terminal runbook in chat, then halt and present the 3-option Interactive Staging Menu:
   - **Option 1: Staging Verified**: Developer confirms manual terminal commands succeeded. Execute the Shared Finalization Sequence with `operational_status: STAGING_VERIFIED`.
   - **Option 2: Terminal Remediation**: Developer encountered errors during manual execution. Prompt for terminal error diagnostics, record `operational_status: REMEDIATION_PENDING`, invoke `sdd_egm_green_implementer` (overriding `PRESERVED_EXISTING` bypass guard), and loop back to Step 4 static validation (strictly withholding `sdd_impl_status` promotion in `design.md`).
   - **Option 3: Defer to CI/CD**: Developer defers live cloud operations to CI/CD. Execute the Shared Finalization Sequence with `operational_status: DEFERRED_TO_CI_CD`.
