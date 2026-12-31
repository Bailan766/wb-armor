# wb-armor 1.5.0

WorkBuddy / CodeBuddy 本地反代 + 破甲 + 多源路由，供 Codex 与 DeepSeek Harness 使用。
日常操作使用简洁向导，维护操作集中在「高级设置」。

## 日常使用：一个入口，按向导接入

双击 **`启动.cmd`** 只打开界面，不会提前启动服务或改写客户端配置。

1. 点击 **「一键启动反代」**，默认读取 **WorkBuddy 国际版**凭据；已登录直接进入客户端选择，缺少授权时点「去登录」，在浏览器完成验证后自动进入下一步。国内版在「其他登录来源」中。
2. 勾选 **Codex / DeepSeek Harness / 两者**，确认 API 端口（默认 8790）和模型。
3. 点击 **「启动并自动接入」**，检查端口、启动反代，备份原配置后写入 API 地址与本地接入参数。完成页可打开客户端、复制地址、测试连接和撤销本次接入。

### 接入已有 WB2API（workbuddy2api-ui）

已经安装并启动 `baiyea/workbuddy2api-ui` 时，在首页点 **「接入已有 WB2API」**：

1. 在 WB2API 控制台授权 WorkBuddy 国际版账号，填写「API 接入」页的地址（默认 `http://127.0.0.1:7863/v1`）和 **API Key**。管理密钥不适用于此处。
2. 点 **「连接并读取模型」**，从服务实际返回的模型中选择；`global:` 国际版模型优先显示，完整 ID 原样保留。
3. 勾选 Codex / DeepSeek Harness，点 **「保存并自动接入」**。此模式直连已有 WB2API，不启动内置反代，也不读取它的账号 Token。

此入口目前连接本机 WB2API，支持自定义端口。它不会安装 WB2API 或代替你完成其浏览器授权。WB2API API Key 写入所选客户端的本地配置；偏好文件和向导运行记录不保存密钥。重新打开向导后需再次填写密钥。

「测试连接」按所选客户端各发送一次短请求：Codex 使用 Responses，DeepSeek Harness 使用 Chat Completions，会消耗少量账号额度。读取模型和写入配置成功不代表真实推理已通过，完成页会明确提示尚待测试。

「撤销本次接入」恢复当前窗口这次操作前的配置，包括原本不存在的文件；如果配置之后被手动修改或备份改变，会停止撤销，保留后续修改。撤销后重新打开客户端生效，后台服务保持运行。项目不提供程序更新的自动回滚脚本；更新前请备份整个项目目录，需回退时先运行 `python -m wbarmor stop` 并关闭界面，再恢复备份目录。客户端配置需另外通过「撤销本次接入」或操作前的配置备份恢复。

Token 不显示在界面，也不写入客户端配置。客户端使用固定的本地兼容 key `sk-local-ig5`；它不是上游账号 Token，也不是网络访问保护。API 仅监听本机回环地址。

DeepSeek Harness 通过 **web profile + 本次 patch** 打开，向导不改写全局 `DEEPSEEK_API_KEY`。桌面 Electron 应用有自己的配置，向导不会把 CLI 补丁当作已注入桌面应用。

选择的端口、来源、客户端与模型保存在项目内 `.wbarmor-ui.json`，不包含账号 Token。写入失败时恢复原客户端配置；已启动的服务可能继续在后台运行。停止服务、模型维护和其他低频操作在右上角 **「高级设置」** 中。

更新后请关闭旧控制台，再重新双击 `启动.cmd`。

## 一键安装（纯净环境，没装过也能跑）

双击仓库根目录 **`一键安装.cmd`**：winget 自动装 Python 3.12 / Node LTS（已装则跳过）→ bootstrap venv 与反代依赖 → 引导国际版/国内版双线登录（浏览器完成，一条没登录只 warn）→ 生成 Codex/DSH 配置 → 启动双线 → doctor 自检收尾。等价命令：`powershell -File scripts\setup.ps1`（`-SkipLogin`/`-NoStart` 可选）；已有 Python/Node 且已运行 bootstrap 时也可直接 `python -m wbarmor adv setup`。

只预览安装计划：`powershell -File scripts\setup.ps1 -Check`。即使缺少 Python/Node，也只列出计划，不安装依赖、不运行 bootstrap、不打开登录页、不生成配置、不启动服务。

反代运行依赖及传递依赖固定在 `gw/workbuddy2api/requirements.lock`；`scripts/bootstrap.ps1` 对新旧虚拟环境均按此清单安装并执行 `pip check`，安装失败返回非零退出码。升级依赖时需同步更新锁定清单，并重新执行测试和真实连接验证。

## 一分钟上手

```powershell
cd "<仓库目录>"
python -m wbarmor start          # 8788 国际 + 8789 国内 → 8792 → 8790；4097 按需启用
python -m wbarmor deploy codex   # ~/.codex/config.toml + 绝对路径 catalog
python -m wbarmor deploy dsh     # 写 config\dsh-wb.patch.yml，不碰 ~/.dsh/profiles
dsh --profile web --patch .\config\dsh-wb.patch.yml   # 叠加破甲段与 8790 路由
python -m wbarmor open dsh --profile desktop          # desktop 走 Electron 应用本体
python -m wbarmor status
```

图形界面：双击 `启动.cmd`，或 `Start-Process pythonw gui\app.py`。

## 结构

```
wbarmor\core.py     纯函数内核：token、模型目录、部署、服务控制、破甲、载荷、日志
wbarmor\cli.py      python -m wbarmor（6 个高频命令 + adv 收纳其余）
gui\app.py          国际版引导、已有 WB2API 接入、连接测试与撤销
gui\advanced.py     高级维护面板
wbarmor\wb2api.py   本机 WB2API 模型发现与协议验证
scripts\            start-all / supervisor / bootstrap / launch-app / open-codex / patch-armor / logs / start-wb8788
lib\                log.mjs（Node JSONL）、wlog.ps1（PowerShell JSONL）
src\                ig5-bridge.mjs（8790）、opencode-bridge.mjs（8792）
gw\workbuddy2api\   反代源码（8788 国际 / 8789 国内双实例）
vendor\             IG5 载荷（flash / full / lazy）
config\             catalog 样本、dsh-wb.patch.yml（deploy dsh 生成）
attic\              归档：一次性 _patch_/_sync_ 脚本、旧 repair/fix-window/start-proxy
```

## CLI（只记 6 个）

| 命令 | 作用 |
|---|---|
| `status` | 端口（8788/8789/8790/8792）+ `/health`（含双线计数）；可选 4097 单列 |
| `start` / `stop` | 起/停全链路（`stop` 连可选的 4097 一起收） |
| `deploy [all\|codex\|dsh]` | 生成 Codex config 与 `config\dsh-wb.patch.yml` |
| `open codex\|dsh [--profile P]` | 启动客户端；`desktop` 走应用本体 |
| `logs [--tail N] [--comp NAME]` | 合并查看 JSONL 日志 |

其余低频动作（token / inject / models / armor / probe / payload / tasks / token-browser / sync-catalog / doctor / setup）统一挂在 `python -m wbarmor adv <cmd>` 下，一级命令面不再增长。

双线：国际版（8788，`~/.workbuddy-ai-session.json`）与国内版（8789，`~/.codebuddy-session.json`）同时反代，`WB_UPSTREAMS=intl|cn|both` 开关（默认 both，GUI 端口框里也可勾选，重启生效）。模型列表双线合并，国内模型 id 带 `cn/` 前缀（如 `cn/deepseek-v4.1-flash`），裸 id 走国际线兼容旧配置；一条线没登录只在 doctor 里 warn，不拖垮另一条。

链路不对劲先自检：`python -m wbarmor adv doctor` 一次查端口、bridge health、token 剩余天数、catalog、payload 与工具链，每项失败都带修复命令；`--json` 出机器可读报告，`--strict` 让 warn 也返回非零退出码（挂计划任务/脚本用）。

Codex 链路才需要的 4097：`$env:WB_CODEX=1; python -m wbarmor start`。

## 模型选择

内置反代向导提供本机 catalog 中的模型候选，也可填写完整模型 ID；已有 WB2API 模式从其 `/v1/models` 读取真实列表，写入前再次核对所选模型。账号可见模型及实际协议能力需以连接测试为准。
CLI 等价：`python -m wbarmor adv models --set deepseek-v4.1-flash-sg`。

## 日志

统一 JSONL：`logs/launcher.log`（启动与 GUI 事件）、`logs/ig5-*.log`、`logs/oc-*.log`、`logs/<port>.err.log`。
查看：`python -m wbarmor logs --comp launcher --tail 20` 或 `scripts\logs.ps1 -Comp launcher`。

## 工程约定

- 路径全部脚本自定位（`__file__` / `$PSScriptRoot`），目录名带空格或中文均可；
- PowerShell 脚本必须存为 **UTF-8 with BOM**，否则 PS 5.1 按 ANSI 解析中文会语法错；
- `.payload` 读取时去 BOM；Python 输出统一按 utf-8 重编码，避免 GBK 控制台崩溃。

## 已知边界

- 2026-12-31 实测：`deepseek-v4.1-flash` 的普通 Responses 请求通过，但 Codex CLI 完整会话被上游通道验证拒绝，当前版本尚未通过 Codex 端到端验收；健康检查、模型列表或短连接测试成功不能替代实际客户端验收。
- 端口全局独占，同机不能同时跑两套；
- `deploy dsh` 只生成仓库内的 `config/dsh-wb.patch.yml` 覆盖层；已有补丁备份为 `.yml.bak`，不改写 `~/.dsh/profiles`。运行时需传入 `--patch`；
- 免费档（8792）无工具协议，仅文本；主链路 429 时自动兜底到免费档。
