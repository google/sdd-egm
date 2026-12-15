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

"""Tests for scripts/sdd_egm_triage_log.py.

Every plugin under harnesses/ ships its own copy of the script. The same tests
run against each copy.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests import harness_plugins

_ROW_1 = (
    "| RSK-001 | MAJOR | Unbounded directory walk | `sdd_egm_gb_sre` |"
    " ACCEPTED | Prune `.git` during link checks. |"
)
_ROW_2 = (
    "| RSK-002 | MAJOR | Missing output cap | `sdd_egm_gb_economics` |"
    " [DEFERRED_TO_CUT: runner] | Clamp output to 32 KB. |"
)

_HEAD = (
    "<!--\n"
    "sdd_system: demo\n"
    "sdd_status: DRAFT\n"
    "-->\n"
    "\n"
    "# Architecture Brief: Demo System\n"
    "\n"
    "## 1. Executive Summary & Core Tenets\n"
    "Summary.\n"
    "\n"
    "## 2. Scope Boundaries (Goals vs. Non-Goals)\n"
    "Scope.\n"
    "\n"
    "## 3. Technical Architecture & Infrastructure\n"
    "Graph.\n"
    "\n"
)
_TAIL = (
    "## 5. Candidate Subsystem Cuts\n"
    "\n"
    "### Cut: `runner`\n"
    "* **Target Design:** `docs/openspec/specs/runner/design.md`\n"
    "* **Status:** Proposed\n"
)


class _PluginScripts:
  """Loads the scripts of one plugin. Subclasses name the harness."""

  HARNESS = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.triage_log = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_triage_log"
    )
    cls.lint = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_concordance_lint"
    )
    cls.old_section_4 = (
        "## 4. Triage Decision Log & Invariant Registry\n"
        "\n"
        f"{cls.triage_log.TABLE_HEADER}\n"
        f"{cls.triage_log.TABLE_SEPARATOR}\n"
        f"{_ROW_1}\n"
        f"{_ROW_2}\n"
        "\n"
        "---\n"
        "\n"
    )
    cls.new_section_4 = (
        f"{cls.triage_log.SECTION_HEADING}\n\n{cls.triage_log.POINTER}\n\n"
    )
    cls.old_brief = _HEAD + cls.old_section_4 + _TAIL
    cls.new_brief = _HEAD + cls.new_section_4 + _TAIL


class _TriageLogTests(_PluginScripts):
  """Tests of the triage-log script on temporary briefs."""

  def setUp(self) -> None:
    super().setUp()
    self._dir = tempfile.TemporaryDirectory()
    self.addCleanup(self._dir.cleanup)
    self.root = Path(self._dir.name)
    self.brief = self.root / "architecture_brief.md"
    self.log = self.root / self.triage_log.LOG_NAME

  def _rows(self) -> list[str]:
    return [
        line
        for line in self.log.read_text(encoding="utf-8").splitlines()
        if line.startswith("| RSK-")
    ]

  def test_creates_an_empty_log_for_a_new_brief(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(messages, [f"Create {self.triage_log.LOG_NAME}."])
    self.assertEqual(self.brief.read_text(encoding="utf-8"), self.new_brief)
    log = self.log.read_text(encoding="utf-8")
    self.assertTrue(log.startswith("# Architecture Triage Log: Demo System\n"))
    self.assertTrue(
        log.endswith(
            f"{self.triage_log.TABLE_HEADER}\n{self.triage_log.TABLE_SEPARATOR}\n"
        )
    )
    self.assertEqual(self._rows(), [])

  def test_moves_rows_out_of_an_older_brief(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    code, _ = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2])
    brief = self.brief.read_text(encoding="utf-8")
    self.assertEqual(
        brief,
        _HEAD + self.new_section_4 + "---\n\n" + _TAIL,
    )
    self.assertNotIn("RSK-001", brief)

  def test_second_run_changes_nothing(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    brief = self.brief.read_text(encoding="utf-8")
    log = self.log.read_text(encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual((code, messages), (0, []))
    self.assertEqual(self.brief.read_text(encoding="utf-8"), brief)
    self.assertEqual(self.log.read_text(encoding="utf-8"), log)

  def test_check_reports_and_writes_nothing(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief, check=True)
    self.assertEqual(code, 1)
    self.assertEqual(len(messages), 3)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), self.old_brief)
    self.assertFalse(self.log.exists())

  def test_check_passes_on_the_current_layout(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    self.assertEqual(self.triage_log.sync(self.brief, check=True), (0, []))

  def test_skips_rows_the_log_already_has(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    self.log.write_text(
        self.triage_log.new_log_text(self.old_brief) + _ROW_1 + "\n", encoding="utf-8"
    )
    code, _ = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2])

  def test_keeps_rows_added_to_the_log_later(self) -> None:
    later = "| RSK-009 | NIT | Later | `lens` | REJECTED | Kept as is. |"
    self.brief.write_text(self.old_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    with self.log.open("a", encoding="utf-8") as log:
      log.write(later + "\n")
    self.assertEqual(self.triage_log.sync(self.brief), (0, []))
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2, later])

  def test_adds_a_table_to_a_log_that_has_none(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    self.log.write_text("# Notes\n\nHand-written.\n", encoding="utf-8")
    self.triage_log.sync(self.brief)
    log = self.log.read_text(encoding="utf-8")
    self.assertTrue(log.startswith("# Notes\n\nHand-written.\n"))
    self.assertIn(self.triage_log.TABLE_HEADER, log)
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2])

  def test_brief_without_section_4_is_left_unchanged(self) -> None:
    text = _HEAD + _TAIL
    self.brief.write_text(text, encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), text)
    self.assertTrue(self.log.exists())
    self.assertIn("has no Section 4", messages[-1])

  def test_section_4_at_the_end_of_the_brief(self) -> None:
    self.brief.write_text(
        _HEAD + self.old_section_4.replace("\n---\n\n", ""), encoding="utf-8"
    )
    self.triage_log.sync(self.brief)
    self.assertEqual(
        self.brief.read_text(encoding="utf-8"),
        _HEAD + f"{self.triage_log.SECTION_HEADING}\n\n{self.triage_log.POINTER}\n",
    )
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2])

  def test_reworded_pointer_is_replaced_not_duplicated(self) -> None:
    reworded = f"See [the log]({self.triage_log.LOG_NAME}) for decisions."
    self.brief.write_text(
        self.new_brief.replace(self.triage_log.POINTER, reworded), encoding="utf-8"
    )
    self.triage_log.sync(self.brief)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), self.new_brief)

  def test_other_text_in_section_4_is_kept(self) -> None:
    note = "Decisions before 2026 were made by the platform council."
    self.brief.write_text(
        self.old_brief.replace("\n---\n\n", f"\n{note}\n\n"), encoding="utf-8"
    )
    self.triage_log.sync(self.brief)
    self.assertEqual(
        self.brief.read_text(encoding="utf-8"),
        _HEAD + self.new_section_4 + f"{note}\n\n" + _TAIL,
    )
    self.assertEqual(self._rows(), [_ROW_1, _ROW_2])

  def test_wrapped_table_stays_in_the_brief_untouched(self) -> None:
    wrapped = (
        "| ID      | Severity | Hazard        | Lens     | Disposition       |"
        " Safeguard    |\n"
        "| :------ | :------- | :------------ | :------- | :---------------- |"
        " :----------- |\n"
        "| RSK-001 | Blocker  | Post-approval | Security | [DEFERRED_TO_CUT: |"
        " Enforce      |\n"
        ":         :          : page edits    :          : runner]           :"
        " content hash :\n"
    )
    old_section = "## 4. Triage Decision Log & Invariant Registry\n\n" + wrapped
    self.brief.write_text(_HEAD + old_section + "\n" + _TAIL, encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(
        self.brief.read_text(encoding="utf-8"),
        _HEAD + self.new_section_4 + wrapped + "\n" + _TAIL,
    )
    self.assertEqual(self._rows(), [])
    self.assertIn("Left 1 table(s)", messages[-1])
    self.assertEqual(self.triage_log.sync(self.brief), (0, []))

  def test_table_of_another_width_stays_in_the_brief(self) -> None:
    narrow = (
        "| ID | Decision |\n"
        "| :--- | :--- |\n"
        "| SETTLED-01 | Digests stay in the document store. |\n"
    )
    old_section = "## 4. Decision Log\n\n" + narrow
    self.brief.write_text(_HEAD + old_section + "\n" + _TAIL, encoding="utf-8")
    self.triage_log.sync(self.brief)
    self.assertEqual(
        self.brief.read_text(encoding="utf-8"),
        _HEAD + self.new_section_4 + narrow + "\n" + _TAIL,
    )
    self.assertEqual(self._rows(), [])

  def test_header_with_other_names_is_not_moved_as_a_row(self) -> None:
    settled = (
        "| SETTLED-17 | Settled | Reads through the access list |"
        " Developer decision | SETTLED | Read access only. |"
    )
    old_section = (
        "## 4. Review Decision Log\n\n"
        "| ID | Severity | Hazard | Lens | Disposition | Safeguard |\n"
        "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
        f"{settled}\n\n"
    )
    self.brief.write_text(_HEAD + old_section + _TAIL, encoding="utf-8")
    self.triage_log.sync(self.brief)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), self.new_brief)
    log_rows = [
        line
        for line in self.log.read_text(encoding="utf-8").splitlines()
        if line.startswith("| ") and not line.startswith("| :")
    ]
    self.assertEqual(log_rows, [self.triage_log.TABLE_HEADER, settled])

  def test_rows_without_a_header_are_moved(self) -> None:
    old_section = f"## 4. Triage Decision Log\n{_ROW_1}\n\n"
    self.brief.write_text(_HEAD + old_section + _TAIL, encoding="utf-8")
    self.triage_log.sync(self.brief)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), self.new_brief)
    self.assertEqual(self._rows(), [_ROW_1])

  def test_section_4_about_something_else_is_left_untouched(self) -> None:
    text = (
        _HEAD
        + "## 4. Data Model\n\n| Table | Key |\n| :--- | :--- |\n"
        "| users | id |\n\n"
        + _TAIL
    )
    self.brief.write_text(text, encoding="utf-8")
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(self.brief.read_text(encoding="utf-8"), text)
    self.assertTrue(self.log.exists())
    self.assertIn("not a decision log", messages[-1])

  def test_pointer_names_no_slash_command(self) -> None:
    # Harness builds rename slash commands; the pointer must survive unchanged.
    self.assertNotIn("/sdd-egm", self.triage_log.POINTER)
    self.assertNotIn("/sdd-egm", self.triage_log.new_log_text(self.new_brief))

  def test_architect_skill_template_carries_the_same_section_4(self) -> None:
    skill = (
        harness_plugins.plugin_root(self.HARNESS)
        / "skills/sdd-egm-architect/SKILL.md"
    )
    self.assertIn(
        f"     {self.triage_log.SECTION_HEADING}\n\n     {self.triage_log.POINTER}\n",
        skill.read_text(encoding="utf-8"),
    )

  def test_missing_brief_exits_2(self) -> None:
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 2)
    self.assertIn("Cannot read", messages[0])
    self.assertFalse(self.log.exists())

  def test_log_title_without_a_brief_title(self) -> None:
    self.assertTrue(
        self.triage_log.new_log_text("## 1. Summary\n").startswith(
            "# Architecture Triage Log\n\n"
        )
    )

  def test_main_prints_messages_and_returns_the_exit_code(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
      code = self.triage_log.main(["--brief", str(self.brief), "--check"])
    self.assertEqual(code, 1)
    self.assertIn("Move 2 decision row(s)", out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
      self.assertEqual(self.triage_log.main(["--brief", str(self.brief)]), 0)
      self.assertEqual(self.triage_log.main(["--brief", str(self.brief)]), 0)
    self.assertIn("are up to date", out.getvalue())

  def test_escaped_pipe_inside_row_cell_is_migrated(self) -> None:
    escaped_row = (
        r"| RSK-003 | MAJOR | Regex handles `a \| b` safely |"
        r" `sdd_egm_gb_sre` |"
        r" ACCEPTED | Escape `\|` cleanly. |"
    )
    self.brief.write_text(
        self.old_brief.replace(_ROW_2, escaped_row),
        encoding="utf-8",
    )
    code, messages = self.triage_log.sync(self.brief)
    self.assertEqual(code, 0)
    self.assertEqual(
        self.triage_log.split_brief(self.brief.read_text(encoding="utf-8")).tables_left,
        0,
    )
    log_text = self.log.read_text(encoding="utf-8")
    self.assertIn("RSK-003", log_text)
    self.assertIn(r"`a \| b`", log_text)
    self.assertFalse(any("Left " in msg for msg in messages))

  def test_backtick_wrapped_finding_ids_are_deduplicated(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    row_plain = (
        "| ARCH-001 | Major | Hazard A | `sdd_egm_gb_sre` | ACCEPTED | Fix A |"
    )
    row_ticked = (
        "| `ARCH-001` | Major | Hazard A | `sdd_egm_gb_sre` | ACCEPTED |"
        " Fix A |"
    )
    row_new_ticked = (
        "| `ARCH-002` | Major | Hazard B | `sdd_egm_gb_sre` | ACCEPTED |"
        " Fix B |"
    )
    log_text, added = self.triage_log.merge_rows(
        self.log.read_text(encoding="utf-8"), [row_plain]
    )
    self.assertEqual(added, 1)
    log_text, added2 = self.triage_log.merge_rows(
        log_text, [row_ticked, row_new_ticked]
    )
    self.assertEqual(added2, 1)
    self.assertIn("ARCH-002", log_text)
    self.assertEqual(log_text.count("Hazard A"), 1)


class _TriageLogStatsTests(_PluginScripts):
  """Tests per-lens disposition aggregation via --stats."""

  def setUp(self) -> None:
    super().setUp()
    self._dir = tempfile.TemporaryDirectory()
    self.addCleanup(self._dir.cleanup)
    self.root = Path(self._dir.name)

  def test_stats_aggregates_lenses_dispositions_and_skips_fences(self) -> None:
    (self.root / "architecture_triage_log.md").write_text(
        "\n".join([
            "# Architecture Triage Log",
            "",
            self.triage_log.TABLE_HEADER,
            self.triage_log.TABLE_SEPARATOR,
            "| ARCH-001 | Blocker | H1 | `sdd_egm_gb_sre` | ACCEPTED | Fix 1 |",
            (
                "| ARCH-002 | Major | H2 | `sdd_egm_gb_sre /"
                " sdd_egm_gb_security` | REJECTED | Nope |"
            ),
            (
                "| ARCH-003 | Major | H3 | `sdd_egm_gb_security` |"
                " [DEFERRED_TO_CUT: cut2] | Later |"
            ),
            "```markdown",
            (
                "| ARCH-FAKE | Blocker | Fake | `sdd_egm_gb_sre` | REJECTED |"
                " Ignore fenced |"
            ),
            "```",
        ])
        + "\n",
        encoding="utf-8",
    )
    sub = self.root / "specs" / "cut1"
    sub.mkdir(parents=True)
    (sub / "code_critic_report.md").write_text(
        "\n".join([
            "# Code Critic Report",
            "",
            (
                "| ID | Severity | Contributing Lenses | Location | One-Line"
                " Summary |"
            ),
            "| :--- | :--- | :--- | :--- | :--- |",
            (
                "| CODE-001 | Major | `general / authenticity` | `a.py:1` |"
                " Missing guard |"
            ),
            "",
            "### Minor / Nit Findings",
            "| ID | Location | What's Wrong | How to Fix |",
            "| :--- | :--- | :--- | :--- |",
            "| CODE-002 | `a.py:2` | Typo | Fix typo |",
        ])
        + "\n",
        encoding="utf-8",
    )
    (sub / "notes.md").write_text(
        "| ID | Reporting Lens | Disposition |\n| :--- | :--- | :--- |\n| X |"
        " `ignored` | ACCEPTED |\n",
        encoding="utf-8",
    )

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
      code = self.triage_log.main(["--stats", str(self.root), "--json"])
    self.assertEqual(code, 0)
    payload = json.loads(out.getvalue())
    self.assertEqual(len(payload["files_scanned"]), 2)
    self.assertEqual(payload["total_findings"], 4)
    lenses = payload["lenses"]
    self.assertEqual(lenses["sdd_egm_gb_sre"]["accepted"], 1)
    self.assertEqual(lenses["sdd_egm_gb_sre"]["rejected"], 1)
    self.assertEqual(lenses["sdd_egm_gb_sre"]["accept_rate"], 0.5)
    self.assertEqual(lenses["sdd_egm_gb_security"]["deferred"], 1)
    self.assertEqual(lenses["sdd_egm_gb_security"]["rejected"], 1)
    self.assertEqual(lenses["general"]["unresolved"], 1)
    self.assertIsNone(lenses["general"]["accept_rate"])
    self.assertNotIn("ignored", lenses)

  def test_stats_text_output_and_missing_path(self) -> None:
    report = self.root / "goldfish_review_report.md"
    report.write_text(
        "\n".join([
            (
                "| ID | Severity | Contributing Lenses | Hazard | Safeguard |"
                " Disposition | Resolution |"
            ),
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            "| REV-001 | Blocker | `gr_boundary` | H | S | ACCEPTED | Done |",
        ])
        + "\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
      code = self.triage_log.main(["--stats", str(report)])
    self.assertEqual(code, 0)
    self.assertIn("`gr_boundary`", out.getvalue())
    self.assertIn("100.0%", out.getvalue())

    err = io.StringIO()
    with contextlib.redirect_stderr(err):
      missing_code = self.triage_log.main(
          ["--stats", str(self.root / "missing.md")]
      )
    self.assertEqual(missing_code, 2)
    self.assertIn("Path not found", err.getvalue())


class _TriageLogLintTests(_PluginScripts):
  """The linter follows deferred cut slugs into the triage log."""

  def setUp(self) -> None:
    super().setUp()
    self._dir = tempfile.TemporaryDirectory()
    self.addCleanup(self._dir.cleanup)
    self.root = Path(self._dir.name)
    self.brief = self.root / "architecture_brief.md"
    self.log = self.root / self.triage_log.LOG_NAME

  def _lint(self) -> tuple[int, str]:
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
      code = self.lint.lint_document(self.brief, docroot=self.root)
    return code, err.getvalue()

  def test_new_layout_passes(self) -> None:
    self.brief.write_text(self.old_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    self.assertEqual(self._lint(), (0, ""))

  def test_pointer_without_a_log_is_a_broken_link(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    code, err = self._lint()
    self.assertEqual(code, 1)
    self.assertIn(self.triage_log.LOG_NAME, err)

  def test_unknown_deferred_slug_in_the_log_fails(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    with self.log.open("a", encoding="utf-8") as log:
      log.write(_ROW_2.replace("runner", "ghost_cut") + "\n")
    code, err = self._lint()
    self.assertEqual(code, 1)
    self.assertIn("'ghost_cut' in the triage log", err)
    self.assertIn(self.triage_log.LOG_NAME, err)

  def test_known_deferred_slug_in_the_log_passes(self) -> None:
    self.brief.write_text(self.new_brief, encoding="utf-8")
    self.triage_log.sync(self.brief)
    with self.log.open("a", encoding="utf-8") as log:
      log.write(_ROW_2 + "\n")
    self.assertEqual(self._lint(), (0, ""))

  def test_older_brief_with_the_table_still_inside_is_checked(self) -> None:
    self.brief.write_text(
        self.old_brief.replace("DEFERRED_TO_CUT: runner", "DEFERRED_TO_CUT: gone"),
        encoding="utf-8",
    )
    code, err = self._lint()
    self.assertEqual(code, 1)
    self.assertIn("'gone' in Section 4", err)


class AntigravityTriageLogTest(_TriageLogTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeTriageLogTest(_TriageLogTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexTriageLogTest(_TriageLogTests, unittest.TestCase):
  HARNESS = "codex"


class AntigravityTriageLogLintTest(_TriageLogLintTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeTriageLogLintTest(_TriageLogLintTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexTriageLogLintTest(_TriageLogLintTests, unittest.TestCase):
  HARNESS = "codex"


class AntigravityTriageLogStatsTest(_TriageLogStatsTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeTriageLogStatsTest(_TriageLogStatsTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexTriageLogStatsTest(_TriageLogStatsTests, unittest.TestCase):
  HARNESS = "codex"


_REVIEW_REPORT_HEAD = (
    "# Goldfish Review Swarm Report: Demo Design\n"
    "\n"
    "## Iteration 1 Review Findings\n"
    "\n"
    "### Table 1: Accepted & Deferred Fixes\n"
    "| Finding ID | Severity | Hazard Summary | Lens | Disposition |"
    " Author Resolution |\n"
    "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
)
_REV_ROW_ACCEPTED = (
    "| REV-001 | 🔴 Blocker | Missing lock check | `sdd_egm_gr_boundary`"
    " | ACCEPTED | Added lock guard in Section 3. |"
)
_REV_ROW_PROPOSAL_FALLBACK = (
    "| Finding ID | Severity | Hazard Summary | Lens | Required Safeguard"
    " | Disposition | Author Resolution |\n"
    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |\n"
    "| `REV-002` | 🟡 Major | Unbounded retry | `sdd_egm_gr_hostile_critic`"
    " | Cap retries at 3. | REJECTED | |\n"
)
_REV_ROW_UNDECIDED = (
    "| REV-003 | 🟡 Major | Still open | `sdd_egm_gr_zoom_out`"
    " | — | |\n"
)
_REV_ROW_PENDING = (
    "| REV-004 | 🟢 Nit | Still pending | `sdd_egm_gr_comprehension`"
    " | pending | Not decided yet |\n"
)


class _TriageLogReviewReportTests(_PluginScripts):
  """Writing review_triage_log.md from goldfish_review_report.md."""

  def setUp(self) -> None:
    super().setUp()
    self._dir = tempfile.TemporaryDirectory()
    self.addCleanup(self._dir.cleanup)
    self.root = Path(self._dir.name)
    self.report = self.root / self.triage_log.REVIEW_REPORT_NAME
    self.review_log = self.root / self.triage_log.REVIEW_LOG_NAME

  def test_review_log_path_naming(self) -> None:
    """Derives the review triage log filename from standard and custom report names."""
    self.assertEqual(
        self.triage_log.review_log_path(
            self.root / "goldfish_review_report.md"
        ),
        self.root / "review_triage_log.md",
    )
    self.assertEqual(
        self.triage_log.review_log_path(
            self.root / "my_plan_goldfish_review_report.md"
        ),
        self.root / "my_plan_review_triage_log.md",
    )
    self.assertEqual(
        self.triage_log.review_log_path(self.root / "custom_report.md"),
        self.root / "custom_report_triage_log.md",
    )

  def test_review_rows_filters_undecided_fences_and_dedups(self) -> None:
    """Extracts decided rows once, skips fences/undecided rows, and falls back to Proposal."""
    report_text = (
        _REVIEW_REPORT_HEAD
        + _REV_ROW_ACCEPTED
        + "\n"
        + _REV_ROW_UNDECIDED
        + _REV_ROW_PENDING
        + "| `REV-001` | 🟢 Nit | Duplicate later row | `sdd_egm_gr_zoom_out`"
        + " | REJECTED | Should be ignored |\n"
        + "\n```markdown\n"
        + "| Finding ID | Severity | Hazard Summary | Lens | Disposition |"
        + " Author Resolution |\n"
        + "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
        + "| REV-999 | 🔴 Blocker | Fenced example | `sdd_egm_gr_boundary`"
        + " | ACCEPTED | Ignore fenced table |\n"
        + "```\n\n"
        + "### Table 2: Deferred\n"
        + _REV_ROW_PROPOSAL_FALLBACK
    )
    rows = self.triage_log.review_rows(report_text)
    self.assertEqual(len(rows), 2)
    self.assertIn("| REV-001 |", rows[0])
    self.assertIn("Added lock guard in Section 3.", rows[0])
    self.assertIn("| REV-002 |", rows[1])
    self.assertIn("Proposal: Cap retries at 3.", rows[1])

  def test_sync_review_log_skips_when_empty_then_writes_and_checks(
      self,
  ) -> None:
    """Skips empty reports, creates logs on decided findings, and supports --check."""
    self.report.write_text(
        _REVIEW_REPORT_HEAD + _REV_ROW_UNDECIDED, encoding="utf-8"
    )
    code, msgs = self.triage_log.sync_review_log(self.report)
    self.assertEqual(code, 0)
    self.assertIn("not written", msgs[0])
    self.assertFalse(self.review_log.exists())

    self.report.write_text(
        _REVIEW_REPORT_HEAD + _REV_ROW_ACCEPTED + "\n", encoding="utf-8"
    )
    stale_code, _ = self.triage_log.sync_review_log(self.report, check=True)
    self.assertEqual(stale_code, 1)
    self.assertFalse(self.review_log.exists())

    write_code, write_msgs = self.triage_log.sync_review_log(self.report)
    self.assertEqual(write_code, 0)
    self.assertIn("Create", write_msgs[0])
    log_text = self.review_log.read_text(encoding="utf-8")
    self.assertTrue(log_text.startswith("# Review Triage Log: Demo Design\n"))
    self.assertIn("REV-001", log_text)

    clean_code, clean_msgs = self.triage_log.sync_review_log(
        self.report, check=True
    )
    self.assertEqual(clean_code, 0)
    self.assertIn("up to date", clean_msgs[0])

  def test_main_review_report_cli_and_error_cases(self) -> None:
    """Exercises CLI --review-report exit codes and rejects --json combinations."""
    self.assertEqual(
        self.triage_log.main(["--review-report", str(self.report)]), 2
    )
    self.report.write_text(
        _REVIEW_REPORT_HEAD + _REV_ROW_ACCEPTED + "\n", encoding="utf-8"
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
      self.assertEqual(
          self.triage_log.main(["--review-report", str(self.report)]), 0
      )
    self.assertIn("Create review_triage_log.md", out.getvalue())
    self.assertEqual(
        self.triage_log.main(["--review-report", str(self.report), "--check"]),
        0,
    )
    with self.assertRaises(SystemExit):
      self.triage_log.main(["--review-report", str(self.report), "--json"])


class AntigravityTriageLogReviewReportTest(
    _TriageLogReviewReportTests, unittest.TestCase
):
  HARNESS = "antigravity"


class ClaudeCodeTriageLogReviewReportTest(
    _TriageLogReviewReportTests, unittest.TestCase
):
  HARNESS = "claude-code"


class CodexTriageLogReviewReportTest(
    _TriageLogReviewReportTests, unittest.TestCase
):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
