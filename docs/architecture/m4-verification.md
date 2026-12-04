# M4 验收记录（异步作业、CGAZ 与安全 I/O）

> 日期：2026-12-04 · 结论：**PASS**（真实 CGAZ 下载已执行；非阻塞限制见 §3）
> 依据：`docs/research/recommended-roadmap.md` §5。
> 判定文件：`docs/architecture/m4-verdict.json`（`verify_verdict.py` rc=0）。

## 1. 自动化检查

| 命令 | 结果 |
|---|---|
| `PYTHONPATH=src uv run pytest -q -rs` | `203 passed, 2 skipped, 1 warning`；跳过为 live 网络测试 |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 27 source files` |
| `uv run python scripts/check_schemas.py` | `schema check passed (20 schemas)` |
| `uv run python scripts/check_skills.py` | `OK: 5 skill file(s), 9 tool call(s), 6 registered tool(s)` |
| `uv run python scripts/license_audit.py` | `license audit passed (13 packages)` |

M4 新增测试：`test_jobs.py` 12、`test_security_m4.py` 26、`test_cgaz.py` 8 + 1 live skip、
`test_skill_refs.py` 5、`test_mcp_jobs.py` 6。

## 2. 验收项

### 2.1 异步作业

- SQLite WAL 作业库（默认 `~/.geoboundary/jobs.sqlite3`，`GEOBOUNDARY_HOME` 可覆盖），
  状态 `queued / running / succeeded / failed / cancelled`，终态不可变。
- 线程池执行；`progress` 限定 `[0,1]`；`result/error/parameters` 必须 JSON 可序列化。
- 协作式取消：置取消标志、撤销排队 future、立即持久化 `cancelled`；worker 不会把
  cancelled 覆盖成 succeeded。
- 进程重启：`recover_interrupted()` 把遗留 `running` 标记 `failed` + `interrupted`，
  不伪装成功；作业不会自动续跑（需要重新提交）。
- 测试覆盖持久化跨重开、并发创建、非法进度、不可序列化结果、取消与恢复。
- 多进程：两个独立进程同时打开同一作业库并各创建 20 个作业，全部落盘
  （`tests/unit/test_jobs_multiprocess.py`）；WAL 切换在并发首次打开时按 50ms 重试，
  不再直接抛 `database is locked`。

### 2.2 MCP 工具

- `fetch_boundary(..., background=false)`：CGAZ 恒走 job，或任意源 `background=true`；
  返回 `status=accepted`、`job_id`、`poll_with=get_job_status`。
- `get_job_status(job_id)`：返回状态、`progress`、`message`、`result` 或结构化 `error`。
- `cancel_job(job_id)`：请求取消；终态保持原状态。
- CGAZ 拒绝 `region_ref` 为国家/地区或 `bbox`，要求 `region_ref=global` + `level=ADM0/1/2`。
- 所有工具新增未映射异常兜底：返回 `code=internal_error` 的结构化错误，不再抛裸异常。
- 契约测试 `tests/contract/test_mcp_jobs.py` 6 项：真实 CGAZ 压缩包（注入）作业成功、
  国家参数拒绝、作业失败持久化、运行中取消、未知 job、普通源后台获取。

### 2.3 CGAZ 适配器

- URL 模板：`https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/CGAZ/geoBoundariesCGAZ_{ADM}.zip`。
- 支持 GeoJSON/GPKG/shapefile；统一转 `boundary.geojson`，写 manifest + lockfile。
- 复合许可：不宣称单一许可，权限标志全部 `None`，`export_boundary` 默认阻断。
- 安全解压复用 `safe_extract_zip`；默认下载上限 800MB。
- 实测（离线注入 zip）：ADM1 2 要素，`source_id=cgaz`、`feature_count=2`、
  `license.commercial_use=None`，dataset/manifest/lockfile 均落盘。
- 真实下载：**PASS**。`GEOBOUNDARY_LIVE=1 PYTHONPATH=src uv run --no-sync pytest -q -rs
  tests/live/test_live_sources.py tests/unit/test_cgaz.py::test_live_fetch_cgaz_adm0 -m live`
  → `2 passed in 27.43s`。CGAZ ADM0 真实下载、解压、`feature_count>100`、manifest + lockfile
  均已验证；同批 live 测试还验证了 geoBoundaries 与 Natural Earth 双源获取和混合导出。

### 2.4 安全下载与解压

- HTTPS 强制（含最终重定向）；流式大小上限；显式超时。
- 429/5xx/超时有界重试（默认 2 次，指数退避封顶 30 秒，尊重 `Retry-After`，`sleep` 可注入）。
- 结构化错误：`rate_limited`、`timeout`、`http_error`、`network_error`。
- 解压先校验全部条目再写：拒绝绝对路径、盘符/UNC、`..`、重复、符号链接、加密、
  特殊文件、超限条目/大小、异常压缩比；失败回滚已写文件与新建目录。
- 26 项测试覆盖恶意 zip 与重试/降级重定向。

### 2.5 Skill 引用与错误码文档

- `scripts/check_skills.py` 从真实 MCP server 读取工具与参数 schema，扫描
  `skills/*/SKILL.md` 的代码段；缺失工具/参数以 `file:line` 报错。5 项测试。
- `docs/architecture/error-codes.md` 只把代码中真实存在的错误码标为已实现，
  计划项单独列出。

## 3. 限制与未验证

| 项 | 状态 | 说明 |
|---|---|---|
| 断点续跑 | `NOT_SUPPORTED` | 重启后遗留 running 作业标记 `failed/interrupted`，需重新提交 |
| 多进程共享作业库 | `PASS` | 两进程并发创建 40 个作业全部落盘；WAL + busy_timeout + 切换重试 |
| 下载进度精度 | `CONDITIONAL_PASS` | 有 `Content-Length` 时按字节；无长度时按上限估算 |

## 4. 结论

M4 的异步作业、MCP 作业工具、CGAZ 适配与安全 I/O 均有自动化证据；真实 CGAZ ADM0 下载已
执行并通过，验收门槛（恶意 zip 被拒、job 可取消、Skill 引用全部存在）全部满足，结论为
**PASS**。§3 的限制不阻塞 M4 验收。
