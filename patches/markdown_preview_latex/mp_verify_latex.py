#!/usr/bin/env python3
"""Offline verification probe for patched Sublime Text MarkdownPreview LaTeX support.

Does not require a running Sublime Text instance.
"""
from __future__ import annotations

import importlib
import json
import os
import py_compile
import re
import sys
import urllib.request
from pathlib import Path

DEFAULT_TARGET = os.path.expandvars(
    r"%APPDATA%\Sublime Text\Packages\MarkdownPreview"
)
DEFAULT_LIB = os.path.expandvars(
    r"%APPDATA%\Sublime Text\Lib\python314"
)
MATHJAX_CDN = "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"


def strip_json_comments(text: str) -> str:
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        else:
            if ch == '"':
                in_str = True
                out.append(ch)
                i += 1
            elif text.startswith("//", i):
                nl = text.find("\n", i)
                i = n if nl == -1 else nl
            elif text.startswith("/*", i):
                end = text.find("*/", i + 2)
                i = n if end == -1 else end + 2
            else:
                out.append(ch)
                i += 1
    return "".join(out)


def extended_decode(d: dict) -> object:
    if "!!python/name" in d:
        parts = d["!!python/name"].split(".")
        return getattr(importlib.import_module(".".join(parts[:-1])), parts[-1])
    return d


def load_preprocess(py_path: Path):
    lines = py_path.read_text(encoding="utf-8").splitlines()
    i1 = next(i for i, l in enumerate(lines) if l.startswith("_MATH_ENVS = ("))
    i2 = next(i for i, l in enumerate(lines) if l.startswith("class MarkdownCompiler("))
    i3 = next(i for i, l in enumerate(lines[i2:], i2) if l.startswith("    def parser_specific_preprocess("))
    i4 = next(i for i, l in enumerate(lines[i3:], i3) if l.startswith("    def set_highlight("))
    ns = {"re": re}
    exec("\n".join(lines[i1:i2]), ns)
    exec("class _Dummy:\n" + "\n".join(lines[i3:i4]), ns)
    return ns["_Dummy"]().parser_specific_preprocess


def main() -> int:
    target = Path(os.environ.get("MP_TARGET", DEFAULT_TARGET))
    lib_dir = Path(os.environ.get("MP_LIB", DEFAULT_LIB))
    if str(lib_dir) not in sys.path:
        sys.path.insert(0, str(lib_dir))

    import markdown

    checks = []

    # 1. Required files exist
    for rel in (
        "MarkdownPreview.sublime-settings",
        "markdown_preview.py",
        "js/math_config.js",
        "js/katex_config.js",
    ):
        p = target / rel
        assert p.is_file(), f"Missing patched file: {p}"
    checks.append("PASS files_present")

    # 2. Python syntax compile
    py_path = target / "markdown_preview.py"
    py_compile.compile(str(py_path), doraise=True)
    checks.append("PASS py_compile")

    # 3. Settings parse + extension decoding
    settings_raw = (target / "MarkdownPreview.sublime-settings").read_text(encoding="utf-8")
    cfg = json.loads(strip_json_comments(settings_raw), object_hook=extended_decode)
    names, ext_configs = [], {}
    for entry in cfg["markdown_extensions"]:
        if isinstance(entry, str):
            names.append(entry)
            ext_configs[entry] = {}
        elif isinstance(entry, dict):
            k, v = next(iter(entry.items()))
            names.append(k)
            ext_configs[k] = v or {}
    assert "pymdownx.arithmatex" in names, "pymdownx.arithmatex missing"
    assert ext_configs["pymdownx.arithmatex"].get("generic") is True, "arithmatex generic must be True"
    fences = ext_configs["pymdownx.superfences"]["custom_fences"]
    assert any(f.get("name") == "math" and callable(f.get("format")) for f in fences), "math fence missing"
    checks.append("PASS settings_extensions")

    # 4. Preprocess + markdown conversion assertions
    preprocess = load_preprocess(py_path)
    sample = r"""
Inline $E = mc^2$ and \(\frac{\pi}{2}\) and $a < b & c > d$.
Currency $10 and $20 stay plain text.

No-blank block:
$$
\begin{aligned}
a &= b \\
c &< d
\end{aligned}
$$
After.

Blank inside block:
$$
x = 1

y = 2
$$

Single-line no-blank:
$$a^2 + b^2 = c^2$$
Next.

Bracket no-blank:
\[\int_0^1 f(t)\,dt\]
Next.

Align no-blank:
\begin{align}
x &= 1 \\
y &= 2
\end{align}
Next.

```math
\sum_{i=1}^n i = \frac{n(n+1)}{2}
```

Inline code `$not_math$` and `$$not_math$$`.

```python
x = "$$not_math$$"
```

> Quote:
> $$
> \alpha + \beta = \gamma
> $$
> End.
"""
    html = markdown.markdown(preprocess(sample), extensions=names, extension_configs=ext_configs)

    assert '<span class="arithmatex">\\(E = mc^2\\)</span>' in html
    assert '<span class="arithmatex">\\(\\frac{\\pi}{2}\\)</span>' in html
    assert '<span class="arithmatex">\\(a &lt; b &amp; c &gt; d\\)</span>' in html
    assert "Currency $10 and $20 stay plain text." in html
    assert '<div class="arithmatex">\\[a^2 + b^2 = c^2\\]</div>' in html
    assert '<div class="arithmatex">\\[\\int_0^1 f(t)\\,dt\\]</div>' in html
    assert '<div class="arithmatex">\\[\\begin{align}' in html
    assert '<div class="arithmatex">\\[\n\\sum_{i=1}^n i' in html
    assert '<code>$not_math$</code>' in html
    assert '<code>$$not_math$$</code>' in html
    assert '<blockquote>\n<p>Quote:</p>\n<div class="arithmatex">' in html
    assert '$<span class="arithmatex">' not in html
    checks.append("PASS markdown_render_13_cases")

    # 5. JS config assertions
    math_js = (target / "js/math_config.js").read_text(encoding="utf-8")
    assert "window.MathJax" in math_js
    assert "arithmatex|js-inline-math|js-display-math" in math_js
    katex_js = (target / "js/katex_config.js").read_text(encoding="utf-8")
    assert katex_js.index("startsWith('$$')") < katex_js.index("startsWith('$')")
    assert "tex.slice(1, -1)" in katex_js
    checks.append("PASS js_configs")

    # 6. Optional CDN connectivity check (skip if MP_SKIP_NETWORK=1)
    if os.environ.get("MP_SKIP_NETWORK") != "1":
        status = urllib.request.urlopen(MATHJAX_CDN, timeout=10).status
        assert status == 200, f"Unexpected HTTP status {status}"
        checks.append("PASS cdn_http_200")

    for line in checks:
        print(line)
    print(f"ALL {len(checks)} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
