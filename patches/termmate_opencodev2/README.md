# TermMate OpenCode v2 补丁包

配套手册：`docs/SUBLIME_TEXT_TERMMATE_OPENCODEV2_SUPPORT.md`（**§0.2 一页复现**；§6 补丁原理、§7 覆盖安装、§8 验证、§12 回滚；**TermMate ≥ 0.7.0 请先读 §16**）。

本目录保存可重复执行的修复脚本、验证工具与回滚备份，用于 Package Control 更新覆盖后快速复原。

> **两套补丁，按 TermMate 版本选：**
> - **0.7.0 及以上**（上游原生支持 v2，但仍缺两处）→ 用 `tm_patch_v2race.py`：模型列表竞态重试 + `compress` 权限放行，两条 hunk 都幂等；
>   归档已移走、只有解包目录时也能打（0.10.2 的状态）。从 0.10.2 原始归档出发可逐字节复现 `3095EFA1…7A1EE`。
> - **0.6.x**（完全不支持 v2）→ 用 `tm_patch.py`（即手册 §6 的 30 处修改）。该版本已被 Package Control 淘汰，仅作历史留存。

## 验证记录

- 日期：2026-10-20（第四轮，opencode CLI **2.1.0**）
- 环境：opencode CLI **2.1.0**（CLI 自行升级，上一轮记录的 2.0.32 已过期）、Sublime Text 4 build 4215（插件宿主 Python 3.14）、
  TermMate **0.6.1**（适配器锚点未变，30 个 edit 全部 `OK`，零 fuzz）
- 验证模型：`deepseek/deepseek-flash`；失败路径模型：`ollama/llama3:8b`
- 验证结果：`tm_verify_v2.py` **32/32 PASS**（`logs/tm_verify_v2.out.txt` 已按本轮重跑覆盖）
- 本轮唯一改动：新增 `compress-permission`（第 30 个 edit），见下节
- 最终生效的适配器快照：`backups/opencode_agent.py.patched.verified`（LF 84,530 字节，`1ACD5B4C…C149`），与本机
  `%APPDATA%\Sublime Text\Packages\TermMate\genfoundry\opencode_agent.py` 逐字节一致

- 日期：2026-10-17（第三轮，opencode CLI **2.0.32**）
- 环境：opencode CLI **2.0.32**（Windows npm 安装，本机在 `C:\nvm4w\...\opencode.exe`）、Sublime Text 4 build 4215（插件宿主 Python 3.14）、TermMate **0.6.1**
- 验证模型：`deepseek/deepseek-flash`（另用 `deepseek/deepseek-v4-pro` 复核过模型选择与 thinking 事件）；失败路径模型：`ollama/llama3:8b`
- 验证结果：`tm_verify_v2.py` **32/32 PASS**
- 交叉复核：上一轮的独立脚本 `%TEMP%\tm_verify_2032.py`（26 条断言，含真实 reasoning 事件与合成 `session.tool.failed`）
  对同一文件同样 **26/26 PASS**
- 那一轮的适配器快照（已被本轮覆盖）：LF 84,351 字节，`D5425D81…28BBFF`
- 再上一轮（保留作对照）：2026-10-16，opencode **2.0.30**，**29/29 PASS**。那一版快照的 `rewind()` 走
  `DELETE /revert`，在 2.0.32 上已失效

### 相对 2.0.32 的改动：compress 权限

适配器给 `OPENCODE_CONFIG_CONTENT` 里的 `permission` 默认写 `{"*": "ask"}`，再把允许的工具逐个置 `allow`。
`compress` 是 **DCP 插件**注册的工具，OpenCode V2 的插件 API 还不能为它弹确认框，于是这条 `ask` 规则等于直接禁用：
模型调用时报 `DCP: compress permission 'ask' is not supported by OpenCode V2's public plugin API yet. Compression was not performed.`
（表现为"压缩工具在这个环境不可用（权限限制）"，`~/.local/share/opencode/storage/plugin/dcp/<session>.json` 里一次压缩记录都没有）。

修法是显式允许：`permission["compress"] = "allow"`（也是 DCP 自己的默认值），不依赖 `approve_mode`。
真机复现与修复都已验证：同一份 `OPENCODE_CONFIG_CONTENT`，改动前该工具 `status: error`、改动后 `status: completed`。

### 相对 2.0.30 的两处改动

1. **`rewind` 改用 staged pair。** `DELETE /revert?messageID=` 换成
   `POST …/revert/stage {"messageID"}` + `POST …/revert/commit`。2.0.32 上 DELETE 返回 204 但**不改变任何消息**
   （实测不但不减，反而多出一条：6 → 7），只有 staged pair 才按消息粒度截断（实测 6 → 2）。旧式 DELETE 仅保留为 404/405 回退。
   语义：目标消息本身也会被删除——与 TermMate 的 rewind 按钮一致（截断后把该条 prompt 原文放回输入框）。
2. **验证脚本的 rewind 断言收紧。** 从"调用没抛异常"改为"消息数确实减少、目标消息确实消失、剩余集合与预期完全一致"。
   旧断言正是让上面这个 bug 通过 29/29 的原因：`rewind("msg_dummy")` 只是不抛异常而已。

### 2026-11-18 / 11-28：模型列表竞态（TermMate 0.9.1 → 0.9.3）

- 环境：opencode CLI **2.3.2**、Sublime Text 4 build 4215（插件宿主 Python 3.14）、TermMate **0.9.1**（11-18）/ **0.9.3**（11-28 复核）
- 症状：`TermMate: Model` 选择器为空
- 根因：opencode v2 在服务启动后**异步注册 provider**；TermMate 的 `_fetch_models()` 只在 connect 时抓一次 `/api/model`，
  首次为空就整个会话不再重试（0.9.3 的适配器与 0.7.5 逐行相同，上游未修）
- 复现：独立运行适配器，connect 后 `available_models=0`，1 秒后直接查 `/api/model` 却有 19–22 条
- 修复：`tm_patch_v2race.py` 在 v2 分支加 5×1s 重试；验证 `t0=0 → t1s=19`，PASS
- 真机复核（0.9.3）：适配器 2 次尝试拿到 22 个模型并发出 `models_update`；UI 侧 `set_available_models n=22`；
  直接调用 `TermChatSetModelListHandler.list_items()` 得到 **count=22**（新建会话与恢复的旧会话一致）
- 最终生效的适配器快照：`backups/opencode_agent.py.patched.091`（112,266 字节，SHA-256 `2A00F19D956B8B7BBA48A423D8A83CEA5AAC3BD5B75E8F938E6ED8E77D1C30D1`）

### 2026-12-07：TermMate 0.10.2 / opencode 2.4.5（第六轮）

- 0.10.2 的 `_fetch_models()` 与 0.9.3 逐行相同（仍是单次 `GET /api/model`），`compress` 权限也仍未放行：
  **两处都要重打**，故 `tm_patch_v2race.py` 现在一次携带两条 hunk。
- 原始适配器 112,329 B `C42F3175…2299`；打完 112,975 B LF `3095EFA1…7A1EE`。
  已验证：拿 `%TEMP%\TermMate.sublime-package.disabled.102`（原始归档）在沙箱里跑一次，产物与线上安装文件**逐字节相同**；再跑一次打印 `SKIP`。
- 脚本此前在"归档已移走、只剩解包目录"时直接退出——这正是本轮的状态；现在改成就地打补丁。
- 0.10.2 调用的 12 条路由在 2.4.5 上全部存在（`/api/info` … `/revert/commit`），只有 `{pid}` 与规范的 `{requestID}` 命名差异。
- 2026-12-11 复核（opencode CLI **2.5.1**）：Package Control 于 **12-08 21:46** 又更新了一次（归档 580,158 B，`release_time` 2026-12-07），
  把补丁冲掉。重跑 `tm_patch_v2race.py`（两锚点仍各命中 1 次）→ 独立驱动 `connect()` 后轮询 `available_models`：
  **2.0 s 拿到 23 个模型**并发出一次 `models_update`（`opencode/muse-ember-1.1-free` 等），产物仍与 `patched.102` 逐字节相同。
  坑：`_fetch_models()` 是 `asyncio.create_task(...)` 起的后台任务（`opencode_agent.py:1018`），`connect()` 返回时它常还没跑完，
  立刻读 `available_models` 会得到 0 —— 要轮询。
- 仍未验证的是 **UI 侧**：模型列表是否填充、DCP 压缩是否不再报权限错——需要重启后在 Sublime 里看一眼（手册 §17.3）。

## 文件清单

文本文件按 **LF** 统计字节数与 SHA-256（`core.autocrlf=true`：git 里的规范形式是 LF，多数文件在 Windows 工作区被检出成 CRLF，
所以磁盘字节数会更大）；`backups/opencode_agent.py.patched.verified` 特意保持 LF——它与线上安装的适配器逐字节相同。
`TermMate.sublime-package.disabled.060` 是二进制 zip，按原样统计。

| 文件 | 大小 (B) | SHA-256 |
|---|---|---|
| `tm_patch_v2race.py` | 7995 | `659D5F39E4FF4AB37E9E318440693CFD6F61F283883230D98BD727E3D91F94F9` |
| `tm_patch.py`（仅 0.6.x） | 33410 | `257DC76247C617378DB7077BE10703E8BAC403A3CE76C2DC25EA09A50A8BA890` |
| `tm_verify_v2.py` | 14037 | `E7CE008E646479BE633B20164877B9B12DA52DEBB6467C9441D17E8DC3500ACE` |
| `tm_probe_v2.py` | 11811 | `DF2B2F83537F5DF0CC7EA35C44FE1D09A3833755BBBBBC1F4175A0FB3A370500` |
| `check_syntax.py` | 128 | `CFCF76AE01E095347508A5043E838AFA2DA6F4C7EB6D3A3A18B5CC8F67B993DC` |
| `logs/tm_probe_v2.out.txt` | 25361 | `CC55688B9E6109F6AF9758B76F2347F37110EECB9229FB65652C5C0A4D23A559` |
| `logs/tm_verify_v2.out.txt` | 4767 | `C199A91194EB017AFCC84B7EAC80D164CB10F57B76F862FCC85F4614511F2174` |
| `backups/opencode_agent.py.orig.060` | 67773 | `00F1849755503CB560361DEB3C406F4C86AD9F801448AB24F67808D8D24A2F10` |
| `backups/opencode_agent.py.pre_script.bak` | 68081 | `11EF79EA0B074359AFDEC328EC01F311940AFC8B306A3D0BFDE51E2612D45C19` |
| `backups/opencode_agent.py.patched.verified` | 84530 | `1ACD5B4C006369EA0D97D769B5016CD7907D258C46606C3F63610CFE93C4C149` |
| `backups/opencode_agent.py.patched.091` | 112266 | `2A00F19D956B8B7BBA48A423D8A83CEA5AAC3BD5B75E8F938E6ED8E77D1C30D1` |
| `backups/opencode_agent.py.orig.102` | 112329 | `C42F317532F0AF650F3B259F5CFA8D495875E0CB7FEF2C3201208FD12BD02299` |
| `backups/opencode_agent.py.patched.102` | 112975 | `3095EFA1DC84818B8FB05899D47731218C7ED72AAB9BD4DF99A23D6DFD97A1EE` |
| `backups/TermMate.sublime-package.disabled.060` | 505751 | `5F2D8F67ACEEC22FDCBDCF9118D73FF5F3D99B2624ED76163B5ADB94D6C426AE` |

## 使用方法

### TermMate 0.7.0+（当前版本）

Package Control 更新后 `TermMate: Model` 会再次变空，一条命令复原：

```
python tm_patch_v2race.py
```

脚本把 `Installed Packages\TermMate.sublime-package` 移出（备份到 `%TEMP%\termmate_backups`）→ 解包到 `Packages\TermMate` →
打补丁（幂等，已打过输出 `SKIP`）→ 提示重启。路径可用 `TM_ARCHIVE` / `TM_TARGET` / `TM_BACKUP_DIR` 覆盖。

**必须重启 Sublime Text**（插件宿主仅在启动时加载该模块）。还原：用 `backups\` 中**与当前 TermMate 版本对应**的适配器覆盖回原路径
（`patched.091` 对应 0.9.x，`patched.102` 对应 0.10.2），或干脆让 Package Control 再更新一次。

### TermMate 0.6.x（历史版本）

1. **重新打补丁**（Package Control 更新覆盖后）：
   - 按手册 §7 把 `Installed Packages\TermMate.sublime-package` 移出并解包到 `Packages\TermMate`；
   - 运行 `python tm_patch.py`。输入可以是刚解包的**原始**文件（§6.1 横幅正则已并入脚本），
     也可以是当年已含 §6.1 的旧状态（`pre_script.bak`）——两条路径输出逐字节相同，已实测；
   - 脚本幂等：已打过补丁时输出 `No changes needed`，不写文件；锚点计数不是 1 时**不写文件**并报错；
   - 重启 Sublime Text（必须——插件宿主仅在启动时加载该模块）。
   目标默认是 `%APPDATA%\Sublime Text\Packages\TermMate\genfoundry\opencode_agent.py`，可用 `TM_TARGET` / `TM_BACKUP` 覆盖。
2. **还原**：用 `backups\` 覆盖对应位置——
   - `orig.060` = 上游原始适配器（0.6.0 与 0.6.1 的 `opencode_agent.py` 逐字节相同，故这一个备份两版通用）；
   - `pre_script.bak` = 原始 + 手册 §6.1 手工小改（历史遗留，现在只作对照，不再是脚本的必需输入）；
   - `patched.verified` = 本目录脚本产出的已验证状态（opencode 2.1.0，含 compress 权限）。

### 通用工具

- `python tm_verify_v2.py` — 独立驱动适配器做端到端验证。需要可用的 opencode CLI 与模型凭据：
  ```powershell
  $env:TM_CLI = "C:\nvm4w\nodejs\node_modules\@opencode\cli\bin\opencode.exe"
  $env:TM_MODEL = "deepseek/deepseek-flash"
  $env:TM_FAIL_MODEL = "ollama/llama3:8b"
  python tm_verify_v2.py                  # 默认测已安装的包
  $env:TM_PKG = "<...>\genfoundry"        # 或测任意待验适配器所在目录（需同时有 base_agent.py）
  ```
  退出时自动清理自己启动的服务进程（`taskkill /PID <pid> /T /F`）。
- `python check_syntax.py <文件>` — 语法检查。

## 注意

- 脚本内路径全部由 `%APPDATA%` / `%TEMP%` 推导；`tm_patch_v2race.py` 可用 `TM_ARCHIVE` / `TM_TARGET` / `TM_BACKUP_DIR` 覆盖，
  `tm_patch.py` 可用 `TM_TARGET` / `TM_BACKUP` 覆盖，验证脚本可用 `TM_PKG` / `TM_CLI` / `TM_MODEL` / `TM_FAIL_MODEL` 覆盖；跨机器无需改代码。
- 日志已脱敏：本机路径替换为 `%TEMP%` / `%APPDATA%` / `%HOME%` / `%OPENCODE_CLI%` 占位符，墙钟时间替换为 `%TODAY%`；
  一次性服务口令只记录"是否捕获到"（`password_captured=True`），不记录口令本身。
- `tm_patch.py` 的 30 个 edit 里**包含 §6.1**（横幅正则 + `_SERVER_PASSWORD_RE` / `_is_v2_banner`）。旧版把这一步留给手工，
  于是"解包后直接跑脚本"会漏掉 §6.1，产出的文件里 `_SERVER_PASSWORD_RE` 只有引用没有定义。
- 第 30 个 edit（`compress-permission`）是为了让 DCP 的 `compress` 工具能用：插件工具没有确认流程，`*: ask` 会把它禁用。
- `tm_patch.py` 修复过一处幂等缺陷：旧版对已补丁文件重复执行会把 4 个"插入式"修改重复应用（方法重复定义）。
  现版本重复执行是安全的 no-op。
- 本仓库 `core.autocrlf=true`：用 `git apply` 打上面的补丁时，git 会把结果改写成 CRLF（内容对、哈希不对），
  要逐字节一致请加 `-c core.autocrlf=false`。`tm_patch.py` 不受影响——它按输入文件的行尾风格回写
  （LF 进、LF 出；CRLF 进、CRLF 出）。
- Package Control 的 TermMate 更新会覆盖补丁（手册 §11/§12）——更新后重跑本目录流程即可恢复。
  想彻底不被打扰可在 `Packages\User\Package Control.sublime-settings` 里设 `"auto_upgrade_ignore": ["TermMate"]`。
- **重跑 `tm_patch.py` 覆盖 `opencode_agent.py` 时，如果 Sublime Text 还在运行**：插件重载会随着 Job Object 一起结束每个会话自己的
  `opencode serve`，已打开的会话随后只会报 `WinError 10061`。先打补丁再重启，或事后用 `TermMate: Clear Session` 重置会话
  （手册 §9.6；本机 2026-10-17 实际踩到过一次）。
- `tm_probe_v2.py` 是当初用来重新探测 v2 线路格式的一次性脚本，保留作参考；`logs/tm_probe_v2.out.txt`
  是 **2.0.30** 那次的探测记录（未随本轮刷新）。无参数直接运行即可，退出时自动清理自己启动的服务进程。
- 本机被移出加载路径的档案是 0.6.1：`%TEMP%\TermMate.sublime-package.disabled.061`（506,001 字节，
  `26DCEC7129D1D81B0DAC7E53F084B252217D195C8041B1883CCCDD40238A50D6`）。仓库里的
  `disabled.060` 是 0.6.0 的档案：两者 `opencode_agent.py` 相同，包内其他文件略有差异。
