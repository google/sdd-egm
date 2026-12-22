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

"""Tests for scripts/sdd_egm_test_diff_index.py.

Every plugin under harnesses/ ships its own copy of the script. The same tests
run against each copy.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests import harness_plugins


class _TestDiffIndexTests:
  """Verifies Python, Go, TS/JS, SQL, and CLI test diff indexing."""

  HARNESS = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.tdi = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_test_diff_index"
    )
    cls.script_path = (
        harness_plugins.plugin_root(cls.HARNESS)
        / "scripts"
        / "sdd_egm_test_diff_index.py"
    )

  def test_python_changed_def_two_hop_helper_and_shared_helper(self) -> None:
    tests = {
        "pkg/tests/helpers.py": (
            "def make_escape_link(root):\n  return root / 'escape'\n\n"
            "def unused_shared():\n  return 1\n"
        ),
        "pkg/tests/test_runner.py": (
            "import unittest\nfrom pkg import runner\n"
            "from pkg.tests import helpers\n\n"
            "def _leaf_fixture(root):\n"
            "  return helpers.make_escape_link(root)\n\n"
            "def _build_case(root):\n  return _leaf_fixture(root)\n\n"
            "def _unused_local():\n  return None\n\n"
            "class RunnerTest(unittest.TestCase):\n"
            "  def setUp(self):\n    self.root = 'tmp'\n\n"
            "  def test_untouched(self):\n    self.assertEqual(1, 1)\n\n"
            "  def test_new_case(self):\n"
            "    target = _build_case(self.root)\n"
            "    self.assertTrue(runner.execute_job(target))\n"
        ),
    }
    diffs = {
        "pkg/tests/test_runner.py": (
            "--- a/pkg/tests/test_runner.py\n+++ b/pkg/tests/test_runner.py\n"
            "@@ -20,0 +21,3 @@\n"
            "+  def test_new_case(self):\n"
            "+    target = _build_case(self.root)\n"
            "+    self.assertTrue(runner.execute_job(target))\n"
        ),
    }
    prod = {
        "pkg/runner.py": (
            "def execute_job(target):\n  return bool(target)\n\n"
            "def untouched_fn():\n  return False\n"
        ),
        "pkg/unrelated.py": "def other_work():\n  return 42\n",
    }
    md, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(refs, ["pkg/runner.py"])
    self.assertIn("RunnerTest.test_new_case", md)
    self.assertNotIn("RunnerTest.test_untouched", md)
    self.assertIn("RunnerTest.setUp", md)
    self.assertIn("_build_case", md)
    self.assertIn("_leaf_fixture", md)
    self.assertNotIn("_unused_local", md)
    self.assertIn("make_escape_link", md)
    self.assertNotIn("unused_shared", md)
    self.assertIn("execute_job", md)
    self.assertNotIn("untouched_fn", md)
    self.assertIn("Maintainability-only auditors", md)

  def test_no_false_match_on_unimported_python_stem(self) -> None:
    tests = {
        "tests/test_alpha.py": (
            "def test_note():\n  config = {'a': 1}\n  assert config\n"
        )
    }
    diffs = {
        "tests/test_alpha.py": (
            "--- a/x\n+++ b/x\n@@ -1,3 +1,3 @@\n"
            " def test_note():\n-  config = {}\n+  config = {'a': 1}\n"
        )
    }
    prod = {"pkg/config.py": "def load_settings():\n  return {}\n"}
    _, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(refs, [])

  def test_go_same_package_cross_package_and_sibling_test_helper(self) -> None:
    tests = {
        "storage/helpers_test.go": (
            "package storage\n"
            'func makeEscapeLink(dir string) string { return dir + "/x" }\n'
            "func unusedGoHelper() int { return 0 }\n"
        ),
        "storage/paths_test.go": (
            "package storage\n"
            'import (\n  "testing"\n  "example.com/app/internal/auth"\n)\n'
            "func TestMain(m *testing.M) { m.Run() }\n"
            "func TestUntouched(t *testing.T) {}\n"
            "func TestResolve(t *testing.T) {\n"
            "  p := makeEscapeLink(t.TempDir())\n"
            '  _ = auth.VerifyTenant("acme")\n'
            '  _, _ = ResolveArtifactPath("/a", "b", p)\n'
            "}\n"
        ),
    }
    diffs = {
        "storage/paths_test.go": (
            "--- a/storage/paths_test.go\n+++ b/storage/paths_test.go\n"
            "@@ -8,5 +8,5 @@\n"
            " func TestResolve(t *testing.T) {\n"
            '-  _, _ = ResolveArtifactPath("/a", "b", "x")\n'
            '+  _, _ = ResolveArtifactPath("/a", "b", p)\n'
            " }\n"
        ),
    }
    prod = {
        "storage/paths.go": (
            "package storage\n"
            "func ResolveArtifactPath(r, t, p string) (string, error) {"
            ' return "", nil }\n'
        ),
        "storage/counters.go": (
            "package storage\nfunc IncrementCounter(k string) int { return"
            " 1 }\n"
        ),
        "internal/auth/tenant.go": (
            'package auth\nfunc VerifyTenant(id string) bool { return id != ""'
            " }\n"
        ),
        "internal/billing/invoice.go": (
            "package billing\nfunc VerifyTenant(id string) bool { return false"
            " }\n"
        ),
    }
    md, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(refs, ["internal/auth/tenant.go", "storage/paths.go"])
    self.assertIn("TestResolve", md)
    self.assertNotIn("TestUntouched", md)
    self.assertIn("TestMain", md)
    self.assertIn("makeEscapeLink", md)
    self.assertNotIn("unusedGoHelper", md)
    self.assertIn("ResolveArtifactPath", md)
    self.assertIn("VerifyTenant", md)
    self.assertIn("counters.go", md.split("Unreferenced by changed tests")[1])
    self.assertIn("invoice.go", md.split("Unreferenced by changed tests")[1])

  def test_go_exported_var_and_const_sentinel_errors(self) -> None:
    tests = {
        "storage/paths_test.go": (
            "package storage\n"
            'import (\n  "errors"\n  "testing"\n'
            '  "example.com/app/internal/auth"\n)\n'
            "func TestSentinel(t *testing.T) {\n"
            '  secretKey := "local"\n'
            "  _ = secretKey\n"
            "  if errors.Is(nil, auth.ErrInvalidTenant) ||"
            " auth.MaxTenantLen == 0 {\n"
            '    t.Fatal("bad")\n'
            "  }\n"
            "}\n"
        ),
    }
    diffs = {
        "storage/paths_test.go": (
            "--- a/storage/paths_test.go\n+++ b/storage/paths_test.go\n"
            "@@ -6,7 +6,7 @@\n"
            " func TestSentinel(t *testing.T) {\n"
            "-  if errors.Is(nil, auth.ErrInvalidTenant) {\n"
            "+  if errors.Is(nil, auth.ErrInvalidTenant) ||"
            " auth.MaxTenantLen == 0 {\n"
            " }\n"
        ),
    }
    prod = {
        "internal/auth/errors.go": (
            'package auth\nimport "errors"\n'
            'var ErrInvalidTenant = errors.New("invalid")\n'
        ),
        "internal/auth/limits.go": (
            "package auth\nconst (\n  MaxTenantLen = 64\n)\n"
        ),
        "internal/auth/internal_only.go": (
            'package auth\nvar secretKey = "hidden"\n'
        ),
    }
    md, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(
        refs, ["internal/auth/errors.go", "internal/auth/limits.go"]
    )
    self.assertIn("ErrInvalidTenant", md)
    self.assertIn("MaxTenantLen", md)

  def test_ts_extensionless_esm_js_index_and_it_blocks(self) -> None:
    tests = {
        "web/tests/fixtures.ts": (
            "export function seedSession() { return 'tok'; }\n"
        ),
        "web/tests/session.test.ts": (
            "import { parseSessionExpiry } from '../src/session';\n"
            "import { formatBanner } from '../src/banner.js';\n"
            "import { buildClient } from '../src/client';\n"
            "import { seedSession } from './fixtures';\n"
            "beforeEach(() => {\n  seedSession();\n});\n"
            "it('untouched case', () => {\n  expect(1).toBe(1);\n});\n"
            "it('rejects expired token', () => {\n"
            "  expect(parseSessionExpiry('0')).toBeNull();\n"
            "  expect(formatBanner('hi')).toBe('hi');\n"
            "});\n"
        ),
    }
    diffs = {
        "web/tests/session.test.ts": (
            "--- a/web/tests/session.test.ts\n+++ b/web/tests/session.test.ts\n"
            "@@ -11,4 +11,4 @@\n"
            " it('rejects expired token', () => {\n"
            "-  expect(parseSessionExpiry('1')).toBeNull();\n"
            "+  expect(parseSessionExpiry('0')).toBeNull();\n"
            " });\n"
        ),
    }
    prod = {
        "web/src/session.ts": (
            "export function parseSessionExpiry(raw: string): number | null {"
            " return null; }\n"
        ),
        "web/src/banner.ts": (
            "export function formatBanner(text: string): string { return text;"
            " }\n"
        ),
        "web/src/client/index.ts": (
            "export function buildClient() { return {}; }\n"
        ),
        "web/src/labels.ts": (
            "export function formatLabel(x: string) { return x; }\n"
        ),
    }
    md, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(
        refs,
        ["web/src/banner.ts", "web/src/client/index.ts", "web/src/session.ts"],
    )
    self.assertIn('test("rejects expired token")', md)
    self.assertNotIn('test("untouched case")', md)
    self.assertIn("beforeEach", md)
    self.assertIn("seedSession", md)
    self.assertIn("parseSessionExpiry", md)
    self.assertIn("formatBanner", md)
    self.assertIn("labels.ts", md.split("Unreferenced by changed tests")[1])

  def test_sql_basename_fallback(self) -> None:
    tests = {"tests/test_sql.py": "QUERY = 'retention.sql'\n"}
    diffs = {
        "tests/test_sql.py": (
            "--- a/x\n+++ b/x\n@@ -1 +1 @@\n"
            "-QUERY = 'old.sql'\n+QUERY = 'retention.sql'\n"
        )
    }
    prod = {"db/retention.sql": "SELECT 1;\n", "db/other.sql": "SELECT 2;\n"}
    _, refs = self.tdi.build_test_diff_index(tests, diffs, prod)
    self.assertEqual(refs, ["db/retention.sql"])

  def test_direct_script_cli_and_ts_read_plan(self) -> None:
    with tempfile.TemporaryDirectory() as td:
      root = Path(td)
      (root / "tests").mkdir()
      (root / "src").mkdir()
      ts_test = (
          "import { runJob } from '../src/job';\nit('runs job', () => {\n"
          + "  const v = runJob();\n" * 20
          + "  expect(v).toBe(1);\n"
          + "});\n"
      )
      (root / "tests/job.test.ts").write_text(ts_test)
      (root / "src/job.ts").write_text(
          "export function runJob() { return 1; }\n"
      )
      (root / "src/unused.ts").write_text(
          "export function unused() { return 0; }\n"
      )
      df = root / "t.diff"
      df.write_text(
          "--- a/tests/job.test.ts\n+++ b/tests/job.test.ts\n"
          "@@ -23,1 +23,1 @@\n-  expect(v).toBe(0);\n+  expect(v).toBe(1);\n"
      )
      out_idx = root / "test_idx.md"
      out_plan = root / "test_plan.json"
      # Invoke directly as `python3 <script>` (no `scripts` package on path).
      proc = subprocess.run(
          [
              sys.executable,
              str(self.script_path),
              "--repo-root",
              str(root),
              "--test-file",
              "tests/job.test.ts",
              "--prod-file",
              "src/job.ts",
              "--prod-file",
              "src/unused.ts",
              "--diff-file",
              str(df),
              "--iteration",
              "2",
              "--clean-audited",
              "tests/job.test.ts",
              "--out-index",
              str(out_idx),
              "--out-plan",
              str(out_plan),
          ],
          cwd=td,
          capture_output=True,
          text=True,
          check=False,
      )
      self.assertEqual(proc.returncode, 0, proc.stderr)
      plan = json.loads(out_plan.read_text())
      # The enclosing it() block covers nearly the entire file, so diff + block
      # exceeds file_bytes and escalates to full.
      self.assertEqual(plan["read_mode"], {"tests/job.test.ts": "full"})
      self.assertEqual(plan["files"][0]["reasons"], ["diff_overhead_ge_file"])
      idx_text = out_idx.read_text()
      self.assertIn("## Read-Mode & Shard Plan (deterministic)", idx_text)
      self.assertIn("`src/job.ts`", idx_text)
      self.assertIn(
          "unused.ts", idx_text.split("Unreferenced by changed tests")[1]
      )

  def test_load_by_file_location_without_scripts_on_sys_path(self) -> None:
    code = (
        "import importlib.util, sys\n"
        f"p = {str(self.script_path)!r}\n"
        "spec = importlib.util.spec_from_file_location('isolated_tdi', p)\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['isolated_tdi'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "assert hasattr(mod, 'build_test_diff_index')\n"
        "assert mod.di.DEFAULT_MAX_SHARD_BYTES > 0\n"
    )
    with tempfile.TemporaryDirectory() as td:
      proc = subprocess.run(
          [sys.executable, "-I", "-c", code],
          cwd=td,
          capture_output=True,
          text=True,
          check=False,
      )
      self.assertEqual(proc.returncode, 0, proc.stderr)


class AntigravityTestDiffIndexTest(_TestDiffIndexTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeTestDiffIndexTest(_TestDiffIndexTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexTestDiffIndexTest(_TestDiffIndexTests, unittest.TestCase):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
