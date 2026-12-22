# 在 Windows 上让 OpenCode 走代理：Node 的 `NODE_USE_ENV_PROXY`

> 面向 agent 的操作手册。解决「opencode 连 Gemini 报
> `ECONNREFUSED: Unable to connect. Is the computer able to access the url?`，
> 但 curl 能通」的问题。
>
> 实测环境：Windows / Node v24.15.0 / opencode 2.4.5 / Clash Verge Rev
> （`verge-mihomo.exe`，mixed-port `7897`）。

---

## 0. 症状与根因对照

| # | 症状 | 根因 | 章节 |
|---|---|---|---|
| 1 | opencode 连 Gemini 报 `ECONNREFUSED: Unable to connect...`；Node fetch 报 `UND_ERR_CONNECT_TIMEOUT` | **Node 的 `fetch`（undici）默认不读 `HTTPS_PROXY`**，opencode 直连被墙 | §1 §2 |
| 2 | curl / git 能通，于是判断"网络没问题" | curl 默认读 `HTTPS_PROXY`，Node 不读——**两者行为不同** | §1 |
| 3 | 设了代理变量后，**关掉代理节点**连国内模型（deepseek / moonshot / longcat）也 `ECONNREFUSED` | 所有 https 都被送进代理，而 `NO_PROXY` 没放行国内域名 | §3 |
| 4 | 重启后变量像失效了 | 这些变量是父进程**运行时注入**的（注册表 User/Machine 为空，仅进程级有值），或没重启进程 | §4 |
| 5 | opencode 2.5.x 上按 §2.2 写了注册表变量，`opencode service restart` 后仍然超时 | 服务由旧服务重启、继承旧环境；V2.5.1 是 Bun 构建，落盘要用 `opencode service set env` | §2.3 |

**关键判据**：

- `Unable to connect. Is the computer able to access the url?` = AI SDK 的连接失败包装；
  先用 §1 的 Node fetch 探针区分"直连被墙"还是"代理没生效"。
- curl 通、Node 不通 ⇒ 一定是 Node 没走代理，**不要**去查 Clash 配置。
- 代理端口不是 `7897` 时，本文所有 `7897` 都要替换（见 §2）。

---

## 1. 探测（先跑，别凭猜测改配置）

```powershell
# Node 版本（NODE_USE_ENV_PROXY 需要 Node >= 24）
node -v

# 当前进程的代理相关变量（注意：进程级有值 != 注册表有值）
node -p "JSON.stringify({use:process.env.NODE_USE_ENV_PROXY,https:process.env.HTTPS_PROXY,no:process.env.NO_PROXY})"

# 注册表里是否持久化（User / Machine 都为空 = 只是运行时注入）
foreach ($n in 'NODE_USE_ENV_PROXY','HTTPS_PROXY','NO_PROXY') {
  "User  $n = " + [Environment]::GetEnvironmentVariable($n,'User')
  "Mach  $n = " + [Environment]::GetEnvironmentVariable($n,'Machine')
}

# 代理端口是否在监听（Clash mixed-port）
Get-NetTCPConnection -State Listen -LocalPort 7897 -ErrorAction SilentlyContinue |
  Select-Object LocalAddress,LocalPort,OwningProcess

# Node fetch 直连 Gemini（不设代理）——期望：超时/连接失败
node -e "fetch('https://generativelanguage.googleapis.com/v1beta/models',{signal:AbortSignal.timeout(8000)}).then(r=>console.log('direct google',r.status)).catch(e=>console.log('direct google ERR',e.cause&&e.cause.code||e.name))"

# 同一请求强制走代理——期望：返回 HTTP 状态码（400/401 都算通）
node -e "fetch('https://generativelanguage.googleapis.com/v1beta/models',{signal:AbortSignal.timeout(8000)}).then(r=>console.log('proxy google',r.status)).catch(e=>console.log('proxy google ERR',e.cause&&e.cause.code||e.name))"
```

> 最后两条要对比着看：**直连失败 + 代理成功** = 问题 1 成立。
> 若两条都失败，先修代理本身（Clash 端口、节点可用性），不要改 opencode。

---

## 2. 根因与修复

### 2.1 根因

Node.js 的 `fetch`（undici）**默认不使用** `HTTP_PROXY` / `HTTPS_PROXY` 环境变量。
从 Node 24 起可用 `NODE_USE_ENV_PROXY=1` 显式开启（默认关闭）。

opencode 是 Node 程序，它调 Gemini API 时走 Node fetch：
- 不设该变量 → 直连 `generativelanguage.googleapis.com` → 本机直连被阻断 →
  连接失败。
- curl 能通是因为 curl 默认读 `HTTPS_PROXY`，与 Node 无关。

实测（本机）：

```
直连  https://generativelanguage.googleapis.com  -> ERR TimeoutError (UND_ERR_CONNECT_TIMEOUT)
经代理 https://generativelanguage.googleapis.com  -> 400   （连通）
设 NODE_USE_ENV_PROXY=1 后同一 fetch             -> 400   （连通）
```

### 2.2 修复：写入用户级环境变量（可整段粘贴）

```powershell
[Environment]::SetEnvironmentVariable('NODE_USE_ENV_PROXY','1','User')
[Environment]::SetEnvironmentVariable('HTTPS_PROXY','http://127.0.0.1:7897','User')
[Environment]::SetEnvironmentVariable('NO_PROXY','127.0.0.1,localhost,::1,api.deepseek.com,api.moonshot.ai,api.longcat.chat,discovery-api.intern-ai.org.cn','User')

# 确认写入
foreach ($n in 'NODE_USE_ENV_PROXY','HTTPS_PROXY','NO_PROXY') {
  "User $n = " + [Environment]::GetEnvironmentVariable($n,'User')
}
```

**然后必须完全退出 opencode 再启动**（环境变量只在进程启动时继承；当前会话仍是旧环境）。

### 2.3 V2.5.1（Bun 构建）实测补充：把变量写进托管服务

`@opencode/cli@2.5.x` 的 `bin/opencode.exe` 是 **Bun 1.4 编译的单文件**，不是系统 Node。
实测结论（2026-12，本机 Clash mixed-port 7897）：

- Bun 的 `fetch` **直接认** `HTTPS_PROXY`/`NO_PROXY`，不需要 `NODE_USE_ENV_PROXY`
  （该变量只影响 Bun 的 `node:http` 兼容层，留着无害）。§2.2 的注册表写法对
  **CLI 进程**有效，但**不会**进后台服务。
- 后台服务由客户端进程派生，`opencode service restart` 是**旧服务自己重启自己**，
  新进程继承旧环境 → 改注册表后 restart 一百次也不会生效（症状：注册表有值，
  `node -p process.env.HTTPS_PROXY` 在 shell 工具里仍为空）。
- 正确落盘位置是托管服务的私有配置：

```powershell
opencode service set env HTTPS_PROXY http://127.0.0.1:7897
opencode service set env NO_PROXY "127.0.0.1,localhost,::1,opencode.ai,api.deepseek.com,api.moonshot.ai,api.moonshot.cn,api.longcat.chat"
opencode service get env        # 确认
```

每次 `set env` 都会**停掉正在运行的服务**（当前会话的 shell 会被打断，属正常，
客户端会自动重启）。`--standalone` / `serve` 不读这份配置，只读自己进程的环境。

- 验证服务是否真的走代理：用 `webfetch` 取 `https://www.google.com/generate_204`，
  返回 `EmptyBody … 204` 即为通（直连是超时）。比跑模型快得多，模型可能因配额 429。
- 走 ACP 的 Antigravity 模型还要额外一条，否则插件会因为你环境里有
  `GEMINI_API_KEY` 而自动选 `gemini-api-key` 认证，撞免费层 `limit: 0`：

```powershell
opencode service set env ANTIGRAVITY_ACP_AUTH_METHOD oauth-personal
```

---

## 3. 反向陷阱：代理关掉后国内模型也会挂

设了 `NODE_USE_ENV_PROXY=1` 后，Node 会把**所有** https 请求送进代理。
`NO_PROXY` 若只含 `127.0.0.1,localhost,::1`，则国内模型域名（直连可达）也会被
强行走代理；代理一关，全部 `ECONNREFUSED`。

实测（把 `HTTPS_PROXY` 指向死端口模拟"代理关闭"）：

```
未加 NO_PROXY：api.deepseek.com / api.moonshot.cn / discovery-api.intern-ai.org.cn
               -> ERR ECONNREFUSED 127.0.0.1:9   （全挂）
加 NO_PROXY 后：同三个域名 -> 401 / 404 / 404   （直连成功）
```

因此 §2.2 的 `NO_PROXY` 必须包含国内模型域名。域名来源：

| Provider | baseURL | 来源 |
|---|---|---|
| DeepSeek | `https://api.deepseek.com/v1` | `@ai-sdk/openai-compatible` 的 provider 定义 |
| Moonshot | `https://api.moonshot.ai/v1` | 同上 |
| LongCat | `https://api.longcat.chat/openai` | `~/.cache/opencode/models.json` 的 `longcat.api` |
| TokenPlan | `https://discovery-api.intern-ai.org.cn/v1` | `~/.config/opencode/opencode.json` |

> **不要把 `generativelanguage.googleapis.com` 放进 `NO_PROXY`**——它直连本就不通，
> 必须走代理。

新增国内 provider 时，把它的域名补进 `NO_PROXY`。

---

## 4. 重启后验证（不启动 opencode 也能跑）

```powershell
# 1) 变量是否被继承（必须能看到 api.deepseek.com）
node -p "process.env.NO_PROXY"

# 2) 模拟代理关闭：代理指向死端口，国内模型应仍能直连（期望 401/404，不是 ECONNREFUSED）
$env:NODE_USE_ENV_PROXY='1'
$env:HTTPS_PROXY='http://127.0.0.1:9'
node -e "Promise.all(['https://api.deepseek.com','https://api.moonshot.ai/v1','https://api.longcat.chat/openai'].map(u=>fetch(u,{signal:AbortSignal.timeout(8000)}).then(r=>console.log(u,r.status)).catch(e=>console.log(u,'ERR',e.cause&&e.cause.code||e.name))))"
Remove-Item Env:NODE_USE_ENV_PROXY
Remove-Item Env:HTTPS_PROXY

# 3) 模拟代理开启：国内模型仍直连、Google 走代理（期望 Google 返回状态码）
$env:NODE_USE_ENV_PROXY='1'
node -e "fetch('https://generativelanguage.googleapis.com/v1beta/models',{signal:AbortSignal.timeout(8000)}).then(r=>console.log('google',r.status)).catch(e=>console.log('google ERR',e.cause&&e.cause.code||e.name))"
Remove-Item Env:NODE_USE_ENV_PROXY
```

**判据**：

- 第 1 步若 `NO_PROXY` 仍是 `127.0.0.1,localhost,::1` → 你机器上这些变量是上游进程
  动态注入的，会覆盖注册表值。把结果记下来，改用「启动脚本里显式设置」的方案。
- 第 2 步出现 `ECONNREFUSED` → `NO_PROXY` 未生效，代理关闭时国内模型会断。

---

## 5. 排查清单

1. 先分清"直连被墙"还是"代理没生效"：跑 §1 两条探针。
2. `NODE_USE_ENV_PROXY=1` 是否写入并**重启 opencode**？
3. 代理端口是否正确（Clash 改了端口就要同步 `HTTPS_PROXY`）？
4. 代理是否真的在监听（§1 的 `Get-NetTCPConnection`）？
5. 关掉代理时国内模型是否仍可用（§4 第 2 步）？
6. 若以上都正常但仍报错，看 opencode 日志：
   `~/.local/share/opencode/log/opencode.log`。

**不要做**：改 Clash 配置来解决 Node 连接问题（curl 能通说明 Clash 没问题）；
把 Google 域名加进 `NO_PROXY`；只设 `NODE_USE_ENV_PROXY` 而不设 `HTTPS_PROXY`
（没有代理地址，开了也没用）。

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
