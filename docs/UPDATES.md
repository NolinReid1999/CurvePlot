# 更新检测与渠道说明

CurvePlot 按分发渠道分别提供更新检查，两种渠道均**不上传**工作表数据、`.cur` 工程文件、AI 对话内容或个人凭据：

## 1. GitHub Releases 渠道（macOS DMG 与 Windows 独立 EXE）

- **数据来源**：`https://api.github.com/repos/NolinReid1999/CurvePlot/releases/latest`（Windows 端使用系统 Schannel TLS）。
- **检查策略**：自动检查每 **24 小时**最多触发一次，手动检查（设置页或快捷栏）不受限制；对同一版本选择「稍后提醒」后 **7 天**内不再自动弹出。
- **超时与安全**：网络传输超时 8 秒、总请求上限 10 秒，失败或离线不影响软件正常使用。下载按钮仅在浏览器打开官方 HTTPS Release 页面，**不会自动下载覆盖或静默执行安装程序**。
- **版本比较**：统一读取 `src/tailor/version.py` 并通过 `packaging.version` 按数字版本与构建号对比；草稿（Draft）与预发布（Pre-release）不会触发正式版更新提示。

## 2. Microsoft Store 渠道（Windows MSIX）

- Windows 商店版通过系统 `StoreContext` API（`get_app_and_optional_store_package_updates_async`）查询微软商店更新，并在用户确认后交由 Windows 系统下载和安装。
- 商店版在打包时排除 GitHub 更新模块，独立 EXE 版在打包时排除 Store 更新模块，两个渠道互不干扰。
