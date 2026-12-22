# Sublime Text MarkdownPreview 浏览器预览渲染 LaTeX 数学公式

> 面向 agent 的操作与排障手册。解决 Sublime Text 4 的 `MarkdownPreview` 插件（实测 **3.2.0**）在浏览器预览时无法渲染 `$...$`、`$$...$$`、`\(...\)`、`\[...\]`、`\begin{align}...\end{align}` 及 ```` ```math ```` 公式的问题。
>
> 配套补丁包：`patches/markdown_preview_latex/`（含幂等脚本 `mp_patch_latex.py` 与离线验证探针 `mp_verify_latex.py`）。
>
> 实测环境：Windows / Sublime Text 4 build 4215（插件宿主 Python 3.14）/ `MarkdownPreview` 3.2.0 / `python-markdown` 3.11.4 / `pymdown_extensions` 14.0.1。

---

## 0. 症状与根因对照

| # | 症状 | 根因 | 章节 |
|---|---|---|---|
| 1 | `$x_1 + x_2$`、`$$...$$` 原样输出，且下标 `_` 被解析成 `<em>`、双反斜杠 `\\` 变成 `\` | 默认 `markdown_extensions` 未启用 `pymdownx.arithmatex` | §2.1 |
| 2 | 启用 `arithmatex` 后浏览器里仍显示 `\(...\)`、`\[...\]` 原文 | `MarkdownCompiler.default_js` 为空，未加载任何数学引擎；且自带 `js/math_config.js` 是过时的 MathJax v2 (`MathJax.Hub.Config`)，未附带 CDN 脚本 | §2.2 §2.3 |
| 3 | `$$...$$`、`\[...\]`、`\begin{align}...\end{align}` 紧跟正文无空行时整块失效；单行 `$$x$$` 无空行时变成 `$<span class="arithmatex">\(x\)</span>$`；块内含空行时被拆断 | Python-Markdown 的 `BlockParser` 以空行分段，`BlockArithmatexProcessor` 只匹配独立块，紧贴正文或块内有空行时失配 | §2.2 |
| 4 | ```` ```math ```` 围栏代码块显示成普通代码而非公式；按 `pymdownx` 文档填 `arithmatex_fenced_format` 静默失效 | 默认 `superfences` 缺少 `math` 自定义围栏；且 `arithmatex_fenced_format(**kwargs)` 是工厂函数，需在 `!!python/name` 中直接指向 `_fence_generic_format` | §2.1 |
| 5 | 选 `github` 解析器（`gfm` 模式）预览时 `<math-renderer>` 仍显示原始 `$...$` / `$$...$$` | `GithubCompiler.default_js` 为空，且未把 `js-inline-math` / `js-display-math` 纳入 MathJax 处理类 | §2.2 §2.3 |
| 6 | 若改用内置 `js/katex_config.js`，`$$...$$` 被渲染成行内公式、`$x$` 变空、一个公式写错导致整页后续公式全部停渲染 | 原 `katex_config.js` 先判断 `startsWith('$')` 抢走了 `$$` 分支，且对 `$...$` 错用了 `slice(2, -2)`、未传 `throwOnError: false` | §2.4 |

---

## 1. 环境探测（先跑，确认包与依赖位置）

```powershell
# 1. 确认 MarkdownPreview 包与用户配置现状
Get-ChildItem "$env:APPDATA\Sublime Text\Installed Packages\MarkdownPreview.sublime-package" -ErrorAction SilentlyContinue |
  Select-Object FullName, Length
Get-ChildItem "$env:APPDATA\Sublime Text\Packages\MarkdownPreview" -ErrorAction SilentlyContinue |
  Select-Object FullName
Test-Path "$env:APPDATA\Sublime Text\Packages\User\MarkdownPreview.sublime-settings"

# 2. 确认插件版号与 pymdownx.arithmatex 是否存在
python -c "
import zipfile, os, sys
p = os.path.expandvars(r'%APPDATA%\Sublime Text\Installed Packages\MarkdownPreview.sublime-package')
print('meta:', zipfile.ZipFile(p).read('package-metadata.json').decode('utf-8'))
sys.path.insert(0, os.path.expandvars(r'%APPDATA%\Sublime Text\Lib\python314'))
import markdown, pymdownx.arithmatex
print('markdown:', markdown.__version__, 'arithmatex:', pymdownx.arithmatex.__file__)
"

# 3. 检查 MathJax v3 CDN 连通性（期望 200）
python -c "import urllib.request; print('cdn:', urllib.request.urlopen('https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js', timeout=10).status)"
```

> **关于覆盖目录**：Sublime Text 优先加载 `%APPDATA%\Sublime Text\Packages\MarkdownPreview\` 下的同名文件，再回退到 `Installed Packages\MarkdownPreview.sublime-package`。把补丁放在 `Packages\MarkdownPreview\` 不会破坏原始 `.sublime-package` 归档，也便于回滚或复原。

---

## 2. 补丁原理与 4 处修改

### 2.1 `MarkdownPreview.sublime-settings`：启用 `arithmatex` 与 `math` 围栏

在默认扩展列表中增加：

1. 在 `pymdownx.superfences` → `custom_fences` 末尾追加：
   ```json
   {
       "name": "math",
       "class": "arithmatex",
       "format": {"!!python/name": "pymdownx.arithmatex._fence_generic_format"}
   }
   ```
   > **踩坑说明**：`pymdownx.arithmatex.arithmatex_fenced_format` 在 `pymdownx` 14.0.1 中是返回 `partial(_fence_generic_format, ...)` 的**工厂函数**，signature 为 `(**kwargs)`。如果直接放进 `!!python/name`，`superfences` 调用时会触发 `TypeError` 被静默吞掉并退回普通 `<code>`；必须直接引用 `_fence_generic_format`。

2. 在 `markdown_extensions` 中启用通用模式 `arithmatex`：
   ```json
   {
       "pymdownx.arithmatex": {
           "generic": true
       }
   }
   ```
   使用 `"generic": true` 后，行内公式输出 `<span class="arithmatex">\(...\)</span>`，块级公式输出 `<div class="arithmatex">\[...\]</div>`（同时兼容 MathJax v3 与 KaTeX）。

### 2.2 `markdown_preview.py`：默认加载 MathJax v3 + 显示公式块预处理

1. 为 `GithubCompiler` 与 `MarkdownCompiler` 补充 `default_js`：
   ```python
   default_js = [
       "res://MarkdownPreview/js/math_config.js",
       "https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"
   ]
   ```
   `res://MarkdownPreview/js/math_config.js` 会内联在 `<script>` 中先于 MathJax CDN 脚本执行，保证 `window.MathJax` 在加载前就位。

2. 在 `MarkdownCompiler.parser_specific_preprocess(self, text)` 中对显示公式做轻量正则/状态机规范化：
   - 自动识别紧接在正文前后的独立块级公式：`$$...$$`、`\[...\]`、`\begin{equation|align|gather|cases|bmatrix|...}...\end{...}`，若前后缺空行则自动补齐（保留多级引用块前缀 `> `，不打断 blockquote）。
   - 若块级公式内部出现空行，替换为 TeX 注释行 `%`，防止 Python-Markdown 按 `\n\n` 把公式拆成两段。
   - 若行内文字夹带了 `$$...$$`（如 `正文 $$E=mc^2$$ 后文`），且不在反引号行内代码 `` `...` `` 中，自动拆成独立显示公式块，避免 `InlineArithmatexPattern` 留下多余 `$`。
   - 完整跳过 ```` ``` ```` / `~~~` 围栏代码块，不改动代码示例中的 `$`。

### 2.3 `js/math_config.js`：升级为 MathJax v3 配置

```javascript
window.MathJax = {
  tex: {
    inlineMath: [['\\(', '\\)'], ['$', '$']],
    displayMath: [['\\[', '\\]'], ['$$', '$$']],
    processEscapes: true,
    processEnvironments: true,
    tags: 'ams'
  },
  options: {
    ignoreHtmlClass: '.*',
    processHtmlClass: 'arithmatex|js-inline-math|js-display-math'
  },
  chtml: {
    displayAlign: 'center'
  }
};
```

- `ignoreHtmlClass: '.*'` + `processHtmlClass: 'arithmatex|js-inline-math|js-display-math'` 配合使用，使得正文里类似 `It costs $10 and $20.` 的货币金额不会被 MathJax 误伤，同时兼容 `markdown` 解析器（`.arithmatex`）与 GitHub API `gfm` 模式（`<math-renderer class="js-inline-math|js-display-math">`）。
- `tags: 'ams'` 支持 `\begin{equation}`、`\begin{align}` 自动编号与 `\label`/`\eqref` 交叉引用。

### 2.4 `js/katex_config.js`：修复分支顺序与单 `$` 切片 bug

若后续在用户设置里改用 KaTeX，原脚本存在三处 bug，已同步修掉：

1. 先判 `\[...\]` 与 `$$...$$`（`displayMode: true`），再判 `\(...\)`（`slice(2, -2)`），最后判单 `$...$`（`slice(1, -1)`）。
2. 所有 `katex.render(...)` 调用均传入 `'throwOnError': false`，避免单个公式语法错误中止后续全部公式渲染。

---

## 3. 一键复现安装

直接执行仓库中的幂等脚本即可从上游 `.sublime-package` 提取并生成全部 4 个覆盖文件（重复执行自动 `SKIP`；如已有同名覆盖文件会先备份为 `*.bak`）：

```powershell
python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py --check
python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py
```

期望输出：

```text
MarkdownPreview.sublime-settings: PATCHED
markdown_preview.py: PATCHED
js/math_config.js: PATCHED
js/katex_config.js: PATCHED
```

若 Sublime Text 正在运行且未热重载配置，重启一次 Sublime Text 后打开任意 `.md` 文件执行 `Markdown Preview: Preview in Browser`（选择 `markdown`）。

---

## 4. 不依赖 Sublime 的验证探针

运行配套验证脚本：

```powershell
python <repo-root>\patches\markdown_preview_latex\mp_verify_latex.py
```

探针依次校验：
1. 4 个覆盖文件是否存在；
2. `py_compile` 编译 `markdown_preview.py` 是否零语法错误；
3. 带注释的 `MarkdownPreview.sublime-settings` 能否正确解析出 `pymdownx.arithmatex` 与 `superfences` 的可调用 `math` 围栏；
4. 用真实扩展列表 + `parser_specific_preprocess` 跑 13 组测试用例（行内 `$` / `\(`、货币 `$10`/`$20`、无空行 `$$...$$`、含内部空行 `$$...$$`、单行 `$$...$$`、无空行 `\[...\]`、无空行 `\begin{align}`、```` ```math ````、行内代码、围栏代码、引用块内公式）；
5. 检查 `math_config.js` 与 `katex_config.js` 关键规则；
6. 检查 `https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js` 返回 HTTP 200（离线环境可设 `MP_SKIP_NETWORK=1` 跳过）。

期望输出：

```text
PASS files_present
PASS py_compile
PASS settings_extensions
PASS markdown_render_13_cases
PASS js_configs
PASS cdn_http_200
ALL 6 CHECKS PASSED
```

---

## 5. 已知限制与注意事项

- **用户设置覆盖优先级**：若 `%APPDATA%\Sublime Text\Packages\User\MarkdownPreview.sublime-settings` 中自定义了 `markdown_extensions` 或 `js`，会覆盖默认设置中的同名键；遇到公式不生效时先检查 `User\MarkdownPreview.sublime-settings` 是否漏了 `pymdownx.arithmatex` 或覆盖了 `"js": {"markdown": ["default"]}`。
- **`$ x $` 空格写法**：默认保留 `pymdownx.arithmatex` 的 `smart_dollar: true`，防止 `$10 and $20` 误判为数学公式；因此 `$` 紧邻两端不能留空格（应写 `$x + y$`，不要写 `$ x + y $`）。
- **GitHub 解析器模式**：`github_mode` 默认为 `"markdown"`，GitHub API 仅在 `"gfm"` 模式下输出 `<math-renderer>` 标签。若需在 GitHub 解析器下预览公式，可在用户设置中将 `"github_mode"` 设为 `"gfm"`。
- **离线预览**：默认配置从 `cdn.jsdelivr.net` 加载 MathJax v3；完全断网环境下预览需要本地静态文件或改用本地 KaTeX 资源。
- **Package Control 升级后**：由于覆盖文件在 `Packages\MarkdownPreview\`，小版本更新后通常仍继续生效；但若上游大幅重构了 `MarkdownPreview.sublime-settings` 或 `markdown_preview.py`，建议先 `--revert` 后重新运行 `mp_patch_latex.py` 合并新基线。

---

## 6. 回滚

```powershell
python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py --revert
```

或手动删除 `%APPDATA%\Sublime Text\Packages\MarkdownPreview\` 中被覆盖的 4 个文件并重启 Sublime Text，插件即恢复为上游 `.sublime-package` 原始行为。

---

## 7. 速查表

| 需求 | 命令 / 位置 |
|---|---|
| 覆盖目录 | `%APPDATA%\Sublime Text\Packages\MarkdownPreview\` |
| 上游归档 | `%APPDATA%\Sublime Text\Installed Packages\MarkdownPreview.sublime-package` |
| 用户自定义设置 | `%APPDATA%\Sublime Text\Packages\User\MarkdownPreview.sublime-settings` |
| 一键应用补丁 | `python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py` |
| 仅检查状态 | `python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py --check` |
| 离线端到端验证 | `python <repo-root>\patches\markdown_preview_latex\mp_verify_latex.py` |
| 一键回滚 | `python <repo-root>\patches\markdown_preview_latex\mp_patch_latex.py --revert` |
