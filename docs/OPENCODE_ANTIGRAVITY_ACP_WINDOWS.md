# 在 Windows 上为 OpenCode 配置 Antigravity（ACP / 配额面板 / 规则与 Skills）

> 面向 agent 的操作手册。解决在 Windows 上通过 `opencode-antigravity-acp` 使用 Antigravity 订阅模型时的路径探测、侧栏配额插件（`agy-quota`）、代理隔离兼容、空终端弹窗以及原生载入全局说明文档与 Skills 等问题。
>
> 实测环境：Windows / `@opencode/cli` `2.6.7`（Bun `1.4.4`）/ `agy` CLI `1.6.4` / `opencode-antigravity-acp` `0.2.2`

---

## 0. 症状与根因对照

| # | 症状 | 根因 | 章节 |
|---|---|---|---|
| 1 | 报 `Antigravity CLI ("agy") was not found`，但本机已装 `agy` | 官方 `agy` 默认装在 `%LOCALAPPDATA%\agy\bin\agy.exe`，而 `opencode-antigravity-acp` 默认仅探测 `%LOCALAPPDATA%\Programs\Antigravity\bin\agy.exe` 与 `%USERPROFILE%\.local\bin\agy.exe`；若该目录不在服务进程 `PATH` 中则找不到 | §2 |
| 2 | 电脑时不时闪出**空的命令行窗口**（每分钟一次或新建会话时） | Windows 上 `child_process.execFile` / `spawn` 默认 `windowsHide: false`；无控制台宿主拉起控制台子系统程序 `agy.exe` 时系统会自动分配空 `conhost.exe` 窗口 | §3.2 §5.2 |
| 3 | 侧栏 `Antigravity quota` 显示 `agy usage unavailable`，日志报 `context deadline exceeded` 或 `dial tcp ...:443: i/o timeout` | 按 `OPENCODE_NODE_PROXY_WINDOWS.md` 方案清空了全局用户级 `HTTPS_PROXY`、仅写入 `service.json`；但 TUI 插件跑在 `opencode` CLI 进程（`role=cli`），不继承 `service.json` 注入给服务进程（`role=server`）的环境变量，导致 `agy usage --json` 直连 Google 超时 | §3 |
| 4 | 切换到 `antigravity-acp/*` 模型后，未载入 OpenCode 的全局 `AGENTS.md` 与 `skills` | `opencode-antigravity-acp` 为满足 Google `oauth-personal` 合规边界，刻意将 `input.system = []` 清空；需要改用 Antigravity 原生的 `%USERPROFILE%\.gemini\config\` 规则与技能发现机制 | §4 |
| 5 | 挂载全局 `skills` 目录后，嵌套仓库内的子技能（如 `nature-skills/skills/*`）未被发现 | Antigravity 目录扫描与 `skills.json` 的每个 `entry` 只向下扫描**一级**；嵌套子技能目录需单独加入 `skills.json` 的 `entries`，且不可破坏同级共享目录（如 `nature-shared`）的相对路径 | §4.2 |
| 6 | OpenCode 启动日志出现 `legacy Electron .cjs GUI bundle is no longer supported` | `opencode-antigravity-acp` 携带的旧桌面端实验 bundle 在 v2 CLI 下会触发此 `WARN`，不影响 ACP 后端运行 | §5.1 |

**关联手册**：若 OpenCode 自身或 `agy` 访问 Google 超时，先配合查阅 `OPENCODE_NODE_PROXY_WINDOWS.md` 确认本机代理端口与 `service.json` 配置。

---

## 1. 环境探测（先跑，别凭猜测改配置）

```powershell
# 1) 检查 opencode 与 agy 版本及位置
opencode --version
$agyBin = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
Test-Path $agyBin
if (Test-Path $agyBin) { & $agyBin --version }

# 2) 检查 OpenCode 托管服务私有环境变量（应包含 AGY_BIN、HTTPS_PROXY、NO_PROXY）
opencode service get env

# 3) 检查 agy 登录态与配额接口（分别在有代理和清代理下观察耗时）
& $agyBin usage --json

# 4) 检查 Antigravity 原生全局配置目录现状
Get-ChildItem "$env:USERPROFILE\.gemini\config" -Force -ErrorAction SilentlyContinue |
  Select-Object Name, LinkType, LastWriteTime

# 5) 检查是否存在多个残余 opencode serve --service 进程
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -match 'opencode|agy' } |
  Select-Object ProcessId, ParentProcessId, CreationDate, Name, CommandLine |
  Format-List
```

---

## 2. 后端插件：`opencode-antigravity-acp` 安装与环境变量

### 2.1 安装插件

```powershell
opencode plugin add opencode-antigravity-acp
```

或在 `%USERPROFILE%\.config\opencode\opencode.json` 的 `plugins` 数组中确认存在 `"opencode-antigravity-acp"`。

### 2.2 写入 `AGY_BIN`（及代理环境变量）

`opencode-antigravity-acp` 的 `resolveAgyBinary()` 会按以下顺序查找可执行文件：

1. `process.env.AGY_BIN`
2. `PATH` 中的 `agy.exe` / `agy.cmd` / `agy`
3. 硬编码回退路径：`%LOCALAPPDATA%\Programs\Antigravity\bin\agy.exe`、`%USERPROFILE%\.local\bin\agy.exe`

由于官方 `agy` 安装器实际落盘在 `%LOCALAPPDATA%\agy\bin\agy.exe`，当服务进程或桌面端未带入该 `PATH` 时，必须显式写入托管服务私有配置 `service.json`：

```powershell
# 注意：每次执行 opencode service set env 会重启后台服务；如果在活跃会话内修改，
# 建议直接编辑 %USERPROFILE%\.config\opencode\service.json 的 env 对象后下次完全重启生效。
opencode service set env AGY_BIN "$env:LOCALAPPDATA\agy\bin\agy.exe"
```

如需代理且未开启全局系统代理，按 `OPENCODE_NODE_PROXY_WINDOWS.md` §2.2 在同一 `service.json` 的 `env` 中一并配置 `HTTPS_PROXY` 与完整 `NO_PROXY`（不要写入 Windows 用户级全局环境变量）。

### 2.3 认证边界说明

- 默认使用个人 OAuth（`oauth-personal`）：`opencode-antigravity-acp` 的 `buildAgySpawnEnv()` 会在派生 `agy acp` 时自动清理子进程环境中的 `GEMINI_API_KEY`、`GOOGLE_API_KEY`、`GOOGLE_APPLICATION_CREDENTIALS`，避免与个人账号登录态冲突。
- 若明确要用 API Key 或企业平台，可通过 `ANTIGRAVITY_ACP_AUTH_METHOD`（`oauth-personal | oauth-business | gemini-api-key | agent-platform`）显式指定。

---

## 3. TUI 侧栏配额插件：`agy-quota`

### 3.1 设计要点（解决两个真实踩坑）

1. **防闪空窗（`windowsHide: true`）**：`execFile` 调用 `agy.exe usage --json` 时**必须**传 `windowsHide: true`，否则无控制台宿主每 60 秒轮询都会在 Windows 桌面上闪出空的 `conhost.exe` 窗口。
2. **代理隔离兼容（回读 `service.json`）**：OpenCode 不会把 `service.json` 的 `env` 注入给前端 TUI 进程（`role=cli`）。若按 `OPENCODE_NODE_PROXY_WINDOWS.md` 清理了用户级 `HTTPS_PROXY`，TUI 进程内直接执行 `agy.exe usage --json` 会无代理直连 `daily-cloudcode-pa.googleapis.com` 并卡死超时（`agy` 内部报 `context deadline exceeded` / `dial tcp ...:443: i/o timeout`），从而触发 `agy usage unavailable`。
   - **解法**：在插件内部按优先级查找同配置目录下的 `service.json`（`<plugin-dir>/../../service.json` → `$OPENCODE_CONFIG_DIR/service.json` → `~/.config/opencode/service.json`），仅在当前进程未设置对应变量时将 `AGY_BIN` 与代理变量（`HTTPS_PROXY`、`HTTP_PROXY`、`ALL_PROXY`、`NO_PROXY` 及小写变体）注入给 `agy.exe` 子进程——**不写全局注册表，也不硬编码端口号**。
3. **其余保护**：超时设为 `25_000 ms`、增加 `inflight` 并发锁防止点击连发重叠请求、对 `remaining_fraction` 做 `[0, 1]` 边界保护（避免配额归零时字段缺失导致 `NaN%`）。

### 3.2 注册到 `cli.json`

OpenCode CLI 的 TUI 插件注册在 `%USERPROFILE%\.config\opencode\cli.json`（顶层支持 `keybinds` / `theme` / `plugins`），且会直接转译裸 `.tsx` 入口，无需预构建：

```json
{
  "plugins": ["./plugins/agy-quota"]
}
```

### 3.3 完整源码

文件 1：`%USERPROFILE%\.config\opencode\plugins\agy-quota\package.json`

```json
{
  "name": "agy-quota",
  "version": "0.0.1",
  "description": "OpenCode TUI plugin showing Antigravity (agy) remaining quota in the sidebar",
  "type": "module",
  "exports": {
    "./tui": "./tui.tsx"
  },
  "peerDependencies": {
    "@opencode/plugin": ">=2.0.0",
    "@opentui/solid": ">=0.5.14",
    "solid-js": ">=1.9.0"
  },
  "peerDependenciesMeta": {
    "@opentui/solid": {
      "optional": true
    },
    "solid-js": {
      "optional": true
    }
  }
}
```

文件 2：`%USERPROFILE%\.config\opencode\plugins\agy-quota\tui.tsx`

```tsx
/** @jsxImportSource @opentui/solid */

import { execFile } from "node:child_process"
import { existsSync, readFileSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import type { JSX } from "@opentui/solid"
import type { Plugin } from "@opencode/plugin/tui"
import { For, Show, createSignal, onCleanup, onMount } from "solid-js"

type Ctx = Plugin.Context

type Bucket = {
  id: string
  name: string
  window: string
  remaining_fraction: number
  reset_time?: string
}
type Group = { name: string; buckets: Bucket[] }

const REFRESH_MS = 60_000
const EXEC_TIMEOUT_MS = 25_000
const BAR_WIDTH = 16
const SERVICE_ENV_KEYS = [
  "AGY_BIN",
  "HTTPS_PROXY",
  "HTTP_PROXY",
  "ALL_PROXY",
  "NO_PROXY",
  "https_proxy",
  "http_proxy",
  "all_proxy",
  "no_proxy",
] as const

function serviceJsonCandidates(): string[] {
  const candidates: string[] = []
  try {
    candidates.push(join(dirname(fileURLToPath(import.meta.url)), "..", "..", "service.json"))
  } catch {}
  if (process.env.OPENCODE_CONFIG_DIR) {
    candidates.push(join(process.env.OPENCODE_CONFIG_DIR, "service.json"))
  }
  candidates.push(join(homedir(), ".config", "opencode", "service.json"))
  return candidates
}

// TUI 插件跑在 opencode cli 进程里，不继承 service.json 注入给 server 的代理环境；
// 显式读取 service.json 中的代理与 AGY_BIN，既能走本地代理又不污染全局环境变量。
function agyEnv(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env }
  for (const file of serviceJsonCandidates()) {
    if (!file || !existsSync(file)) continue
    try {
      const parsed = JSON.parse(readFileSync(file, "utf8")) as { env?: Record<string, string> }
      const svcEnv = parsed?.env
      if (!svcEnv || typeof svcEnv !== "object") continue
      for (const key of SERVICE_ENV_KEYS) {
        const val = svcEnv[key]
        if (!val) continue
        if (!env[key] && !env[key.toUpperCase()] && !env[key.toLowerCase()]) {
          env[key] = val
        }
      }
      break
    } catch {}
  }
  return env
}

// agy 装在 %LOCALAPPDATA%\agy\bin，不一定在 PATH 里
function agyPath(env: NodeJS.ProcessEnv): string {
  if (env.AGY_BIN) return env.AGY_BIN
  const local = env.LOCALAPPDATA
  if (local) {
    const candidate = join(local, "agy", "bin", "agy.exe")
    if (existsSync(candidate)) return candidate
  }
  return "agy"
}

function readUsage(): Promise<Group[]> {
  const env = agyEnv()
  return new Promise((resolve) => {
    execFile(
      agyPath(env),
      ["usage", "--json"],
      { timeout: EXEC_TIMEOUT_MS, maxBuffer: 1 << 20, windowsHide: true, env },
      (error, stdout) => {
        if (error) return resolve([])
        try {
          const parsed = JSON.parse(stdout) as { command?: { data?: { groups?: Group[] } } }
          resolve(parsed.command?.data?.groups ?? [])
        } catch {
          resolve([])
        }
      },
    )
  })
}

const fraction = (bucket: Bucket): number =>
  Math.max(0, Math.min(1, Number.isFinite(bucket.remaining_fraction) ? bucket.remaining_fraction : 0))

const percent = (bucket: Bucket): number => Math.round(fraction(bucket) * 100)

const bar = (bucket: Bucket): string => {
  const filled = Math.round(fraction(bucket) * BAR_WIDTH)
  return "█".repeat(filled) + "░".repeat(BAR_WIDTH - filled)
}

const countdown = (bucket: Bucket): string => {
  if (!bucket.reset_time) return ""
  const ms = new Date(bucket.reset_time).getTime() - Date.now()
  if (!Number.isFinite(ms) || ms <= 0) return "resetting"
  const minutes = Math.floor(ms / 60_000)
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  const rest = minutes % 60
  if (days > 0) return `${days}d ${hours}h`
  if (hours > 0) return `${hours}h ${rest}m`
  return `${rest}m`
}

function QuotaPanel(props: { context: Ctx }): JSX.Element {
  const theme = props.context.theme
  const [groups, setGroups] = createSignal<Group[]>([])
  const [failed, setFailed] = createSignal(false)

  let inflight = false
  const refresh = async () => {
    if (inflight) return
    inflight = true
    try {
      const next = await readUsage()
      setGroups(next)
      setFailed(next.length === 0)
    } finally {
      inflight = false
    }
  }

  onMount(() => {
    void refresh()
    const timer = setInterval(() => void refresh(), REFRESH_MS)
    onCleanup(() => clearInterval(timer))
  })

  const color = (bucket: Bucket) => {
    const value = percent(bucket)
    const info = theme.text.feedback?.info?.base ?? theme.text.muted
    if (value <= 20) return theme.text.feedback?.error?.base ?? info
    if (value <= 50) return theme.text.feedback?.warning?.base ?? info
    return theme.text.feedback?.success?.base ?? theme.text.muted
  }

  return (
    <box>
      <box flexDirection="row" gap={1} onMouseDown={() => void refresh()}>
        <text fg={theme.text.base}>▼</text>
        <text fg={theme.text.base}>
          <b>Antigravity</b>
          <span style={{ fg: theme.text.muted }}> quota</span>
        </text>
      </box>
      <Show when={!failed()} fallback={<text fg={theme.text.muted}>agy usage unavailable</text>}>
        <For each={groups()}>
          {(group) => (
            <box>
              <text fg={theme.text.muted}>{group.name}</text>
              <For each={group.buckets}>
                {(bucket) => (
                  <box flexDirection="row" gap={1}>
                    <text fg={theme.text.muted} wrapMode="none" flexShrink={0}>
                      {bucket.window === "weekly" ? "week" : "5h"}
                    </text>
                    <text fg={color(bucket)} wrapMode="none" flexShrink={0}>
                      {bar(bucket)}
                    </text>
                    <text fg={color(bucket)} wrapMode="none" flexShrink={0}>
                      {percent(bucket)}%
                    </text>
                    <text fg={theme.text.muted} wrapMode="none" flexShrink={1} flexGrow={1}>
                      {countdown(bucket)}
                    </text>
                  </box>
                )}
              </For>
            </box>
          )}
        </For>
      </Show>
    </box>
  )
}

const tui: Plugin.Definition = {
  id: "agy-quota",
  setup(context) {
    context.ui.slot({
      append: "sidebar.content",
      render: () => <QuotaPanel context={context} />,
    })
  },
}

export default tui
```

---

## 4. 合规载入 OpenCode 说明文档与 Skills

### 4.1 为什么不能改插件强行注入 `input.system`

在 `oauth-personal` 个人订阅模式下，Google Antigravity ToS 与官方 FAQ 禁止将未修改的 `agy` 运行时包装成纯模型代理（即由外部第三方 harness 强行往里注入外部系统提示词、工具 schema 或重放跨模型推理/工具状态）。`opencode-antigravity-acp` 在 `context` hook 里主动执行 `input.system = []` 正是为了严守这一合规红线。

合规做法是**走 `agy` 原生支持的文件系统 Customization 发现机制**（Antigravity CLI / ACP 模式下会自动加载且完全符合官方规范）：

- 全局规则：`%USERPROFILE%\.gemini\config\AGENTS.md`（或 `GEMINI.md`；单文件上限 `24 KB`，总规则预算 `20,000 tokens`）
- 项目级规则：工作区目录向上到仓库根的 `AGENTS.md` / `GEMINI.md` / `.agents/rules/*.md`（插件启动 `agy acp` 时已传入工作区 `cwd`，原生生效）
- 全局 Skills：`%USERPROFILE%\.gemini\config\skills\` 与 `%USERPROFILE%\.gemini\config\skills.json`

### 4.2 同步全局 `AGENTS.md`（免管理员权限且实时同步）

Windows 上创建单文件符号链接默认需要管理员或开发者模式权限；改用 Antigravity 规则原生支持的 `@[label](path)` 引用语法写入 `%USERPROFILE%\.gemini\config\AGENTS.md`，可实现**零权限要求 + 与 OpenCode 原文件实时同步**：

```markdown
@[OpenCode 全局指引](<opencode-config-dir>/AGENTS.md)
```

> 将 `<opencode-config-dir>` 替换为本机实际存放 `AGENTS.md` 的路径（使用正斜杠 `/`；若就在 `%USERPROFILE%\.config\opencode\AGENTS.md`，可直接写完整路径）。

### 4.3 挂载 OpenCode Skills（`skills.json`）

写入 `%USERPROFILE%\.gemini\config\skills.json`，将 OpenCode 的 `skills` 目录及多层子技能仓库一并注册：

```json
{
  "entries": [
    {
      "path": "<opencode-skills-dir>",
      "exclude": ["test-skill"]
    },
    {
      "path": "<opencode-skills-dir>/nature-skills/skills"
    }
  ]
}
```

注意点：

- Antigravity 对每个 `entry` 只向下一级扫描 `<skill>/SKILL.md`；像 `nature-skills` 这类将子技能放在 `nature-skills/skills/` 下的仓库必须单独添一条 `entry`。
- 不要把 `nature-skills/skills` 拆散复制到其他目录——其中的技能（如 `nature-writing`）会通过 `../nature-shared/...` 相对路径读取共享文档，保持原目录结构即可直接复用。
- 若使用 `opencode-antigravity-acp` 默认的 `+ Code Mode`，`skill` 工具同时还会作为 `oc` MCP relay 的懒加载工具暴露；通过 `skills.json` 原生挂载后，无论在 `+ Code Mode` 还是 `Pure ACP` 下，模型都会在会话启动时获得完整的 skill 名称与触发描述清单，按需自动读取 `SKILL.md`。

---

## 5. 已知问题与正常日志标注

### 5.1 正常无害的日志提示

- **日志中出现 `WARN ... legacy Electron .cjs GUI bundle is no longer supported; migrate to Psychoscript plugin.toml`**：这是 `opencode-antigravity-acp` 附带旧版桌面 GUI bundle 引起的正常告警，不影响 CLI / TUI / ACP 后端功能。
- **日志里搜不到 `agy-quota`**：TUI 插件加载成功时不打日志，只有插件卡住或加载失败才会打 `WARN`/`ERROR`；可在 `cli.json` 修改后观察 `plugin reconciliation completed ... role=cli` 的插件计数是否增加 1。

### 5.2 `opencode-antigravity-acp` 自身的隐藏窗口注意点

除 `agy-quota` 外，缓存插件目录 `opencode-antigravity-acp/src/acp-client.ts` 中 `AcpProcess` 构造函数调用 `spawn(binary, args, ...)` 启动 `agy acp --stdio --process-per-session` 时未传 `windowsHide: true`（同一文件 `taskkill` 调用处传了 `windowsHide: true`）。从有控制台的终端启动 `opencode` 时通常不受影响；若在无控制台的桌面端/GUI 宿主每次新建对话仍闪窗，需给该 `spawn` 选项补上 `windowsHide: true`（注意 npm 缓存升级后会被覆盖）。

### 5.3 多服务进程残留

如环境探测第 5 步同时看到多个 `opencode.exe serve --service`（例如旧进程来自直接 `npm` 路径、新进程来自重定向目录，或端口在旧配置里与新配置里不一致），先彻底退出所有 OpenCode 窗口并结束残留 `opencode` / `agy` 进程后再重开，否则旧服务可能继续沿用旧环境变量。

---

## 6. 独立验证探针

### 6.1 探针 1：验证 `agy-quota`（清掉 shell 代理后模拟真实 TUI 环境）

使用 OpenCode 自带 Bun 运行时（通过 `BUN_BE_BUN=1`）在清空外部代理变量的情况下加载 `tui.tsx`、运行 `QuotaPanel` 并确认能从 `service.json` 自动补全代理拿到配额数据：

```powershell
$opencodeExe = (Get-Command opencode.exe -ErrorAction Stop).Source
$tuiPath = "file:///" + ($env:USERPROFILE -replace '\\','/') + "/.config/opencode/plugins/agy-quota/tui.tsx"

Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:ALL_PROXY,Env:NO_PROXY,Env:AGY_BIN -ErrorAction SilentlyContinue
$env:BUN_BE_BUN = "1"
& $opencodeExe -e "
let captured, done;
const wait = new Promise(r => { done = r; });
Bun.plugin({
  name: 'stub',
  setup(b) {
    b.module('solid-js', () => ({ exports: {
      createSignal: (v) => [() => v, (nv) => { v = nv; console.log('signal:', JSON.stringify(nv)); if (typeof nv === 'boolean') done(); }],
      onMount: (fn) => fn(), onCleanup: () => {}, For: () => null, Show: () => null
    }, loader: 'object' }));
    b.module('@opentui/solid/jsx-dev-runtime', () => ({ exports: { jsxDEV: (t, p) => ({ t, p }) }, loader: 'object' }));
    b.module('@opentui/solid/jsx-runtime', () => ({ exports: { jsx: (t, p) => ({ t, p }), jsxs: (t, p) => ({ t, p }) }, loader: 'object' }));
    b.module('@opentui/solid', () => ({ exports: {}, loader: 'object' }));
  }
});
const mod = await import('$tuiPath');
mod.default.setup({
  theme: { text: { base: '#fff', muted: '#888', feedback: { info: { base: '#0af' }, success: { base: '#0f0' } } } },
  ui: { slot: ({ render }) => { captured = render; } }
});
const el = captured();
el.t({ context: el.p.context });
await wait;
process.exit(0);
"
Remove-Item Env:BUN_BE_BUN -ErrorAction SilentlyContinue
```

期望输出：第一条 `signal:` 打印出非空的 `Gemini Models` 与 `Claude and GPT models` 数组，第二条 `signal: false`（`failed === false`）。

### 6.2 探针 2：零 quota 消耗验证 `skills.json` 发现清单

通过 `agy acp --stdio` 发送 `initialize`、`authenticate` 与 `session/new`（不发 `session/prompt`，不消耗大模型额度），直接检查服务端推送的 `available_commands_update`：

```powershell
$agyBin = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
node -e "
const { spawn } = require('node:child_process');
const p = spawn(process.argv[1], ['acp', '--stdio'], { stdio: ['pipe', 'pipe', 'inherit'] });
let buf = '';
p.stdout.on('data', d => {
  buf += d.toString();
  for (const line of buf.split('\n')) {
    if (!line.includes('available_commands_update')) continue;
    const msg = JSON.parse(line);
    const names = msg.params.update.availableCommands.map(c => c.name);
    console.log('commands count =', names.length);
    console.log(names.join(', '));
    p.kill();
    process.exit(0);
  }
});
const send = (id, method, params) => p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
send(1, 'initialize', { protocolVersion: 1, clientCapabilities: {}, clientInfo: { name: 'probe', version: '1.0' } });
setTimeout(() => send(2, 'authenticate', { methodId: 'oauth-personal' }), 1500);
setTimeout(() => send(3, 'session/new', { cwd: process.env.USERPROFILE, mcpServers: [] }), 3000);
setTimeout(() => { console.error('timeout'); p.kill(); process.exit(1); }, 15000);
" $agyBin
```

期望输出：`availableCommands` 中包含所有挂载目录下的 skill 名（不含 `exclude` 列表里的目录）。

### 6.3 探针 3（可选）：验证 `@[...]` 规则引用已展开

用最小模型发 1 条极短测试（会创建 1 条临时会话并消耗极少配额，测完按返回的 `conversation_id` 清理）：

```powershell
$agyBin = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
$out = & $agyBin --model gemini-helium-low --output-format json -p "List any rules or docs paths loaded from your global AGENTS.md and 3 loaded custom skill names. No tool calls." | ConvertFrom-Json
$out.response
# 清理临时测试会话
& $agyBin conversations clean -y $out.conversation_id
```

---

## 7. 速查表

| 位置 | 作用 |
|---|---|
| `%USERPROFILE%\.config\opencode\opencode.json` | 启用 `opencode-antigravity-acp` 插件 |
| `%USERPROFILE%\.config\opencode\service.json` | 给 `opencode serve --service` 注入 `AGY_BIN`、`HTTPS_PROXY`、`NO_PROXY` |
| `%USERPROFILE%\.config\opencode\cli.json` | 注册 TUI 插件 `./plugins/agy-quota` |
| `%USERPROFILE%\.config\opencode\plugins\agy-quota\tui.tsx` | 侧栏配额进度条（带 `windowsHide: true` 与 `service.json` 代理兜底） |
| `%USERPROFILE%\.gemini\config\AGENTS.md` | 用 `@[label](path)` 引用 OpenCode 全局 `AGENTS.md`（原生自动载入） |
| `%USERPROFILE%\.gemini\config\skills.json` | 挂载 OpenCode `skills` 目录与多级技能子目录（原生自动发现） |
