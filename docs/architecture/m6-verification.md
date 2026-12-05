# M6 验收记录（生产加固与真实数据验收）

> 日期：2026-12-04 · 结论：**PASS**（M6 六项门槛均有已执行证据；范围按
> `docs/research/recommended-roadmap.md` §7 的本会话假定）
> 判定文件：`docs/architecture/m6-verdict.json`（`verify_verdict.py` rc=0）。
> 2026-12-05 收尾：F1（GitHub Actions 实跑）与 F2（wkls 实时几何）均已执行并关闭，
> 证据见 `evidence/m6-github-actions.txt` 与 `evidence/m6-wkls-live.txt`。

## 1. 真实数据验收

证据文件：`docs/architecture/evidence/m6-live.txt`。

```text
GEOBOUNDARY_LIVE=1 PYTHONPATH=src uv run --no-sync pytest -q -rs \
  tests/live tests/unit/test_cgaz.py::test_live_fetch_cgaz_adm0 -m live
→ 3 passed in 226.12s
```

覆盖：

- `test_live_two_source_sen_adm1`：geoBoundaries 与 Natural Earth 双源真实获取与混合导出。
- `test_live_cgaz_adm1_subset_vs_geoboundaries_sen`：真实 CGAZ ADM1 全球压缩包下载、
  解压、筛出 SEN 子集，与 geoBoundaries SEN ADM1 逐单元对比。
- `test_live_fetch_cgaz_adm0`：真实 CGAZ ADM0 下载并验证 manifest + lockfile。

M3 已记录的逐项计数：CGAZ 全球 ADM1 3,224 行 → SEN 14 行；geoBoundaries SEN ADM1
14 单元；`matched=14`、`mismatch=0`，耗时 89.5s（见 `m3-verification.md` §2）。

## 2. 性能记录

证据文件：`docs/architecture/evidence/m6-benchmark.txt`，命令
`PYTHONPATH=src uv run python benchmarks/bench_core.py --sizes 1000 5000 --json`。

| 单元数 | fingerprint | compare | coverage | validate |
|---:|---:|---:|---:|---:|
| 1,000 | 0.005s | 0.536s | 0.033s | 0.190s |
| 5,000 | 0.018s | 9.572s | 0.154s | 0.387s |

合成规则网格，同一台机器；只作回归对比，不承诺 SLA。5k 单元 compare 仍是主要成本
（约 9.6s），coverage/validate 为亚秒级。

## 3. 端到端离线集成

`tests/integration/test_end_to_end.py::test_offline_end_to_end_two_sources`：
fixture 获取 → manifest/lockfile → 双源 `validate`（含 replay）→ 许可门禁导出，
全程离线，包含在 `m6-reliability.txt` 的 101 passed 中。

## 4. 作业可靠性

证据文件：`docs/architecture/evidence/m6-reliability.txt`（101 passed, 1.59s）。

- `test_jobs.py`：状态机、进度边界、取消、终态不可变、重启恢复。
- `test_jobs_multiprocess.py`：两个独立进程并发创建 40 个作业全部落盘；重开恢复
  `running → failed/interrupted`。
- `test_mcp_jobs.py`：6 项 MCP 作业契约（后台获取、取消、未知 job、失败持久化）。

## 5. 安全与依赖复核

- `test_security_m4.py`：恶意 zip（绝对路径、`..`、符号链接、加密、特殊文件、
  超限、异常压缩比）全部拒绝；重试/超时/大小上限回归，包含在 101 passed 中。
- `uv run python scripts/license_audit.py` → `license audit passed (14 packages)`。
- 发布产物门禁：wheel/sdist 不含 `tests/` 与数据集文件（见 §6 与 M5 记录）。

## 6. 文档一致性

证据文件：`docs/architecture/evidence/m6-docs-consistency.txt`，交叉检查脚本输出：

```text
CLI commands: cache, export, fetch, inspect, job, plan, providers, sources, validate
CLI commands missing from docs/cli.md: none
MCP tools: resolve_region, fetch_boundary, get_job_status, cancel_job, validate_boundary, export_boundary
MCP tools missing from docs/mcp.md: none
Broken relative links: none
```

README 状态、CHANGELOG（含已解决的 sdist 打包问题）、`docs/cli.md`、`docs/api.md`、
`docs/mcp.md` 与真实代码表面一致；26 个 schema 与 5 个 Skill 引用由 CI 脚本校验。

## 7. 限制与未验证

| 项 | 状态 | 说明 |
|---|---|---|
| GitHub Actions 实跑 | `EXECUTED` / PASS | `ci.yml` 改为触发所有分支后，run 47472350597 与 47473388261 均 success，3.12/3.13 全步骤通过 |
| wkls 实时几何 | `EXECUTED` / PASS | `live-sources` run 47473437349 success，`3 passed in 37.93s`（含 wkls）；本机 sedonadb 访问 Overture S3 挂起，属本机环境限制 |
| 断点续跑 | `NOT_SUPPORTED` | 重启后作业标记 failed/interrupted，需重新提交 |
| 性能 SLA | `NOT_APPLICABLE` | 只记录单机数字，不承诺时限 |
| 全量国家跨源扫描 | `NOT_RUN` | live 只验证 SEN 单国子集 |

## 8. 结论

M6 六项门槛——真实数据验收、性能记录、端到端离线集成、作业可靠性、安全/许可复核、
文档一致性——均已执行并留下证据文件；真实 CGAZ ADM1/ADM0 下载与 SEN 跨源对比可复现。
2026-12-05 追加的两项收尾（GitHub Actions 真实运行、wkls 实时几何）同样以
`EXECUTED` 证据关闭。未执行项均为非 M6 门槛或已声明的产品限制，因此结论为 **PASS**。
