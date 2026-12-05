# Agent 部署指南

本文给出 GeoBoundary MCP 在 Claude Desktop / Claude Code / Codex / Cursor 的部署方式。
源代码仓库：<https://github.com/Neiyako/geoboundary>。

## 1. 前置条件

| 组件 | 要求 | 检查 |
|---|---|---|
| Python | 3.12 或 3.13 | `python --version` |
| uv | 0.5+ | `uv --version` |
| curl | 天地图/Overture 回退通道需要；Windows 10+ 自带 | `curl --version` |
| 中文字体 | 制图脚本需要；Linux 建议 `fonts-noto-cjk` | 见 `maps/README.md` |

安装 uv：

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```powershell
# Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

## 2. 获取与初始化

```bash
git clone https://github.com/Neiyako/geoboundary.git
cd geoboundary
uv sync --locked --dev --extra quality
```

可选数据源：

```bash
uv sync --locked --dev --extra quality --extra overture --extra osm
```

验证 MCP 服务能启动（无参数时会等待 stdio，可 Ctrl-C 退出）：

```bash
uv run geoboundary-mcp
```

## 3. Claude Desktop

配置文件位置：

- macOS：`~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows：`%APPDATA%\Claude\claude_desktop_config.json`
- Linux：`~/.config/Claude/claude_desktop_config.json`

写入（路径换成你的绝对路径）：

```json
{
  "mcpServers": {
    "geoboundary": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/absolute/path/to/geoboundary",
        "geoboundary-mcp"
      ]
    }
  }
}
```

Windows 路径示例：`"C:\\Users\\you\\code\\geoboundary"`。如果 `uv` 不在 PATH，把
`command` 改成 `uv` 的绝对路径（`where uv` / `which uv`）。

需要环境变量时在 `env` 中显式给出：

```json
"env": {
  "GEOBOUNDARY_HOME": "/absolute/path/to/.geoboundary",
  "TIANDITU_TOKEN": "your-token"
}
```

不要把真实 token 提交到仓库；Claude Desktop 配置文件在用户目录，不在项目内。

## 4. Claude Code

```bash
claude mcp add geoboundary -- uv run --directory /absolute/path/to/geoboundary geoboundary-mcp
```

检查：

```bash
claude mcp list
```

## 5. Codex CLI

在 `~/.codex/config.toml` 增加：

```toml
[mcp_servers.geoboundary]
command = "uv"
args = ["run", "--directory", "/absolute/path/to/geoboundary", "geoboundary-mcp"]
```

## 6. Cursor

在项目或全局 `.cursor/mcp.json` 使用与 Claude Desktop 相同的 `mcpServers` 结构，路径改为
本机绝对路径。

## 7. 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `GEOBOUNDARY_HOME` | 覆盖 dataset、job 与缓存根目录 | `~/.geoboundary` |
| `TIANDITU_TOKEN` | 天地图官方行政区划 token | 无；未设置时 `tianditu` 返回 `missing_token` |
| `GEOBOUNDARY_LIVE` | 设为 `1` 才运行 live 网络测试 | 未设置 |
| `GEOBOUNDARY_MAP_FONT` | 制图脚本中文字体名 | 按平台自动选择 |
| `HTTP_PROXY` / `HTTPS_PROXY` | 下载代理 | 无 |

## 8. 部署后自检

1. 读取资源 `geoboundary://sources`，确认 source registry 可读；
2. `resolve_region(query="Senegal")`，确认返回唯一候选或候选列表；
3. `fetch_boundary(region_ref="SEN:ADM1", source="naturalearth", scale="10m")`；
4. `validate_boundary(dataset_path="<返回路径>")`；
5. 检查 dataset 目录中的 `manifest.json`、`lockfile.json` 与 `*.license.json`。

自检通过标准：工具返回结构化结果，manifest 含来源/许可/SHA-256，validate 结论为
`PASS` 或明确的 `CONDITIONAL_PASS`，且没有 `NOT_RUN` 被写成通过。

## 9. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `command not found: uv` | PATH 未包含 uv | 用绝对路径或在 `env` 中设置 PATH |
| MCP 启动即退出 | 依赖未同步 / Python < 3.12 | `uv sync --locked`，检查 `uv run python --version` |
| 天地图 `missing_token` | 未设置 `TIANDITU_TOKEN` | 设置环境变量或改用其他源 |
| 天地图 403/WAF | TLS 指纹被拒 | 保留系统 curl；申请白名单；或改源 |
| 图面中文显示方框 | 缺少中文字体 | Windows 装微软雅黑；Linux 装 `fonts-noto-cjk`；或设 `GEOBOUNDARY_MAP_FONT` |
| Windows 后台 job 不继续 | 进程未分离 | 0.6.0+ 已用 `DETACHED_PROCESS`；升级后重试 |
| 导出被阻断 | 许可未知 / CGAZ 复合许可 | 查看 `*.license.json`，由用户显式确认后再导出 |

## 10. 安全边界

- token 只从环境变量读取，不写入 manifest、日志或对话；
- 下载走 HTTPS，有大小上限、有界重试与安全解压；
- 不自动执行用户提供的任意 URL 作为代码；数据目录与脚本目录分离；
- 中国国界图件公开前必须送审并标注审图号，部署方自行承担合规责任。
