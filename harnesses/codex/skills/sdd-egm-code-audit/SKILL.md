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
name: sdd-egm-code-audit
disable-model-invocation: true
description: >-
  Audits source files, packages, directories, repositories, uncommitted diffs,
  and prompt, skill, agent, or multi-agent plugin definitions by dispatching
  the Code Critic Goldfish swarm. Use whenever the user asks to audit (or run
  a code, guardrail, spec conformance, or prompt/plugin audit on) a file,
  folder, package, codebase, or diff instead of auditing files ad-hoc in the
  main thread. Don't use for auditing unit tests or AI evaluations
  ($sdd-egm-test-audit), reviewing architecture_brief.md
  ($sdd-egm-architect-review), reviewing design.md ($sdd-egm-review), or
  inside an active $sdd-egm-build run.
---

# $sdd-egm-code-audit: Standalone Code, Prompt & Diff Audit Engine

**Codex invocation & subagent dispatch**: Invoke this skill via `$sdd-egm-code-audit` (or run `/skills` to pick it from the skills menu). Resolve `<plugin_root>` as the absolute directory 3 levels above this `SKILL.md` (`<plugin_root>/skills/sdd-egm-code-audit/SKILL.md`). Launch each subagent this skill names via `spawn_agent` as a general-purpose subagent with fresh-context isolation: inspect the active `spawn_agent` schema and pass `fork_context: false` when `fork_context` is present or `fork_turns: "none"` when `fork_turns` is present (never inherit parent conversation turns), and when `task_name` is present pass a unique lowercase `task_name` on every spawn (for example `<agent_name>_1`, `<agent_name>_2`—never reuse a `task_name` in the same session). Begin every subagent prompt with: `"Read and follow your role persona in <plugin_root>/agents/<agent_name>.md (for example <plugin_root>/agents/sdd_egm_synthesizer_code_critic.md; PluginRoot: <plugin_root>) before inspecting any target files."` Call `wait_agent` matching its active schema (`targets` in V1, or `{timeout_ms}` only in V2 where final replies arrive via `<inter_agent_message>`), read the subagent\'s final reply, and close it via `close_agent` when exposed.

**Usage:**

* Structured CLI: `$sdd-egm-code-audit [target_path] [--diff] [--focus "<question>"]`
*   Conversational Intent: `$sdd-egm-code-audit "<natural_language_query>"` (e.g.
    `"audit code in src/auth"`, `"audit src/guard/hook.py"`,
    `"audit the plugin definitions in agents/"`, `"check my diff"`,
    `"audit src/api and verify whether retry backoff matches the spec"`)

---

## Overview

The `$sdd-egm-code-audit` skill runs the Code Critic Swarm as a first-class,
standalone inspection tool. It enables developers to audit individual files,
directories, packages, prompt/skill/plugin definitions, whole codebases, or
uncommitted changes (git, Mercurial, or Jujutsu) outside of full Spec-Driven
Development runs. Unit tests and AI evaluations are audited by
`$sdd-egm-test-audit` instead.

It performs dynamic natural language scope extraction, verifies filesystem jail
boundaries, discovers and partitions candidate files while pruning caches and
reports, runs the Code Critic audit, saves the full
audit report to `.sdd_egm_audit/` in the repository, and presents a concise
executive briefing in chat. Maintain a clinical, matter-of-fact engineering tone
with no flattery or polite apologies.

---

## 1. Natural Language & Parameter Scope Extraction

The orchestrator dynamically parses CLI flags and natural language queries to resolve audit parameters:

1. **Parameter Resolution**:
   * `target_path`: Resolves to explicit directory or file path; defaults to workspace repository root (`.`) when omitted.
   * `mode`: Evaluates to `pending_changes` when `--diff` is passed or when phrases indicating uncommitted changes (such as `"diff"`, `"staged"`, `"uncommitted"`, `"working tree"`) are present; otherwise defaults to `whole_codebase`.
   * `audit_focus`: Optional string passed via `--focus "<question>"` or extracted from `<natural_language_query>` when the user states a specific engineering question, hypothesis, risk area, or contract claim to verify beyond target path and mode (e.g. `"verify whether retry backoff and timeout handling match the API spec"`). Omit when the query only specifies path or diff mode (e.g. `"audit code in src/auth"`, `"check my diff"`).
   * **Out of scope**: the quality of unit tests and AI evaluations. If the query asks for it, say that `$sdd-egm-test-audit` covers it (same arguments), and continue with this audit only when the query also asks about code or prompt definitions.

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
        pass any discovered or user-referenced `design.md` files
        under `target_path` in `ContextDocuments`).
    * Review and audit report artifacts: `{*sdd_egm_*_report.md, *goldfish_review_report.md, *code_critic_report.md}`.
* **Inclusions**:
  * Source files in any programming or scripting language, plus build, infrastructure, and config files (e.g. `Dockerfile`, `Makefile`, `*.tf`, YAML, TOML, and JSON config).
  * Every markdown and plain-text file (`.md`, `.mdx`, `.txt`, `.prompt`) as a prompt candidate. The Code Critic audit decides by content which ones are prompts.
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

## 3. Roster Partitioning & Code Critic Execution

Partition discovered files using the target project's own conventions:

* **Test Files (`TargetTestFiles`)**: Files under a test or eval directory (any path segment named `test`, `tests`, `__tests__`, `spec`, `e2e`, `eval`, or `evals`), files named like tests (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*_spec.*`, `*Test.*`, `*Tests.*`, `conftest.py`), and any other locations the project's test configuration declares (e.g. pytest `testpaths`, Jest `testMatch`).
* **Production Files (`TargetProductionFiles`)**: All remaining candidate files, including markdown and text prompt candidates.
* **File Status (`FileStatus`)**: In a git, Mercurial, or Jujutsu repository, record each target file as `new`, `modified`, or `unchanged` relative to the parent revision (from `git status --porcelain`, `hg status`, or `jj status`) and pass it to the audit, so reviewers never need to read `.git/`, `.hg/`, or `.jj/`.

### Code Critic Swarm Synthesizer

* **Diff Capture, Cross-Reference Index & Read/Shard Plan**: In **pending-changes mode**, collect the exact unified diff of pending test files that already exist at the base revision (`git diff HEAD -- <test_files>`, `hg diff --git <test_files>`, or `jj diff --git <test_files>`) as `TestDiff` (`ModifiedTestFiles`), and collect the exact unified diff of modified production files (`git diff HEAD -- <prod_files>`, `hg diff --git <prod_files>`, or `jj diff --git <prod_files>`) as `ProductionDiff` (write large diffs to a scratch file outside the target repository and pass the file path instead of truncating hunks). Set `CutFileOrigin` to `new_in_cut` for `new` files and `brownfield` for `modified` files. When there is at least one `modified` production file and a scratch directory outside the repository is available, write the production diff to `<scratch>/pending.diff` and run `python3 "<plugin_root>/scripts/sdd_egm_diff_index.py"` (resolving `<plugin_root>` as below) with `--repo-root "<repo_root>" --prod-file <rel> [...] --test-file <rel> [...] --target-file <pending_prod_rel> [...] [--new-file <new_rel> ...] --diff-file "<scratch>/pending.diff" --iteration 2 [--design-file "<design_path>"] --out-index "<scratch>/diff_index.md" --out-symbols "<scratch>/symbol_directory.md" --out-plan "<scratch>/read_plan.json"` (omit `--require-clean-audit` on standalone `--diff` so brownfield files stay `delta` unless diff overhead meets or exceeds file size; use `--diff-map <rel>=<diff_path>` when passing per-file diffs; include unchanged sibling production files under `target_path` when within the Section 2 Size Guard so `[unchanged]` callers and sibling helpers are indexed), then pass `DiffCrossRef`, `SymbolDirectory`, `ReadMode` (`read_mode`), `AttachDiff` (`attach_diff`), and `ShardPlan` (`shard_plan`, only when `sharded` is `true`). In **whole-codebase mode**, omit `ProductionDiff`, `TestDiff`, `DiffCrossRef`, `SymbolDirectory`, and `CutFileOrigin`, and when a scratch directory is available run `sdd_egm_diff_index.py --repo-root "<repo_root>" --target-file <prod_rel> [...] --iteration 1 [--design-file "<design_path>"] --out-plan "<scratch>/read_plan.json"` to pass `ReadMode` and (when `sharded` is `true`) `ShardPlan`. (Omit index/plan keys if the script cannot be run.)
* Executed when either `TargetProductionFiles` or `ModifiedTestFiles` is non-empty. Otherwise stop and report that the target holds no code to audit (suggest `$sdd-egm-test-audit` when it holds tests).
* Dispatches `sdd_egm_synthesizer_code_critic` via fresh-context `spawn_agent` (prepending `<plugin_root>/agents/sdd_egm_synthesizer_code_critic.md`) passing only objective artifacts (diff, file paths, optional `ContextDocuments`, and `RepoRulesFiles`/`DefaultRules`—never forward self-justifications or author claims into critic prompts) with payload:

    ```json
    {
      "PluginRoot": "<plugin_root>",
      "TargetProductionFiles": ["<discovered_source_file_path>", "..."],
      "TargetTestFiles": ["<discovered_test_file_path>", "..."],
      "ModifiedTestFiles": ["<pending_test_file_path>", "..."],
      "ProductionDiff": "<exact unified diff text or scratch file path>",
      "TestDiff": "<exact unified diff text or scratch file path>",
      "DiffCrossRef": "<optional_scratch_diff_index_path>",
      "SymbolDirectory": "<optional_scratch_symbol_directory_path>",
      "FileStatus": {"<target_file_path>": "new | modified | unchanged"},
      "CutFileOrigin": {"<target_file_path>": "new_in_cut | brownfield"},
      "ReadMode": {"<target_file_path>": "full | delta"},
      "AttachDiff": {"<target_file_path>": true},
      "ShardPlan": [{"id": "shard-1", "files": ["<target_file_path>"]}],
      "TargetArtifact": ".sdd_egm_audit/sdd_egm_code_critic_report.md",
      "ContextDocuments": ["<optional_design_context_path>"],
      "RepoRulesFiles": ["<optional_repo_rules_file_path>"],
      "DefaultRules": "<default_rules_text>",
      "AuditFocus": "<optional_audit_focus_question_or_hypothesis>"
    }
    ```
* When the repository has its own rules files for coding agents (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`) at its root or in a folder between the root and `target_path`, pass their paths as `RepoRulesFiles`; otherwise omit the key.
* Resolve `<plugin_root>` by ascending 3 directory levels from the discovered absolute path of this skill file (`<plugin_root>/skills/sdd-egm-code-audit/SKILL.md`); never substitute files from the user's repository for bundled plugin personas or scripts. Read `<plugin_root>/skills/sdd-egm-build/references/default-repo-rules.md` (SDD-EGM's default rules for names, doc comments, tests, and layout) and pass its text, from the heading `# Readable code and tests` to the end, in full and unchanged, as `DefaultRules`.
* Coordinates the 7 code critics (Authenticity, Security, Agentic Security, Runtime Resilience, General Defects, Contract & Readability, Prompt Governance) in waves of at most W = 4 (`0 <= C_active <= 4`).
* Saves the report at `TargetArtifact` and returns the path as `ReportPath`.

---

## 4. Code Audit Report & Executive Triage

Upon completion of the audit, spot-check Blocker and Major findings directly in
the target source files and
save the complete report below to `sdd_egm_code_audit_report.md` in the
`.sdd_egm_audit/` folder at the repository root. Once the report is saved,
do **NOT** paste or re-generate the full `## 3`–`## 4` finding
sections again in chat: reply with a concise executive briefing containing the
Overall Verdict, `/abs/path` Markdown links to the report and the
sub-report, the `## 2. Summary Index` table, and any Open Questions.
Render the full report inline in chat **only** when the report file cannot be
written:

````markdown
# Code Audit Report: `<target>`

* **Date**: `<YYYY-MM-DD>` | **Target**: `<target_path>` (`<repository_or_branch>`) | **Mode**: `<Whole Codebase | Pending Changes>`
* **Overall Verdict**: **[🟢 APPROVED | 🔴 CHANGES REQUESTED]** (<total> Findings: <B> Blockers, <M> Majors, <N> Nits)
* **Sub-Report**: [sdd_egm_code_critic_report.md](/<abs_path_to_repo>/<ReportPath>)

## 1. Scope & Executive Summary
* **Files Audited**: Audited production files, plus modified test files in pending-changes mode (note any `CompactedAgents` or `UnknownCompactionAgents` if non-empty). Test and eval quality is not covered (`$sdd-egm-test-audit`).
* **Key Findings & Contract Gaps**: Contrast documented/interface promises against actual behavior (`CODE-001`), plus verified strengths in the code.
* **Audit Focus Resolution** *(include when `AuditFocus` was provided)*: Direct answer to the `AuditFocus` question with code evidence.
* **Open Questions & Unverified Assumptions**: Any unverified product intent (when no design exists), external schema contracts, or runtime/IAM perimeters affecting finding validity or fixes (`CODE-XXX`).

## 2. Summary Index

| ID | Severity | Category / Lenses | Location | One-Line Summary |
| :--- | :--- | :--- | :--- | :--- |
| `CODE-001` | 🔴 Blocker | `<Lenses>` | `<file_path>:<line>` | `<plain-English summary, <= 12 words, zero <br> tags>` |

## 3. Findings (`CODE-001`–`CODE-XXX`, ordered 🔴 Blocker → 🟡 Major)

### [🔴 Blocker | 🟡 Major] CODE-001: <Plain-English Title>
* **Location**: `<file_path>:<line_range>` (`<symbol_names>`)
* **Source & Status**: `<Critic Lenses>` — `Confirmed in code (<file>:<lines>)` | `Reported by auditor`
* **Verbatim Evidence**:
  ```<lang>
  <exact 1-5 line snippet from target file>
  ```
* **What's Wrong**: <Plain-English explanation with concrete reproduction/bypass inputs; use numbered sub-bullets (`1.`, `2.`) instead of `<br><br>` when grouping multiple locations.>
* **How to Fix**: <Concrete fix; note any unverified intent/contract assumption inline and in Open Questions.>
* **Tests to Add**: <Specific regression, boundary, or evaluation test cases.>

## 4. Minor / Nit Findings & Remediation Order

| ID | Location | What's Wrong | How to Fix |
| :--- | :--- | :--- | :--- |
| `CODE-YYY` | `<file_path>:<line>` | <Concise issue> | <One-line fix> |

* **Priority Order**: **P0** Blockers → **P1** Majors → **P2** Nits.
````
