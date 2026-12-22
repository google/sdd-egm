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

"""Tests for the agent tool checks in scripts/sdd_egm_concordance_lint.py.

Every plugin under harnesses/ ships its own copy of the linter, which checks
that plugin's tool names. The same tests run against each copy.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

from pathlib import Path
import tempfile
from typing import Sequence
import unittest

from tests import harness_plugins

GOLDFISH = "sdd_egm_code_auditor_example"
SYNTHESIZER = "sdd_egm_synthesizer_example"


def _agent(tools_block: str) -> str:
  """Returns an agent file whose frontmatter holds `tools_block`."""
  return (
      "---\n"
      "# Header comment.\n"
      "name: example\n"
      "model: inherit\n"
      f"{tools_block}"
      "description: Example agent.\n"
      "---\n"
      "\n"
      "# Body\n"
  )


def _block_list(tools: Sequence[str]) -> str:
  """Returns a `tools:` key holding `tools` as a YAML block list."""
  return "tools:\n" + "".join(f"- {tool}\n" for tool in tools)


class _ValidateAgentFrontmatterTests:
  """Tool checks of one plugin's linter. Subclasses name the harness."""

  HARNESS = ""
  # Tools a read-only Goldfish may declare, in the harness's own names.
  READ_ONLY_TOOLS: Sequence[str] = ()
  # A tool that a read-only Goldfish must not declare.
  FORBIDDEN_TOOL = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.lint = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_concordance_lint"
    )

  def test_accepts_read_only_goldfish_block_list(self) -> None:
    text = _agent(_block_list(self.READ_ONLY_TOOLS))
    self.assertEqual(self.lint.validate_agent_frontmatter(text, GOLDFISH), [])

  def test_accepts_exact_synthesizer_perimeter(self) -> None:
    items = "".join(f"  - {t}\n" for t in sorted(self.lint.SYNTHESIZER_TOOLS))
    text = _agent(f"tools:\n{items}")
    self.assertEqual(
        self.lint.validate_agent_frontmatter(text, SYNTHESIZER), []
    )

  def test_rejects_forbidden_goldfish_tool(self) -> None:
    text = _agent(_block_list([self.FORBIDDEN_TOOL, self.READ_ONLY_TOOLS[0]]))
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertEqual(len(errors), 1)
    self.assertIn(self.FORBIDDEN_TOOL, errors[0])

  def test_rejects_flow_list_that_would_hide_a_forbidden_tool(self) -> None:
    text = _agent(
        f"tools: [{self.FORBIDDEN_TOOL}, {self.READ_ONLY_TOOLS[0]}]\n"
    )
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertTrue(errors)
    self.assertIn("block list", errors[0])

  def test_rejects_quoted_item_that_would_hide_a_forbidden_tool(self) -> None:
    quoted = f'"{self.FORBIDDEN_TOOL}"'
    text = _agent(_block_list([quoted, self.READ_ONLY_TOOLS[0]]))
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertTrue(errors)
    self.assertIn(quoted, errors[0])

  def test_rejects_quoted_extra_synthesizer_tool(self) -> None:
    quoted = f'"{self.FORBIDDEN_TOOL}"'
    items = "".join(f"  - {t}\n" for t in sorted(self.lint.SYNTHESIZER_TOOLS))
    text = _agent(f"tools:\n{items}  - {quoted}\n")
    errors = self.lint.validate_agent_frontmatter(text, SYNTHESIZER)
    self.assertTrue(errors)
    self.assertIn(quoted, errors[0])

  def test_rejects_commented_item(self) -> None:
    commented = f"{self.FORBIDDEN_TOOL} # debug only"
    text = _agent(_block_list([commented]))
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertTrue(any(commented in e for e in errors))

  def test_rejects_comment_on_tools_key(self) -> None:
    text = _agent(f"tools: # read-only\n- {self.READ_ONLY_TOOLS[0]}\n")
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertTrue(any("block list" in e for e in errors))

  def test_rejects_missing_tools_key(self) -> None:
    for name in (GOLDFISH, SYNTHESIZER):
      with self.subTest(name=name):
        errors = self.lint.validate_agent_frontmatter(_agent(""), name)
        self.assertIn(f"{name}: Missing tools list.", errors)

  def test_rejects_repeated_tools_key(self) -> None:
    text = _agent(
        _block_list(self.READ_ONLY_TOOLS[:1])
        + _block_list(self.READ_ONLY_TOOLS[1:2])
    )
    errors = self.lint.validate_agent_frontmatter(text, GOLDFISH)
    self.assertIn(f"{GOLDFISH}: tools is declared 2 times.", errors)

  def test_other_agents_need_no_tools_key(self) -> None:
    errors = self.lint.validate_agent_frontmatter(
        _agent(""), "sdd_egm_green_implementer"
    )
    self.assertEqual(errors, [])

  def test_every_shipped_agent_passes(self) -> None:
    agents_dir = harness_plugins.plugin_root(self.HARNESS) / "agents"
    agent_files = sorted(agents_dir.glob("*.md"))
    self.assertTrue(agent_files)
    for agent_file in agent_files:
      with self.subTest(agent=agent_file.stem):
        text = agent_file.read_text(encoding="utf-8")
        self.assertEqual(
            self.lint.validate_agent_frontmatter(text, agent_file.stem), []
        )

  def _write_openspec_tree(self, base: Path) -> Path:
    (base / ".git").mkdir()
    openspec = base / "docs" / "openspec"
    openspec.mkdir(parents=True)
    return openspec

  def test_skips_links_inside_fenced_code_blocks(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      doc = openspec / "notes.md"
      doc.write_text(
          "# Notes\n\n```markdown\n[ghost](missing/file.md)\n```\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(doc), 0)

  def test_prefers_backticked_cut_slug_over_earlier_parenthetical(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      brief = openspec / "architecture_brief.md"
      brief.write_text(
          "# Architecture Brief: Demo\n\n"
          "## 5. Candidate Subsystem Cuts\n"
          "### Cut 1 (Core): `my_cut`\n"
          "* **Target Design:** `docs/openspec/specs/my_cut/design.md`\n"
          "* **Status:** Proposed\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(brief, cut_slug="my_cut"), 0)
      self.assertEqual(self.lint.lint_document(brief, cut_slug="Core"), 1)

  def test_normalized_exempt_planned_path_and_verified_sibling(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      brief = openspec / "architecture_brief.md"
      brief_text = (
          "# Architecture Brief: Demo\n\n## 5. Candidate Subsystem Cuts\n###"
          " Cut: `url_encoder`\n* **Target Design:**"
          " [design](docs/openspec/specs/url_encoder/design.md)\n* **Status:**"
          " Proposed\n"
      )
      brief.write_text(
          brief_text.replace(
              "(docs/openspec/specs/url_encoder/design.md)",
              "(./specs/url_encoder/design.md)",
          )
          + "\nSee [design](docs/openspec/specs/url_encoder/design.md).\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(brief), 0)

      cut_dir = openspec / "specs" / "url_encoder"
      cut_dir.mkdir(parents=True)
      (cut_dir / "design.md").write_text(
          "---\nsdd_cut_archetype: module\nsdd_impl_status: VERIFIED\n---\n",
          encoding="utf-8",
      )
      brief.write_text(
          "# Architecture Brief: Demo\n\n## 5. Candidate Subsystem Cuts\n###"
          " Cut: `url_encoder`\n* **Target Design:**"
          " [missing](docs/openspec/specs/url_encoder/missing.md)\n*"
          " **Status:** Proposed\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(brief), 1)

  def test_structure_validates_brief_dag_and_cinv(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      brief = openspec / "architecture_brief.md"
      valid_brief = (
          "<!--\n"
          "sdd_system: demo_sys\n"
          "sdd_status: HARDENED\n"
          "-->\n\n"
          "# Architecture Brief: Demo\n\n"
          "## 1. Executive Summary\n"
          "### Core Invariants\n"
          "* **CINV-1:** Stay safe.\n\n"
          "## 2. Scope\n\n"
          "## 3. Technical Architecture\n"
          "```mermaid\n"
          "flowchart TD\n"
          "    cut_a --> cut_b\n"
          "```\n\n"
          "## 4. Review Decisions\n\n"
          "## 5. Candidate Subsystem Cuts\n"
          "### Cut: `cut_a`\n"
          "* **Archetype:** `module`\n"
          "* **Status:** Proposed\n"
          "* **Depends on:** None\n"
          "* **Upholds:** CINV-1\n\n"
          "### Cut: `cut_b`\n"
          "* **Archetype:** `infra`\n"
          "* **Status:** Proposed\n"
          "* **Depends on:** `cut_a`\n"
          "* **Upholds:** None\n"
      )
      brief.write_text(valid_brief, encoding="utf-8")
      self.assertEqual(self.lint.lint_document(brief, check_structure=True), 0)

      cyclic = valid_brief.replace(
          "* **Depends on:** None", "* **Depends on:** `cut_b`"
      ).replace(
          "    cut_a --> cut_b", "    cut_a --> cut_b\n    cut_b --> cut_a"
      )
      brief.write_text(cyclic, encoding="utf-8")
      self.assertEqual(self.lint.lint_document(brief, check_structure=True), 1)

      brief.write_text(
          valid_brief.replace("cut_a --> cut_b", "cut_a"), encoding="utf-8"
      )
      self.assertEqual(self.lint.lint_document(brief, check_structure=True), 1)

      bad_cinv = valid_brief.replace(
          "* **Upholds:** CINV-1", "* **Upholds:** CINV-99"
      )
      brief.write_text(bad_cinv, encoding="utf-8")
      self.assertEqual(self.lint.lint_document(brief, check_structure=True), 1)

      bad_arch = valid_brief.replace(
          "* **Archetype:** `module`", "* **Archetype:** `invalid_type`"
      )
      brief.write_text(bad_arch, encoding="utf-8")
      self.assertEqual(self.lint.lint_document(brief, check_structure=True), 1)

  def test_structure_validates_design_tables_and_frontmatter(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      cut_dir = openspec / "specs" / "cut_a"
      cut_dir.mkdir(parents=True)
      design = cut_dir / "design.md"
      valid_design = (
          "---\n"
          "sdd_cut_archetype: module\n"
          "sdd_spec_id: SPEC-cut_a\n"
          "sdd_impl_status: NOT_STARTED\n"
          "---\n\n"
          "# Design: Cut A\n\n"
          "## 4. Implementation Plan & Verification Strategy\n\n"
          "### Subsection 4.1: Deliverable Status\n"
          "| Done | Deliverable | Test Tier |\n"
          "| :--- | :--- | :--- |\n"
          "| [ ] | `src/a.py` | unit |\n\n"
          "### Subsection 4.2: Invariant & Requirement Coverage Table\n"
          "| ID | Primary Verification Tier | Grading Policy |\n"
          "| :--- | :--- | :--- |\n"
          "| G-1 | unit | Deterministic Assertion |\n"
      )
      design.write_text(valid_design, encoding="utf-8")
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 0)

      design.write_text(
          valid_design.replace("| unit |", "| eval |", 1), encoding="utf-8"
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      design.write_text(
          valid_design.replace(
              "| [ ] | `src/a.py` | unit |",
              "| [ ] | `src/a.py` | unit |\n| [ ] | `src/a.py` | unit |",
          ),
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

  def test_skips_links_inside_inline_code_spans_only(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      (openspec / "exists.py").write_text("# ok\n", encoding="utf-8")
      doc = openspec / "notes.md"

      passing_cases = (
          "Reject `@[label](path)` includes.\n",
          "Example: `[ghost](missing.md)` and `` `[also](missing.md)` ``.\n",
          "Escaped backslash: \\\\`[ghost](missing.md)`.\n",
          "Real code-label link: [`exists.py`](exists.py).\n",
      )
      for body in passing_cases:
        with self.subTest(body=body):
          doc.write_text(body, encoding="utf-8")
          self.assertEqual(self.lint.lint_document(doc), 0)

      failing_cases = (
          "Broken code-label link: [`missing.py`](missing.py).\n",
          "Unclosed `tick then [ghost](missing.md).\n",
          "Escaped ticks: \\`[ghost](missing.md)\\`.\n",
          "Backslash inside code: `a\\` [ghost](missing.md).\n",
          "Mixed line: `@[label](path)` and [ghost](missing.md).\n",
      )
      for body in failing_cases:
        with self.subTest(body=body):
          doc.write_text(body, encoding="utf-8")
          self.assertEqual(self.lint.lint_document(doc), 1)

  def test_structure_rejects_unbacked_section_42_tier_and_row_mismatch(
      self,
  ) -> None:
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      cut_dir = openspec / "specs" / "cut_a"
      cut_dir.mkdir(parents=True)
      design = cut_dir / "design.md"
      header = (
          "---\n"
          "sdd_cut_archetype: module\n"
          "sdd_spec_id: SPEC-cut_a\n"
          "sdd_impl_status: NOT_STARTED\n"
          "---\n\n"
          "## 4. Implementation Plan & Verification Strategy\n\n"
      )

      # Section 4.2 declares `unit` while Section 4.1 only has `probe`.
      design.write_text(
          header
          + "### 4.1 Deliverable Status\n"
          + "| Done | Deliverable | Test Tier |\n"
          + "| :--- | :--- | :--- |\n"
          + "| [ ] | `tools/cli.py` | `probe` |\n\n"
          + "### 4.2 Invariant & Requirement Coverage Table\n"
          + "| ID | Primary Verification Tier | Grading Policy |\n"
          + "| :--- | :--- | :--- |\n"
          + "| G-1 | `probe` | Live probe |\n"
          + "| INV-1 | `unit` | Deterministic Assertion |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      # Optional Deliverable column catches per-row tier mismatch even when
      # both `unit` and `probe` appear somewhere in Section 4.1.
      sec41_both = (
          "### 4.1 Deliverable Status\n"
          "| Done | Deliverable | Test Tier |\n"
          "| :--- | :--- | :--- |\n"
          "| [ ] | `tools/validate.py` | `unit` |\n"
          "| [ ] | `tools/cli.py` | `probe` |\n\n"
      )
      sec42_hdr = (
          "### 4.2 Invariant & Requirement Coverage Table\n| ID | Owning"
          " Deliverable | Primary Verification Tier | Grading Policy |\n| :---"
          " | :--- | :--- | :--- |\n"
      )
      design.write_text(
          header
          + sec41_both
          + sec42_hdr
          + "| G-1 | `tools/cli.py` | `probe` | Live probe |\n"
          + "| INV-1 | `tools/cli.py` | `unit` | Deterministic Assertion |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      # Unknown deliverable in Section 4.2 fails.
      design.write_text(
          header
          + sec41_both
          + sec42_hdr
          + "| G-1 | `tools/cli.py` | `probe` | Live probe |\n"
          + "| INV-1 | `tools/missing.py` | `unit` | Deterministic"
          " Assertion |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      # Multi-deliverable row passes when at least one owner matches the tier.
      design.write_text(
          header
          + sec41_both
          + sec42_hdr
          + "| G-1 | `tools/cli.py` | `probe` | Live probe |\n"
          + "| INV-1 | `tools/validate.py`, `tools/cli.py` | `unit` |"
          " Deterministic Assertion |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 0)

  def test_structure_allows_comma_separated_section_41_tiers(self) -> None:
    """Section 4.1 accepts comma-separated tiers while keeping 4.2 strict."""
    with tempfile.TemporaryDirectory() as raw:
      openspec = self._write_openspec_tree(Path(raw).resolve())
      cut_dir = openspec / "specs" / "cut_a"
      cut_dir.mkdir(parents=True)
      design = cut_dir / "design.md"
      header = (
          "---\n"
          "sdd_cut_archetype: module\n"
          "sdd_spec_id: SPEC-cut_a\n"
          "sdd_impl_status: NOT_STARTED\n"
          "---\n\n"
          "## 4. Implementation Plan & Verification Strategy\n\n"
      )
      sec42_hdr = (
          "### 4.2 Invariant & Requirement Coverage Table\n| ID | Owning"
          " Deliverable | Primary Verification Tier | Grading Policy |\n| :---"
          " | :--- | :--- | :--- |\n"
      )
      sec42_unit_probe = (
          sec42_hdr
          + "| G-1 | `tools/digest.py` | `unit` | Deterministic Assertion |\n"
          + "| G-2 | `tools/digest.py` | `probe` | Manual / Live Check |\n"
      )

      # Single deliverable with comma-separated tiers passes in each tick style.
      for cell in ("unit, probe", "`unit, probe`", "`unit`, `probe`"):
        with self.subTest(cell=cell):
          design.write_text(
              header
              + "### 4.1 Deliverable Status\n"
              + "| Done | Deliverable | Test Tier |\n"
              + "| :--- | :--- | :--- |\n"
              + f"| [ ] | `tools/digest.py` | {cell} |\n\n"
              + sec42_unit_probe,
              encoding="utf-8",
          )
          self.assertEqual(
              self.lint.lint_document(design, check_structure=True), 0
          )

      # Single deliverable with `unit, eval` passes when 4.2 covers both.
      design.write_text(
          header
          + "### 4.1 Deliverable Status\n"
          + "| Done | Deliverable | Test Tier |\n"
          + "| :--- | :--- | :--- |\n"
          + "| [ ] | `pkg/router.py` | unit, eval |\n\n"
          + sec42_hdr
          + "| INV-1 | `pkg/router.py` | `unit` | Deterministic Assertion |\n"
          + "| G-1 | `pkg/router.py` | `eval` | LLM-as-a-Judge |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 0)

      # Every tier listed in Section 4.1 must still appear in Section 4.2.
      design.write_text(
          header
          + "### 4.1 Deliverable Status\n"
          + "| Done | Deliverable | Test Tier |\n"
          + "| :--- | :--- | :--- |\n"
          + "| [ ] | `tools/digest.py` | unit, probe |\n\n"
          + sec42_hdr
          + "| G-1 | `tools/digest.py` | `unit` | Deterministic Assertion |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      # Per-row mismatch still fails when a deliverable lacks the row's tier.
      design.write_text(
          header
          + "### 4.1 Deliverable Status\n"
          + "| Done | Deliverable | Test Tier |\n"
          + "| :--- | :--- | :--- |\n"
          + "| [ ] | `tools/digest.py` | unit, probe |\n"
          + "| [ ] | `prompts/sum.md` | eval |\n\n"
          + sec42_unit_probe
          + "| G-3 | `tools/digest.py` | `eval` | LLM-as-a-Judge |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)

      # Empty, sentinel, trailing-comma, unknown, duplicate, and slash cells
      # fail validation.
      for bad_cell in (
          "",
          "none",
          "unit, ",
          "unit, bogus",
          "unit, unit",
          "unit / probe",
      ):
        with self.subTest(bad_cell=bad_cell):
          design.write_text(
              header
              + "### 4.1 Deliverable Status\n"
              + "| Done | Deliverable | Test Tier |\n"
              + "| :--- | :--- | :--- |\n"
              + f"| [ ] | `tools/digest.py` | {bad_cell} |\n\n"
              + sec42_hdr
              + "| G-1 | `tools/digest.py` | `unit` | Deterministic"
              " Assertion |\n",
              encoding="utf-8",
          )
          self.assertEqual(
              self.lint.lint_document(design, check_structure=True), 1
          )

      # Section 4.2 Primary Verification Tier remains a single tier.
      design.write_text(
          header
          + "### 4.1 Deliverable Status\n"
          + "| Done | Deliverable | Test Tier |\n"
          + "| :--- | :--- | :--- |\n"
          + "| [ ] | `tools/digest.py` | unit, probe |\n\n"
          + sec42_hdr
          + "| G-1 | `tools/digest.py` | unit, probe | Manual / Live Check |\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design, check_structure=True), 1)


class AntigravityValidateAgentFrontmatterTest(
    _ValidateAgentFrontmatterTests, unittest.TestCase
):
  HARNESS = "antigravity"
  READ_ONLY_TOOLS = ("grep_search", "send_message", "view_file")
  FORBIDDEN_TOOL = "run_command"


class ClaudeCodeValidateAgentFrontmatterTest(
    _ValidateAgentFrontmatterTests, unittest.TestCase
):
  HARNESS = "claude-code"
  READ_ONLY_TOOLS = ("Glob", "Grep", "Read")
  FORBIDDEN_TOOL = "Bash"


class CodexValidateAgentFrontmatterTest(
    _ValidateAgentFrontmatterTests, unittest.TestCase
):
  HARNESS = "codex"
  READ_ONLY_TOOLS = ("exec_command", "web_search")
  FORBIDDEN_TOOL = "apply_patch"

  def test_lint_document_validates_abs_path_links_inside_docroot(self) -> None:
    with tempfile.TemporaryDirectory() as raw:
      ws = Path(raw).resolve()
      (ws / ".git").mkdir()
      (ws / "src").mkdir()
      target_py = ws / "src" / "widget.py"
      target_py.write_text("x = 1\n", encoding="utf-8")
      spaced_dir = ws / "My Project"
      spaced_dir.mkdir()
      spaced_doc = spaced_dir / "My Report.md"
      spaced_doc.write_text("# Report\n", encoding="utf-8")
      design = ws / "docs" / "openspec" / "specs" / "w" / "design.md"
      design.parent.mkdir(parents=True)

      design.write_text(
          f"See [widget.py]({target_py.as_posix()}),"
          f" [line]({target_py.as_posix()}:12),"
          f" [col]({target_py.as_posix()}:12:4), and"
          f" [My Report.md](<{spaced_doc.as_posix()}:3>).\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design), 0)

      design.write_text(
          f"See [missing.py]({(ws / 'src' / 'missing.py').as_posix()}:12).\n",
          encoding="utf-8",
      )
      self.assertEqual(self.lint.lint_document(design), 1)

      design.write_text("See [outside](</etc/hosts:1>).\n", encoding="utf-8")
      self.assertEqual(self.lint.lint_document(design), 1)


if __name__ == "__main__":
  unittest.main()
