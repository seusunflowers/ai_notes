# 在 Windows 上让 OpenCode 仅自身走代理（不污染全局环境变量）

> 面向 agent 的操作手册。解决「opencode 连 Gemini 报
> `ECONNREFUSED: Unable to connect. Is the computer able to access the url?`，
> 但 curl 能通」的问题，并避免把 `HTTPS_PROXY` / `NODE_USE_ENV_PROXY` 写进
> Windows 用户级环境变量而影响本机其他应用。
>
> 实测环境：
> - 当前（2026-12-23）：Windows / `@opencode/cli` `2.6.7`（Bun 构建）/ Clash Verge Rev
>   （`verge-mihomo.exe`，mixed-port `7897`）
> - 历史：Node v24.15.0 / opencode `2.4.5`（Node 构建）、`2.5.1`（Bun 构建）

---

## 0. 症状与根因对照

| # | 症状 | 根因 | 章节 |
|---|---|---|---|
| 1 | opencode 连 Gemini 报 `ECONNREFUSED: Unable to connect...`；Node fetch 报 `UND_ERR_CONNECT_TIMEOUT` | 旧版 Node 构建的 `fetch`（undici）默认不读 `HTTPS_PROXY`；新版 Bun 构建虽读环境代理，但服务进程没注入代理变量 | §1 §2 |
| 2 | curl / git 能通，于是判断"网络没问题" | curl 默认读 `HTTPS_PROXY`，Node 默认不读——**两者行为不同** | §1 |
| 3 | 设了代理变量后，**关掉代理节点**连国内模型（deepseek / moonshot / longcat / tokenplan）也 `ECONNREFUSED` | 所有 https 都被送进代理，而 `NO_PROXY` 没放行国内域名 | §3 |
| 4 | 重启后变量像失效了 | 变量只是父进程**运行时注入**（注册表和 `service.json` 都为空），或没重启服务进程 | §4 |
| 5 | opencode 2.5.x / 2.6.x 改了注册表变量，`opencode service restart` 后仍然超时 | 服务由旧进程派生重启、继承旧环境；托管服务的环境变量要写进私有配置 `service.json`（`opencode service set env`） | §2.2 |
| 6 | 按旧方案写了用户级环境变量后，**其他工具受影响**（关代理时 `pip`/`uv`/`git`/`curl`/Node 24+ 全挂，或国内镜像/校园网直连站点被强行送进代理） | Windows 用户级环境变量（`HKCU\Environment`）会被当前用户新启动的**所有进程**继承，不只影响 opencode | §2.2–§2.4 |

**关键判据**：

- `Unable to connect. Is the computer able to access the url?` = AI SDK 的连接失败包装；
  先用 §1 探针区分"直连被墙"还是"代理没生效"。
- curl 通、Node 不通 ⇒ 一定是 Node 没走代理，**不要**去查 Clash 配置。
- 代理端口不是 `7897` 时，本文所有 `7897` 都要替换（见 §2）。
- **默认原则**：优先用 §2.2 把代理变量**隔离进 OpenCode 私有服务配置**，不要往 Windows
  用户级环境变量写全局 `HTTPS_PROXY` / `NODE_USE_ENV_PROXY`。

---

## 1. 探测（先跑，别凭猜测改配置）

```powershell
# opencode 版本（2.5+ / 2.6+ 为 Bun 构建，支持 service set/get env）
opencode --version

# 托管服务私有配置（推荐落盘位置，仅作用于 opencode 服务）
opencode service get env

# Node 版本（仅旧版 Node 构建或排查 Node 脚本时需要 >= 24）
node -v

# 当前进程的代理相关变量（注意：进程级有值 != 托管服务或注册表有值）
node -p "JSON.stringify({use:process.env.NODE_USE_ENV_PROXY,https:process.env.HTTPS_PROXY,no:process.env.NO_PROXY})"

# 检查是否存在污染全局的注册表变量（理想状态：User / Machine 都为空）
foreach ($n in 'NODE_USE_ENV_PROXY','HTTPS_PROXY','NO_PROXY') {
  "User  $n = " + [Environment]::GetEnvironmentVariable($n,'User')
  "Mach  $n = " + [Environment]::GetEnvironmentVariable($n,'Machine')
}

# 代理端口是否在监听（Clash mixed-port）
Get-NetTCPConnection -State Listen -LocalPort 7897 -ErrorAction SilentlyContinue |
  Select-Object LocalAddress,LocalPort,OwningProcess

# 对比探针：先清空当前 shell 的代理变量，测 Node 直连 Gemini——期望：超时/连接失败
Remove-Item Env:NODE_USE_ENV_PROXY,Env:HTTPS_PROXY,Env:HTTP_PROXY,Env:ALL_PROXY -ErrorAction SilentlyContinue
node -e "fetch('https://generativelanguage.googleapis.com/v1beta/models',{signal:AbortSignal.timeout(8000)}).then(r=>console.log('direct google',r.status)).catch(e=>console.log('direct google ERR',e.cause&&e.cause.code||e.name))"

# 同一请求强制走代理——期望：返回 HTTP 状态码（400/401 都算通）
$env:NODE_USE_ENV_PROXY='1'; $env:HTTPS_PROXY='http://127.0.0.1:7897'
node -e "fetch('https://generativelanguage.googleapis.com/v1beta/models',{signal:AbortSignal.timeout(8000)}).then(r=>console.log('proxy google',r.status)).catch(e=>console.log('proxy google ERR',e.cause&&e.cause.code||e.name))"
Remove-Item Env:NODE_USE_ENV_PROXY,Env:HTTPS_PROXY -ErrorAction SilentlyContinue
```

> 最后两条要对比着看：**直连失败 + 代理成功** = 需要给 opencode 配代理。
> 若两条都失败，先修代理本身（Clash 端口、节点可用性），不要改 opencode。

---

## 2. 根因与推荐修复（仅对 OpenCode 生效）

### 2.1 根因

- **旧版 Node 构建（如 2.4.5）**：Node.js 的 `fetch`（undici）**默认不使用**
  `HTTP_PROXY` / `HTTPS_PROXY`；从 Node 24 起需设 `NODE_USE_ENV_PROXY=1` 才开启。
  实测（本机）：
  ```
  直连  https://generativelanguage.googleapis.com  -> ERR TimeoutError (UND_ERR_CONNECT_TIMEOUT)
  经代理 https://generativelanguage.googleapis.com  -> 400   （连通）
  设 NODE_USE_ENV_PROXY=1 后同一 fetch             -> 400   （连通）
  ```
- **新版 Bun 构建（`@opencode/cli@2.5.x` / `2.6.x`，当前实测 `2.6.7`）**：
  `bin/opencode.exe` 是 **Bun 编译的单文件**，不是系统 Node。Bun 的 `fetch`
  **直接认** `HTTPS_PROXY` / `NO_PROXY`，**不需要** `NODE_USE_ENV_PROXY`（该变量只影响
  Bun 的 `node:http` 兼容层；不写入还能避免把 `NODE_USE_ENV_PROXY=1` 传递给子进程里的
  Node 24+ 程序）。
- **为什么不用用户级环境变量**：写入 `HKCU\Environment` 会同时影响 `curl`、`git`、
  `pip`/`uv`、`conda`、`npm`、Python `requests`/`httpx`、Go/Rust CLI 以及所有 Node 24+
  进程。关掉 Clash 时这些工具会报 `ECONNREFUSED 127.0.0.1:7897`；开着 Clash 时国内镜像
  或校园网 IP 授权站点（如学术数据库下载）也可能被强制绕代理。

### 2.2 推荐方案：写入 OpenCode 托管服务私有配置（`service.json`）

只修改 OpenCode 托管服务（`opencode serve --service`）的私有配置，**不碰 Windows
用户级/系统级环境变量**：

```powershell
opencode service set env HTTPS_PROXY http://127.0.0.1:7897
opencode service set env NO_PROXY "127.0.0.1,localhost,::1,opencode.ai,api.deepseek.com,api.moonshot.ai,api.moonshot.cn,api.longcat.chat,discovery-api.intern-ai.org.cn"
opencode service get env        # 确认写入
```

**注意事项**：

- 每次执行 `opencode service set env` 都会**停掉正在运行的后台服务**（若在 OpenCode
  会话内执行，会打断当前会话/子进程）。如果必须在活跃会话内无中断修改，可直接编辑
  `~/.config/opencode/service.json`（本机软链接至
  `E:\LLM\OpenCode\config\opencode\service.json`）的 `env` 对象，保留原有的
  `port`、`password`、`AGY_BIN` 等字段不动，再用 `opencode service get env` 确认；
  **改动会在下次完全重启 OpenCode / 服务后生效**。
- `NO_PROXY` **务必包含 `discovery-api.intern-ai.org.cn`**（TokenPlan）以及
  `127.0.0.1,localhost,::1`（`opencode` 本地 provider 走 `http://127.0.0.1:17321`）。
- **不要**往 `service.json` 加 `NODE_USE_ENV_PROXY=1`，除非你明确遇到 Bun `node:http`
  兼容层的代理问题。
- 若环境里存在 `GEMINI_API_KEY` 且走 ACP 的 Antigravity 模型撞免费层 `limit: 0`，
  再额外设置（仅在确实存在 `GEMINI_API_KEY` 且要走个人 OAuth 时添加）：
  ```powershell
  opencode service set env ANTIGRAVITY_ACP_AUTH_METHOD oauth-personal
  ```
- `--standalone` / `serve` 模式**不读** `service.json`，只读启动进程的环境，见 §2.3。

### 2.3 CLI / `--standalone` / `serve` 模式：局部包装脚本（仍不污染全局）

如果经常直接运行 `opencode --standalone` 或 `opencode serve`，不要写全局用户变量，
改用局部作用域包装：

- **PowerShell**：把下面函数放进 `$PROFILE`（Windows PowerShell 5.1 为
  `~\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1`；先确认
  `Get-ExecutionPolicy -Scope CurrentUser` 允许运行本地脚本，避免启动报错）：

  ```powershell
  function opencode {
    $oldHttps = $env:HTTPS_PROXY; $oldNo = $env:NO_PROXY; $oldNode = $env:NODE_USE_ENV_PROXY
    try {
      $env:HTTPS_PROXY = 'http://127.0.0.1:7897'
      $env:NO_PROXY = '127.0.0.1,localhost,::1,opencode.ai,api.deepseek.com,api.moonshot.ai,api.moonshot.cn,api.longcat.chat,discovery-api.intern-ai.org.cn'
      # 仅旧版 Node 构建或遇到 node:http 兼容问题时取消下一行注释
      # $env:NODE_USE_ENV_PROXY = '1'
      & 'C:\Users\95330\AppData\Roaming\npm\node_modules\@opencode\cli\bin\opencode.exe' @args
    } finally {
      $env:HTTPS_PROXY = $oldHttps; $env:NO_PROXY = $oldNo; $env:NODE_USE_ENV_PROXY = $oldNode
    }
  }
  ```

- **`cmd.exe`**：新建单独的 `opencode-proxy.cmd`，用 `SETLOCAL` 包住变量后调用
  `opencode.exe %*`。
- **不要**直接修改 npm 自动生成的 `AppData\Roaming\npm\opencode.cmd`（升级
  `@opencode/cli` 会被覆盖；且本机 `PATH` 中
  `...\@opencode\cli\bin` 排在 `AppData\Roaming\npm` 之前，直接改 `.cmd` 也不一定生效）。

### 2.4 清理旧方案遗留的全局用户级环境变量

如果你之前按旧手册写过用户级环境变量，迁移到 §2.2 后执行下面命令清理（**已运行的
OpenCode 进程仍保留内存里的旧环境，不会立刻断线；新开的终端和其他应用将不再被污染**）：

```powershell
[Environment]::SetEnvironmentVariable('NODE_USE_ENV_PROXY', $null, 'User')
[Environment]::SetEnvironmentVariable('HTTPS_PROXY', $null, 'User')
[Environment]::SetEnvironmentVariable('NO_PROXY', $null, 'User')

# 确认已清空（三行都应为空）
foreach ($n in 'NODE_USE_ENV_PROXY','HTTPS_PROXY','NO_PROXY') {
  "User $n = " + [Environment]::GetEnvironmentVariable($n,'User')
}
```

然后**完全退出并重启 OpenCode**（以及此前已打开、想摆脱全局代理的其他终端/工具）。

> 仅当你必须在**无法用包装脚本**的老版本 Node 构建上临时排查时，才考虑临时给单个终端设
> `$env:NODE_USE_ENV_PROXY='1'` / `$env:HTTPS_PROXY=...` / `$env:NO_PROXY=...`，不要再写回
> `User` 注册表。

### 2.5 隔离边界提醒（OpenCode 内部子进程）

§2.2 能完全隔离 OpenCode 与电脑上的**其他应用**，但 **OpenCode 自己派生出来的子进程**
（shell 工具命令、MCP 服务如 `scansci-pdf` / `ieee-xplore`、ACP 插件）仍会继承服务进程的
`HTTPS_PROXY` 和 `NO_PROXY`。

- 这对需要访问外网的插件/MCP 是有利的；
- 若在 OpenCode 对话里运行依赖**直连或校园网 IP**的脚本，可在该条命令/脚本里临时清掉代理：
  ```powershell
  Remove-Item Env:HTTPS_PROXY,Env:HTTP_PROXY,Env:ALL_PROXY,Env:NODE_USE_ENV_PROXY -ErrorAction SilentlyContinue
  ```
  或把对应域名补进 `service.json` 的 `NO_PROXY` 后重启服务。

---

## 3. 反向陷阱：代理关掉后国内模型也会挂

只要给 OpenCode 配了 `HTTPS_PROXY`，所有未命中的 https 请求都会送进代理。
`NO_PROXY` 若只含 `127.0.0.1,localhost,::1`，则国内模型域名（直连可达）也会被
强行走代理；代理一关，全部 `ECONNREFUSED`。

实测（把 `HTTPS_PROXY` 指向死端口模拟"代理关闭"）：

```
未加 NO_PROXY：api.deepseek.com / api.moonshot.cn / discovery-api.intern-ai.org.cn
               -> ERR ECONNREFUSED 127.0.0.1:9   （全挂）
加 NO_PROXY 后：同三个域名 -> 401 / 404 / 404   （直连成功）
```

2026-12-23 在清空全部代理变量条件下实测直连可达性：

| 域名 | 实测直连状态 | 来源 / 用途 |
|---|---|---|
| `opencode.ai` | `200` | OpenCode 官方域 |
| `api.deepseek.com` | `401` | `@ai-sdk/openai-compatible`（DeepSeek） |
| `api.moonshot.ai` | `404` | `@ai-sdk/openai-compatible`（Moonshot 国际） |
| `api.moonshot.cn` | `404` | Moonshot 国内 |
| `api.longcat.chat` | `200` | `~/.cache/opencode/models.json` 的 `longcat.api` |
| `discovery-api.intern-ai.org.cn` | `404` | `~/.config/opencode/opencode.json` 的 `providers.tokenplan.settings.baseURL` |

> **不要把 `generativelanguage.googleapis.com` 放进 `NO_PROXY`**——它直连本就不通，
> 必须走代理。

新增国内 provider 时，把它的域名补进 `service.json` 的 `NO_PROXY`（并同步更新 §2.3
包装脚本，如果有用的话）。

---

## 4. 重启后验证

```powershell
# 1) 确认全局用户级环境变量已清空（三行都应为空，保证不污染其他应用）
foreach ($n in 'NODE_USE_ENV_PROXY','HTTPS_PROXY','NO_PROXY') {
  "User $n = " + [Environment]::GetEnvironmentVariable($n,'User')
}

# 2) 确认 OpenCode 托管服务私有配置已生效（应含 HTTPS_PROXY 与完整 NO_PROXY，无 NODE_USE_ENV_PROXY）
opencode service get env

# 3) 模拟代理关闭：代理指向死端口，NO_PROXY 国内模型仍应直连（期望 200/401/404，不是 ECONNREFUSED）
$env:NODE_USE_ENV_PROXY='1'
$env:HTTPS_PROXY='http://127.0.0.1:9'
$env:NO_PROXY='127.0.0.1,localhost,::1,opencode.ai,api.deepseek.com,api.moonshot.ai,api.moonshot.cn,api.longcat.chat,discovery-api.intern-ai.org.cn'
node -e "Promise.all(['https://opencode.ai','https://api.deepseek.com','https://api.moonshot.ai/v1','https://api.moonshot.cn/v1','https://api.longcat.chat/openai','https://discovery-api.intern-ai.org.cn/v1'].map(u=>fetch(u,{signal:AbortSignal.timeout(8000)}).then(r=>console.log(u,r.status)).catch(e=>console.log(u,'ERR',e.cause&&e.cause.code||e.name))))"
Remove-Item Env:NODE_USE_ENV_PROXY,Env:HTTPS_PROXY,Env:NO_PROXY -ErrorAction SilentlyContinue

# 4) 在新开的普通终端（非 OpenCode 内）确认其他应用不再继承代理（输出应为 {}）
node -p "JSON.stringify({use:process.env.NODE_USE_ENV_PROXY,https:process.env.HTTPS_PROXY,no:process.env.NO_PROXY})"
```

- **验证 OpenCode 服务本身走代理**：在重启后的 OpenCode 里用 `webfetch` 取
  `https://www.google.com/generate_204`，返回 `EmptyBody … 204` 即为通（直连是超时）。
  比跑模型快得多，模型可能因配额 `429`。

**判据**：

- 第 1 步非空 → 仍有全局用户级变量残留，按 §2.4 清理。
- 第 2 步缺少 `HTTPS_PROXY` 或 `discovery-api.intern-ai.org.cn` → 按 §2.2 补全并重启服务。
- 第 3 步出现 `ECONNREFUSED` → `NO_PROXY` 未匹配或漏了域名，代理关闭时国内模型会断。
- 第 4 步若仍有值 → 上游启动器/终端配置动态注入了变量，需检查父进程环境。

---

## 5. 排查清单

1. 先分清"直连被墙"还是"代理没生效"：跑 §1 对比探针。
2. `opencode service get env` 里是否有 `HTTPS_PROXY` 和完整的 `NO_PROXY`？修改后是否
   **完全退出并重启了 OpenCode 服务**？
3. 代理端口是否正确（Clash 改了端口就要同步 `service.json` 的 `HTTPS_PROXY`）？
4. 代理是否真的在监听（§1 的 `Get-NetTCPConnection`）？
5. 全局 `User` 注册表是否已清空（§4 第 1 步），避免影响其他应用？
6. 若用了 `--standalone` / `serve`，是否走了 §2.3 的包装脚本？
7. 若以上都正常但仍报错，看 opencode 日志：
   `~/.local/share/opencode/log/opencode.log`；同时检查是否残留多个
   `opencode.exe serve --service` 进程。

**不要做**：
- 不要改 Clash 配置来解决 Node/opencode 未走代理的问题（curl 能通说明 Clash 没问题）；
- 不要默认把 `HTTPS_PROXY` / `NODE_USE_ENV_PROXY` 写进 Windows 用户级环境变量；
- 不要把 Google 域名加进 `NO_PROXY`；
- 不要只设 `NODE_USE_ENV_PROXY` 而不设 `HTTPS_PROXY`（没有代理地址，开了也没用）；
- 不要直接改 npm 生成的 `opencode.cmd`（升级会被覆盖）。

---

## 附录 A. Gemini API key 与 Google AI Pro

**订阅 ≠ API key**。API key 在 Google AI Studio 免费创建、按量计费；
Google AI Pro / Ultra 给的是 AI Studio 网页端更高配额（**不能**用于 API），
外加 2026-11 起每月 Google Cloud credits（Pro $10 / Ultra $40 或 $100），
需在 AI Studio 主动领取并绑定到付费 API key（Prepay 需先充 $5 才会生效）。

opencode 认的环境变量：`GEMINI_API_KEY`（也接受 `GOOGLE_API_KEY`、
`GOOGLE_GENERATIVE_AI_API_KEY`）。凭据也可存进 opencode 凭据库，
换新 key 在同一集成入口更新，不用改 `opencode.json`。

排查 key 是否有效：经代理请求
`https://generativelanguage.googleapis.com/v1beta/models?key=<KEY>`，
返回模型列表（200）即有效；返回 400/401 且已确认代理通，则 key 本身有问题。

参考：
- https://aistudio.google.com/docs/google-ai-plans
- https://ai.google.dev/gemini-api/docs/billing
