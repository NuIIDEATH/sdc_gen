"""Offline converter for legacy third-party RAW_IP SDCs without hierarchy variables."""

from __future__ import annotations

import re
from pathlib import Path

from .model import hier_prefix

_DANGEROUS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("get_ports", re.compile(r"\bget_ports\b")),
    ("all_inputs", re.compile(r"\ball_inputs\b")),
    ("all_outputs", re.compile(r"\ball_outputs\b")),
    ("all_clocks", re.compile(r"\ball_clocks\b")),
    ("all_registers", re.compile(r"\ball_registers\b")),
    ("set_input_delay", re.compile(r"\bset_input_delay\b")),
    ("set_output_delay", re.compile(r"\bset_output_delay\b")),
    ("set_driving_cell", re.compile(r"\bset_driving_cell\b")),
    ("set_load", re.compile(r"\bset_load\b")),
    ("set_clock_groups", re.compile(r"\bset_clock_groups\b")),
    ("current_instance", re.compile(r"\bcurrent_instance\b")),
    ("foreach_in_collection", re.compile(r"\bforeach_in_collection\b")),
    ("create_clock", re.compile(r"\bcreate_clock\b")),
]

_GET_OBJ_START_RE = re.compile(r"\[(?:get_pins|get_cells|get_nets)\b")


def _rewrite_get_calls_balanced(line: str, hp: str) -> str:
    """Rewrite [get_pins|get_cells|get_nets ...] with balanced bracket matching (safe for bus [0])."""
    if not hp:
        return line
    out: list[str] = []
    pos = 0
    n = len(line)
    while pos < n:
        m = _GET_OBJ_START_RE.search(line, pos)
        if not m:
            out.append(line[pos:])
            break
        out.append(line[pos : m.start()])
        # Scan forward to matching ']' respecting quotes, braces, escapes, and nested [...]
        depth = 0
        in_quote = False
        brace_depth = 0
        i = m.start()
        end_idx = -1
        while i < n:
            ch = line[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"' and brace_depth == 0:
                in_quote = not in_quote
            elif not in_quote:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}" and brace_depth > 0:
                    brace_depth -= 1
                elif brace_depth == 0:
                    if ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                        if depth == 0:
                            end_idx = i
                            break
            i += 1
        if end_idx < 0:
            out.append(line[m.start() :])
            break
        head = line[m.start() : m.end()]
        body = line[m.end() : end_idx]
        out.append(_prefix_get_body(head, body, hp))
        pos = end_idx + 1
    return "".join(out)


def _escape_unescaped_brackets(s: str) -> str:
    s = re.sub(r"(?<!\\)\[", r"\[", s)
    s = re.sub(r"(?<!\\)\]", r"\]", s)
    return s


def _tokenize_tcl_args(s: str) -> list[str]:
    """Tokenize Tcl command arguments respecting quotes, braces, nested [...], and escapes."""
    tokens: list[str] = []
    n = len(s)
    i = 0
    while i < n:
        while i < n and s[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        ch = s[i]
        if ch == '"':
            i += 1
            while i < n:
                if s[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if s[i] == '"':
                    i += 1
                    break
                i += 1
            tokens.append(s[start:i])
        elif ch == "{":
            depth = 1
            i += 1
            while i < n and depth > 0:
                if s[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if s[i] == "{":
                    depth += 1
                elif s[i] == "}":
                    depth -= 1
                i += 1
            tokens.append(s[start:i])
        elif ch == "[":
            depth = 1
            in_q = False
            b_depth = 0
            i += 1
            while i < n and depth > 0:
                if s[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if s[i] == '"' and b_depth == 0:
                    in_q = not in_q
                elif not in_q:
                    if s[i] == "{":
                        b_depth += 1
                    elif s[i] == "}" and b_depth > 0:
                        b_depth -= 1
                    elif b_depth == 0:
                        if s[i] == "[":
                            depth += 1
                        elif s[i] == "]":
                            depth -= 1
                i += 1
            tokens.append(s[start:i])
        else:
            while i < n and not s[i].isspace():
                if s[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
            tokens.append(s[start:i])
    return tokens


def _prefix_path_token(tok: str, hp: str) -> str:
    """Prefix a single Tcl path token (stripping quotes/braces and escaping bus brackets)."""
    inner = tok
    was_quoted = len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"'
    was_braced = len(tok) >= 2 and tok[0] == "{" and tok[-1] == "}"
    if was_quoted or was_braced:
        inner = tok[1:-1]
    if inner.startswith(("$", "[", hp)) or inner == "*":
        return tok
    prefixed = _escape_unescaped_brackets(f"{hp}{inner.lstrip('/')}")
    return f'"{prefixed}"'


def _prefix_get_body(head: str, body: str, hp: str) -> str:
    tokens = _tokenize_tcl_args(body)
    new_tokens: list[str] = []
    skip_next = False
    for tok in tokens:
        if skip_next:
            # Recurse into nested [get_* ...] passed to -of_objects
            if tok.startswith("[") and tok.endswith("]"):
                new_tokens.append(_rewrite_get_calls_balanced(tok, hp))
            else:
                new_tokens.append(tok)
            skip_next = False
            continue
        if tok.startswith("-"):
            new_tokens.append(tok)
            if tok in ("-of_objects", "-filter"):
                skip_next = True
            continue
        if tok.startswith("[") and tok.endswith("]"):
            inner_cmd = tok[1:-1].strip()
            sub_toks = _tokenize_tcl_args(inner_cmd)
            if sub_toks and sub_toks[0] == "list":
                prefixed_items = [_prefix_path_token(el, hp) for el in sub_toks[1:]]
                new_tokens.append(f"[list {' '.join(prefixed_items)}]")
            else:
                new_tokens.append(_rewrite_get_calls_balanced(tok, hp))
            continue
        new_tokens.append(_prefix_path_token(tok, hp))
    return f"{head} {' '.join(new_tokens)}]"


def import_raw_sdc(
    src_path: Path,
    hier: str,
    out_path: Path | None = None,
) -> tuple[str, int]:
    """Rewrite relative get_pins/get_cells/get_nets with <hier>/ and flag dangerous lines."""
    src = Path(src_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Raw SDC file not found: {src}")
    hp = hier_prefix(hier)
    raw_lines = src.read_text(encoding="utf-8").splitlines()
    out_lines: list[str] = [
        f"# Converted by soc_sdc import-raw-sdc from {src.name} (hier={hier or '<root>'})",
        "# Remove all '# FIXME_REVIEW' lines after manual signoff review.",
        "",
    ]
    fixme_count = 0

    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue

        reasons = [name for name, pat in _DANGEROUS_PATTERNS if pat.search(line)]
        if reasons:
            fixme_count += 1
            out_lines.append(f"# FIXME_REVIEW [{', '.join(reasons)}]")

        rewritten = _rewrite_get_calls_balanced(line, hp)
        out_lines.append(rewritten)

    content = "\n".join(out_lines) + "\n"
    if out_path is not None:
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(content, encoding="utf-8")
    return content, fixme_count
