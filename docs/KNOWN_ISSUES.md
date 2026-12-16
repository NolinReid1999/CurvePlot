# 已知限制

- **平台签名与分发**：
  - macOS（Apple Silicon）安装包目前采用 ad-hoc 签名，尚未通过 Apple 公证；首次打开可能需要在「系统设置 → 隐私与安全性」中确认允许运行。
  - Windows 提供独立 x64 安装程序（GitHub 更新）与 Microsoft Store MSIX（微软商店更新）；暂未提供 Intel macOS 或 Linux 官方安装包。
- **AI 模式（ACP）与外部 MCP 前置条件**：
  - 内置 AI 模式依赖用户本机已安装并完成登录授权的 ACP 兼容客户端（如 `agy`、`claude-agent-acp`、`codex-acp`、`gemini`、`dsh`、`opencode` 等）；Curve 本身不内置云端模型密钥。
  - 外部 MCP 客户端在完成配置后，通常需要重启客户端或刷新 MCP 服务列表才会加载最新工具。
- **大数据与复杂视图**：
  - 超大数据集、三维曲面及多子图复杂排版在初始化和切换时仍可能存在短暂等待。
- **历史文档与手册**：
  - `docs/physicsplot/Curve-功能手册-alpha.27.md` 与早期 PDF 手册保留作功能与数学方法参考，界面名称或入口存在差异时以当前 `2.5.0` 界面与源码为准。
- **测试边界**：
  - 自动化回归覆盖了核心数据/绘图/拟合/处理/MCP/ACP 与 20 套主题链路，但无法穷举全部外部 AI 客户端版本、显示器 DPI 组合与真实实验数据边界；欢迎通过 GitHub Issues 附可复现的最小合成数据反馈。
