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

"""Deterministic, multi-language diff cross-reference index for re-audits.

Pure Python standard library (zero external dependencies, zero LLM calls, zero
repository-specific rules). Produces a compact, read-only Markdown navigation
aid from a project's production files and unified diffs so read-only reviewers
can jump straight to callers, orphaned helpers, and sibling implementations via
targeted line-range reads.

Indexing tiers (reported explicitly in Section 0 of the output):
  - **AST (exact static syntax):** Python (`.py`, `.pyi`). Falls back to
    pattern indexing if a file has a `SyntaxError`.
  - **Pattern (approximate lexical, comments/strings stripped):** Go (`.go`),
    TypeScript/JavaScript (`.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`,
    `.mjs`, `.cjs`), Rust (`.rs`), Java/Kotlin (`.java`, `.kt`, `.kts`),
    C/C++ (`.c`, `.h`, `.cc`, `.cpp`, `.cxx`, `.hh`, `.hpp`, `.hxx`), and
    POSIX/Bash/Zsh shell (`.sh`, `.bash`, `.zsh`, or shell shebang).
  - **Unindexed (safe plain-text fallback):** Any other extension (for example
    `.sql`, `.proto`, `.yaml`, `.json`, `.toml`, `.rb`, `.md`, `.tf`). Never
    silently skipped: listed explicitly in Section 0 with any production files
    referencing the file's basename so reviewers know to inspect dependents
    manually or read in full.

Sections emitted:
  0. Index Coverage & Fallback Notice (and unindexed changed files)
  1. Net-Removed Calls & Keyword Args Still Defined in Production
  2. Newly Added Functions/Classes & Cross-File Name-Token Siblings
  3. Modified Functions & Production Call Sites (unchanged-file callers first)
  4. Production Top-Level Symbol Directory (optionally split into a second file)
"""

import argparse
import ast
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
import dataclasses
import json
from pathlib import Path
import posixpath
import re
import sys

# Default per-shard byte budget covering design.md + estimated target file reads
# (and attached diffs). Keeps each auditor shard well below ~500k-token context
# compaction while leaving small and medium rounds in a single shard.
DEFAULT_MAX_SHARD_BYTES = 500_000

_STOP_TOKENS = frozenset({
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "do",
    "for",
    "from",
    "get",
    "has",
    "in",
    "is",
    "it",
    "make",
    "of",
    "on",
    "or",
    "run",
    "set",
    "the",
    "to",
    "with",
    "self",
    "cls",
    "this",
    "args",
    "kwargs",
    "none",
    "null",
    "nil",
    "true",
    "false",
    "init",
    "main",
    "str",
    "string",
    "int",
    "bool",
    "boolean",
    "list",
    "dict",
    "map",
    "any",
    "void",
    "new",
    "old",
    "tmp",
    "val",
    "value",
    "values",
    "item",
    "items",
    "data",
    "obj",
    "info",
    "result",
    "results",
    "line",
    "lines",
    "text",
    "name",
    "path",
    "file",
    "files",
    "key",
    "keys",
    "entry",
    "entries",
    "err",
    "error",
    "errors",
    "msg",
    "message",
    "default",
    "raw",
    "out",
    "ok",
    "all",
    "one",
    "two",
    "ctx",
    "req",
    "res",
    "resp",
    "check",
    "validate",
    "parse",
    "build",
    "load",
    "read",
    "write",
    "format",
    "resolve",
    "extract",
    "handle",
    "ensure",
    "normalize",
    "compute",
    "find",
    "filter",
    "collect",
    "render",
    "create",
    "update",
    "remove",
    "delete",
    "process",
    "apply",
    "convert",
    "split",
    "join",
    "strip",
    "clean",
    "safe",
    "helper",
    "internal",
    "common",
    "base",
    "util",
    "utils",
    "func",
    "fn",
})

_CONTROL_KEYWORDS = frozenset({
    "if",
    "else",
    "elif",
    "for",
    "while",
    "do",
    "switch",
    "case",
    "default",
    "catch",
    "try",
    "finally",
    "throw",
    "throws",
    "return",
    "break",
    "continue",
    "goto",
    "match",
    "select",
    "defer",
    "go",
    "sizeof",
    "typeof",
    "instanceof",
    "alignof",
    "decltype",
    "new",
    "delete",
    "await",
    "yield",
    "import",
    "export",
    "from",
    "package",
    "using",
    "namespace",
    "typedef",
    "static_cast",
    "dynamic_cast",
    "const_cast",
    "reinterpret_cast",
    "when",
    "synchronized",
    "assert",
    "super",
    "this",
    "constructor",
    "function",
    "func",
    "fn",
    "fun",
    "class",
    "struct",
    "interface",
    "enum",
    "trait",
    "impl",
    "type",
    "record",
    "object",
    "let",
    "const",
    "var",
    "mut",
    "pub",
    "async",
    "unsafe",
    "extern",
    "loop",
    "where",
    "in",
    "of",
    "as",
    "is",
    "not",
    "and",
    "or",
    "then",
    "fi",
    "done",
    "esac",
    "local",
    "readonly",
    "declare",
    "unset",
    "shift",
    "exit",
    "echo",
    "printf",
    "test",
    "source",
    "eval",
    "exec",
    "trap",
    "set",
    "cd",
    "true",
    "false",
    "defined",
    "pragma",
    "include",
    "define",
    "ifdef",
    "ifndef",
    "endif",
    "undef",
    "public",
    "private",
    "protected",
    "static",
    "final",
    "abstract",
    "virtual",
    "override",
    "inline",
    "constexpr",
    "explicit",
    "template",
    "operator",
    "panic",
    "recover",
    "append",
    "len",
    "cap",
    "make",
    "copy",
    "close",
    "print",
    "println",
    "range",
    "chan",
    "map",
})

_EXT_LANG = {
    ".py": "python",
    ".pyi": "python",
    ".go": "go",
    ".ts": "ts_js",
    ".tsx": "ts_js",
    ".mts": "ts_js",
    ".cts": "ts_js",
    ".js": "ts_js",
    ".jsx": "ts_js",
    ".mjs": "ts_js",
    ".cjs": "ts_js",
    ".rs": "rust",
    ".java": "java_kt",
    ".kt": "java_kt",
    ".kts": "java_kt",
    ".c": "c_cpp",
    ".h": "c_cpp",
    ".cc": "c_cpp",
    ".cpp": "c_cpp",
    ".cxx": "c_cpp",
    ".hh": "c_cpp",
    ".hpp": "c_cpp",
    ".hxx": "c_cpp",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
}

_PROSE_EXTS = frozenset({".md", ".mdx", ".txt", ".rst", ".adoc"})

_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_ACRONYM_RE = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_KWARG_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)")
_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_SHELL_CMD_RE = re.compile(
    r"(?:^|[;|&]|\|\||&&|\$\(|\(|\b(?:if|elif|while|until|then|do|else|!)\s)"
    r"[ \t]*(?:[A-Za-z_][A-Za-z0-9_]*=[^ \t;]+[ \t]+)*"
    r"([A-Za-z_][A-Za-z0-9_]*)(?=[ \t]|$|[;|&)])"
)

# Definition patterns (matched against comment/string-stripped lines).
_PY_DEF_RE = re.compile(
    r"^\s*(?:async\s+)?(def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
_GO_METHOD_RE = re.compile(
    r"^\s*func\s*\(\s*(?:[A-Za-z_]\w*\s+)?\*?([A-Za-z_]\w*)(?:\[[^\]]*\])?\s*\)\s*"
    r"([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\("
)
_GO_FUNC_RE = re.compile(r"^\s*func\s+([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\(")
_GO_TYPE_RE = re.compile(
    r"^\s*type\s+([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s+(?:struct|interface|=|[A-Za-z_\[\]*])"
)

_TS_FUNC_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?function\*?\s+"
    r"([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\("
)
_TS_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_]\w*)\s*(?::[^=;]+)?=\s*"
    r"(?:async\s+)?(?:(?:<[^>]*>\s*)?\([^)]*\)\s*(?::[^=;{]+)?=>|[A-Za-z_]\w*\s*=>|function\b)"
)
_TS_TYPE_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?"
    r"(?:class|interface|type|enum)\s+([A-Za-z_]\w*)\b"
)
_TS_METHOD_RE = re.compile(
    r"^[ \t]+(?:(?:public|private|protected|static|readonly|async|override|abstract|get|set)\s+)*"
    r"([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\([^)]*\)\s*(?::[^{;]+)?\{\s*$"
)

_RS_IMPL_RE = re.compile(
    r"^\s*(?:unsafe\s+)?impl(?:\s*<[^>]*>)?\s+(?:[A-Za-z_][\w:]*(?:\s*<[^>]*>)?\s+for\s+)?"
    r"([A-Za-z_]\w*)"
)
_RS_FN_RE = re.compile(
    r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:default\s+)?(?:const\s+)?(?:async\s+)?"
    r"(?:unsafe\s+)?(?:extern(?:\s+)?\s*)?fn\s+([A-Za-z_]\w*)\b"
)
_RS_TYPE_RE = re.compile(
    r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:struct|enum|trait|type)\s+([A-Za-z_]\w*)\b"
)

_JK_TYPE_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|abstract|final|open|data|sealed|static|value|annotation)\s+)*"
    r"(?:class|interface|enum(?:\s+class)?|record|object)\s+([A-Za-z_]\w*)\b"
)
_KT_FUN_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|override|open|abstract|suspend|inline|operator|infix|tailrec|external)\s+)*"
    r"fun\s+(?:<[^>]+>\s+)?(?:([A-Za-z_]\w*)(?:<[^>]*>)?\.)?([A-Za-z_]\w*)\s*\("
)
_JAVA_METHOD_RE = re.compile(
    r"^[ \t]+(?:(?:public|private|protected|static|final|abstract|synchronized|native|default|strictfp)\s+)*"
    r"(?:<[^>]+>\s+)?[A-Za-z_][\w.<>\[\], ?]*\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*"
    r"(?:throws\s+[A-Za-z_][\w.,\s]*)?\{\s*$"
)

_CPP_TYPE_RE = re.compile(
    r"^\s*(?:template\s*<[^>]*>\s*)?(?:class|struct|enum(?:\s+(?:class|struct))?)\s+"
    r"([A-Za-z_]\w*)\s*(?:final\s*)?(?::[^{;]*)?\{"
)
_CPP_FUNC_RE = re.compile(
    r"^(?:(?:static|inline|constexpr|consteval|virtual|explicit|extern|friend)\s+)*"
    r"(?:[A-Za-z_][\w:<>*&\s,]*?[\s*&])(?:([A-Za-z_]\w*)::)?([A-Za-z_]\w*)\s*\([^;]*\)\s*"
    r"(?:const\s*)?(?:noexcept(?:\([^)]*\))?\s*)?(?:override\s*)?(?:->\s*[^{;]+)?\{\s*$"
)

_SH_FUNC_RE = re.compile(
    r"^\s*(?:function\s+([A-Za-z_]\w*)(?:\s*\(\s*\))?|([A-Za-z_]\w*)\s*\(\s*\))\s*\{?"
)


def detect_language(rel: str, src: str = "") -> str:
  """Returns the indexing language key for a path (or 'other')."""
  ext = Path(rel).suffix.lower()
  if ext in _EXT_LANG:
    return _EXT_LANG[ext]
  if not ext and src.startswith("#!"):
    first = src.splitlines()[0].lower()
    if re.search(r"\bpython[0-9.]*\b", first):
      return "python"
    if re.search(r"\b(?:ba|z|da|k)?sh\b", first):
      return "shell"
    if re.search(r"\bnode\b", first):
      return "ts_js"
  return "other"


def _strip_c_like(
    src: str, backtick_strings: bool = False, hash_comments: bool = False
) -> str:
  """Replaces comments and string literals with spaces, preserving newlines."""
  out = []
  i = 0
  n = len(src)
  while i < n:
    ch = src[i]
    nxt = src[i + 1] if i + 1 < n else ""
    if ch == "/" and nxt == "/":
      while i < n and src[i] != "\n":
        out.append(" ")
        i += 1
      continue
    if ch == "/" and nxt == "*":
      out.append("  ")
      i += 2
      while i < n:
        if src[i] == "*" and i + 1 < n and src[i + 1] == "/":
          out.append("  ")
          i += 2
          break
        out.append("\n" if src[i] == "\n" else " ")
        i += 1
      continue
    if hash_comments and ch == "#":
      while i < n and src[i] != "\n":
        out.append(" ")
        i += 1
      continue
    if ch in ('"', "'"):
      quote = ch
      out.append(" ")
      i += 1
      while i < n:
        c = src[i]
        if c == "\\" and i + 1 < n:
          out.append(" ")
          out.append("\n" if src[i + 1] == "\n" else " ")
          i += 2
          continue
        if c == "\n":
          # Unterminated single-line quote (e.g. Rust lifetime `'a` or char).
          out.append("\n")
          i += 1
          break
        out.append(" ")
        i += 1
        if c == quote:
          break
      continue
    if backtick_strings and ch == "`":
      out.append(" ")
      i += 1
      while i < n:
        c = src[i]
        if c == "\\" and i + 1 < n:
          out.append(" ")
          out.append("\n" if src[i + 1] == "\n" else " ")
          i += 2
          continue
        out.append("\n" if c == "\n" else " ")
        i += 1
        if c == "`":
          break
      continue
    out.append(ch)
    i += 1
  return "".join(out)


def _strip_rust(src: str) -> str:
  """Strips Rust comments/strings without confusing lifetimes like `'a` with chars."""
  # Pre-mask Rust lifetimes `'ident` not immediately followed by `'`.
  masked = re.sub(
      r"'([A-Za-z_]\w*)(?!')", lambda m: " " + " " * len(m.group(1)), src
  )

  # Mask raw strings r#"..."# / r"..." while preserving newlines.
  def _blank(m: re.Match) -> str:
    return "".join("\n" if c == "\n" else " " for c in m.group(0))

  masked = re.sub(r'r(#+)"[\s\S]*?"\1', _blank, masked)
  return _strip_c_like(masked, backtick_strings=False)


def _strip_shell(src: str) -> str:
  """Strips shell `#` comments and single/double-quoted strings, keeping newlines."""
  out = []
  i = 0
  n = len(src)
  while i < n:
    ch = src[i]
    if ch == "\\" and i + 1 < n:
      out.append(" ")
      out.append("\n" if src[i + 1] == "\n" else " ")
      i += 2
      continue
    if ch == "'":
      out.append(" ")
      i += 1
      while i < n and src[i] != "'":
        out.append("\n" if src[i] == "\n" else " ")
        i += 1
      if i < n:
        out.append(" ")
        i += 1
      continue
    if ch == '"':
      out.append(" ")
      i += 1
      while i < n:
        c = src[i]
        if c == "\\" and i + 1 < n:
          out.append(" ")
          out.append("\n" if src[i + 1] == "\n" else " ")
          i += 2
          continue
        if c == "$" and i + 1 < n and src[i + 1] == "(":
          # Keep command substitutions inside double quotes visible!
          out.append("$(")
          i += 2
          depth = 1
          while i < n and depth > 0:
            sc = src[i]
            if sc == "(":
              depth += 1
            elif sc == ")":
              depth -= 1
            out.append(sc)
            i += 1
          continue
        out.append("\n" if c == "\n" else " ")
        i += 1
        if c == '"':
          break
      continue
    if ch == "#" and (i == 0 or src[i - 1] in " \t\n;|&("):
      while i < n and src[i] != "\n":
        out.append(" ")
        i += 1
      continue
    out.append(ch)
    i += 1
  return "".join(out)


def strip_for_lang(src: str, lang: str) -> str:
  """Replaces comments and string literals with spaces for `lang`."""
  if lang in ("go", "ts_js"):
    return _strip_c_like(src, backtick_strings=True)
  if lang == "rust":
    return _strip_rust(src)
  if lang in ("java_kt", "c_cpp"):
    return _strip_c_like(src, backtick_strings=False)
  if lang == "shell":
    return _strip_shell(src)
  if lang == "python":
    return _strip_c_like(src, backtick_strings=False, hash_comments=True)
  return src


def find_brace_end(lines: list[str], start_idx: int, lookahead: int = 8) -> int:
  """Returns 1-based end line of the `{ ...

  }` block starting at/near start_idx.
  """
  n = len(lines)
  depth = 0
  opened = False
  limit = min(n, start_idx + lookahead)
  for idx in range(start_idx, n):
    ln = lines[idx]
    if not opened:
      if idx >= limit:
        return start_idx + 1
      # Stop if a statement ends with `;` before any `{` (prototype/interface sig).
      semi = ln.find(";")
      brace = ln.find("{")
      if semi != -1 and (brace == -1 or semi < brace):
        return idx + 1
    for ch in ln:
      if ch == "{":
        depth += 1
        opened = True
      elif ch == "}" and opened:
        depth -= 1
        if depth == 0:
          return idx + 1
  return n if opened else start_idx + 1


def _stem(tok: str) -> str:
  tok = tok.lower()
  if len(tok) > 4 and tok.endswith("ies"):
    return tok[:-3] + "y"
  if len(tok) > 4 and tok.endswith("es") and tok[-3] in "sxz":
    return tok[:-2]
  if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
    return tok[:-1]
  return tok


def _tokens(name: str) -> set[str]:
  s = _ACRONYM_RE.sub(r"\1_\2", name.strip("_"))
  s = _CAMEL_RE.sub(r"\1_\2", s)
  out = set()
  for part in s.split("_"):
    st = _stem(part)
    if len(st) >= 3 and st not in _STOP_TOKENS and not st.isdigit():
      out.add(st)
  return out


def make_shortener(all_paths: Sequence[str]) -> Callable[[str], str]:
  """Builds a collision-free path shortener (at least 2 trailing components)."""
  mapping: dict[str, str] = {}
  parts_map = {p: Path(p).parts for p in set(all_paths)}
  depths = {p: min(2, len(pts)) for p, pts in parts_map.items()}
  while True:
    buckets = defaultdict(list)
    for p, pts in parts_map.items():
      d = depths[p]
      buckets["/".join(pts[-d:])].append(p)
    changed = False
    for group in buckets.values():
      if len(group) > 1:
        for p in group:
          if depths[p] < len(parts_map[p]):
            depths[p] += 1
            changed = True
    if not changed:
      break
  for p, pts in parts_map.items():
    mapping[p] = "/".join(pts[-depths[p] :])

  def short(rel: str) -> str:
    if rel in mapping:
      return mapping[rel]
    pts = Path(rel).parts
    return "/".join(pts[-2:]) if len(pts) >= 2 else rel

  return short


def _compact_sig(raw_line: str, fallback: str) -> str:
  s = " ".join(raw_line.strip().split())
  s = s.rstrip("{").strip()
  if len(s) > 100:
    return s[:97] + "..."
  return s or fallback


def _match_def_line(line: str, lang: str) -> list[str]:
  """Extracts defined symbol names from a single diff line (stripped/raw)."""
  names = []
  if lang == "python":
    m = _PY_DEF_RE.match(line)
    if m:
      names.append(m.group(2))
  elif lang == "go":
    m = _GO_METHOD_RE.match(line)
    if m:
      names.append(m.group(2))
    elif m := _GO_FUNC_RE.match(line):
      names.append(m.group(1))
    elif m := _GO_TYPE_RE.match(line):
      names.append(m.group(1))
  elif lang == "ts_js":
    for rx in (_TS_FUNC_RE, _TS_ARROW_RE, _TS_TYPE_RE, _TS_METHOD_RE):
      m = rx.match(line)
      if m and m.group(1) not in _CONTROL_KEYWORDS:
        names.append(m.group(1))
        break
  elif lang == "rust":
    for rx in (_RS_FN_RE, _RS_TYPE_RE):
      m = rx.match(line)
      if m and m.group(1) not in _CONTROL_KEYWORDS:
        names.append(m.group(1))
        break
  elif lang == "java_kt":
    if m := _JK_TYPE_RE.match(line):
      names.append(m.group(1))
    elif m := _KT_FUN_RE.match(line):
      names.append(m.group(2))
    elif (m := _JAVA_METHOD_RE.match(line)) and m.group(
        1
    ) not in _CONTROL_KEYWORDS:
      names.append(m.group(1))
  elif lang == "c_cpp":
    if m := _CPP_TYPE_RE.match(line):
      names.append(m.group(1))
    elif (m := _CPP_FUNC_RE.match(line)) and m.group(
        2
    ) not in _CONTROL_KEYWORDS:
      names.append(m.group(2))
  elif lang == "shell":
    m = _SH_FUNC_RE.match(line)
    if m:
      nm = m.group(1) or m.group(2)
      if nm not in _CONTROL_KEYWORDS:
        names.append(nm)
  return names


def _parse_pattern_file(rel: str, src: str, lang: str):
  """Extracts approximate (defs, stripped_lines) for a non-Python (or fallback) file."""
  raw_lines = src.splitlines()
  stripped = strip_for_lang(src, lang)
  s_lines = stripped.splitlines()
  defs = []  # (rel, qualname, name, kind, start, end, sig, doc1)
  # Track enclosing class/impl scopes as (name, end_line_1based).
  scopes: list[tuple[str, int]] = []

  for idx, sl in enumerate(s_lines):
    lineno = idx + 1
    while scopes and lineno > scopes[-1][1]:
      scopes.pop()
    raw = raw_lines[idx] if idx < len(raw_lines) else sl
    if not sl.strip():
      continue

    if lang == "python":
      m = _PY_DEF_RE.match(sl)
      if m:
        kind = "class" if m.group(1) == "class" else "def"
        nm = m.group(2)
        indent = len(sl) - len(sl.lstrip())
        end = lineno
        for j in range(idx + 1, len(s_lines)):
          nxt = s_lines[j]
          if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
            break
          if nxt.strip():
            end = j + 1
        defs.append((rel, nm, nm, kind, lineno, end, _compact_sig(raw, nm), ""))
    elif lang == "go":
      if m := _GO_METHOD_RE.match(sl):
        recv, nm = m.group(1), m.group(2)
        end = find_brace_end(s_lines, idx)
        defs.append((
            rel,
            f"{recv}.{nm}",
            nm,
            "method",
            lineno,
            end,
            _compact_sig(raw, f"{recv}.{nm}"),
            "",
        ))
      elif m := _GO_FUNC_RE.match(sl):
        nm = m.group(1)
        end = find_brace_end(s_lines, idx)
        defs.append(
            (rel, nm, nm, "def", lineno, end, _compact_sig(raw, nm), "")
        )
      elif m := _GO_TYPE_RE.match(sl):
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=2) if "{" in sl else lineno
        defs.append((rel, nm, nm, "class", lineno, end, nm, ""))
    elif lang == "ts_js":
      if (m := _TS_TYPE_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=2) if "{" in sl else lineno
        defs.append((rel, nm, nm, "class", lineno, end, nm, ""))
        if (
            re.search(r"\bclass\s+" + re.escape(nm) + r"\b", sl)
            and end > lineno
        ):
          scopes.append((nm, end))
      elif (m := _TS_FUNC_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx)
        defs.append(
            (rel, nm, nm, "def", lineno, end, _compact_sig(raw, nm), "")
        )
      elif (
          (m := _TS_ARROW_RE.match(sl))
          and m.group(1) not in _CONTROL_KEYWORDS
          and not sl[0].isspace()
      ):
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=3) if "{" in sl else lineno
        defs.append(
            (rel, nm, nm, "def", lineno, end, _compact_sig(raw, nm), "")
        )
      elif (
          scopes
          and (m := _TS_METHOD_RE.match(sl))
          and m.group(1) not in _CONTROL_KEYWORDS
      ):
        nm = m.group(1)
        cls = scopes[-1][0]
        end = find_brace_end(s_lines, idx, lookahead=2)
        defs.append((
            rel,
            f"{cls}.{nm}",
            nm,
            "method",
            lineno,
            end,
            _compact_sig(raw, f"{cls}.{nm}"),
            "",
        ))
    elif lang == "rust":
      if m := _RS_IMPL_RE.match(sl):
        end = find_brace_end(s_lines, idx, lookahead=4)
        if end > lineno:
          scopes.append((m.group(1), end))
      elif (m := _RS_TYPE_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=3) if "{" in sl else lineno
        defs.append((rel, nm, nm, "class", lineno, end, nm, ""))
      elif (m := _RS_FN_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx)
        if scopes:
          qn = f"{scopes[-1][0]}::{nm}"
          defs.append(
              (rel, qn, nm, "method", lineno, end, _compact_sig(raw, qn), "")
          )
        else:
          defs.append(
              (rel, nm, nm, "def", lineno, end, _compact_sig(raw, nm), "")
          )
    elif lang == "java_kt":
      if (m := _JK_TYPE_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=4)
        defs.append((rel, nm, nm, "class", lineno, end, nm, ""))
        if end > lineno:
          scopes.append((nm, end))
      elif (m := _KT_FUN_RE.match(sl)) and m.group(2) not in _CONTROL_KEYWORDS:
        recv, nm = m.group(1), m.group(2)
        end = find_brace_end(s_lines, idx, lookahead=4)
        owner = recv or (scopes[-1][0] if scopes else "")
        qn = f"{owner}.{nm}" if owner else nm
        kind = "method" if owner else "def"
        defs.append((rel, qn, nm, kind, lineno, end, _compact_sig(raw, qn), ""))
      elif (m := _JAVA_METHOD_RE.match(sl)) and m.group(
          1
      ) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=2)
        owner = scopes[-1][0] if scopes else ""
        qn = f"{owner}.{nm}" if owner else nm
        defs.append((
            rel,
            qn,
            nm,
            "method" if owner else "def",
            lineno,
            end,
            _compact_sig(raw, qn),
            "",
        ))
    elif lang == "c_cpp":
      if (m := _CPP_TYPE_RE.match(sl)) and m.group(1) not in _CONTROL_KEYWORDS:
        nm = m.group(1)
        end = find_brace_end(s_lines, idx, lookahead=2)
        defs.append((rel, nm, nm, "class", lineno, end, nm, ""))
      else:
        # Support `{` on the same line or the immediately following line.
        cand = sl
        if (
            "{" not in sl
            and ";" not in sl
            and idx + 1 < len(s_lines)
            and s_lines[idx + 1].strip() == "{"
        ):
          cand = sl.rstrip() + " {"
        if (m := _CPP_FUNC_RE.match(cand)) and m.group(
            2
        ) not in _CONTROL_KEYWORDS:
          cls, nm = m.group(1), m.group(2)
          end = find_brace_end(s_lines, idx, lookahead=2)
          qn = f"{cls}::{nm}" if cls else nm
          defs.append((
              rel,
              qn,
              nm,
              "method" if cls else "def",
              lineno,
              end,
              _compact_sig(raw, qn),
              "",
          ))
    elif lang == "shell":
      if m := _SH_FUNC_RE.match(sl):
        nm = m.group(1) or m.group(2)
        if nm not in _CONTROL_KEYWORDS:
          # Require `{` on this line or next non-empty line to avoid false matches.
          has_brace = "{" in sl or (
              idx + 1 < len(s_lines)
              and s_lines[idx + 1].lstrip().startswith("{")
          )
          if has_brace:
            end = find_brace_end(s_lines, idx, lookahead=2)
            defs.append((rel, nm, nm, "def", lineno, end, f"{nm}()", ""))

  return defs, s_lines


def parse_all_defs(prod_files: Mapping[str, str]):
  """Parses all production files and returns defs, params, trees, pattern data, and tiers."""
  defs = []
  params_by_name = defaultdict(list)
  trees: dict[str, ast.AST] = {}
  pattern_lines: dict[str, tuple[str, list[str]]] = {}
  tiers: dict[str, str] = (
      {}
  )  # rel -> 'ast' | 'pattern:<lang>' | 'pattern:python-syntax-fallback' | 'unindexed'

  for rel, src in sorted(prod_files.items()):
    lang = detect_language(rel, src)
    if lang == "python":
      try:
        tree = ast.parse(src, filename=rel)
      except SyntaxError:
        pdefs, slines = _parse_pattern_file(rel, src, "python")
        defs.extend(pdefs)
        pattern_lines[rel] = ("python", slines)
        tiers[rel] = "pattern:python-syntax-fallback"
        continue
      trees[rel] = tree
      tiers[rel] = "ast"
      for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
          args = [
              a.arg
              for a in (
                  node.args.posonlyargs + node.args.args + node.args.kwonlyargs
              )
          ]
          sig = (
              f"{node.name}({', '.join(args[:8])}{', ...' if len(args) > 8 else ''})"
          )
          doc = (ast.get_docstring(node) or "").splitlines()
          doc1 = doc[0].strip()[:90] if doc else ""
          defs.append((
              rel,
              node.name,
              node.name,
              "def",
              node.lineno,
              node.end_lineno or node.lineno,
              sig,
              doc1,
          ))
          n_defaults = len(node.args.defaults)
          defaulted = node.args.args[-n_defaults:] if n_defaults else []
          for a in node.args.kwonlyargs + defaulted:
            if (
                a.arg not in ("self", "cls")
                and len(a.arg) >= 6
                and "_" in a.arg
            ):
              params_by_name[a.arg].append((rel, node.name, node.lineno))
        elif isinstance(node, ast.ClassDef):
          doc = (ast.get_docstring(node) or "").splitlines()
          doc1 = doc[0].strip()[:90] if doc else ""
          defs.append((
              rel,
              node.name,
              node.name,
              "class",
              node.lineno,
              node.end_lineno or node.lineno,
              node.name,
              doc1,
          ))
          for sub in node.body:
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
              args = [
                  a.arg
                  for a in (
                      sub.args.posonlyargs + sub.args.args + sub.args.kwonlyargs
                  )
              ]
              sig = (
                  f"{node.name}.{sub.name}({', '.join(args[:6])}{', ...' if len(args) > 6 else ''})"
              )
              sdoc = (ast.get_docstring(sub) or "").splitlines()
              sdoc1 = sdoc[0].strip()[:90] if sdoc else ""
              defs.append((
                  rel,
                  f"{node.name}.{sub.name}",
                  sub.name,
                  "method",
                  sub.lineno,
                  sub.end_lineno or sub.lineno,
                  sig,
                  sdoc1,
              ))
              sn_defaults = len(sub.args.defaults)
              s_defaulted = sub.args.args[-sn_defaults:] if sn_defaults else []
              for a in sub.args.kwonlyargs + s_defaulted:
                if (
                    a.arg not in ("self", "cls")
                    and len(a.arg) >= 6
                    and "_" in a.arg
                ):
                  params_by_name[a.arg].append(
                      (rel, f"{node.name}.{sub.name}", sub.lineno)
                  )
    elif lang != "other":
      pdefs, slines = _parse_pattern_file(rel, src, lang)
      defs.extend(pdefs)
      pattern_lines[rel] = (lang, slines)
      tiers[rel] = f"pattern:{lang}"
    else:
      tiers[rel] = "unindexed"

  return defs, params_by_name, trees, pattern_lines, tiers


def _collect_uses(
    trees: dict[str, ast.AST],
    pattern_lines: dict[str, tuple[str, list[str]]],
    def_headers: set[tuple[str, int, str]],
    shell_def_names: set[str],
):
  """Collects (call_sites, kwarg_sites, name_sites) across AST and pattern files."""
  call_sites = defaultdict(list)
  kwarg_sites = defaultdict(list)
  name_sites = defaultdict(list)

  for rel, tree in sorted(trees.items()):
    for node in ast.walk(tree):
      if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Name):
          call_sites[fn.id].append((rel, node.lineno))
        elif isinstance(fn, ast.Attribute):
          call_sites[fn.attr].append((rel, node.lineno))
        for kw in node.keywords:
          if kw.arg:
            kwarg_sites[kw.arg].append((rel, node.lineno))
      elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        name_sites[node.id].append((rel, node.lineno))
      elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        name_sites[node.attr].append((rel, node.lineno))

  for rel, (lang, slines) in sorted(pattern_lines.items()):
    for idx, sl in enumerate(slines):
      if not sl.strip():
        continue
      lineno = idx + 1
      if lang == "shell":
        for m in _SHELL_CMD_RE.finditer(sl):
          nm = m.group(1)
          if nm in shell_def_names and (rel, lineno, nm) not in def_headers:
            call_sites[nm].append((rel, lineno))
      else:
        for nm in _CALL_RE.findall(sl):
          if (
              nm not in _CONTROL_KEYWORDS
              and (rel, lineno, nm) not in def_headers
          ):
            call_sites[nm].append((rel, lineno))
      for nm in _IDENT_RE.findall(sl):
        if nm not in _CONTROL_KEYWORDS and (rel, lineno, nm) not in def_headers:
          name_sites[nm].append((rel, lineno))

  return call_sites, kwarg_sites, name_sites


def _fmt_sites(
    sites: list[tuple[str, int]],
    short,
    limit: int = 8,
    changed_set: set[str] | None = None,
) -> str:
  uniq = sorted(set(sites))
  if changed_set is not None:
    # Prioritize callers in UNCHANGED files so cross-file regressions are never truncated.
    uniq.sort(key=lambda x: (0 if x[0] not in changed_set else 1, x[0], x[1]))
  shown = []
  for r, ln in uniq[:limit]:
    tag = (
        " [unchanged]"
        if (changed_set is not None and r not in changed_set)
        else ""
    )
    shown.append(f"{short(r)}:{ln}{tag}")
  extra = f" (+{len(uniq) - limit} more)" if len(uniq) > limit else ""
  return ", ".join(shown) + extra if shown else "NONE"


def split_unified_diff(diff_text: str) -> dict[str, str]:
  """Splits a multi-file unified diff (e.g.

  `git diff`) into {rel_path: diff}.
  """
  out: dict[str, list[str]] = {}
  cur_key: str | None = None
  cur_buf: list[str] = []
  pending_minus: str | None = None

  def _clean_path(raw: str) -> str:
    p = raw.split("\t", 1)[0].strip()
    if p.startswith(("a/", "b/")):
      p = p[2:]
    return p

  def _flush():
    nonlocal cur_key, cur_buf
    if cur_key and cur_buf:
      out.setdefault(cur_key, []).extend(cur_buf)
    cur_key = None
    cur_buf = []

  lines = diff_text.splitlines(keepends=True)
  for idx, line in enumerate(lines):
    if line.startswith(("diff --git ", "diff -u ", "diff -r ")):
      _flush()
      pending_minus = None
      cur_buf = [line]
      continue
    next_is_plus = idx + 1 < len(lines) and lines[idx + 1].startswith("+++ ")
    if (
        line.startswith("--- ")
        and next_is_plus
        and (
            cur_key is None
            or (cur_buf and not any(l.startswith("@@") for l in cur_buf))
        )
    ):
      pending_minus = _clean_path(line[4:])
      cur_buf.append(line)
      continue
    if line.startswith("--- ") and next_is_plus and cur_key is not None:
      _flush()
      pending_minus = _clean_path(line[4:])
      cur_buf = [line]
      continue
    if line.startswith("+++ ") and pending_minus is not None:
      plus = _clean_path(line[4:])
      cur_key = pending_minus if plus == "/dev/null" else plus
      pending_minus = None
      cur_buf.append(line)
      continue
    cur_buf.append(line)
  _flush()
  return {k: "".join(v) for k, v in out.items()}


def hunk_ranges(diff_text: str) -> list[tuple[int, int]]:
  """Returns 1-based inclusive (start, end) new-file line ranges for diff hunks."""
  out: list[tuple[int, int]] = []
  for line in diff_text.splitlines():
    match = _HUNK_RE.match(line)
    if match:
      start = int(match.group(1))
      count = int(match.group(2) or "1")
      out.append((start, start + max(count, 1) - 1))
  return out


def _merge_intervals(
    intervals: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
  """Merges overlapping or adjacent 1-based inclusive line intervals."""
  if not intervals:
    return []
  ordered = sorted(intervals)
  merged = [ordered[0]]
  for start, end in ordered[1:]:
    prev_start, prev_end = merged[-1]
    if start <= prev_end + 1:
      merged[-1] = (prev_start, max(prev_end, end))
    else:
      merged.append((start, end))
  return merged


def enclosing_changed_bytes(
    src: str,
    diff_text: str,
    def_ranges: Sequence[tuple[int, int]],
) -> int:
  """Returns UTF-8 bytes of the union of hunks and overlapping enclosing defs."""
  if not src:
    return 0
  lines = src.splitlines(keepends=True)
  total_lines = len(lines)
  hunks = hunk_ranges(diff_text)
  if not hunks:
    return 0
  intervals: list[tuple[int, int]] = []
  for hs, he in hunks:
    clamped_start = min(max(hs, 1), total_lines)
    clamped_end = min(max(he, clamped_start), total_lines)
    intervals.append((clamped_start, clamped_end))
  for ds, de in def_ranges:
    if any(hs <= de and he >= ds for hs, he in hunks):
      clamped_start = min(max(ds, 1), total_lines)
      clamped_end = min(max(de, clamped_start), total_lines)
      intervals.append((clamped_start, clamped_end))
  total = 0
  for start, end in _merge_intervals(intervals):
    for line in lines[start - 1 : end]:
      total += len(line.encode("utf-8"))
  return total


@dataclasses.dataclass(frozen=True)
class FileReadDecision:
  """Deterministic read-mode decision for a single target file.

  Attributes:
    path: Repo-relative POSIX path of the target file.
    mode: Either ``"full"`` (read end-to-end) or ``"delta"`` (diff-first read).
    reasons: Escalation reason codes (empty when ``mode == "delta"``).
    file_bytes: Current UTF-8 byte length of the file on disk.
    diff_bytes: UTF-8 byte length of the file's unified diff (0 if absent).
    enclosing_bytes: UTF-8 bytes of the merged union of diff hunks and their
      overlapping enclosing function/method/block definitions.
    has_exact_diff: Whether a unified diff with at least one ``@@`` hunk exists.
    attach_diff: Whether auditors should read the file's unified diff alongside
      the target file (False on first rounds, full sweeps, missing diffs, and
      files escalated because diff overhead already meets or exceeds file size).
    estimated_read_bytes: Expected bytes an auditor reads for this file.
  """

  path: str
  mode: str
  reasons: tuple[str, ...]
  file_bytes: int
  diff_bytes: int
  enclosing_bytes: int
  has_exact_diff: bool
  attach_diff: bool
  estimated_read_bytes: int


@dataclasses.dataclass(frozen=True)
class ShardGroup:
  """One cohesive auditor shard sized to fit within a single context window.

  Attributes:
    id: Stable shard label such as ``"shard-1"``.
    files: Sorted repo-relative paths assigned to this shard.
    file_read_bytes: Sum of ``estimated_read_bytes`` across ``files``.
    total_bytes_with_design: ``file_read_bytes`` plus ``design_bytes``.
    oversized_single_file: True when a single file alone exceeded the available
      per-shard file budget and was placed in its own shard.
  """

  id: str
  files: tuple[str, ...]
  file_read_bytes: int
  total_bytes_with_design: int
  oversized_single_file: bool


@dataclasses.dataclass(frozen=True)
class ReadPlan:
  """Deterministic per-file read-mode and context-fit shard plan.

  Attributes:
    iteration: Audit iteration number (1 for initial round, >= 2 for re-audit).
    clean_audit_tracking: Whether prior clean full-audit tracking was enforced.
    design_bytes: UTF-8 byte size of the design contract (0 when absent).
    max_shard_bytes: Configured total byte budget per shard (including design).
    design_exceeds_budget: True when ``design_bytes >= max_shard_bytes``.
    design_amended: True when the design contract changed between rounds.
    amended_requirements: Optional goal or invariant IDs amended between rounds.
    decisions: Per-file read-mode decisions sorted by path.
    shards: Ordered shard groups covering every file in ``decisions`` once.
  """

  iteration: int
  clean_audit_tracking: bool
  design_bytes: int
  max_shard_bytes: int
  design_exceeds_budget: bool
  design_amended: bool
  amended_requirements: tuple[str, ...]
  decisions: tuple[FileReadDecision, ...]
  shards: tuple[ShardGroup, ...]

  def to_dict(self) -> dict[str, object]:
    """Serializes the plan to a JSON-ready dictionary."""
    full_count = sum(1 for d in self.decisions if d.mode == "full")
    delta_count = sum(1 for d in self.decisions if d.mode == "delta")
    return {
        "iteration": self.iteration,
        "clean_audit_tracking": self.clean_audit_tracking,
        "design_bytes": self.design_bytes,
        "max_shard_bytes": self.max_shard_bytes,
        "design_exceeds_budget": self.design_exceeds_budget,
        "design_amended": self.design_amended,
        "amended_requirements": list(self.amended_requirements),
        "sharded": len(self.shards) > 1,
        "summary": {
            "full": full_count,
            "delta": delta_count,
            "shards": len(self.shards),
        },
        "read_mode": {d.path: d.mode for d in self.decisions},
        "attach_diff": {d.path: d.attach_diff for d in self.decisions},
        "shard_plan": [
            {
                "id": s.id,
                "files": list(s.files),
                "file_read_bytes": s.file_read_bytes,
                "total_bytes_with_design": s.total_bytes_with_design,
                "oversized_single_file": s.oversized_single_file,
            }
            for s in self.shards
        ],
        "files": [
            {
                "path": d.path,
                "mode": d.mode,
                "reasons": list(d.reasons),
                "file_bytes": d.file_bytes,
                "diff_bytes": d.diff_bytes,
                "enclosing_bytes": d.enclosing_bytes,
                "has_exact_diff": d.has_exact_diff,
                "attach_diff": d.attach_diff,
                "estimated_read_bytes": d.estimated_read_bytes,
            }
            for d in self.decisions
        ],
    }


def _normalize_rel_path(raw: str) -> str:
  """Normalizes a repo-relative path to clean POSIX form without leading ./."""
  cleaned = raw.strip().replace("\\", "/")
  while cleaned.startswith("./"):
    cleaned = cleaned[2:]
  return posixpath.normpath(cleaned) if cleaned else ""


def load_clean_audited(
    paths: Sequence[str] = (),
    list_files: Sequence[Path] = (),
    *,
    require_clean_audit: bool = False,
) -> set[str] | None:
  """Loads the set of files with a prior clean, un-compacted full audit.

  Args:
    paths: Explicit repo-relative paths passed on the command line.
    list_files: Paths to JSON (list, or object with ``clean_files`` /
      ``CleanFullAuditedFiles``) or newline-delimited text files.
    require_clean_audit: When True, returns an empty set instead of ``None``
      even if no paths or files were supplied.

  Returns:
    Normalized set of clean-audited paths, or ``None`` when clean-audit tracking
    was not requested (for example, a standalone pending-changes audit).
  """
  if not paths and not list_files and not require_clean_audit:
    return None
  result: set[str] = set()
  for item in paths:
    norm = _normalize_rel_path(item)
    if norm and norm != ".":
      result.add(norm)
  for lf in list_files:
    raw = lf.read_text(encoding="utf-8").strip()
    if not raw:
      continue
    entries: list[str] = []
    if raw.startswith(("[", "{")):
      parsed = json.loads(raw)
      if isinstance(parsed, list):
        entries = [str(x) for x in parsed]
      elif isinstance(parsed, dict):
        items = parsed.get("clean_files")
        if items is None:
          items = parsed.get("CleanFullAuditedFiles", [])
        if not isinstance(items, list):
          raise ValueError(f"Expected list of paths in {lf}")
        entries = [str(x) for x in items]
      else:
        raise ValueError(f"Unsupported JSON clean-audit format in {lf}")
    else:
      for line in raw.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
          entries.append(stripped)
    for item in entries:
      norm = _normalize_rel_path(item)
      if norm and norm != ".":
        result.add(norm)
  return result


def plan_shards(
    decisions: Sequence[FileReadDecision],
    *,
    design_bytes: int = 0,
    max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES,
) -> tuple[tuple[ShardGroup, ...], bool]:
  """Groups target files into cohesive shards within ``max_shard_bytes``.

  Files in the same directory stay together whenever they fit in the remaining
  budget after subtracting ``design_bytes``. Directories larger than one shard
  are packed in sorted path order (keeping sibling-prefixed modules together),
  reusing an existing bin with room before opening a new trailing shard.

  Args:
    decisions: Per-file read-mode decisions to partition.
    design_bytes: Byte size of the shared design contract read by every shard.
    max_shard_bytes: Maximum total bytes (design + file reads + attached diffs)
      per shard. Must be positive.

  Returns:
    Tuple of ``(shards, design_exceeds_budget)``.

  Raises:
    ValueError: If ``max_shard_bytes <= 0`` or ``design_bytes < 0``.
  """
  if max_shard_bytes <= 0:
    raise ValueError(f"max_shard_bytes must be positive, got {max_shard_bytes}")
  if design_bytes < 0:
    raise ValueError(f"design_bytes must be non-negative, got {design_bytes}")
  design_exceeds = design_bytes >= max_shard_bytes
  if not decisions:
    return (), design_exceeds

  ordered = sorted(decisions, key=lambda d: d.path)
  total_file_bytes = sum(d.estimated_read_bytes for d in ordered)
  if design_bytes + total_file_bytes <= max_shard_bytes:
    return (
        (
            ShardGroup(
                id="shard-1",
                files=tuple(d.path for d in ordered),
                file_read_bytes=total_file_bytes,
                total_bytes_with_design=design_bytes + total_file_bytes,
                oversized_single_file=False,
            ),
        ),
        False,
    )

  # Avoid exploding into one-file-per-shard when design.md alone hits the cap.
  file_budget = (
      max_shard_bytes - design_bytes
      if not design_exceeds
      else max(1, max_shard_bytes // 4)
  )

  by_dir: dict[str, list[FileReadDecision]] = defaultdict(list)
  for dec in ordered:
    by_dir[posixpath.dirname(dec.path)].append(dec)

  bins: list[list[FileReadDecision]] = []
  bin_bytes: list[int] = []
  oversized_bins: list[FileReadDecision] = []

  def _place_group(group: list[FileReadDecision], size: int) -> int:
    for idx, used in enumerate(bin_bytes):
      if used + size <= file_budget:
        bins[idx].extend(group)
        bin_bytes[idx] += size
        return idx
    bins.append(list(group))
    bin_bytes.append(size)
    return len(bins) - 1

  # Pack directories larger than the budget first (preserving sorted path order
  # inside each directory), then pack whole smaller directories largest-first.
  large_dirs: list[tuple[str, list[FileReadDecision]]] = []
  small_dirs: list[tuple[int, str, list[FileReadDecision]]] = []
  for dirname in sorted(by_dir):
    group = by_dir[dirname]
    gsize = sum(d.estimated_read_bytes for d in group)
    if gsize > file_budget:
      large_dirs.append((dirname, group))
    else:
      small_dirs.append((gsize, dirname, group))

  for _, group in large_dirs:
    active_idx: int | None = None
    for dec in group:
      size = dec.estimated_read_bytes
      if size > file_budget:
        oversized_bins.append(dec)
        continue
      if active_idx is not None and bin_bytes[active_idx] + size <= file_budget:
        bins[active_idx].append(dec)
        bin_bytes[active_idx] += size
      else:
        active_idx = _place_group([dec], size)

  small_dirs.sort(key=lambda item: (-item[0], item[1]))
  for gsize, _, group in small_dirs:
    _place_group(group, gsize)

  raw_groups: list[tuple[tuple[str, ...], int, bool]] = []
  for group, used in zip(bins, bin_bytes, strict=True):
    raw_groups.append((tuple(sorted(d.path for d in group)), used, False))
  for dec in oversized_bins:
    raw_groups.append(((dec.path,), dec.estimated_read_bytes, True))
  raw_groups.sort(key=lambda item: item[0][0])

  shards = tuple(
      ShardGroup(
          id=f"shard-{idx}",
          files=files,
          file_read_bytes=used,
          total_bytes_with_design=design_bytes + used,
          oversized_single_file=is_oversized,
      )
      for idx, (files, used, is_oversized) in enumerate(raw_groups, start=1)
  )
  return shards, design_exceeds


def compute_read_plan(
    files: Mapping[str, str],
    diffs_by_rel: Mapping[str, str],
    *,
    target_files: Sequence[str] | None = None,
    iteration: int = 2,
    clean_audited: Collection[str] | None = None,
    new_files: Collection[str] = (),
    force_full: bool = False,
    design_bytes: int = 0,
    design_amended: bool = False,
    amended_requirements: Sequence[str] = (),
    max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES,
    extra_enclosing_ranges: (
        Mapping[str, Sequence[tuple[int, int]]] | None
    ) = None,
) -> ReadPlan:
  """Computes deterministic per-file read modes and context-fit shards.

  On ``iteration >= 2``, each target file defaults to ``"delta"`` and escalates
  to ``"full"`` when any of these holds:
    1. ``force_full`` is True (``full_sweep``).
    2. The file is listed in ``new_files`` (``new_file``).
    3. No exact unified diff with at least one ``@@`` hunk is supplied
       (``no_exact_diff``).
    4. ``clean_audited`` is provided and omits the file
       (``no_clean_full_audit``).
    5. Physical dominance: ``diff_bytes + enclosing_bytes >= file_bytes``
       (``diff_overhead_ge_file``), so reading the whole file is no larger than
       reading the diff plus the enclosing changed functions/blocks.

  On ``iteration <= 1``, every target file is ``"full"`` (``first_round``).

  Args:
    files: Mapping of repo-relative path to current UTF-8 file text.
    diffs_by_rel: Mapping of repo-relative path to unified diff text.
    target_files: Files to audit in this round. Defaults to all ``files`` when
      ``iteration <= 1`` or ``force_full``, else ``sorted(diffs_by_rel)``.
    iteration: Audit iteration number (``>= 1``).
    clean_audited: Files that already completed a clean, un-compacted full
      audit, or ``None`` to skip clean-audit enforcement (standalone
      ``--diff``).
    new_files: Files with ``FileStatus == "new"``.
    force_full: Force every target file to ``"full"`` (optional final sweep).
    design_bytes: Byte size of ``design.md`` (0 when absent).
    design_amended: Whether ``design.md`` changed between rounds.
    amended_requirements: Requirement IDs amended between rounds.
    max_shard_bytes: Total per-shard byte budget including ``design_bytes``.
    extra_enclosing_ranges: Optional extra 1-based inclusive ``(start, end)``
      block ranges per file (for example, TS/JS ``it()``/``test()`` blocks).

  Returns:
    A ``ReadPlan`` with sorted per-file decisions and cohesive shard groups.
  """
  norm_files = {_normalize_rel_path(k): v for k, v in files.items()}
  norm_diffs = {_normalize_rel_path(k): v for k, v in diffs_by_rel.items()}
  norm_new = {_normalize_rel_path(p) for p in new_files}
  norm_clean = (
      {_normalize_rel_path(p) for p in clean_audited}
      if clean_audited is not None
      else None
  )
  norm_extra = {
      _normalize_rel_path(k): v
      for k, v in (extra_enclosing_ranges or {}).items()
  }

  if target_files is None:
    if iteration <= 1 or force_full:
      targets = sorted(norm_files)
    else:
      targets = sorted(norm_diffs)
  else:
    targets = sorted({
        _normalize_rel_path(p)
        for p in target_files
        if _normalize_rel_path(p) and _normalize_rel_path(p) != "."
    })

  target_sources = {
      rel: norm_files[rel] for rel in targets if rel in norm_files
  }
  defs, _, _, _, _ = parse_all_defs(target_sources)
  def_ranges_by_file: dict[str, list[tuple[int, int]]] = defaultdict(list)
  for d in defs:
    if d[3] != "class":
      def_ranges_by_file[d[0]].append((d[4], d[5]))
  for rel, extra in norm_extra.items():
    def_ranges_by_file[rel].extend(extra)

  decisions: list[FileReadDecision] = []
  for rel in targets:
    src = norm_files.get(rel)
    file_bytes = len(src.encode("utf-8")) if src is not None else 0
    diff = norm_diffs.get(rel, "")
    diff_bytes = len(diff.encode("utf-8")) if diff else 0
    has_exact_diff = bool(diff and hunk_ranges(diff))
    enc_bytes = (
        enclosing_changed_bytes(src, diff, def_ranges_by_file.get(rel, ()))
        if (src is not None and has_exact_diff)
        else 0
    )

    reasons: list[str] = []
    if force_full:
      reasons.append("full_sweep")
    if iteration <= 1:
      reasons.append("first_round")
    if src is None:
      reasons.append("missing_file")
    if rel in norm_new:
      reasons.append("new_file")
    if iteration >= 2 and not force_full:
      if not has_exact_diff and rel not in norm_new:
        reasons.append("no_exact_diff")
      if norm_clean is not None and rel not in norm_clean:
        reasons.append("no_clean_full_audit")
      if (
          src is not None
          and has_exact_diff
          and (file_bytes == 0 or diff_bytes + enc_bytes >= file_bytes)
      ):
        reasons.append("diff_overhead_ge_file")

    mode = "full" if reasons else "delta"
    attach_diff = (
        has_exact_diff
        and iteration >= 2
        and not force_full
        and rel not in norm_new
        and "diff_overhead_ge_file" not in reasons
    )
    if mode == "full":
      est_bytes = file_bytes + (diff_bytes if attach_diff else 0)
    else:
      est_bytes = diff_bytes + enc_bytes

    decisions.append(
        FileReadDecision(
            path=rel,
            mode=mode,
            reasons=tuple(reasons),
            file_bytes=file_bytes,
            diff_bytes=diff_bytes,
            enclosing_bytes=enc_bytes,
            has_exact_diff=has_exact_diff,
            attach_diff=attach_diff,
            estimated_read_bytes=est_bytes,
        )
    )

  shards, design_exceeds = plan_shards(
      decisions, design_bytes=design_bytes, max_shard_bytes=max_shard_bytes
  )
  reqs = tuple(
      dict.fromkeys(r.strip() for r in amended_requirements if r.strip())
  )
  return ReadPlan(
      iteration=max(1, iteration),
      clean_audit_tracking=norm_clean is not None,
      design_bytes=design_bytes,
      max_shard_bytes=max_shard_bytes,
      design_exceeds_budget=design_exceeds,
      design_amended=bool(design_amended or reqs),
      amended_requirements=reqs,
      decisions=tuple(decisions),
      shards=shards,
  )


def format_read_plan_markdown(
    plan: ReadPlan,
    short: Callable[[str], str] | None = None,
) -> str:
  """Renders a compact Markdown summary of a ``ReadPlan``."""
  fmt = short or (lambda p: p)
  full_n = sum(1 for d in plan.decisions if d.mode == "full")
  delta_n = sum(1 for d in plan.decisions if d.mode == "delta")
  lines = [
      "## Read-Mode & Shard Plan (deterministic)",
      (
          f"- Iteration: {plan.iteration} | Files: {full_n} `full`,"
          f" {delta_n} `delta` | Clean-audit tracking:"
          f" {'on' if plan.clean_audit_tracking else 'off'} | Shards:"
          f" {len(plan.shards)} (design {plan.design_bytes:,} B, budget"
          f" {plan.max_shard_bytes:,} B/shard)"
      ),
  ]
  if plan.design_exceeds_budget:
    lines.append(
        "- **Warning:** `design.md` alone meets or exceeds `max_shard_bytes`;"
        " shards are capped using a fallback file budget of 25% of"
        " `max_shard_bytes`."
    )
  if plan.design_amended:
    req_note = (
        f" ({', '.join(f'`{r}`' for r in plan.amended_requirements)})"
        if plan.amended_requirements
        else ""
    )
    lines.append(
        f"- **Design amended between rounds{req_note}:** keep `delta` files in"
        " delta mode, and also inspect untouched sibling files/methods that"
        " implement or test the amended requirement(s)."
    )
  if plan.decisions:
    lines.extend([
        "",
        "| File | Mode | Read Diff? | File B | Diff B | Enclosing B | Reason |",
        "| :--- | :---: | :---: | ---: | ---: | ---: | :--- |",
    ])
    for d in plan.decisions:
      reason = ", ".join(d.reasons) if d.reasons else "clean_localized_delta"
      lines.append(
          f"| `{fmt(d.path)}` | `{d.mode}` |"
          f" {'yes' if d.attach_diff else 'no'} | {d.file_bytes:,} |"
          f" {d.diff_bytes:,} | {d.enclosing_bytes:,} | `{reason}` |"
      )
  if len(plan.shards) > 1:
    lines.append("")
    lines.append(
        "- **Shard assignments (dispatch one instance per active lens per"
        " non-empty shard):**"
    )
    for s in plan.shards:
      flag = " [oversized single file]" if s.oversized_single_file else ""
      flist = ", ".join(f"`{fmt(p)}`" for p in s.files)
      lines.append(
          f"  - `{s.id}` ({s.total_bytes_with_design:,} B incl. design{flag}):"
          f" {flist}"
      )
  return "\n".join(lines)


def add_read_plan_args(ap: argparse.ArgumentParser) -> None:
  """Registers shared deterministic read-plan and sharding CLI flags."""
  ap.add_argument(
      "--target-file",
      action="append",
      default=[],
      help="Repo-relative file audited in this round (repeatable).",
  )
  ap.add_argument(
      "--new-file",
      action="append",
      default=[],
      help="Repo-relative file with FileStatus=new (repeatable).",
  )
  ap.add_argument(
      "--iteration",
      type=int,
      default=None,
      help=(
          "Audit iteration (1 forces full reads; defaults to 2 for re-audits)."
      ),
  )
  ap.add_argument(
      "--clean-audited",
      action="append",
      default=[],
      help="Repo-relative file with a prior clean full audit (repeatable).",
  )
  ap.add_argument(
      "--clean-audited-file",
      type=Path,
      action="append",
      default=[],
      help="JSON or newline-delimited file of clean full-audited paths.",
  )
  ap.add_argument(
      "--require-clean-audit",
      action="store_true",
      help="Enforce clean-audit tracking even when zero files are clean yet.",
  )
  ap.add_argument(
      "--force-full",
      action="store_true",
      help="Force full reads on all target files (e.g. final full-cut sweep).",
  )
  ap.add_argument(
      "--design-file",
      type=Path,
      default=None,
      help="Path to design.md (counted toward each shard's byte budget).",
  )
  ap.add_argument(
      "--design-amended",
      action="store_true",
      help="Mark that design.md changed between rounds.",
  )
  ap.add_argument(
      "--amended-requirement",
      action="append",
      default=[],
      help="Requirement ID amended between rounds (repeatable).",
  )
  ap.add_argument(
      "--max-shard-bytes",
      type=int,
      default=DEFAULT_MAX_SHARD_BYTES,
      help=(
          "Max total bytes (design + target reads + attached diffs) per shard"
          f" (default: {DEFAULT_MAX_SHARD_BYTES})."
      ),
  )
  ap.add_argument(
      "--out-plan",
      type=Path,
      default=None,
      help="Optional output path for the deterministic JSON read/shard plan.",
  )


def read_plan_requested(args: argparse.Namespace) -> bool:
  """Returns True when any read-plan CLI flag was supplied."""
  return bool(
      args.out_plan is not None
      or args.iteration is not None
      or args.target_file
      or args.new_file
      or args.clean_audited
      or args.clean_audited_file
      or args.require_clean_audit
      or args.force_full
      or args.design_file is not None
      or args.design_amended
      or args.amended_requirement
  )


def resolve_design_bytes(root: Path, design_file: Path | None) -> int:
  """Returns the byte size of ``design_file``, or 0 when omitted."""
  if design_file is None:
    return 0
  cand = design_file if design_file.is_file() else root / design_file
  if cand.is_file():
    return cand.stat().st_size
  raise FileNotFoundError(f"Design file not found: {design_file}")


def build_plan_from_args(
    args: argparse.Namespace,
    root: Path,
    files: Mapping[str, str],
    diffs: Mapping[str, str],
    *,
    extra_enclosing_ranges: (
        Mapping[str, Sequence[tuple[int, int]]] | None
    ) = None,
) -> ReadPlan:
  """Builds a ``ReadPlan`` from parsed CLI arguments."""
  clean = load_clean_audited(
      args.clean_audited,
      args.clean_audited_file,
      require_clean_audit=args.require_clean_audit,
  )
  iteration = args.iteration if args.iteration is not None else 2
  design_bytes = resolve_design_bytes(root, args.design_file)
  targets = args.target_file if args.target_file else None
  return compute_read_plan(
      files,
      diffs,
      target_files=targets,
      iteration=iteration,
      clean_audited=clean,
      new_files=args.new_file,
      force_full=args.force_full,
      design_bytes=design_bytes,
      design_amended=args.design_amended,
      amended_requirements=args.amended_requirement,
      max_shard_bytes=args.max_shard_bytes,
      extra_enclosing_ranges=extra_enclosing_ranges,
  )


def write_read_plan(plan: ReadPlan, out_path: Path) -> None:
  """Writes ``plan`` as formatted UTF-8 JSON to ``out_path``."""
  out_path.parent.mkdir(parents=True, exist_ok=True)
  out_path.write_text(
      json.dumps(plan.to_dict(), indent=2, sort_keys=False) + "\n",
      encoding="utf-8",
  )


def build_diff_index(
    prod_files: Mapping[str, str],
    diffs_by_rel: Mapping[str, str],
    test_files: Mapping[str, str] | None = None,
    read_plan: ReadPlan | None = None,
) -> str:
  """Builds a deterministic, multi-language cross-reference index for re-audits."""
  all_paths = list(prod_files.keys()) + list(diffs_by_rel.keys())
  if read_plan is not None:
    all_paths.extend(d.path for d in read_plan.decisions)
  short = make_shortener(all_paths)
  changed_set = set(diffs_by_rel.keys())

  defs, params_by_name, trees, pattern_lines, tiers = parse_all_defs(prod_files)
  def_headers = {(d[0], d[4], d[2]) for d in defs}
  shell_def_names = {d[2] for d in defs if tiers.get(d[0]) == "pattern:shell"}
  call_sites, kwarg_sites, name_sites = _collect_uses(
      trees, pattern_lines, def_headers, shell_def_names
  )
  defs_by_name = defaultdict(list)
  for d in defs:
    defs_by_name[d[2]].append(d)

  test_text = "\n".join((test_files or {}).values())

  # Parse diffs across all supported languages; track unindexed/deleted files.
  removed_calls = Counter()
  added_calls = Counter()
  removed_kwargs = Counter()
  added_kwargs = Counter()
  removed_from = defaultdict(set)
  added_defs: list[tuple[str, str]] = []
  file_hunks = defaultdict(list)
  changed_ast = []
  changed_pattern = []
  changed_unindexed = []

  for rel, diff in sorted(diffs_by_rel.items()):
    src = prod_files.get(rel, "")
    tier = tiers.get(rel)
    if tier is None:
      lang = detect_language(rel, src)
      tier = (
          "ast"
          if lang == "python"
          else (f"pattern:{lang}" if lang != "other" else "unindexed")
      )
    lang = (
        "python"
        if tier in ("ast", "pattern:python-syntax-fallback")
        else (tier.split(":", 1)[1] if tier.startswith("pattern:") else "other")
    )
    if tier == "ast":
      changed_ast.append(rel)
    elif tier.startswith("pattern:"):
      changed_pattern.append((rel, tier.split(":", 1)[1]))
    else:
      changed_unindexed.append(rel)
      continue

    minus_defs = set()
    plus_defs = set()
    for line in diff.splitlines():
      if line.startswith(("--- ", "+++ ")):
        continue
      hm = _HUNK_RE.match(line)
      if hm:
        st = int(hm.group(1))
        cnt = int(hm.group(2) or "1")
        file_hunks[rel].append((st, st + max(cnt, 1) - 1))
        continue
      if line.startswith("-"):
        body = strip_for_lang(line[1:], lang)
        if lang == "shell":
          for m in _SHELL_CMD_RE.finditer(body):
            c = m.group(1)
            if c in shell_def_names:
              removed_calls[c] += 1
              removed_from[c].add(short(rel))
        else:
          for c in _CALL_RE.findall(body):
            if c not in _CONTROL_KEYWORDS:
              removed_calls[c] += 1
              removed_from[c].add(short(rel))
        if lang == "python":
          for kw in _KWARG_RE.findall(body):
            if re.match(rf"^\s*{re.escape(kw)}\s+=", body):
              continue
            removed_kwargs[kw] += 1
            removed_from[f"kw:{kw}"].add(short(rel))
        for nm in _match_def_line(body, lang):
          minus_defs.add(nm)
      elif line.startswith("+"):
        body = strip_for_lang(line[1:], lang)
        if lang == "shell":
          for m in _SHELL_CMD_RE.finditer(body):
            c = m.group(1)
            if c in shell_def_names:
              added_calls[c] += 1
        else:
          for c in _CALL_RE.findall(body):
            if c not in _CONTROL_KEYWORDS:
              added_calls[c] += 1
        if lang == "python":
          for kw in _KWARG_RE.findall(body):
            if re.match(rf"^\s*{re.escape(kw)}\s+=", body):
              continue
            added_kwargs[kw] += 1
        for nm in _match_def_line(body, lang):
          plus_defs.add(nm)
    for nm in sorted(plus_defs - minus_defs):
      added_defs.append((rel, nm))

  # Section 0: Coverage & safe fallback notice
  n_ast = sum(1 for t in tiers.values() if t == "ast")
  n_pat = sum(1 for t in tiers.values() if t.startswith("pattern:"))
  n_unidx = sum(1 for t in tiers.values() if t == "unindexed")
  cov_rows = [
      (
          f"- Staged production files: {n_ast} AST-indexed (Python), "
          f"{n_pat} pattern-indexed (approximate lexical), "
          f"{n_unidx} unindexed (plain-text fallback)."
      ),
      (
          f"- Changed files: {len(changed_ast)} AST-indexed, "
          f"{len(changed_pattern)} pattern-indexed, "
          f"{len(changed_unindexed)} unindexed."
      ),
  ]
  if changed_pattern:
    pat_list = ", ".join(f"`{short(r)}` ({lg})" for r, lg in changed_pattern)
    cov_rows.append(
        "- Pattern-indexed changed files (approximate; verify callers/imports"
        " directly, especially overloaded methods, re-exports, and macros):"
        f" {pat_list}"
    )
  if changed_unindexed:
    cov_rows.append(
        "- **Unindexed changed files (no symbol parser; read changed files and "
        "check referencing files directly):**"
    )
    for rel in changed_unindexed:
      base = Path(rel).name
      refs = []
      if len(base) >= 3:
        for orel, osrc in sorted(prod_files.items()):
          if orel == rel:
            continue
          for li, ln in enumerate(osrc.splitlines(), 1):
            if base in ln:
              refs.append((orel, li))
      cov_rows.append(
          f"  - `{short(rel)}` (basename mentions in other prod files: "
          f"{_fmt_sites(refs, short, limit=8, changed_set=changed_set)})"
      )

  # Prefix map for shortened paths so readers still get exact paths.
  prefix_map: dict[str, set[str]] = defaultdict(set)
  for rel in sorted(set(all_paths)):
    sh = short(rel)
    if sh != rel and rel.endswith(sh):
      sdir = str(Path(sh).parent)
      fdir = str(Path(rel).parent)
      if sdir != "." and fdir != sdir:
        prefix_map[sdir].add(fdir)
  if prefix_map:
    pm = "; ".join(
        f"`{sd}/` = {', '.join(f'`{fd}/`' for fd in sorted(fds))}"
        for sd, fds in sorted(prefix_map.items())
    )
    cov_rows.append(
        f"- Short-path directory map (relative to workspace root): {pm}"
    )

  # Section 1: Net-removed calls & keyword args still defined in prod
  orphan_rows = []
  low_rows = []
  for sym, rcnt in sorted(removed_calls.items()):
    if rcnt <= added_calls[sym] or sym not in defs_by_name:
      continue
    if sym.startswith("__") and sym.endswith("__"):
      continue
    def_locs = [(d[0], d[4], d[5]) for d in defs_by_name[sym]]
    uses = [
        (r, ln)
        for r, ln in set(name_sites[sym])
        if not any(r == dr and ds <= ln <= de for dr, ds, de in def_locs)
    ]
    def_str = ", ".join(f"{short(dr)}:{ds}-{de}" for dr, ds, de in def_locs[:3])
    approx = any(
        tiers.get(dr, "").startswith("pattern:") for dr, _, _ in def_locs
    )
    approx_tag = " [approx]" if approx else ""
    t_hits = (
        len(re.findall(rf"\b{re.escape(sym)}\b", test_text)) if test_text else 0
    )
    row = (
        f"- `{sym}`{approx_tag} (defined {def_str}; call removed in "
        f"{', '.join(sorted(removed_from[sym]))}): "
        f"{len(uses)} remaining prod ref(s) [{_fmt_sites(uses, short)}]; "
        f"{t_hits} test mention(s)"
    )
    if len(uses) == 0:
      orphan_rows.append(row)
    elif len(uses) <= 3:
      low_rows.append(row)

  for kw, rcnt in sorted(removed_kwargs.items()):
    if rcnt <= added_kwargs[kw] or kw not in params_by_name:
      continue
    pdefs = params_by_name[kw]
    if len(pdefs) > 3:
      continue
    uses = sorted(set(kwarg_sites[kw]))
    def_str = ", ".join(f"{short(r)}:{ln} ({fn})" for r, fn, ln in pdefs)
    t_hits = (
        len(re.findall(rf"\b{re.escape(kw)}\s*=", test_text))
        if test_text
        else 0
    )
    if len(uses) <= 1:
      row = (
          f"- param `{kw}=` (on {def_str}; removed in"
          f" {', '.join(sorted(removed_from[f'kw:{kw}']))}): {len(uses)}"
          f" remaining prod kwarg call(s) [{_fmt_sites(uses, short)}]; {t_hits}"
          " test kwarg mention(s)"
      )
      (orphan_rows if len(uses) == 0 else low_rows).append(row)

  # Section 2: Newly added defs vs sibling defs sharing tokens
  def_toks = {(d[0], d[1], d[4]): _tokens(d[2]) for d in defs}
  df = Counter()
  for ts in def_toks.values():
    for t in ts:
      df[t] += 1
  max_df = max(6, len(defs) // 10)

  sib_rows = []
  for rel, nm in added_defs:
    matches_self = [d for d in defs_by_name.get(nm, []) if d[0] == rel]
    if not matches_self:
      continue
    d_self = matches_self[0]
    ts = {t for t in _tokens(nm) if df[t] <= max_df}
    cands = []
    for d in defs:
      if d[0] == rel:
        continue
      other_ts = def_toks[(d[0], d[1], d[4])]
      shared = sorted(ts & other_ts)
      if len(shared) >= 2 or (len(shared) == 1 and df[shared[0]] <= 6):
        score = sum(1.0 / df[t] for t in shared)
        cands.append((score, len(shared), shared, d))
    cands.sort(key=lambda x: (-x[1], -x[0], x[3][0], x[3][4]))
    top = cands[:3]
    if top:
      sib_str = "; ".join(
          f"{short(d[0])}:{d[4]}-{d[5]} `{d[1]}` (shared: {','.join(sh)})"
          for _, _, sh, d in top
      )
    else:
      sib_str = "no cross-file name-token match (check symbol directory)"
    sib_rows.append(
        f"- `{short(rel)}:{d_self[4]}-{d_self[5]}` `{d_self[6]}` -> {sib_str}"
    )

  # Map each file to its base language for cross-file call filtering.
  file_lang = {}
  for rel, t in tiers.items():
    if t in ("ast", "pattern:python-syntax-fallback"):
      file_lang[rel] = "python"
    elif t.startswith("pattern:"):
      file_lang[rel] = t.split(":", 1)[1]
    else:
      file_lang[rel] = "other"
  files_defining_name = defaultdict(set)
  for d in defs:
    if d[3] == "def":
      files_defining_name[d[2]].add(d[0])

  # Section 3: Modified functions & their external prod callers (unchanged files first)
  added_set = set(added_defs)
  mod_rows = []
  for d in defs:
    rel, qn, nm, kind, st, en, _, _ = d
    if rel not in file_hunks or (rel, nm) in added_set:
      continue
    if not any(hs <= en and he >= st for hs, he in file_hunks[rel]):
      continue
    if kind == "class":
      continue
    src_lang = file_lang.get(rel, "other")
    ext = [
        (r, ln)
        for r, ln in set(call_sites[nm])
        if r != rel
        and file_lang.get(r) == src_lang
        and not (nm in ("main", "init") and r in files_defining_name[nm])
    ]
    same = [
        (r, ln)
        for r, ln in set(call_sites[nm])
        if r == rel and not (st <= ln <= en)
    ]
    if ext or same:
      n_unch = sum(1 for r, _ in ext if r not in changed_set)
      unch_note = f", {n_unch} in unchanged files" if n_unch else ""
      mod_rows.append(
          f"- `{short(rel)}:{st}-{en}` `{qn}`: "
          f"ext callers ({len(ext)}{unch_note}): "
          f"{_fmt_sites(ext, short, 10, changed_set=changed_set)} | "
          f"same-file ({len(same)}): {_fmt_sites(same, short, 6)}"
      )

  # Section 4: Compact symbol directory (top-level defs/classes, file:start-end name)
  dir_lines = []
  by_file = defaultdict(list)
  for d in defs:
    if d[3] in ("def", "class"):
      by_file[d[0]].append(d)
  for rel in sorted(by_file):
    entries = ", ".join(f"{d[2]}:{d[4]}-{d[5]}" for d in by_file[rel])
    dir_lines.append(f"- `{short(rel)}`: {entries}")

  out = [
      "# Deterministic Diff Cross-Reference Index (auto-generated)",
      (
          "Note: Read-only navigation aid computed from the staged production"
          " files and unified diffs. It does not prove a defect—verify each"
          " candidate by reading the cited line ranges. Positional args,"
          " dynamic dispatch, re-exports, macros, and external/CLI callers are"
          " not captured. Callers tagged `[unchanged]` live in files outside"
          " the current diff; inspect them whenever a modified function changes"
          " its contract, return value, error/exception behavior, defaults, or"
          " side effects."
      ),
      "",
      "## 0. Index Coverage & Fallback Notice",
      *cov_rows,
      "",
      *(
          [format_read_plan_markdown(read_plan, short), ""]
          if read_plan is not None
          else []
      ),
      (
          "## 1. Net-Removed Calls & Keyword Args Still Defined in Production "
          f"(0 remaining: {len(orphan_rows)}, 1-3 remaining: {len(low_rows)})"
      ),
      *(orphan_rows or ["- (none with 0 remaining production refs)"]),
      *(["### Low remaining count (1-3):", *low_rows] if low_rows else []),
      "",
      (
          "## 2. Newly Added Functions/Classes & Cross-File Name-Token"
          f" Siblings ({len(sib_rows)})"
      ),
      *(sib_rows or ["- (none)"]),
      "",
      f"## 3. Modified Functions & Production Call Sites ({len(mod_rows)})",
      *(mod_rows or ["- (none)"]),
      "",
      (
          f"## 4. Production Top-Level Symbol Directory ({len(by_file)} indexed"
          " files)"
      ),
      *(dir_lines or ["- (no indexed symbols)"]),
      "",
  ]
  return "\n".join(out)


def split_index_and_symbols(
    full_index: str, symbols_label: str = "symbol_directory.md"
) -> tuple[str, str]:
  """Splits Section 4 out so the main index stays compact for a single read."""
  marker = "## 4. Production Top-Level Symbol Directory"
  pos = full_index.index(marker)
  main = full_index[:pos].rstrip() + (
      "\n\n*(Full per-file top-level symbol directory with line ranges is "
      f"available separately at `{symbols_label}` if needed.)*\n"
  )
  sym = (
      "# Production Top-Level Symbol Directory (auto-generated)\n\n"
      + full_index[pos:]
  )
  return main, sym


def read_text_safe(path: Path) -> str | None:
  """Returns UTF-8 text from ``path``, or ``None`` if unreadable/non-UTF-8."""
  try:
    return path.read_text(encoding="utf-8")
  except (OSError, UnicodeDecodeError):
    return None


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument(
      "--repo-root",
      type=Path,
      required=True,
      help="Root directory matching --prod-file/--test-file and diff paths.",
  )
  ap.add_argument(
      "--prod-file",
      action="append",
      default=[],
      help="Repo-relative production file (repeatable).",
  )
  ap.add_argument(
      "--test-file",
      action="append",
      default=[],
      help="Repo-relative test file (repeatable).",
  )
  ap.add_argument(
      "--diff-file", type=Path, help="Single multi-file unified diff."
  )
  ap.add_argument(
      "--diff-map",
      action="append",
      default=[],
      help="rel_path=diff_path (repeatable).",
  )
  ap.add_argument("--out-index", type=Path, default=None)
  ap.add_argument("--out-symbols", type=Path, default=None)
  add_read_plan_args(ap)
  args = ap.parse_args(argv)
  if args.out_index is None and args.out_plan is None:
    ap.error("at least one of --out-index or --out-plan is required")
  if args.out_symbols is not None and args.out_index is None:
    ap.error("--out-symbols requires --out-index")

  root = args.repo_root.resolve()
  prod_files: dict[str, str] = {}
  for rel in args.prod_file:
    txt = read_text_safe(root / rel)
    if txt is not None:
      prod_files[_normalize_rel_path(rel)] = txt
  for rel in args.target_file:
    norm = _normalize_rel_path(rel)
    if norm not in prod_files:
      txt = read_text_safe(root / rel)
      if txt is not None:
        prod_files[norm] = txt
  test_files: dict[str, str] = {}
  for rel in args.test_file:
    txt = read_text_safe(root / rel)
    if txt is not None:
      test_files[_normalize_rel_path(rel)] = txt

  diffs: dict[str, str] = {}
  if args.diff_file:
    for rel, dtxt in split_unified_diff(
        args.diff_file.read_text(encoding="utf-8")
    ).items():
      diffs[_normalize_rel_path(rel)] = dtxt
  for item in args.diff_map:
    rel, dp = item.split("=", 1)
    diffs[_normalize_rel_path(rel)] = Path(dp).read_text(encoding="utf-8")

  plan = (
      build_plan_from_args(args, root, prod_files, diffs)
      if read_plan_requested(args)
      else None
  )
  if plan is not None and args.out_plan is not None:
    write_read_plan(plan, args.out_plan)

  if args.out_index is not None:
    full = build_diff_index(prod_files, diffs, test_files, read_plan=plan)
    args.out_index.parent.mkdir(parents=True, exist_ok=True)
    if args.out_symbols is not None:
      idx_main, sym = split_index_and_symbols(full, str(args.out_symbols))
      args.out_index.write_text(idx_main, encoding="utf-8")
      args.out_symbols.parent.mkdir(parents=True, exist_ok=True)
      args.out_symbols.write_text(sym, encoding="utf-8")
    else:
      args.out_index.write_text(full, encoding="utf-8")
  return 0


if __name__ == "__main__":
  sys.exit(main())
