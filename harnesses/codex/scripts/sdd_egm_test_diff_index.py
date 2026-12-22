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

"""Deterministic, pure-stdlib cross-reference index for test re-audits.

Maps each modified test file (and its exact diff hunks) to:
  1. Changed/added test methods/blocks and helpers (with exact line ranges).
  2. Its local setup/fixture/helper chain (imports, setUp/tearDown/TestMain/
     beforeEach/afterEach, and local or shared test-helper symbols called by
     the changed methods, with line ranges).
  3. The exact production files and top-level/class symbols referenced by the
     changed test file (Python imports, Go same-package & imported-package
     symbols including exported var/const sentinels, TypeScript/JavaScript
     relative/extensionless/ESM-.js/index/alias imports, and literal basename
     mentions for other files such as SQL).
  4. Unreferenced production files (safe to skip unless a referenced production
     function delegates into them).

Also supports emitting the deterministic per-file read-mode and context-fit
shard plan via the shared helpers in `sdd_egm_diff_index.py`.
"""

import argparse
import ast
from collections import defaultdict
from collections.abc import Mapping
import importlib.util
from pathlib import Path
import posixpath
import re
import sys


def _load_diff_index():
  """Loads the sibling `sdd_egm_diff_index` module across import styles."""
  try:
    from scripts import sdd_egm_diff_index as mod  # pylint: disable=g-import-not-at-top

    return mod
  except ImportError:
    pass
  try:
    import sdd_egm_diff_index as mod  # pylint: disable=g-import-not-at-top

    return mod
  except ImportError:
    sibling = Path(__file__).resolve().parent / "sdd_egm_diff_index.py"
    mod_name = f"{__name__}_sdd_egm_diff_index"
    spec = importlib.util.spec_from_file_location(mod_name, sibling)
    if spec is None or spec.loader is None:
      raise ImportError(f"Cannot load {sibling}") from None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


di = _load_diff_index()

_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_SETUP_NAMES = frozenset({
    "setUp",
    "tearDown",
    "setUpClass",
    "tearDownClass",
    "setUpModule",
    "tearDownModule",
    "asyncSetUp",
    "asyncTearDown",
    "beforeEach",
    "afterEach",
    "beforeAll",
    "afterAll",
    "TestMain",
})
_TS_JS_EXTS = frozenset({
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
})
_TS_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|\bimport\s+)"""
    r"""['"]([^'"\r\n]+)['"]"""
)
_TS_TEST_BLOCK_RE = re.compile(
    r"""^\s*(?:it|test)(?:\.(?:only|skip|each|concurrent))?\s*\(\s*['"`]([^'"`\r\n]+)['"`]"""
)
_TS_HOOK_RE = re.compile(
    r"""^\s*(beforeEach|afterEach|beforeAll|afterAll)\s*\("""
)
_GO_SINGLE_IMPORT_RE = re.compile(
    r'^\s*import\s+(?:[A-Za-z_.]\w*\s+)?"([^"]+)"', re.M
)
_GO_BLOCK_IMPORT_RE = re.compile(r"(?ms)^\s*import\s*\((.*?)\)")
_GO_QUOTED_RE = re.compile(r'"([^"]+)"')
_GO_SINGLE_DECL_RE = re.compile(r"^(?:var|const)\s+([A-Za-z_]\w*)\b")
_GO_BLOCK_START_RE = re.compile(r"^(?:var|const)\s*\(")
_GO_BLOCK_ITEM_RE = re.compile(r"^\s+([A-Za-z_]\w*)\b")
_GO_TEST_PREFIXES = ("Test", "Benchmark", "Fuzz", "Example")


def _normalize_rel(raw: str) -> str:
  cleaned = raw.strip().replace("\\", "/")
  while cleaned.startswith("./"):
    cleaned = cleaned[2:]
  return posixpath.normpath(cleaned) if cleaned else ""


def _go_top_level_vars(
    rel: str, src: str, existing: set[str]
) -> list[tuple[str, str, str, str, int, int]]:
  """Extracts top-level Go var/const names (e.g. sentinel Err* values)."""
  out: list[tuple[str, str, str, str, int, int]] = []
  in_block = False
  brace_depth = 0
  for idx, raw in enumerate(src.splitlines(), start=1):
    code = raw.split("//", 1)[0]
    if not in_block:
      if _GO_BLOCK_START_RE.match(code):
        if ")" not in code:
          in_block = True
          brace_depth = code.count("{") - code.count("}")
        continue
      match = _GO_SINGLE_DECL_RE.match(code)
      if match and match.group(1) not in existing and match.group(1) != "_":
        name = match.group(1)
        out.append((rel, name, name, "var", idx, idx))
        existing.add(name)
    else:
      if brace_depth == 0 and code.strip().startswith(")"):
        in_block = False
        continue
      if brace_depth == 0:
        match = _GO_BLOCK_ITEM_RE.match(code)
        if match and match.group(1) not in existing and match.group(1) != "_":
          name = match.group(1)
          out.append((rel, name, name, "var", idx, idx))
          existing.add(name)
      brace_depth += code.count("{") - code.count("}")
  return out


def _is_test_func_name(name: str, rel: str) -> bool:
  if name.startswith("test_"):
    return True
  if (
      rel.endswith(".go")
      and name != "TestMain"
      and name.startswith(_GO_TEST_PREFIXES)
  ):
    return True
  return False


def _py_imports(src: str) -> set[str]:
  """Returns imported module tail names and full dotted names."""
  out: set[str] = set()
  try:
    tree = ast.parse(src)
  except SyntaxError:
    return out
  for node in ast.walk(tree):
    if isinstance(node, ast.Import):
      for alias in node.names:
        out.add(alias.name.split(".")[-1])
        out.add(alias.name)
    elif isinstance(node, ast.ImportFrom):
      if node.module:
        out.add(node.module.split(".")[-1])
        out.add(node.module)
      for alias in node.names:
        out.add(alias.name)
  return out


def _go_import_paths(src: str) -> set[str]:
  """Returns quoted Go import paths from single and grouped import blocks."""
  out = set(_GO_SINGLE_IMPORT_RE.findall(src))
  for block in _GO_BLOCK_IMPORT_RE.findall(src):
    for line in block.splitlines():
      code = line.split("//", 1)[0]
      out.update(_GO_QUOTED_RE.findall(code))
  return out


def _strip_ts_ext(path_str: str) -> str:
  for ext in sorted(_TS_JS_EXTS, key=len, reverse=True):
    if path_str.endswith(ext):
      return path_str[: -len(ext)]
  return path_str


def _ts_resolved_imports(
    trel: str, src: str, prod_files: Mapping[str, str]
) -> set[str]:
  """Resolves TS/JS relative, extensionless, ESM-.js, index, and alias imports."""
  tdir = posixpath.dirname(trel)
  by_noext: dict[str, list[str]] = defaultdict(list)
  for prel in prod_files:
    if Path(prel).suffix in _TS_JS_EXTS:
      by_noext[_strip_ts_ext(prel)].append(prel)

  matched: set[str] = set()
  for spec in _TS_IMPORT_RE.findall(src):
    if spec.startswith("."):
      raw = posixpath.normpath(posixpath.join(tdir, spec))
      base = _strip_ts_ext(raw)
      matched.update(by_noext.get(base, ()))
      matched.update(by_noext.get(f"{base}/index", ()))
    else:
      # Handle path-alias imports like "@/auth/session" or "src/auth/session".
      cleaned = _strip_ts_ext(spec.lstrip("@/"))
      if "/" not in cleaned:
        continue
      for key, rels in by_noext.items():
        if (
            key == cleaned
            or key.endswith("/" + cleaned)
            or key.endswith("/" + cleaned + "/index")
        ):
          matched.update(rels)
  return matched


def ts_test_and_hook_blocks(
    tsrc: str,
) -> tuple[list[tuple[str, int, int]], list[tuple[str, int, int]]]:
  """Extracts approximate line ranges for TS/JS it()/test() and hook blocks."""
  raw_lines = tsrc.splitlines()
  stripped = di.strip_for_lang(tsrc, "ts_js").splitlines()
  tests: list[tuple[str, int, int]] = []
  hooks: list[tuple[str, int, int]] = []
  for idx, line in enumerate(raw_lines):
    mt = _TS_TEST_BLOCK_RE.match(line)
    if mt:
      end = di.find_brace_end(stripped, idx, lookahead=4)
      tests.append((f'test("{mt.group(1)[:48]}")', idx + 1, end))
      continue
    mh = _TS_HOOK_RE.match(line)
    if mh:
      end = di.find_brace_end(stripped, idx, lookahead=4)
      hooks.append((mh.group(1), idx + 1, end))
  return tests, hooks


def collect_extra_test_ranges(
    test_files: Mapping[str, str],
) -> dict[str, list[tuple[int, int]]]:
  """Returns TS/JS ``it()``/``test()``/hook line ranges for read-plan sizing."""
  out: dict[str, list[tuple[int, int]]] = {}
  for rel, src in test_files.items():
    if Path(rel).suffix in _TS_JS_EXTS:
      tblocks, hooks = ts_test_and_hook_blocks(src)
      ranges = [(s, e) for _, s, e in tblocks] + [(s, e) for _, s, e in hooks]
      if ranges:
        out[rel] = ranges
  return out


def _is_shared_helper_file(rel: str) -> bool:
  name = Path(rel).name
  if name == "__init__.py":
    return False
  return (
      not name.startswith("test_")
      and "_test." not in name
      and ".test." not in name
      and ".spec." not in name
      and "_spec." not in name
  )


def build_test_diff_index(
    all_test_files: Mapping[str, str],
    test_diffs: Mapping[str, str],
    prod_files: Mapping[str, str],
    read_plan: di.ReadPlan | None = None,
) -> tuple[str, list[str]]:
  """Builds a deterministic Markdown cross-reference index for test re-audits.

  Args:
    all_test_files: Mapping of repo-relative test and shared-helper file paths
      to UTF-8 source text.
    test_diffs: Mapping of modified test file path to unified diff text.
    prod_files: Mapping of repo-relative production file path to UTF-8 text.
    read_plan: Optional deterministic read-mode and shard plan to embed.

  Returns:
    Tuple of ``(markdown_index, sorted_referenced_prod_rels)``.
  """
  all_paths = list(all_test_files) + list(prod_files) + list(test_diffs)
  if read_plan is not None:
    all_paths.extend(d.path for d in read_plan.decisions)
  short = di.make_shortener(all_paths)

  p_defs, _, _, _, p_tiers = di.parse_all_defs(prod_files)
  p_defs_by_file = defaultdict(list)
  for d in p_defs:
    p_defs_by_file[d[0]].append(d)
  for prel, psrc in prod_files.items():
    if prel.endswith(".go"):
      existing = {d[2] for d in p_defs_by_file[prel]}
      p_defs_by_file[prel].extend(_go_top_level_vars(prel, psrc, existing))

  t_defs, _, _, _, _ = di.parse_all_defs(all_test_files)
  t_defs_by_file = defaultdict(list)
  for d in t_defs:
    t_defs_by_file[d[0]].append(d)

  helper_defs_by_name = defaultdict(list)
  for rel in all_test_files:
    if _is_shared_helper_file(rel):
      for d in t_defs_by_file[rel]:
        helper_defs_by_name[d[2]].append(d)

  # Go shared test helpers live in sibling *_test.go files in the same package.
  go_pkg_helper_defs: dict[str, dict[str, list]] = defaultdict(
      lambda: defaultdict(list)
  )
  for rel in all_test_files:
    if rel.endswith("_test.go"):
      pkg_dir = posixpath.dirname(rel)
      for d in t_defs_by_file[rel]:
        if (
            d[3] != "class"
            and not _is_test_func_name(d[2], rel)
            and d[2] != "TestMain"
        ):
          go_pkg_helper_defs[pkg_dir][d[2]].append(d)

  prefix_map: dict[str, set[str]] = defaultdict(set)
  for rel in sorted(set(all_paths)):
    sh = short(rel)
    if sh != rel and rel.endswith(sh):
      sd, fd = str(Path(sh).parent), str(Path(rel).parent)
      if sd != "." and fd != sd:
        prefix_map[sd].add(fd)

  lines = [
      "# Deterministic Test Re-Audit Cross-Reference Index (auto-generated)",
      (
          "Note: Read-only navigation aid computed from the modified test"
          " files, their exact unified diffs, shared test helpers, and staged"
          " production files. Read changed test files' diffs, enclosing test"
          " methods/blocks, and FULL setup/fixture/helper chains using"
          " contiguous line ranges (avoid tiny snippet reads)."
          " Rigor/fidelity auditors: start with the referenced production"
          " files and symbol ranges below and expand into callees only when"
          " needed. Maintainability-only auditors: ignore the production-file"
          " sections below and inspect only test files and their test-helper"
          " chains."
      ),
      "",
  ]
  if prefix_map:
    pm = "; ".join(
        f"`{sd}/` = {', '.join(f'`{fd}/`' for fd in sorted(fds))}"
        for sd, fds in sorted(prefix_map.items())
    )
    lines.append(f"- Short-path directory map: {pm}")
    lines.append("")

  if read_plan is not None:
    lines.append(di.format_read_plan_markdown(read_plan, short))
    lines.append("")

  all_ref_prod: set[str] = set()

  for trel in sorted(test_diffs):
    tsrc = all_test_files.get(trel, "")
    tlines = tsrc.splitlines()
    tsuf = Path(trel).suffix
    tdir = posixpath.dirname(trel)
    diff = test_diffs[trel]
    hunks = di.hunk_ranges(diff)
    defs = t_defs_by_file.get(trel, [])

    changed_defs = [
        d
        for d in defs
        if d[3] != "class"
        and any(hs <= d[5] and he >= d[4] for hs, he in hunks)
    ]
    ts_changed_blocks: list[tuple[str, int, int]] = []
    ts_hooks: list[tuple[str, int, int]] = []
    if tsuf in _TS_JS_EXTS:
      tblocks, ts_hooks = ts_test_and_hook_blocks(tsrc)
      ts_changed_blocks = [
          b
          for b in tblocks
          if any(hs <= b[2] and he >= b[1] for hs, he in hunks)
      ]

    changed_chunks = [
        ln[1:]
        for ln in diff.splitlines()
        if ln.startswith("+") and not ln.startswith("+++ ")
    ]
    for d in changed_defs:
      changed_chunks.extend(tlines[d[4] - 1 : d[5]])
    for _, bs, be in ts_changed_blocks:
      changed_chunks.extend(tlines[bs - 1 : be])
    changed_text = "\n".join(changed_chunks)
    changed_idents = set(_IDENT_RE.findall(changed_text))
    full_idents = set(_IDENT_RE.findall(tsrc))

    # Local setup/fixture/helper chain (1-hop + 2-hop transitive in same file).
    enclosing_classes = {
        d[1].split(".")[0] for d in changed_defs if "." in d[1]
    }
    local_helpers: list[tuple[str, int, int]] = []
    seen_h: set[tuple[str, int]] = set()
    frontier = set(changed_idents)
    for d in defs:
      if d[3] == "class":
        continue
      if d[2] in _SETUP_NAMES and (
          "." not in d[1] or d[1].split(".")[0] in enclosing_classes
      ):
        local_helpers.append((d[1], d[4], d[5]))
        seen_h.add((d[1], d[4]))
        frontier.update(_IDENT_RE.findall("\n".join(tlines[d[4] - 1 : d[5]])))
    for hname, hs, he in ts_hooks:
      if (hname, hs) not in seen_h:
        local_helpers.append((hname, hs, he))
        seen_h.add((hname, hs))
        frontier.update(_IDENT_RE.findall("\n".join(tlines[hs - 1 : he])))
    changed_keys = {(d[1], d[4]) for d in changed_defs}
    for _ in range(2):
      added = False
      for d in defs:
        if d[3] == "class" or _is_test_func_name(d[2], trel):
          continue
        key = (d[1], d[4])
        if key in seen_h or key in changed_keys:
          continue
        if d[2] in frontier:
          local_helpers.append((d[1], d[4], d[5]))
          seen_h.add(key)
          frontier.update(_IDENT_RE.findall("\n".join(tlines[d[4] - 1 : d[5]])))
          added = True
      if not added:
        break
    local_helpers.sort(key=lambda item: item[1])

    # Shared test-helper symbols called (including Go sibling *_test.go).
    shared_seen: set[tuple[str, int, str]] = set()
    shared_hits = []
    for nm in sorted(frontier):
      cands = list(helper_defs_by_name.get(nm, []))
      if tsuf == ".go":
        cands.extend(go_pkg_helper_defs.get(tdir, {}).get(nm, []))
      for d in cands:
        if d[0] != trel and d[3] != "class":
          skey = (d[0], d[4], d[1])
          if skey not in shared_seen:
            shared_seen.add(skey)
            shared_hits.append(d)
    shared_hits.sort(key=lambda d: (d[0], d[4]))

    # Production files referenced across Python, Go, TS/JS, and basenames.
    py_imps = _py_imports(tsrc) if tsuf in (".py", ".pyi") else set()
    go_imps = _go_import_paths(tsrc) if tsuf == ".go" else set()
    ts_imps = (
        _ts_resolved_imports(trel, tsrc, prod_files)
        if tsuf in _TS_JS_EXTS
        else set()
    )
    go_test_base = (
        Path(trel).name.removesuffix("_test.go")
        if trel.endswith("_test.go")
        else ""
    )

    ref_prod_this: dict[str, tuple[bool, list]] = {}
    for prel in sorted(prod_files):
      base = Path(prel).name
      stem = Path(prel).stem
      psuf = Path(prel).suffix
      pdir = posixpath.dirname(prel)

      syms_hunk = [
          d
          for d in p_defs_by_file.get(prel, [])
          if d[2] in frontier
          and d[2] not in ("main", "init", "__init__")
          and len(d[2]) >= 3
      ]
      if psuf in (".py", ".pyi"):
        syms_hunk = [d for d in syms_hunk if len(d[2]) >= 4]

      in_hunk = base in changed_text
      in_full = base in tsrc

      if tsuf in (".py", ".pyi") and psuf in (".py", ".pyi"):
        in_imp = stem in py_imps
        if stem in changed_idents and len(stem) >= 4:
          in_hunk = True
        in_full = in_full or in_imp
        if not in_full and not syms_hunk:
          continue
      elif tsuf == ".go" and psuf == ".go":
        same_pkg = pdir == tdir
        imported_pkg = bool(pdir) and any(
            ip == pdir or ip.endswith("/" + pdir) for ip in go_imps
        )
        if same_pkg or imported_pkg:
          if not same_pkg:
            syms_hunk = [d for d in syms_hunk if d[2][:1].isupper()]
          syms_full = [
              d
              for d in p_defs_by_file.get(prel, [])
              if d[2] in full_idents
              and d[2] not in ("main", "init")
              and len(d[2]) >= 3
              and (same_pkg or d[2][:1].isupper())
          ]
          stem_pair = same_pkg and go_test_base and stem == go_test_base
          if syms_hunk:
            in_hunk = True
            in_full = True
          elif syms_full or stem_pair:
            in_full = True
      elif tsuf in _TS_JS_EXTS and psuf in _TS_JS_EXTS:
        if prel in ts_imps:
          in_full = True
          if syms_hunk or stem in changed_text:
            in_hunk = True

      if in_hunk or in_full:
        ref_prod_this[prel] = (in_hunk, syms_hunk)
        all_ref_prod.add(prel)

    h_str = ", ".join(f"{a}-{b}" for a, b in hunks[:16]) + (
        f" (+{len(hunks) - 16} more)" if len(hunks) > 16 else ""
    )
    lines.append(
        f"## `{short(trel)}` ({len(tlines)} lines; {len(hunks)} hunk(s):"
        f" {h_str or 'none'})"
    )
    cd_items = [f"`{d[1]}`:{d[4]}-{d[5]}" for d in changed_defs]
    cd_items.extend(f"`{lbl}`:{bs}-{be}" for lbl, bs, be in ts_changed_blocks)
    if cd_items:
      cd_str = ", ".join(cd_items[:30])
      if len(cd_items) > 30:
        cd_str += f" (+{len(cd_items) - 30} more)"
      lines.append(f"- **Changed/added defs ({len(cd_items)}):** {cd_str}")
    else:
      lines.append(
          "- **Changed/added defs:** (module-level / non-function hunks only)"
      )
    if local_helpers:
      lh_str = ", ".join(
          f"`{nm}`:{st}-{en}" for nm, st, en in local_helpers[:25]
      )
      if len(local_helpers) > 25:
        lh_str += f" (+{len(local_helpers) - 25} more)"
      lines.append(
          f"- **Local setup/helper chain ({len(local_helpers)}):** {lh_str}"
      )
    if shared_hits:
      sh_str = ", ".join(
          f"{short(d[0])}:{d[4]}-{d[5]} `{d[1]}`" for d in shared_hits[:20]
      )
      if len(shared_hits) > 20:
        sh_str += f" (+{len(shared_hits) - 20} more)"
      lines.append(
          f"- **Shared test helpers called ({len(shared_hits)}):** {sh_str}"
      )
    if ref_prod_this:
      lines.append(
          "- **Referenced production files & symbols (from changed hunks +"
          " helper chain):**"
      )
      for prel, (in_hunk, syms) in sorted(
          ref_prod_this.items(), key=lambda kv: (not kv[1][0], kv[0])
      ):
        tag = " [in changed hunks]" if in_hunk else " [file-level ref]"
        if syms:
          ss = ", ".join(f"`{d[1]}`:{d[4]}-{d[5]}" for d in syms[:18])
          if len(syms) > 18:
            ss += f" (+{len(syms) - 18} more)"
          lines.append(f"  - `{short(prel)}`{tag}: {ss}")
        else:
          tier = p_tiers.get(prel, "unindexed")
          lines.append(
              f"  - `{short(prel)}`{tag} ({tier}; no specific symbol matched —"
              " inspect if invoked)"
          )
    else:
      lines.append(
          "- **Referenced production files:** (none detected — check imports"
          " manually)"
      )
    lines.append("")

  unref = sorted(set(prod_files) - all_ref_prod)
  lines.append(
      f"## Production File Summary ({len(all_ref_prod)} referenced /"
      f" {len(prod_files)} total)"
  )
  lines.append(
      "- **Referenced by changed tests:** "
      + (", ".join(f"`{short(r)}`" for r in sorted(all_ref_prod)) or "NONE")
  )
  lines.append(
      "- **Unreferenced by changed tests (skip unless a referenced function"
      " calls into them):** "
      + (", ".join(f"`{short(r)}`" for r in unref) or "NONE")
  )
  lines.append("")
  return "\n".join(lines), sorted(all_ref_prod)


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument(
      "--repo-root",
      type=Path,
      required=True,
      help="Root directory matching --test-file/--prod-file and diff paths.",
  )
  ap.add_argument(
      "--test-file",
      action="append",
      default=[],
      help="Repo-relative test or shared test-helper file (repeatable).",
  )
  ap.add_argument(
      "--prod-file",
      action="append",
      default=[],
      help="Repo-relative production file (repeatable).",
  )
  ap.add_argument(
      "--diff-file", type=Path, help="Single multi-file unified test diff."
  )
  ap.add_argument(
      "--diff-map",
      action="append",
      default=[],
      help="rel_path=diff_path (repeatable).",
  )
  ap.add_argument("--out-index", type=Path, default=None)
  di.add_read_plan_args(ap)
  args = ap.parse_args(argv)
  if args.out_index is None and args.out_plan is None:
    ap.error("at least one of --out-index or --out-plan is required")

  root = args.repo_root.resolve()
  test_files: dict[str, str] = {}
  for rel in args.test_file:
    txt = di.read_text_safe(root / rel)
    if txt is not None:
      test_files[_normalize_rel(rel)] = txt
  for rel in args.target_file:
    norm = _normalize_rel(rel)
    if norm not in test_files:
      txt = di.read_text_safe(root / rel)
      if txt is not None:
        test_files[norm] = txt

  prod_files: dict[str, str] = {}
  for rel in args.prod_file:
    txt = di.read_text_safe(root / rel)
    if txt is not None:
      prod_files[_normalize_rel(rel)] = txt

  diffs: dict[str, str] = {}
  if args.diff_file:
    for rel, dtxt in di.split_unified_diff(
        args.diff_file.read_text(encoding="utf-8")
    ).items():
      diffs[_normalize_rel(rel)] = dtxt
  for item in args.diff_map:
    rel, dp = item.split("=", 1)
    diffs[_normalize_rel(rel)] = Path(dp).read_text(encoding="utf-8")

  plan: di.ReadPlan | None = None
  if di.read_plan_requested(args):
    plan = di.build_plan_from_args(
        args,
        root,
        test_files,
        diffs,
        extra_enclosing_ranges=collect_extra_test_ranges(test_files),
    )
  if plan is not None and args.out_plan is not None:
    di.write_read_plan(plan, args.out_plan)

  if args.out_index is not None:
    md, _ = build_test_diff_index(test_files, diffs, prod_files, read_plan=plan)
    args.out_index.parent.mkdir(parents=True, exist_ok=True)
    args.out_index.write_text(md, encoding="utf-8")
  return 0


if __name__ == "__main__":
  sys.exit(main())
