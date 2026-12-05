# ADR-003：项目代码与文档采用 MIT 许可证

- 状态：已接受
- 日期：2026-12-05
- 决策者：项目所有者（Neiyako）
- 关联：[ADR-001](adr-001-composition-first.md) 开放项 1、[THIRD_PARTY_NOTICES](../../THIRD_PARTY_NOTICES.md)

## 背景

ADR-001 将“项目自身代码/文档许可”列为开放项，建议 Apache-2.0 或 MIT，等待所有者确认；
在确认前仓库不创建 `LICENSE`。M5/M6 发布准备完成后，仓库需要公开发布，必须给出明确的
代码许可。

## 决策

项目自身代码与文档采用 **MIT License**，版权声明为 `Copyright (c) 2026 Neiyako`，
全文见根目录 [LICENSE](../../LICENSE)。

该许可不覆盖：

- 运行时获取的边界数据。数据许可逐 dataset 记录在 `manifest.json` / `*.license.json`，
  不随 wheel/sdist 分发；
- 第三方依赖与测试 fixture。依赖许可见 `THIRD_PARTY_NOTICES.md`，fixture 许可见
  `tests/fixtures/README.md`；
- 地图样例中的上游数据（Natural Earth、OpenStreetMap、阿里云 DataV、天地图、Zenodo 等），
  各图来源注记与 `maps/README.md` 分别列出。

## 后果

- 使用者可以自由使用、修改、再分发本项目代码，只需保留版权与许可声明；
- MIT 不提供专利明示授权，也不提供数据正确性担保；
- 涉及中国国界的公开地图仍需按《地图管理条例》送审并标注审图号，MIT 不改变这一义务；
- 新增依赖必须继续通过 `scripts/license_audit.py` 白名单审计，并同步更新
  `THIRD_PARTY_NOTICES.md`。
