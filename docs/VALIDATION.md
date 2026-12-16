# 发布与同步验证摘要

## 2.5.0 — 2026-12-16（Windows x64 与 macOS 同步验证）

使用隔离的偏好设置、临时目录与合成数据，不触碰真实用户工程与客户端配置：

- **Windows x64 原生 Qt 实窗回归（Python 3.12.4 + PySide6 6.9.3，`QT_QPA_PLATFORM=windows`）**：
  - `tests/test_ai_mode_and_visual_upgrade.py`：**14 / 14 通过**，覆盖 20 套主题与 8 套色板（含 `despine` 与撤销）、`visual_audit` 缺陷检出与修复、无界面与实时 Named Pipe MCP 视觉闭环、5 个新增 JSON 客户端配置无损读写、AI 模式 Version B 交互与 `.cur` 对话持久化、模型思考档位二级菜单/默认折叠/窄窗折行、空占位窗原地复用、9 曲线叠加图 `create → modify → fit → inset` 防死锁压测，以及 Windows ACP `.cmd/.exe` 探测与 Named Pipe 就绪检查。
  - `tests/test_ai_connection.py`：**8 / 8 通过**（ACP/MCP 双标签页、Windows 客户端发现、Harness/WorkBuddy/Antigravity 配置与本地 MCP 实绘重开）。
  - `tests/test_drawing_templates.py`：**5 / 5 通过**（20 套内置模板、16:9 模板页交互、自定义模板上限与 `.cur` 重开保留）。
  - `tests/test_dialog_fit_and_project_followup_nov23.py`：**16 / 16 通过**。
  - `tests/test_s81_settings.py`：**9 / 9 通过**（浅/深双主题下 760×600 设置窗口零横向滚动溢出）。
  - `tests/test_field_wave_link.py`、`tests/test_store_update.py`、`tests/test_ai_sessions.py`：**10 / 10 通过**；`tests/test_ai_live.py` 实时连续处理与手动打开工程保存重开通过。
  - 7 张原生 Windows UI 实机截图与 macOS 基准图逐一核对通过（AI 浅/深色折叠与展开、设置 ACP/MCP 双标签、绘图模板 20 套 16:9 高清图、关于页 `2.5.0` 与 `Codex、Antigravity` 署名）。
- **macOS（Apple Silicon）基线验证**：
  - 2.5.0 源分支在 macOS 通过 `test_ai_mode_and_visual_upgrade.py`、`test_ai_live.py`、`test_ai_connection.py`、`test_drawing_templates.py` 共 **29 / 29 通过**，并通过真实 `agy acp --stdio` 握手与 9 曲线 AI 模式全链路压测（4 步合计 4.6 秒）。
- **待现场验证边界**：
  - 真实外部 ACP 客户端完整在线对话会话手感、Microsoft Store 正式受众升级覆盖、以及超大数据集在多 DPI 组合下的手工体验需在各自目标环境确认。

---

## 1.0.1 / 1.0.2 历史验证记录（2026-11-06）

- 更新及轴显示专项 76 个不同用例通过，默认格式/图标专项 39 个不同用例通过。
- 覆盖离线/超时/代理/限流/版本异常、相同与新版本、提醒、非阻塞请求；真实 GitHub HTTPS 和连续两次启动的 24 小时持久节流检查通过。
- 覆盖四轴独立显示、零长度刻度、撤销、保存重开、组图/三维/局部放大代表性联动，以及默认值保存、重新打开、异常回落和已有工程隔离。

## 1.0.0 build1 历史验证记录（2026-11-03）

- 必要核心 28 项通过；多窗口恢复局部放大功能区异常修复后 13 项专项和独立应用分析闭环通过。
- 扩大复查 224 项唯一用例通过，覆盖 160 项数值计算、26 项拟合/处理界面与 38 项高级绘图/主题/项目状态。
