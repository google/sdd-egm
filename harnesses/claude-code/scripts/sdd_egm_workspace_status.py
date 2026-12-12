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

"""Deterministic SDD-EGM workspace status inspector and health auditor.

Replaces hand-parsed status tables and documentation health checks for
`/sdd-egm-guide` Modes 1 and 4. Pure Python stdlib only.

Usage:
  sdd_egm_workspace_status.py --mode status [--docroot PATH] [--workspace-root
  PATH] [--json]
  sdd_egm_workspace_status.py --mode health [--docroot PATH] [--workspace-root
  PATH] [--json]

Exit codes:
  0: Status rendered or health check passed cleanly.
  1: Health check detected discrepancies (Mode health).
  2: Missing docroot in health mode or unreadable input file.
"""

import argparse
import contextlib
import io
import json
from pathlib import Path
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

try:
  from scripts import sdd_egm_concordance_lint as concordance_lint
except ImportError:
  sys.path.insert(0, str(Path(__file__).resolve().parent))
  import sdd_egm_concordance_lint as concordance_lint

CLEAN_HEALTH_BANNER = (
    "🟢 Documentation Health: PASS — 0 orphaned spec directories or unpromoted "
    "drafts, 0 broken cross-references, 0 dependency cycles or invalid slugs, "
    "0 stale test locks."
)

_BRIEF_VALID_STATUSES = frozenset({"DRAFT", "HARDENED"})
_UNBLOCKING_IMPL_STATUSES = frozenset({"VERIFIED", "EVAL_PENDING"})


class CutSpec(NamedTuple):
  """Parsed cut declaration and on-disk state."""

  slug: str
  archetype: str
  depends_on: List[str]
  invalid_deps: List[str]
  in_brief: bool
  discussion: str
  design: str
  built: str
  impl_status: str
  next_command: str


def _discover_docroot(workspace_root: Path) -> Path:
  """Resolves default docroot (`docs/openspec` then `.openspec`)."""
  for candidate in (
      workspace_root / "docs" / "openspec",
      workspace_root / ".openspec",
  ):
    if candidate.is_dir():
      return candidate
  return workspace_root / "docs" / "openspec"


def _parse_frontmatter_safe(path: Path) -> Dict[str, str]:
  """Reads frontmatter if `path` exists; raises OSError/UnicodeDecodeError cleanly."""
  return concordance_lint._parse_frontmatter(path.read_text(encoding="utf-8"))


def _parse_section5(
    brief_text: str,
) -> List[Tuple[str, Optional[str], List[str]]]:
  """Parses Section 5 cuts in declaration order: (slug, archetype, depends_on)."""
  cuts: List[Tuple[str, Optional[str], List[str]]] = []
  in_sec5 = False
  in_fence = False
  fence_char = ""
  fence_len = 0
  current_slug: Optional[str] = None
  current_arch: Optional[str] = None
  current_deps: List[str] = []

  def _flush() -> None:
    if current_slug is not None:
      cuts.append((current_slug, current_arch, current_deps))

  for line in brief_text.splitlines():
    fence_match = concordance_lint._FENCE_RE.match(line)
    if fence_match:
      marker = fence_match.group(1)
      if not in_fence:
        in_fence = True
        fence_char = marker[0]
        fence_len = len(marker)
      elif marker[0] == fence_char and len(marker) >= fence_len:
        in_fence = False
      continue
    if in_fence:
      continue

    if re.match(r"^##\s+5(?:\.|\s)", line):
      in_sec5 = True
      continue
    if in_sec5 and re.match(r"^##\s+[0-9]+(?:\.|\s)", line):
      _flush()
      current_slug = None
      in_sec5 = False
      break
    if not in_sec5:
      continue

    cut_match = re.match(
        r"^###\s+Cut\b.*?`([a-zA-Z0-9_-]+)`", line
    ) or re.match(r"^###\s+Cut\b.*?\(([a-zA-Z0-9_-]+)\)", line)
    if cut_match:
      _flush()
      current_slug = cut_match.group(1)
      current_arch = None
      current_deps = []
      continue

    if current_slug is None:
      continue

    arch_match = re.match(
        r"^\s*\*\s+(?:\*\*)?Archetype:(?:\*\*)?\s*(.+)$", line
    )
    if arch_match:
      current_arch = arch_match.group(1).strip().strip("`")
      continue

    dep_match = re.match(
        r"^\s*\*\s+(?:\*\*)?Depends on:(?:\*\*)?\s*(.+)$", line
    )
    if dep_match:
      raw_deps = dep_match.group(1).strip()
      if raw_deps.startswith("[") and raw_deps.endswith("]"):
        raw_deps = raw_deps[1:-1]
      current_deps = concordance_lint._parse_list_tokens(raw_deps)

  _flush()
  return cuts


def _inspect_cut_disk(
    specs_dir: Path,
    slug: str,
    brief_archetype: Optional[str],
) -> Tuple[str, str, str, str, str, Optional[str]]:
  """Returns (archetype, discussion, design, built, impl_status, raw_depends_on)."""
  cut_dir = specs_dir / slug
  design_path = cut_dir / "design.md"
  draft_path = cut_dir / ".design_draft.md"
  review_path = cut_dir / "goldfish_review_report.md"

  design_meta: Dict[str, str] = {}
  draft_meta: Dict[str, str] = {}
  review_meta: Dict[str, str] = {}
  if design_path.is_file():
    design_meta = _parse_frontmatter_safe(design_path)
  elif draft_path.is_file():
    draft_meta = _parse_frontmatter_safe(draft_path)
  if review_path.is_file():
    review_meta = _parse_frontmatter_safe(review_path)

  archetype = (
      design_meta.get("sdd_cut_archetype")
      or brief_archetype
      or draft_meta.get("sdd_cut_archetype")
      or "module"
  )

  if design_path.is_file():
    discussion = "[DONE]"
  elif draft_path.is_file():
    discussion = "[IN_PROGRESS]"
  else:
    discussion = "[TODO]"

  impl_status = design_meta.get("sdd_impl_status", "").strip()
  review_verdict = review_meta.get("sdd_review_verdict", "").strip()

  if impl_status in _UNBLOCKING_IMPL_STATUSES or review_verdict == "PASSED":
    design = "[DONE]"
  elif review_verdict == "BLOCKED":
    design = "[NEEDS_REVISION]"
  elif design_path.is_file() and design_meta.get("sdd_status") == "DRAFT":
    design = "[DRAFT]"
  elif design_path.is_file():
    design = "[PROPOSED]"
  elif draft_path.is_file():
    design = "[DRAFT]"
  else:
    design = "[TODO]"

  if impl_status == "VERIFIED":
    built = "[DONE]"
  elif impl_status == "EVAL_PENDING":
    built = "[EVAL_PEND]"
  elif impl_status == "NOT_STARTED":
    built = "[PENDING]"
  else:
    built = "[TODO]"

  raw_deps = design_meta.get("sdd_depends_on") or draft_meta.get(
      "sdd_depends_on"
  )
  return archetype, discussion, design, built, impl_status, raw_deps


def _compute_recommendation(
    slug: str,
    design: str,
    built: str,
    impl_status: str,
    unmet_deps: List[str],
    invalid_deps: List[str],
    deadlocked: bool,
) -> str:
  """Computes Column 6 next action string for a cut."""
  if invalid_deps:
    return f"Blocked (invalid prerequisite: {', '.join(invalid_deps)})"
  if unmet_deps:
    return f"Blocked (waiting on: {', '.join(unmet_deps)})"
  if deadlocked and impl_status not in _UNBLOCKING_IMPL_STATUSES:
    return "Blocked (dependency cycle)"
  if impl_status == "VERIFIED" or built == "[DONE]":
    return "Complete"
  if impl_status == "EVAL_PENDING" or built == "[EVAL_PEND]":
    return f"Complete (eval pending: /sdd-egm-build {slug})"
  if design in ("[TODO]", "[DRAFT]"):
    return f"/sdd-egm-draft-and-discuss {slug}"
  if design in ("[PROPOSED]", "[NEEDS_REVISION]"):
    return f"/sdd-egm-review {slug}"
  return f"/sdd-egm-build {slug}"


def _build_cut_rows(
    ordered_defs: Sequence[Tuple[str, Optional[str], List[str], bool]],
    specs_dir: Path,
    valid_slugs: Set[str],
    allow_missing_deps_unblock: bool,
) -> Tuple[List[CutSpec], Optional[List[str]], List[str]]:
  """Evaluates cuts, dependency unblocking, and cycle detection."""
  raw_disk: Dict[str, Tuple[str, str, str, str, str, Optional[str]]] = {}
  for slug, brief_arch, _, _ in ordered_defs:
    raw_disk[slug] = _inspect_cut_disk(specs_dir, slug, brief_arch)

  warnings: List[str] = []
  resolved_deps: Dict[str, List[str]] = {}
  invalid_map: Dict[str, List[str]] = {}
  incomplete_nodes: Set[str] = set()
  edges: Set[Tuple[str, str]] = set()

  for slug, _, brief_deps, _ in ordered_defs:
    _, _, _, _, impl_status, disk_deps_raw = raw_disk[slug]
    deps = list(brief_deps)
    if not deps and disk_deps_raw:
      cleaned = disk_deps_raw.strip()
      if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
      deps = concordance_lint._parse_list_tokens(cleaned)

    valid: List[str] = []
    invalid: List[str] = []
    for dep in deps:
      if dep in valid_slugs:
        valid.append(dep)
      elif allow_missing_deps_unblock:
        warnings.append(f"MISSING_DEPENDENCY: {dep} (referenced by {slug})")
      else:
        invalid.append(dep)
    resolved_deps[slug] = valid
    invalid_map[slug] = invalid
    if impl_status not in _UNBLOCKING_IMPL_STATUSES:
      incomplete_nodes.add(slug)

  for slug, deps in resolved_deps.items():
    if slug in incomplete_nodes:
      for dep in deps:
        if dep in incomplete_nodes:
          edges.add((dep, slug))

  cycle_nodes = concordance_lint._has_cycle(incomplete_nodes, edges)
  cycle_set = set(cycle_nodes or [])

  rows: List[CutSpec] = []
  for slug, _, _, in_brief in ordered_defs:
    arch, discussion, design, built, impl_status, _ = raw_disk[slug]
    unmet = [
        dep
        for dep in resolved_deps[slug]
        if raw_disk[dep][4] not in _UNBLOCKING_IMPL_STATUSES
    ]
    inv = invalid_map[slug]
    next_cmd = _compute_recommendation(
        slug=slug,
        design=design,
        built=built,
        impl_status=impl_status,
        unmet_deps=unmet,
        invalid_deps=inv,
        deadlocked=(slug in cycle_set),
    )
    rows.append(
        CutSpec(
            slug=slug,
            archetype=arch,
            depends_on=resolved_deps[slug],
            invalid_deps=inv,
            in_brief=in_brief,
            discussion=discussion,
            design=design,
            built=built,
            impl_status=impl_status,
            next_command=next_cmd,
        )
    )
  return rows, cycle_nodes, warnings


def _format_table(rows: Sequence[CutSpec]) -> List[str]:
  lines = [
      (
          "| Subsystem Cut | Archetype | Discussion | Design | Built | Next"
          " Slash Command |"
      ),
      "| :--- | :--- | :--- | :--- | :--- | :--- |",
  ]
  for row in rows:
    lines.append(
        f"| `{row.slug}` | `{row.archetype}` | {row.discussion} | "
        f"{row.design} | {row.built} | {row.next_command} |"
    )
  return lines


def compute_status(docroot: Path) -> Tuple[int, Dict[str, object]]:
  """Computes workspace lifecycle state, 6-column table rows, and next action."""
  brief_path = docroot / "architecture_brief.md"
  specs_dir = docroot / "specs"
  physical_dirs = (
      sorted(
          p.name
          for p in specs_dir.iterdir()
          if p.is_dir() and not p.name.startswith(".")
      )
      if specs_dir.is_dir()
      else []
  )

  # Greenfield Zero-State: neither brief nor cut directories exist.
  if not brief_path.is_file() and not physical_dirs:
    return 0, {
        "state": "GREENFIELD_ZERO_STATE",
        "docroot": str(docroot),
        "warnings": [],
        "cuts": [],
        "adhoc_cuts": [],
        "next_recommendations": [
            '/sdd-egm-architect "<idea>"',
            '/sdd-egm-draft-and-discuss "<intent>"',
        ],
        "deadlock_cycle": None,
        "terminal_complete": False,
    }

  # Standalone Spec Suite: specs/ cuts without architecture_brief.md.
  if not brief_path.is_file():
    standalone_defs: List[Tuple[str, Optional[str], List[str], bool]] = []
    # Prioritize in-progress (design.md present) ahead of unstarted, tie-break lexically.
    ordered_names = sorted(
        physical_dirs,
        key=lambda name: (not (specs_dir / name / "design.md").is_file(), name),
    )
    for name in ordered_names:
      standalone_defs.append((name, None, [], False))
    rows, cycle_nodes, warnings = _build_cut_rows(
        standalone_defs,
        specs_dir,
        set(physical_dirs),
        allow_missing_deps_unblock=True,
    )
    next_recs: List[str] = []
    terminal_complete = False
    if cycle_nodes:
      warnings.append(
          f"DEADLOCK_CYCLE: circular dependency among {', '.join(cycle_nodes)}"
      )
    else:
      unblocked_incomplete = [r for r in rows if r.next_command.startswith("/")]
      eval_pending = [r for r in rows if r.built == "[EVAL_PEND]"]
      if unblocked_incomplete:
        next_recs.append(unblocked_incomplete[0].next_command)
      elif eval_pending:
        for row in eval_pending:
          next_recs.append(f"/sdd-egm-build {row.slug}")
      elif rows and all(r.built == "[DONE]" for r in rows):
        terminal_complete = True
    return 0, {
        "state": "STANDALONE_SPEC_SUITE",
        "docroot": str(docroot),
        "warnings": warnings,
        "cuts": [r._asdict() for r in rows],
        "adhoc_cuts": [],
        "next_recommendations": next_recs,
        "deadlock_cycle": cycle_nodes,
        "terminal_complete": terminal_complete,
    }

  # Brief present.
  try:
    brief_text = brief_path.read_text(encoding="utf-8")
  except (OSError, UnicodeDecodeError) as error:
    return 2, {"error": f"Cannot read {brief_path}: {error}"}

  brief_meta = concordance_lint._parse_frontmatter(brief_text)
  sec5_cuts = _parse_section5(brief_text)
  any_design_md = any(
      (specs_dir / d / "design.md").is_file() for d in physical_dirs
  )

  inferred = False
  if "sdd_status" in brief_meta:
    raw_status = brief_meta["sdd_status"].strip()
    if raw_status not in _BRIEF_VALID_STATUSES:
      return 0, {
          "state": "WORKSPACE_INCONSISTENT",
          "docroot": str(docroot),
          "warnings": [
              f"Invalid sdd_status {raw_status!r} in architecture_brief.md "
              "(expected DRAFT or HARDENED)."
          ],
          "cuts": [],
          "adhoc_cuts": [],
          "next_recommendations": [],
          "deadlock_cycle": None,
          "terminal_complete": False,
      }
    brief_status = raw_status
  else:
    inferred = True
    if any_design_md:
      brief_status = "HARDENED"
    elif sec5_cuts:
      brief_status = "DRAFT"
    else:
      return 0, {
          "state": "WORKSPACE_INCONSISTENT",
          "docroot": str(docroot),
          "warnings": [
              "architecture_brief.md has no sdd_status, no specs/*/design.md, "
              "and no Section 5 cuts."
          ],
          "cuts": [],
          "adhoc_cuts": [],
          "next_recommendations": ["/sdd-egm-architect"],
          "deadlock_cycle": None,
          "terminal_complete": False,
      }

  declared_slugs = [slug for slug, _, _ in sec5_cuts]
  declared_set = set(declared_slugs)
  brief_defs = [(slug, arch, deps, True) for slug, arch, deps in sec5_cuts]
  rows, cycle_nodes, warnings = _build_cut_rows(
      brief_defs,
      specs_dir,
      declared_set,
      allow_missing_deps_unblock=False,
  )

  adhoc_names = [d for d in physical_dirs if d not in declared_set]
  adhoc_defs = [(d, None, [], False) for d in adhoc_names]
  adhoc_rows, _, adhoc_warnings = _build_cut_rows(
      adhoc_defs,
      specs_dir,
      set(physical_dirs),
      allow_missing_deps_unblock=True,
  )
  warnings.extend(adhoc_warnings)

  for row in rows:
    if row.invalid_deps:
      warnings.append(
          f"INVALID_PREREQUISITE: cut '{row.slug}' references undeclared "
          f"prerequisite(s): {', '.join(row.invalid_deps)}"
      )

  next_recs = []
  terminal_complete = False
  if cycle_nodes:
    warnings.append(
        f"DEADLOCK_CYCLE: circular dependency among {', '.join(cycle_nodes)}; "
        "repair Depends on: in Section 5 of architecture_brief.md."
    )
  elif brief_status == "DRAFT":
    next_recs.append("/sdd-egm-architect-review")
  else:
    unblocked_incomplete = [r for r in rows if r.next_command.startswith("/")]
    eval_pending = [r for r in rows if r.built == "[EVAL_PEND]"]
    if unblocked_incomplete:
      next_recs.append(unblocked_incomplete[0].next_command)
    elif eval_pending:
      for row in eval_pending:
        next_recs.append(f"/sdd-egm-build {row.slug}")
    elif rows and all(r.built == "[DONE]" for r in rows):
      terminal_complete = True

  state_label = f"BRIEF_{brief_status}"
  if inferred:
    state_label = f"{state_label}_INFERRED"

  return 0, {
      "state": state_label,
      "docroot": str(docroot),
      "warnings": warnings,
      "cuts": [r._asdict() for r in rows],
      "adhoc_cuts": [r._asdict() for r in adhoc_rows],
      "next_recommendations": next_recs,
      "deadlock_cycle": cycle_nodes,
      "terminal_complete": terminal_complete,
  }


def format_status_text(payload: Dict[str, object]) -> str:
  """Renders `compute_status` payload as concise markdown for Mode 1."""
  state = str(payload["state"])
  lines = [f"**Workspace State:** `{state}` (`{payload['docroot']}`)"]

  warnings = payload.get("warnings") or []
  if warnings:
    lines.append("")
    lines.append("**Diagnostics:**")
    for warning in warnings:
      lines.append(f"* {warning}")

  cuts_raw = payload.get("cuts") or []
  if cuts_raw:
    lines.append("")
    lines.extend(_format_table([CutSpec(**c) for c in cuts_raw]))

  adhoc_raw = payload.get("adhoc_cuts") or []
  if adhoc_raw:
    lines.append("")
    lines.append("## Ad-Hoc / In-Progress Standalone Cuts")
    lines.append("")
    lines.extend(_format_table([CutSpec(**c) for c in adhoc_raw]))

  next_recs = payload.get("next_recommendations") or []
  if payload.get("terminal_complete"):
    lines.append("")
    lines.append(
        "**Status:** Complete — all declared cuts have reached `VERIFIED`. "
        "Run the full test suite or `/sdd-egm-guide audit`."
    )
  elif next_recs:
    lines.append("")
    if state == "GREENFIELD_ZERO_STATE":
      lines.append(
          f"**Next Recommended Commands:** Multi-cut systems: `{next_recs[0]}` "
          f"| Single feature: `{next_recs[1]}`"
      )
    else:
      lines.append(
          "**Next Recommended Command:** "
          + ", ".join(f"`{cmd}`" for cmd in next_recs)
      )
  elif state == "WORKSPACE_INCONSISTENT":
    lines.append("")
    lines.append(
        "**Next Recommended Command:** Suppressed until"
        " `WORKSPACE_INCONSISTENT` diagnostic above is resolved."
    )

  return "\n".join(lines)


def compute_health(
    docroot: Path, workspace_root: Path
) -> Tuple[int, Dict[str, object]]:
  """Runs Mode 4 documentation and test-lock health checks."""
  if not docroot.is_dir():
    return 2, {
        "error": f"Documentation root not found: {docroot}",
        "remediations": [
            "Initialize SDD-EGM with `/sdd-egm-architect` or pass `--docroot"
            " PATH`."
        ],
    }

  brief_path = docroot / "architecture_brief.md"
  specs_dir = docroot / "specs"
  physical_dirs = (
      sorted(
          p.name
          for p in specs_dir.iterdir()
          if p.is_dir() and not p.name.startswith(".")
      )
      if specs_dir.is_dir()
      else []
  )

  orphaned_dirs: List[str] = []
  unpromoted_drafts: List[str] = []
  broken_refs: List[str] = []
  dep_issues: List[str] = []
  stale_locks: List[str] = []
  healthy_locks: List[str] = []
  remediations: List[str] = []

  if (docroot / ".architecture_brief_draft.md").is_file():
    unpromoted_drafts.append(str(docroot / ".architecture_brief_draft.md"))
  for cut_name in physical_dirs:
    draft_file = specs_dir / cut_name / ".design_draft.md"
    if draft_file.is_file():
      unpromoted_drafts.append(str(draft_file))

  declared_slugs: Set[str] = set()
  has_eval_pending = False

  if brief_path.is_file():
    try:
      brief_text = brief_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
      return 2, {"error": f"Cannot read {brief_path}: {error}"}
    sec5 = _parse_section5(brief_text)
    declared_slugs = {slug for slug, _, _ in sec5}
    for cut_name in physical_dirs:
      if cut_name not in declared_slugs:
        orphaned_dirs.append(str(specs_dir / cut_name))

    nodes = set(declared_slugs)
    edges: Set[Tuple[str, str]] = set()
    for slug, _, deps in sec5:
      for dep in deps:
        if dep not in nodes:
          dep_issues.append(
              f"Cut '{slug}' references undeclared prerequisite '{dep}' in"
              " Section 5."
          )
        else:
          edges.add((dep, slug))
    cycle_nodes = concordance_lint._has_cycle(nodes, edges)
    if cycle_nodes:
      dep_issues.append(
          f"Cyclic dependency in Section 5 involving: {', '.join(cycle_nodes)}."
      )
  elif physical_dirs:
    nodes = set(physical_dirs)
    edges = set()
    for cut_name in physical_dirs:
      meta: Dict[str, str] = {}
      design_path = specs_dir / cut_name / "design.md"
      draft_path = specs_dir / cut_name / ".design_draft.md"
      if design_path.is_file():
        meta = _parse_frontmatter_safe(design_path)
      elif draft_path.is_file():
        meta = _parse_frontmatter_safe(draft_path)
      raw_deps = meta.get("sdd_depends_on", "")
      if raw_deps.startswith("[") and raw_deps.endswith("]"):
        raw_deps = raw_deps[1:-1]
      for dep in concordance_lint._parse_list_tokens(raw_deps):
        if dep not in nodes:
          dep_issues.append(
              f"Cut '{cut_name}' references missing dependency '{dep}'."
          )
        else:
          edges.add((dep, cut_name))
    cycle_nodes = concordance_lint._has_cycle(nodes, edges)
    if cycle_nodes:
      dep_issues.append(
          f"Cyclic sdd_depends_on involving: {', '.join(cycle_nodes)}."
      )

  docs_to_lint: List[Path] = []
  if brief_path.is_file():
    docs_to_lint.append(brief_path)
  for cut_name in physical_dirs:
    design_path = specs_dir / cut_name / "design.md"
    if design_path.is_file():
      docs_to_lint.append(design_path)
      meta = _parse_frontmatter_safe(design_path)
      if meta.get("sdd_impl_status", "").strip() == "EVAL_PENDING":
        has_eval_pending = True

  for doc in docs_to_lint:
    captured_err = io.StringIO()
    with contextlib.redirect_stderr(captured_err):
      lint_code = concordance_lint.lint_document(
          doc, docroot=docroot, check_structure=True
      )
    if lint_code != 0:
      for line in captured_err.getvalue().splitlines():
        if line.strip():
          broken_refs.append(line.strip())

  # Check .test_lock.json in workspace root and docroot parent (deduplicated).
  lock_candidates: List[Path] = []
  seen_lock_paths: Set[Path] = set()
  for base in (workspace_root, docroot.parent):
    candidate = base / ".test_lock.json"
    resolved = candidate.resolve()
    if resolved not in seen_lock_paths:
      seen_lock_paths.add(resolved)
      lock_candidates.append(candidate)

  for lock_path in lock_candidates:
    if lock_path.is_file():
      if has_eval_pending:
        healthy_locks.append(str(lock_path))
      else:
        stale_locks.append(str(lock_path))
        remediations.append(
            "python3 scripts/sdd_egm_test_lock.py unlock --lock-file"
            f" {lock_path}"
        )

  if orphaned_dirs:
    remediations.append(
        "Link orphaned specs/ directories in architecture_brief.md Section 5 "
        "or remove obsolete directories."
    )
  if unpromoted_drafts:
    remediations.append(
        "Resume or promote active draft files with `/sdd-egm-architect` or "
        "`/sdd-egm-draft-and-discuss <cut>`."
    )
  if broken_refs:
    remediations.append(
        "Fix broken relative links or structural errors reported above and "
        "re-run `sdd_egm_concordance_lint.py --structure`."
    )
  if dep_issues:
    remediations.append(
        "Repair invalid or cyclic `Depends on:` / `sdd_depends_on` edges."
    )

  discrepancies = (
      len(orphaned_dirs)
      + len(unpromoted_drafts)
      + len(broken_refs)
      + len(dep_issues)
      + len(stale_locks)
  )
  payload: Dict[str, object] = {
      "status": "PASS" if discrepancies == 0 else "FAIL",
      "docroot": str(docroot),
      "orphaned_directories": orphaned_dirs,
      "unpromoted_drafts": unpromoted_drafts,
      "broken_cross_references": broken_refs,
      "dependency_issues": dep_issues,
      "stale_test_locks": stale_locks,
      "intentional_eval_pending_locks": healthy_locks,
      "remediations": remediations,
  }
  return (0 if discrepancies == 0 else 1), payload


def format_health_text(payload: Dict[str, object]) -> str:
  """Renders `compute_health` output as banner or categorized discrepancy list."""
  if payload.get("status") == "PASS":
    lines = [CLEAN_HEALTH_BANNER]
    if payload.get("intentional_eval_pending_locks"):
      lines.append(
          "Retained test lock(s) (healthy under EVAL_PENDING): "
          + ", ".join(payload["intentional_eval_pending_locks"])
      )
    return "\n".join(lines)

  lines = [f"🔴 Documentation Health: FAIL (`{payload['docroot']}`)"]
  sections = [
      ("Orphaned Spec Directories", payload.get("orphaned_directories") or []),
      ("Unpromoted Drafts", payload.get("unpromoted_drafts") or []),
      (
          "Broken Cross-References & Structure",
          payload.get("broken_cross_references") or [],
      ),
      ("Dependency Integrity", payload.get("dependency_issues") or []),
      ("Stale Test Locks", payload.get("stale_test_locks") or []),
  ]
  for title, items in sections:
    if items:
      lines.append("")
      lines.append(f"### {title}")
      for item in items:
        lines.append(f"* {item}")

  remediations = payload.get("remediations") or []
  if remediations:
    lines.append("")
    lines.append("### Candidate Remediation Actions")
    for rem in remediations:
      lines.append(f"* {rem}")
  return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
  parser = argparse.ArgumentParser(
      description=(
          "Inspect SDD-EGM workspace status or run documentation health checks."
      )
  )
  parser.add_argument(
      "--mode",
      required=True,
      choices=("status", "health"),
      help="Mode 1 ('status') or Mode 4 ('health').",
  )
  parser.add_argument(
      "--docroot",
      help=(
          "Path to openspec docroot (default: <workspace-root>/docs/openspec or"
          " .openspec)."
      ),
  )
  parser.add_argument(
      "--workspace-root",
      help=(
          "Workspace root for .test_lock.json lookup and auto-discovery"
          " (default: CWD)."
      ),
  )
  parser.add_argument(
      "--json",
      action="store_true",
      help="Output structured JSON.",
  )
  args = parser.parse_args(argv)

  workspace_root = (
      Path(args.workspace_root).resolve() if args.workspace_root else Path.cwd()
  )
  docroot = (
      Path(args.docroot).resolve()
      if args.docroot
      else _discover_docroot(workspace_root)
  )

  if args.mode == "status":
    code, payload = compute_status(docroot)
    if code != 0:
      if args.json:
        print(json.dumps(payload, indent=2))
      else:
        print(payload.get("error", "Unknown error."), file=sys.stderr)
      return code
    print(
        json.dumps(payload, indent=2)
        if args.json
        else format_status_text(payload)
    )
    return 0

  code, payload = compute_health(docroot, workspace_root)
  if code == 2:
    if args.json:
      print(json.dumps(payload, indent=2))
    else:
      print(
          payload.get("error", "Documentation root missing."), file=sys.stderr
      )
    return 2
  print(
      json.dumps(payload, indent=2)
      if args.json
      else format_health_text(payload)
  )
  return code


if __name__ == "__main__":
  sys.exit(main())
