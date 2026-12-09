# 文档索引

GeoBoundary 的文档按“使用 → 接口 → 证据 → 研究”组织。完整项目概览见
[README](../README.md)（英文默认版，中文版见 [README.zh-CN.md](../README.zh-CN.md)）；
面向 AI 检索的摘要见仓库根目录的 [llms.txt](../llms.txt)。

## 使用

| 文档 | 内容 |
|---|---|
| [快速开始](quickstart.md) | 环境、安装、MCP server 与 SDK 最小示例 |
| [CLI](cli.md) | 命令、参数、退出码与限制 |
| [MCP 接口](mcp.md) | 6 个工具、2 个资源、错误信封与状态语义 |
| [Agent 部署](agent-deployment.md) | Claude Desktop / Cursor 等客户端配置与系统提示词 |
| [Agent 协议](agent-protocol.md) | 运行时协议、调用顺序与失败处理 |
| [Skills](skills.md) | 5 个 agent skills 的触发条件与用法 |
| [故障排查](troubleshooting.md) | 常见错误、退出码与修复步骤 |

## 参考

| 文档 | 内容 |
|---|---|
| [Python API](api.md) | 模型、SDK、数据源适配器、作业与导出 |
| [数据源](sources.md) | 各来源行为、许可映射与导出门禁 |
| [精度与合规](precision.md) | 精度方法、处理精度等级、5 km 阈值与中国国界实测证据 |
| [可复现性](reproducibility.md) | manifest、lockfile、指纹与离线重放 |
| [架构](architecture.md) | 模块边界、依赖方向与关键决策 |

## 证据与研究

| 文档 | 内容 |
|---|---|
| [需求与验收](requirements.md) | 项目目标、2026-12-05 发布要求与逐项证据 |
| [发布记录](worklog.md) | 发布操作、CI 结果与远端清理记录 |
| [架构决策](architecture/) | ADR-001/002/003、里程碑验收证据、[V3 技术审计](architecture/v3-audit.md) 与 [V3 验收记录](architecture/v3-verification.md) |
| [研究记录](research/) | 数据源、许可与自然区域研究 |

## 其他

| 文档 | 内容 |
|---|---|
| [常见问题](faq.md) | 安装、数据源、许可、格式、离线与部署问答 |
| [项目概览](../README.md) | 能力、安装、快速开始、精度与制图样例 |
| [变更记录](../CHANGELOG.md) | 版本变更与发布说明 |
| [贡献指南](../CONTRIBUTING.md) | 开发流程、提交规范与门禁 |
| [安全策略](../SECURITY.md) | 漏洞报告方式与支持范围 |
| [第三方声明](../THIRD_PARTY_NOTICES.md) | 依赖与数据许可清单 |
