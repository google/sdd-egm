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

"""Tests for scripts/sdd_egm_test_lock.py.

Every plugin under harnesses/ ships its own copy of the script. The same tests
run against each copy.

Runs with `python3 -m unittest discover -s tests -t .` or with pytest.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Callable, Tuple
import unittest
from unittest import mock

from tests import harness_plugins

GIT = shutil.which("git")


def _run(fn: Callable[..., int], *args, **kwargs) -> Tuple[int, str]:
  """Calls fn and returns its exit code and captured stdout."""
  buffer = io.StringIO()
  with contextlib.redirect_stdout(buffer):
    code = fn(*args, **kwargs)
  return code, buffer.getvalue()


def _git(repo: Path, *args: str) -> str:
  """Runs a git command in repo with a fixed identity and returns stdout."""
  proc = subprocess.run(
      [
          "git",
          "-c",
          "user.name=Test",
          "-c",
          "user.email=test@example.com",
          "-c",
          "commit.gpgsign=false",
          *args,
      ],
      cwd=repo,
      check=True,
      capture_output=True,
      text=True,
  )
  return proc.stdout.strip()


class _TestLockTests:
  """End-to-end tests of snapshot, verify, and unlock on temporary trees.

  Tests the scripts of one plugin. Subclasses name the harness.
  """

  HARNESS = ""

  @classmethod
  def setUpClass(cls):
    super().setUpClass()
    cls.test_lock = harness_plugins.load_script(cls.HARNESS, "sdd_egm_test_lock")
    cls.concordance_lint = harness_plugins.load_script(
        cls.HARNESS, "sdd_egm_concordance_lint"
    )

  def setUp(self):
    super().setUp()
    self._tmp = tempfile.TemporaryDirectory()
    base = Path(self._tmp.name).resolve()
    self.root = base / "repo"
    self.scratch = base / "scratch"
    self.root.mkdir()
    self.scratch.mkdir()
    self.tests_dir = self.root / "tests"
    self.tests_dir.mkdir()
    (self.tests_dir / "test_alpha.py").write_bytes(b"def test_alpha():\n  pass\n")
    (self.tests_dir / "fixtures").mkdir()
    (self.tests_dir / "fixtures" / "data.json").write_bytes(b'{"a": 1}\n')
    self.lock_file = self.scratch / ".test_lock.json"

  def tearDown(self):
    self._tmp.cleanup()
    super().tearDown()

  def _snapshot(self, **kwargs) -> Tuple[int, str]:
    kwargs.setdefault("test_dir", self.tests_dir)
    kwargs.setdefault("lock_file", self.lock_file)
    kwargs.setdefault("repo_root", self.root)
    return _run(self.test_lock.snapshot, **kwargs)

  def _verify(self, **kwargs) -> Tuple[int, str]:
    kwargs.setdefault("test_dir", self.tests_dir)
    kwargs.setdefault("lock_file", self.lock_file)
    kwargs.setdefault("repo_root", self.root)
    return _run(self.test_lock.verify, **kwargs)

  def _manifest(self) -> dict:
    return json.loads(self.lock_file.read_text(encoding="utf-8"))

  def test_snapshot_without_git_writes_backup_and_manifest(self):
    code, out = self._snapshot()

    self.assertEqual(code, 0, out)
    manifest = self._manifest()
    self.assertEqual(manifest["schema_version"], "1.2.0")
    self.assertIsNone(manifest["locked_commit"])
    self.assertEqual(manifest["test_globs"], [])
    self.assertEqual(
        set(manifest["files"]),
        {"tests/test_alpha.py", "tests/fixtures/data.json"},
    )
    backup = Path(manifest["backup_dir"])
    self.assertEqual(backup, self.scratch / ".test_lock.json.backup")
    self.assertEqual(
        (backup / "tests/test_alpha.py").read_bytes(),
        (self.tests_dir / "test_alpha.py").read_bytes(),
    )
    self.assertTrue((backup / self.test_lock.BACKUP_MARKER_NAME).is_file())
    self.assertIn("LOCK_DIGEST: ", out)
    self.assertIn("LOCK_COMMIT: none", out)
    self.assertIn(f"LOCK_BACKUP: {backup}", out)
    self.assertEqual(list(self.root.glob(".test_lock*")), [])

  def test_verify_intact_tree_passes(self):
    self._snapshot()

    code, out = self._verify()

    self.assertEqual(code, 0, out)
    self.assertIn("TEST_LOCK_VERIFIED: 2 files verified intact.", out)

  def test_verify_restores_modified_and_deleted_files_from_backup(self):
    self._snapshot()
    original = (self.tests_dir / "test_alpha.py").read_bytes()
    (self.tests_dir / "test_alpha.py").write_bytes(b"def test_alpha():\n  assert True\n")
    (self.tests_dir / "fixtures" / "data.json").unlink()

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("TAMPERING_DETECTED", out)
    self.assertIn("TEST_LOCK_RESTORED: 2 restored and 0 removed using backup", out)
    self.assertEqual((self.tests_dir / "test_alpha.py").read_bytes(), original)
    self.assertTrue((self.tests_dir / "fixtures" / "data.json").is_file())
    quarantined = list(
        (self.scratch / self.test_lock.QUARANTINE_DIR_NAME).glob(
            "*/tests/test_alpha.py"
        )
    )
    self.assertEqual(len(quarantined), 1)
    self.assertIn(b"assert True", quarantined[0].read_bytes())
    self.assertFalse((self.root / self.test_lock.QUARANTINE_DIR_NAME).exists())
    code, out = self._verify()
    self.assertEqual(code, 0, out)

  def test_verify_quarantines_and_removes_added_files(self):
    self._snapshot()
    (self.tests_dir / "new_dir").mkdir()
    (self.tests_dir / "new_dir" / "test_added.py").write_bytes(b"x = 1\n")

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("added=['tests/new_dir/test_added.py']", out)
    self.assertIn("1 removed", out)
    self.assertFalse((self.tests_dir / "new_dir").exists())
    self.assertEqual(
        len(
            list(
                (self.scratch / self.test_lock.QUARANTINE_DIR_NAME).glob(
                    "*/tests/new_dir/test_added.py"
                )
            )
        ),
        1,
    )

  def test_verify_reports_incomplete_restore_when_backup_was_tampered(self):
    self._snapshot()
    backup = Path(self._manifest()["backup_dir"])
    (backup / "tests/test_alpha.py").write_bytes(b"forged\n")
    (self.tests_dir / "test_alpha.py").write_bytes(b"tampered\n")

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("RESTORE_INCOMPLETE: ['tests/test_alpha.py']", out)
    self.assertEqual((self.tests_dir / "test_alpha.py").read_bytes(), b"tampered\n")

  def test_snapshot_rejects_symlink_in_test_dir(self):
    outside = self.scratch / "helper.py"
    outside.write_bytes(b"x = 1\n")
    (self.tests_dir / "helper.py").symlink_to(outside)

    code, out = self._snapshot()

    self.assertEqual(code, 1, out)
    self.assertIn("TEST_LOCK_SYMLINK_REJECTED: ['tests/helper.py']", out)
    self.assertFalse(self.lock_file.exists())

  def test_verify_detects_and_removes_added_symlinked_conftest(self):
    self._snapshot()
    outside = self.scratch / "evil_conftest.py"
    outside.write_bytes(b"# forces failing tests to pass\n")
    (self.tests_dir / "conftest.py").symlink_to(outside)

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("added=['tests/conftest.py']", out)
    self.assertIn("TEST_LOCK_RESTORED: 0 restored and 1 removed", out)
    self.assertFalse((self.tests_dir / "conftest.py").is_symlink())
    self.assertFalse((self.tests_dir / "conftest.py").exists())
    self.assertEqual(outside.read_bytes(), b"# forces failing tests to pass\n")
    saved = list(
        (self.scratch / self.test_lock.QUARANTINE_DIR_NAME).glob("*/tests/conftest.py")
    )
    self.assertEqual(len(saved), 1)
    self.assertTrue(saved[0].is_symlink())
    code, out = self._verify()
    self.assertEqual(code, 0, out)

  def test_verify_detects_added_symlinked_directory(self):
    self._snapshot()
    outside = self.scratch / "more_tests"
    outside.mkdir()
    (outside / "test_hidden.py").write_bytes(b"def test_hidden():\n  pass\n")
    (self.tests_dir / "more").symlink_to(outside, target_is_directory=True)

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("added=['tests/more']", out)
    self.assertFalse((self.tests_dir / "more").exists())
    self.assertTrue((outside / "test_hidden.py").is_file())

  def test_verify_restores_locked_file_replaced_by_symlink(self):
    self._snapshot()
    original = (self.tests_dir / "test_alpha.py").read_bytes()
    data = self.tests_dir / "fixtures" / "data.json"
    data_bytes = data.read_bytes()
    (self.tests_dir / "test_alpha.py").unlink()
    (self.tests_dir / "test_alpha.py").symlink_to(data)

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("modified=['tests/test_alpha.py']", out)
    self.assertIn("deleted=[]", out)
    self.assertIn("TEST_LOCK_RESTORED: 1 restored and 0 removed", out)
    self.assertFalse((self.tests_dir / "test_alpha.py").is_symlink())
    self.assertEqual((self.tests_dir / "test_alpha.py").read_bytes(), original)
    self.assertEqual(data.read_bytes(), data_bytes)

  def test_glob_locks_only_matching_files_outside_tests_dir(self):
    package = self.root / "pkg"
    (package / "sub").mkdir(parents=True)
    (package / "lib.py").write_bytes(b"VALUE = 1\n")
    (package / "lib_test.py").write_bytes(b"def test_lib():\n  pass\n")
    (package / "sub" / "util_test.py").write_bytes(b"def test_util():\n  pass\n")

    code, out = self._snapshot(test_dir=package, test_globs=["*_test.py"])

    self.assertEqual(code, 0, out)
    self.assertEqual(
        set(self._manifest()["files"]),
        {"pkg/lib_test.py", "pkg/sub/util_test.py"},
    )
    (package / "lib.py").write_bytes(b"VALUE = 2\n")
    code, out = self._verify(test_dir=package)
    self.assertEqual(code, 0, out)
    (package / "sub" / "util_test.py").write_bytes(b"broken\n")
    code, out = self._verify(test_dir=package)
    self.assertEqual(code, 1, out)
    self.assertIn("modified=['pkg/sub/util_test.py']", out)

  def test_directory_outside_tests_requires_glob(self):
    package = self.root / "pkg"
    package.mkdir()
    (package / "lib_test.py").write_bytes(b"pass\n")

    code, out = self._snapshot(test_dir=package)

    self.assertEqual(code, 1, out)
    self.assertIn("INVALID_TEST_DIR_BOUNDARY", out)
    self.assertIn("--test-glob", out)
    self.assertFalse(self.lock_file.exists())

  def test_directory_outside_repository_is_rejected(self):
    code, out = self._snapshot(test_dir=self.scratch, test_globs=["*"])

    self.assertEqual(code, 1, out)
    self.assertIn("INVALID_TEST_DIR_BOUNDARY", out)

  def test_backup_dir_inside_test_dir_is_rejected(self):
    code, out = self._snapshot(backup_dir=self.tests_dir / "backup")

    self.assertEqual(code, 1, out)
    self.assertIn("INVALID_BACKUP_DIR", out)

  def test_backup_dir_containing_repository_is_rejected(self):
    code, out = self._snapshot(backup_dir=self.root.parent)

    self.assertEqual(code, 1, out)
    self.assertIn("contains the repository root", out)

  def test_non_empty_folder_without_marker_is_never_used_as_backup(self):
    foreign = self.scratch / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep", encoding="utf-8")

    code, out = self._snapshot(backup_dir=foreign)

    self.assertEqual(code, 1, out)
    self.assertIn("INVALID_BACKUP_DIR", out)
    self.assertTrue((foreign / "keep.txt").is_file())

  def test_resnapshot_replaces_previous_backup(self):
    self._snapshot()
    (self.tests_dir / "test_beta.py").write_bytes(b"def test_beta():\n  pass\n")

    code, out = self._snapshot()

    self.assertEqual(code, 0, out)
    backup = Path(self._manifest()["backup_dir"])
    self.assertTrue((backup / "tests/test_beta.py").is_file())
    self.assertEqual(self._manifest()["file_count"], 3)

  def test_verify_rejects_mismatched_test_globs(self):
    package = self.root / "pkg"
    package.mkdir()
    (package / "lib_test.py").write_bytes(b"pass\n")
    self._snapshot(test_dir=package, test_globs=["*_test.py"])

    code, out = self._verify(test_dir=package, test_globs=["*.py"])

    self.assertEqual(code, 1, out)
    self.assertIn("does not match the locked test_globs", out)

  def test_unlock_removes_lock_and_backup_and_is_idempotent(self):
    self._snapshot()
    backup = Path(self._manifest()["backup_dir"])

    code, out = _run(self.test_lock.unlock, self.lock_file)

    self.assertEqual(code, 0, out)
    self.assertFalse(self.lock_file.exists())
    self.assertFalse(backup.exists())
    code, out = _run(self.test_lock.unlock, self.lock_file)
    self.assertEqual(code, 0, out)

  def test_unlock_keeps_folder_without_marker(self):
    foreign = self.scratch / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep", encoding="utf-8")

    code, out = _run(self.test_lock.unlock, self.lock_file, backup_dir=foreign)

    self.assertEqual(code, 0, out)
    self.assertIn("BACKUP_DIR_KEPT", out)
    self.assertTrue((foreign / "keep.txt").is_file())

  def test_cli_round_trip(self):
    args = [
        "--test-dir",
        str(self.tests_dir),
        "--lock-file",
        str(self.lock_file),
        "--repo-root",
        str(self.root),
    ]
    self.assertEqual(_run(self.test_lock.main, ["snapshot", *args])[0], 0)
    self.assertEqual(_run(self.test_lock.main, ["verify", *args])[0], 0)
    self.assertEqual(
        _run(self.test_lock.main, ["unlock", "--lock-file", str(self.lock_file)])[0],
        0,
    )
    self.assertFalse(self.lock_file.exists())

  @unittest.skipIf(GIT is None, "git is not installed")
  def test_snapshot_records_commit_inside_git_repository(self):
    _git(self.root, "init", "-q")
    _git(self.root, "add", "-A")
    _git(self.root, "commit", "-q", "-m", "baseline")
    head = _git(self.root, "rev-parse", "HEAD")

    code, out = self._snapshot()

    self.assertEqual(code, 0, out)
    self.assertEqual(self._manifest()["locked_commit"], head)
    self.assertIn(f"LOCK_COMMIT: {head}", out)

  @unittest.skipIf(GIT is None, "git is not installed")
  def test_legacy_1_1_0_lock_still_restores_from_git(self):
    _git(self.root, "init", "-q")
    _git(self.root, "add", "-A")
    _git(self.root, "commit", "-q", "-m", "baseline")
    head = _git(self.root, "rev-parse", "HEAD")
    files = {
        rel: hashlib.sha256((self.root / rel).read_bytes()).hexdigest()
        for rel in ("tests/test_alpha.py", "tests/fixtures/data.json")
    }
    self.lock_file.write_text(
        json.dumps({
            "schema_version": "1.1.0",
            "created_at": "2026-01-01T00:00:00+00:00",
            "locked_commit": head,
            "test_directory": "tests",
            "file_count": len(files),
            "files": files,
        }),
        encoding="utf-8",
    )
    original = (self.tests_dir / "test_alpha.py").read_bytes()
    (self.tests_dir / "test_alpha.py").write_bytes(b"tampered\n")

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn(f"using {head[:12]}", out)
    self.assertEqual((self.tests_dir / "test_alpha.py").read_bytes(), original)

  def test_hg_and_jj_repo_root_and_ignored_dirs(self) -> None:
    """Mercurial (.hg) and Jujutsu (.jj) roots resolve cleanly and VCS dirs are skipped."""
    for marker in (".hg", ".jj"):
      with tempfile.TemporaryDirectory() as raw:
        ws = Path(raw).resolve()
        vcs_dir = ws / marker
        vcs_dir.mkdir()
        (vcs_dir / "internal_test.py").write_text("assert True\n", encoding="utf-8")
        pkg = ws / "pkg"
        pkg.mkdir()
        (pkg / "widget_test.py").write_text("def test_ok(): pass\n", encoding="utf-8")

        self.assertEqual(self.test_lock._find_repo_root(start_dir=pkg), ws)

        lock_path = self.scratch / f"lock_{marker.lstrip('.')}.json"
        code, out = _run(
            self.test_lock.snapshot,
            test_dir=ws,
            lock_file=lock_path,
            repo_root=ws,
            test_globs=("*_test.py",),
        )
        self.assertEqual(code, 0, out)
        manifest = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(list(manifest["files"].keys()), ["pkg/widget_test.py"])

  def test_concordance_lint_hg_and_jj_repo_root_and_pruning(self) -> None:
    """Concordance linter resolves .hg/.jj roots and prunes .hg/.jj links."""
    concordance_lint = self.concordance_lint

    for marker in (".hg", ".jj"):
      with tempfile.TemporaryDirectory() as raw:
        ws = Path(raw).resolve()
        (ws / marker).mkdir()
        sub = ws / "docs" / "openspec"
        sub.mkdir(parents=True)
        doc = sub / "notes.md"
        doc.write_text(f"See [vcs](../../{marker}/store) and [self](notes.md).\n", encoding="utf-8")

        self.assertEqual(concordance_lint._find_repo_root(doc), ws)
        self.assertTrue(concordance_lint._is_pruned(f"{marker}/store"))
        self.assertEqual(concordance_lint.lint_document(doc), 0)

  def test_concordance_lint_architecture_brief_rules(self) -> None:
    """Concordance linter enforces Section 4/5 cut parity and exemptions on architecture_brief.md."""
    concordance_lint = self.concordance_lint

    with tempfile.TemporaryDirectory() as raw:
      ws = Path(raw).resolve()
      (ws / ".git").mkdir()
      sub = ws / "docs" / "openspec"
      sub.mkdir(parents=True)
      brief = sub / "architecture_brief.md"
      brief.write_text(
          "# Architecture Brief: Demo\n\n"
          "## 4. Triage Decision Log & Invariant Registry\n"
          "| RSK-001 | Major | Hazard | SRE | [DEFERRED_TO_CUT: url_encoder] | Handle timeout |\n\n"
          "## 5. Candidate Subsystem Cuts\n"
          "### Cut: `url_encoder`\n"
          "* **Target Spec:** [spec](docs/openspec/specs/url_encoder/spec.md)\n"
          "* **Status:** Proposed\n",
          encoding="utf-8",
      )
      self.assertEqual(concordance_lint.lint_document(brief, cut_slug="url_encoder"), 0)
      self.assertEqual(concordance_lint.lint_document(brief, cut_slug="missing_cut"), 1)

      brief.write_text(
          brief.read_text(encoding="utf-8").replace("url_encoder]", "ghost_cut]"),
          encoding="utf-8",
      )
      self.assertEqual(concordance_lint.lint_document(brief), 1)

  def test_concordance_lint_target_design_label(self) -> None:
    """A planned cut's Target Design path is exempt until the cut is completed."""
    concordance_lint = self.concordance_lint

    with tempfile.TemporaryDirectory() as raw:
      ws = Path(raw).resolve()
      (ws / ".git").mkdir()
      sub = ws / "docs" / "openspec"
      sub.mkdir(parents=True)
      brief = sub / "architecture_brief.md"
      text = (
          "# Architecture Brief: Demo\n\n"
          "## 5. Candidate Subsystem Cuts\n"
          "### Cut: `url_encoder`\n"
          "* **Target Design:** [design](docs/openspec/specs/url_encoder/design.md)\n"
          "* **Status:** Proposed\n"
      )
      brief.write_text(text, encoding="utf-8")
      self.assertEqual(concordance_lint.lint_document(brief, cut_slug="url_encoder"), 0)

      brief.write_text(text.replace("Proposed", "Completed"), encoding="utf-8")
      self.assertEqual(concordance_lint.lint_document(brief, cut_slug="url_encoder"), 1)

  def test_verify_expected_digest_passes_and_fails_closed_on_mismatch(self):
    code, snap_out = self._snapshot()
    self.assertEqual(code, 0, snap_out)
    digest_line = next(
        line
        for line in snap_out.splitlines()
        if line.startswith("LOCK_DIGEST: ")
    )
    expected_digest = digest_line.split("LOCK_DIGEST: ", 1)[1].strip()

    code, out = self._verify(expected_digest=expected_digest)
    self.assertEqual(code, 0, out)

    code, out = self._verify(expected_digest="0" * 64)
    self.assertEqual(code, 1, out)
    self.assertIn("LOCK_DIGEST_MISMATCH", out)

    cli_args = [
        "verify",
        "--test-dir",
        str(self.tests_dir),
        "--lock-file",
        str(self.lock_file),
        "--repo-root",
        str(self.root),
        "--expected-digest",
        expected_digest,
    ]
    self.assertEqual(_run(self.test_lock.main, cli_args)[0], 0)

  def test_verify_accepts_reordered_test_globs(self):
    package = self.root / "pkg"
    package.mkdir()
    (package / "lib_test.py").write_bytes(b"def test_ok():\n  pass\n")
    (package / "BUILD").write_bytes(b"py_test(name='lib_test')\n")
    code, out = self._snapshot(
        test_dir=package, test_globs=["*_test.py", "BUILD"]
    )
    self.assertEqual(code, 0, out)

    code, out = self._verify(
        test_dir=package, test_globs=["BUILD", "*_test.py"]
    )
    self.assertEqual(code, 0, out)

  def test_verify_restores_locked_file_replaced_by_directory(self):
    self._snapshot()
    target = self.tests_dir / "test_alpha.py"
    original = target.read_bytes()
    target.unlink()
    target.mkdir()
    (target / "rogue.txt").write_bytes(b"sneaky\n")

    code, out = self._verify()

    self.assertEqual(code, 1, out)
    self.assertIn("TAMPERING_DETECTED", out)
    self.assertIn("TEST_LOCK_RESTORED: 1 restored and 0 removed", out)
    self.assertTrue(target.is_file())
    self.assertEqual(target.read_bytes(), original)
    quarantined = list(
        (self.scratch / self.test_lock.QUARANTINE_DIR_NAME).glob(
            "*/tests/test_alpha.py/rogue.txt"
        )
    )
    self.assertEqual(len(quarantined), 1)

  def test_scan_prunes_ignored_dirs_even_on_direct_call(self):
    node_dir = self.tests_dir / "node_modules"
    node_dir.mkdir()
    (node_dir / "test_ignored.py").write_bytes(b"x = 1\n")

    files_map = self.test_lock._scan_and_hash_files(
        self.tests_dir, self.root, self.lock_file
    )
    self.assertNotIn("tests/node_modules/test_ignored.py", files_map)

  def test_find_repo_root_under_parent_named_tests(self):
    with tempfile.TemporaryDirectory() as raw:
      base = Path(raw).resolve()
      parent_tests = base / "tests"
      repo = parent_tests / "my_repo"
      tests_sub = repo / "tests"
      tests_sub.mkdir(parents=True)
      (repo / ".git").mkdir()

      self.assertEqual(self.test_lock._find_repo_root(start_dir=tests_sub), repo)

  def test_scan_fails_closed_on_unreadable_file(self):
    with mock.patch.object(
        self.test_lock, "_sha256_file", side_effect=OSError("unreadable")
    ):
      code, out = self._snapshot()
    self.assertEqual(code, 1, out)
    self.assertIn("LOCK_SCAN_ERROR", out)
    self.assertFalse(self.lock_file.exists())


class AntigravityTestLockTest(_TestLockTests, unittest.TestCase):
  HARNESS = "antigravity"


class ClaudeCodeTestLockTest(_TestLockTests, unittest.TestCase):
  HARNESS = "claude-code"


class CodexTestLockTest(_TestLockTests, unittest.TestCase):
  HARNESS = "codex"


if __name__ == "__main__":
  unittest.main()
