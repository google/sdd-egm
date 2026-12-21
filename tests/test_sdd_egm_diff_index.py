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

"""Tests for scripts/sdd_egm_diff_index.py.

Every plugin under harnesses/ ships its own copy of the script. The same tests
run against each copy.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

import json
from pathlib import Path
import tempfile
import unittest

from tests import harness_plugins


class _DiffIndexTests:
  """Diff index and read-plan checks for one harness copy."""

  HARNESS = ""

  @classmethod
  def setUpClass(cls) -> None:
    super().setUpClass()
    cls.di = harness_plugins.load_script(cls.HARNESS, "sdd_egm_diff_index")

  def test_python_orphan_kwarg_sibling_and_unchanged_caller(self):
    prod = {
        "pkg/common.py": (
            "def parse_header(text, allow_block_scalars=False):\n"
            "  return text.strip()\n\n"
            "def validate_recipient_email(addr):\n"
            "  return '@' in addr\n\n"
            "def dead_helper(x):\n"
            "  return x + 1\n"
        ),
        "pkg/worker.py": (
            "from pkg.common import parse_header\n\n"
            "def check_audit_recipient(addr):\n"
            "  return '@' in addr\n\n"
            "def run(t):\n"
            "  return parse_header(t)\n"
        ),
        "pkg/unchanged_caller.py": (
            "from pkg.common import parse_header\n\n"
            "def lookup(t):\n"
            "  return parse_header(t)\n"
        ),
    }
    diffs = {
        "pkg/common.py": (
            "--- a/pkg/common.py\n+++ b/pkg/common.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def parse_header(text, allow_block_scalars=False):\n"
            "-  return text\n"
            "+  return text.strip()\n"
        ),
        "pkg/worker.py": (
            "--- a/pkg/worker.py\n+++ b/pkg/worker.py\n"
            "@@ -3,4 +3,6 @@\n"
            "+def check_audit_recipient(addr):\n"
            "+  return '@' in addr\n"
            " def run(t):\n"
            "-  dead_helper(1)\n"
            "-  return parse_header(t, allow_block_scalars=True)\n"
            "+  return parse_header(t)\n"
        ),
    }
    out = self.di.build_diff_index(
        prod, diffs, {"tests/test_c.py": "dead_helper(2)\n"}
    )
    self.assertIn("`dead_helper`", out)
    self.assertIn("0 remaining prod ref(s) [NONE]; 1 test mention(s)", out)
    self.assertIn("param `allow_block_scalars=`", out)
    self.assertIn("0 remaining prod kwarg call(s)", out)
    self.assertIn("`check_audit_recipient(addr)`", out)
    self.assertIn("`validate_recipient_email`", out)
    self.assertIn("pkg/unchanged_caller.py:4 [unchanged]", out)
    self.assertIn("1 in unchanged files", out)

  def test_python_syntax_error_falls_back_cleanly(self):
    prod = {
        "pkg/broken.py": "def compute_quota(x):\n  return (x +\n",
        "pkg/caller.py": "def go():\n  return compute_quota(1)\n",
    }
    diffs = {
        "pkg/broken.py": (
            "--- a/pkg/broken.py\n+++ b/pkg/broken.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def compute_quota(x):\n"
            "-  return x\n"
            "+  return (x +\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("python-syntax-fallback", out)
    self.assertIn("pkg/caller.py:2 [unchanged]", out)

  def test_go_methods_orphan_comments_ignored_and_unchanged_caller(self):
    prod = {
        "internal/auth/token.go": (
            "package auth\n\n"
            "type Verifier struct {\n  secret string\n}\n\n"
            "func (v *Verifier) VerifyToken(raw string) (string, error) {\n"
            "  return raw, nil\n"
            "}\n\n"
            "func legacyDigest(raw string) string {\n"
            "  return raw\n"
            "}\n"
        ),
        "internal/api/handler.go": (
            "package api\n\n"
            "// legacyDigest(x) is only mentioned in a comment!\n"
            "func Handle(v *Verifier, tok string) string {\n"
            '  s := "legacyDigest(fake)"\n'
            "  u, _ := v.VerifyToken(tok)\n"
            "  return u + s\n"
            "}\n"
        ),
        "internal/cli/login.go": (
            "package cli\n\n"
            "func Login(v *Verifier, tok string) {\n"
            "  _, _ = v.VerifyToken(tok)\n"
            "}\n"
        ),
    }
    diffs = {
        "internal/auth/token.go": (
            "--- a/internal/auth/token.go\n+++ b/internal/auth/token.go\n"
            "@@ -7,3 +7,3 @@\n"
            " func (v *Verifier) VerifyToken(raw string) (string, error) {\n"
            "-  return legacyDigest(raw), nil\n"
            "+  return raw, nil\n"
            " }\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("`auth/token.go` (go)", out)
    self.assertIn("`legacyDigest` [approx]", out)
    self.assertIn("0 remaining prod ref(s) [NONE]", out)
    self.assertIn("`Verifier.VerifyToken`", out)
    self.assertIn("api/handler.go:6 [unchanged]", out)
    self.assertIn("cli/login.go:4 [unchanged]", out)

  def test_typescript_arrow_class_method_and_sibling(self):
    prod = {
        "src/paths.ts": (
            "export const normalizeTenantPath = (root: string, rel: string):"
            " string => {\n  return `${root}/${rel}`;\n};\nexport function"
            " unusedSlugGuard(s: string): boolean {\n  return s.length >"
            " 0;\n}\n"
        ),
        "src/server.ts": (
            "export class UploadServer {\n"
            "  async saveFile(root: string, rel: string): Promise<string> {\n"
            "    return normalizeTenantPath(root, rel);\n"
            "  }\n"
            "}\n"
        ),
        "src/export.ts": (
            "export function sanitizeTenantSlug(s: string): string {\n"
            "  return s.trim();\n"
            "}\n"
        ),
    }
    diffs = {
        "src/paths.ts": (
            "--- a/src/paths.ts\n+++ b/src/paths.ts\n@@ -1,3 +1,3 @@\n export"
            " const normalizeTenantPath = (root: string, rel: string): string"
            " => {\n-  if (!unusedSlugGuard(rel)) return root;\n   return"
            " `${root}/${rel}`;\n };\n"
        ),
        "src/export.ts": (
            "--- a/src/export.ts\n+++ b/src/export.ts\n"
            "@@ -0,0 +1,3 @@\n"
            "+export function sanitizeTenantSlug(s: string): string {\n"
            "+  return s.trim();\n"
            "+}\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("`unusedSlugGuard` [approx]", out)
    self.assertIn("0 remaining prod ref(s)", out)
    self.assertIn("src/server.ts:3 [unchanged]", out)
    self.assertIn("sanitizeTenantSlug", out)
    self.assertIn("`normalizeTenantPath`", out)

  def test_rust_lifetimes_and_impl_methods(self):
    prod = {
        "src/store.rs": (
            "pub struct Store<'a> { name: &'a str }\n"
            "impl<'a> Store<'a> {\n"
            "  pub fn fetch_record(&self, id: &'a str) -> &'a str {\n"
            "    id\n"
            "  }\n"
            "}\n"
            "fn old_checksum(s: &str) -> usize { s.len() }\n"
        ),
        "src/main.rs": 'fn main() {\n  let r = store.fetch_record("abc");\n}\n',
    }
    diffs = {
        "src/store.rs": (
            "--- a/src/store.rs\n+++ b/src/store.rs\n"
            "@@ -3,3 +3,3 @@\n"
            "   pub fn fetch_record(&self, id: &'a str) -> &'a str {\n"
            "-    let _ = old_checksum(id);\n"
            "     id\n"
            "   }\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("`old_checksum` [approx]", out)
    self.assertIn("0 remaining prod ref(s)", out)
    self.assertIn("`Store::fetch_record`", out)
    self.assertIn("src/main.rs:2 [unchanged]", out)

  def test_shell_functions_without_parens_and_cmd_substitution(self):
    prod = {
        "scripts/lib.sh": (
            "#!/usr/bin/env bash\n"
            "quote_target() {\n"
            "  printf '%s\\n' \"$1\"\n"
            "}\n"
            "function obsolete_lock {\n"
            "  echo lock\n"
            "}\n"
        ),
        "scripts/deploy.sh": (
            "#!/usr/bin/env bash\n"
            "# obsolete_lock in comment\n"
            'target="$(quote_target "$1")"\n'
            'echo "$target"\n'
        ),
    }
    diffs = {
        "scripts/lib.sh": (
            "--- a/scripts/lib.sh\n+++ b/scripts/lib.sh\n"
            "@@ -2,3 +2,3 @@\n"
            " quote_target() {\n"
            "-  obsolete_lock\n"
            "   printf '%s\\n' \"$1\"\n"
            " }\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("`obsolete_lock` [approx]", out)
    self.assertIn("0 remaining prod ref(s)", out)
    self.assertIn("scripts/deploy.sh:3 [unchanged]", out)

  def test_java_and_cpp_basic(self):
    prod = {
        "src/Auth.java": (
            "public class Auth {\n"
            "  public boolean checkRole(String role) {\n"
            "    return role != null;\n"
            "  }\n"
            "}\n"
        ),
        "src/Gate.java": (
            "public class Gate {\n"
            "  public void enter(Auth a) {\n"
            '    a.checkRole("admin");\n'
            "  }\n"
            "}\n"
        ),
        "native/hash.cc": "int compute_digest(int x)\n{\n  return x * 2;\n}\n",
        "native/app.cc": "int run_app() {\n  return compute_digest(4);\n}\n",
    }
    diffs = {
        "src/Auth.java": (
            "--- a/src/Auth.java\n+++ b/src/Auth.java\n@@ -2,2 +2,2 @@\n- "
            " return false;\n+  return role != null;\n"
        ),
        "native/hash.cc": (
            "--- a/native/hash.cc\n+++ b/native/hash.cc\n@@ -2,2 +2,2 @@\n- "
            " return x;\n+  return x * 2;\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("src/Gate.java:3 [unchanged]", out)
    self.assertIn("native/app.cc:2 [unchanged]", out)

  def test_unindexed_fallback_and_basename_refs(self):
    prod = {
        "queries/retrieval.sql": "SELECT id FROM docs WHERE active = TRUE;\n",
        "tools/loader.py": "SQL_PATH = 'queries/retrieval.sql'\n",
        "config/policy.yaml": "allow_external: false\n",
    }
    diffs = {
        "queries/retrieval.sql": (
            "--- a/queries/retrieval.sql\n+++ b/queries/retrieval.sql\n@@ -1 +1"
            " @@\n-SELECT id FROM docs;\n+SELECT id FROM docs WHERE active ="
            " TRUE;\n"
        ),
        "config/policy.yaml": (
            "--- a/config/policy.yaml\n+++ b/config/policy.yaml\n"
            "@@ -1 +1 @@\n-allow_external: true\n+allow_external: false\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("2 unindexed", out)
    self.assertIn("Unindexed changed files", out)
    self.assertIn("`queries/retrieval.sql`", out)
    self.assertIn("tools/loader.py:1 [unchanged]", out)
    self.assertIn(
        "`config/policy.yaml` (basename mentions in other prod files: NONE)",
        out,
    )

  def test_collision_free_short_paths(self):
    prod = {
        "a/pkg/util.go": (
            "package pkg\nfunc SharedCalc(x int) int {\n  return x + 1\n}\n"
        ),
        "b/pkg/util.go": (
            "package pkg\nfunc Other() int {\n  return SharedCalc(2)\n}\n"
        ),
    }
    diffs = {
        "a/pkg/util.go": (
            "--- a/a/pkg/util.go\n+++ b/a/pkg/util.go\n@@ -2,2 +2,2 @@\n- "
            " return x\n+  return x + 1\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertIn("a/pkg/util.go:2-4", out)
    self.assertIn("b/pkg/util.go:3 [unchanged]", out)

  def test_split_unified_diff_and_cli(self):
    multi = (
        "diff --git a/a.go b/a.go\n"
        "--- a/a.go\n+++ b/a.go\n"
        "@@ -1,2 +1,2 @@\n func Foo() {\n-  return\n+  return\n }\n"
        "diff --git a/b.sql b/b.sql\n"
        "--- a/b.sql\n+++ b/b.sql\n"
        "@@ -1 +1 @@\n-SELECT 1;\n+SELECT 2;\n"
    )
    parts = self.di.split_unified_diff(multi)
    self.assertEqual(sorted(parts), ["a.go", "b.sql"])
    with tempfile.TemporaryDirectory() as td:
      root = Path(td)
      (root / "a.go").write_text("func Foo() {\n  return\n}\n")
      (root / "b.sql").write_text("SELECT 2;\n")
      (root / "c.go").write_text("func Bar() { Foo() }\n")
      df = root / "all.diff"
      df.write_text(multi)
      oi = root / "idx.md"
      osym = root / "sym.md"
      rc = self.di.main([
          "--repo-root",
          str(root),
          "--prod-file",
          "a.go",
          "--prod-file",
          "b.sql",
          "--prod-file",
          "c.go",
          "--diff-file",
          str(df),
          "--out-index",
          str(oi),
          "--out-symbols",
          str(osym),
      ])
      self.assertEqual(rc, 0)
      self.assertIn("c.go:1 [unchanged]", oi.read_text())
      self.assertNotIn("## 4. Production Top-Level", oi.read_text())
      self.assertIn("## 4. Production Top-Level", osym.read_text())

  def test_cross_language_main_filtered_and_prefix_map(self):
    prod = {
        "deep/nested/tools/a.py": "def main():\n  return 0\n",
        "deep/nested/tools/b.py": "def main():\n  return 1\nmain()\n",
        "deep/nested/scripts/run.sh": (
            "#!/bin/bash\nmain() {\n  echo hi\n}\nmain\n"
        ),
    }
    diffs = {
        "deep/nested/tools/a.py": (
            "--- a/deep/nested/tools/a.py\n+++ b/deep/nested/tools/a.py\n@@"
            " -1,2 +1,2 @@\n def main():\n-  return 1\n+  return 0\n"
        ),
    }
    out = self.di.build_diff_index(prod, diffs)
    self.assertNotIn("scripts/run.sh:5", out)
    self.assertNotIn("tools/b.py:3", out)
    self.assertIn("`tools/` = `deep/nested/tools/`", out)

  def test_split_unified_diff_hg_header_and_removed_sql_comment(self):
    multi = (
        "diff -r 000000000000 q.sql\n"
        "--- a/q.sql\tThu Jan 01 00:00:00 1970 +0000\n"
        "+++ b/q.sql\tThu Jan 01 00:00:00 1970 +0000\n"
        "@@ -1,2 +1,2 @@\n"
        "--- old sql comment\n"
        "+-- new sql comment\n"
        " SELECT 1;\n"
        "diff -r 000000000000 r.py\n"
        "--- a/r.py\n"
        "+++ b/r.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    parts = self.di.split_unified_diff(multi)
    self.assertEqual(sorted(parts), ["q.sql", "r.py"])
    self.assertIn("--- old sql comment", parts["q.sql"])
    self.assertIn("+-- new sql comment", parts["q.sql"])

  def test_read_plan_per_file_escalation_rules(self):
    pad = "\n".join(
        f"def untouched_{i}(x):\n  return x + {i}\n" for i in range(40)
    )
    files = {
        "pkg/clean_small.py": f"def target(x):\n  return x + 1\n\n{pad}\n",
        "pkg/unclean.py": f"def target(x):\n  return x + 1\n\n{pad}\n",
        "pkg/no_diff.py": f"def target(x):\n  return x + 1\n\n{pad}\n",
        "pkg/prose_diff.py": f"def target(x):\n  return x + 1\n\n{pad}\n",
        "pkg/brand_new.py": "def added():\n  return 1\n",
        "pkg/heavy.py": "def only_fn(x):\n  return x + 1\n",
    }
    tiny_diff = (
        "--- a/{p}\n+++ b/{p}\n@@ -1,2 +1,2 @@\n"
        " def target(x):\n-  return x\n+  return x + 1\n"
    )
    diffs = {
        "pkg/clean_small.py": tiny_diff.format(p="pkg/clean_small.py"),
        "pkg/unclean.py": tiny_diff.format(p="pkg/unclean.py"),
        "pkg/prose_diff.py": "Updated target to add 1.",
        "pkg/heavy.py": (
            "--- a/pkg/heavy.py\n+++ b/pkg/heavy.py\n@@ -1,2 +1,2 @@\n"
            " def only_fn(x):\n-  return x\n+  return x + 1\n"
        ),
    }
    plan = self.di.compute_read_plan(
        files,
        diffs,
        target_files=sorted(files),
        iteration=2,
        clean_audited=[
            "pkg/clean_small.py",
            "pkg/no_diff.py",
            "pkg/prose_diff.py",
            "pkg/heavy.py",
        ],
        new_files=["pkg/brand_new.py"],
        amended_requirements=["INV-3"],
    )
    by_path = {d.path: d for d in plan.decisions}
    self.assertEqual(by_path["pkg/clean_small.py"].mode, "delta")
    self.assertEqual(by_path["pkg/clean_small.py"].reasons, ())
    self.assertTrue(by_path["pkg/clean_small.py"].attach_diff)

    self.assertEqual(by_path["pkg/unclean.py"].mode, "full")
    self.assertEqual(
        by_path["pkg/unclean.py"].reasons, ("no_clean_full_audit",)
    )
    # Small diff stays attached so auditors can tell regressions from misses.
    self.assertTrue(by_path["pkg/unclean.py"].attach_diff)

    self.assertEqual(by_path["pkg/no_diff.py"].mode, "full")
    self.assertEqual(by_path["pkg/no_diff.py"].reasons, ("no_exact_diff",))
    self.assertFalse(by_path["pkg/no_diff.py"].attach_diff)

    self.assertEqual(by_path["pkg/prose_diff.py"].mode, "full")
    self.assertEqual(by_path["pkg/prose_diff.py"].reasons, ("no_exact_diff",))

    self.assertEqual(by_path["pkg/brand_new.py"].mode, "full")
    self.assertIn("new_file", by_path["pkg/brand_new.py"].reasons)
    self.assertFalse(by_path["pkg/brand_new.py"].attach_diff)

    self.assertEqual(by_path["pkg/heavy.py"].mode, "full")
    self.assertEqual(
        by_path["pkg/heavy.py"].reasons, ("diff_overhead_ge_file",)
    )
    # Giant diff is not attached on top of a full read triggered by overhead.
    self.assertFalse(by_path["pkg/heavy.py"].attach_diff)
    self.assertEqual(
        by_path["pkg/heavy.py"].estimated_read_bytes,
        by_path["pkg/heavy.py"].file_bytes,
    )

    self.assertTrue(plan.design_amended)
    self.assertEqual(plan.amended_requirements, ("INV-3",))
    self.assertEqual(len(plan.shards), 1)
    self.assertFalse(plan.to_dict()["sharded"])

  def test_read_plan_first_round_force_full_and_standalone_untracked(self):
    pad = "\n".join(f"def keep_{i}():\n  return {i}\n" for i in range(40))
    files = {"a.py": f"def f():\n  return 2\n\n{pad}\n"}
    diffs = {
        "a.py": (
            "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n def f():\n-  return 1\n+"
            "  return 2\n"
        )
    }
    r1 = self.di.compute_read_plan(files, diffs, iteration=1, clean_audited=["a.py"])
    self.assertEqual(r1.decisions[0].mode, "full")
    self.assertEqual(r1.decisions[0].reasons, ("first_round",))
    self.assertFalse(r1.decisions[0].attach_diff)

    sweep = self.di.compute_read_plan(
        files, diffs, iteration=3, clean_audited=["a.py"], force_full=True
    )
    self.assertEqual(sweep.decisions[0].mode, "full")
    self.assertEqual(sweep.decisions[0].reasons, ("full_sweep",))
    self.assertFalse(sweep.decisions[0].attach_diff)

    # Standalone --diff (clean_audited=None) skips clean-audit enforcement.
    standalone = self.di.compute_read_plan(
        files, diffs, iteration=2, clean_audited=None
    )
    self.assertFalse(standalone.clean_audit_tracking)
    self.assertEqual(standalone.decisions[0].mode, "delta")

    # Empty clean set with tracking enabled escalates to full.
    empty_clean = self.di.compute_read_plan(
        files, diffs, iteration=2, clean_audited=[]
    )
    self.assertTrue(empty_clean.clean_audit_tracking)
    self.assertEqual(empty_clean.decisions[0].mode, "full")
    self.assertEqual(empty_clean.decisions[0].reasons, ("no_clean_full_audit",))

  def test_enclosing_changed_bytes_merges_overlapping_ranges(self):
    src = "def big():\n  a = 1\n  b = 2\n  c = 3\n  return a + b + c\n"
    diff = (
        "--- a/x.py\n+++ b/x.py\n"
        "@@ -2,1 +2,1 @@\n-  a = 0\n+  a = 1\n"
        "@@ -4,1 +4,1 @@\n-  c = 0\n+  c = 3\n"
    )
    enc = self.di.enclosing_changed_bytes(src, diff, [(1, 5), (2, 4)])
    self.assertEqual(enc, len(src.encode("utf-8")))

  def test_plan_shards_directory_cohesion_oversized_and_design_budget(self):
    files = {
        "alpha/a1.py": "x" * 300,
        "alpha/a2.py": "x" * 300,
        "beta/b1.py": "x" * 350,
        "beta/b2.py": "x" * 350,
        "gamma/huge.py": "x" * 1200,
    }
    plan = self.di.compute_read_plan(
        files, {}, iteration=1, design_bytes=200, max_shard_bytes=1000
    )
    self.assertFalse(plan.design_exceeds_budget)
    self.assertTrue(plan.to_dict()["sharded"])
    shard_sets = [set(s.files) for s in plan.shards]
    self.assertIn({"alpha/a1.py", "alpha/a2.py"}, shard_sets)
    self.assertIn({"beta/b1.py", "beta/b2.py"}, shard_sets)
    self.assertIn({"gamma/huge.py"}, shard_sets)
    huge_shard = [s for s in plan.shards if s.files == ("gamma/huge.py",)][0]
    self.assertTrue(huge_shard.oversized_single_file)
    for s in plan.shards:
      if not s.oversized_single_file:
        self.assertLessEqual(s.total_bytes_with_design, 1000)

    # Design exceeding budget uses 25% fallback without crashing.
    big_design = self.di.compute_read_plan(
        {"a.py": "x" * 100, "b.py": "x" * 100, "c.py": "x" * 100},
        {},
        iteration=1,
        design_bytes=1200,
        max_shard_bytes=1000,
    )
    self.assertTrue(big_design.design_exceeds_budget)
    self.assertEqual(len(big_design.shards), 2)

    with self.assertRaisesRegex(ValueError, "positive"):
      self.di.plan_shards([], max_shard_bytes=0)

  def test_cli_out_plan_only_and_clean_audited_file_formats(self):
    with tempfile.TemporaryDirectory() as td:
      root = Path(td)
      pad = "\n".join(f"def k_{i}():\n  return {i}\n" for i in range(40))
      (root / "a.py").write_text(f"def f():\n  return 2\n\n{pad}\n")
      (root / "b.py").write_text(f"def g():\n  return 2\n\n{pad}\n")
      (root / "design.md").write_text("# Design\n" + "d" * 100)
      clean_json = root / "clean.json"
      clean_json.write_text(json.dumps({"CleanFullAuditedFiles": ["./a.py"]}))
      clean_txt = root / "clean.txt"
      clean_txt.write_text("# comment\n\nb.py\n")
      self.assertEqual(
          self.di.load_clean_audited(list_files=[clean_json, clean_txt]),
          {"a.py", "b.py"},
      )

      # Iteration 1 plan-only (no --out-index, no --diff-file).
      plan_r1 = root / "plan_r1.json"
      rc = self.di.main([
          "--repo-root",
          str(root),
          "--target-file",
          "a.py",
          "--target-file",
          "b.py",
          "--iteration",
          "1",
          "--design-file",
          "design.md",
          "--out-plan",
          str(plan_r1),
      ])
      self.assertEqual(rc, 0)
      data_r1 = json.loads(plan_r1.read_text())
      self.assertEqual(data_r1["read_mode"], {"a.py": "full", "b.py": "full"})
      self.assertEqual(data_r1["design_bytes"], 109)

      # Iteration 2 with both --out-index and --out-plan.
      df = root / "r2.diff"
      df.write_text(
          "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n def f():\n-  return 1\n+ "
          " return 2\n--- a/b.py\n+++ b/b.py\n@@ -1,2 +1,2 @@\n def g():\n- "
          " return 1\n+  return 2\n"
      )
      plan_r2 = root / "plan_r2.json"
      idx_r2 = root / "idx_r2.md"
      rc = self.di.main([
          "--repo-root",
          str(root),
          "--prod-file",
          "a.py",
          "--prod-file",
          "b.py",
          "--diff-file",
          str(df),
          "--iteration",
          "2",
          "--clean-audited-file",
          str(clean_json),
          "--out-index",
          str(idx_r2),
          "--out-plan",
          str(plan_r2),
      ])
      self.assertEqual(rc, 0)
      data_r2 = json.loads(plan_r2.read_text())
      self.assertEqual(data_r2["read_mode"], {"a.py": "delta", "b.py": "full"})
      self.assertIn(
          "## Read-Mode & Shard Plan (deterministic)", idx_r2.read_text()
      )


class AntigravityDiffIndexTest(_DiffIndexTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeDiffIndexTest(_DiffIndexTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexDiffIndexTest(_DiffIndexTests, unittest.TestCase):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
