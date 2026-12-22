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

# SDD-EGM for Antigravity

> **Disclaimer:** This is not an officially supported Google product. This project is an experimental prototype provided on an "as-is" basis without dedicated staffing or support.

This folder is the **SDD-EGM** plugin for **Google Antigravity**. SDD-EGM is a spec-driven development plugin that takes a project from initial scoping to tested, reviewed code, with design decisions written down and approved before any code is written.

For what SDD-EGM does and how to work with it, start at the [**main README**](https://github.com/google/sdd-egm/blob/main/README.md).

---

## Install & Setup

| Method | Command |
| :--- | :--- |
| **From GitHub** | `agy plugin install https://github.com/google/sdd-egm/tree/main/harnesses/antigravity` |
| **From a local clone** | `agy plugin install /path/to/sdd-egm/harnesses/antigravity` |
| **Local clone (plugin development)** | `ln -s /path/to/sdd-egm/harnesses/antigravity ~/.gemini/config/plugins/sdd-egm` |

Install the whole folder (not only `skills/`), since the skills dispatch `agents/` and invoke `scripts/`. Validate a local clone with `agy plugin validate /path/to/sdd-egm/harnesses/antigravity`, restart Antigravity, and run `/sdd-egm-guide` to confirm.

### Before Your First Run

* **Rules for code and tests (optional)**: Every build follows SDD-EGM's [**default rules**](https://github.com/google/sdd-egm/blob/main/docs/repo-rules-starter.md) for names, doc comments, tests, and file layout. To change them, copy them into your repository as `AGENTS.md` (or `CLAUDE.md` / `GEMINI.md`, whichever your coding tool reads) and edit them: where your file and the defaults differ, your file wins.
* **Works with `git`, `hg`, `jj`, or plain folders**: `/sdd-egm-build`, `/sdd-egm-code-audit`, and `/sdd-egm-test-audit` detect `git`, Mercurial (`hg`), Jujutsu (`jj`), or non-VCS folders automatically.
* **Host tools**: `python3` for the plugin's own scripts, plus your project's test runner (`pytest`, `go test`, `npm test`, `cargo test`). Container subsystems targeting a `Dockerfile`/`Containerfile` additionally check for `hadolint`, and infrastructure subsystems targeting `*.tf`/`*.tofu` check for `terraform` or `tofu` upfront before starting.
* **Models**: Invoking skills and synthesizers pass `Model` on each launch; agent files omit frontmatter `model:`. When named Gemini models are listed in `invoke_subagent`'s `Model` enum, callers pin 15 heavy reviewers and implementers to `Gemini Neon (XHigh)`, the 4 synthesizers (when `Gemini Neon (XHigh)` is also listed) and 2 remediators to `Gemini Helium (XHigh)`, and 16 lighter reviewers and auditors to `Gemini Helium (High)`. When those named models are not listed, callers fall back to `Model: "inherit"` (19 agents) and `Model: "flash"` (18 agents).

<details>
<summary><strong>Background Goldfish URL Permissions (Optional — avoids fetch prompts during unattended runs)</strong></summary>

Goldfish agents run unattended in the background. Web searches never prompt, whereas fetching a documentation page prompts unless pre-approved (agents stop fetching after the first denied fetch). To allow trusted documentation and package-registry fetches without prompts, add these domains in **Settings > General > Global Permissions** (or `"chat.tools.urls.autoApprove"` in `settings.json`):

```json
{
  "chat.tools.urls.autoApprove": [
    "python.org", "pypa.io", "pypi.org", "pytest.org",
    "npmjs.com", "nodejs.org", "typescriptlang.org", "developer.mozilla.org",
    "go.dev", "rust-lang.org", "crates.io", "docs.rs",
    "endoflife.date", "osv.dev", "nist.gov",
    "ai.google.dev", "cloud.google.com",
    "platform.openai.com", "platform.claude.com",
    "docs.aws.amazon.com", "learn.microsoft.com",
    "arxiv.org", "rfc-editor.org", "ietf.org"
  ]
}
```

Allow specific documentation/registry domains rather than `*`, code forges (`github.com`, `githubusercontent.com`), or multi-tenant hosts (`readthedocs.io`, `run.app`): each allowed domain matches all of its subdomains and becomes reachable from sandboxed terminal commands.
</details>

### Audit Reports

`/sdd-egm-code-audit` and `/sdd-egm-test-audit` write nothing into your repository. Each saves its report in the conversation's artifact folder and its sub-report in the artifact folder of the subagent that wrote it, and links them in chat. Where no artifact folder exists (headless or CLI runs), it prints the report in chat instead.

---

## Commands

| Phase | Command | Purpose |
| :--- | :--- | :--- |
| **1. Architecture (Once per Project)** | `/sdd-egm-architect "<idea>"` | One-at-a-time interview + 3 approved stages producing `docs/openspec/architecture_brief.md` (`DRAFT`) with scope boundaries and ordered subsystem cuts. |
| **1. Architecture (Once per Project)** | `/sdd-egm-architect-review` | 10 goldfish agents stress-test the architectural brief in parallel; after you triage findings in chat, the brief is marked `HARDENED`. |
| **2. Per Subsystem** | `/sdd-egm-draft-and-discuss [<subsystem> \| "<intent>"]` | Designs a planned subsystem from the hardened brief, adds a new one, or designs a standalone feature with no brief (`specs/<subsystem>/design.md`). |
| **2. Per Subsystem** | `/sdd-egm-review [<subsystem> \| <path/to/plan.md>]` | 8 goldfish agents stress-test `design.md` (or any standalone Markdown plan / `/plan` output) before tests are written. |
| **2. Per Subsystem** | `/sdd-egm-build <subsystem>` | Writes failing tests first → 4 test goldfish → locks tests → writes passing code → 7 code goldfish → checks off `[x]` deliverables in the Deliverable Status table of `design.md`. |
| **Standalone (Zero Setup)** | `/sdd-egm-code-audit [path] [--diff] [--focus "<question>"]` | Runs the 7 code goldfish on the code and prompts of a repo, folder, or uncommitted `git`/`hg`/`jj` diff without writing into the repo. |
| **Standalone (Zero Setup)** | `/sdd-egm-test-audit [path] [--diff] [--focus "<question>"]` | Runs the 4 test goldfish on the unit tests and AI evals of a repo, folder, or uncommitted `git`/`hg`/`jj` diff without writing into the repo. |
| **Standalone (Zero Setup)** | `/sdd-egm-guide [query]` | Explains how the plugin and its skills work, shows a live per-subsystem progress table with the next command to run, looks up flags, or runs `doctor` link checks. |

---

## Docs

| What You Need | Where |
| :--- | :--- |
| **Command lookup** | [**Command Cheatsheet**](docs/cheatsheet.md) |
| **Error recovery** | [**Troubleshooting**](docs/troubleshooting.md) |
| **Workflow guides** | [**Developer Workflows**](https://github.com/google/sdd-egm/blob/main/docs/developer-workflows.md) · [**Standalone Audit Guide**](https://github.com/google/sdd-egm/blob/main/docs/audit-guide.md) · [**Guided Builder Playbook**](https://github.com/google/sdd-egm/blob/main/docs/guided-builder.md) |
| **Rules for code and tests** | [**Default Rules and Your Rules File**](https://github.com/google/sdd-egm/blob/main/docs/repo-rules-starter.md) |
| **Schemas and the 29 goldfish** | [**Technical Reference**](https://github.com/google/sdd-egm/blob/main/docs/reference.md) |
| **Slide overview** | [**28-Slide Overview Deck**](https://github.com/google/sdd-egm/blob/main/docs/assets/sdd-egm-overview.pdf) |

---

## Security & License

Licensed under the [Apache License, Version 2.0](https://github.com/google/sdd-egm/blob/main/LICENSE). See [CONTRIBUTING.md](https://github.com/google/sdd-egm/blob/main/CONTRIBUTING.md) for contribution guidelines.

Eligibility for the [Google Open Source Software Vulnerability Rewards Program](https://bughunters.google.com/open-source-security) is determined by the [Google Open Source Software Vulnerability Reward Program Rules](https://bughunters.google.com/about/rules/open-source/google-open-source-software-vulnerability-reward-program-rules).
