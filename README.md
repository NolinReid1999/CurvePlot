<div align="center">
  <img src="./docs/assets/app-icon.png" alt="CurvePlot App Icon" width="112" height="112" />
  <h1>CurvePlot — 绘弦</h1>
  <p><strong>让科研绘图更自由，更简单。</strong></p>
  <p>面向现代科研工作流的桌面绘图与数据分析工作台：AI 对话绘图（ACP / MCP） · 多模型曲线拟合 · 高效数据处理 · 出版级图表定制</p>

  <p>
    <img src="https://img.shields.io/badge/version-V2.5.1-0A6CFF?style=flat-square" alt="Version V2.5.1" />
    <img src="https://img.shields.io/badge/macOS-Apple%20Silicon-111827?style=flat-square&logo=apple&logoColor=white" alt="macOS Apple Silicon" />
    <a href="https://apps.microsoft.com/detail/9N61QQCWCN94"><img src="https://img.shields.io/badge/Windows%20x64-Microsoft%20Store-0078D4?style=flat-square&logo=windows&logoColor=white" alt="Windows on Microsoft Store" /></a>
    <img src="https://img.shields.io/badge/AI-ACP%20%26%20MCP-7C3AED?style=flat-square" alt="AI ACP & MCP" />
    <img src="https://img.shields.io/badge/License-GPL--3.0-10B981?style=flat-square" alt="License GPL-3.0" />
    <img src="https://img.shields.io/badge/Privacy-100%25%20Offline-4F46E5?style=flat-square" alt="100% Offline" />
  </p>

  <p>
    <a href="https://nolinreid1999.github.io/CurvePlot/"><img src="https://img.shields.io/badge/%E8%AE%BF%E9%97%AE_CurvePlot_%E5%AE%98%E7%BD%91-nolinreid1999.github.io%2FCurvePlot-0A6CFF?style=for-the-badge" alt="访问 CurvePlot 官网" /></a>
    &nbsp;
    <a href="https://apps.microsoft.com/detail/9N61QQCWCN94"><img src="https://img.shields.io/badge/Windows_%E5%BB%BA%E8%AE%AE%E4%BD%BF%E7%94%A8-Microsoft_Store_%E5%BE%AE%E8%BD%AF%E5%95%86%E5%BA%97%E7%89%88-0078D4?style=for-the-badge&logo=windows&logoColor=white" alt="Windows 建议使用 Microsoft Store 微软商店版" /></a>
  </p>

  <p>
    <a href="#下载安装">下载安装</a> ·
    <a href="#核心功能">核心功能</a> ·
    <a href="#科研作品图谱">作品图谱</a> ·
    <a href="#更新日志">更新日志</a> ·
    <a href="#源码运行与构建">源码与构建</a> ·
    <a href="https://nolinreid1999.github.io/CurvePlot/">项目官网</a> ·
    <a href="https://noliverse.nolinreid.workers.dev">Noliverse</a> ·
    <a href="https://nolinreid1999.github.io/CurvePlot/privacy.html">隐私政策</a> ·
    <a href="./docs/QUICK_START.md">快速开始</a>
  </p>
</div>

> [!IMPORTANT]
> ### 🌐 [前往 CurvePlot（Curve · 绘弦）官方网站 ↗](https://nolinreid1999.github.io/CurvePlot/)
> ### 🪟 [Windows 用户强烈建议使用 Microsoft Store 微软商店版 ↗](https://apps.microsoft.com/detail/9N61QQCWCN94)
>
> - **官方主页**：查看交互式软件界面体验、AI 绘图演示视频、12 组高清科研作品图谱与多渠道直链下载 → **[https://nolinreid1999.github.io/CurvePlot/](https://nolinreid1999.github.io/CurvePlot/)**
> - **Windows 优先推荐微软商店版**：建议通过 **[Microsoft Store](https://apps.microsoft.com/detail/9N61QQCWCN94)** 安装——一键可信部署、免系统「未知发布者」拦截、微软商店自动推送更新，并随包提供 `curveplot-mcp.exe` 执行别名方便 AI 客户端直连；独立 `.exe` 安装包仅作为离线 / 备用渠道。

---

## 为什么选择 CurvePlot？

- **AI 对话绘图与视觉自检闭环**：同时支持窗口内置 **AI 模式（ACP）** 与本地 `stdio` **MCP 服务**（16 个原生工具 + 3 个内置审美工作流 Prompt）。一句话完成数据导入、绘图、拟合、处理与版面视觉自检，且全程生成**可继续手动微调的 `.cur` 工程文件**。
- **20 套顶刊主题与出版级图表掌控**：内置 Nature / Science / APS / Cell / IEEE / Tufte / Okabe-Ito / Viridis 等 **20 套主题与 8 套科学色板**（支持 `despine` 自动去顶/右轴框），精细掌控上下左右四边独立坐标轴、断轴、误差棒、原生局部放大图与矢量导出。
- **科研级曲线拟合与数据处理**：从原始 CSV / Excel 数据表到多峰拟合（Gaussian / Lorentzian / 自定义模型）、置信带与预测带、数值微积分、FFT 滤波、包络提取以及「计算」功能区吸附测距与 FWHM / dB 线宽测量，一站闭环。
- **100% 本地离线，隐私零上传**：无账号体系、无第三方统计与广告 SDK，所有科研数据、绘图计算与工程存储均在本机完成。

---

## 核心功能

### AI 实时对话绘图（ACP + MCP）
点击窗口顶部「AI」按钮即可在右侧展开极简流式对话面板，基于 ACP 协议原生连接本机 **Antigravity、Claude Code、Codex、Gemini CLI、DeepSeek Harness、OpenCode、Cursor Agent**；设置页「AI 接入」提供 **ACP 模式 / MCP 模式** 双标签，支持 9 个主流客户端一键配置、测试与修复，并可在保存 `.cur` 工程时可选保留纯文本对话上下文。

<img src="./docs/assets/ai_poster.webp" alt="CurvePlot AI 对话绘图演示" width="100%" />

### 功能全景清单

| 模块 | 核心功能 |
|---|---|
| **内置 AI 模式（ACP）** | 极简流式对话面板、模型与思考档位二级菜单、思考过程与工具调用默认折叠、英文配置指引一键复制、可选随 `.cur` 工程保存对话上下文 |
| **本地 MCP 与视觉自检** | 本地 `stdio` MCP 服务（16 个工具 + 3 个内置绘图 Prompt），支持实时窗口/无头模式绘图、可控分辨率 PNG 预览与 `visual_audit` 版面自检（防重叠/裁切/遮挡） |
| **20 套主题与 8 套色板** | 涵盖期刊风、极简风、演示风与色盲友好色板，支持 `despine` 去顶/右轴框、`1600×900` 模板预览及最多 4 套自定义模板 |
| **数据表格** | CSV / TSV / TXT / Excel（`.xls` / `.xlsx`）导入，列角色/名称/单位管理，常用公式，筛选/排序/填充，坏点排除与多步撤销重做 |
| **科研二维绘图** | 单/多曲线、上下左右四边独立坐标轴、断轴、智能刻度、误差棒、图例、文字与图片标注、原生局部放大图、绘图区元素右键菜单与多窗口模式 |
| **曲线拟合** | 内置与自定义表达式模型、线性截距与过定点拟合、Gaussian / Lorentzian 单峰/双峰/多峰（支持手动点峰）、初值与参数约束、残差及置信带/预测带 |
| **数据处理与计算** | 描述统计、基础数学、平滑与基线校正、区域积分、FFT 及常用滤波、SciPy 包络、重复测量汇总；独立「计算」功能区支持吸附参考点/参考线、斜率标注、FWHM 与 dB 线宽 |
| **高级绘图** | 分组 / 堆叠 / 百分比柱状图、三维科学曲面与散点、多子图组图布局 |
| **工程管理与导出** | 可编辑 `.cur` 工程（兼容 schema 1–10）、多项目、自动保存与恢复、深浅色外观、功能区标签自定义排序、高清 PNG / SVG / PDF 导出 |

---

## 科研作品图谱

以下为 CurvePlot 直接导出的科研图表样例，完整 12 组高清图谱与交互式界面演示请前往 **[CurvePlot 官方网站](https://nolinreid1999.github.io/CurvePlot/#gallery)** 查看：

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./docs/assets/gallery/01四轴双峰光谱.png" alt="四轴双峰光谱" width="100%" /><br/>
      <sub>01 · 四轴双峰光谱</sub>
    </td>
    <td width="50%" align="center">
      <img src="./docs/assets/gallery/03多峰拟合.png" alt="多峰拟合" width="100%" /><br/>
      <sub>02 · 多峰拟合与分峰面积</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./docs/assets/gallery/11分组柱图与误差棒.png" alt="分组柱图与误差棒" width="100%" /><br/>
      <sub>03 · 分组柱图与误差棒</sub>
    </td>
    <td width="50%" align="center">
      <img src="./docs/assets/gallery/12三维科学曲面.png" alt="三维科学曲面" width="100%" /><br/>
      <sub>04 · 三维科学曲面</sub>
    </td>
  </tr>
</table>

---

## 下载安装

> [!TIP]
> **Windows 用户强烈建议优先安装 [Microsoft Store 微软商店版](https://apps.microsoft.com/detail/9N61QQCWCN94)**（自动更新、免安全拦截、内置 `curveplot-mcp.exe` 命令别名）；也可以前往 **[CurvePlot 官网](https://nolinreid1999.github.io/CurvePlot/)** 一键获取最新双端直链与网盘分流。

| 平台 | 当前正式版 | 推荐下载渠道 |
|---|---|---|
| **Windows (x64)** | ✅ `V2.5.1` | **[Microsoft Store 微软商店版（强烈推荐）](https://apps.microsoft.com/detail/9N61QQCWCN94)** · [GitHub Releases（.exe 独立安装版）](https://github.com/NolinReid1999/CurvePlot/releases/latest) · [夸克网盘](https://pan.quark.cn/s/151800e04dff) |
| **macOS (Apple Silicon)** | ✅ `V2.5.1` | **[GitHub Releases（.dmg 直链）](https://github.com/NolinReid1999/CurvePlot/releases/latest)** · [官网自动直链](https://nolinreid1999.github.io/CurvePlot/) · [夸克网盘](https://pan.quark.cn/s/151800e04dff) |

### macOS 安装提示
1. 下载 `Curve-2.5.1-macOS-arm64.dmg` 并打开，将 `Curve` 拖入「应用程序（Applications）」文件夹。
2. 当前 macOS 安装包采用 ad-hoc 签名，尚未通过 Apple 公证。如首次打开提示「无法验证开发者 / 已损坏」，可在「系统设置 → 隐私与安全性」中点击「仍要打开」，或在终端运行：
   ```bash
   xattr -cr /Applications/Curve.app
   ```

> 更新检测与隐私策略详见 [更新检测说明](docs/UPDATES.md) 与 [中/英双语隐私政策](https://nolinreid1999.github.io/CurvePlot/privacy.html)。

---

## 更新日志

> 以下记录仅包含正式发行版本，当前最新正式版为 **V2.5.1**。完整历史见 [CHANGELOG.md](CHANGELOG.md)。

### V2.5.1（当前正式版）
- **绘图区元素右键菜单**：在绘图区选中曲线、标注、图例等元素时支持快捷右键菜单，高频编辑操作更顺手。
- **AI 接入能力完善（ACP + MCP）**：进一步完善窗口内置 AI 模式（ACP）与本地 MCP 服务协同体验，AI 读图、绘图与多轮调整更智能稳定。
- **性能与流畅度大幅提升**：优化界面响应、渲染调度与交互流畅度。

### V2.5.0
- **内置 AI 模式（ACP）**：窗口右上角新增「AI」切换按钮，在右侧属性区铺满极简流式对话面板，打通 ACP + 实时 MCP 绘图与界面即时刷新。
- **视觉自检闭环与 20 套主题体系**：新增 `visual_audit` 版面检测、MCP 主题/色板工具与 3 个内置审美工作流 Prompt；内置 20 套学术/演示主题与 8 套科学色板，模板预览升级为 `1600×900` 高清图。
- **设置页「AI 接入」双标签页**：拆分为「ACP 模式」与「MCP 模式」，支持 9 个主流客户端探测与配置；支持 `.cur` 工程可选保存纯文本对话上下文。
- **Windows 深度适配**：完成 Windows Named Pipe 实时 IPC、隐藏子进程控制台、UTF-8 编码、Windows 客户端发现及 MSIX 商店版适配。

### V2.2
- 新增功能区标签分组自定义排序功能；扩展工作表常用公式，优化大数据保存、异步恢复与撤销/重做可靠性，显著提升运行流畅度。

### V2.0
- 首次引入 **AI 接入与本地 MCP 实时绘图**；新增独立 **「计算」功能区**（参考点/线吸附测距、线性斜率与截距、FWHM / dB 线宽测量）与首批 **10 套内置绘图模板**。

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

本地启动源码版 MCP 服务（`stdio`）：

```powershell
.\.venv\Scripts\python.exe tools\source_mcp.py --input-dir <数据目录> --output-dir <输出目录>
```

Windows 独立安装程序与 MSIX 打包脚本位于 `tools/package_windows.py`、`tools/package_msix.py` 及 `packaging/PhysicsPlot-win.spec`、`packaging/Curve-Windows.iss`。

---

## 说明与开源许可

- **开发者**：主开发者 **NolinReid** · 开发协作 **Codex、Antigravity** · 所属应用集合 **[Noliverse](https://noliverse.nolinreid.workers.dev)**
- **文档参考**：[快速开始](docs/QUICK_START.md) · [已知限制](docs/KNOWN_ISSUES.md) · [验证摘要](docs/VALIDATION.md) · [更新说明](docs/UPDATES.md)
- **开源许可**：CurvePlot 基于 [Tailor](https://github.com/davidfokkema/tailor) 开发，保留 David Fokkema 及贡献者署名，按 **GPL-3.0-or-later** 协议开源。详见 [LICENSE](LICENSE)、[UPSTREAM.md](UPSTREAM.md)、[上游 README](README.upstream.md) 及 `packaging/PyWinRT-LICENSE.txt`、`src/tailor/resources/lucide/LICENSE`。
