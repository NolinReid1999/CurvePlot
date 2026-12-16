# CurvePlot（Curve · 绘弦）

面向科研的数据整理、绘图、拟合、处理与 AI 协同分析桌面应用，支持 **macOS（Apple Silicon）** 与 **Windows（x64）**。  
主开发者：**NolinReid**；开发协作：**Codex、Antigravity**。

[项目官网](https://nolinreid1999.github.io/CurvePlot/) · [下载最新版本](https://github.com/NolinReid1999/CurvePlot/releases/latest) · [Microsoft Store](https://apps.microsoft.com/detail/9N61QQCWCN94) · [更新日志](CHANGELOG.md) · [快速开始](docs/QUICK_START.md) · [已知限制](docs/KNOWN_ISSUES.md)

---

## 核心功能

- **内置 AI 模式（ACP）**：点击窗口顶部「AI」按钮在右侧功能区展开极简流式对话面板，基于 Agent Client Protocol（ACP）连接本机 **Antigravity、Claude Code、Codex、Gemini CLI、DeepSeek Harness、OpenCode、Cursor Agent**。支持模型与思考程度二级菜单、思考过程与 MCP 工具调用默认折叠、一键复制英文配置指引，以及保存 `.cur` 工程时可选同步保存纯文本对话上下文。
- **本地 MCP 服务与视觉自检闭环**：内置基于 `stdio` 的本地 MCP 服务（16 个原生工具与 3 个内置绘图 Prompt），支持外部客户端在实时窗口或无界面模式下导入数据、绘图、拟合、处理、套用主题/配色并获取可控分辨率 PNG 预览与结构化版面自检（文字重叠、裁切、图例遮挡、边距与对比度）。设置页「AI 接入」提供 **ACP 模式 / MCP 模式** 双标签，支持 9 个主流客户端配置、测试、修复与移除。
- **20 套高审美主题与 8 套科学色板**：涵盖 Nature / Science 期刊风、Tufte 极简风、APS / Cell / IEEE 论文风、浅/深色演示风、Okabe-Ito 色盲友好与 Viridis 序列渐变等 20 套内置主题（支持 `despine` 自动去顶/右轴框与 16:9 高清模板预览）、8 套独立科学配色板，以及最多 4 套自定义模板。
- **数据表格**：CSV / TSV / TXT / Excel（`.xls`、`.xlsx`）导入、列角色/名称/单位、常用公式、筛选排序填充、坏点排除与多步撤销重做。
- **科研二维绘图**：单曲线与多曲线、四边独立坐标轴（下/上 X、左/右 Y）、断轴、智能刻度、误差棒、图例、文字与图片标注、原生局部放大图、多窗口模式。
- **曲线拟合**：内置与自定义模型、线性截距与过定点拟合、Gaussian / Lorentzian 单峰/双峰/多峰（支持手动点峰）、初值与参数约束、残差及置信带/预测带。
- **数据处理与计算**：描述统计、基础数学、平滑与基线校正、区域积分、FFT 与常用滤波、SciPy 包络、重复测量汇总；独立「计算」功能区提供可吸附数据点的参考点/水平竖直参考线、斜率标注、半高全宽（FWHM）与常用 dB 线宽测量。
- **高级绘图**：分组/堆叠/百分比柱状图、三维科学曲面与散点、多子图组图布局。
- **工程管理与导出**：可编辑 `.cur` 工程（兼容 schema 1–10）、多项目、自动保存与恢复、深浅色外观、功能区标签自定义排序、PNG / SVG / PDF 导出。

---

## v2.5.0 主要更新

- **内置 AI 模式（ACP）**：窗口右上角「窗口模式」精简为「窗口」，紧邻右侧新增「AI」切换按钮，打通 ACP + 实时 MCP 绘图与界面即时刷新。
- **视觉自检闭环与 20 套主题体系**：新增 `visual_audit` 版面检测、MCP `curve_list_themes` / `curve_apply_theme` / `curve_apply_palette` 与 3 个内置审美工作流 Prompt；10 套既有主题精修并新增 10 套学术/演示主题与 8 套科学配色板，全部 20 张模板图重制为 `1600×900` 16:9 高清图。
- **设置页「AI 接入」升级**：拆分为「ACP 模式」与「MCP 模式」双标签页；MCP 模式扩展至 9 个客户端并精简为单行操作；支持保存 `.cur` 时可选持久化 AI 对话上下文。
- **稳定性与多平台适配**：修复 AI 模式下多曲线延迟初始化竞态导致的编辑组件初始化异常；完成 Windows Named Pipe 实时 IPC、隐藏子进程控制台、UTF-8 编码与 Windows 客户端发现适配。

完整变更历史见 [CHANGELOG.md](CHANGELOG.md)。

---

## 安装与更新

- **macOS（Apple Silicon）**：前往 [GitHub Releases](https://github.com/NolinReid1999/CurvePlot/releases/latest) 下载 `Curve-2.5.0-macOS-arm64.dmg`，打开后将 `Curve` 拖入「应用程序」。当前 macOS 安装包采用 ad-hoc 签名，尚未通过 Apple 公证。
- **Windows（x64）**：可通过 [Microsoft Store](https://apps.microsoft.com/detail/9N61QQCWCN94) 安装（随包提供 `curveplot-mcp.exe` 执行别名，经微软商店更新），或从 [GitHub Releases](https://github.com/NolinReid1999/CurvePlot/releases/latest) 下载独立安装程序（经 GitHub Releases 检查更新）。
- **更新与隐私**：核心绘图、拟合、处理与工程管理完全本地离线运行，不上传实验数据或工程文件。更新机制详见 [更新检测说明](docs/UPDATES.md)。

---

## 源码运行与构建

建议使用 **Python 3.12**。产品版本统一定义在 `src/tailor/version.py`（`pyproject.toml` 内的 `tailor` 分发元数据保持独立以兼容上游结构与工程字段）。

### macOS

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[ai]"
python tools/macos_entry.py
```

构建 macOS 应用包：`python -m pip install -r requirements-build.txt`，随后运行 `python tools/build_macos.py`（输出到 `dist/`，不会自动安装）。

### Windows (x64)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe tools\windows_entry.py
```

本地启动源码版 MCP 服务（stdio）：

```powershell
.\.venv\Scripts\python.exe tools\source_mcp.py --input-dir <数据目录> --output-dir <输出目录>
```

Windows 独立安装程序与 MSIX 打包脚本位于 `tools/package_windows.py`、`tools/package_msix.py` 及 `packaging/PhysicsPlot-win.spec`、`packaging/Curve-Windows.iss`。

---

## 说明与开源许可

- 部分大数据或复杂三维/组图场景仍可能出现短暂等待；已知边界与测试范围请查阅 [已知限制](docs/KNOWN_ISSUES.md) 与 [验证摘要](docs/VALIDATION.md)。
- CurvePlot 基于 [Tailor](https://github.com/davidfokkema/tailor) 开发，保留 David Fokkema 及贡献者署名，按 **GPL-3.0-or-later** 协议开源。详见 [LICENSE](LICENSE)、[UPSTREAM.md](UPSTREAM.md)、[上游 README](README.upstream.md) 及 `packaging/PyWinRT-LICENSE.txt`、`src/tailor/resources/lucide/LICENSE`。
