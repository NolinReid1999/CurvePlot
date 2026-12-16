"""ACP (Agent Client Protocol) agent registry, local discovery, and English setup guides."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AcpAgentSpec:
    id: str
    name: str
    vendor: str
    binaries: tuple[str, ...]
    acp_args: tuple[str, ...]
    default_models: tuple[str, ...]
    app_paths: tuple[str, ...]
    guide_title: str
    guide_prompt_en: str


ACP_AGENTS: tuple[AcpAgentSpec, ...] = (
    AcpAgentSpec(
        id="antigravity",
        name="Antigravity",
        vendor="Google · ACP",
        binaries=("agy",),
        acp_args=("acp", "--stdio"),
        default_models=(
            "gemini-4-neon-high",
            "gemini-4-carbon-high",
            "gemini-4-hydrogen-high",
            "gemini-pro-orchestrator-neon",
        ),
        app_paths=(
            "/Applications/Antigravity.app/Contents/Resources/app/bin/agy",
            "/Applications/Antigravity IDE.app/Contents/Resources/app/bin/agy",
        ),
        guide_title="Antigravity (Google · agy)",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for Google Antigravity (`agy`) on this machine so Curve can connect to you via `agy acp --stdio`.\n\n"
            "Tasks to perform:\n"
            "1. Verify `agy` CLI is installed and on PATH (`which agy && agy --help`). If missing, run `agy install` from Antigravity or install the Antigravity CLI into `~/.local/bin`.\n"
            "2. Confirm you are signed in (`agy models` returns available models; if not signed in, run `agy login`).\n"
            "3. Verify `agy acp --help` is available and supports `--stdio`.\n"
            "4. Report the resolved `agy` binary path and available models so Curve can connect immediately."
        ),
    ),
    AcpAgentSpec(
        id="claude_code",
        name="Claude Code",
        vendor="Anthropic · ACP",
        binaries=("claude-agent-acp", "claude-code-acp", "claude"),
        acp_args=(),
        default_models=("Claude Sonnet 4.6", "Claude Opus 4.6", "Claude Haiku 4.5"),
        app_paths=(),
        guide_title="Claude Code (Anthropic)",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for Claude Code on this machine so Curve can connect to you over ACP stdio.\n\n"
            "Tasks to perform:\n"
            "1. Verify `claude` CLI is installed and authenticated (`claude --version`).\n"
            "2. Install the official ACP adapter globally if not present: `npm install -g @zed-industries/claude-agent-acp` (or verify `claude-agent-acp` / `claude-code-acp` is on PATH).\n"
            "3. Ensure the executable is available in a standard PATH location (e.g., `/opt/homebrew/bin`, `/usr/local/bin`, or `~/.local/bin`) and confirm `which claude-agent-acp` succeeds.\n"
            "4. Run a quick non-interactive check to verify the ACP binary starts without missing runtime dependencies, then report the resolved binary path."
        ),
    ),
    AcpAgentSpec(
        id="codex",
        name="Codex",
        vendor="OpenAI · ACP",
        binaries=("codex-acp", "codex"),
        acp_args=("acp",),
        default_models=("GPT-5.4", "GPT-5.4 mini", "o3-pro"),
        app_paths=(
            "/Applications/Codex.app/Contents/Resources/codex",
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
        ),
        guide_title="Codex (OpenAI)",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for OpenAI Codex on this machine so Curve can connect to you via ACP stdio.\n\n"
            "Tasks to perform:\n"
            "1. Check whether `codex` CLI is installed and logged in (`codex --version`).\n"
            "2. Install the Codex ACP adapter if not already installed: `npm install -g @zed-industries/codex-acp` (or verify whether your installed `codex` version supports `codex acp` directly).\n"
            "3. Ensure `codex-acp` or `codex` is accessible on PATH (`/opt/homebrew/bin`, `/usr/local/bin`, or `~/.local/bin`).\n"
            "4. Verify the ACP command launches cleanly and report the exact binary path and available models."
        ),
    ),
    AcpAgentSpec(
        id="gemini_cli",
        name="Gemini CLI",
        vendor="Google · ACP",
        binaries=("gemini",),
        acp_args=("--experimental-acp",),
        default_models=("Gemini 2.5 Pro", "Gemini 2.5 Flash"),
        app_paths=(),
        guide_title="Gemini CLI (Google)",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for Google Gemini CLI on this machine so Curve can connect to you over ACP stdio.\n\n"
            "Tasks to perform:\n"
            "1. Check if `gemini` CLI is installed (`gemini --version`). If missing, install it with `npm install -g @google/gemini-cli`.\n"
            "2. Confirm your authentication (Google login or `GEMINI_API_KEY`) is configured and working.\n"
            "3. Verify `gemini --help` supports `--experimental-acp` (or `--acp`) and ensure `gemini` is on PATH (`/opt/homebrew/bin`, `/usr/local/bin`, or `~/.local/bin`).\n"
            "4. Report the resolved `gemini` binary path and ACP flag."
        ),
    ),
    AcpAgentSpec(
        id="dsh",
        name="DeepSeek Harness",
        vendor="DeepSeek · ACP",
        binaries=("dsh",),
        acp_args=("acp",),
        default_models=("DeepSeek-R1", "DeepSeek-V3.2"),
        app_paths=(
            "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh",
            "/Applications/DeepSeek Harness.app/Contents/MacOS/dsh",
            "/Applications/DeepSeek.app/Contents/Resources/runtime/cli/bin/dsh",
        ),
        guide_title="DeepSeek Harness (DeepSeek)",
        guide_prompt_en=(
            "Please configure Agent Client Protocol (ACP) support for DeepSeek Harness (`dsh`) on this machine so Curve can connect to you via ACP stdio.\n\n"
            "Tasks to perform:\n"
            "1. Verify `dsh` is installed and authenticated (`dsh --version`).\n"
            "2. Check `dsh --help` for ACP mode (`dsh acp` or `--acp`) and upgrade DeepSeek Harness if ACP support is missing.\n"
            "3. Ensure `dsh` is reachable in PATH (`/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin`, or `/Applications/DeepSeek Harness.app`).\n"
            "4. Report the resolved `dsh` executable path and confirm ACP startup works."
        ),
    ),
    AcpAgentSpec(
        id="opencode",
        name="OpenCode",
        vendor="OpenCode · ACP",
        binaries=("opencode",),
        acp_args=("acp",),
        default_models=("Auto Router", "Claude Sonnet 4.6", "GPT-5.4", "Gemini 2.5 Pro"),
        app_paths=(),
        guide_title="OpenCode",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for OpenCode on this machine so Curve can connect to you via `opencode acp`.\n\n"
            "Tasks to perform:\n"
            "1. Check if `opencode` is installed (`opencode --version`). If missing, install it via Homebrew (`brew install anomalyco/tap/opencode`) or `npm install -g opencode-ai`.\n"
            "2. Verify at least one model provider is configured in OpenCode.\n"
            "3. Verify `opencode acp --help` is available and `opencode` is on PATH.\n"
            "4. Report the resolved `opencode` path and configured default model."
        ),
    ),
    AcpAgentSpec(
        id="cursor",
        name="Cursor Agent",
        vendor="Cursor · ACP",
        binaries=("cursor-agent-acp", "cursor-agent", "agent"),
        acp_args=("acp",),
        default_models=("Claude Sonnet 4.6", "GPT-5.4", "Auto"),
        app_paths=("/Applications/Cursor.app/Contents/Resources/app/bin/cursor",),
        guide_title="Cursor Agent",
        guide_prompt_en=(
            "Please set up Agent Client Protocol (ACP) support for Cursor Agent on this machine so Curve can connect to you via ACP stdio.\n\n"
            "Tasks to perform:\n"
            "1. Verify Cursor CLI / Cursor Agent (`cursor-agent` or `agent`) is installed and logged in.\n"
            "2. Install or enable the ACP bridge (`cursor-agent acp` or `cursor-agent-acp`) and ensure the binary is in PATH (`/opt/homebrew/bin`, `/usr/local/bin`, or `~/.local/bin`).\n"
            "3. Verify the ACP stdio server starts cleanly and report the executable path."
        ),
    ),
)

ACP_BY_ID = {spec.id: spec for spec in ACP_AGENTS}


def _is_runnable(path: Path) -> bool:
    if not path or not path.is_file():
        return False
    if sys.platform == "win32":
        return path.suffix.lower() in {".exe", ".cmd", ".bat", ".com"}
    return os.access(path, os.X_OK)


def _discover_acp_windows(spec: AcpAgentSpec, home: Path, env: dict) -> tuple[Path | None, tuple[str, ...]]:
    path_env = env.get("PATH", "")
    local = Path(env.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    roaming = Path(env.get("APPDATA") or (home / "AppData" / "Roaming"))
    search_dirs = [
        local / "Microsoft" / "WindowsApps",
        roaming / "npm",
        home / ".local" / "bin",
        home / ".cargo" / "bin",
        home / "bin",
        home / ".opencode" / "bin",
        home / ".claude" / "local",
        local / "Programs" / "antigravity" / "resources" / "app" / "bin",
        local / "Programs" / "antigravity" / "resources" / "bin",
        local / "Programs" / "antigravity" / "bin",
        local / "Programs" / "cursor" / "resources" / "app" / "bin",
        local / "Programs" / "DeepSeek Harness" / "resources" / "runtime" / "cli" / "bin",
    ]
    suffixes = (".exe", ".cmd", ".bat", "")

    for binary in spec.binaries:
        args = () if binary.endswith("-acp") else spec.acp_args
        for ext in suffixes:
            probe_name = binary if binary.lower().endswith((".exe", ".cmd", ".bat")) else f"{binary}{ext}"
            found = shutil.which(probe_name, path=path_env)
            if found:
                cand = Path(found)
                if _is_runnable(cand):
                    return cand.resolve(), args
        for folder in search_dirs:
            if not folder.is_dir():
                continue
            for ext in (".exe", ".cmd", ".bat"):
                cand = folder / f"{binary}{ext}"
                if _is_runnable(cand):
                    return cand.resolve(), args

    # Reuse Windows desktop/MSIX registry discovery for CLI-capable agents (codex, dsh, gemini_cli, opencode, claude_code).
    if spec.id in {"codex", "dsh", "gemini_cli", "opencode", "claude_code"}:
        from tailor.ai.windows_clients import discover as discover_windows

        found_win = discover_windows(spec.id, home, env)
        if found_win and _is_runnable(found_win):
            stem = found_win.stem.lower()
            args = () if stem.endswith("-acp") else spec.acp_args
            return found_win.resolve(), args

    return None, spec.acp_args


def discover_acp_executable(spec: AcpAgentSpec, *, home: Path | None = None, env: dict | None = None) -> tuple[Path | None, tuple[str, ...]]:
    """Locate an installed ACP binary and its launch arguments for the given agent."""
    home = home or Path.home()
    env = env or os.environ
    if sys.platform == "win32":
        return _discover_acp_windows(spec, home, env)
    path_env = env.get("PATH", "")
    search_dirs = [
        home / ".local/bin",
        home / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]
    nvm_dir = home / ".nvm/versions/node"
    if nvm_dir.is_dir():
        search_dirs.extend(sorted((p / "bin" for p in nvm_dir.iterdir() if p.is_dir()), reverse=True))

    for binary in spec.binaries:
        found = shutil.which(binary, path=path_env)
        candidates = [Path(found)] if found else []
        candidates.extend(folder / binary for folder in search_dirs)
        for cand in candidates:
            if _is_runnable(cand):
                # Dedicated *-acp adapter binaries take no subcommand.
                args = () if binary.endswith("-acp") else spec.acp_args
                return cand.resolve(), args

    for raw in spec.app_paths:
        cand = Path(raw)
        if _is_runnable(cand):
            return cand.resolve(), spec.acp_args
    return None, spec.acp_args


def discover_all_acp(*, home: Path | None = None, env: dict | None = None) -> dict[str, tuple[Path | None, tuple[str, ...]]]:
    return {spec.id: discover_acp_executable(spec, home=home, env=env) for spec in ACP_AGENTS}


def prompt_for_platform(spec: AcpAgentSpec) -> str:
    text = spec.guide_prompt_en
    if sys.platform != "win32":
        return text
    return (
        text.replace("`which ", "`where ")
        .replace("`/opt/homebrew/bin`, `/usr/local/bin`, or `~/.local/bin`", "`%APPDATA%\\npm`, `%USERPROFILE%\\.local\\bin`, or `%LOCALAPPDATA%\\Microsoft\\WindowsApps`")
        .replace("`/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin`, or `/Applications/DeepSeek Harness.app`", "`%APPDATA%\\npm`, `%USERPROFILE%\\.local\\bin`, or `%LOCALAPPDATA%\\Programs\\DeepSeek Harness`")
        .replace("into `~/.local/bin`", "onto Windows PATH (e.g. `%USERPROFILE%\\.local\\bin` or `%APPDATA%\\npm`)")
    )


def show_acp_guide_dialog(parent=None, focus_agent: str | None = None):
    """Show the shared English ACP configuration guide dialog with one-click Copy buttons."""
    from PySide6 import QtCore, QtWidgets

    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle("ACP 连接指引（复制英文指令发给对应 AI 自动配置）")
    dialog.resize(680, 520)
    dialog.setMinimumSize(560, 420)
    root = QtWidgets.QVBoxLayout(dialog)
    root.setContentsMargins(16, 14, 16, 14)
    root.setSpacing(10)

    intro = QtWidgets.QLabel(
        "选择对应主流 AI 客户端并复制下方英文配置指令，直接发送给该 AI，由它自动完成 ACP 安装与路径检查；"
        "完成后回到 Curve 点击刷新即可连接。"
    )
    intro.setWordWrap(True)
    intro.setProperty("muted", True)
    root.addWidget(intro)

    tabs = QtWidgets.QTabWidget(dialog)
    tabs.setObjectName("inspectorTabs")
    tabs.setStyleSheet(
        "QTabWidget#inspectorTabs::tab-bar { left: 0px; }"
        "QTabWidget#inspectorTabs::pane { border: 0; border-top: 1px solid palette(mid); }"
    )
    target_index = 0
    for idx, spec in enumerate(ACP_AGENTS):
        if focus_agent and spec.id == focus_agent:
            target_index = idx
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(f"{spec.guide_title}")
        title.setProperty("cardTitle", True)
        header.addWidget(title, 1)
        copy_btn = QtWidgets.QPushButton("Copy Prompt")
        copy_btn.setProperty("intent", "primary")
        copy_btn.setMinimumHeight(30)
        header.addWidget(copy_btn)
        layout.addLayout(header)

        prompt_text = prompt_for_platform(spec)
        editor = QtWidgets.QPlainTextEdit(prompt_text)
        editor.setReadOnly(True)
        layout.addWidget(editor, 1)

        def _copy(text=prompt_text, btn=copy_btn):
            QtWidgets.QApplication.clipboard().setText(text)
            btn.setText("Copied")
            QtCore.QTimer.singleShot(1400, btn, lambda b=btn: b.setText("Copy Prompt"))

        copy_btn.clicked.connect(_copy)
        tabs.addTab(page, spec.name)

    tabs.setCurrentIndex(target_index)
    root.addWidget(tabs, 1)

    footer = QtWidgets.QHBoxLayout()
    footer.addStretch(1)
    close_btn = QtWidgets.QPushButton("关闭")
    close_btn.clicked.connect(dialog.accept)
    footer.addWidget(close_btn)
    root.addLayout(footer)
    dialog.exec()
    return dialog
