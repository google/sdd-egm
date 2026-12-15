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

"""Keeps triage decisions in log files that later reviews can read.

The architecture review records one row per triage decision. The rows live in
`architecture_triage_log.md`, next to `architecture_brief.md`, so that the
brief stays readable. Section 4 of the brief only links to the log.

The design review records its decisions in `goldfish_review_report.md`, which
grows large. Before a later review round, --review-report copies every
finding that already has a decision into `review_triage_log.md` next to the
report, one row each, so that reviewers can read the decisions without the
whole report.

Usage:
  sdd_egm_triage_log.py --brief PATH [--check]
  sdd_egm_triage_log.py --review-report PATH [--check]
  sdd_egm_triage_log.py --stats PATH [PATH ...] [--json]

Without --check, --brief mode:
  1. Creates the triage log if it does not exist.
  2. Moves decision rows that an older brief still holds in its Section 4
     table into the log, in order, skipping rows the log already has.
  3. Puts the one-line link to the log at the top of Section 4.
It changes nothing else, and running it again changes nothing.

Only what can be moved without loss is moved: a table whose rows each fit on
one line and have the six columns of the log. Any other text in Section 4
(notes, lists, tables of another shape) stays where it is, below the link. A
Section 4 whose heading does not name decisions or triage is left untouched.

With --check it writes nothing, prints what it would do, and exits 1 if
anything would change.

With --review-report it rewrites `review_triage_log.md` (for a report named
`<stem>_goldfish_review_report.md`, `<stem>_review_triage_log.md`) from the
report: every table row whose Disposition cell is filled, in report order.
The log is a copy; decisions are recorded in the report. When no finding has
a decision yet it writes nothing. With --check it writes nothing and exits 1
if the log would change.

With --stats it aggregates per-lens finding dispositions (Accepted, Deferred,
Rejected, Unresolved) across one or more report files or directories without
modifying any files.

Exit codes: 0 when done or nothing to do, 1 when --check found pending
changes, 2 when a supplied path is missing or unreadable.
"""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

LOG_NAME = "architecture_triage_log.md"
# The brief template in skills/sdd-egm-architect/SKILL.md carries the same
# heading and line. Keep them identical, and free of slash-command names, so
# that every harness build of the plugin writes the same text.
SECTION_HEADING = "## 4. Review Decisions"
POINTER = (
    "Triage decisions from the architecture review are recorded in "
    f"[`{LOG_NAME}`]({LOG_NAME})."
)
TABLE_HEADER = (
    "| Finding ID | Severity | Summary Hazard | Reporting Lens | Disposition |"
    " Resolution / Invariant |"
)
TABLE_SEPARATOR = "| :--- | :--- | :--- | :--- | :--- | :--- |"
_LOG_INTRO = (
    "Decisions made during the architecture review of "
    "[`architecture_brief.md`](architecture_brief.md), one row per finding. "
    "Later reviews treat every row as settled. Rows are only ever added: a "
    "later decision that overturns an earlier one gets its own row."
)
_LOG_LINK = f"]({LOG_NAME})"
REVIEW_REPORT_NAME = "goldfish_review_report.md"
REVIEW_LOG_NAME = "review_triage_log.md"
_REVIEW_TITLE_RE = re.compile(r"^#\s+Goldfish Review Swarm Report\s*:?\s*(.*)$")
_UNDECIDED_CELLS = frozenset({"", "-", "—", "none", "n/a", "pending", "open"})

_SECTION_4_RE = re.compile(r"^##\s+4(?:\.|\s)")
_NUMBERED_SECTION_RE = re.compile(r"^##\s+[0-9]+(?:\.|\s)")
_DECISION_HEADING_RE = re.compile(r"decision|triage", re.IGNORECASE)
_SEPARATOR_ROW_RE = re.compile(r"^\|\s*:?-{3,}")
_BRIEF_TITLE_RE = re.compile(r"^#\s+Architecture Brief\s*:?\s*(.*)$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_LENS_SPLIT_RE = re.compile(r"\s*(?:/|,|\+|&|\band\b)\s*", re.IGNORECASE)

REPORT_FILENAMES = frozenset({
    LOG_NAME,
    "goldfish_architect_report.md",
    "goldfish_brainstorm_report.md",
    "goldfish_review_report.md",
    "code_critic_report.md",
    "test_audit_report.md",
})

# States of Section 4 reported by `split_brief`.
SECTION_MISSING = "missing"
SECTION_OTHER = "other"
SECTION_DECISIONS = "decisions"


class BriefSplit(NamedTuple):
  """Result of `split_brief`.

  Attributes:
    text: The brief with the link to the log in Section 4 and the movable
      decision rows removed. Equals the input unless `section` is
      `SECTION_DECISIONS`.
    rows: The decision rows removed from Section 4, in order.
    section: `SECTION_MISSING` when the brief has no Section 4,
      `SECTION_OTHER` when its heading does not name decisions or triage,
      else `SECTION_DECISIONS`.
    tables_left: How many Section 4 tables stay in the brief because their
      rows cannot be moved without loss.
  """

  text: str
  rows: List[str]
  section: str
  tables_left: int


def _is_table_line(line: str) -> bool:
  return line.lstrip().startswith("|")


def _is_separator_row(line: str) -> bool:
  return bool(_SEPARATOR_ROW_RE.match(line.strip()))


def _cells(row: str) -> List[str]:
  """Returns the cells of a one-line table row, respecting escaped pipes."""
  text = row.strip()
  parts: List[str] = []
  buf: List[str] = []
  escaped = False
  for ch in text:
    if escaped:
      buf.append(ch)
      escaped = False
    elif ch == "\\":
      buf.append(ch)
      escaped = True
    elif ch == "|":
      parts.append("".join(buf))
      buf = []
    else:
      buf.append(ch)
  parts.append("".join(buf))
  if text.startswith("|") and parts and not parts[0].strip():
    parts = parts[1:]
  if text.endswith("|") and parts and not parts[-1].strip():
    parts = parts[:-1]
  return [cell.strip() for cell in parts]


def _normalize_id(cell: str) -> str:
  """Normalizes a Finding ID cell by stripping surrounding whitespace/backticks."""
  return cell.strip().strip("`").strip()


def _is_data_row(line: str) -> bool:
  """Returns True for a table row that is neither header nor separator."""
  if not _is_table_line(line) or _is_separator_row(line):
    return False
  cells = _cells(line)
  if not cells:
    return False
  return _normalize_id(cells[0]) != _normalize_id(_cells(TABLE_HEADER)[0])


def _movable_rows(block: List[str]) -> Optional[List[str]]:
  """Returns the decision rows of a Section 4 table, or None if it must stay.

  Args:
    block: The lines of one table, including rows continued on lines that
      start with ':'.

  Returns:
    The data rows when every row is one line with as many cells as the log's
    table, else None. The header (the row above the separator) is not a data
    row.
  """
  width = len(_cells(TABLE_HEADER))
  if any(
      not _is_table_line(line) or len(_cells(line)) != width for line in block
  ):
    return None
  rows = []
  for index, line in enumerate(block):
    if _is_separator_row(line):
      continue
    if index + 1 < len(block) and _is_separator_row(block[index + 1]):
      continue
    rows.append(line.strip())
  return rows


def new_log_text(brief_text: str) -> str:
  """Returns the text of an empty triage log for the given brief."""
  title = "# Architecture Triage Log"
  for line in brief_text.splitlines():
    match = _BRIEF_TITLE_RE.match(line)
    if match:
      if match.group(1).strip():
        title = f"{title}: {match.group(1).strip()}"
      break
  return f"{title}\n\n{_LOG_INTRO}\n\n{TABLE_HEADER}\n{TABLE_SEPARATOR}\n"


def split_brief(brief_text: str) -> BriefSplit:
  """Points Section 4 of the brief to the log and takes its rows out.

  Args:
    brief_text: Full text of architecture_brief.md.

  Returns:
    A `BriefSplit`. In its `text`, Section 4 is headed `SECTION_HEADING` and
    starts with the `POINTER` line; whatever could not be moved follows it
    unchanged.
  """
  lines = brief_text.split("\n")
  start = next(
      (i for i, line in enumerate(lines) if _SECTION_4_RE.match(line)), None
  )
  if start is None:
    return BriefSplit(brief_text, [], SECTION_MISSING, 0)
  if not _DECISION_HEADING_RE.search(lines[start]):
    return BriefSplit(brief_text, [], SECTION_OTHER, 0)
  end = next(
      (
          i
          for i in range(start + 1, len(lines))
          if _NUMBERED_SECTION_RE.match(lines[i])
      ),
      len(lines),
  )
  body = lines[start + 1 : end]
  rows = []
  kept = []
  tables_left = 0
  index = 0
  while index < len(body):
    line = body[index]
    if not _is_table_line(line):
      # A line that links to the log is an earlier pointer, whatever its
      # wording.
      if _LOG_LINK not in line:
        kept.append(line)
      index += 1
      continue
    # A table: its rows, plus the ':' lines that continue a wrapped row.
    stop = index
    while stop < len(body) and body[stop].lstrip()[:1] in ("|", ":"):
      stop += 1
    block = body[index:stop]
    movable = _movable_rows(block)
    if movable is None:
      kept.extend(block)
      tables_left += 1
    else:
      rows.extend(movable)
    index = stop
  # Drop blank lines left at the top by the removed table.
  while kept and not kept[0].strip():
    kept.pop(0)
  new_body = ["", POINTER, ""] + kept
  new_lines = lines[:start] + [SECTION_HEADING] + new_body + lines[end:]
  return BriefSplit("\n".join(new_lines), rows, SECTION_DECISIONS, tables_left)


def merge_rows(log_text: str, rows: List[str]) -> Tuple[str, int]:
  """Appends the rows that the log does not have yet.

  Args:
    log_text: Current text of the triage log.
    rows: Decision rows to add, in order.

  Returns:
    (new_text, added): the log with the missing rows appended to its table
    (a table is added at the end if the log has none), and how many rows
    were added. Rows are matched by their Finding ID cell.
  """
  lines = log_text.split("\n")
  existing = {
      _normalize_id(_cells(line)[0]) for line in lines if _is_data_row(line)
  }
  missing = [
      row for row in rows if _normalize_id(_cells(row)[0]) not in existing
  ]
  if not missing:
    return log_text, 0
  table_lines = [i for i, line in enumerate(lines) if _is_table_line(line)]
  if table_lines:
    last = table_lines[-1]
    lines[last + 1 : last + 1] = missing
  else:
    while lines and not lines[-1].strip():
      lines.pop()
    lines += ["", TABLE_HEADER, TABLE_SEPARATOR] + missing + [""]
  return "\n".join(lines), len(missing)


def sync(brief_path: Path, check: bool = False) -> Tuple[int, List[str]]:
  """Brings the brief and its triage log into the current layout.

  Args:
    brief_path: Path to architecture_brief.md.
    check: When True, write nothing and only report.

  Returns:
    (exit_code, messages): exit code as described in the module docstring and
    one message per change made (or pending, with `check`) and per part of
    Section 4 that was left as it is.

  Side Effects:
    Unless `check` is set, may create or update the triage log next to the
    brief and rewrite Section 4 of the brief.
  """
  try:
    brief_text = brief_path.read_text(encoding="utf-8")
  except (OSError, UnicodeDecodeError) as error:
    return 2, [f"Cannot read {brief_path}: {error}"]

  log_path = brief_path.parent / LOG_NAME
  messages = []
  split = split_brief(brief_text)

  if log_path.exists():
    try:
      log_text = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
      return 2, [f"Cannot read {log_path}: {error}"]
    log_created = False
  else:
    log_text = new_log_text(brief_text)
    log_created = True
    messages.append(f"Create {LOG_NAME}.")

  new_log, added = merge_rows(log_text, split.rows)
  if split.rows:
    messages.append(
        f"Move {len(split.rows)} decision row(s) from Section 4 of"
        f" {brief_path.name} into {LOG_NAME} ({added} new,"
        f" {len(split.rows) - added} already there)."
    )
  if split.text != brief_text:
    messages.append(f"Point Section 4 of {brief_path.name} to {LOG_NAME}.")

  changed = log_created or new_log != log_text or split.text != brief_text
  if changed and split.section == SECTION_MISSING:
    messages.append(
        f"{brief_path.name} has no Section 4; left unchanged. Add a"
        f" '{SECTION_HEADING}' section that links to {LOG_NAME}."
    )
  elif changed and split.section == SECTION_OTHER:
    messages.append(
        f"Section 4 of {brief_path.name} is not a decision log; left"
        f" unchanged. Link to {LOG_NAME} from the brief by hand."
    )
  if changed and split.tables_left:
    messages.append(
        f"Left {split.tables_left} table(s) in Section 4 of"
        f" {brief_path.name}: rows that span several lines, or that do not"
        " have the six columns of the log, cannot be moved without loss."
        f" Move them into {LOG_NAME} by hand if you want them there."
    )

  if check:
    return (1 if changed else 0), messages
  # Write the log first: if the second write fails, no decision row is lost.
  if log_created or new_log != log_text:
    log_path.write_text(new_log, encoding="utf-8")
  if split.text != brief_text:
    brief_path.write_text(split.text, encoding="utf-8")
  return 0, messages


def review_log_path(report_path: Path) -> Path:
  """Returns where the review triage log of a review report lives."""
  name = report_path.name
  if name.endswith(REVIEW_REPORT_NAME):
    return report_path.with_name(
        name[: -len(REVIEW_REPORT_NAME)] + REVIEW_LOG_NAME
    )
  return report_path.with_name(f"{report_path.stem}_triage_log.md")


def _column(headers: List[str], *needles: str) -> Optional[int]:
  """Returns the index of the first header that contains one of the needles."""
  for index, header in enumerate(headers):
    if any(needle in header for needle in needles):
      return index
  return None


def _cell(row_cells: List[str], index: Optional[int]) -> str:
  """Returns stripped cell text for `index`, or empty string when missing."""
  return (
      row_cells[index] if index is not None and index < len(row_cells) else ""
  )


def review_rows(report_text: str) -> List[str]:
  """Returns one triage-log row per decided finding of a review report.

  Args:
    report_text: Full text of goldfish_review_report.md.

  Returns:
    Rows in the six-column shape of `TABLE_HEADER`, in report order, for
    every table row outside code fences whose Disposition cell is filled. A
    finding ID that appears again later is kept once, with its first row.
    When a decided row has no resolution text, the proposal it decided on
    stands in, so that the row still says what the decision was about.
  """
  rows: List[str] = []
  seen = set()
  lines = report_text.splitlines()
  fence_char: Optional[str] = None
  fence_len = 0
  idx = 0
  while idx < len(lines):
    line = lines[idx]
    fence_match = _FENCE_RE.match(line)
    if fence_match:
      marker = fence_match.group(1)
      if fence_char is None:
        fence_char = marker[0]
        fence_len = len(marker)
      elif marker[0] == fence_char and len(marker) >= fence_len:
        fence_char = None
        fence_len = 0
      idx += 1
      continue
    if fence_char is not None or not _is_table_line(line):
      idx += 1
      continue
    stop = idx
    while stop < len(lines) and _is_table_line(lines[stop]):
      stop += 1
    block = lines[idx:stop]
    idx = stop
    sep_pos = next(
        (i for i, row in enumerate(block) if _is_separator_row(row)), None
    )
    if sep_pos is None or sep_pos == 0:
      continue
    headers = [cell.strip().lower() for cell in _cells(block[sep_pos - 1])]
    disposition = _column(headers, "disposition")
    if disposition is None or not headers or "id" not in headers[0]:
      continue
    severity = _column(headers, "severity")
    lens = _column(headers, "lens")
    hazard = _column(headers, "hazard", "summary")
    proposal = _column(headers, "safeguard", "proposal")
    resolution = _column(headers, "resolution")
    for row in block[sep_pos + 1 :]:
      if _is_separator_row(row):
        continue
      cells = _cells(row)
      finding_id = _normalize_id(_cell(cells, 0))
      decided = re.sub(r"[*_`]", "", _cell(cells, disposition)).strip().lower()
      if not finding_id or decided in _UNDECIDED_CELLS or finding_id in seen:
        continue
      seen.add(finding_id)
      outcome = _cell(cells, resolution)
      if not outcome and _cell(cells, proposal):
        outcome = f"Proposal: {_cell(cells, proposal)}"
      rows.append(
          f"| {finding_id} | {_cell(cells, severity)} |"
          f" {_cell(cells, hazard)} | {_cell(cells, lens)} |"
          f" {_cell(cells, disposition)} | {outcome} |"
      )
  return rows


def review_log_text(
    report_path: Path, report_text: str, rows: List[str]
) -> str:
  """Returns the full text of the review triage log for a report."""
  title = "# Review Triage Log"
  for line in report_text.splitlines():
    match = _REVIEW_TITLE_RE.match(line)
    if match:
      if match.group(1).strip():
        title = f"{title}: {match.group(1).strip()}"
      break
  intro = (
      "Decisions made in earlier rounds of the design review, one row per"
      f" finding, copied from [`{report_path.name}`]({report_path.name})."
      " Later review rounds treat every row as settled. This file is"
      " rewritten from the report before each new round: record decisions in"
      " the report, not here."
  )
  body = "".join(f"{row}\n" for row in rows)
  return f"{title}\n\n{intro}\n\n{TABLE_HEADER}\n{TABLE_SEPARATOR}\n{body}"


def sync_review_log(
    report_path: Path, check: bool = False
) -> Tuple[int, List[str]]:
  """Rewrites the review triage log from a design review report.

  Args:
    report_path: Path to goldfish_review_report.md.
    check: When True, write nothing and only report.

  Returns:
    (exit_code, messages): 0 when the log is written or already current, 1
    when `check` found that it would change, 2 when a file cannot be read.

  Side Effects:
    Unless `check` is set, creates or rewrites the log next to the report.
    Writes nothing while no finding has a decision and no log exists.
  """
  try:
    report_text = report_path.read_text(encoding="utf-8")
  except (OSError, UnicodeDecodeError) as error:
    return 2, [f"Cannot read {report_path}: {error}"]
  log_path = review_log_path(report_path)
  rows = review_rows(report_text)
  current: Optional[str] = None
  if log_path.exists():
    try:
      current = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
      return 2, [f"Cannot read {log_path}: {error}"]
  if not rows and current is None:
    return 0, [
        f"No finding in {report_path.name} has a decision yet;"
        f" {log_path.name} not written."
    ]
  new_text = review_log_text(report_path, report_text, rows)
  if new_text == current:
    return 0, [f"{log_path.name} is up to date ({len(rows)} decision(s))."]
  verb = "Create" if current is None else "Update"
  message = f"{verb} {log_path.name} with {len(rows)} decision(s)."
  if check:
    return 1, [message]
  log_path.write_text(new_text, encoding="utf-8")
  return 0, [message]


def _classify_disposition(raw: str) -> str:
  """Classifies a raw Disposition cell into accepted/deferred/rejected/unresolved."""
  cleaned = re.sub(r"[*_`]", "", raw).strip().upper()
  if not cleaned or cleaned in ("-", "—", "NONE", "N/A", "PENDING", "OPEN"):
    return "unresolved"
  if any(tok in cleaned for tok in ("ACCEPTED", "FIXED", "APPLIED")):
    return "accepted"
  if "DEFERRED" in cleaned:
    return "deferred"
  if any(
      tok in cleaned for tok in ("REJECTED", "DECLINED", "WONTFIX", "WON'T FIX")
  ):
    return "rejected"
  return "unresolved"


def _split_lenses(raw: str) -> List[str]:
  """Splits a Reporting Lens / Contributing Lenses cell into individual lens names."""
  lenses: List[str] = []
  for part in _LENS_SPLIT_RE.split(raw):
    token = part.strip().strip("`*_").strip()
    if token and token.lower() not in ("-", "—", "none", "n/a"):
      lenses.append(token)
  return lenses


def _collect_report_files(
    paths: Sequence[Path],
) -> Tuple[List[Path], Optional[str]]:
  """Expands supplied files and directories into an ordered, deduplicated list of report paths."""
  collected: List[Path] = []
  seen = set()
  for path in paths:
    if not path.exists():
      return [], f"Path not found: {path}"
    if path.is_file():
      resolved = path.resolve()
      if resolved not in seen:
        seen.add(resolved)
        collected.append(path)
    elif path.is_dir():
      for candidate in sorted(path.rglob("*.md")):
        if candidate.name in REPORT_FILENAMES and candidate.is_file():
          resolved = candidate.resolve()
          if resolved not in seen:
            seen.add(resolved)
            collected.append(candidate)
    else:
      return [], f"Unsupported path type: {path}"
  return collected, None


def _parse_report_tables(text: str, counts: Dict[str, Dict[str, int]]) -> int:
  """Parses markdown tables in `text` outside fences and accumulates per-lens stats."""
  findings_seen = 0
  lines = text.splitlines()
  fence_char: Optional[str] = None
  fence_len = 0
  idx = 0
  while idx < len(lines):
    line = lines[idx]
    fence_match = _FENCE_RE.match(line)
    if fence_match:
      marker = fence_match.group(1)
      if fence_char is None:
        fence_char = marker[0]
        fence_len = len(marker)
      elif marker[0] == fence_char and len(marker) >= fence_len:
        fence_char = None
        fence_len = 0
      idx += 1
      continue
    if fence_char is not None or not _is_table_line(line):
      idx += 1
      continue

    stop = idx
    while stop < len(lines) and _is_table_line(lines[stop]):
      stop += 1
    block = lines[idx:stop]
    idx = stop

    sep_pos = next(
        (i for i, row in enumerate(block) if _is_separator_row(row)), None
    )
    if sep_pos is None or sep_pos == 0:
      continue
    headers = [cell.strip().lower() for cell in _cells(block[sep_pos - 1])]
    lens_idx = next(
        (
            i
            for i, col in enumerate(headers)
            if "lens" in col or "auditor" in col
        ),
        None,
    )
    if lens_idx is None:
      continue
    disp_idx = next(
        (
            i
            for i, col in enumerate(headers)
            if col == "disposition" or "disposition" in col or col == "status"
        ),
        None,
    )

    for row in block[sep_pos + 1 :]:
      if _is_separator_row(row):
        continue
      cells = _cells(row)
      if len(cells) <= lens_idx:
        continue
      lenses = _split_lenses(cells[lens_idx])
      if not lenses:
        continue
      findings_seen += 1
      bucket = (
          _classify_disposition(cells[disp_idx])
          if disp_idx is not None and len(cells) > disp_idx
          else "unresolved"
      )
      for lens in lenses:
        entry = counts.setdefault(
            lens,
            {
                "total": 0,
                "accepted": 0,
                "deferred": 0,
                "rejected": 0,
                "unresolved": 0,
            },
        )
        entry["total"] += 1
        entry[bucket] += 1
  return findings_seen


def compute_stats(
    paths: Sequence[Path],
) -> Tuple[int, Dict[str, object], Optional[str]]:
  """Computes per-lens finding disposition counts across `paths`."""
  report_files, err = _collect_report_files(paths)
  if err is not None:
    return 2, {}, err

  counts: Dict[str, Dict[str, int]] = {}
  total_findings = 0
  scanned: List[str] = []
  for report_path in report_files:
    try:
      text = report_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
      return 2, {}, f"Cannot read {report_path}: {error}"
    scanned.append(str(report_path))
    total_findings += _parse_report_tables(text, counts)

  lenses_payload: Dict[str, Dict[str, object]] = {}
  for lens, entry in sorted(
      counts.items(), key=lambda item: (-item[1]["total"], item[0])
  ):
    decided_strict = entry["accepted"] + entry["rejected"]
    accept_rate = (
        round(entry["accepted"] / decided_strict, 4)
        if decided_strict > 0
        else None
    )
    lenses_payload[lens] = {
        **entry,
        "accept_rate": accept_rate,
    }

  payload: Dict[str, object] = {
      "files_scanned": scanned,
      "total_findings": total_findings,
      "lenses": lenses_payload,
  }
  return 0, payload, None


def format_stats_text(payload: Dict[str, object]) -> str:
  """Formats `compute_stats` output as a human-readable summary table."""
  files_scanned = payload.get("files_scanned", [])
  total_findings = payload.get("total_findings", 0)
  lenses = payload.get("lenses", {})
  if not lenses:
    return (
        f"Scanned {len(files_scanned)} report file(s): "
        f"{total_findings} finding(s), no lens rows found."
    )

  lines = [
      (
          f"Scanned {len(files_scanned)} report file(s): {total_findings}"
          " finding(s)"
      ),
      "",
      (
          "| Lens | Total | Accepted | Deferred | Rejected | Unresolved |"
          " Precision |"
      ),
      "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
  ]
  for lens, stats in lenses.items():
    rate = stats["accept_rate"]
    rate_str = f"{rate * 100:.1f}%" if rate is not None else "-"
    lines.append(
        f"| `{lens}` | {stats['total']} | {stats['accepted']} | "
        f"{stats['deferred']} | {stats['rejected']} | {stats['unresolved']} | "
        f"{rate_str} |"
    )
  return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
  """Parses the command line and runs `sync`, `sync_review_log`, or `--stats`."""
  parser = argparse.ArgumentParser(
      description=(
          "Creates the architecture triage log next to the brief, moves "
          "decision rows out of an older brief's Section 4, writes the "
          "review triage log from a design review report, or aggregates "
          "per-lens precision stats across review reports."
      )
  )
  mode = parser.add_mutually_exclusive_group(required=True)
  mode.add_argument("--brief", help="Path to architecture_brief.md.")
  mode.add_argument(
      "--review-report",
      help=(
          "Path to goldfish_review_report.md; writes review_triage_log.md"
          " next to it."
      ),
  )
  mode.add_argument(
      "--stats",
      nargs="+",
      help=(
          "One or more report files or directories to aggregate per-lens stats."
      ),
  )
  parser.add_argument(
      "--check",
      action="store_true",
      help=(
          "Write nothing; exit 1 if anything would change (use with --brief"
          " or --review-report)."
      ),
  )
  parser.add_argument(
      "--json",
      action="store_true",
      help="Emit JSON output (use with --stats).",
  )
  args = parser.parse_args(argv)
  if args.stats is not None:
    if args.check:
      parser.error("--check can only be used with --brief or --review-report.")
    exit_code, payload, err = compute_stats([Path(p) for p in args.stats])
    if exit_code != 0:
      print(err, file=sys.stderr)
      return exit_code
    if args.json:
      print(json.dumps(payload, indent=2))
    else:
      print(format_stats_text(payload))
    return 0

  if args.json:
    parser.error("--json can only be used with --stats.")
  if args.review_report is not None:
    exit_code, messages = sync_review_log(
        Path(args.review_report), check=args.check
    )
    for message in messages:
      print(message, file=sys.stderr if exit_code == 2 else sys.stdout)
    return exit_code
  exit_code, messages = sync(Path(args.brief), check=args.check)
  for message in messages:
    print(message)
  if exit_code == 0 and not messages:
    print(f"{LOG_NAME} and Section 4 of the brief are up to date.")
  return exit_code


if __name__ == "__main__":
  sys.exit(main())
