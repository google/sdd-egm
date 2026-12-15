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

"""Tests for scripts/sdd_egm_workspace_status.py across all harnesses.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests import harness_plugins

_VALID_DESIGN_TEMPLATE = """---
sdd_subsystem_id: {slug}
sdd_cut_archetype: module
sdd_impl_status: {impl_status}
sdd_status: FINAL
---

# Design: {slug}

## 1. Architecture & Invariants
* `CINV-1`: Deterministic behavior.

## 2. Interface Contracts
Public API.

## 3. Data Model & Configuration
None.

## 4. Implementation Plan & Verification Strategy

### 4.1 Deliverable Scope & Test Tiers

| Deliverable | Test Tier |
| :--- | :--- |
| `src/{slug}.py` | `unit` |

### 4.2 Verification Matrix

| Scope / Invariant | Requirement | Test Tier | Test File / Probe | Grading Method |
| :--- | :--- | :--- | :--- | :--- |
| Core behavior (`CINV-1`) | Works cleanly | `unit` | `tests/test_{slug}.py` | `Deterministic` |

### 4.3 Offline Verification Plan
* Run unit tests.

## 5. Risks & Mitigations
None.
"""


def _write_brief(
    docroot: Path,
    frontmatter: str,
    cuts_block: str,
    mermaid_block: str = "flowchart TD\n  cut_a --> cut_b",
) -> Path:
  docroot.mkdir(parents=True, exist_ok=True)
  fm = f"---\nsdd_system: demo\n{frontmatter}\n---\n\n" if frontmatter else ""
  text = (
      f"{fm}# Architecture Brief\n\n"
      "## 1. Executive Summary & Core Tenets\n"
      "* `CINV-1`: Always validate inputs.\n\n"
      "## 2. Scope Boundaries\nIn scope.\n\n"
      "## 3. Architectural Blueprint\n"
      f"```mermaid\n{mermaid_block}\n```\n\n"
      "## 4. Review Decisions\nDecisions log.\n\n"
      "## 5. Candidate Subsystem Cuts\n\n"
      f"{cuts_block}\n"
  )
  brief_path = docroot / "architecture_brief.md"
  brief_path.write_text(text, encoding="utf-8")
  return brief_path


def _write_cut_design(
    docroot: Path,
    slug: str,
    impl_status: str = "NOT_STARTED",
    review_verdict: str = "PASSED",
    depends_on: str = "",
) -> Path:
  cut_dir = docroot / "specs" / slug
  cut_dir.mkdir(parents=True, exist_ok=True)
  text = _VALID_DESIGN_TEMPLATE.format(slug=slug, impl_status=impl_status)
  if depends_on:
    text = text.replace(
        "sdd_status: FINAL\n---",
        f"sdd_status: FINAL\nsdd_depends_on: {depends_on}\n---",
    )
  design_path = cut_dir / "design.md"
  design_path.write_text(text, encoding="utf-8")
  if review_verdict:
    (cut_dir / "goldfish_review_report.md").write_text(
        f"---\nsdd_review_verdict: {review_verdict}\n---\n# Review\n",
        encoding="utf-8",
    )
  return design_path


class _WorkspaceStatusTests:
  """Status and health checks for one harness's sdd_egm_workspace_status.py."""

  HARNESS = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.ws_status = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_workspace_status"
    )
    cls.script_path = (
        harness_plugins.plugin_root(cls.HARNESS)
        / "scripts"
        / "sdd_egm_workspace_status.py"
    )

  def setUp(self) -> None:
    super().setUp()
    self._dir = tempfile.TemporaryDirectory()
    self.addCleanup(self._dir.cleanup)
    self.root = Path(self._dir.name)
    self.docroot = self.root / "docs" / "openspec"

  def test_greenfield_zero_state(self) -> None:
    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["state"], "GREENFIELD_ZERO_STATE")
    text = self.ws_status.format_status_text(payload)
    self.assertIn('/sdd-egm-architect "<idea>"', text)
    self.assertIn('/sdd-egm-draft-and-discuss "<intent>"', text)

  def test_standalone_spec_suite_with_missing_dependency_warning(self) -> None:
    _write_cut_design(
        self.docroot, "beta", impl_status="NOT_STARTED", depends_on="ghost_cut"
    )
    draft_dir = self.docroot / "specs" / "alpha"
    draft_dir.mkdir(parents=True, exist_ok=True)
    (draft_dir / ".design_draft.md").write_text(
        "---\nsdd_cut_archetype: cli\n---\n", encoding="utf-8"
    )

    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["state"], "STANDALONE_SPEC_SUITE")
    self.assertTrue(
        any("MISSING_DEPENDENCY: ghost_cut" in w for w in payload["warnings"])
    )
    self.assertEqual(payload["cuts"][0]["slug"], "beta")
    self.assertEqual(payload["cuts"][0]["next_command"], "/sdd-egm-build beta")
    self.assertEqual(payload["cuts"][1]["slug"], "alpha")
    self.assertEqual(
        payload["cuts"][1]["next_command"], "/sdd-egm-draft-and-discuss alpha"
    )

  def test_misspelled_frontmatter_is_inconsistent(self) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: DARFT",
        "### Cut: `cut_a`\n* **Archetype:** `module`",
        "flowchart TD\n  cut_a",
    )
    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["state"], "WORKSPACE_INCONSISTENT")
    self.assertEqual(payload["next_recommendations"], [])
    text = self.ws_status.format_status_text(payload)
    self.assertIn("Suppressed", text)

  def test_three_tier_fallback_without_sdd_status(self) -> None:
    _write_brief(
        self.docroot,
        "",
        "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:** None\n*"
        " **Upholds:** `CINV-1`\n",
        "flowchart TD\n  cut_a",
    )
    _write_cut_design(self.docroot, "cut_a", impl_status="NOT_STARTED")
    code, t1 = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(t1["state"], "BRIEF_HARDENED_INFERRED")
    self.assertEqual(t1["next_recommendations"], ["/sdd-egm-build cut_a"])

    (self.docroot / "specs" / "cut_a" / "design.md").unlink()
    code, t2 = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(t2["state"], "BRIEF_DRAFT_INFERRED")
    self.assertEqual(t2["next_recommendations"], ["/sdd-egm-architect-review"])

    _write_brief(self.docroot, "", "No cuts yet.", "flowchart TD\n  start")
    code, t3 = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(t3["state"], "WORKSPACE_INCONSISTENT")
    self.assertEqual(t3["next_recommendations"], ["/sdd-egm-architect"])

  def test_eval_pending_unblocks_downstream_cuts_and_surfaces_adhoc_cut(
      self,
  ) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        (
            "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:**"
            " None\n* **Upholds:** `CINV-1`\n\n### Cut: `cut_b`\n*"
            " **Archetype:** `module`\n* **Depends on:** `cut_a`\n*"
            " **Upholds:** `CINV-1`\n"
        ),
    )
    _write_cut_design(self.docroot, "cut_a", impl_status="EVAL_PENDING")
    _write_cut_design(self.docroot, "cut_b", impl_status="NOT_STARTED")
    _write_cut_design(self.docroot, "side_adhoc", impl_status="VERIFIED")

    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["state"], "BRIEF_HARDENED")
    self.assertEqual(payload["cuts"][0]["built"], "[EVAL_PEND]")
    self.assertEqual(payload["cuts"][1]["next_command"], "/sdd-egm-build cut_b")
    self.assertEqual(payload["next_recommendations"], ["/sdd-egm-build cut_b"])
    self.assertEqual([c["slug"] for c in payload["adhoc_cuts"]], ["side_adhoc"])
    text = self.ws_status.format_status_text(payload)
    self.assertIn("## Ad-Hoc / In-Progress Standalone Cuts", text)

  def test_deadlock_cycle_detection_suppresses_recommendations(self) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        (
            "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:**"
            " `cut_b`\n* **Upholds:** `CINV-1`\n\n### Cut: `cut_b`\n*"
            " **Archetype:** `module`\n* **Depends on:** `cut_a`\n*"
            " **Upholds:** `CINV-1`\n"
        ),
    )
    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["deadlock_cycle"], ["cut_a", "cut_b"])
    self.assertEqual(payload["next_recommendations"], [])
    self.assertTrue(any("DEADLOCK_CYCLE" in w for w in payload["warnings"]))

  def test_legacy_status_approved_without_review_report_stays_proposed(
      self,
  ) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:** None\n*"
        " **Upholds:** `CINV-1`\n",
        "flowchart TD\n  cut_a",
    )
    design_path = _write_cut_design(
        self.docroot, "cut_a", impl_status="NOT_STARTED", review_verdict=""
    )
    design_path.write_text(
        design_path.read_text(encoding="utf-8") + "\nStatus: Approved\n",
        encoding="utf-8",
    )
    code, payload = self.ws_status.compute_status(self.docroot)
    self.assertEqual(code, 0)
    self.assertEqual(payload["cuts"][0]["design"], "[PROPOSED]")

  def test_missing_docroot_exits_2(self) -> None:
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
      code = self.ws_status.main(
          ["--mode", "health", "--docroot", str(self.docroot)]
      )
    self.assertEqual(code, 2)
    self.assertIn("not found", err.getvalue())

  def test_clean_pass_banner_and_intentional_eval_pending_lock(self) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:** None\n*"
        " **Upholds:** `CINV-1`\n",
        "flowchart TD\n  cut_a",
    )
    _write_cut_design(self.docroot, "cut_a", impl_status="EVAL_PENDING")
    (self.root / ".test_lock.json").write_text("{}", encoding="utf-8")

    code, payload = self.ws_status.compute_health(self.docroot, self.root)
    self.assertEqual(code, 0, payload)
    self.assertEqual(payload["status"], "PASS")
    self.assertEqual(len(payload["intentional_eval_pending_locks"]), 1)
    text = self.ws_status.format_health_text(payload)
    self.assertIn(self.ws_status.CLEAN_HEALTH_BANNER, text)

  def test_stale_lock_orphan_draft_and_broken_link_detection(self) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:** None\n*"
        " **Upholds:** `CINV-1`\n",
        "flowchart TD\n  cut_a",
    )
    design_path = _write_cut_design(
        self.docroot, "cut_a", impl_status="VERIFIED"
    )
    design_path.write_text(
        design_path.read_text(encoding="utf-8")
        + "\nSee [missing](missing_file.py).\n",
        encoding="utf-8",
    )
    (self.docroot / ".architecture_brief_draft.md").write_text(
        "# Draft\n", encoding="utf-8"
    )
    orphan = self.docroot / "specs" / "orphan_cut"
    orphan.mkdir(parents=True, exist_ok=True)
    (orphan / ".design_draft.md").write_text("# Draft\n", encoding="utf-8")
    (self.root / ".test_lock.json").write_text("{}", encoding="utf-8")

    code, payload = self.ws_status.compute_health(self.docroot, self.root)
    self.assertEqual(code, 1)
    self.assertEqual(payload["status"], "FAIL")
    self.assertEqual(len(payload["orphaned_directories"]), 1)
    self.assertEqual(len(payload["unpromoted_drafts"]), 2)
    self.assertTrue(payload["broken_cross_references"])
    self.assertEqual(len(payload["stale_test_locks"]), 1)
    self.assertTrue(any("unlock" in r for r in payload["remediations"]))

  def test_standalone_script_invocation_json(self) -> None:
    _write_brief(
        self.docroot,
        "sdd_status: HARDENED",
        "### Cut: `cut_a`\n* **Archetype:** `module`\n* **Depends on:** None\n*"
        " **Upholds:** `CINV-1`\n",
        "flowchart TD\n  cut_a",
    )
    _write_cut_design(self.docroot, "cut_a", impl_status="VERIFIED")
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(self.script_path),
            "--mode",
            "health",
            "--docroot",
            str(self.docroot),
            "--workspace-root",
            str(self.root),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    self.assertEqual(proc.returncode, 0, proc.stderr)
    data = json.loads(proc.stdout)
    self.assertEqual(data["status"], "PASS")


class AntigravityWorkspaceStatusTest(_WorkspaceStatusTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeWorkspaceStatusTest(_WorkspaceStatusTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexWorkspaceStatusTest(_WorkspaceStatusTests, unittest.TestCase):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
