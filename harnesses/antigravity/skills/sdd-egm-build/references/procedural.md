<!--
 Copyright 2026 Google LLC

 Licensed under the Apache License, Version 2.0 (the "License");
 you may not use this file except in compliance with the License.
 You may obtain a copy of the License at

     https://www.apache.org/licenses/LICENSE-2.0

 Unless required by applicable law or agreed to in writing, software
 distributed under the License is distributed on an "AS IS" BASIS,
 WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 See the License for the specific language governing permissions and
 limitations under the License.
-->

# `/sdd-egm-build` Reference: Procedural Code (`module` & `container_service`)

This guide drives both code-delivering archetypes (`module` and `container_service`). Rules labeled **`[container_service only]`** apply solely when `sdd_cut_archetype: container_service` (or when `design.md` declares a container recipe such as `Dockerfile` / `Containerfile`).

## Step 2: Red Phase (Test Compilation & Baseline Verification)
1. **Unlock Stale Test Lock & Dispatch Red Implementer Subagent (New-File-First Brownfield Scoping)**:
   * Ensure `.test_lock.json` is unlocked before Red compilation: `python3 "<plugin_root>/scripts/sdd_egm_test_lock.py" unlock --lock-file .test_lock.json`.
   * In brownfield repositories with pre-existing passing baseline test files, designate **new cut- or feature-scoped test file paths** (e.g., `test_<module>_<feature>.py` in pytest/unittest, `<module>_<feature>_test.go`, `<module>.<feature>.test.ts`, Rust `#[cfg(test)] mod <feature>_tests`) for net-new cut tests so untouched baseline files remain byte-identical; permit edits to an existing baseline test file only for surgical contract migrations and permit surgical helper extraction to `helpers.py` / `conftest.py` or shared eval validator scripts.
   * **Follow-Up Amendments for Human-Readable Output**: When amending `design.md` or tests for human-readable CLI, Chat, or log summaries, keep the design and tests proportional to the behavior change—pin only observable behavioral invariants (item/line caps, counts, deduplication, required/forbidden domain tokens, and side effects), never exact English phrasing, singular/plural grammar, or month-name regex templates; reuse or extract shared CLI stubs/fixtures into a helper module instead of duplicating harnesses; conform to the repository's native style and lint tools; and never bypass delta-scoped Step 3 Test Audit before locking tests and entering Green.
   * **Repository Rules Files**: Look for the repository's own rules files for coding agents (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`) at the repository root and in each folder between the root and the cut's code, and bind the paths found to `<repo_rules_files>`. When there are any, put the line `RepoRulesFiles: <repo_rules_files> (this repository's own rules for code and tests: read them first and follow them)` in every prompt and repair message for `sdd_egm_red_implementer` and `sdd_egm_green_implementer`, and the key `RepoRulesFiles` in every `sdd_egm_synthesizer_test_audit` and `sdd_egm_synthesizer_code_critic` payload, from here through Step 6. When there are none, leave both out. Then read `<plugin_root>/skills/sdd-egm-build/references/default-repo-rules.md` (SDD-EGM's default rules for names, doc comments, tests, and layout) and bind its text, from the heading `# Readable code and tests` to the end, to `<default_rules>`. End the first prompt to every `sdd_egm_red_implementer` and `sdd_egm_green_implementer` you spawn with the line `DefaultRules (SDD-EGM's default rules; the repository's own rules files win where they differ):` followed by `<default_rules>` in full and unchanged, and put the same text under the key `DefaultRules` in every `sdd_egm_synthesizer_test_audit` and `sdd_egm_synthesizer_code_critic` payload, from here through Step 6.
   * Spawn `sdd_egm_red_implementer` once via `invoke_subagent` (with `TypeName`, `Role`, `Model` per `SKILL.md` Rule 8, and `Prompt`) passing target `design.md`, active contracts/invariants/Section 4 deliverables, and where the project keeps its tests (`<lock_args>`), and record `red_worker_id` (`ConversationId`) for single-spawn reuse across subsequent test repair turns via `send_message(Recipient=red_worker_id, Message=...)`. *(Pre-flight hygiene: `sdd_egm_*` workers and synthesizers are pre-registered hidden plugin subagents—invoke them directly via `invoke_subagent` without reading `agents/*.md`, `scripts/sdd_egm_test_lock.py`, or closed review artifacts such as `goldfish_review_report.md`, and never re-declare them via `define_subagent`.)*
   * **Files Come From the Workers, Not the Design**: `design.md` lists deliverables, not files. Take `<target_test_files>` (tests, eval suites, test data) from the file list under Red's `What changed`. Any stub files Red lists there start `<target_production_files>`; every production file a Green worker later lists there joins it.
2. **Physical Test Execution & True Red Proof**:
   * **Unit Tests**: Physically execute the newly compiled unit test suite directly via the project test runner:
     `pytest <test_file> -v` (or `npm test`, `cargo test`, `go test ./...`).
     Confirm True Red failure (`exit code != 0` on the net-new/delta requirement assertions; pre-existing baseline or preservation tests in a modified test file may pass). If `0 failed` (`exit code 0`) is returned or a net-new capability test passes before production code exists, reject as a `False Positive Red State` and delegate back to `sdd_egm_red_implementer` via `send_message(Recipient=red_worker_id, Message=...)`.
   * **Behavioral Evaluations (`eval` tier in Section 4.2) — When Live Evaluations Are Enabled**:
     Execute each unique `eval` suite declared in `design.md` Section 4.2 (`Test File / Probe`) directly via `<eval_runner_cmd>` against the pre-Green codebase to confirm True Red (`exit code != 0`):
     - Reject exit code `0` before Green implementation as a `False Positive Red State` and delegate back to `sdd_egm_red_implementer` via `send_message(Recipient=red_worker_id, Message=...)`.
     - Delegate harness `SyntaxError` or `ImportError` crashes back to `sdd_egm_red_implementer` via `send_message` so harness defects are fixed before `.test_lock.json` is snapshotted in Step 3.
     - Reject `0 passed` / `SKIPPED` runs (zero live scenarios executed) as environment faults rather than accepting them as True Red.
   * **Behavioral Evaluations (`eval` tier in Section 4.2) — When `EVAL_PENDING` Is Selected**:
     Verify `tests/eval/` syntax and test collection (`py_compile` / `--collect-only` or `--dry-run`) without live API calls before committing the Red baseline.
3. **Red Baseline VCS Commit (Optional by VCS)**:
   * Upon True Red verification, run `commit_files(<target_test_files>, "test: red-phase test baseline for <subsystem_id>")` (`SKILL.md` Step 1.1).
4. **Red Phase Diagnostic Report**:
   * Render Red Phase Execution Summary in chat detailing total tests, failing tests, and failure messages.

## Step 3: Pre-Green Test Rigor Audit & Remediation (Delta-Only Scoping)
1. **Dispatch Test Audit Swarm Synthesizer**:
   * Scope `TargetTestFiles` strictly to `<target_test_files>` from Step 2 (the cut's net-new/modified test delta files plus any declared eval harnesses on disk)—**omit untouched pre-existing brownfield baseline test files** so auditors never cold-audit untouched legacy suites.
   * **`Iteration == 1` Non-Pruning Rule**: Because Step 2.3 may have committed the Red baseline (leaving a clean VCS working tree), on `Iteration == 1` the Test Audit swarm MUST NEVER carryover-prune or return `FAST_PASS` on an empty working-tree diff—pass `<target_test_files>` directly in `TargetTestFiles` and mark net-new/modified cut files in `FileStatus` as `"new"` or `"modified"`.
   * Derive `FileStatus` (`new` / `modified` / `unchanged`), `CutFileOrigin` (`new_in_cut` for files created during this cut, `brownfield` for files that already existed before this cut), and `TestDiff` (exact unified diff of `modified` files written to a scratch file outside the repository, e.g. `<scratch>/test_repair.diff`, when available) from VCS status/diff, and include `TestRunnerConfig` (`pyproject.toml` / `pytest.ini` / `BUILD`) when present. Maintain a scratch JSON list `<scratch>/clean_audited_tests.json` (starting as `[]`) of cut test files that have completed a clean, un-compacted full audit.
   * **Deterministic Test Read Plan & Diff Index**: Never judge in prose whether a rewrite is "heavy." Compute per-file `ReadMode`, `AttachDiff`, and `ShardPlan` (and on `Iteration >= 2`, `TestDiffIndex`) with `scripts/sdd_egm_test_diff_index.py`:
     - On `Iteration == 1`: `python3 "<plugin_root>/scripts/sdd_egm_test_diff_index.py" --repo-root "<repo_root>" --target-file <rel> [...] --iteration 1 --design-file "{openspec_root}/specs/<subsystem_id>/design.md" --out-plan "<scratch>/test_read_plan.json"`.
     - On `Iteration >= 2`: populate `ModifiedTestFiles` with only the files edited during remediation, mark untouched cut test/eval files `"unchanged"` in `FileStatus`, and run `python3 "<plugin_root>/scripts/sdd_egm_test_diff_index.py" --repo-root "<repo_root>" --test-file <all_cut_test_and_helper_rel> [...] --prod-file <prod_rel> [...] --target-file <modified_test_rel> [...] [--new-file <new_rel> ...] --diff-file "<scratch>/test_repair.diff" --iteration <N> --require-clean-audit --clean-audited-file "<scratch>/clean_audited_tests.json" --design-file "{openspec_root}/specs/<subsystem_id>/design.md" [--amended-requirement <id> ...] --out-index "<scratch>/test_diff_index.md" --out-plan "<scratch>/test_read_plan.json"` (use `--diff-map <rel>=<diff_path>` for per-file diffs; omit `--diff-file` and `--out-index` if no exact unified diff exists so modified files automatically escalate to `full`). Also pass `ActiveRequirements` and `PriorAuditContext` (inline when compact, or as the path to a scratch file outside the repository) listing each prior test-audit finding (ID, severity, location, concise issue/requested fix) and its disposition (`ACCEPTED`, `ACCEPTED (MODIFIED)`, `REJECTED`, or `DEFERRED`, including deferred/undispatched Nits, with rationale)—never include Red's self-justifications or claims of compliance.
     - Copy `read_mode` → `ReadMode`, `attach_diff` → `AttachDiff`, and (only when `sharded` is `true`) `shard_plan` → `ShardPlan` from `<scratch>/test_read_plan.json` into the payload.
   * Dispatch `sdd_egm_synthesizer_test_audit` via `invoke_subagent` (with `TypeName`, `Role`, `Model` per `SKILL.md` Rule 8, and `Prompt`) passing the JSON wire payload in the invocation prompt:
     ```json
     {
       "SubsystemId": "<subsystem_id>",
       "Iteration": 1,
       "DesignFile": "{openspec_root}/specs/<subsystem_id>/design.md",
       "TargetProductionFiles": ["<target_production_files>"],
       "TargetTestFiles": ["<cut_test_and_eval_files>"],
       "ModifiedTestFiles": ["<files_edited_in_active_iteration>"],
       "FileStatus": {"<file>": "new | modified | unchanged"},
       "CutFileOrigin": {"<file>": "new_in_cut | brownfield"},
       "ReadMode": {"<file>": "full | delta"},
       "AttachDiff": {"<file>": true},
       "ShardPlan": [{"id": "shard-1", "files": ["<file>"]}],
       "TestDiff": "<exact_unified_diff_or_scratch_path_for_modified_files>",
       "TestDiffIndex": "<scratch_test_diff_index_path_when_iter_ge_2>",
       "PriorAuditContext": "<prior_findings_and_dispositions_or_scratch_path_when_iter_ge_2>",
       "ActiveRequirements": ["<goal_or_invariant_ids_when_iter_ge_2>"],
       "AmendedRequirements": ["<goal_or_invariant_ids_if_design_amended>"],
       "TestRunnerConfig": "<optional_runner_config_path>",
       "RepoRulesFiles": ["<repo_rules_files>"],
       "DefaultRules": "<default_rules>"
     }
     ```
     *(Omit optional delta keys such as `ModifiedTestFiles`, `TestDiff`, `TestDiffIndex`, `PriorAuditContext`, `ActiveRequirements`, `AmendedRequirements`, `ShardPlan` [when `sharded` is `false`], or `TestRunnerConfig` when not applicable, and `RepoRulesFiles` when the repository has no rules files.)*
   * Read the synthesizer's JSON completion envelope: `Status` (`APPROVED` | `CHANGES_REQUESTED` | `ESCALATE_SPEC_CONFLICT`), `ReportPath`, `BlockerCount`, `MajorCount`, `CompactedAgents`, `UnknownCompactionAgents`, and `CleanFullAuditedFiles` (plus optional `ConflictSummary`). Update `<scratch>/clean_audited_tests.json`: remove any file covered by a task in `CompactedAgents` or `UnknownCompactionAgents` (or a dropped auditor), then add every file in `CleanFullAuditedFiles`.
2. **Test Remediation, True-Red Re-Check & Diff-Scoped Re-Audit (Step 3.5)**:
   * **Spec-Conflict Escalation**: If `Status == "ESCALATE_SPEC_CONFLICT"` (or `sdd_egm_red_implementer` reports `Outcome: IMPASSE_SPEC_AMBIGUITY`), halt Step 3 immediately and follow **§Mid-Build Design Amendment** below instead of looping.
   * If `Status == "CHANGES_REQUESTED"`, reuse `sdd_egm_red_implementer` by sending the blocking (`🔴 Blocker`) and actionable (`🟡 Major`) findings via `send_message(Recipient=red_worker_id, Message=...)`. Do **NOT** dispatch `🟢 Nit` findings on untouched sibling test files—leave untouched sibling files byte-identical to prevent Nit churn.
   * After Red finishes remediation, **re-verify True Red execution** on the modified tests (and green on preserved baseline tests) before running `amend_files(<modified_test_files>)` (Step 1.1) to update only test files in the Red baseline commit.
   * Re-run `sdd_egm_synthesizer_test_audit` with incremented `Iteration`, `ModifiedTestFiles` scoped strictly to the files edited during remediation, `FileStatus` marking untouched cut unit/eval files `"unchanged"` (so unchanged tiers like `eval_rigor` are pruned cleanly), updated `TestDiff`, regenerated `TestDiffIndex` and `test_read_plan.json` (`ReadMode`, `AttachDiff`, `ShardPlan` when `sharded`), `CutFileOrigin`, and updated `PriorAuditContext` until `Status == "APPROVED"`.
   * Then return to `SKILL.md` Step 3 Track A to present Confirmation 1 and snapshot `.test_lock.json`.

## Step 4: Green Phase (Production Code Implementation & Verification)
1. **Dispatch Green Implementer (Step 4 Inner-Loop Reuse)**:
   * Spawn `sdd_egm_green_implementer` via `invoke_subagent` (with `TypeName`, `Role`, `Model` per `SKILL.md` Rule 8, and `Prompt`) passing `design.md`, the read-only test paths, and the stub files Red staged (a starting point, not a limit: Green lays out the production code itself and lists every file it creates or changes under `What changed`), and store `green_worker_id` (`ConversationId`) for inner-loop reuse via `send_message` within Step 4 (`Step 4a` / `Step 4b`; Step 5 repair rounds spawn a fresh `sdd_egm_green_implementer`).
   * Put the `RepoRulesFiles` line (Step 2.1) in this prompt and in every later Green prompt, Step 5 repair rounds included. End this prompt, and the first prompt to every fresh `sdd_egm_green_implementer` spawned in Step 5, with the `DefaultRules` block (Step 2.1).
2. **Orchestrator Impasse, Broken-Test Amendment (Step 4.5) & Tampering Interception**:
   * Follow `SKILL.md` Step 4 Track A.2 on every iteration (`IMPASSE_BROKEN_TEST`, `IMPASSE_SPEC_AMBIGUITY` via **§Mid-Build Design Amendment** below, and `sdd_egm_test_lock.py verify`).
3. **Step 4a (Fast Offline Inner Loop: Native Unit Tests & Static Linters)**:
   * Iterate offline unit tests and static linters until `100%` pass while verifying `.test_lock.json` on each iteration:
   * Run native unit tests directly:
     `pytest -q --tb=short` (or `npm test`, `cargo test`, `go test ./...`) with `CI=true` (max 10 iterations).
   * **Step 4a Post-Green Pre-Critic Static Linters**:
     Requirements verified at `linter` tier in Section 4.2 and general code hygiene are checked through the project's static linters. Discover project-configured static linters via config-presence checks:
     * Python: Detects `pyproject.toml` with `[tool.ruff]` or `ruff.toml` -> `ruff check <files>`. Detects `pyproject.toml` with `[tool.mypy]` or `mypy.ini` -> `mypy <files>`.
     * Rust: Detects `Cargo.toml` -> `cargo clippy`.
     * Node: Detects `eslint.config.*` or `.eslintrc*` -> `eslint <files>`.
     Scope target files to `changed_files()` (`SKILL.md` Step 1.1), filtered by `Path.is_file()` and tool language extensions (`.py`, `.rs`, `.ts`, `.js`).
     Execute discovered linters directly (`<linter> [files...]`).
     For crate-scoped tools (`cargo clippy`), execute without file arguments once target filtering confirms at least one `.rs` file was modified.
     If a discovered toolchain is not installed (spawn exits 127), emit `[LINTER_SKIPPED: <tool> not installed]` and proceed with exit code 0.
     If no matching files exist for a tool, emit `[LINTER_SKIPPED: no matching files]` and proceed with exit code 0.
     If an installed tool emits lint/type violations (non-zero exit code), return control to `sdd_egm_green_implementer` via `send_message(Recipient=green_worker_id, Message=...)`.
     If `design.md` Section 4 declares additional read-only static validator or compiler commands under `linter` tier, execute those declared commands directly in Step 4a and route any non-zero failure to `sdd_egm_green_implementer` via `send_message(Recipient=green_worker_id, Message=...)`.
   * **`[container_service only]` Container Recipe Check**: When `design.md` Section 4 lists a `Dockerfile` or `Containerfile` deliverable, after unit tests pass `100%`, execute `hadolint <target_recipe_path>` directly asserting exit code 0 and container directive containment (non-root `USER`, port, `ENTRYPOINT`), and report the results in chat.
4. **Step 4b (True Green Live Eval Verification — When Live Evaluations Are Enabled)**:
   * Once `Step 4a` offline unit tests and static linters pass `100%`, execute each unique `eval`-tier suite declared in `design.md` Section 4.2 (`Test File / Probe`) directly via `<eval_runner_cmd>` asserting True Green (`exit code == 0`):
     - **Step 4b Failure & Regression-Guarded Repair Loop**: On any `Step 4b` scenario failure, output the failing scenario ID, assertion traceback or judge rubric output, and command in chat; delegate production prompt or code repair to `sdd_egm_green_implementer` via `send_message(Recipient=green_worker_id, Message=...)`; and re-verify `.test_lock.json`, `Step 4a` offline unit tests, and `Step 4a` static linters (`100%` pass) before re-running live evaluations.
     - **Infrastructure & Zero-Skip Fault Handling**: Treat `0 passed` / `SKIPPED` runs and transient API/auth faults (`401/403`, `429`, `5xx`, timeouts) as infrastructure/environment faults rather than True Green or delegated prompt repairs.
     - **Eval Harness Bug (`Step 4.5`)**: Route genuine eval harness bugs (`IMPASSE_BROKEN_TEST`) through Step 4.5 above.
     - Upon `Step 4b` `exit code == 0`, record `eval_status: LIVE_VERIFIED` (`eval_pending_requirements: 0`). When `EVAL_PENDING` was selected by the engineer in Step 1, record `eval_status: EVAL_SKIPPED` (`eval_pending_requirements: <count>`). When zero `eval`-tier deliverables exist in `design.md` Section 4, record `eval_status: NOT_APPLICABLE`.
   * Then return to `SKILL.md` Step 4 Track A.3 to present Confirmation 2.

## Step 5: Post-Green Code Critic Swarm
1. **Dispatch Synthesizer Critic Swarm & Asymmetric Repair Scoping**:
   * **Anti-Contamination Rule**: Never forward Green's self-justifications, claims of compliance, or implementation narratives into Step 5 Code Critic prompts—pass only objective artifacts (diff, file paths, `design.md`, and prior report findings).
   * Maintain a scratch JSON list `<scratch>/clean_audited_code.json` (starting as `[]`) of cut production files that have completed a clean, un-compacted full audit, and record `CutFileOrigin` (`new_in_cut` for files created during this cut, `brownfield` for files that existed before this cut). Never judge in prose whether a rewrite is "heavy" or gate delta reads on finding count—always compute `ReadMode`, `AttachDiff`, and `ShardPlan` in Python via `scripts/sdd_egm_diff_index.py --out-plan`.
   * On Iteration 1: Run `python3 "<plugin_root>/scripts/sdd_egm_diff_index.py" --repo-root "<repo_root>" --target-file <rel> [...] --iteration 1 --design-file "{openspec_root}/specs/<subsystem_id>/design.md" --out-plan "<scratch>/code_read_plan.json"` so large cuts split into cohesive context-fit shards up front and every file can earn its clean full-audit mark once. Dispatch `sdd_egm_synthesizer_code_critic` via `invoke_subagent` (with `TypeName`, `Role`, `Model` per `SKILL.md` Rule 8, and `Prompt`) passing `SubsystemId: <subsystem_id>`, `DesignFile: {openspec_root}/specs/<subsystem_id>/design.md`, `TargetArtifact: {openspec_root}/specs/<subsystem_id>/code_critic_report.md`, `TargetProductionFiles` (`<target_production_files>`: every production file the build created or changed, including modules Green added), `CutFileOrigin`, `ReadMode` (from `code_read_plan.json`), `ShardPlan` (only when `sharded` is `true`), full `TargetTestFiles`, `ModifiedTestFiles: []`, `RepoRulesFiles` (Step 2.1, when found), `DefaultRules` (Step 2.1), and `Iteration: 1` (never include closed SDD artifacts such as `goldfish_review_report.md`, `test_audit_report.md`, `code_critic_report.md`, `architecture_brief.md`, or `architecture_triage_log.md` in `ContextDocuments`). **`[container_service only]`**: Include the Mock Trap operational exemption for external cloud APIs in the invocation prompt.
   * On Iteration >= 2 (Repair Iteration), dispatch a fresh `sdd_egm_synthesizer_code_critic` with the same `SubsystemId`, `DesignFile`, `TargetArtifact`, `RepoRulesFiles`, and `DefaultRules` (**`[container_service only]`**: keep the Mock Trap operational exemption), and:
     - Compute repair delta from the files modified during the repair turn (or via VCS diff against the Red baseline commit in `git`, `hg`, or `jj`).
     - Scope `TargetProductionFiles` to production files modified in the repair delta, and set `FileStatus` (`new` / `modified` / `unchanged`) and `CutFileOrigin` (`new_in_cut` / `brownfield`) for each target file.
     - Populate `ModifiedTestFiles` with test files modified during the repair delta (and pass `TestDiff` when non-empty).
     - Preserve full `TargetTestFiles` context to maintain broader regression assertions.
     - **Exact Diff, Cross-Reference Index & Deterministic Read Plan**: Write the exact unified diff of the modified production files for this repair turn to a scratch file outside the repository (e.g., `<scratch>/repair.diff` via `git diff`, `hg diff --git`, or `jj diff --git`, or per-file unified diffs against the pre-repair snapshot so diffs with `attach_diff: false` can be skipped individually) and generate the deterministic cross-reference index and read plan:
       `python3 "<plugin_root>/scripts/sdd_egm_diff_index.py" --repo-root "<repo_root>" --prod-file <rel> [...] --test-file <rel> [...] --target-file <modified_prod_rel> [...] [--new-file <new_rel> ...] --diff-file "<scratch>/repair.diff" --iteration <N> --require-clean-audit --clean-audited-file "<scratch>/clean_audited_code.json" --design-file "{openspec_root}/specs/<subsystem_id>/design.md" [--amended-requirement <id> ...] --out-index "<scratch>/diff_index.md" --out-symbols "<scratch>/symbol_directory.md" --out-plan "<scratch>/code_read_plan.json"`
       Pass `--repo-root` matching the root of the diff's relative paths (or pass `--diff-map <rel>=<diff_path>` per modified file), and pass `--prod-file` for **all** production files in `<target_production_files>` (both modified and unchanged, plus immediate sibling production files in the same package/module when known) so unchanged callers and duplicate helpers are indexed. Include `ProductionDiff` (the diff file path(s) or exact unified diff text), `DiffCrossRef: "<scratch>/diff_index.md"`, `SymbolDirectory: "<scratch>/symbol_directory.md"`, `ReadMode` (`read_mode`), `AttachDiff` (`attach_diff`), `ShardPlan` (`shard_plan`, only when `sharded` is `true`), and (when `design.md` was amended since the prior round) `DesignAmended: true` and `AmendedRequirements` in the dispatch payload. (If a unified diff is unavailable, omit `--diff-file`, `DiffCrossRef`, and `SymbolDirectory`, and still run `--out-plan` so critics escalate to `full` reads and shard if needed.)
   * `sdd_egm_synthesizer_code_critic` coordinates the 7-lens code critic swarm via batch wave dispatch and emits `code_critic_report.md`. After each round, update `<scratch>/clean_audited_code.json`: remove any file covered by a task in `CompactedAgents`, `UnknownCompactionAgents`, or `dropped_agents`, then add every file in `CleanFullAuditedFiles`.
2. **`[container_service only]` Inline 4-Point Container Recipe Hygiene Audit**:
   * When `sdd_cut_archetype: container_service` (or a container recipe is modified/created), perform an inline 4-point container recipe hygiene audit:
     - Point 1: Non-root `USER` directive.
     - Point 2: Immutable base image version tag (rejecting mutable `:latest`).
     - Point 3: Zero plaintext secrets in `ARG` or `ENV`.
     - Point 4: Declared `EXPOSE` port and functional `ENTRYPOINT` or `CMD`.
   * Report container recipe hygiene results in chat.
3. **Executive Triage & Confirmation 3**:
   * Return to `SKILL.md` Step 5 Track A & B for the Executive Triage Menu, Strict Fix Delegation, and Confirmation 3. Mention any cut production files still missing from `<scratch>/clean_audited_code.json` (or any `CompactedAgents` / `UnknownCompactionAgents` from the latest round) when presenting Confirmation 3.
   * **Optional Final Full-Cut Sweep (Confirmation 3, option 4)**: When the engineer chooses `4. Run Final Full-Cut Sweep`, run `scripts/sdd_egm_diff_index.py --repo-root "<repo_root>" --target-file <all_cut_prod_rel> [...] --iteration <N+1> --force-full --design-file "{openspec_root}/specs/<subsystem_id>/design.md" --out-plan "<scratch>/code_sweep_plan.json"`, then dispatch a fresh `sdd_egm_synthesizer_code_critic` over all `<target_production_files>` with `ReadMode` (all `"full"`), `ShardPlan` (when `sharded` is `true`), `CutFileOrigin`, and `Iteration: <N+1>` (omitting `ProductionDiff` so critics do not re-read giant diffs alongside full files), update `<scratch>/clean_audited_code.json`, and return to the Executive Triage Menu / Confirmation 3.
4. **Green Repair Batching (Step 5 Fix Delegation)**:
   * **Single pass by default (no fixed fix-count cap)**: Send all accepted production fixes to one **fresh** `sdd_egm_green_implementer` when they touch a cohesive set of files and fit comfortably in one context window without triggering compaction.
   * **When to split**: Split into sequential batches (one **fresh** `sdd_egm_green_implementer` per batch) only when the accepted fixes span too much code or context to finish cleanly in one pass without compaction, or when they mix independent subsystems.
   * **How to group**: Group each batch by shared behavior, imports and dependencies, and shared callers so coupled helpers and their callers change together. Never split into one batch per file or one fix per file.
   * **Carry context forward & check locks**: After each batch, verify `.test_lock.json` (passing `--expected-digest <LOCK_DIGEST>`). When another batch follows, write the cumulative unified diff of all earlier batches in the current repair round to a scratch file outside the repository (e.g., `prior_batches.diff`) and pass its path in the next batch's prompt so later workers reuse new helpers and do not undo earlier fixes.
   * **Full verification after the final batch**: Run the **full** `Step 4a` native test suite (not only a fast subset) and static linters after the final batch, followed by `Step 4b` when enabled, before returning to Confirmation 3 or re-running the Code Critic Swarm.

## Mid-Build Design Amendment (On `IMPASSE_SPEC_AMBIGUITY` or `ESCALATE_SPEC_CONFLICT`)

When `sdd_egm_red_implementer` or `sdd_egm_green_implementer` returns `Outcome: IMPASSE_SPEC_AMBIGUITY`, or `sdd_egm_synthesizer_test_audit` returns `Status: ESCALATE_SPEC_CONFLICT`:
1. **Halt & Present Options (Never Silently Edit `design.md`)**: Stop the active Red/Audit/Green loop immediately without modifying `design.md` or tests. Present the exact contradiction or ambiguity (citing the conflicting `design.md` sections or external constraint), 2–3 concrete resolution options, and the exact proposed `design.md` edit, and wait for explicit engineer approval (via `ask_question` when available, else numbered options in chat).
2. **Cross-Cut / Brief-Level Escalation Boundary**: If resolving the conflict requires changing cross-cut invariants, cut boundaries, shared schemas/ownership, or anything in `architecture_brief.md`, do **NOT** amend `design.md` or `architecture_brief.md` mid-build—halt cleanly (preserving `sdd_impl_status: NOT_STARTED` and any existing `.test_lock.json`) and direct the engineer to amend upstream via `/sdd-egm-architect-review` (for brief-level changes) or `/sdd-egm-review <subsystem_id>` (for design-level re-review) without reading or invoking those skills.
3. **Cut-Local Amendment Execution (Only After Explicit Engineer Approval)**:
   * Apply only the approved cut-local edit to `design.md` (preserving `sdd_impl_status: NOT_STARTED` and unchecked `[ ]` deliverable rows).
   * Run `python3 "<plugin_root>/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/specs/<subsystem_id>/design.md" --structure` and resolve any concordance error before continuing.
   * If `.test_lock.json` is sealed, unlock it (`sdd_egm_test_lock.py unlock`), delegate updates strictly for the affected test(s) to `sdd_egm_red_implementer`, verify True Red on the updated test(s), run a delta-scoped `sdd_egm_synthesizer_test_audit` on the modified test file(s) passing `--amended-requirement <id>` (and `DesignAmended: true`, `AmendedRequirements: [...]`, so untouched sibling test methods/files covering the amended requirement(s) are also checked) until `APPROVED`, run `amend_files(<modified_test_files>)`, and re-snapshot `.test_lock.json` (recording the new `LOCK_DIGEST`) before resuming Step 4 Green. Also pass `--amended-requirement <id>` / `AmendedRequirements` on the next Step 5 Code Critic re-audit. *(If the ambiguity occurred in Step 2/3 before locking, re-run Step 2.2 True Red and Step 3 delta Test Audit with `AmendedRequirements` before Confirmation 1.)*
