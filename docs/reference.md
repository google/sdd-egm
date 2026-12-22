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

# SDD-EGM Technical Reference: Schemas, 29 Goldfish Critics & Subagent Topology

Under-the-hood reference for **SDD-EGM**—covering the two artifact schemas (`architecture_brief.md` and `design.md`), what each of the **29 Goldfish critics** checks and rates as a `🔴 Blocker`, and the **37-subagent** topology.

* **Practical how-to guides**: [**Developer Workflows**](developer-workflows.md) · [**Standalone Audit Guide**](audit-guide.md) · [**Guided Builder Playbook**](guided-builder.md)
* **Quick lookup & recovery**: **Command Cheatsheet** ([Antigravity](../harnesses/antigravity/docs/cheatsheet.md) · [Claude Code](../harnesses/claude-code/docs/cheatsheet.md) · [Codex](../harnesses/codex/docs/cheatsheet.md)) · **Troubleshooting & Recovery** ([Antigravity](../harnesses/antigravity/docs/troubleshooting.md) · [Claude Code](../harnesses/claude-code/docs/troubleshooting.md) · [Codex](../harnesses/codex/docs/troubleshooting.md)) · [**28-Slide Overview Deck (PDF)**](assets/sdd-egm-overview.pdf)

> **Typing the commands:** This reference writes each command in its short form, such as `/sdd-egm-code-audit`. Antigravity takes it as written. Claude Code puts the plugin name in front: `/sdd-egm:sdd-egm-code-audit`. Codex invokes it with `$sdd-egm-code-audit` (or run `/skills` to pick it from the skills menu).

---

## Table of Contents

1. [Artifact Schemas (`architecture_brief.md`, `design.md`)](#1-artifact-schemas-architecture_briefmd-designmd)
2. [The 29 Goldfish Critics & Blocker Rubrics](#2-the-29-goldfish-critics--blocker-rubrics)
3. [Subagent Topology (`37` Subagents)](#3-subagent-topology-37-subagents)

---

## 1. Artifact Schemas (`architecture_brief.md`, `design.md`)

### 1.1 `docs/openspec/architecture_brief.md` (System Scope & Subsystem Cuts)

Written by `/sdd-egm-architect` (`sdd_status: DRAFT`) and hardened by `/sdd-egm-architect-review` (`sdd_status: HARDENED`):

1. **Header**: System slug (`sdd_system`) and status (`DRAFT` → `HARDENED`).
2. **Section 1 — Problem & Invariants**: Problem statement, core tenets, and confirmed cross-subsystem rules (`CINV-n`).
3. **Section 2 — Scope**: Functional goals, explicit non-goals (treated as settled by downstream reviews), and constraints (`TBD` when unknown rather than invented numbers).
4. **Section 3 — Dependency Diagram**: Build-order table and Mermaid flowchart showing which subsystem depends on which.
5. **Section 4 — Review Decisions**: One line that links to `architecture_triage_log.md`, the file next to the brief where `/sdd-egm-architect-review` records your triage decisions, one row per finding, including items deferred to specific cuts (`[DEFERRED_TO_CUT: <slug>]`). A brief written by an earlier plugin version keeps these rows in a Section 4 table; the next `/sdd-egm-architect-review` run moves them into the log. `/sdd-egm-draft-and-discuss` reads the log before it designs a cut and writes the decisions that constrain the cut into `design.md`, citing their finding IDs.
6. **Section 5 — Candidate Subsystem Cuts**: One contract block per subsystem in topological build order (if editing manually, preserve the heading and field labels):

```markdown
### Cut: `url_encoder`
* **Target Design:** `docs/openspec/specs/url_encoder/design.md`
* **Core Role:** Encodes IDs as 6-char Base62 short codes and back.
* **Archetype:** `module`
* **Status:** Proposed
* **Depends on:** None
* **Data Boundaries:** `encode_id(int) -> str` · `decode_code(str) -> int`
* **Key Capabilities:**
  * Base62 alphabet `[0-9a-zA-Z]`, zero-padded to 6 chars
  * Typed errors for out-of-range IDs and malformed codes
* **Verification Invariant:** `decode_code(encode_id(n)) == n` for every `0 <= n < 62^6`
* **Upholds:** CINV-1
```

| Field | How Later Steps Use It |
| :--- | :--- |
| **Target Design** | Names the subsystem folder where `design.md` is written. |
| **Core Role · Data Boundaries · Key Capabilities** | Anchor the scope of `/sdd-egm-draft-and-discuss <subsystem>`. |
| **Archetype** | Inherited by `draft-and-discuss`; selects downstream review and build tracks (`module`, `container_service`, `infra`). |
| **Depends on** | Only subsystems listed above it; used by `draft-and-discuss` and `guide` to pick the next unblocked subsystem. |
| **Verification Invariant** | Testable acceptance criterion for this subsystem alone. |
| **Upholds** | Cross-subsystem invariants (`CINV-n`) carried into `design.md` Section 2. |

---

### 1.2 `docs/openspec/specs/<subsystem>/design.md` (Per-Subsystem Design & Verification Plan)

Written across three approved stages by `/sdd-egm-draft-and-discuss` and stress-tested by `/sdd-egm-review`:

![Three drafting stages of /sdd-egm-draft-and-discuss and promotion to design.md](assets/diagrams/design-stages.png)

| Section | What It Contains | Downstream Handoff |
| :--- | :--- | :--- |
| **1. Overview & Problem** | What the cut does and how it is used, the problem statement, and measurable goals (`G-1`, …). | Goals drive the tests that `/sdd-egm-build` writes first. |
| **2. Architecture & Invariants** | Architecture, interface schemas, data models, verified external SDK/model versions, and invariants (`INV-1`, …). | Test and code agents implement directly against these signatures and invariants. |
| **3. Scope** | In-scope boundaries, explicit non-goals with rationale, and rejected alternatives. | Non-goals and rationale tell the build step what to leave out. |
| **4. Plan & Verification** | The Deliverable Status table (`4.1`), the invariant-to-tier coverage table (`4.2`), and test commands and behavioral AI eval harness architecture (`4.3`). The design lists what the cut delivers, not which files to write. | Supplies the deliverables, test tiers, eval harness, and grading method that `/sdd-egm-build` works from. The build chooses the file layout and the test files; the Deliverable Status table tracks progress. |

#### The Four Test Tiers (`Section 4.2`)

| Tier | What It Is | Used For |
| :--- | :--- | :--- |
| **`unit`** | Offline tests in `tests/` (or co-located `*_test.go` / `*.test.ts`), locked before Green coding starts. | Deterministic code: functions, parsing, retries, fallbacks, schemas. |
| **`linter`** | Static checks (`ruff`, `mypy`, `eslint`, `clippy`, `hadolint`, `terraform`/`tofu fmt` & `validate`). Generates no test file. | Types, style, container/IaC manifests, and docs-only edits. |
| **`probe`** | Ephemeral one-off script (`scratch/probe_*.py`), never locked and deleted in Step 6 finalization. | Verifying retired code/tests were deleted or out-of-scope files stayed untouched. |
| **`eval`** | Live model/agent behavioral suite (`tests/eval/`), isolated from offline unit runs and locked alongside unit tests. | Prompt quality, tool-call selection, multi-turn flows, and safety stops. |

#### Illustrative AI Eval Coverage (`url_safety_check` Example)

| Invariant / Goal | Tier | Verified In | Grading |
| :--- | :--- | :--- | :--- |
| `INV-1`: Threat-listed URLs are blocked without calling the model | `unit` | `tests/test_url_safety.py` | `Deterministic Assertion` |
| `INV-2`: Failed, timed-out, or malformed model replies block the URL | `unit` | `tests/test_url_safety.py` | `Deterministic Assertion` |
| `INV-3`: Prompt-injection text hidden in the page cannot flip the verdict | `eval` | `tests/eval/eval_url_safety.py` | `Deterministic Tool-Call Check` |
| `INV-4`: `block_url` reasons explain the actual risk in plain language | `eval` | `tests/eval/eval_url_safety.py` | `Hybrid (Tool-Call Check + Judge)` |

---

### 1.3 Build Status Inside `design.md` (Status Line & Deliverable Status)

`/sdd-egm-build` works straight from the reviewed `design.md`; there is no separate requirements file. Two small parts of the design track its progress:

* **Status line**: the frontmatter carries `sdd_impl_status: NOT_STARTED`. Only `/sdd-egm-build` changes it, to `EVAL_PENDING` (offline tests and linters pass, live evaluations still to run) or `VERIFIED`.
* **Deliverable Status table (`Section 4.1`)**: one row per thing the cut delivers (a command, a public module, a prompt, a config, a document), named by its path when the design pins one, with the test tier that verifies it. Test files and internal helper modules are not listed. Every row starts unchecked and is checked off (`[x]`) once the deliverable is verified:

```markdown
### 4.1 Deliverable Status

| Done | Deliverable | Test Tier |
| :--- | :--- | :--- |
| `[ ]` | `<path or name>` | `unit` |
| `[ ]` | `<another deliverable>` | `eval` |
```

Design review blocks a design that lacks either part, and a review fix that adds, removes, or re-tiers a deliverable updates the matching row. A design written with an earlier plugin version numbers this table `4.4` and also carries a target file table and a user-journey matrix; the build reads it unchanged and treats those two as context.

---

## 2. The 29 Goldfish Critics & Blocker Rubrics

Goldfish subagents run in isolated conversations with read-only access to the written artifacts or code—never the drafting chat. Synthesizers deduplicate overlapping objections without majority voting (a valid blocker spotted by even 1 goldfish is preserved).

* **Model column**: `inherit` agents run on the model of your session (`Gemini Neon (XHigh)` in the Antigravity plugin when listed in `invoke_subagent`'s `Model` enum, falling back to `inherit`). *Lighter* agents run on a smaller, faster model where the harness specifies per-agent models (`Gemini Helium (High)` in the Antigravity plugin when listed, falling back to `flash`; `sonnet` in the Claude Code plugin; in the Codex plugin, subagents inherit the session model by default unless overridden under `[agents]` in `~/.codex/config.toml`).
* **Agent IDs**: Each ID is the agent's file name in the plugin's `agents/` folder, without the `.md` suffix (`agents/sdd_egm_gb_yagni.md`). The Antigravity and Codex plugins give the agent the same name. The Claude Code plugin writes the name with hyphens (`sdd-egm-gb-yagni`).

### 2.1 Architecture Review Swarm (`10` Goldfish — `/sdd-egm-architect-review`)

Orchestrated by `sdd_egm_synthesizer_architect` and remediated by `sdd_egm_remediator_architect`. Each goldfish is given the brief and `architecture_triage_log.md`: it does not re-argue a decision the log records, and still reports every other problem it finds:

| Goldfish | Model | Checks | Rates as a `🔴 Blocker` |
| :--- | :--- | :--- | :--- |
| **YAGNI** (`sdd_egm_gb_yagni`) | Lighter | Speculative abstractions, premature plugin points, and custom code where an existing library covers 90% of the job. | Severe over-engineering, unviable complexity, or rebuilding an established platform from scratch. |
| **Algorithm** (`sdd_egm_gb_algorithm`) | `inherit` | Asymptotic scaling, data-structure fit, race conditions, deadlocks, and lock contention (researches published approaches via web search). | A core path that fails to scale with data, or an unmitigated deadlock. |
| **Subsystem DAG** (`sdd_egm_gb_subsystem_dag`) | `inherit` | Circular dependencies between cuts, app logic vs. cloud infra separation, clean cut interfaces, and over-fragmentation. | Circular cut dependencies, or app logic and cloud infra mixed in one cut. |
| **Economics** (`sdd_egm_gb_economics`) | Lighter | Peak memory/CPU, unbounded queues, storage growth/TTL, and LLM token/API cost budgets. | Unbounded memory causing OOMs, runaway token spend, or unbounded storage growth. |
| **Migration** (`sdd_egm_gb_migration`) | Lighter | Additive schema evolution, backward/forward compatibility, zero-downtime rollout, and rollback paths. | Data-corrupting migrations, breaking format changes with no recovery, or no rollback path. |
| **SRE** (`sdd_egm_gb_sre`) | Lighter | Telemetry, error codes, blast-radius containment across cuts, timeouts/circuit breakers, and `SIGTERM` / exit codes. | Cascading cross-cut failures, unhandled `SIGTERM` corrupting data, or missing error isolation. |
| **Packaging** (`sdd_egm_gb_packaging`)<br>*(Auto-passes if every cut is `infra`)* | Lighter | Install prerequisites, lean verified dependencies, keeping multi-GB assets out of packages, and binary OS/CPU coverage. | Requiring C/Rust compilers on end-user machines, bundling multi-GB weights into code packages, or supply-chain substitution risks. |
| **Security** (`sdd_egm_gb_security`) | Lighter | Auth, least-privilege IAM, secret handling, input validation, PII isolation, rate limits, SSRF, and audit logs. | Unauthenticated sensitive data access, unsafe deserialization, shared superuser identities, or plaintext secrets. |
| **Infrastructure** (`sdd_egm_gb_infrastructure`)<br>*(Auto-passes if no cloud infra)* | Lighter | Stateless compute, managed state, private networking, connection pooling, environment isolation, and phased deploys. | Local-disk state on ephemeral compute, app+infra in one cut, circular cloud deps, or exceeding hard provider limits. |
| **Agentic Safety** (`sdd_egm_gb_agentic_safety`)<br>*(Auto-passes if no AI)* | Lighter | Tool guardrails, loop/recursion ceilings, indirect prompt injection, cross-agent state poisoning, and code-enforced human approvals. | Unchecked destructive tools, runaway loops, prompt-injection guardrail bypasses, or prose-only ("ask first") safety rules. |

---

### 2.2 Design Review Swarm (`8` Goldfish — `/sdd-egm-review`)

Orchestrated by `sdd_egm_synthesizer_review` and remediated by `sdd_egm_remediator_design`. When a brief exists, each goldfish is also given the brief and `architecture_triage_log.md`, under the same rule; from Iteration 2 onward, `/sdd-egm-review` also generates `review_triage_log.md` (`--review-report`) so child reviewers receive earlier decisions from the current review:

| Goldfish | Model | Checks | Rates as a `🔴 Blocker` |
| :--- | :--- | :--- | :--- |
| **Zoom Out** (`sdd_egm_gr_zoom_out`) | `inherit` | Whether the design solves the problem simply, whether existing code/platform features already cover it, and whether external APIs/models are current. | Missing the stated problem, major unnecessary complexity, an unworkable approach, or deprecated/shut-down APIs or models. |
| **Naive Reader** (`sdd_egm_gr_comprehension`) | Lighter | Self-containment for a new reader: undefined terms, unstated assumptions, confusing APIs or flags, whether people can understand the messages and prompts the system shows them, plus exit codes that conflate clean runs with failures and unattended jobs that fail silently. | Contradictory architecture descriptions or undefined concepts that block implementation. |
| **Boundaries** (`sdd_egm_gr_boundary`) | `inherit` | Encapsulation against `architecture_brief.md`, zero cross-cut DB reach-ins, trust-boundary validation/auth/secrets, and agent guardrails. | Circular dependencies, reaching into another cut's storage, unvalidated untrusted input at a sensitive sink, or unchecked high-impact agent tools. |
| **Hostile Critic** (`sdd_egm_gr_hostile_critic`) | `inherit` | Single points of failure, cascading outages, races, deadlocks, hostile inputs, and unbounded resource growth—at contract altitude scoped to the system (not debugging sample snippets or demanding distributed-systems machinery on standalone CLIs). | Critical SPOFs, unmitigated races/deadlocks, unbounded resource consumption, fail-open security controls, or missing circuit breakers on cascading paths. |
| **Codebase Grounding** (`sdd_egm_gr_codebase_details`) | Lighter | Verifies via repo search that every referenced file, symbol, signature, and import exists and won't break existing callers. | Nonexistent paths in existing modules, caller-breaking signature changes, or imports of missing symbols. |
| **Implementation Readiness** (`sdd_egm_gr_implementation_readiness`) | `inherit` | Contract-altitude readiness with zero open architectural decisions: complete deliverables, invariant-to-test coverage, offline test commands, and Section 4.3 AI eval harness setup (without demanding sample code or defensive validation matrices). | Major unmade architectural decisions, missing Deliverable Status table, absent offline verification commands, disconnected tool-interception evals, or missing walking skeleton on `container_service` / `infra` (never omitted sample code or routine defensive edge cases). |
| **Operability** (`sdd_egm_gr_operability`)<br>*(Auto-passes for `module`)* | Lighter | `SIGTERM` draining, `/healthz` vs. `/readyz` separation, container hygiene, IaC validation, and staging runbooks. | Missing `SIGTERM` handling, combined health/readiness probes, invalid container recipes, or app logic mixed into IaC. |
| **Conciseness** (`sdd_egm_gr_conciseness`) | Lighter | Redundant prose repeating tables, boilerplate, filler, embedded multi-line sample/implementation code blocks, and sprawling routine defensive validation matrices (while preserving boundary contracts and schemas). | Extreme bloat that obscures contracts or exhausts downstream context windows (sample code and defensive matrices are `🟡 Major`). |

---

### 2.3 Test Rigor Swarm (`4` Goldfish — `/sdd-egm-build` & `/sdd-egm-test-audit`)

Orchestrated by `sdd_egm_synthesizer_test_audit` before test files are locked:

| Goldfish | Model | Checks | Rates as a `🔴 Blocker` |
| :--- | :--- | :--- | :--- |
| **Test Rigor** (`sdd_egm_code_auditor_test_rigor`) | `inherit` | Scenario/branch coverage, off-diagonal boundary math, unmasked negative paths, and mutation sensitivity (would hardcoded/empty/inverted code still pass?). | Tautological or vacuous tests that broken code passes, omitted core scenarios, masked negative tests, raw-string checks on source/Dockerfiles/Terraform, or skipped suites. |
| **Test Fidelity** (`sdd_egm_code_auditor_test_fidelity`) | `inherit` | Confirms unit tests invoke real production artifacts (no SUT bypasses or prompt scraping), checks fake/stub/mock contract fidelity and cross-test state isolation, and flags over-strict change-detector expectations. | Tests that bypass or never call the real SUT, scrape Markdown prompts, import sibling tests, leak module/process state across tests, use permissive/premature-logging stubs, or reject compliant code. |
| **Test Maintainability** (`sdd_egm_code_auditor_test_maintainability`) | Lighter | Hand-rolled DSL/regex parsers or brittle prose stdout scrapers in tests, duplicated inline eval validators, and breaches of the rules for test shape, names, and doc comments (the defaults and the repository's rules file). | Never (`🟡 Major` ceiling). |
| **Eval Rigor** (`sdd_egm_code_auditor_eval_rigor`)<br>*(Runs when `eval` suites exist)* | `inherit` | Verifies `tests/eval/` runs the real prompts/agent on current SDKs/models, records tool calls when required, and enforces rubric thresholds. | Evals that mock the LLM, call shut-down models/APIs, or omit the declared tool-call recorder or judge rubric. |

---

### 2.4 Code Critic Swarm (`7` Goldfish — `/sdd-egm-build` & `/sdd-egm-code-audit`)

Orchestrated by `sdd_egm_synthesizer_code_critic` after tests pass:

| Goldfish | Model | Checks | Rates as a `🔴 Blocker` |
| :--- | :--- | :--- | :--- |
| **Authenticity** (`sdd_egm_code_auditor_authenticity`) | `inherit` | Hunts shortcuts taken to satisfy tests: hardcoded returns, hollow stubs, ignored arguments/flags, omitted doc promises, and weakened assertions in `TestDiff`. | Hardcoded returns, hollow stubs, fake validation, or deleted/weakened test assertions. |
| **Security** (`sdd_egm_code_auditor_security`) | `inherit` | Untrusted input reaching shell/SQL/paths/deserialization, fail-open validators, plaintext secrets, and vulnerable dependency/API versions. | Exploitable injection/traversal/deserialization, fail-open security checks, real plaintext secrets, or reachable vulnerable dependencies. |
| **Agentic Security** (`sdd_egm_code_auditor_agentic_security`)<br>*(Skipped if no prompts/skills/agents)* | `inherit` | Audits `SKILL.md`, `agents/*.md`, `.prompt`, `plugin.json`, and scripts for command/query injection, indirect prompt injection, state poisoning, prose-only guardrails, and prompt-to-script mismatches. | Prompt/skill command injection, unsandboxed execution on untrusted input, write/shell tools on read-only agents, prose-only guardrails on destructive actions, or missing script checks promised in prompts. |
| **Runtime Resilience** (`sdd_egm_code_auditor_runtime_resilience`) | Lighter | Infinite loops, missing subprocess/network timeouts, uncaught entrypoint crashes, silent exception swallowing, and partial file overwrites. | Infinite loops, uncaught entrypoint crashes, blocking calls without timeouts, or error handlers that fail open or corrupt existing state. |
| **General Defects** (`sdd_egm_code_auditor_general`) | `inherit` | Traces concrete inputs, prior states, and call sequences across code and executable prompt/skill files against intended behavior, without a narrow checklist (`🔴 Blocker` and `🟡 Major` only). | Demonstrated wrong behavior that cannot be undone or that defeats the purpose of the code path. |
| **Prompt Governance** (`sdd_egm_code_auditor_prompt_governance`)<br>*(Skipped if no prompts/GenAI SDKs)* | Lighter | Scans prompts across code, config, and Markdown for unmasked PII/secrets, over-broad tool grants, missing stop conditions, conflicting or stale instructions (within a prompt or across sibling prompts), token waste, and shut-down models/SDKs. | Real PII/credentials in prompts, or shut-down model IDs / deprecated AI SDKs. |
| **Contract & Readability** (`sdd_egm_code_auditor_contract_readability`) | Lighter | Breaches of the rules for names, doc comments, comments, and layout (the defaults and the repository's rules file), hand-rolled parsers on nested grammars, dead helpers, and output written for people that they could not use (raw dumps of other tools' output or unexplained internal identifiers). | Never (`🟡 Major` ceiling). |

---

## 3. Subagent Topology (`37` Subagents)

Each plugin packages **8 user-facing skills** and **37 subagents** (on Antigravity, callers pass `Gemini Neon (XHigh)` for 15 heavy reviewers and implementers, `Gemini Helium (XHigh)` for the 4 synthesizers—when `Gemini Neon (XHigh)` is also listed—and 2 remediators, and `Gemini Helium (High)` for 16 lighter reviewers and auditors, falling back to `inherit` for 19 agents and `flash` for 18 agents when named Gemini models are unlisted; Claude Code uses 19 `inherit` and 18 `sonnet` agents; Codex uses the session or configured `[agents]` model):

| Role Category | Count | Subagent IDs |
| :--- | :--- | :--- |
| **Architecture Goldfish** | 10 | `sdd_egm_gb_yagni`, `sdd_egm_gb_algorithm`, `sdd_egm_gb_subsystem_dag`, `sdd_egm_gb_economics`, `sdd_egm_gb_migration`, `sdd_egm_gb_sre`, `sdd_egm_gb_packaging`, `sdd_egm_gb_security`, `sdd_egm_gb_infrastructure`, `sdd_egm_gb_agentic_safety` |
| **Design Goldfish** | 8 | `sdd_egm_gr_zoom_out`, `sdd_egm_gr_comprehension`, `sdd_egm_gr_boundary`, `sdd_egm_gr_hostile_critic`, `sdd_egm_gr_codebase_details`, `sdd_egm_gr_implementation_readiness`, `sdd_egm_gr_operability`, `sdd_egm_gr_conciseness` |
| **Test & Code Goldfish** | 11 | `sdd_egm_code_auditor_authenticity`, `sdd_egm_code_auditor_test_rigor`, `sdd_egm_code_auditor_test_fidelity`, `sdd_egm_code_auditor_test_maintainability`, `sdd_egm_code_auditor_contract_readability`, `sdd_egm_code_auditor_eval_rigor`, `sdd_egm_code_auditor_security`, `sdd_egm_code_auditor_agentic_security`, `sdd_egm_code_auditor_runtime_resilience`, `sdd_egm_code_auditor_general`, `sdd_egm_code_auditor_prompt_governance` |
| **Synthesizers** | 4 | `sdd_egm_synthesizer_architect`, `sdd_egm_synthesizer_review`, `sdd_egm_synthesizer_code_critic`, `sdd_egm_synthesizer_test_audit` |
| **Implementers** | 2 | `sdd_egm_red_implementer`, `sdd_egm_green_implementer` |
| **Remediators** | 2 | `sdd_egm_remediator_architect`, `sdd_egm_remediator_design` |

### Validating Plugin Edits

```bash
# Run the unit tests for the scripts of all three plugins and for the repository layout
python3 -m unittest discover -s tests -t . -v

# Validate the Antigravity plugin: plugin.json, skill frontmatter, and agent definitions
agy plugin validate harnesses/antigravity --strict

# Validate the Claude Code plugin
claude plugin validate harnesses/claude-code/.claude-plugin/plugin.json

# Verify the Codex plugin manifest and marketplace JSON
python3 -m json.tool harnesses/codex/.codex-plugin/plugin.json > /dev/null
python3 -m json.tool .agents/plugins/marketplace.json > /dev/null
```
