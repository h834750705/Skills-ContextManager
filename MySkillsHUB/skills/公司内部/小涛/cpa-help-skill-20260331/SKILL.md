---
name: CPA自助维护助手
description: 全自动管理 CLIProxy 代理池的认证文件。支持新增、扫描盘点、清理、水位自动补齐、导出备份。
---

# CPA自助维护助手 (CPA Auto-Assistant)

代理池全自动化维护工具，通过 `cpa.py` 统一入口执行。所有凭证获取请求统一走 `curl_cffi` Session（代理 + TLS 指纹伪装）。

## 执行环境准备（每次执行前必须）

### 1. 虚拟环境

检查本 Skill 目录下是否已有 `.venv`：

```bash
ls <本skill目录>/.venv/bin/activate 2>/dev/null
```

- **如果存在** → 激活并进入 scripts 目录：
  ```bash
  source <本skill目录>/.venv/bin/activate
  cd <本skill目录>/scripts/
  ```
- **如果不存在** → 创建虚拟环境、安装依赖、再进入：
  ```bash
  python3 -m venv <本skill目录>/.venv
  source <本skill目录>/.venv/bin/activate
  pip install -r <本skill目录>/requirements.txt
  cd <本skill目录>/scripts/
  ```

> 所有 `<本skill目录>` 指的是 SKILL.md 所在的目录。

### 2. 配置文件

检查 `~/.cpa_config.json` 是否存在且包含必要字段（按**当前电脑**单独配置）：

```bash
cat ~/.cpa_config.json 2>/dev/null
```

- **如果文件存在且包含 `cli_proxy_url` 和 `cli_proxy_key`** → 直接执行命令
- **如果文件不存在或缺少关键配置** → 询问用户以下信息，然后**直接写入配置文件**（不要运行 `python cpa.py setup`，该命令需要交互式终端）：
  1. CLIProxy 服务地址（如 `http://127.0.0.1:8317`）
  2. 管理密码（每台机器单独提供，禁止写死）
  3. 网络代理地址（每台机器单独提供，禁止写死）

写入格式：
```json
{
  "cli_proxy_url": "用户提供的地址",
  "cli_proxy_key": "用户提供的密码",
  "network_proxy": "用户提供的当前机器可用代理地址"
}
```
写入后设置权限：`chmod 600 ~/.cpa_config.json`

## 命令一览

| 命令 | 说明 | 示例 |
|------|------|------|
| `auto [阈值]` | **推荐。** 扫描→清理死号→补差额至目标战力 | `python cpa.py auto 5.0` |
| `status` | 只读盘点，逐个验证凭证健康度 | `python cpa.py status` |
| `add [数量]` | 无视现状，直接新增指定数量凭证 | `python cpa.py add 3` |
| `clean` | 盘点 + 删除死号（非交互模式下自动确认删除） | `python cpa.py clean` |
| `export` | 导出所有凭证为本地 JSON 备份 | `python cpa.py export` |
| `setup` | 交互式配置向导（⚠️ 仅限人工终端，agent 请直接写配置文件） | `python cpa.py setup` |


## 配置优先级

所有设置按以下优先级读取：**环境变量 > ~/.cpa_config.json > 交互输入/报错**

| 配置项 | 环境变量 | 配置文件键 | 默认行为 |
|------|------|------|----------|
| CLIProxy 服务端点 | `CLI_PROXY_URL` | `cli_proxy_url` | 无默认，必须配置 |
| CLIProxy 管理密码 | `CLI_PROXY_KEY` | `cli_proxy_key` | `~/.cliproxy_mgmt_key` 缓存 |
| 本地 HTTP 代理地址 | `NETWORK_PROXY` | `network_proxy` | CN/HK 必须显式提供当前机器可用代理 |

## 非交互模式注意事项

配置文件就绪后，以下命令均可在非交互环境（AI agent）中直接执行：

```bash
python cpa.py status
python cpa.py auto 5.0
python cpa.py add 3
python cpa.py clean
python cpa.py export
```

> **⚠️ 重要行为差异：** 非交互模式下 `clean` 和 `auto` 会**自动确认删除**失效凭证，不会弹出确认提示。

## 常见错误与排障

| 错误现象 | 原因 | 处理方式 |
|----------|------|----------|
| 网络超时 / 连接被拒 | 代理地址不可用或目标服务宕机 | 检查 `network_proxy` 配置，确认代理可用 |
| `unsupported_email` / `not supported` | 被拒，正常现象 | 无需干预，脚本会自动跳过并重试下一个 |
| `401 Unauthorized` / 密码无效 | 管理密码错误或过期 | 重新写入 `~/.cpa_config.json` 中的 `cli_proxy_key` |
| `邮箱授权失效 (HTTP 403)` | 邮箱 API token 过期 | 自动重试即可，若持续失败则重新运行命令 |
| `获取验证码超时` | 邮箱服务延迟或邮件未送达 | 等待片刻后重新运行，通常是临时性问题 |
| `代理 IP 在国内/香港` | 代理出口在受限区域 | 更换代理节点至海外（非 CN/HK） |
