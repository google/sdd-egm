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

"""Offline pre-flight referential integrity and cross-cut slug concordance linter."""

import argparse
from pathlib import Path
import re
import sys
from typing import Dict, List, Optional, Set, Tuple, Union

TRIAGE_LOG_NAME = "architecture_triage_log.md"
VALID_ARCHETYPES: Set[str] = {"module", "container_service", "infra"}
VALID_IMPL_STATUSES: Set[str] = {"NOT_STARTED", "EVAL_PENDING", "VERIFIED"}
VALID_BRIEF_STATUSES: Set[str] = {"DRAFT", "HARDENED"}
VALID_TEST_TIERS: Set[str] = {"unit", "linter", "probe", "eval"}
DEPENDENCY_SENTINELS: Set[str] = {
    "",
    "none",
    "n/a",
    "null",
    "nil",
    "-",
    "[]",
}
_SNAKE_CASE_RE = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def _find_repo_root(start_path: Path) -> Path:
  """Finds repository root by searching upward for .git marker, defaulting to cwd.

  Args:
    start_path: Path from which to start the upward directory traversal.

  Returns:
    Path to directory containing .git, or Path.cwd() if not encountered.

  Preconditions:
    start_path is a valid Path instance.

  Side Effects:
    Reads directory metadata along parent path hierarchy on local filesystem.

  Raises:
    OSError: If filesystem path resolution fails due to OS-level permission faults.

  Thread-Safety Invariant:
    Thread-safe read-only filesystem traversal with no shared mutable state.
  """
  current_path = start_path.resolve()
  if current_path.is_file():
    current_path = current_path.parent
  while current_path != current_path.parent:
    if (
        (current_path / ".jj").exists()
        or (current_path / ".git").exists()
        or (current_path / ".hg").exists()
        or (current_path / ".codex-plugin" / "plugin.json").exists()
    ):
      return current_path
    current_path = current_path.parent
  return Path.cwd()


def _is_pruned(link_path: str) -> bool:
  """Returns True if the link targets a VCS, node_modules, or .venv directory.

  Args:
    link_path: Raw markdown relative path string to inspect.

  Returns:
    True if any path component belongs to a pruned directory name, else False.

  Preconditions:
    link_path is a string representing a candidate link target.

  Side Effects:
    None.

  Raises:
    None.

  Thread-Safety Invariant:
    Pure stateless function; completely thread-safe.
  """
  parts = Path(link_path).parts
  return any(
      part_name in {".git", ".hg", ".jj", "node_modules", ".venv"}
      for part_name in parts
  )


def _strip_inline_code_spans(line: str) -> str:
  """Replaces matched inline backtick code spans with a single space.

  Matches CommonMark-style equal-length backtick runs on a single line while
  ignoring backslash-escaped backticks outside code spans. Unmatched backtick
  runs remain intact so later Markdown links on the same line are still checked,
  and replacing a span with a space keeps links whose label is inline code (such
  as ``[`foo.py`](foo.py)``) visible to link scanning.
  """
  if "`" not in line:
    return line
  pieces: List[str] = []
  index = 0
  length = len(line)
  while index < length:
    char = line[index]
    if char == "\\" and index + 1 < length and line[index + 1] in ("\\", "`"):
      pieces.append(line[index : index + 2])
      index += 2
      continue
    if char != "`":
      pieces.append(char)
      index += 1
      continue
    run_end = index
    while run_end < length and line[run_end] == "`":
      run_end += 1
    tick_count = run_end - index
    search = run_end
    close_end = -1
    while search < length:
      if line[search] == "`":
        cand_end = search
        while cand_end < length and line[cand_end] == "`":
          cand_end += 1
        if cand_end - search == tick_count:
          close_end = cand_end
          break
        search = cand_end
      else:
        search += 1
    if close_end != -1:
      pieces.append(" ")
      index = close_end
    else:
      pieces.append(line[index:run_end])
      index = run_end
  return "".join(pieces)


def _is_external_or_anchor(link_path: str) -> bool:
  """Returns True if link has external URI scheme or is a local anchor.

  Args:
    link_path: Raw markdown link target string.

  Returns:
    True if link_path starts with '#' or an external URI scheme, else False.

  Preconditions:
    link_path is a string.

  Side Effects:
    None.

  Raises:
    None.

  Thread-Safety Invariant:
    Pure stateless function; completely thread-safe.
  """
  if link_path.startswith("#"):
    return True
  lower = link_path.lower()
  return (
      lower.startswith("http://")
      or lower.startswith("https://")
      or lower.startswith("mailto:")
  )


SYNTHESIZER_TOOLS: Set[str] = {
    "apply_patch",
    "close_agent",
    "exec_command",
    "spawn_agent",
    "wait_agent",
}

FORBIDDEN_GOLDFISH_TOOLS: Set[str] = {
    "apply_patch",
    "close_agent",
    "followup_task",
    "interrupt_agent",
    "request_user_input",
    "send_input",
    "send_message",
    "spawn_agent",
    "wait",
    "wait_agent",
}


def validate_agent_frontmatter(agent_text: str, agent_name: str) -> List[str]:
  """Validates Synthesizer 5-tool perimeter and Goldfish read-only/non-spawning tool bounds.

  Args:
    agent_text: Raw markdown text of an agent definition file
      (agents/sdd_egm_*.md).
    agent_name: Stem name of the agent file (e.g.
      'sdd_egm_synthesizer_code_critic').

  Returns:
    List of human-readable validation error strings; empty list when valid.

  Preconditions:
    agent_text and agent_name are strings.

  Side Effects:
    None.

  Raises:
    None.

  Thread-Safety Invariant:
    Pure stateless function; completely thread-safe.
  """
  errors: List[str] = []
  fm_match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", agent_text, re.DOTALL)
  if not fm_match:
    errors.append(f"{agent_name}: Missing YAML frontmatter block.")
    return errors

  # Accepts only a top-level `tools:` key followed by a block list of bare tool
  # names. Anything else (flow lists, quoted or commented items, a repeated
  # key) is reported rather than skipped, so an unparsed tool cannot slip past
  # the perimeter checks below.
  fm_body = fm_match.group(1)
  tools: Set[str] = set()
  tools_keys = 0
  in_tools = False
  for line in fm_body.splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
      continue
    if re.match(r"^tools\s*:", line):
      tools_keys += 1
      in_tools = True
      if not re.match(r"^tools:\s*$", line):
        errors.append(
            f"{agent_name}: tools must be a block list of bare tool names; "
            f"cannot parse {stripped!r}."
        )
      continue
    if in_tools:
      if re.match(r"^[A-Za-z0-9_]+\s*:", line):
        in_tools = False
        continue
      item_match = re.match(r"^-\s+([A-Za-z0-9_]+)$", stripped)
      if item_match:
        tools.add(item_match.group(1))
      else:
        errors.append(
            f"{agent_name}: cannot parse tools entry {stripped!r}; use "
            "'- <tool_name>' with no quotes or comments."
        )

  is_synthesizer = agent_name.startswith("sdd_egm_synthesizer_")
  is_goldfish = agent_name.startswith(
      ("sdd_egm_gb_", "sdd_egm_gr_", "sdd_egm_code_auditor_")
  )
  if tools_keys > 1:
    errors.append(f"{agent_name}: tools is declared {tools_keys} times.")
  if (is_synthesizer or is_goldfish) and tools_keys == 0:
    errors.append(f"{agent_name}: Missing tools list.")

  if is_synthesizer:
    if tools != SYNTHESIZER_TOOLS:
      extra = sorted(tools - SYNTHESIZER_TOOLS)
      missing = sorted(SYNTHESIZER_TOOLS - tools)
      errors.append(
          f"{agent_name}: Synthesizer tool perimeter violation "
          f"(extra={extra}, missing={missing}); expected {sorted(SYNTHESIZER_TOOLS)}."
      )
  elif is_goldfish:
    forbidden = sorted(tools & FORBIDDEN_GOLDFISH_TOOLS)
    if forbidden:
      errors.append(
          f"{agent_name}: Goldfish read-only/non-spawning tool perimeter violation; "
          f"forbidden tools declared: {forbidden}."
      )

  return errors


def _parse_frontmatter(content: str) -> Dict[str, str]:
  """Extracts key-value metadata from leading YAML or HTML-comment frontmatter."""
  block = ""
  yaml_match = re.match(
      r"^\s*---\s*\n(.*?)\n---(?:\s*\n|\s*$)", content, re.DOTALL
  )
  if yaml_match:
    block = yaml_match.group(1)
  else:
    html_match = re.match(
        r"^\s*<!--\s*\n(.*?)\n-->(?:\s*\n|\s*$)", content, re.DOTALL
    )
    if html_match:
      block = html_match.group(1)

  metadata: Dict[str, str] = {}
  for raw_line in block.splitlines():
    match = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", raw_line.strip())
    if match:
      val = match.group(2).strip().strip("'\"")
      metadata[match.group(1)] = val
  return metadata


def _parse_list_tokens(raw_value: str) -> List[str]:
  """Splits comma-separated values, strips backticks, and drops sentinels."""
  tokens: List[str] = []
  for part in raw_value.split(","):
    cleaned = part.strip().strip("`").strip()
    if cleaned.lower() in DEPENDENCY_SENTINELS:
      continue
    tokens.append(cleaned)
  return tokens


def _has_cycle(
    nodes: Set[str], edges: Set[Tuple[str, str]]
) -> Optional[List[str]]:
  """Returns participating nodes if the directed graph has a cycle, else None."""
  indegree: Dict[str, int] = {node: 0 for node in nodes}
  adj: Dict[str, List[str]] = {node: [] for node in nodes}
  for src, dst in edges:
    if src in nodes and dst in nodes:
      adj[src].append(dst)
      indegree[dst] += 1
  queue = sorted(node for node, deg in indegree.items() if deg == 0)
  visited = 0
  while queue:
    curr = queue.pop(0)
    visited += 1
    for nxt in sorted(adj[curr]):
      indegree[nxt] -= 1
      if indegree[nxt] == 0:
        queue.append(nxt)
  if visited == len(nodes):
    return None
  return sorted(node for node, deg in indegree.items() if deg > 0)


def _table_cells(row: str) -> List[str]:
  """Splits a markdown table row into trimmed cell strings."""
  parts = re.split(r"(?<!\\)\|", row.strip().strip("|"))
  return [cell.strip() for cell in parts]


def _extract_table_rows(
    section_lines: List[str],
) -> Optional[Tuple[List[str], List[List[str]]]]:
  """Returns (headers, data_rows) for the first markdown table in section_lines."""
  in_fence = False
  fence_char = ""
  fence_len = 0
  table_lines: List[str] = []
  for line in section_lines:
    fence_match = _FENCE_RE.match(line)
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
    if line.lstrip().startswith("|"):
      table_lines.append(line)
    elif table_lines:
      break
  if len(table_lines) < 2:
    return None
  headers = _table_cells(table_lines[0])
  rows: List[List[str]] = []
  for row in table_lines[1:]:
    if re.match(r"^\|\s*:?-{3,}", row.strip()):
      continue
    rows.append(_table_cells(row))
  return headers, rows


def _sibling_design_verified(brief_path: Path, cut_slug: str) -> bool:
  """Returns True when specs/<cut_slug>/design.md marks sdd_impl_status: VERIFIED."""
  design_path = brief_path.parent / "specs" / cut_slug / "design.md"
  if not design_path.is_file():
    return False
  try:
    meta = _parse_frontmatter(design_path.read_text(encoding="utf-8"))
  except OSError:
    return False
  return meta.get("sdd_impl_status") == "VERIFIED"


def _validate_brief_structure(
    target: Path,
    content: str,
    lines: List[str],
    declared_cut_slugs: Set[str],
) -> List[str]:
  """Validates architectural brief frontmatter, Section 5 cuts, Mermaid DAG, and CINV links."""
  errors: List[str] = []
  meta = _parse_frontmatter(content)
  if not meta.get("sdd_system"):
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Brief frontmatter missing non-empty"
        " sdd_system]"
    )
  brief_status = meta.get("sdd_status", "")
  if brief_status not in VALID_BRIEF_STATUSES:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Brief frontmatter sdd_status must be"
        f" DRAFT or HARDENED, got {brief_status!r}]"
    )
  if not declared_cut_slugs:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: No Section 5 cuts declared]"
    )
    return errors

  for slug in sorted(declared_cut_slugs):
    if not _SNAKE_CASE_RE.match(slug):
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Cut slug {slug!r} must be lowercase"
          " snake_case]"
      )

  # Collect Section 1 declared CINV-* IDs and Section 3 Mermaid graph outside other sections.
  cinvs: Set[str] = set()
  mermaid_nodes: Set[str] = set()
  mermaid_edges: Set[Tuple[str, str]] = set()
  found_mermaid = False

  section = 0
  in_fence = False
  fence_char = ""
  fence_len = 0
  in_mermaid = False
  for line in lines:
    fence_match = _FENCE_RE.match(line)
    if fence_match:
      marker = fence_match.group(1)
      info = fence_match.group(2).strip().lower()
      if not in_fence:
        in_fence = True
        fence_char = marker[0]
        fence_len = len(marker)
        in_mermaid = section == 3 and info.startswith("mermaid")
        if in_mermaid:
          found_mermaid = True
      elif marker[0] == fence_char and len(marker) >= fence_len:
        in_fence = False
        in_mermaid = False
      continue
    if in_fence:
      if in_mermaid:
        stripped = line.strip()
        if not stripped or stripped.startswith((
            "flowchart",
            "graph",
            "subgraph",
            "end",
            "%%",
            "classDef",
            "class ",
            "style ",
            "linkStyle",
        )):
          continue
        edge_match = re.match(
            r"^([A-Za-z0-9_-]+)(?:\[[^\]]*\]|\([^)]*\)|\{[^}]*\})?\s*--+(?:\|[^|]*\|)?-?>\s*([A-Za-z0-9_-]+)",
            stripped,
        )
        if edge_match:
          src, dst = edge_match.group(1), edge_match.group(2)
          mermaid_nodes.add(src)
          mermaid_nodes.add(dst)
          mermaid_edges.add((src, dst))
        else:
          node_match = re.match(
              r"^([A-Za-z0-9_-]+)(?:\s*(?:\[|\(|\{)|$)", stripped
          )
          if node_match:
            mermaid_nodes.add(node_match.group(1))
      continue

    sec_match = re.match(r"^##\s+([0-9]+)(?:\.|\s)", line)
    if sec_match:
      section = int(sec_match.group(1))
      continue
    if section == 1:
      for cinv in re.findall(r"\b(CINV-[A-Za-z0-9_-]+)\b", line):
        cinvs.add(cinv)

  if not found_mermaid:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 3 missing mermaid flowchart]"
    )

  # Parse Section 5 Archetype, Depends on, and Upholds per cut.
  declared_edges: Set[Tuple[str, str]] = set()
  in_sec5 = False
  current_slug: Optional[str] = None
  current_line = 1
  has_archetype = False
  in_fence = False
  for line_num, line in enumerate(lines, start=1):
    fence_match = _FENCE_RE.match(line)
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
      if current_slug and not has_archetype:
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:{current_line}: Cut '{current_slug}'"
            " missing * **Archetype:**]"
        )
      in_sec5 = False
      current_slug = None
      continue
    if not in_sec5:
      continue

    cut_match = re.match(
        r"^###\s+Cut\b.*?`([a-zA-Z0-9_-]+)`", line
    ) or re.match(r"^###\s+Cut\b.*?\(([a-zA-Z0-9_-]+)\)", line)
    if cut_match:
      if current_slug and not has_archetype:
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:{current_line}: Cut '{current_slug}'"
            " missing * **Archetype:**]"
        )
      current_slug = cut_match.group(1)
      current_line = line_num
      has_archetype = False
      continue

    if not current_slug:
      continue

    arch_match = re.match(r"^\s*\*\s+\*\*Archetype:\*\*\s*(.+)$", line)
    if arch_match:
      has_archetype = True
      arch_val = arch_match.group(1).strip().strip("`")
      if arch_val not in VALID_ARCHETYPES:
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:{line_num}: Cut '{current_slug}' has"
            f" invalid Archetype {arch_val!r}]"
        )
      continue

    dep_match = re.match(r"^\s*\*\s+\*\*Depends on:\*\*\s*(.+)$", line)
    if dep_match:
      for dep in _parse_list_tokens(dep_match.group(1)):
        if dep not in declared_cut_slugs:
          errors.append(
              f"[CONCORDANCE_ERROR: {target}:{line_num}: Cut '{current_slug}'"
              f" Depends on unknown cut '{dep}']"
          )
        else:
          declared_edges.add((dep, current_slug))
      continue

    upholds_match = re.match(r"^\s*\*\s+\*\*Upholds:\*\*\s*(.+)$", line)
    if upholds_match:
      for cinv in _parse_list_tokens(upholds_match.group(1)):
        if cinv not in cinvs:
          errors.append(
              f"[CONCORDANCE_ERROR: {target}:{line_num}: Cut '{current_slug}'"
              f" references undeclared invariant '{cinv}']"
          )

  if in_sec5 and current_slug and not has_archetype:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:{current_line}: Cut '{current_slug}'"
        " missing * **Archetype:**]"
    )

  if found_mermaid:
    missing_nodes = sorted(declared_cut_slugs - mermaid_nodes)
    if missing_nodes:
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Section 3 Mermaid graph omits cuts"
          f" {missing_nodes}]"
      )
    missing_edges = sorted(declared_edges - mermaid_edges)
    if missing_edges:
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Section 3 Mermaid graph missing"
          f" Depends on edges {missing_edges}]"
      )
    extra_edges = sorted(mermaid_edges - declared_edges)
    if extra_edges:
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Section 3 Mermaid graph has extra"
          f" edges not in Section 5 Depends on {extra_edges}]"
      )

  cycle_nodes = _has_cycle(declared_cut_slugs, declared_edges)
  if cycle_nodes:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 5 dependency cycle involving"
        f" {cycle_nodes}]"
    )
  return errors


def _validate_design_structure(
    target: Path, content: str, lines: List[str]
) -> List[str]:
  """Validates design.md frontmatter and Section 4.1/4.2 consistency."""
  errors: List[str] = []
  meta = _parse_frontmatter(content)
  archetype = meta.get("sdd_cut_archetype", "")
  if archetype not in VALID_ARCHETYPES:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Design frontmatter sdd_cut_archetype"
        f" must be one of {sorted(VALID_ARCHETYPES)}, got {archetype!r}]"
    )
  impl_status = meta.get("sdd_impl_status", "")
  if impl_status not in VALID_IMPL_STATUSES:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Design frontmatter sdd_impl_status"
        f" must be one of {sorted(VALID_IMPL_STATUSES)}, got {impl_status!r}]"
    )

  # Slice Section 4.1 and Section 4.2 within Section 4.
  sec4_lines: List[str] = []
  in_sec4 = False
  for line in lines:
    if re.match(r"^##\s+4(?:\.|\s)", line):
      in_sec4 = True
      continue
    if in_sec4 and re.match(r"^##\s+[0-9]+(?:\.|\s)", line):
      break
    if in_sec4:
      sec4_lines.append(line)

  sub41_lines: List[str] = []
  sub42_lines: List[str] = []
  active_sub = ""
  for line in sec4_lines:
    if re.match(r"^###\s+(?:Subsection\s+)?4\.1\b", line):
      active_sub = "4.1"
      continue
    if re.match(r"^###\s+(?:Subsection\s+)?4\.2\b", line):
      active_sub = "4.2"
      continue
    if re.match(r"^###\s+", line):
      active_sub = ""
      continue
    if active_sub == "4.1":
      sub41_lines.append(line)
    elif active_sub == "4.2":
      sub42_lines.append(line)

  parsed_41 = _extract_table_rows(sub41_lines)
  if parsed_41 is None:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.1 missing Deliverable"
        " Status table]"
    )
    return errors
  headers_41, rows_41 = parsed_41
  norm_41 = [h.lower() for h in headers_41]
  if "deliverable" not in norm_41 or "test tier" not in norm_41:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.1 table must include"
        " 'Deliverable' and 'Test Tier' columns]"
    )
    return errors
  deliv_idx = norm_41.index("deliverable")
  tier_idx_41 = norm_41.index("test tier")
  seen_deliverables: Set[str] = set()
  deliverable_tiers: Dict[str, Tuple[str, ...]] = {}
  tiers_41: Set[str] = set()
  for row in rows_41:
    if len(row) <= max(deliv_idx, tier_idx_41):
      continue
    deliv = row[deliv_idx].strip().strip("`").strip()
    raw_tier = row[tier_idx_41].strip().strip("`").strip()
    if deliv in seen_deliverables:
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Duplicate deliverable '{deliv}' in"
          " Section 4.1]"
      )
    seen_deliverables.add(deliv)
    # Split directly instead of _parse_list_tokens so empty or sentinel values
    # (such as "none" or a trailing comma) fail validation instead of vanishing.
    row_tiers: List[str] = []
    row_valid = True
    for part in raw_tier.split(","):
      tier = part.strip().strip("`").strip().lower()
      if tier not in VALID_TEST_TIERS:
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:1: Invalid Test Tier {tier!r} for"
            f" '{deliv}' in Section 4.1]"
        )
        row_valid = False
      elif tier in row_tiers:
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:1: Duplicate Test Tier {tier!r} for"
            f" '{deliv}' in Section 4.1]"
        )
        row_valid = False
      else:
        row_tiers.append(tier)
    if row_valid and row_tiers:
      tiers_41.update(row_tiers)
      deliverable_tiers.setdefault(deliv, tuple(row_tiers))

  parsed_42 = _extract_table_rows(sub42_lines)
  if parsed_42 is None:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.2 missing Coverage table]"
    )
    return errors
  headers_42, rows_42 = parsed_42
  norm_42 = [h.lower() for h in headers_42]
  tier_idx_42 = next(
      (
          i
          for i, h in enumerate(norm_42)
          if h in {"primary verification tier", "test tier"}
      ),
      None,
  )
  if tier_idx_42 is None:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.2 table must include"
        " 'Primary Verification Tier' or 'Test Tier']"
    )
    return errors
  deliv_idx_42 = next(
      (
          i
          for i, h in enumerate(norm_42)
          if h in {
              "deliverable",
              "deliverables",
              "owning deliverable",
              "owning deliverables",
          }
      ),
      None,
  )
  tiers_42: Set[str] = set()
  for row in rows_42:
    if len(row) <= tier_idx_42:
      continue
    row_id = row[0].strip().strip("`").strip() or "<row>"
    tier = row[tier_idx_42].strip().strip("`").strip().lower()
    if tier not in VALID_TEST_TIERS:
      errors.append(
          f"[CONCORDANCE_ERROR: {target}:1: Invalid tier {tier!r} in Section"
          " 4.2]"
      )
      continue
    tiers_42.add(tier)
    if deliv_idx_42 is not None and len(row) > deliv_idx_42:
      refs = _parse_list_tokens(row[deliv_idx_42])
      known_tiers: List[Tuple[str, Tuple[str, ...]]] = []
      for ref in refs:
        if ref not in deliverable_tiers:
          if ref not in seen_deliverables:
            errors.append(
                f"[CONCORDANCE_ERROR: {target}:1: Section 4.2 row '{row_id}'"
                f" references unknown deliverable '{ref}' not in Section 4.1]"
            )
        else:
          known_tiers.append((ref, deliverable_tiers[ref]))
      if known_tiers and not any(tier in dts for _, dts in known_tiers):
        summary = ", ".join(
            f"{name}={','.join(dts)}" for name, dts in known_tiers
        )
        errors.append(
            f"[CONCORDANCE_ERROR: {target}:1: Section 4.2 row '{row_id}' uses"
            f" tier {tier!r}, contradicting Section 4.1 ({summary})]"
        )

  unbacked_tiers = sorted(tiers_41 - tiers_42)
  if unbacked_tiers:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.1 uses Test Tier(s)"
        f" {unbacked_tiers} not present in Section 4.2]"
    )
  unbacked_42_tiers = sorted(tiers_42 - tiers_41)
  if unbacked_42_tiers:
    errors.append(
        f"[CONCORDANCE_ERROR: {target}:1: Section 4.2 uses tier(s)"
        f" {unbacked_42_tiers} not assigned to any deliverable in Section 4.1]"
    )
  return errors


def lint_document(
    target_path: Union[str, Path],
    docroot: Optional[Union[str, Path]] = None,
    cut_slug: Optional[str] = None,
    check_structure: bool = False,
) -> int:
  """Lints a target document for referential integrity and cut slug concordance.

  Validates:
  1. Physical filesystem existence for all relative markdown file links resolved
     against the repository docroot and the target document's parent directory.
  2. Planned document exemptions for 'Target Design:' entries (or the legacy
     'Target Spec:' label) declared under
     uncompleted cuts in Section 5 of architecture_brief.md (cuts not marked
     'Status: Completed').
     Cuts marked 'Status: Completed' are strictly not exempted and must exist on
     disk.
  3. Strict triage-log-to-Section 5 cut slug referential concordance on
     architecture_brief.md, verifying that every '[DEFERRED_TO_CUT: <slug>]'
     tag in architecture_triage_log.md next to the brief (or in the Section 4
     table of an older brief) corresponds to a cut declared in Section 5.
  4. Bypasses cut slug concordance on component design.md documents.
  5. Rejects Section 5 '### Cut' headings on architecture_brief.md whose slug
  cannot be
     extracted (the slug must appear in backticks or parentheses), so a
     malformed cut
     declaration fails at lint time instead of silently dropping out of slug
     concordance.

  Args:
    target_path: Path string or Path object to target markdown document.
    docroot: Optional repository root path. If omitted, dynamically discovered
      by searching upward for '.git' from target_path, falling back to current
      working directory.
    cut_slug: Optional specific cut slug to validate against declared Section 5
      cuts.

  Returns:
    int: Exit code 0 on clean verification pass; exit code 1 if target file does
    not exist,
      cannot be read, or contains broken relative links, undeclared cut slugs,
      or unparseable Section 5 cut headings.

  Preconditions:
    target_path is a string or Path pointing to a target markdown file location.

  Side Effects:
    Reads target file from disk and writes diagnostic error lines to sys.stderr
    on failure.

  Raises:
    None. Handles file read errors internally and returns exit code 1.

  Thread-Safety Invariant:
    Thread-safe read-only filesystem validation across concurrent calls.
  """
  target = Path(target_path)
  if not target.is_absolute():
    target = (Path.cwd() / target).resolve()
  else:
    target = target.resolve()

  if not target.exists():
    sys.stderr.write(f"[CONCORDANCE_ERROR: {target_path}:1: Target file not found]\n")
    return 1

  docroot_path = Path(docroot).resolve() if docroot else _find_repo_root(target)

  try:
    content = target.read_text(encoding="utf-8")
  except Exception as read_error:
    sys.stderr.write(f"[CONCORDANCE_ERROR: {target}:1: Failed to read file: {read_error}]\n")
    return 1

  lines = content.splitlines()
  is_architecture_brief = target.name == "architecture_brief.md"

  if target.name.startswith("sdd_egm_") and target.suffix == ".md":
    agent_errors = validate_agent_frontmatter(content, target.stem)
    if agent_errors:
      for agent_err in agent_errors:
        sys.stderr.write(f"[CONCORDANCE_ERROR: {target}:1: {agent_err}]\n")
      return 1

  declared_cut_slugs: Set[str] = set()
  exempt_planned_paths: Set[str] = set()
  exempt_resolved_targets: Set[Path] = set()

  if is_architecture_brief:
    in_section_5 = False
    current_cut_slug: Optional[str] = None
    current_cut_status: Optional[str] = None
    current_target_doc: Optional[str] = None
    in_fence = False
    fence_char = ""
    fence_len = 0

    def commit_cut():
      nonlocal current_cut_slug, current_cut_status, current_target_doc
      if current_cut_slug:
        declared_cut_slugs.add(current_cut_slug)
        is_completed = (
            current_cut_status == "Completed"
            or _sibling_design_verified(target, current_cut_slug)
        )
        if current_cut_status and not is_completed and current_target_doc:
          exempt_planned_paths.add(current_target_doc)
          if not current_target_doc.startswith("/"):
            exempt_resolved_targets.add(
                (docroot_path / current_target_doc).resolve()
            )
            exempt_resolved_targets.add(
                (target.parent / current_target_doc).resolve()
            )
      current_cut_slug = None
      current_cut_status = None
      current_target_doc = None

    for line_number, line in enumerate(lines, start=1):
      fence_match = _FENCE_RE.match(line)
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
        in_section_5 = True
        continue
      elif in_section_5 and re.match(r"^##\s+[0-9]+(?:\.|\s)", line):
        commit_cut()
        in_section_5 = False
        continue

      if in_section_5:
        cut_header_match = re.match(
            r"^###\s+Cut\b.*?`([a-zA-Z0-9_-]+)`", line
        ) or re.match(r"^###\s+Cut\b.*?\(([a-zA-Z0-9_-]+)\)", line)
        if cut_header_match:
          commit_cut()
          current_cut_slug = cut_header_match.group(1)
          continue
        if re.match(r"^###\s+Cut\b", line):
          sys.stderr.write(
              f"[CONCORDANCE_ERROR: {target}:{line_number}: Section 5 cut heading lacks a "
              "backticked or parenthesized slug (expected '### Cut: `<slug>`')]\n"
          )
          return 1

        status_match = re.search(r"^\s*\*\s+\*\*Status:\*\*\s*([A-Za-z0-9_-]+)", line)
        if status_match:
          current_cut_status = status_match.group(1).strip()
          continue

        target_match = re.search(r"^\s*\*\s+\*\*Target (?:Design|Spec):\*\*\s*(?:`([^`]+)`|\[(?:[^\]]*)\]\(([^)]+)\)|(\S+))", line)
        if target_match:
          raw_target = target_match.group(1) or target_match.group(2) or target_match.group(3)
          if raw_target:
            current_target_doc = raw_target.strip()

    commit_cut()

  if is_architecture_brief and cut_slug and cut_slug not in declared_cut_slugs:
    sys.stderr.write(
        f"[CONCORDANCE_ERROR: {target}: Specified cut slug '{cut_slug}' not declared in Section 5]\n"
    )
    return 1

  in_section_4 = False
  in_fence = False
  fence_char = ""
  fence_len = 0
  for line_number, line in enumerate(lines, start=1):
    fence_match = _FENCE_RE.match(line)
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

    if is_architecture_brief:
      if re.match(r"^##\s+4(?:\.|\s)", line):
        in_section_4 = True
      elif in_section_4 and re.match(r"^##\s+[0-9]+(?:\.|\s)", line):
        in_section_4 = False

      if in_section_4:
        defer_matches = re.findall(r"\[DEFERRED_TO_CUT:\s*([a-zA-Z0-9_-]+)\]", line)
        for slug in defer_matches:
          if slug not in declared_cut_slugs:
            sys.stderr.write(
                f"[CONCORDANCE_ERROR: {target}:{line_number}: Cut slug '{slug}' in Section 4 not declared in Section 5]\n"
            )
            return 1

    md_links = re.findall(
        r"\[([^\]]*)\]\(([^)]+)\)", _strip_inline_code_spans(line)
    )
    for _, raw_link in md_links:
      link = raw_link.strip()
      if link.startswith("<") and link.endswith(">"):
        link = link[1:-1].strip()
      if _is_external_or_anchor(link) or _is_pruned(link):
        continue

      clean_link = link.split("#")[0].split("?")[0].strip()
      if not clean_link:
        continue
      if not Path(clean_link).exists():
        clean_link = re.sub(r":\d+(?::\d+)?$", "", clean_link)

      if clean_link in exempt_planned_paths:
        continue

      if clean_link.startswith("/"):
        docroot_resolved = docroot_path.resolve()
        abs_target = Path(clean_link).resolve()
        if not abs_target.is_relative_to(docroot_resolved):
          sys.stderr.write(
              f"[CONCORDANCE_ERROR: {target}:{line_number}: Link '{link}' escapes docroot]\n"
          )
          return 1
        rel_posix = abs_target.relative_to(docroot_resolved).as_posix()
        if rel_posix not in exempt_planned_paths and not abs_target.exists():
          sys.stderr.write(
              f"[CONCORDANCE_ERROR: {target}:{line_number}: Broken or out-of-docroot relative link '{link}']\n"
          )
          return 1
        continue

      docroot_resolved = docroot_path.resolve()
      docroot_target = (docroot_path / clean_link).resolve()
      parent_target = (target.parent / clean_link).resolve()
      if (
          docroot_target in exempt_resolved_targets
          or parent_target in exempt_resolved_targets
      ):
        continue
      docroot_ok = (
          docroot_target.is_relative_to(docroot_resolved)
          and docroot_target.exists()
      )
      parent_ok = (
          parent_target.is_relative_to(docroot_resolved)
          and parent_target.exists()
      )
      if not (docroot_ok or parent_ok):
        sys.stderr.write(
            f"[CONCORDANCE_ERROR: {target}:{line_number}: Broken or out-of-docroot relative link '{link}']\n"
        )
        return 1

  if is_architecture_brief:
    triage_log = target.parent / TRIAGE_LOG_NAME
    if triage_log.is_file():
      try:
        log_lines = triage_log.read_text(encoding="utf-8").splitlines()
      except Exception as read_error:
        sys.stderr.write(f"[CONCORDANCE_ERROR: {triage_log}:1: Failed to read file: {read_error}]\n")
        return 1
      for line_number, line in enumerate(log_lines, start=1):
        for slug in re.findall(r"\[DEFERRED_TO_CUT:\s*([a-zA-Z0-9_-]+)\]", line):
          if slug not in declared_cut_slugs:
            sys.stderr.write(
                f"[CONCORDANCE_ERROR: {triage_log}:{line_number}: Cut slug '{slug}' in the triage log not declared in Section 5 of {target.name}]\n"
            )
            return 1

  if check_structure:
    struct_errors: List[str] = []
    if is_architecture_brief:
      struct_errors = _validate_brief_structure(
          target, content, lines, declared_cut_slugs
      )
    elif target.name == "design.md":
      struct_errors = _validate_design_structure(target, content, lines)
    if struct_errors:
      for err in struct_errors:
        sys.stderr.write(f"{err}\n")
      return 1

  return 0


def main(argv: Optional[List[str]] = None) -> int:
  """Parses command-line arguments and executes concordance linting.

  Args:
    argv: Optional list of argument strings. Defaults to sys.argv[1:] when None.

  Returns:
    int: Exit code 0 on clean pass; exit code 1 on link failure, undeclared cut
    slug,
      structural contract violation, or missing target file.

  Preconditions:
    argv is None or a sequence of CLI argument strings including '--target
    <path>'.

  Side Effects:
    Reads target markdown files from disk and writes diagnostic error messages
    or
    CLI usage output to sys.stderr / sys.stdout.

  Raises:
    SystemExit: Raised by argparse.ArgumentParser.parse_args when required CLI
      arguments (such as '--target') are missing, invalid, or '--help' is
      passed.

  Thread-Safety Invariant:
    Thread-safe when invoked with an explicit argv list; relies on
    process-global
    sys.argv and sys.stderr streams when argv is None.
  """
  parser = argparse.ArgumentParser(
      description="Offline pre-flight referential integrity and cross-cut slug concordance linter."
  )
  parser.add_argument("--target", required=True, help="Target markdown document to lint.")
  parser.add_argument("--docroot", default=None, help="Root repository directory.")
  parser.add_argument("--cut-slug", default=None, help="Optional cut slug to verify against Section 5.")
  parser.add_argument(
      "--structure",
      action="store_true",
      default=False,
      help="Also run deterministic structural checks on brief/design docs.",
  )

  args = parser.parse_args(argv)
  return lint_document(args.target, args.docroot, args.cut_slug, args.structure)


if __name__ == "__main__":
  sys.exit(main())
