# 需求与验收记录

本文保存项目目标、2026-12-05 公开发布要求及对应证据。结论只使用
`PASS / CONDITIONAL_PASS / FAIL / INSUFFICIENT_EVIDENCE / NOT_RUN`，`NOT_RUN` 不写成通过。

## 项目目标

GeoBoundary 是面向 agent 的边界数据组合层：解析区域、获取边界、验证质量，并让每个结果
都带来源、许可与校验证据。它不重建 GIS 引擎、数据 catalog 或绘图平台。

## 2026-12-05 公开发布要求

| ID | 要求 | 验收标准 | 证据 | 结论 |
|---|---|---|---|---|
| R1 | Windows / macOS / Linux 多端适配 | 三平台 CI 跑通；中文字体、后台进程、curl、路径无平台硬编码 | `.github/workflows/ci.yml` 矩阵；`scripts/render_multielement_maps.py` 字体候选；`src/geoboundary/cli.py` 后台进程参数 | PASS（本地 macOS 318 passed；CI run 47501051044：Ubuntu/macOS/Windows × 3.12/3.13 共 6/6 通过） |
| R2 | 保存全部工作要求 | 要求、验收标准、证据、结论可追溯 | 本文件 | PASS |
| R3 | 确认精度 | 精度画像可复现；中国国界合规性有几何证据 | [precision.md](precision.md)、`docs/architecture/evidence/precision-2026-12-05.json` | PASS |
| R4 | 初始化与开发痕迹清楚 | 固定依赖、版本、锁文件、贡献指南、ADR、提交历史 | `uv.lock`、`pyproject.toml` 0.6.0、`CONTRIBUTING.md`、ADR-001/002/003 | PASS |
| R5 | 写好各种 license | 项目 MIT；第三方依赖与数据许可分开声明 | `LICENSE`、`THIRD_PARTY_NOTICES.md`、ADR-003 | PASS |
| R6 | 写好 CHANGELOG | 0.6.0 变更、修复、发布说明完整 | `CHANGELOG.md` | PASS |
| R7 | README 使用真实图像 | 四幅实际渲染地图入库并在 README 展示 | `docs/images/*.jpg`（由 `maps/out/*.png` 转换） | PASS |
| R8 | Agent 部署提示词与协议 | 部署配置、系统提示词、运行时协议可直接使用 | `AGENTS.md`、`agents/system-prompt.md`、`docs/agent-deployment.md`、`docs/agent-protocol.md` | PASS |
| R9 | tags 与 release | 打 `v0.6.0` tag，release 工作流产出 wheel/sdist 并发布 | [v0.6.0 release](https://github.com/Neiyako/geoboundary/releases/tag/v0.6.0)；workflow run `47501250156`；wheel 127,300 B、sdist 1,424,997 B | PASS |
| R10 | 推送远端、公开并发布 | `main` 为默认分支；仓库 public；GitHub Release 可见 | `origin/main` 至 `be7b610`；visibility PUBLIC（2026-12-05）；release URL 同上 | PASS |

## 精度要求

- 几何精度用 WGS84 测地线计算：顶点数、平均段长、最长段、最粗要素平均段长与面积；
- 平均段长阈值 `MAX_MEAN_SEGMENT_KM = 5.0`，超过则质量报告给出 WARN；
- 中国国界不得使用 Natural Earth（按麦克马洪线绘制、缺失藏南）；默认使用阿里云 DataV
  或本地官方 SHP，公开前按《地图管理条例》送审并标注审图号；
- 精度结论不替代数据许可与合规审查，详见 [precision.md](precision.md)。

## 多端支持矩阵

| 能力 | Windows | macOS | Linux |
|---|---|---|---|
| Python 3.12 / 3.13 | CI | CI | CI |
| 中文字体 | 微软雅黑 / 黑体 / 宋体 | 苹方 / 冬青黑 / 黑体 | Noto Sans CJK / 思源黑体 / 文泉驿 |
| 后台作业进程 | `DETACHED_PROCESS` | `start_new_session` | `start_new_session` |
| 天地图 curl 通道 | Windows 10+ 自带 `curl.exe` | 系统 curl | 安装 curl |
| 路径与换行 | pathlib + `.gitattributes` LF | pathlib | pathlib |

## 非目标

- 不内置或再分发运行时边界数据集；
- 不重建 GIS 引擎、catalog、绘图库或 Web 平台；
- 不承诺上游数据正确性；精度与许可证据逐结果返回；
- 3D 渲染不在范围内（2D/2.5D 制图）。

## 变更控制

- 依赖白名单变更必须同步 `scripts/license_audit.py` 与 `THIRD_PARTY_NOTICES.md`；
- 发布前必须通过 lint、mypy、pytest、schema、skill 引用、依赖许可与产物门禁；
- 结论降级或例外必须写入 CHANGELOG 与对应验收文档，不能用“部分通过”替代。
