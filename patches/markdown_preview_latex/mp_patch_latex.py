#!/usr/bin/env python3
"""Idempotent LaTeX math patcher for Sublime Text MarkdownPreview.

Creates/updates override files under %APPDATA%\\Sublime Text\\Packages\\MarkdownPreview
from %APPDATA%\\Sublime Text\\Installed Packages\\MarkdownPreview.sublime-package
without modifying the upstream .sublime-package archive.

Usage:
    python mp_patch_latex.py           # Apply patch (idempotent)
    python mp_patch_latex.py --check   # Dry-run check
    python mp_patch_latex.py --revert  # Remove the 4 override files (restore from .bak if present)
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import zipfile
from pathlib import Path

DEFAULT_ARCHIVE = os.path.expandvars(
    r"%APPDATA%\Sublime Text\Installed Packages\MarkdownPreview.sublime-package"
)
DEFAULT_TARGET = os.path.expandvars(
    r"%APPDATA%\Sublime Text\Packages\MarkdownPreview"
)
SCRIPT_DIR = Path(__file__).resolve().parent

SETTINGS_OLD = """\
                    {
                        "name": "mermaid",
                        "class": "mermaid",
                        "format": {"!!python/name": "pymdownx.superfences.fence_code_format"}
                    }
                ]
            }
        },"""

SETTINGS_NEW = """\
                    {
                        "name": "mermaid",
                        "class": "mermaid",
                        "format": {"!!python/name": "pymdownx.superfences.fence_code_format"}
                    },
                    {
                        "name": "math",
                        "class": "arithmatex",
                        "format": {"!!python/name": "pymdownx.arithmatex._fence_generic_format"}
                    }
                ]
            }
        },
        {
            "pymdownx.arithmatex": {
                "generic": true
            }
        },"""

GITHUB_OLD = """\
class GithubCompiler(OnlineCompiler):
    \"\"\"GitHub compiler.\"\"\"

    default_css = ["res://MarkdownPreview/css/github.css"]
    compiler_name = "github\""""

GITHUB_NEW = """\
class GithubCompiler(OnlineCompiler):
    \"\"\"GitHub compiler.\"\"\"

    default_css = ["res://MarkdownPreview/css/github.css"]
    default_js = [
        "res://MarkdownPreview/js/math_config.js",
        "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"
    ]
    compiler_name = "github\""""

MARKDOWN_OLD = """\
class MarkdownCompiler(Compiler):
    \"\"\"Python Markdown compiler.\"\"\"

    compiler_name = "markdown"
    default_css = ["res://MarkdownPreview/css/markdown.css"]"""

MARKDOWN_NEW = """\
_MATH_ENVS = (
    'equation', 'equation*', 'align', 'align*', 'aligned', 'alignedat',
    'gather', 'gather*', 'gathered', 'multline', 'multline*',
    'eqnarray', 'eqnarray*', 'split', 'cases', 'dcases', 'rcases',
    'matrix', 'pmatrix', 'bmatrix', 'Bmatrix', 'vmatrix', 'Vmatrix',
    'smallmatrix', 'array', 'alignat', 'alignat*', 'flalign', 'flalign*',
    'subequations'
)
_RE_BQ = re.compile(r'^([ \\t]*(?:>[ \\t]?)*)(.*)$')
_RE_FENCE_OPEN = re.compile(r'^[ ]{0,3}(`{3,}|~{3,})(.*)$')
_RE_BEGIN_MATH = re.compile(
    r'^[ \\t]*\\\\begin\\{(' + '|'.join(re.escape(e) for e in _MATH_ENVS) + r')\\}(.*)$'
)


def _split_inline_double_dollar(line, bq_prefix):
    \"\"\"Split unescaped $$...$$ outside inline code spans into separate display-math blocks.\"\"\"
    out = []
    i = 0
    n = len(line)
    buf = []
    while i < n:
        ch = line[i]
        if ch == '`':
            j = i
            while j < n and line[j] == '`':
                j += 1
            tick_len = j - i
            close = line.find('`' * tick_len, j)
            if close != -1:
                buf.append(line[i:close + tick_len])
                i = close + tick_len
                continue
            buf.append(line[i:j])
            i = j
            continue
        if ch == '\\\\' and i + 1 < n:
            buf.append(line[i:i + 2])
            i += 2
            continue
        if line.startswith('$$', i):
            k = i + 2
            found = -1
            while k < n:
                if line[k] == '\\\\' and k + 1 < n:
                    k += 2
                    continue
                if line.startswith('$$', k):
                    found = k
                    break
                k += 1
            if found != -1:
                before = ''.join(buf).strip()
                math_block = line[i:found + 2]
                if before:
                    out.append(bq_prefix + before)
                    out.append(bq_prefix.rstrip())
                out.append(bq_prefix + math_block)
                buf = []
                i = found + 2
                if line[i:].strip():
                    out.append(bq_prefix.rstrip())
                continue
        buf.append(ch)
        i += 1
    rem = ''.join(buf).strip()
    if rem:
        out.append(bq_prefix + rem)
    elif not out:
        out.append(bq_prefix + line)
    return out


class MarkdownCompiler(Compiler):
    \"\"\"Python Markdown compiler.\"\"\"

    compiler_name = "markdown"
    default_css = ["res://MarkdownPreview/css/markdown.css"]
    default_js = [
        "res://MarkdownPreview/js/math_config.js",
        "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"
    ]

    def parser_specific_preprocess(self, text):
        \"\"\"Normalize display math delimiters so pymdownx.arithmatex recognizes them reliably.\"\"\"
        lines = text.split('\\n')
        out = []
        fence_char = None
        fence_len = 0
        fence_bq = ''
        math_mode = None
        math_bq = ''

        def ensure_blank_before(bq):
            if out and out[-1].strip() not in ('', bq.rstrip()):
                out.append(bq.rstrip())

        def ensure_blank_after(idx, bq):
            if idx + 1 < len(lines):
                next_m = _RE_BQ.match(lines[idx + 1])
                next_rest = next_m.group(2) if next_m else lines[idx + 1]
                if next_rest.strip() != '':
                    out.append(bq.rstrip())

        for idx, raw_line in enumerate(lines):
            m_bq = _RE_BQ.match(raw_line)
            bq = m_bq.group(1) if m_bq else ''
            rest = m_bq.group(2) if m_bq else raw_line

            if fence_char is not None:
                out.append(raw_line)
                if bq == fence_bq:
                    stripped = rest.strip()
                    if stripped and all(c == fence_char for c in stripped) and len(stripped) >= fence_len:
                        fence_char = None
                        fence_len = 0
                        fence_bq = ''
                continue

            if math_mode is not None:
                if rest.strip() == '':
                    # Keep blank lines inside display math from splitting the Python-Markdown block.
                    out.append(bq + '%')
                    continue
                out.append(raw_line)
                stripped = rest.strip()
                closed = (
                    (math_mode == '$$' and stripped.endswith('$$') and not stripped.endswith('\\\\$$')) or
                    (math_mode == '\\\\]' and stripped.endswith('\\\\]')) or
                    (math_mode.startswith('\\\\end{') and math_mode in stripped)
                )
                if closed:
                    ensure_blank_after(idx, math_bq)
                    math_mode = None
                    math_bq = ''
                continue

            m_fence = _RE_FENCE_OPEN.match(rest)
            if m_fence:
                marker = m_fence.group(1)
                info = m_fence.group(2)
                if not (marker[0] == '`' and '`' in info):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    fence_bq = bq
                    out.append(raw_line)
                    continue

            stripped = rest.strip()

            if stripped.startswith('$$'):
                ensure_blank_before(bq)
                out.append(raw_line)
                if len(stripped) >= 4 and stripped.endswith('$$') and not stripped.endswith('\\\\$$'):
                    ensure_blank_after(idx, bq)
                else:
                    math_mode = '$$'
                    math_bq = bq
                continue

            if stripped.startswith('\\\\['):
                ensure_blank_before(bq)
                out.append(raw_line)
                if stripped.endswith('\\\\]'):
                    ensure_blank_after(idx, bq)
                else:
                    math_mode = '\\\\]'
                    math_bq = bq
                continue

            m_begin = _RE_BEGIN_MATH.match(rest)
            if m_begin:
                end_tag = '\\\\end{' + m_begin.group(1) + '}'
                ensure_blank_before(bq)
                out.append(raw_line)
                if end_tag in m_begin.group(2):
                    ensure_blank_after(idx, bq)
                else:
                    math_mode = end_tag
                    math_bq = bq
                continue

            if '$$' in rest:
                split_lines = _split_inline_double_dollar(rest, bq)
                if len(split_lines) > 1 or (split_lines and split_lines[0].strip().startswith('$$')):
                    if split_lines[0].strip().startswith('$$'):
                        ensure_blank_before(bq)
                    out.extend(split_lines)
                    if split_lines[-1].strip().endswith('$$'):
                        ensure_blank_after(idx, bq)
                    continue

            out.append(raw_line)

        return '\\n'.join(out)"""

MANAGED_FILES = [
    "MarkdownPreview.sublime-settings",
    "markdown_preview.py",
    "js/math_config.js",
    "js/katex_config.js",
]


def _normalize_nl(data: bytes) -> str:
    return data.decode("utf-8").replace("\r\n", "\n")


def _read_source_text(target_dir: Path, archive_path: Path, rel: str) -> str:
    dest = target_dir / rel
    if dest.is_file():
        return _normalize_nl(dest.read_bytes())
    if not archive_path.is_file():
        raise FileNotFoundError(f"Neither {dest} nor {archive_path} exists")
    with zipfile.ZipFile(archive_path, "r") as zf:
        return _normalize_nl(zf.read(rel))


def _patch_hunks(text: str, hunks: list[tuple[str, str, str]], rel: str) -> tuple[str, bool]:
    changed = False
    for name, old, new in hunks:
        if new in text:
            continue
        count = text.count(old)
        if count != 1:
            raise RuntimeError(f"[{rel}] hunk '{name}' expected 1 match, got {count}")
        text = text.replace(old, new, 1)
        changed = True
    return text, changed


def _write_if_changed(dest: Path, content: str, check_only: bool) -> str:
    encoded = content.encode("utf-8")
    if dest.is_file() and _normalize_nl(dest.read_bytes()) == content:
        return "SKIP"
    if check_only:
        return "WOULD_PATCH"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        bak = dest.with_suffix(dest.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(dest, bak)
    dest.write_bytes(encoded)
    return "PATCHED"


def apply_patch(archive_path: Path, target_dir: Path, check_only: bool) -> int:
    # 1. MarkdownPreview.sublime-settings
    settings_src = _read_source_text(target_dir, archive_path, "MarkdownPreview.sublime-settings")
    settings_patched, _ = _patch_hunks(
        settings_src,
        [("arithmatex+superfences", SETTINGS_OLD, SETTINGS_NEW)],
        "MarkdownPreview.sublime-settings",
    )
    print(f"MarkdownPreview.sublime-settings: {_write_if_changed(target_dir / 'MarkdownPreview.sublime-settings', settings_patched, check_only)}")

    # 2. markdown_preview.py
    py_src = _read_source_text(target_dir, archive_path, "markdown_preview.py")
    py_patched, _ = _patch_hunks(
        py_src,
        [
            ("github_default_js", GITHUB_OLD, GITHUB_NEW),
            ("markdown_math_preprocess_and_js", MARKDOWN_OLD, MARKDOWN_NEW),
        ],
        "markdown_preview.py",
    )
    print(f"markdown_preview.py: {_write_if_changed(target_dir / 'markdown_preview.py', py_patched, check_only)}")

    # 3. js/math_config.js and js/katex_config.js
    for rel in ("js/math_config.js", "js/katex_config.js"):
        src_file = SCRIPT_DIR / "files" / rel
        content = _normalize_nl(src_file.read_bytes())
        print(f"{rel}: {_write_if_changed(target_dir / rel, content, check_only)}")

    return 0


def revert_patch(target_dir: Path) -> int:
    for rel in MANAGED_FILES:
        dest = target_dir / rel
        bak = dest.with_suffix(dest.suffix + ".bak")
        if bak.is_file():
            shutil.move(str(bak), str(dest))
            print(f"{rel}: RESTORED from .bak")
        elif dest.is_file():
            dest.unlink()
            print(f"{rel}: REMOVED")
        else:
            print(f"{rel}: ABSENT")
    # Clean empty directories if we created them
    for sub in ("js", "."):
        d = target_dir / sub if sub != "." else target_dir
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch Sublime Text MarkdownPreview for LaTeX math.")
    parser.add_argument("--check", action="store_true", help="Dry-run without writing files")
    parser.add_argument("--revert", action="store_true", help="Remove patched override files")
    args = parser.parse_args()

    archive_path = Path(os.environ.get("MP_ARCHIVE", DEFAULT_ARCHIVE))
    target_dir = Path(os.environ.get("MP_TARGET", DEFAULT_TARGET))

    if args.revert:
        return revert_patch(target_dir)
    return apply_patch(archive_path, target_dir, args.check)


if __name__ == "__main__":
    sys.exit(main())
