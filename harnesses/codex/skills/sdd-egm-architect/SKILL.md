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
name: sdd-egm-architect
disable-model-invocation: true
description: "Forward-engineering system architecture scoping and 3-stage interactive brief drafting. Decomposes multi-subsystem systems into candidate cuts with an acyclic dependency DAG and publishes architecture_brief.md (sdd_status: DRAFT) for $sdd-egm-architect-review. Use when an ambiguous project must be split into several independently testable cuts; for a single self-contained feature or project, use $sdd-egm-draft-and-discuss instead."
---

# $sdd-egm-architect: Forward-Engineering System Architecture & Brief Drafting

**Usage:** `$sdd-egm-architect [system description]` *(or run `/skills` to pick it from the skills menu)*

---

## Overview

The `$sdd-egm-architect` skill governs the forward-engineering system scoping and architectural decomposition phase for the Elephant-Goldfish Spec-Driven Development (SDD-EGM) framework.

It executes a two-phase interactive workflow that separates multi-turn Socratic discovery from 3-stage architectural brief drafting:
* **Phase 1 (Socratic Architecture & Scope Discovery)**: Conducts multi-turn, 1-by-1 Socratic questioning to explore the problem hypothesis, target workflows, functional goals, explicit non-goals (YAGNI), hard constraints, and high-level subsystem decomposition boundaries until explicit developer consensus is reached—before staging `.architecture_brief_draft.md` or requesting stage approval.
* **Phase 2 (3-Stage Architectural Brief Drafting & Stage Approvals)**:
  * **Stage 1 (Intent, Scope & Hard Constraints)**: Stages the agreed problem statement, goals, non-goals, and hard constraints into `.architecture_brief_draft.md` for Stage 1 approval.
  * **Stage 2 (Architecture, Per-Cut Archetypes & Candidate Cuts)**: Establishes candidate subsystem cuts, assigns each cut its own per-cut delivery archetype (`module`, `container_service`, or `infra`), and builds the acyclic dependency DAG for Stage 2 approval.
  * **Stage 3 (Invariants & Synthesis)**: Confirms cross-cut invariants with the developer and presents the complete synthesized architectural brief at Stage 3, publishing canonical `architecture_brief.md` in `sdd_status: DRAFT` and handing off to `$sdd-egm-architect-review`.

Every Phase 2 drafting stage ends at an explicit developer stage approval in chat (Stages 1–3). The orchestrator never enters Phase 2 until Phase 1 Socratic discovery reaches consensus, and never advances to the next stage or publishes the canonical brief without explicit approval. Anything short of explicit approval (questions, partial feedback, requested edits) is treated as a revision request. Always show the content being approved in chat and request stage approval in plain chat rather than via `request_user_input` modal prompts.

Before Phase 1, the Existing State Preflight resolves any earlier brief or working draft with the developer, so prior work is never silently overwritten.

Do not dispatch review subagents, run executive triage, or perform a self-review pass on the brief: independent multi-lens review, triage, and remediation belong to the downstream `$sdd-egm-architect-review` skill.

---

## Tone & Critical Rigor

Challenge assumptions, surface edge cases and trade-offs before agreeing, and lead with risks or gaps rather than praise. Never use validating flattery (*"great"*, *"brilliant"*, *"smart"*, *"spot-on"*, *"perfect"*) or polite apologies (*"I apologize"*, *"I am sorry"*); maintain a clinical, matter-of-fact engineering tone.

---

## Docroot & Plugin Root Discovery

Inspect the workspace directory to resolve the OpenSpec root directory (`{openspec_root}`). In a monorepo or multi-package workspace where a subproject directory `<subproject>` is specified or active, resolve relative to `<subproject>/` (and if the target subproject is ambiguous, ask the developer which directory to use before reading or writing any OpenSpec file):
1. Check if `docs/openspec/` (or `<subproject>/docs/openspec/`) exists on disk.
2. If not, check if `.openspec/` (or `<subproject>/.openspec/`) exists.
3. If neither exists, establish `docs/openspec/` (or `<subproject>/docs/openspec/`) as the default target OpenSpec docroot (`{openspec_root}`).

Resolve `<plugin_root>` by ascending 3 directory levels from the discovered absolute path of this skill file (`<plugin_root>/skills/sdd-egm-architect/SKILL.md`); never substitute files from the user's repository for bundled plugin personas or scripts. Invoke plugin scripts only via absolute paths: `python3 "<plugin_root>/scripts/<script>.py"`.

---

## Existing State Preflight

Before Phase 1, check `{openspec_root}/` for an earlier architectural brief or working draft and resolve it with the developer. Never overwrite, move, or delete `architecture_brief.md` or `.architecture_brief_draft.md` without explicit developer confirmation. If neither file exists, proceed to Phase 1.

1. **Canonical brief exists** (`{openspec_root}/architecture_brief.md`): Report its `sdd_status` and Section 5 cut slugs, then offer the options for its status. If a working draft also exists, the canonical brief is the source of truth.
   * `DRAFT` (or no status and no cut directories under `{openspec_root}/specs/`): offer to (a) revise it, by copying it into `.architecture_brief_draft.md` and resuming at the stage the developer wants to change (earlier stages count as approved), or (b) archive it and start fresh.
   * `HARDENED` (or no status with existing cut directories under `{openspec_root}/specs/`): warn that a new brief starts a new, empty triage log (the current `architecture_triage_log.md` is archived with the brief) and leaves existing `specs/<cut_slug>/` directories unlinked. To add a single cut, recommend `$sdd-egm-draft-and-discuss <new_cut>` instead. Start a new brief only on explicit confirmation, after archiving the current one.
2. **Only a working draft exists** (`{openspec_root}/.architecture_brief_draft.md`): Summarize the sections it contains and ask whether to resume (and from which stage) or discard it and start fresh.
3. **Archiving**: Move `architecture_brief.md`, plus `goldfish_architect_report.md` and `architecture_triage_log.md` if present, into `{openspec_root}/archive/<YYYYMMDD-HHMMSS>/` (or a location the developer names) via `exec_command`. Revising or starting fresh overwrites any leftover `.architecture_brief_draft.md`.

---

## Phase 1: Socratic Architecture & Scope Discovery

Conduct focused, multi-turn 1-by-1 Socratic interviews to align the problem hypothesis, scope boundaries, hard constraints, and high-level decomposition. Transition to Phase 2 and create `{openspec_root}/.architecture_brief_draft.md` only after Phase 1 reaches developer consensus.

### 1.1 Workspace Skim, Single-Question Pacing & Question Format
1. **Workspace Skim**:
   * If the workspace already contains code, first skim the README, the top-level layout, and any existing `{openspec_root}/specs/` directories, and ground questions and later cuts in what already exists. Keep this a skim, not an audit.
2. **Single-Question Socratic Pacing (all phases)**:
   * Ask one high-impact open question per turn, and never bundle several questions into one turn; skip anything the developer has already answered.
   * Pair each question with a concrete recommended answer and its main trade-off. A recommendation is not a decision: record an answer only after the developer confirms it.
   * Record figures such as SLAs, limits, or volumes only when the developer or the codebase supplies them; otherwise write `TBD`.
   * Do **not** ask for a single overarching system delivery archetype in Phase 1 or Stage 1: delivery archetypes belong on each candidate cut in Stage 2.
3. **Question Format (all phases)**:
   * Ask open-ended discovery questions, figures, and all Stage 1–3 approvals in plain chat.
   * Use `request_user_input` (when available in the active Codex mode; otherwise ask one plain-text question in chat and wait for the answer) only when resolving a discrete architectural trade-off among 2–3 mutually exclusive design choices—never to prompt for Stage 1–3 approval or multi-select checklists.
   * When `request_user_input` is used for a discrete design choice (or when asking the equivalent single plain-text question in chat if `request_user_input` is unavailable), carry one question (`header` <= 12 chars) stating what is being decided, provide 2–3 mutually exclusive options with the recommended option first and its 1–5 word `label` suffixed with `(Recommended)`, and give each option a short one-sentence `description` of its primary trade-off (for example: `label: "SQLite local index (Recommended)"`, `description: "Zero external infrastructure; single-node write concurrency."` vs. `label: "PostgreSQL store"`, `description: "Concurrent multi-worker writes; requires managed database provisioning."`). Never use bare labels such as `Yes`, `Approve`, or `Option A`, and never offer invented numbers as options.
4. **Socratic Discovery Topics**:
   * Elicit across conversational turns:
     - The core problem hypothesis, target users/callers, operational SLAs, and system boundaries.
     - Functional goals and explicit non-goals (YAGNI).
     - Hard constraints the system must respect (security, data handling, consistency, latency, or compliance requirements); they seed the Stage 3 invariants.
     - High-level subsystem boundaries and candidate cut responsibilities.

---

## Phase 2: Staged Architectural Brief Drafting & Stage Approvals

**Draft Writes**: Once Phase 1 consensus is reached, create `{openspec_root}/.architecture_brief_draft.md` and revise it with targeted edits. The draft uses the same sections as the canonical brief template in Stage 3.

### Stage 1: Intent, Scope & Hard Constraints

1. **Ephemeral Draft Staging**:
   * Write the frontmatter (`sdd_system` as a snake_case system slug and `sdd_status: DRAFT`), Section 1 (problem hypothesis and core tenets), and Section 2 (goals, non-goals, and a `Constraints` list of the hard constraints confirmed during Phase 1) to `{openspec_root}/.architecture_brief_draft.md`.
   * Staging in `.architecture_brief_draft.md` ensures that uncommitted progress is durably preserved across conversational turns and prevents ephemeral state loss; the Existing State Preflight resumes from it after an interruption.
2. **Stage 1 Approval (Intent, Scope & Constraints)**:
   * Present the Stage 1 summary in chat (problem hypothesis, core tenets, goals, explicit non-goals, and hard constraints), request explicit approval in plain chat to advance to Stage 2, and halt.
   * Do not begin Stage 2 until the developer explicitly approves. On revision requests, update the draft and present Stage 1 again.

---

### Stage 2: Architecture, Per-Cut Archetypes & Candidate Cuts

1. **Modular Subsystem Cut Formulation (Single-SUT Purity & Per-Cut Archetypes)**:
   * Decompose the architecture into cohesive candidate subsystem cuts where each cut represents a single System Under Test (SUT).
   * The number and size of cuts is the developer's call. When proposing a decomposition, state the trade-off: each cut gets its own design → review → build cycle, so more cuts mean more cycles, while fewer cuts mean larger designs and reviews.
   * If the project fits in a single cut, mention that `$sdd-egm-draft-and-discuss "<intent>"` can skip the brief; continue with the brief unless the developer chooses that route.
   * Assign each cut a specific per-cut archetype (`Archetype:` in Section 5) and confirm all proposed cut archetypes with the developer in the Stage 2 table:
     - `module`: Code modules, libraries, CLIs, web/API handlers without Docker, data pipelines, and AI agent/prompt workflows (most cuts in a project—including internal cuts inside a larger service or cloud app—belong here so they are not forced through `Dockerfile`, `SIGTERM`, or health-probe checks downstream).
     - `container_service`: A containerized long-running server/daemon entrypoint packaged with a `Dockerfile`/`Containerfile` and requiring `/healthz` + `/readyz` probes and `SIGTERM` draining.
     - `infra`: Declarative cloud infrastructure and IaC provisioning cuts (Terraform, OpenTofu, CloudFormation), decoupled from application logic.
   * Assign each cut a clean semantic slug (`<cut_slug>`; downstream skills call it `<subsystem_id>`). Slugs MUST be lowercase snake_case (`^[a-z0-9]+(_[a-z0-9]+)*$`); they become `specs/<cut_slug>/` directory names. Do not reuse a directory name that already exists under `{openspec_root}/specs/` unless the cut is that same subsystem.
2. **Directed Acyclic Graph (DAG)**:
   * Ensure subsystem dependencies form an acyclic directed graph.
   * Declare cuts in Section 5 in build order, so every `Depends on:` entry names a cut declared above it; this ordering guarantees the graph has no cycles.
   * Construct the Section 3 Mermaid flowchart (`flowchart TD`) illustrating cut nodes and prerequisite edges:
     - Use each cut slug as its Mermaid node ID; node labels are free text.
     - Draw each edge from the prerequisite to the cut that depends on it (`<prerequisite_slug> --> <dependent_slug>`), so the edges mirror every cut's `Depends on:` list exactly.
3. **Section 5 Candidate Cut Definitions**:
   * Render every candidate cut in exactly this format. `$sdd-egm-architect-review`, `scripts/sdd_egm_concordance_lint.py`, and `$sdd-egm-guide` parse it verbatim, so keep the `### Cut:` heading with the backticked slug, the `* **Label:**` bullets, and the label names unchanged:
     ```markdown
     ### Cut: `<cut_slug>`
     * **Target Design:** `{openspec_root}/specs/<cut_slug>/design.md`
     * **Core Role:** <single-sentence functional responsibility>
     * **Archetype:** `<module | container_service | infra>`
     * **Status:** Proposed
     * **Depends on:** <backticked prerequisite cut slugs, comma-separated, or None>
     * **Data Boundaries:** <what crosses this cut's boundary: calls, events, files, or data shapes, not full schemas>
     * **Key Capabilities:**
       * <capability>
     * **Verification Invariant:** <testable acceptance criteria grounded in Single-SUT Purity>
     * **Upholds:** <Section 1 `CINV-` IDs this cut must satisfy, or None; filled in Stage 3>
     ```
   * Write `Target Design:` as a backticked path, not a markdown link: the design file does not exist yet.
4. **Ephemeral Draft Staging**:
   * Write Section 3 (Mermaid DAG) and Section 5 (Candidate Cuts) to the draft, and update Section 2 if the decomposition changed scope.
5. **Stage 2 Approval (Candidate Cuts, Archetypes & DAG)**:
   * Present in chat one table row per candidate cut (slug, per-cut `Archetype:`, Core Role, `Depends on:`, and what crosses its boundary per `Data Boundaries:`), followed by the Section 3 Mermaid DAG.
   * Request explicit approval in plain chat to advance to Stage 3, and halt.
   * Do not begin Stage 3 until the developer explicitly approves. On revision requests, update the draft and present Stage 2 again.

---

### Stage 3: Invariants & Synthesis

1. **Cross-Cut Invariant Confirmation**:
   * Derive candidate invariants from the Stage 1 hard constraints and the approved cuts. An invariant is a rule that must hold across cuts and that a test or check can falsify (e.g., "Requests rejected by the rate limiter never reach the handler"). Acceptance criteria for a single cut belong in that cut's `Verification Invariant` field instead.
   * For each candidate, state the rule, why it matters, how it will be checked, and which cuts it applies to. Consider correctness, security, concurrency, and performance, but omit any category that does not apply; never add an invariant only to cover a category.
   * Use numeric thresholds only when the developer supplied them; never invent figures.
   * Present the candidates together in one message and ask the developer to accept, edit, or drop each one. Record only accepted invariants in the draft under `### Core Invariants` in Section 1, numbered `CINV-1`, `CINV-2`, ... (the `CINV-` prefix keeps cross-cut invariants distinct from the per-design `INV-` numbers used downstream). If none are accepted, write `None.` under the heading.
   * List each accepted invariant's ID on the `Upholds:` line of every cut it applies to. Leave `None` on cuts no invariant applies to.
   * If an accepted invariant requires adding, splitting, merging, or re-ordering cuts, update Sections 3 and 5 of the draft and present Stage 2 again before continuing.
2. **Stage 3 Approval (Synthesized Draft Review)**:
   * Present the complete synthesized architectural brief in chat, request explicit approval in plain chat to publish `architecture_brief.md` (`sdd_status: DRAFT`), and halt.
   * Support multi-turn interactive refinements until the developer gives explicit approval. On revision requests, update the draft and present Stage 3 again.
3. **Canonical Brief Publication**:
   * Upon explicit developer approval, publish the canonical architectural brief to `{openspec_root}/architecture_brief.md` as a plain workspace file. If the file already exists, overwrite it only when the Existing State Preflight authorized replacing it.
   * The canonical brief MUST declare `sdd_system` and `sdd_status: DRAFT` in its frontmatter, and each Section 5 cut MUST declare its own `* **Archetype:**`:
     ````markdown
     <!--
     sdd_system: <system_slug>
     sdd_status: DRAFT
     -->

     # Architecture Brief: <System Title>

     ## 1. Executive Summary & Core Tenets
     <Core hypothesis and tenets>

     ### Core Invariants
     * **CINV-1:** <rule>. *Why:* <reason>. *Checked by:* <test or check>. *Applies to:* `<cut_slug>`, ...

     ## 2. Scope Boundaries (Goals vs. Non-Goals)
     <Goals, non-goals, and constraints>

     ## 3. Technical Architecture & Infrastructure
     ```mermaid
     flowchart TD
         <prerequisite_slug> --> <dependent_slug>
     ```

     ## 4. Review Decisions

     Triage decisions from the architecture review are recorded in [`architecture_triage_log.md`](architecture_triage_log.md).

     ## 5. Candidate Subsystem Cuts
     <One `### Cut:` block per cut, in the exact Stage 2 format>
     ````
   * Section 4 only links to the triage log, the file where `$sdd-egm-architect-review` records triage decisions: in a new brief, write it exactly as shown. When revising an existing brief, carry its Section 4 forward unchanged. Cross-cut invariants belong in Section 1, not Section 4.
   * After publishing, run `python3 "<plugin_root>/scripts/sdd_egm_triage_log.py" --brief "{openspec_root}/architecture_brief.md"`. It creates `{openspec_root}/architecture_triage_log.md` if it is missing, and moves any decision rows that a brief from an earlier plugin version carried in Section 4 into that file. Never write decision rows into the brief yourself.
   * Verify the published file before handing off:
     - Run `python3 "<plugin_root>/scripts/sdd_egm_concordance_lint.py" --target "{openspec_root}/architecture_brief.md" --structure` and fix any reported error; it rejects cut headings it cannot parse and checks frontmatter, Section 3 Mermaid edges, Section 5 dependencies, and `Upholds:` invariants.
     - Re-read the file and confirm that `sdd_system` and `sdd_status: DRAFT` are present in the frontmatter, every cut in Section 5 declares a valid `* **Archetype:**` (`module`, `container_service`, or `infra`), every cut appears as a Mermaid node, every `Depends on:` entry names a cut declared above it, and every `Upholds:` ID exists in Section 1.
4. **Downstream Handoff**:
   * Conclude the session by outputting the next slash command link to launch the dedicated review swarm:
     ```markdown
     `$sdd-egm-architect-review`
     ```
