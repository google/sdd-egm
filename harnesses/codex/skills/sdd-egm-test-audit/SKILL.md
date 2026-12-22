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
name: sdd-egm-test-audit
disable-model-invocation: true
description: >-
  Audits unit tests and AI evaluations in files, packages, directories,
  repositories, or uncommitted diffs by dispatching the Test Rigor Goldfish
  swarm. Use whenever the user asks to audit (or run a test, eval, or
  test-quality audit on) the tests of a file, folder, package, codebase, or
  diff instead of auditing tests ad-hoc in the main thread. Don't use for
  auditing production code or prompt and plugin definitions
  ($sdd-egm-code-audit), reviewing architecture_brief.md
  ($sdd-egm-architect-review), reviewing design.md ($sdd-egm-review), or
  inside an active $sdd-egm-build run.
---

# $sdd-egm-test-audit: Standalone Test & Eval Audit Engine

**Codex invocation & subagent dispatch**: Invoke this skill via `$sdd-egm-test-audit` (or run `/skills` to pick it from the skills menu). Resolve `<plugin_root>` as the absolute directory 3 levels above this `SKILL.md` (`<plugin_root>/skills/sdd-egm-test-audit/SKILL.md`). Launch each subagent this skill names via `spawn_agent` as a general-purpose subagent with fresh-context isolation: inspect the active `spawn_agent` schema and pass `fork_context: false` when `fork_context` is present or `fork_turns: "none"` when `fork_turns` is present (never inherit parent conversation turns), and when `task_name` is present pass a unique lowercase `task_name` on every spawn (for example `<agent_name>_1`, `<agent_name>_2`—never reuse a `task_name` in the same session). Begin every subagent prompt with: `"Read and follow your role persona in <plugin_root>/agents/<agent_name>.md (for example <plugin_root>/agents/sdd_egm_synthesizer_test_audit.md; PluginRoot: <plugin_root>) before inspecting any target files."` Call `wait_agent` matching its active schema (`targets` in V1, or `{timeout_ms}` only in V2 where final replies arrive via `<inter_agent_message>`), read the subagent\'s final reply, and close it via `close_agent` when exposed.

**Usage:**

* Structured CLI: `$sdd-egm-test-audit [target_path] [--diff] [--focus "<question>"]`
*   Conversational Intent: `$sdd-egm-test-audit "<natural_language_query>"` (e.g.
    `"audit the tests in src/auth"`, `"audit tests/test_hook.py"`,
    `"check diff tests"`,
    `"audit tests/api and verify whether the retry tests would catch a broken backoff"`)

---

## Overview

The `$sdd-egm-test-audit` skill runs the Test Rigor Swarm as a first-class,
standalone inspection tool. It enables developers to audit the unit tests and
AI evaluations of individual files, directories, packages, whole codebases, or
uncommitted changes (git, Mercurial, or Jujutsu) outside of full Spec-Driven
Development runs. Production code and prompt or plugin definitions are audited
by `$sdd-egm-code-audit` instead.

It performs dynamic natural language scope extraction, verifies filesystem jail
boundaries, discovers and partitions candidate files while pruning caches and
reports, runs the Test Rigor audit, saves the full
audit report to `.sdd_egm_audit/` in the repository, and presents a concise
executive briefing in chat. Maintain a clinical, matter-of-fact engineering tone
with no flattery or polite apologies.

---

## 1. Natural Language & Parameter Scope Extraction

The orchestrator dynamically parses CLI flags and natural language queries to resolve audit parameters:

1. **Parameter Resolution**:
   * `target_path`: Resolves to explicit directory or file path; defaults to workspace repository root (`.`) when omitted.
   * `mode`: Evaluates to `pending_changes` when `--diff` is passed or when phrases indicating uncommitted changes (such as `"diff"`, `"staged"`, `"uncommitted"`, `"working tree"`) are present; otherwise defaults to `whole_codebase`.
   * `audit_focus`: Optional string passed via `--focus "<question>"` or extracted from `<natural_language_query>` when the user states a specific engineering question, hypothesis, risk area, or contract claim to verify beyond target path and mode (e.g. `"verify whether retry backoff and timeout handling match the API spec"`). Omit when the query only specifies path or diff mode (e.g. `"audit the tests in src/auth"`, `"check diff tests"`).
   * **Out of scope**: defects in production code and in prompt or plugin definitions. If the query asks for it, say that `$sdd-egm-code-audit` covers it (same arguments), and continue with this audit only when the query also asks about tests or evals.

2. **Workspace Boundary Check**:
   * Verify that the canonicalized `target_path` resides within the workspace root, resolving intermediate symlinks on both `target_path` and `workspace_root` to physical paths (`Path.resolve()`).
   * If `target_path` escapes the repository root, immediately halt execution with an `OUT_OF_BOUNDS_TARGET` exception prior to file scanning or critic dispatch.

3. **Output Location**:
   * The audit writes only its own reports, all inside `.sdd_egm_audit/` at the repository root, and edits no other file in the target repository. The synthesizer saves its report at the `TargetArtifact` path it is given and returns that path as `ReportPath`; link it with an `/abs/path` Markdown link in the dashboard.

---

## 2. File Discovery & Dependency Pruning

Discovery is project-agnostic: it follows the target repository's own ignore rules and conventions, never SDD-EGM's layout.

### Mode A: Whole Codebase Mode

* **Listing**: Detect VCS by checking `.jj` before `.git` (so colocated Jujutsu repos use `jj`), then `.hg`: in Jujutsu, list `jj file list <target_path>`; in git, list `git ls-files --cached --others --exclude-standard -- <target_path>`; in Mercurial, list `hg files <target_path>` plus `hg status --unknown --no-status <target_path>`. Either way the project's ignore rules remove generated and build output; then drop paths missing on disk. Outside version control, walk `target_path`, skipping hidden directories and dependency, build, and cache directories (e.g. `node_modules/`, `.venv/`, `venv/`, `build/`, `dist/`, `target/`, `out/`, `coverage/`, `__pycache__/`).
* **Exclusions**:
    * Vendored third-party code, even when committed: `vendor/`, `third_party/`, `node_modules/`.
    * Lockfiles, minified or generated bundles, binaries, images, and other non-text assets.
    * SDD-EGM metadata: `.sdd_egm_audit/`, `.test_lock.json`, `.test_lock.json.backup/`, `.test_lock_quarantine/`, `*ledger.json`.
    *   Normative specification documentation: `docs/openspec/specs/**` and
        `**/docs/openspec/specs/**` (exclude from `TargetProductionFiles`, and
        pass any discovered or user-referenced `design.md` file as `DesignFile`).
    * Review and audit report artifacts: `{*sdd_egm_*_report.md, *goldfish_review_report.md, *code_critic_report.md}`.
* **Inclusions**:
  * Source files in any programming or scripting language, plus build, infrastructure, and config files (e.g. `Dockerfile`, `Makefile`, `*.tf`, YAML, TOML, and JSON config).
* **Size Guard**: If more than about 150 candidate files remain, show counts per top-level directory and ask the user to narrow `target_path` or confirm before dispatch.

### Mode B: Pending Changes Mode (`--diff`)

* Restricts discovery to uncommitted changes, checking `.jj` before `.git`:
  * Jujutsu: `jj diff --name-only`.
  * git: `git diff -z --diff-filter=d --name-only HEAD` (staged and unstaged) plus `git ls-files --others --exclude-standard` (untracked). In a repository with no commits yet, use `git ls-files --cached --others --exclude-standard`.
  * Mercurial: `hg status --modified --added --unknown --no-status`.
  * Anything else: halt with `UNSUPPORTED_VCS` and suggest whole-codebase mode on a narrower `target_path`.
* Verifies physical existence on disk (`path.exists()`), filtering out deleted files.
* Applies the Mode A exclusions and inclusions.
* Scopes results to `target_path` if specified.
* **Empty Changeset Handling**: If zero matching pending changes are found, halt execution and exit cleanly with status message `NO_CHANGES_DETECTED`.

---

## 3. Roster Partitioning & Test Audit Execution

Partition discovered files using the target project's own conventions:

* **Test Files (`TargetTestFiles`)**: Files under a test or eval directory (any path segment named `test`, `tests`, `__tests__`, `spec`, `e2e`, `eval`, or `evals`), files named like tests (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*_spec.*`, `*Test.*`, `*Tests.*`, `conftest.py`), and any other locations the project's test configuration declares (e.g. pytest `testpaths`, Jest `testMatch`). If `TargetTestFiles` is empty and a file in `TargetProductionFiles` embeds inline self-tests (`def test_*`, `def run_*self_test*`, `unittest.TestCase`), include that file in `TargetTestFiles` as well so the Test Rigor audit checks it.
* **Eval Files (`TargetEvalFiles`)**: The test files that run a real model or agent (an LLM SDK or API client, an LLM judge, an eval framework, or an agent harness) instead of a mock. Find candidates by searching the test files for model SDK imports and calls (e.g. `google.genai`, `openai`, `anthropic`, `langchain`, `@google/genai`), then read each match to rule out mocked clients.
* **Production Files (`TargetProductionFiles`)**: All remaining candidate files, including markdown and text prompt candidates.
* **File Status (`FileStatus`)**: In a git, Mercurial, or Jujutsu repository, record each target file as `new`, `modified`, or `unchanged` relative to the parent revision (from `git status --porcelain`, `hg status`, or `jj status`) and pass it to the audit, so reviewers never need to read `.git/`, `.hg/`, or `.jj/`.

### Test Audit Swarm Synthesizer

* Executed when either `TargetTestFiles` is non-empty or `TargetProductionFiles` contains executable code (activating the Zero-Test Guardrail in `sdd_egm_synthesizer_test_audit` when executable production code has zero tests). Otherwise stop and report that the target holds no tests and no executable code to audit.
* **Read/Shard Plan, Test Diff Index & Re-Audit Prior Context**: When a scratch directory outside the repository is available, run `python3 "<plugin_root>/scripts/sdd_egm_test_diff_index.py"` (resolving `<plugin_root>` as below) to compute deterministic `ReadMode`, `AttachDiff`, and `ShardPlan` (pass `ShardPlan` only when `sharded` is `true`). On a **first-round audit**, run with `--repo-root "<repo_root>" --target-file <test_rel> [...] --iteration 1 [--design-file "<design_path>"] --out-plan "<scratch>/test_read_plan.json"`, and omit `ModifiedTestFiles`, `TestDiff`, `TestDiffIndex`, and `PriorAuditContext` (leaving `Iteration` at `1`). When **re-auditing** after a prior `$sdd-egm-test-audit` report in the same conversation (or when the user supplies a prior test-audit report and dispositions), set `Iteration` (`>= 2`), pass `ModifiedTestFiles` (only the test/eval files edited since the prior round), `CutFileOrigin` (`new_in_cut` for files created in this change, `brownfield` for pre-existing files), `TestDiff` (exact unified diff of those modified test files via `git diff`, `hg diff --git`, or `jj diff --git`, written to `<scratch>/test_repair.diff` outside the repository), and `PriorAuditContext` (inline when compact, or a scratch file path outside the repository) listing each prior finding (ID, severity, location, concise issue/requested fix) and its engineer disposition (`ACCEPTED`, `ACCEPTED (MODIFIED)`, `REJECTED`, or `DEFERRED`, with rationale)—never forward author self-justifications or claims of compliance. Generate `TestDiffIndex` and the plan with `--repo-root "<repo_root>" --test-file <all_test_and_helper_rel> [...] --prod-file <prod_rel> [...] --target-file <modified_test_rel> [...] [--new-file <new_rel> ...] --diff-file "<scratch>/test_repair.diff" --iteration <N> --require-clean-audit [--clean-audited <rel> ...] [--design-file "<design_path>"] --out-index "<scratch>/test_diff_index.md" --out-plan "<scratch>/test_read_plan.json"` (passing `CleanFullAuditedFiles` accumulated from prior rounds via `--clean-audited` or `--clean-audited-file`). Omit index/plan keys if the script cannot be run.
* Dispatches `sdd_egm_synthesizer_test_audit` via fresh-context `spawn_agent` (prepending `<plugin_root>/agents/sdd_egm_synthesizer_test_audit.md`) with payload:
  
  ```json
  {
    "PluginRoot": "<plugin_root>",
    "Iteration": 1,
    "TargetProductionFiles": ["<discovered_source_file_path>", "..."],
    "TargetTestFiles": ["<discovered_test_file_path>", "..."],
    "ModifiedTestFiles": ["<optional_modified_test_file_path>"],
    "TargetEvalFiles": ["<detected_eval_file_path>", "..."],
    "FileStatus": {"<target_file_path>": "new | modified | unchanged"},
    "CutFileOrigin": {"<target_file_path>": "new_in_cut | brownfield"},
    "ReadMode": {"<target_file_path>": "full | delta"},
    "AttachDiff": {"<target_file_path>": true},
    "ShardPlan": [{"id": "shard-1", "files": ["<target_file_path>"]}],
    "TestDiff": "<optional_unified_diff_or_scratch_path>",
    "TestDiffIndex": "<optional_scratch_test_diff_index_path>",
    "PriorAuditContext": "<optional_prior_findings_and_dispositions_or_scratch_path>",
    "AuditFocus": "<optional_audit_focus_question_or_hypothesis>",
    "RepoRulesFiles": ["<optional_repo_rules_file_path>"],
    "DefaultRules": "<default_rules_text>",
    "TargetArtifact": ".sdd_egm_audit/sdd_egm_test_rigor_report.md"
  }
  ```
* When the repository has its own rules files for coding agents (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`) at its root or in a folder between the root and `target_path`, pass their paths as `RepoRulesFiles`; otherwise omit the key.
* Resolve `<plugin_root>` by ascending 3 directory levels from the discovered absolute path of this skill file (`<plugin_root>/skills/sdd-egm-test-audit/SKILL.md`); never substitute files from the user's repository for bundled plugin personas or scripts. Read `<plugin_root>/skills/sdd-egm-build/references/default-repo-rules.md` (SDD-EGM's default rules for names, doc comments, tests, and layout) and pass its text, from the heading `# Readable code and tests` to the end, in full and unchanged, as `DefaultRules`.
* Coordinates the 4 test auditors (Test Rigor, Test Fidelity, Test Maintainability, Eval Rigor) to evaluate assertion soundness, mutation insensitivity, SUT grounding, test-double fidelity, isolation, and structural test maintainability.
* Saves the report at `TargetArtifact` and returns the path as `ReportPath`.

---

## 4. Test & Eval Audit Report & Executive Triage

Upon completion of the audit, spot-check Blocker and Major findings directly in
the target test and source files and
save the complete report below to `sdd_egm_test_audit_report.md` in the
`.sdd_egm_audit/` folder at the repository root. Once the report is saved,
do **NOT** paste or re-generate the full `## 3`–`## 4` finding
sections again in chat: reply with a concise executive briefing containing the
Overall Verdict, `/abs/path` Markdown links to the report and the
sub-report, the `## 2. Summary Index` table, and any Open Questions.
Render the full report inline in chat **only** when the report file cannot be
written:

````markdown
# Test & Eval Audit Report: `<target>`

* **Date**: `<YYYY-MM-DD>` | **Target**: `<target_path>` (`<repository_or_branch>`) | **Mode**: `<Whole Codebase | Pending Changes>`
* **Overall Verdict**: **[🟢 APPROVED | 🔴 CHANGES REQUESTED]** (<total> Findings: <B> Blockers, <M> Majors, <N> Nits)
* **Sub-Report**: [sdd_egm_test_rigor_report.md](/<abs_path_to_repo>/<ReportPath>)

## 1. Scope & Executive Summary
* **Files Audited**: Audited test and eval files and the production files they exercise, noting if the Test Rigor Audit applied its Zero-Test Guardrail and any `CompactedAgents` or `UnknownCompactionAgents` if non-empty. Defects in production code are not covered (`$sdd-egm-code-audit`).
* **Key Findings & Coverage Gaps**: Contrast what the tests and evals claim to verify against what they would catch (`TEST-001`), plus verified strengths in the tests.
* **Audit Focus Resolution** *(include when `AuditFocus` was provided)*: Direct answer to the `AuditFocus` question with code evidence.
* **Open Questions & Unverified Assumptions**: Any unverified product intent (when no design exists), external schema contracts, or runtime/IAM perimeters affecting finding validity or fixes (`TEST-XXX`).

## 2. Summary Index

| ID | Severity | Category / Lenses | Location | One-Line Summary |
| :--- | :--- | :--- | :--- | :--- |
| `TEST-001` | 🔴 Blocker | `<Lenses>` | `<file_path>:<line>` | `<plain-English summary, <= 12 words, zero <br> tags>` |

## 3. Findings (`TEST-001`–`TEST-XXX`, ordered 🔴 Blocker → 🟡 Major)

### [🔴 Blocker | 🟡 Major] TEST-001: <Plain-English Title>
* **Location**: `<file_path>:<line_range>` (`<symbol_names>`)
* **Source & Status**: `<Test Auditor Lenses>` — `Confirmed in code (<file>:<lines>)` | `Reported by auditor`
* **Verbatim Evidence**:
  ```<lang>
  <exact 1-5 line snippet when quoting a defective test>
  ```
* **What's Wrong** *(or **Coverage Gap**)*: <Plain-English explanation citing untested branches or vacuous assertions.>
* **How to Fix** *(or **Recommended Tests / Evals**)*: <Concrete test cases including boundary values.>

## 4. Minor / Nit Findings & Remediation Order

| ID | Location | What's Wrong | How to Fix |
| :--- | :--- | :--- | :--- |
| `TEST-YYY` | `<file_path>:<line>` | <Concise issue> | <One-line fix> |

* **Priority Order**: **P0** Blockers → **P1** Majors & test gaps → **P2** Nits.
````
