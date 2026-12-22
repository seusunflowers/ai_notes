# MarkdownPreview LaTeX 数学公式渲染补丁包

配套手册：`docs/SUBLIME_TEXT_MARKDOWNPREVIEW_LATEX.md`。

本目录保存可重复执行的幂等补丁脚本、离线验证探针与 JS 配置覆盖文件，用于解决 Sublime Text 4 的 `MarkdownPreview` 插件（实测 **3.2.0**）在浏览器预览时无法正确渲染 LaTeX 数学公式的问题，或在 Package Control 更新后快速恢复补丁。

## 快速使用

```powershell
# 1. 试运行检查（不改文件）
python mp_patch_latex.py --check

# 2. 应用补丁（幂等，已打过输出 SKIP；首次修改前会生成 .bak）
python mp_patch_latex.py

# 3. 不依赖 Sublime 的离线验证
python mp_verify_latex.py

# 4. 如需回滚（移除覆盖文件或从 .bak 恢复）
python mp_patch_latex.py --revert
```

可用环境变量覆盖默认路径：

- `MP_ARCHIVE`：默认 `%APPDATA%\Sublime Text\Installed Packages\MarkdownPreview.sublime-package`
- `MP_TARGET`：默认 `%APPDATA%\Sublime Text\Packages\MarkdownPreview`
- `MP_LIB`：默认 `%APPDATA%\Sublime Text\Lib\python314`
- `MP_SKIP_NETWORK=1`：跳过验证脚本中的 MathJax CDN 连通性检查

## 验证记录

- 日期：2026-12-22
- 环境：Windows / Sublime Text 4 build 4215（插件宿主 Python 3.14）/ `MarkdownPreview` **3.2.0** / `python-markdown` **3.11.4** / `pymdown_extensions` **14.0.1**
- 验证结果：
  - `mp_patch_latex.py` 在沙箱全新目录从上游 `.sublime-package` 起步：首次 4 文件全部 `PATCHED`，二次运行全部 `SKIP`，`--revert` 全部 `REMOVED`
  - `mp_verify_latex.py`：**6/6 PASS**（`files_present`、`py_compile`、`settings_extensions`、`markdown_render_13_cases`、`js_configs`、`cdn_http_200`）
  - 实机覆盖目录 `%APPDATA%\Sublime Text\Packages\MarkdownPreview` 与沙箱产物逐字节一致（`mp_patch_latex.py --check` 输出 4 个 `SKIP`）

## 文件清单

文本文件按 **LF** 统计字节数与 SHA-256：

| 文件 | 大小 (B) | SHA-256 | 用途 |
|---|---|---|---|
| `mp_patch_latex.py` | 13775 | `C8505AFD849D45555144426D3B31926B5DD257AE8D6A238609B480262A68E037` | 幂等补丁 / 检查 / 回滚脚本 |
| `mp_verify_latex.py` | 6488 | `F65B1E2798330BD42D9BC2934C25B0F8A7ED6E7138A2D5581448B9C048DB1C7B` | 不依赖 Sublime 的端到端验证探针 |
| `files/js/math_config.js` | 357 | `C60269B1A367A12A6B858ED9435DBDAE56EFDADA6A33177D8CB12F4E62C8A4E7` | MathJax v3 配置（含 `arithmatex` 与 GitHub `<math-renderer>`） |
| `files/js/katex_config.js` | 1220 | `8D5864CA653DF8D3FD3C986A052A04FF3B1E02EDDBE4DB821E62A47D1997D194` | 修复后的 KaTeX 配置（供选用 KaTeX 时使用） |

补丁落地后的 4 个覆盖文件（位于 `%APPDATA%\Sublime Text\Packages\MarkdownPreview\`，按 LF 统计）：

| 覆盖文件 | 大小 (B) | SHA-256 |
|---|---|---|
| `MarkdownPreview.sublime-settings` | 14576 | `361F1ADBA761E0343A14036E5EE317D85B1D2BB322E05EEA5F1DEFB36FE8F0E8` |
| `markdown_preview.py` | 54007 | `F5F0E557C04B5E9EAFD103D2C1B5810011B2365E3B5AF2D2FE58B0E403394238` |
| `js/math_config.js` | 357 | `C60269B1A367A12A6B858ED9435DBDAE56EFDADA6A33177D8CB12F4E62C8A4E7` |
| `js/katex_config.js` | 1220 | `8D5864CA653DF8D3FD3C986A052A04FF3B1E02EDDBE4DB821E62A47D1997D194` |
