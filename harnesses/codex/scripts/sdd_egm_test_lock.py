#!/usr/bin/env python3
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

"""Standalone CLI and library for the SDD-EGM test lock.

Records SHA-256 digests of test files, copies each locked file into a backup
folder next to the lock file, verifies the files, and on a mismatch restores
the locked files from that backup while saving the tampered and added files to
a quarantine folder instead of deleting them. No version control system is
required; inside a git repository the current commit is recorded for
reference. The lock lives on disk, so it detects edits rather than preventing
them; callers compare the printed LOCK_DIGEST to notice a lock that was edited
or re-sealed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Sequence, Union

QUARANTINE_DIR_NAME = ".test_lock_quarantine"

BACKUP_DIR_SUFFIX = ".backup"

BACKUP_MARKER_NAME = ".sdd_egm_test_lock_backup"

LOCK_ARTIFACT_PREFIX = ".test_lock"

IGNORED_DIRS = (
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".hg",
    ".jj",
    ".svn",
    "node_modules",
    QUARANTINE_DIR_NAME,
)

CURRENT_SCHEMA_VERSION = "1.2.0"

SUPPORTED_SCHEMA_VERSIONS = ("1.0.0", "1.1.0", CURRENT_SCHEMA_VERSION)

GIT_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def _find_repo_root(
    start_dir: Optional[Path] = None, repo_root: Optional[Path] = None
) -> Path:
  """Resolves the repository root directory without invoking git subprocesses.

  Args:
    start_dir: Optional starting directory or file path for upward traversal.
    repo_root: Optional explicit workspace root override path.

  Returns:
    Resolved Path pointing to the repository root directory.

  Preconditions:
    Filesystem read access to parent directories from start_dir or cwd.

  Side Effects:
    Reads directory entries on the local filesystem to detect .git or plugin.json.

  Thread-Safety Invariant:
    Stateless and thread-safe when process working directory is unmodified.
  """
  if repo_root is not None:
    return Path(repo_root).resolve()

  if start_dir is not None and Path(start_dir).is_absolute():
    base = Path(start_dir)
  else:
    base = Path.cwd()
  search_dir = (base if base.is_dir() else base.parent).resolve()
  for parent in [search_dir] + list(search_dir.parents):
    if parent.name == "tests":
      continue
    if (
        (parent / ".git").exists()
        or (parent / ".hg").exists()
        or (parent / ".jj").exists()
        or (parent / ".codex-plugin" / "plugin.json").exists()
    ):
      return parent

  return Path.cwd().resolve()


def _purge_test_caches(test_root: Path) -> None:
  """Removes transient pytest and Python bytecode caches inside test_root.

  Args:
    test_root: Resolved test directory path to clean before hashing or verifying.

  Returns:
    None.

  Preconditions:
    test_root has passed _validate_test_dir_boundary.

  Side Effects:
    Deletes __pycache__ and .pytest_cache directories under test_root.

  Thread-Safety Invariant:
    Not safe for concurrent invocation on the same test_root tree.
  """
  if not test_root.exists() or not test_root.is_dir():
    return
  for root, dirs, _ in os.walk(test_root, followlinks=False):
    for cache_dir in ("__pycache__", ".pytest_cache"):
      if cache_dir in dirs:
        cache_path = Path(root) / cache_dir
        if not cache_path.is_symlink():
          shutil.rmtree(cache_path, ignore_errors=True)
        dirs.remove(cache_dir)


def _is_matching_test_file(
    path: Union[str, Path], lock_file: Optional[Path] = None
) -> bool:
  """Returns True if path is a regular non-cached file inside the locked tree.

  Args:
    path: Candidate file path to evaluate against lock inclusion criteria.
    lock_file: Optional path to the active lock manifest file to exclude.

  Returns:
    True if candidate is a regular file and not an excluded cache or lock file.

  Preconditions:
    path is a valid string or Path object.

  Side Effects:
    Queries filesystem metadata (exists, is_file, resolve) on candidate path.

  Thread-Safety Invariant:
    Pure predicate with respect to in-memory state; thread-safe.
  """
  candidate = Path(path)
  if candidate.is_symlink():
    return False
  if candidate.exists() and not candidate.is_file():
    return False

  if lock_file is not None:
    try:
      if candidate.resolve() == Path(lock_file).resolve():
        return False
    except OSError:
      pass

  if candidate.name.startswith(".test_lock"):
    return False

  if candidate.name.endswith((".pyc", ".pyo")):
    return False

  parts = candidate.parts
  for ignored in IGNORED_DIRS:
    if ignored in parts:
      return False

  if any(part.startswith(LOCK_ARTIFACT_PREFIX) for part in parts[:-1]):
    return False

  return True


def _matches_globs(path: Path, base_dir: Path, globs: Sequence[str]) -> bool:
  """Returns True if path is selected by globs (every path when globs is empty).

  Args:
    path: Candidate file path.
    base_dir: Locked test directory that path is matched relative to.
    globs: fnmatch patterns; each is matched against the path relative to
      base_dir (where `*` also matches `/`) and against the file name.

  Returns:
    True when globs is empty or any pattern matches; False otherwise.

  Preconditions:
    None.

  Side Effects:
    None.

  Thread-Safety Invariant:
    Pure function; thread-safe.
  """
  if not globs:
    return True
  try:
    rel_path = path.relative_to(base_dir).as_posix()
  except ValueError:
    rel_path = path.name
  return any(
      fnmatch.fnmatchcase(rel_path, pattern)
      or fnmatch.fnmatchcase(path.name, pattern)
      for pattern in globs
  )


def _sha256_file(path: Path) -> str:
  """Returns the lowercase hex SHA-256 digest of the file at path.

  Args:
    path: File to hash.

  Returns:
    Hex digest of the file contents.

  Preconditions:
    path exists and is readable.

  Side Effects:
    Reads path in 64 KiB chunks.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  hasher = hashlib.sha256()
  with Path(path).open("rb") as file_handle:
    while chunk := file_handle.read(65536):
      hasher.update(chunk)
  return hasher.hexdigest()


def _scan_and_hash_files(
    test_dir: Path,
    effective_root: Optional[Path] = None,
    lock_file: Optional[Path] = None,
    test_globs: Optional[Sequence[str]] = None,
) -> Dict[str, str]:
  """Scans matching test files under test_dir and returns map of posix relpath -> sha256.

  Args:
    test_dir: Directory or single file path containing test files to hash.
    effective_root: Optional repository root path for computing relative paths.
    lock_file: Optional lock manifest path to exclude from scanning.
    test_globs: Optional fnmatch patterns; when non-empty, only files they
      select (see _matches_globs) are hashed.

  Returns:
    Dictionary mapping normalized POSIX relative file paths to hex SHA-256 digests.

  Preconditions:
    test_dir has been validated against boundary traversal rules by caller.

  Side Effects:
    Traverses test_dir without following symlinks and reads matching files.

  Thread-Safety Invariant:
    Mutates only local dictionary state; safe for concurrent invocation on
    unmodified directory trees.
  """
  test_dir = Path(test_dir)
  globs = tuple(test_globs or ())
  root_path = (
      Path(effective_root).resolve()
      if effective_root is not None
      else _find_repo_root(test_dir)
  )
  target_dir = (
      test_dir if test_dir.is_absolute() else (root_path / test_dir)
  )

  files_map: Dict[str, str] = {}
  if not target_dir.exists():
    return files_map

  _purge_test_caches(target_dir)

  matching_file_paths: List[Path] = []
  if target_dir.is_file():
    if (
        not target_dir.is_symlink()
        and _is_matching_test_file(target_dir, lock_file)
        and _matches_globs(target_dir, target_dir.parent, globs)
    ):
      matching_file_paths.append(target_dir)
  else:
    for root, dirs, files in os.walk(target_dir, followlinks=False):
      dirs[:] = [
          dir_name
          for dir_name in dirs
          if dir_name not in IGNORED_DIRS
          and not dir_name.startswith(LOCK_ARTIFACT_PREFIX)
          and not (Path(root) / dir_name).is_symlink()
      ]
      for file_name in files:
        candidate_file_path = Path(root) / file_name
        if candidate_file_path.is_symlink():
          continue
        if _is_matching_test_file(
            candidate_file_path, lock_file
        ) and _matches_globs(candidate_file_path, target_dir, globs):
          matching_file_paths.append(candidate_file_path)

  matching_file_paths.sort()

  for test_file_path in matching_file_paths:
    try:
      rel_path = (
          test_file_path.resolve()
          .relative_to(root_path.resolve())
          .as_posix()
      )
    except ValueError:
      try:
        rel_path = test_file_path.relative_to(root_path).as_posix()
      except ValueError:
        rel_path = test_file_path.as_posix()
    files_map[rel_path] = _sha256_file(test_file_path)

  return files_map


def _find_symlinks(
    test_dir: Path,
    effective_root: Path,
    lock_file: Optional[Path] = None,
    test_globs: Optional[Sequence[str]] = None,
) -> List[str]:
  """Returns repo-relative POSIX paths of symlinks inside the locked tree.

  _scan_and_hash_files never follows or hashes symlinks, so a symlink added to
  the tree would otherwise go unnoticed while test runners still follow it (a
  symlinked conftest.py runs as if it were a real file). Callers treat every
  symlink returned here as tampering.

  Args:
    test_dir: Directory or single file path that is locked.
    effective_root: Repository root path for computing relative paths.
    lock_file: Optional lock manifest path to exclude.
    test_globs: Optional fnmatch patterns; when non-empty, symlinked files are
      reported only when the patterns select them. Symlinked directories are
      always reported, since they can hide matching files.

  Returns:
    Sorted repo-relative POSIX paths of the symlinks, not of their targets.

  Preconditions:
    test_dir has been validated against boundary traversal rules by caller.

  Side Effects:
    Traverses test_dir without following symlinks.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  test_dir = Path(test_dir)
  globs = tuple(test_globs or ())
  root_path = Path(effective_root).resolve()
  target_dir = test_dir if test_dir.is_absolute() else root_path / test_dir

  links: List[Path] = []
  if target_dir.is_symlink():
    links.append(target_dir)
  elif target_dir.is_dir():
    for root, dirs, files in os.walk(target_dir, followlinks=False):
      kept_dirs = []
      for dir_name in dirs:
        dir_path = Path(root) / dir_name
        if dir_name in IGNORED_DIRS or dir_name.startswith(
            LOCK_ARTIFACT_PREFIX
        ):
          continue
        if dir_path.is_symlink():
          links.append(dir_path)
        else:
          kept_dirs.append(dir_name)
      dirs[:] = kept_dirs
      for file_name in files:
        file_path = Path(root) / file_name
        if not file_path.is_symlink():
          continue
        if lock_file is not None and file_path == Path(lock_file).absolute():
          continue
        if file_name.startswith(LOCK_ARTIFACT_PREFIX):
          continue
        if _matches_globs(file_path, target_dir, globs):
          links.append(file_path)

  rel_paths = []
  for link in links:
    # Resolve only the parent: resolving the link itself would name its target.
    location = link.parent.resolve() / link.name
    try:
      rel_paths.append(location.relative_to(root_path).as_posix())
    except ValueError:
      rel_paths.append(location.as_posix())
  return sorted(rel_paths)


def _validate_test_dir_boundary(
    test_dir: Path, effective_root: Path, test_globs: Sequence[str] = ()
) -> bool:
  """Enforces containment and symlink guardrails before any scan.

  A test directory inside <effective_root>/tests may lock every file in it. A
  test directory elsewhere in the repository (for example tests kept beside the
  source) must name at least one glob, so production files are never locked.

  Args:
    test_dir: Candidate test directory path supplied by caller.
    effective_root: Repository root directory against which containment is checked.
    test_globs: Glob patterns selecting the locked files; may be empty.

  Returns:
    True if test_dir is non-symlinked, contained within effective_root, and
    either inside <effective_root>/tests or paired with at least one glob;
    False otherwise.

  Preconditions:
    effective_root is a valid Path representing the repository workspace root.

  Side Effects:
    Prints INVALID_TEST_DIR_BOUNDARY diagnostic to stdout on failure.

  Thread-Safety Invariant:
    Stateless filesystem metadata inspection; thread-safe.
  """
  resolved_root = effective_root.resolve()
  allowed_tests_root = (resolved_root / "tests").resolve()
  candidate_dir = (
      test_dir if test_dir.is_absolute() else (resolved_root / test_dir)
  )
  escape_message = (
      f"INVALID_TEST_DIR_BOUNDARY: {test_dir} escapes or is not contained"
      f" within {resolved_root} or is a symlink"
  )
  if candidate_dir.is_symlink():
    print(escape_message)
    return False
  try:
    resolved_candidate = candidate_dir.resolve()
  except OSError:
    print(escape_message)
    return False

  if not resolved_candidate.is_relative_to(resolved_root):
    print(escape_message)
    return False

  if not test_globs and not resolved_candidate.is_relative_to(
      allowed_tests_root
  ):
    print(
        f"INVALID_TEST_DIR_BOUNDARY: {test_dir} is outside"
        f" {allowed_tests_root}; pass at least one --test-glob (for example"
        " '*_test.py') so only test files are locked"
    )
    return False

  return True


def _lock_digest(lock_file: Path) -> str:
  """Returns the SHA-256 hex digest of the lock file's bytes.

  Args:
    lock_file: Path to the JSON lock manifest.

  Returns:
    Lowercase hex SHA-256 digest of the file contents.

  Preconditions:
    lock_file exists and is readable.

  Side Effects:
    Reads lock_file.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  return hashlib.sha256(Path(lock_file).read_bytes()).hexdigest()


def _git_head_commit(effective_root: Path) -> Optional[str]:
  """Returns the full commit SHA of HEAD, or None when it cannot be resolved.

  Args:
    effective_root: Repository root used as the git working directory.

  Returns:
    The HEAD commit SHA, or None if git fails, times out, or HEAD is unborn.

  Preconditions:
    effective_root is inside a git working tree.

  Side Effects:
    Runs `git rev-parse HEAD` with a 30s timeout.

  Thread-Safety Invariant:
    Read-only git query; thread-safe.
  """
  try:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=effective_root,
        capture_output=True,
        text=True,
        timeout=30,
    )
  except (subprocess.TimeoutExpired, OSError, subprocess.SubprocessError):
    return None
  commit = proc.stdout.strip()
  if proc.returncode != 0 or not GIT_COMMIT_PATTERN.match(commit):
    return None
  return commit


def _is_within(path: Path, directory: Path) -> bool:
  """Returns True if path resolves to directory itself or a location inside it.

  Args:
    path: Candidate path, which may not exist yet.
    directory: Directory that must contain the resolved path.

  Returns:
    True when the resolved path is inside directory; False otherwise.

  Preconditions:
    None.

  Side Effects:
    Resolves symlinks on the filesystem.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  try:
    return path.resolve().is_relative_to(directory.resolve())
  except OSError:
    return False


def _entry_is_within(path: Path, directory: Path) -> bool:
  """Returns True if the directory entry at path sits inside directory.

  Unlike _is_within, a symlink is judged by where the link itself lives, not
  by its target, so a symlink planted in the test tree can still be
  quarantined and removed even when it points elsewhere.

  Args:
    path: Candidate path, which may be a symlink or may not exist yet.
    directory: Directory that must contain the entry.

  Returns:
    True when the entry is inside directory; False otherwise.

  Preconditions:
    None.

  Side Effects:
    Resolves symlinks in the parent path on the filesystem.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  if not path.is_symlink():
    return _is_within(path, directory)
  try:
    location = path.parent.resolve() / path.name
    return location.is_relative_to(directory.resolve())
  except OSError:
    return False

def _default_backup_dir(lock_file: Path) -> Path:
  """Returns the backup folder paired with lock_file: `<lock_file>.backup`.

  Args:
    lock_file: Path to the JSON lock manifest.

  Returns:
    Absolute path of the default backup folder next to lock_file.

  Preconditions:
    None.

  Side Effects:
    None.

  Thread-Safety Invariant:
    Pure path arithmetic; thread-safe.
  """
  lock_path = Path(lock_file).absolute()
  return lock_path.parent / (lock_path.name + BACKUP_DIR_SUFFIX)


def _quarantine_root(lock_file: Path) -> Path:
  """Returns the quarantine folder next to lock_file.

  Keeping quarantine beside the lock means a lock stored outside the workspace
  (for example in a scratch folder) never writes into the workspace.

  Args:
    lock_file: Path to the JSON lock manifest.

  Returns:
    Absolute path of `<lock folder>/.test_lock_quarantine`.

  Preconditions:
    None.

  Side Effects:
    None.

  Thread-Safety Invariant:
    Pure path arithmetic; thread-safe.
  """
  return Path(lock_file).absolute().parent / QUARANTINE_DIR_NAME


def _validate_backup_dir(
    backup_dir: Path, test_root: Path, effective_root: Path
) -> bool:
  """Rejects backup folders that would be scanned, hold the repo, or aren't ours.

  Args:
    backup_dir: Candidate backup folder.
    test_root: Resolved locked test directory.
    effective_root: Repository root directory.

  Returns:
    True when backup_dir is safe to replace; False otherwise.

  Preconditions:
    test_root has passed _validate_test_dir_boundary.

  Side Effects:
    Prints INVALID_BACKUP_DIR diagnostics to stdout on failure.

  Thread-Safety Invariant:
    Read-only filesystem inspection; thread-safe.
  """
  candidate = Path(backup_dir).absolute()
  if candidate.is_symlink():
    print(f"INVALID_BACKUP_DIR: {candidate} is a symlink")
    return False
  resolved = candidate.resolve()
  if _is_within(resolved, test_root):
    print(
        f"INVALID_BACKUP_DIR: {candidate} is inside the locked test directory"
        f" {test_root}"
    )
    return False
  if effective_root.resolve().is_relative_to(resolved):
    print(
        f"INVALID_BACKUP_DIR: {candidate} contains the repository root"
        f" {effective_root}"
    )
    return False
  if resolved.exists():
    if not resolved.is_dir():
      print(f"INVALID_BACKUP_DIR: {candidate} exists and is not a directory")
      return False
    if (
        any(resolved.iterdir())
        and not (resolved / BACKUP_MARKER_NAME).is_file()
    ):
      print(
          f"INVALID_BACKUP_DIR: {candidate} is a non-empty folder that is not"
          " an SDD-EGM test lock backup"
      )
      return False
  return True


def _write_backup(
    files_map: Dict[str, str], effective_root: Path, backup_dir: Path
) -> bool:
  """Copies every locked file into a fresh backup_dir and checks each copy.

  Args:
    files_map: Locked mapping of repo-relative POSIX path -> SHA-256.
    effective_root: Repository root the relative paths are resolved against.
    backup_dir: Backup folder; replaced if it already holds an SDD-EGM backup.

  Returns:
    True when every copy matches its locked digest; False otherwise.

  Preconditions:
    backup_dir has passed _validate_backup_dir.

  Side Effects:
    Deletes and recreates backup_dir, writes the backup marker and file copies,
    and prints BACKUP_WRITE_ERROR diagnostics to stdout on failure.

  Thread-Safety Invariant:
    Not safe for concurrent writes to the same backup_dir.
  """
  backup_root = Path(backup_dir).absolute()
  try:
    if backup_root.exists():
      shutil.rmtree(backup_root)
    backup_root.mkdir(parents=True)
    (backup_root / BACKUP_MARKER_NAME).write_text(
        "SDD-EGM test lock backup; removed by unlock.\n", encoding="utf-8"
    )
    for rel_path, expected_hash in sorted(files_map.items()):
      relative = Path(rel_path)
      if relative.is_absolute() or ".." in relative.parts:
        print(f"BACKUP_WRITE_ERROR: {rel_path} is not a relative path")
        return False
      target = backup_root / relative
      target.parent.mkdir(parents=True, exist_ok=True)
      shutil.copy2(effective_root / relative, target)
      if _sha256_file(target) != expected_hash:
        print(f"BACKUP_WRITE_ERROR: {rel_path} changed while it was copied")
        return False
  except OSError as err:
    print(f"BACKUP_WRITE_ERROR: {backup_root} ({err})")
    return False
  return True


def _remove_backup(backup_dir: Path) -> bool:
  """Removes backup_dir when it carries the SDD-EGM backup marker.

  Args:
    backup_dir: Backup folder to remove.

  Returns:
    True when the folder was removed, was absent, or was kept because it is not
    an SDD-EGM backup; False when removal failed.

  Preconditions:
    None.

  Side Effects:
    Recursively deletes backup_dir and prints BACKUP_DIR_KEPT or
    LOCK_BACKUP_REMOVE_FAILED diagnostics to stdout.

  Thread-Safety Invariant:
    Not safe for concurrent invocation on the same backup_dir.
  """
  candidate = Path(backup_dir).absolute()
  if not candidate.exists() and not candidate.is_symlink():
    return True
  if (
      candidate.is_symlink()
      or not candidate.is_dir()
      or not (candidate / BACKUP_MARKER_NAME).is_file()
  ):
    print(f"BACKUP_DIR_KEPT: {candidate} is not an SDD-EGM test lock backup")
    return True
  try:
    shutil.rmtree(candidate)
  except OSError as exc:
    print(f"LOCK_BACKUP_REMOVE_FAILED: {candidate} ({exc})")
    return False
  return True


def _backup_reader(backup_dir: Path) -> Callable[[str], Optional[bytes]]:
  """Returns a reader for locked file contents stored in backup_dir.

  Args:
    backup_dir: Backup folder recorded in a 1.2.0 lock manifest.

  Returns:
    Function mapping a repo-relative POSIX path to its backed-up bytes, or None
    when the copy is missing, unreadable, or the path is not relative.

  Preconditions:
    None.

  Side Effects:
    The returned function reads files under backup_dir.

  Thread-Safety Invariant:
    Read-only; thread-safe.
  """
  backup_root = Path(backup_dir)

  def read(rel_path: str) -> Optional[bytes]:
    """Reads the backed-up contents of rel_path."""
    relative = Path(rel_path)
    if relative.is_absolute() or ".." in relative.parts:
      return None
    try:
      return (backup_root / relative).read_bytes()
    except OSError:
      return None

  return read


def _git_reader(
    effective_root: Path, commit: str
) -> Callable[[str], Optional[bytes]]:
  """Returns a reader for locked file contents stored in a git commit.

  Used for 1.0.0 and 1.1.0 manifests, which predate the backup folder.

  Args:
    effective_root: Repository root used as the git working directory.
    commit: Commit to read from (HEAD for 1.0.0 manifests).

  Returns:
    Function mapping a repo-relative POSIX path to its bytes at commit, or None
    when git fails or times out.

  Preconditions:
    effective_root is inside a git working tree.

  Side Effects:
    The returned function runs `git show <commit>:<path>` with a 30s timeout;
    it leaves the index untouched.

  Thread-Safety Invariant:
    Read-only git query; thread-safe.
  """

  def read(rel_path: str) -> Optional[bytes]:
    """Reads rel_path at commit via git show."""
    try:
      proc = subprocess.run(
          ["git", "show", f"{commit}:{rel_path}"],
          cwd=effective_root,
          capture_output=True,
          timeout=30,
      )
    except (subprocess.TimeoutExpired, OSError, subprocess.SubprocessError):
      return None
    if proc.returncode != 0:
      return None
    return proc.stdout

  return read


def _restore_from_lock(
    expected_files: Dict[str, str],
    modified: List[str],
    deleted: List[str],
    added: List[str],
    test_dir: Path,
    effective_root: Path,
    lock_file: Path,
    read_locked_bytes: Callable[[str], Optional[bytes]],
    source_label: str,
    test_globs: Sequence[str] = (),
) -> bool:
  """Restores locked test files and quarantines the tampered copies.

  Nothing is deleted before a copy of it has been saved.

  Args:
    expected_files: Locked mapping of repo-relative POSIX path -> SHA-256.
    modified: Locked paths whose current contents differ from the lock.
    deleted: Locked paths that no longer exist.
    added: Paths present now that were not locked.
    test_dir: Locked test directory; every write stays inside it.
    effective_root: Repository root used for relative paths.
    lock_file: Lock manifest path, excluded from the post-restore scan.
    read_locked_bytes: Returns the locked contents of a repo-relative path, or
      None when they cannot be read.
    source_label: Name of the restore source used in diagnostics.
    test_globs: Glob patterns recorded in the lock, used for the post-restore
      scan.

  Returns:
    True when the post-restore scan matches the lock exactly; False otherwise.

  Preconditions:
    test_dir has passed _validate_test_dir_boundary.

  Side Effects:
    Copies modified and added files to
    <lock folder>/.test_lock_quarantine/<UTC timestamp>/, overwrites modified
    and deleted files with their locked contents (only when those contents
    match the locked SHA-256), removes the added files and any directories they
    leave empty, and prints diagnostics to stdout.

  Thread-Safety Invariant:
    Not safe for concurrent invocation on the same working tree.
  """
  test_root = test_dir if test_dir.is_absolute() else effective_root / test_dir
  timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
  quarantine_dir = _quarantine_root(lock_file) / timestamp
  unrestored: List[str] = []

  for rel_path in sorted(set(modified) | set(added)):
    source = effective_root / rel_path
    if not _entry_is_within(source, test_root):
      unrestored.append(rel_path)
      continue
    try:
      target = quarantine_dir / rel_path
      target.parent.mkdir(parents=True, exist_ok=True)
      if source.is_dir() and not source.is_symlink():
        shutil.copytree(source, target, symlinks=True)
      else:
        # Saves a symlink as a symlink rather than copying what it points to.
        shutil.copy2(source, target, follow_symlinks=False)
    except OSError as exc:
      print(f"QUARANTINE_FAILED: {rel_path} ({exc})")
      unrestored.append(rel_path)

  for rel_path in sorted(set(modified) | set(deleted)):
    if rel_path in unrestored:
      continue
    destination = effective_root / rel_path
    if not _entry_is_within(destination, test_root):
      unrestored.append(rel_path)
      continue
    locked_bytes = read_locked_bytes(rel_path)
    if (
        locked_bytes is None
        or hashlib.sha256(locked_bytes).hexdigest() != expected_files[rel_path]
    ):
      unrestored.append(rel_path)
      continue
    try:
      # Writing through a symlink would overwrite its target instead.
      if destination.is_symlink():
        destination.unlink()
      elif destination.is_dir():
        shutil.rmtree(destination)
      destination.parent.mkdir(parents=True, exist_ok=True)
      destination.write_bytes(locked_bytes)
    except OSError:
      unrestored.append(rel_path)

  resolved_test_root = test_root.resolve()
  for rel_path in sorted(added):
    if rel_path in unrestored:
      continue
    added_file = effective_root / rel_path
    try:
      added_file.unlink()
    except OSError:
      unrestored.append(rel_path)
      continue
    parent = added_file.parent.resolve()
    while parent != resolved_test_root and parent.is_relative_to(
        resolved_test_root
    ):
      try:
        parent.rmdir()
      except OSError:
        break
      parent = parent.parent

  saved_note = (
      f"; tampered copies saved to {quarantine_dir}"
      if quarantine_dir.exists()
      else ""
  )
  try:
    current_files = _scan_and_hash_files(
        test_dir, effective_root, lock_file, test_globs
    )
  except OSError as exc:
    unrestored.append(str(exc))
    current_files = {}
  if current_files == expected_files and not unrestored:
    print(
        f"TEST_LOCK_RESTORED: {len(set(modified) | set(deleted))} restored and"
        f" {len(added)} removed using {source_label}{saved_note}"
    )
    return True

  print(
      f"RESTORE_INCOMPLETE: {sorted(set(unrestored))}; compare {test_dir} with"
      f" {source_label} manually{saved_note}"
  )
  return False


def snapshot(
    test_dir: Path,
    lock_file: Path,
    repo_root: Optional[Path] = None,
    allow_empty: bool = False,
    test_globs: Optional[Sequence[str]] = None,
    backup_dir: Optional[Path] = None,
) -> int:
  """Hashes and backs up the locked test files and writes the lock manifest.

  Args:
    test_dir: Directory to lock; inside <repo>/tests, or anywhere in the
      repository when test_globs is non-empty.
    lock_file: Destination path for the JSON lock manifest.
    repo_root: Optional explicit workspace root path override.
    allow_empty: When False (default), fail if zero test files are found.
    test_globs: Optional fnmatch patterns selecting which files under test_dir
      are locked (see _matches_globs).
    backup_dir: Optional backup folder; defaults to `<lock_file>.backup`.

  Returns:
    0 when the backup and manifest are written; 1 on boundary, backup,
    empty-lock, or I/O error.

  Preconditions:
    test_dir is inside the repository root, and inside <repo>/tests unless
    test_globs is non-empty. No version control system is required.

  Side Effects:
    Replaces backup_dir with copies of the locked files, writes the JSON
    manifest to lock_file, runs `git rev-parse HEAD` (30s timeout) to record
    the current commit when inside a git repository, and prints diagnostics
    plus LOCK_DIGEST, LOCK_COMMIT, and LOCK_BACKUP lines to stdout.

  Thread-Safety Invariant:
    Not safe for concurrent writes to the same lock_file or backup_dir.
  """
  test_dir = Path(test_dir)
  lock_file = Path(lock_file)
  globs = list(test_globs or [])
  effective_root = _find_repo_root(test_dir, repo_root)

  if not _validate_test_dir_boundary(test_dir, effective_root, globs):
    return 1

  resolved_test_dir = (
      test_dir if test_dir.is_absolute() else (effective_root / test_dir)
  ).resolve()

  backup_root = (
      Path(backup_dir)
      if backup_dir is not None
      else _default_backup_dir(lock_file)
  ).absolute()
  if not _validate_backup_dir(backup_root, resolved_test_dir, effective_root):
    return 1

  symlinks = _find_symlinks(resolved_test_dir, effective_root, lock_file, globs)
  if symlinks:
    print(
        f"TEST_LOCK_SYMLINK_REJECTED: {symlinks}; replace symlinks in the"
        " locked tree with regular files before locking"
    )
    return 1

  try:
    files_map = _scan_and_hash_files(
        resolved_test_dir, effective_root, lock_file, globs
    )
  except OSError as err:
    print(f"LOCK_SCAN_ERROR: {err}")
    return 1
  if not files_map and not allow_empty:
    print(
        f"EMPTY_TEST_LOCK: No test files found under {resolved_test_dir}"
        " (pass --allow-empty to permit an empty lock)"
    )
    return 1

  if not _write_backup(files_map, effective_root, backup_root):
    return 1

  locked_commit = _git_head_commit(effective_root)
  rel_test_dir = (
      resolved_test_dir.relative_to(effective_root.resolve()).as_posix()
  )

  manifest = {
      "schema_version": CURRENT_SCHEMA_VERSION,
      "created_at": datetime.now(timezone.utc).isoformat(),
      "locked_commit": locked_commit,
      "test_directory": rel_test_dir,
      "test_globs": globs,
      "backup_dir": backup_root.as_posix(),
      "file_count": len(files_map),
      "files": files_map,
  }

  try:
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
  except OSError as err:
    print(f"LOCK_FILE_WRITE_ERROR: {lock_file} ({err})")
    return 1

  print(
      f"TEST_LOCK_SNAPSHOT_CREATED: {len(files_map)} files locked into"
      f" {lock_file}"
  )
  print(f"LOCK_DIGEST: {_lock_digest(lock_file)}")
  print(f"LOCK_COMMIT: {locked_commit or 'none'}")
  print(f"LOCK_BACKUP: {backup_root}")
  return 0


def verify(
    test_dir: Path,
    lock_file: Path,
    repo_root: Optional[Path] = None,
    test_globs: Optional[Sequence[str]] = None,
    expected_digest: Optional[str] = None,
) -> int:
  """Verifies test files against the SHA-256 lock manifest and restores on tampering.

  Args:
    test_dir: Target test directory to verify against the lock manifest.
    lock_file: Path to the existing JSON lock manifest.
    repo_root: Optional explicit workspace root path override.
    test_globs: Optional fnmatch patterns; when given their set must equal the
      patterns recorded in the lock.
    expected_digest: Optional expected LOCK_DIGEST hex string; fails closed on
      mismatch before verifying files.

  Returns:
    0 if all test files match the recorded SHA-256 digests; 1 on boundary,
    schema, or missing/corrupted manifest errors, and on any tampering
    (whether or not the restore succeeds).

  Preconditions:
    lock_file must exist with schema_version '1.0.0', '1.1.0', or '1.2.0', and
    test_dir must satisfy the boundary rules it was locked under.

  Side Effects:
    Reads lock_file and test files and prints a LOCK_DIGEST line. On tampering,
    restores locked files from the backup folder (1.2.0) or from the locked git
    commit (1.1.0; HEAD for 1.0.0), saves the tampered and added files under
    .test_lock_quarantine/ next to the lock file before overwriting or removing
    them, and prints diagnostics to stdout.

  Thread-Safety Invariant:
    Not safe for concurrent invocation on the same working tree due to restore
    side effects.
  """
  test_dir = Path(test_dir)
  lock_file = Path(lock_file)
  effective_root = _find_repo_root(test_dir, repo_root)

  if not lock_file.exists():
    print(f"LOCK_FILE_NOT_FOUND: {lock_file}")
    return 1

  try:
    manifest = json.loads(lock_file.read_text(encoding="utf-8"))
  except Exception as error:
    print(f"LOCK_FILE_CORRUPTED: {lock_file} ({error})")
    return 1

  actual_digest = _lock_digest(lock_file)
  print(f"LOCK_DIGEST: {actual_digest}")
  if expected_digest is not None:
    expected_norm = expected_digest.strip().lower()
    if actual_digest.lower() != expected_norm:
      print(
          f"LOCK_DIGEST_MISMATCH: expected={expected_norm}"
          f" actual={actual_digest}"
      )
      return 1

  if not isinstance(manifest, dict):
    print(
        "LOCK_FILE_SCHEMA_ERROR: Manifest root must be a JSON object, got"
        f" {type(manifest).__name__}"
    )
    return 1

  required_keys = (
      "schema_version",
      "created_at",
      "test_directory",
      "file_count",
      "files",
  )
  for key in required_keys:
    if key not in manifest:
      print(f"LOCK_FILE_SCHEMA_ERROR: Missing required top-level key '{key}'")
      return 1

  schema_version = manifest["schema_version"]
  if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
    print(
        "LOCK_FILE_SCHEMA_ERROR: Unsupported schema_version"
        f" '{schema_version}', expected one of"
        f" {list(SUPPORTED_SCHEMA_VERSIONS)}"
    )
    return 1

  recorded_globs: List[str] = []
  if schema_version == CURRENT_SCHEMA_VERSION:
    backup_value = manifest.get("backup_dir")
    if not isinstance(backup_value, str) or not backup_value:
      print("LOCK_FILE_SCHEMA_ERROR: 'backup_dir' must be a non-empty string")
      return 1
    globs_value = manifest.get("test_globs", [])
    if not isinstance(globs_value, list) or not all(
        isinstance(pattern, str) for pattern in globs_value
    ):
      print("LOCK_FILE_SCHEMA_ERROR: 'test_globs' must be a list of strings")
      return 1
    locked_commit = manifest.get("locked_commit")
    if locked_commit is not None and (
        not isinstance(locked_commit, str)
        or not GIT_COMMIT_PATTERN.match(locked_commit)
    ):
      print(
          "LOCK_FILE_SCHEMA_ERROR: 'locked_commit' must be null or a full git"
          " commit SHA"
      )
      return 1
    recorded_globs = globs_value
    read_locked_bytes = _backup_reader(Path(backup_value))
    source_label = f"backup {backup_value}"
  else:
    restore_commit = "HEAD"
    if schema_version != "1.0.0":
      locked_commit = manifest.get("locked_commit")
      if not isinstance(locked_commit, str) or not GIT_COMMIT_PATTERN.match(
          locked_commit
      ):
        print(
            "LOCK_FILE_SCHEMA_ERROR: 'locked_commit' must be a full git commit"
            " SHA"
        )
        return 1
      restore_commit = locked_commit
    read_locked_bytes = _git_reader(effective_root, restore_commit)
    source_label = restore_commit[:12]

  if test_globs and set(test_globs) != set(recorded_globs):
    print(
        f"LOCK_FILE_SCHEMA_ERROR: --test-glob {list(test_globs)} does not match"
        f" the locked test_globs {recorded_globs}"
    )
    return 1

  if not _validate_test_dir_boundary(test_dir, effective_root, recorded_globs):
    return 1

  if not isinstance(manifest["created_at"], str):
    print("LOCK_FILE_SCHEMA_ERROR: 'created_at' must be a string")
    return 1

  if not isinstance(manifest["test_directory"], str):
    print("LOCK_FILE_SCHEMA_ERROR: 'test_directory' must be a string")
    return 1

  if not isinstance(manifest["file_count"], int) or isinstance(
      manifest["file_count"], bool
  ):
    print("LOCK_FILE_SCHEMA_ERROR: 'file_count' must be an integer")
    return 1

  if not isinstance(manifest["files"], dict):
    print("LOCK_FILE_SCHEMA_ERROR: 'files' must be a dictionary")
    return 1

  expected_files: Dict[str, str] = manifest["files"]
  if manifest["file_count"] != len(expected_files):
    print(
        "LOCK_FILE_SCHEMA_ERROR: 'file_count'"
        f" ({manifest['file_count']}) does not match len(files)"
        f" ({len(expected_files)})"
    )
    return 1

  resolved_test_dir = (
      test_dir if test_dir.is_absolute() else (effective_root / test_dir)
  ).resolve()
  expected_rel_test_dir = (
      resolved_test_dir.relative_to(effective_root.resolve()).as_posix()
  )
  if manifest["test_directory"] != expected_rel_test_dir:
    print(
        "LOCK_FILE_SCHEMA_ERROR: 'test_directory'"
        f" ({manifest['test_directory']!r}) does not match target"
        f" ({expected_rel_test_dir!r})"
    )
    return 1

  sha256_pattern = re.compile(r"^[a-f0-9]{64}$")
  for file_path, file_hash in expected_files.items():
    if (
        not isinstance(file_path, str)
        or not isinstance(file_hash, str)
        or not sha256_pattern.match(file_hash)
    ):
      print(
          f"LOCK_FILE_SCHEMA_ERROR: File {file_path!r} hash {file_hash!r} does"
          " not match ^[a-f0-9]{64}$"
      )
      return 1

  try:
    current_files = _scan_and_hash_files(
        resolved_test_dir, effective_root, lock_file, recorded_globs
    )
  except OSError as err:
    print(f"LOCK_SCAN_ERROR: {err}")
    return 1

  modified: List[str] = []
  deleted: List[str] = []
  added: List[str] = []
  replaced_dirs: List[str] = []

  for expected_path, expected_hash in expected_files.items():
    if expected_path not in current_files:
      candidate_path = effective_root / expected_path
      if candidate_path.is_dir() and not candidate_path.is_symlink():
        modified.append(expected_path)
        replaced_dirs.append(expected_path)
      else:
        deleted.append(expected_path)
    elif current_files[expected_path] != expected_hash:
      modified.append(expected_path)

  for current_path in current_files:
    if current_path not in expected_files:
      if any(current_path.startswith(d + "/") for d in replaced_dirs):
        continue
      added.append(current_path)

  # Symlinks are never hashed, so report them here: a locked file replaced by
  # a symlink is a modification, and any other symlink is an addition.
  for link_path in _find_symlinks(
      resolved_test_dir, effective_root, lock_file, recorded_globs
  ):
    if link_path in expected_files:
      if link_path in deleted:
        deleted.remove(link_path)
      modified.append(link_path)
    else:
      added.append(link_path)

  if not modified and not deleted and not added:
    print(f"TEST_LOCK_VERIFIED: {len(expected_files)} files verified intact.")
    return 0

  print(
      f"TAMPERING_DETECTED: modified={sorted(modified)},"
      f" deleted={sorted(deleted)}, added={sorted(added)}"
  )

  _restore_from_lock(
      expected_files,
      modified,
      deleted,
      added,
      test_dir,
      effective_root,
      lock_file,
      read_locked_bytes,
      source_label,
      recorded_globs,
  )
  return 1


def unlock(
    lock_file: Path,
    repo_root: Optional[Path] = None,
    backup_dir: Optional[Path] = None,
) -> int:
  """Idempotently removes the test lock manifest and its backup folder.

  Args:
    lock_file: Path to the JSON lock manifest to remove.
    repo_root: Optional workspace root path override (accepted for CLI parity).
    backup_dir: Optional backup folder override; defaults to the folder
      recorded in the lock, else `<lock_file>.backup`.

  Returns:
    0 if the lock file was deleted or already absent and the backup folder was
    removed, absent, or kept because it is not an SDD-EGM backup; 1 if a
    removal failed.

  Preconditions:
    Caller holds write permission on the parent folders of lock_file and the
    backup folder.

  Side Effects:
    Unlinks lock_file, removes the backup folder when it carries the SDD-EGM
    backup marker, and prints status to stdout. Quarantine folders are kept.

  Thread-Safety Invariant:
    Idempotent; concurrent callers targeting the same paths converge on the
    same end state.
  """
  del repo_root
  target_lock = Path(lock_file)
  backup_root = Path(backup_dir) if backup_dir is not None else None
  if backup_root is None and target_lock.exists():
    try:
      recorded = json.loads(target_lock.read_text(encoding="utf-8")).get(
          "backup_dir"
      )
    except (OSError, ValueError, AttributeError):
      recorded = None
    if isinstance(recorded, str) and recorded:
      backup_root = Path(recorded)
  if backup_root is None:
    backup_root = _default_backup_dir(target_lock)

  try:
    target_lock.unlink(missing_ok=True)
  except OSError as exc:
    print(f"LOCK_UNLOCK_FAILED: {target_lock} ({exc})")
    return 1

  if not _remove_backup(backup_root):
    return 1

  print(f"TEST_LOCK_UNLOCKED: {target_lock}")
  return 0


def main(argv: Optional[List[str]] = None) -> int:
  """CLI entrypoint parsing subcommands snapshot, verify, and unlock.

  Args:
    argv: Optional list of command-line argument strings; defaults to
      sys.argv[1:] when None.

  Returns:
    Integer process exit code (0 on success, 1 on validation or runtime error).

  Preconditions:
    argv must specify one of the required subcommands ('snapshot', 'verify',
    'unlock').

  Side Effects:
    Dispatches to snapshot(), verify(), or unlock(), which read/write lock
    manifests and backup folders, may query git for the current commit, and
    print diagnostics to stdout.

  Thread-Safety Invariant:
    Inherits the thread-safety constraints of the dispatched subcommand handler.
  """
  if argv is None:
    argv = sys.argv[1:]

  parser = argparse.ArgumentParser(description="Test Lock CLI Utility")
  subparsers = parser.add_subparsers(dest="subcommand", required=True)

  snapshot_parser = subparsers.add_parser(
      "snapshot", help="Create test lock manifest"
  )
  snapshot_parser.add_argument(
      "--test-dir",
      type=Path,
      default=Path("tests"),
      help="Target test directory",
  )
  snapshot_parser.add_argument(
      "--lock-file",
      type=Path,
      default=Path(".test_lock.json"),
      help="Lock file output path",
  )
  snapshot_parser.add_argument(
      "--repo-root",
      type=Path,
      default=None,
      help="Workspace root path override",
  )
  snapshot_parser.add_argument(
      "--allow-empty",
      action="store_true",
      default=False,
      help="Allow snapshotting an empty test directory",
  )
  snapshot_parser.add_argument(
      "--test-glob",
      dest="test_globs",
      action="append",
      default=None,
      metavar="PATTERN",
      help=(
          "Lock only files under --test-dir matching PATTERN (repeatable);"
          " required when --test-dir is outside tests/"
      ),
  )
  snapshot_parser.add_argument(
      "--backup-dir",
      type=Path,
      default=None,
      help="Folder for the locked file copies (default: <lock-file>.backup)",
  )

  verify_parser = subparsers.add_parser(
      "verify", help="Verify test lock manifest"
  )
  verify_parser.add_argument(
      "--test-dir",
      type=Path,
      default=Path("tests"),
      help="Target test directory",
  )
  verify_parser.add_argument(
      "--lock-file",
      type=Path,
      default=Path(".test_lock.json"),
      help="Lock file path to verify",
  )
  verify_parser.add_argument(
      "--repo-root",
      type=Path,
      default=None,
      help="Workspace root path override",
  )
  verify_parser.add_argument(
      "--test-glob",
      dest="test_globs",
      action="append",
      default=None,
      metavar="PATTERN",
      help="Must match the --test-glob values the lock was created with",
  )
  verify_parser.add_argument(
      "--expected-digest",
      dest="expected_digest",
      default=None,
      help="Optional expected LOCK_DIGEST hex string; exits 1 on mismatch",
  )

  unlock_parser = subparsers.add_parser(
      "unlock", help="Remove test lock manifest"
  )
  unlock_parser.add_argument(
      "--lock-file",
      type=Path,
      default=Path(".test_lock.json"),
      help="Lock file path to remove",
  )
  unlock_parser.add_argument(
      "--repo-root",
      type=Path,
      default=None,
      help="Workspace root path override",
  )
  unlock_parser.add_argument(
      "--backup-dir",
      type=Path,
      default=None,
      help="Backup folder to remove (default: the one recorded in the lock)",
  )

  args = parser.parse_args(argv)

  if args.subcommand == "snapshot":
    return snapshot(
        args.test_dir,
        args.lock_file,
        args.repo_root,
        args.allow_empty,
        args.test_globs,
        args.backup_dir,
    )
  elif args.subcommand == "verify":
    return verify(
        args.test_dir,
        args.lock_file,
        args.repo_root,
        args.test_globs,
        args.expected_digest,
    )
  elif args.subcommand == "unlock":
    return unlock(args.lock_file, args.repo_root, args.backup_dir)

  return 1


if __name__ == "__main__":
  sys.exit(main())
