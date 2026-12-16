# 参与贡献

欢迎提交可复现的 Bug 报告、文档改进与功能 PR。提交问题时请注明 **CurvePlot 版本、操作系统（macOS / Windows）、复现步骤、预期与实际结果**，尽量附可公开的最小合成数据，切勿包含私人实验数据、个人凭据或带本机用户路径的内部日志。

## 开发约定

- 优先复用现有的 `DataSheet`、`PlotTab`、`MultiPlotTab`、`PlotModel`、拟合/处理内核与 `.cur` 工程模型，保持原始数据、列 ID、四边轴归属与撤销/重做语义完整。
- 跨平台改动请同时核对 macOS（Unix Socket / Cocoa 入口）与 Windows（Named Pipe / `CREATE_NO_WINDOW` / UTF-8 子进程 / HiDPI）的边界条件。
- 修改版本号时只需更新 `src/tailor/version.py`，并在发布前同步 `CHANGELOG.md`、`SOURCE_MANIFEST.json` 与对应安装包校验和。
- 遵守 **GPL-3.0-or-later** 许可协议并完整保留 Tailor 上游及第三方图标/组件署名。
