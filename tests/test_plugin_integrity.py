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

"""Integrity checks across all harness plugins: manifests, agents, skills, docs.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

from __future__ import annotations

import re
from typing import Dict, FrozenSet, List, Tuple
import unittest

from tests import harness_plugins

_ALLOWED_TOOLS: Dict[str, FrozenSet[str]] = {
    "antigravity": frozenset({
        "find_by_name",
        "grep_search",
        "invoke_subagent",
        "list_dir",
        "manage_subagents",
        "read_url_content",
        "replace_file_content",
        "run_command",
        "search_web",
        "send_message",
        "view_file",
        "write_to_file",
    }),
    "claude-code": frozenset({
        "Agent",
        "Bash",
        "Edit",
        "Glob",
        "Grep",
        "Read",
        "WebFetch",
        "WebSearch",
        "Write",
    }),
    "codex": frozenset({
        "apply_patch",
        "close_agent",
        "exec_command",
        "spawn_agent",
        "wait_agent",
        "web_search",
    }),
}

_REMEDIATOR_TOOLS: Dict[str, FrozenSet[str]] = {
    "antigravity": frozenset({
        "find_by_name",
        "grep_search",
        "list_dir",
        "replace_file_content",
        "send_message",
        "view_file",
    }),
    "claude-code": frozenset({"Edit", "Glob", "Grep", "Read"}),
    "codex": frozenset({"apply_patch", "exec_command"}),
}

_WEB_TOOLS: Dict[str, FrozenSet[str]] = {
    "antigravity": frozenset({"search_web", "read_url_content"}),
    "claude-code": frozenset({"WebSearch", "WebFetch"}),
    "codex": frozenset({"web_search"}),
}

_ALLOWLIST_RE = re.compile(r"\b(?:python\.org|pypa\.io)\b")
_SKILL_BYTE_CAP = {
    "antigravity": 23500,
    "claude-code": 24576,
    "codex": 24576,
}

_BANNED_TOKEN_REGEXES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Rule 8 format", re.compile(r"Rule 8 format")),
    (
        "Stage 1 Abstraction Boundary",
        re.compile(r"Stage 1 Abstraction Boundary"),
    ),
    ("* **Eval Harness:**", re.compile(r"\*\s+\*\*Eval Harness:\*\*")),
    ("* **Grading Method:**", re.compile(r"\*\s+\*\*Grading Method:\*\*")),
    ("* **Test Tier:**", re.compile(r"\*\s+\*\*Test Tier:\*\*")),
    ("* **THEN**", re.compile(r"\*\s+\*\*THEN\*\*")),
    ("WorkspaceID", re.compile(r"\bWorkspaceID\b")),
    ("a acyclic", re.compile(r"\ba acyclic\b")),
    ("hermetic*", re.compile(r"\bhermetic\w*\b", re.IGNORECASE)),
    ("LaTeX $$", re.compile(r"\$\$")),
    ("sdd_status: EVAL_PENDING", re.compile(r"sdd_status:\s*EVAL_PENDING")),
    ("parenthetical INV leak", re.compile(r"\(`?INV-[0-9]+`?\)")),
    ("parenthetical (INV-3, RSK-040)", re.compile(r"\(INV-3,\s*RSK-040\)")),
    (
        "parenthetical Validation (RSK-014)",
        re.compile(r"Validation \(RSK-014\)"),
    ),
    (
        "removed build track ref",
        re.compile(r"\b(?:module|container-service)\.md\b"),
    ),
    (
        "internal Gemini Next model",
        re.compile(r"\bGemini (?:Pro|Flash) Next\b", re.IGNORECASE),
    ),
)


def _parse_agent_frontmatter(
    text: str,
) -> Tuple[Dict[str, str], List[str], str]:
  """Returns (scalar_fields, tools_list, body) from an agent markdown file."""
  match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
  if not match:
    raise AssertionError("Missing YAML frontmatter delimiters")
  fm_raw, body = match.group(1), match.group(2)
  scalars: Dict[str, str] = {}
  tools: List[str] = []
  in_tools = False
  for line in fm_raw.splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
      continue
    if re.match(r"^tools\s*:", line):
      in_tools = True
      continue
    if in_tools:
      if re.match(r"^[A-Za-z0-9_]+\s*:", line):
        in_tools = False
      else:
        item = re.match(r"^-\s+([A-Za-z0-9_]+)$", stripped)
        if item:
          tools.append(item.group(1))
          continue
    kv = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
    if kv:
      scalars[kv.group(1)] = kv.group(2).strip().strip("'\"")
  return scalars, tools, body


class _PluginIntegrityTests:
  """Structural hygiene assertions for one harness plugin."""

  HARNESS = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.plugin_root = harness_plugins.plugin_root(cls.HARNESS)
    cls.lint = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_concordance_lint"
    )

  def test_agent_frontmatter_tools_and_allowlist_hygiene(self) -> None:
    agent_files = sorted((self.plugin_root / "agents").glob("*.md"))
    self.assertGreater(len(agent_files), 0)
    allowed = _ALLOWED_TOOLS[self.HARNESS]
    remediator_tools = _REMEDIATOR_TOOLS[self.HARNESS]
    web_tools = _WEB_TOOLS[self.HARNESS]
    expected_sep = "-" if self.HARNESS == "claude-code" else "_"

    for path in agent_files:
      with self.subTest(agent=path.name):
        text = path.read_text(encoding="utf-8")
        self.assertEqual(
            self.lint.validate_agent_frontmatter(text, path.stem),
            [],
            f"Frontmatter perimeter failure in {path.name}",
        )
        scalars, tools, body = _parse_agent_frontmatter(text)
        expected_name = path.stem.replace("_", expected_sep)
        self.assertEqual(scalars.get("name"), expected_name, path.name)
        self.assertTrue(
            scalars.get("description"), f"Empty description in {path.name}"
        )
        if self.HARNESS == "claude-code":
          self.assertIn(
              scalars.get("model"),
              {"inherit", "sonnet"},
              f"Expected model: inherit or sonnet in {path.name}",
          )
        else:
          self.assertNotIn(
              "model",
              scalars,
              f"{self.HARNESS}/{path.name} sets frontmatter model:",
          )
        unknown = set(tools) - allowed
        self.assertEqual(
            unknown, set(), f"Unknown tools {unknown} in {path.name}"
        )

        if path.stem.startswith("sdd_egm_remediator_"):
          self.assertEqual(
              set(tools),
              remediator_tools,
              f"Unexpected tool set in {path.name}: {tools}",
          )

        has_web = bool(set(tools) & web_tools)
        has_allowlist = bool(_ALLOWLIST_RE.search(body))
        self.assertEqual(
            has_web,
            has_allowlist,
            f"{path.name}: web_tools={has_web} vs"
            f" allowlist_in_body={has_allowlist}",
        )

  def test_deleted_directories_and_files_removed(self) -> None:
    profiles_dir = self.plugin_root / "profiles"
    self.assertEqual(
        list(profiles_dir.rglob("*")) if profiles_dir.exists() else [],
        [],
        "Expected zero files under profiles/",
    )
    refs_dir = self.plugin_root / "skills" / "sdd-egm-build" / "references"
    self.assertFalse((refs_dir / "module.md").exists())
    self.assertFalse((refs_dir / "container-service.md").exists())
    self.assertTrue((refs_dir / "procedural.md").is_file())

  def test_skill_byte_budget(self) -> None:
    skill_files = sorted((self.plugin_root / "skills").glob("*/SKILL.md"))
    self.assertGreater(len(skill_files), 0)
    cap = _SKILL_BYTE_CAP[self.HARNESS]
    for path in skill_files:
      raw_bytes = len(path.read_bytes())
      self.assertLessEqual(
          raw_bytes,
          cap,
          f"{path.parent.name}/SKILL.md size {raw_bytes} > {cap}",
      )

  def test_green_implementer_hides_test_lock_command(self) -> None:
    green_text = (
        self.plugin_root / "agents" / "sdd_egm_green_implementer.md"
    ).read_text(encoding="utf-8")
    self.assertNotIn("sdd_egm_test_lock", green_text)
    self.assertNotIn("--lock-file", green_text)

  def test_cross_references_exist(self) -> None:
    known_agents = {p.stem for p in (self.plugin_root / "agents").glob("*.md")}
    ref_re = re.compile(r"skills/[a-z0-9-]+/references/[a-zA-Z0-9_-]+\.md")
    script_re = re.compile(r"scripts/sdd_egm_[a-z0-9_]+\.py")
    agent_re = re.compile(
        r"\b(sdd_egm_(?:gb|gr|code_auditor|synthesizer|remediator|red_implementer|green_implementer)[a-z0-9_]*)\b"
    )

    for folder in ("skills", "agents", "docs"):
      for path in sorted((self.plugin_root / folder).rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for ref in ref_re.findall(text):
          self.assertTrue(
              (self.plugin_root / ref).is_file(),
              f"{path.relative_to(self.plugin_root)} references missing {ref}",
          )
        for script in script_re.findall(text):
          self.assertTrue(
              (self.plugin_root / script).is_file(),
              f"{path.relative_to(self.plugin_root)} references missing"
              f" {script}",
          )
        for agent_id in agent_re.findall(text):
          self.assertIn(
              agent_id,
              known_agents,
              f"{path.relative_to(self.plugin_root)} references unknown agent"
              f" {agent_id}",
          )
        if folder in ("skills", "docs"):
          self.assertNotIn(
              "profiles/",
              text,
              f"{path.relative_to(self.plugin_root)} references removed"
              " profiles/",
          )

  def test_no_banned_stale_tokens(self) -> None:
    for folder in ("skills", "agents", "docs"):
      for path in sorted((self.plugin_root / folder).rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(self.plugin_root)
        for label, rx in _BANNED_TOKEN_REGEXES:
          self.assertIsNone(
              rx.search(text),
              f"Stale token {label!r} found in {self.HARNESS}/{rel}",
          )

    for rel in (
        "skills/sdd-egm-review/SKILL.md",
        "agents/sdd_egm_remediator_design.md",
    ):
      self.assertNotIn(
          "DEFERRED_TO_CUT",
          (self.plugin_root / rel).read_text(encoding="utf-8"),
          f"Stale DEFERRED_TO_CUT found in {self.HARNESS}/{rel}",
      )


class RootDocsIntegrityTest(unittest.TestCase):
  """Ensures shared root docs do not reference removed profiles/ files."""

  def test_root_docs_do_not_reference_removed_profiles(self) -> None:
    for path in sorted((harness_plugins.REPO_ROOT / "docs").glob("*.md")):
      text = path.read_text(encoding="utf-8")
      self.assertNotIn(
          "profiles/",
          text,
          f"{path.relative_to(harness_plugins.REPO_ROOT)} references removed"
          " profiles/",
      )
      self.assertNotIn(
          "BaseGoldfishProfile",
          text,
          f"{path.relative_to(harness_plugins.REPO_ROOT)} references removed"
          " BaseGoldfishProfile",
      )


class AntigravityIntegrityTest(_PluginIntegrityTests, unittest.TestCase):
  HARNESS = "antigravity"

  def test_caller_model_selection_uses_external_gemini_pins(self) -> None:
    synthesizers = (
        "sdd_egm_synthesizer_architect.md",
        "sdd_egm_synthesizer_review.md",
        "sdd_egm_synthesizer_test_audit.md",
        "sdd_egm_synthesizer_code_critic.md",
    )
    for name in synthesizers:
      text = (self.plugin_root / "agents" / name).read_text(encoding="utf-8")
      with self.subTest(synthesizer=name):
        self.assertIn('Model: "Gemini Neon (XHigh)"', text)
        self.assertIn('Model: "Gemini Helium (High)"', text)
        self.assertIn('"inherit"', text)
        self.assertIn('"flash"', text)

    synth_skills = (
        "sdd-egm-architect-review",
        "sdd-egm-review",
        "sdd-egm-build",
        "sdd-egm-test-audit",
        "sdd-egm-code-audit",
    )
    for skill in synth_skills:
      text = (
          self.plugin_root / "skills" / skill / "SKILL.md"
      ).read_text(encoding="utf-8")
      with self.subTest(skill=skill):
        self.assertIn('Model: "Gemini Helium (XHigh)"', text)
        self.assertIn('"Gemini Neon (XHigh)"', text)
        self.assertIn('"inherit"', text)

    for skill in ("sdd-egm-architect-review", "sdd-egm-review"):
      text = (
          self.plugin_root / "skills" / skill / "SKILL.md"
      ).read_text(encoding="utf-8")
      with self.subTest(remediator_skill=skill):
        self.assertIn('"flash"', text)
        self.assertNotIn('Model: "flash"', text)

    build_text = (
        self.plugin_root / "skills" / "sdd-egm-build" / "SKILL.md"
    ).read_text(encoding="utf-8")
    self.assertIn('Model: "Gemini Neon (XHigh)"', build_text)


class ClaudeCodeIntegrityTest(_PluginIntegrityTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexIntegrityTest(_PluginIntegrityTests, unittest.TestCase):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
