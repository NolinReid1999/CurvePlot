"""Register the bundled Curve stdio server with supported clients."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tailor.windows_package import MCP_ALIAS, package_family

SERVER = "curveplot"
JSON_CLIENTS = {
    "antigravity": ("Antigravity", ".gemini/config/mcp_config.json"),
    "workbuddy": ("WorkBuddy", ".workbuddy/mcp.json"),
    "claude_code": ("Claude Code", ".claude.json"),
    "claude_desktop": ("Claude Desktop", "Library/Application Support/Claude/claude_desktop_config.json"),
    "cursor": ("Cursor", ".cursor/mcp.json"),
    "gemini_cli": ("Gemini CLI", ".gemini/settings.json"),
    "opencode": ("OpenCode", ".config/opencode/opencode.json"),
}
HARNESS_PACKAGE = "@deepseek-ai/dsh-mcp-client"
BLOCK_START = "# BEGIN CurvePlot MCP (managed by Curve)"
BLOCK_END = "# END CurvePlot MCP (managed by Curve)"
EMPTY_LIST = "# CurvePlot restores empty list on removal: "
BLOCK = re.compile(rf"(?m)^{re.escape(BLOCK_START)}\n.*?^{re.escape(BLOCK_END)}\n?", re.S)


class ConnectionError(RuntimeError):
    """An actionable setup or probe failure."""


def default_output():
    return Path.home() / "Documents" / "CurvePlot MCP" / "Output"


def server_prefix():
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        family = package_family()
        if family:
            path = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps" / family / MCP_ALIAS
            if not path.is_file():
                raise ConnectionError("请在 Windows 的「应用执行别名」设置中启用 CurvePlot MCP。")
            return [str(path)]
        path = (exe.with_name(MCP_ALIAS) if sys.platform == "win32"
                else exe.parent.parent / "Resources" / "CurveMCP" / "curveplot-mcp")
        if not os.access(path, os.X_OK):
            raise ConnectionError("安装包中的 Curve MCP 不可执行，请重新安装 Curve。")
        return [str(path)]
    runner = Path(__file__).resolve().parents[3] / "tools" / "source_mcp.py"
    if not runner.is_file():
        return [sys.executable, "-m", "tailor.ai.mcp_server"]
    interpreter = Path(sys.executable)
    if sys.platform == "win32" and interpreter.name.casefold() == "pythonw.exe":
        interpreter = interpreter.with_name("python.exe")
    return [str(interpreter), str(runner)]


def server_command(output):
    return [*server_prefix(), "--allow-local-files", "--output-dir", str(output)]


def discover(name, home, env=None):
    if sys.platform == "win32":
        from tailor.ai.windows_clients import discover as discover_windows

        return discover_windows(name, home, os.environ if env is None else env)
    apps = (Path("/Applications"), home / "Applications")
    if name == "workbuddy":
        return next((bundle for folder in apps for bundle in folder.glob("*[Bb]uddy*.app")
                     if bundle.is_dir() and bundle.name.casefold() in {"workbuddy.app", "tencent workbuddy.app"}), None)
    if name == "antigravity":
        executable = shutil.which("agy", path=(env or os.environ).get("PATH"))
        if executable:
            return Path(executable).absolute()
        return next((bundle for folder in apps
                     for title in ("Antigravity.app", "Antigravity IDE.app")
                     if (bundle := folder / title).is_dir()), None)
    if name == "claude_desktop":
        return next((bundle for folder in apps if (bundle := folder / "Claude.app").is_dir()), None)
    if name == "cursor":
        executable = shutil.which("cursor", path=(env or os.environ).get("PATH"))
        if executable:
            return Path(executable).absolute()
        return next((bundle for folder in apps if (bundle := folder / "Cursor.app").is_dir()), None)
    cli_bin = {"claude_code": "claude", "gemini_cli": "gemini", "opencode": "opencode"}.get(name, name)
    candidates = [
        shutil.which(cli_bin, path=(env or os.environ).get("PATH")),
        home / ".local/bin" / cli_bin, home / "bin" / cli_bin,
        Path("/opt/homebrew/bin") / cli_bin, Path("/usr/local/bin") / cli_bin,
    ]
    if name == "codex":
        for directory in apps:
            candidates.extend([
                directory / "Codex.app/Contents/Resources/codex",
                directory / "ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            ])
    elif name == "dsh":
        for directory in apps:
            for app_name in ("DeepSeek Harness.app", "DeepSeek.app"):
                app = directory / app_name / "Contents"
                candidates.extend([app / "Resources/runtime/cli/bin/dsh", app / "MacOS/dsh"])
        candidates.extend(sorted((home / ".nvm/versions/node").glob("*/bin/dsh"), reverse=True))
        candidates.extend(sorted((home / ".npm/_npx").glob("*/node_modules/.bin/dsh")))
    else:
        candidates.extend(sorted((home / ".nvm/versions/node").glob(f"*/bin/{cli_bin}"), reverse=True))
    return next((Path(p).absolute() for p in candidates if p and os.path.isfile(p) and os.access(p, os.X_OK)), None)


def invoke(command, env, *, timeout=15):
    try:
        return subprocess.run(command, env=env, cwd=env["HOME"], text=True,
                              encoding="utf-8", errors="replace",
                              capture_output=True, timeout=timeout,
                              creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except subprocess.TimeoutExpired as exc:
        raise ConnectionError("客户端响应超时。请检查客户端是否可正常启动。") from exc
    except OSError as exc:
        raise ConnectionError("无法启动客户端。请检查安装位置和执行权限。") from exc


def yaml_string(value):
    return json.dumps(str(value), ensure_ascii=False)


def harness_block(command):
    return (
        f"{BLOCK_START}\n"
        "- insert:\n"
        "    - id: curveplot-mcp-managed\n"
        f"      name: '{HARNESS_PACKAGE}'\n"
        "      config:\n"
        f"        serverName: {SERVER}\n"
        "        transport: stdio\n"
        f"        command: {yaml_string(command[0])}\n"
        f"        args: {json.dumps(command[1:], ensure_ascii=False)}\n"
        "        toolCallTimeoutMs: 210000\n"
        f"{BLOCK_END}\n"
    )


def replace_file(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".curve-mcp-", delete=False) as f:
        scratch = Path(f.name)
        try:
            f.write(content)
            if path.exists():
                os.chmod(scratch, path.stat().st_mode & 0o777)
            f.close()
            os.replace(scratch, path)
        finally:
            scratch.unlink(missing_ok=True)


@dataclass(frozen=True)
class Status:
    installed: bool
    registered: bool = False
    current: bool = False
    verified: bool = False

    @property
    def message(self):
        if self.verified:
            return "连接通过 · 已调用客户端绘图并重开工程"
        if not self.installed:
            return "未检测到可用的客户端命令"
        if not self.registered:
            return "已安装 · 尚未配置 Curve MCP"
        if not self.current:
            return "已配置 · 路径或输出目录需要修复"
        return "已配置 · 待实际调用测试"


class Client:
    def __init__(self, name, output, *, executable=None, env=None):
        self.name = name
        self.env = dict(os.environ if env is None else env)
        self.env.setdefault("HOME", str(Path.home()))
        home = Path(self.env["HOME"])
        self.executable = Path(executable) if executable else discover(name, home, self.env)
        if sys.platform == "win32" and executable:
            from tailor.ai.windows_clients import candidates

            chosen = self.executable
            if name == "dsh" and chosen.name.casefold() == "deepseek harness.exe":
                self.executable = next((path for path in candidates(name, chosen) if path.is_file()), chosen)
            elif name == "codex" and (chosen.parent / "resources/codex.exe").is_file():
                self.executable = chosen.parent / "resources/codex.exe"
        self.command = [str(self.executable)] if self.executable else []
        if sys.platform == "win32" and self.executable and name == "dsh":
            from tailor.ai.windows_clients import harness_command

            native = harness_command(self.executable)
            if native:
                self.command = native
                self.env["ELECTRON_RUN_AS_NODE"] = "1"
        self.output = Path(output).expanduser().resolve()
        self.patch = Path(self.env.get("DSH_HOME") or home / ".dsh").expanduser() / "cordis.patch.yml"
        if name in JSON_CLIENTS:
            self.client_title, relative_path = JSON_CLIENTS[name]
            if sys.platform == "win32" and name == "claude_desktop":
                roaming = Path(self.env.get("APPDATA") or (home / "AppData" / "Roaming"))
                self.config_path = roaming / "Claude" / "claude_desktop_config.json"
            elif sys.platform == "win32" and name == "antigravity":
                primary = home / relative_path
                alt = home / ".gemini" / "antigravity" / "mcp_config.json"
                self.config_path = alt if (not primary.exists() and alt.exists()) else primary
            else:
                self.config_path = home / relative_path
        if self.executable and name not in JSON_CLIENTS:
            self.env["PATH"] = os.pathsep.join([
                str(self.executable.parent), "/opt/homebrew/bin", "/usr/local/bin",
                self.env.get("PATH", os.defpath),
            ])

    def run(self, *args, timeout=15):
        if self.executable is None:
            raise ConnectionError("请先安装客户端，再刷新检测。DeepSeek Harness 需要可运行的 dsh 命令。")
        return invoke([*self.command, *args], self.env, timeout=timeout)

    def codex_config(self):
        result = self.run("mcp", "get", SERVER, "--json")
        if not result.returncode:
            return json.loads(result.stdout)
        if "No MCP server named" in result.stderr:
            return None
        raise ConnectionError("Codex 无法读取 MCP 配置。请检查 Codex 设置或升级客户端。")

    def patch_bytes(self):
        try:
            return self.patch.read_bytes()
        except FileNotFoundError:
            return b""

    def owned_codex(self, config):
        transport = (config or {}).get("transport") or {}
        command = transport.get("command", "")
        args = transport.get("args") or []
        if "--allow-local-files" in args and command == server_prefix()[0]:
            return True
        if (sys.platform == "win32" and len(args) == 3
                and args[:2] == ["--allow-local-files", "--output-dir"]
                and Path(command).is_absolute() and Path(command).name.casefold() == MCP_ALIAS):
            return True
        return (
            command.endswith("/Resources/CurveMCP/curveplot-mcp")
            or (command == sys.executable and args[:2] == ["-m", "tailor.ai.mcp_server"])
            or (command == "/bin/sh" and bool(args)
                and "/CurvePlot/Codex/" in args[0]
                and args[0].endswith("/plugins/curveplot/server/start.sh"))
        )

    def status(self):
        if self.name in JSON_CLIENTS:
            if not self.executable:
                return Status(False)
            _, config = self.read_json_config()
            servers = config.get(self.json_root_key(), {})
            return Status(True, SERVER in servers, self.json_current(servers.get(SERVER)))
        if not self.executable:
            return Status(False)
        if self.run("--version").returncode:
            raise ConnectionError("已找到客户端，但命令无法运行。请检查安装位置和权限。")
        if self.name == "codex":
            config = self.codex_config()
            if config is None:
                return Status(True)
            transport = config.get("transport") or {}
            expected = server_command(self.output)
            current = (config.get("enabled") and
                       [transport.get("command"), *(transport.get("args") or [])] == expected)
            return Status(True, True, bool(current))
        managed = BLOCK.search(self.patch_bytes().decode("utf-8"))
        return Status(True, bool(managed),
                      bool(managed and managed[0].rstrip() == harness_block(server_command(self.output)).rstrip()))

    def refresh(self):
        status = self.status()
        if status.current or not status.registered:
            return status
        if self.name in JSON_CLIENTS:
            return status
        expected = server_command(self.output)
        if self.name == "codex":
            config = self.codex_config()
            transport = (config or {}).get("transport") or {}
            previous, args = transport.get("command", ""), transport.get("args") or []
            outdated = config and config.get("enabled") and self.owned_codex(config)
        else:
            match = BLOCK.search(self.patch_bytes().decode("utf-8"))
            if not match:
                return status
            previous = json.loads(re.search(r"(?m)^        command: (.+)$", match[0])[1])
            args = json.loads(re.search(r"(?m)^        args: (.+)$", match[0])[1])
            outdated = True
        # Migrate a previously granted registration only when its executable
        # disappeared. An output change or legacy restricted setup is explicit.
        if (outdated and previous and not Path(previous).is_file()
                and args == expected[1:] and "--allow-local-files" in args):
            return self.setup()
        return status

    def setup(self, *, remove=False):
        if not self.executable:
            raise ConnectionError("请先安装客户端，再刷新检测。")
        if self.name in JSON_CLIENTS:
            return self.setup_json_config(remove)
        command = None if remove else server_command(self.output)
        if self.name == "codex":
            config = self.codex_config()
            if config is not None and not self.owned_codex(config):
                raise ConnectionError("Codex 已有同名的自定义 MCP 配置，请先为该配置改名。")
            if remove and config is None:
                return Status(True)
            if not remove:
                self.output.mkdir(parents=True, exist_ok=True)
            args = ("remove", SERVER) if remove else ("add", SERVER, "--", *command)
            if not remove and config and self.status().current:
                return Status(True, True, True)
            if self.run("mcp", *args).returncode:
                raise ConnectionError("Codex 配置写入失败。请检查设置文件的访问权限。")
            return self.status()

        original = self.patch_bytes()
        source = original.decode("utf-8")
        matches = list(BLOCK.finditer(source))
        if len(matches) > 1 or (not matches and (BLOCK_START in source or BLOCK_END in source)):
            raise ConnectionError("Harness 配置中的 Curve 管理标记不完整，请检查 cordis.patch.yml。")
        if remove and not matches:
            return Status(True)
        if matches:
            match = matches[0]
            updated = source[:match.start()] + ("" if remove else harness_block(command)) + source[match.end():]
            if remove:
                remaining = any(line.strip() and not line.lstrip().startswith("#")
                                for line in updated.splitlines())
                replacement = "" if remaining else "[]\n"
                updated = updated.replace(EMPTY_LIST + "[]\n", replacement, 1)
        else:
            if re.search(r'(?m)^\s*(?:id|serverName)\s*:\s*["\']?(?:curveplot|curveplot-mcp-managed)\b', source):
                raise ConnectionError("Harness 已有同名 MCP，请先为该配置改名。")
            active = [line for line in source.splitlines()
                      if line.strip() and not line.lstrip().startswith("#")]
            if active == ["[]"]:
                source = re.sub(r"(?m)^\[\]$", EMPTY_LIST + "[]", source, count=1)
                active = []
            # Only extend a block sequence. Flow sequences and explicit YAML
            # document endings are left untouched so their meaning is preserved.
            if active and (not active[0].startswith("- ") or any(line in {"...", "---"} for line in active)):
                raise ConnectionError("Harness 的 cordis.patch.yml 不是块式列表，无法安全追加配置。")
            updated = source + ("" if not source or source.endswith("\n") else "\n") + harness_block(command)
        if not remove:
            self.output.mkdir(parents=True, exist_ok=True)
        self.patch.parent.mkdir(parents=True, exist_ok=True)
        if self.patch.is_symlink() or self.patch_bytes() != original:
            raise ConnectionError("Harness 配置已变化或是符号链接。请检查后重试。")
        encoded = updated.encode("utf-8")
        if encoded != original:
            replace_file(self.patch, encoded)
        return self.status()

    def copy_text(self):
        if self.name in JSON_CLIENTS:
            return json.dumps({self.json_root_key(): {SERVER: self.json_entry()}}, ensure_ascii=False, indent=2)
        command = server_command(self.output)
        if sys.platform == "win32" and self.name == "codex":
            # PowerShell literal strings also preserve Windows path separators.
            return "& " + " ".join("'" + str(arg).replace("'", "''") + "'"
                                     for arg in [self.executable or "codex", "mcp", "add", SERVER, "--", *command])
        if self.name == "codex":
            return shlex.join(["mkdir", "-p", str(self.output)]) + "\n" + shlex.join(
                ["codex", "mcp", "add", SERVER, "--", *command]
            )
        return f"# {self.patch}\n" + harness_block(command)

    def json_root_key(self):
        return "mcp" if self.name == "opencode" else "mcpServers"

    def json_entry(self):
        command, *args = server_command(self.output)
        if self.name == "opencode":
            return {"type": "local", "command": [command, *args], "enabled": True}
        if self.name == "antigravity":
            return {"command": command, "args": args, "timeoutSeconds": 210}
        if self.name == "workbuddy":
            return {"command": command, "args": args, "timeout": 210000}
        return {"command": command, "args": args}

    def json_current(self, entry):
        if not isinstance(entry, dict):
            return False
        expected = self.json_entry()
        if self.name == "opencode":
            return entry.get("type") == "local" and entry.get("enabled", True) and entry.get("command") == expected["command"]
        if self.name == "antigravity":
            return (not entry.get("disabled") and not any(entry.get(key) for key in ("serverUrl", "url", "httpUrl"))
                    and all(entry.get(key) == expected[key] for key in ("command", "args")))
        if self.name in {"claude_code", "claude_desktop", "cursor", "gemini_cli"}:
            return not entry.get("disabled") and all(entry.get(key) == expected[key] for key in ("command", "args"))
        return entry == expected

    def read_json_config(self):
        path = self.config_path
        root_key = self.json_root_key()
        if path.is_symlink():
            raise ConnectionError(f"{self.client_title} 配置是符号链接，请在客户端中管理。")
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None, {}
        if not raw.strip():
            return raw, {}
        try:
            config = json.loads(raw)
            if not isinstance(config, dict) or not isinstance(config.get(root_key, {}), dict):
                raise ValueError()
        except ValueError as error:
            raise ConnectionError(f"{self.client_title} 的 {path.name} 格式无效，请在客户端中修正。") from error
        return raw, config

    def setup_json_config(self, remove):
        raw, config = self.read_json_config()
        root_key = self.json_root_key()
        servers = config.setdefault(root_key, {})
        current = servers.get(SERVER)
        if SERVER in servers:
            if self.name == "opencode":
                cmd_list = current.get("command") if isinstance(current, dict) else None
                command = cmd_list[0] if isinstance(cmd_list, list) and cmd_list and isinstance(cmd_list[0], str) else None
                args = cmd_list[1:] if isinstance(cmd_list, list) and all(isinstance(a, str) for a in cmd_list) else None
            else:
                command = current.get("command") if isinstance(current, dict) else None
                args = current.get("args") if isinstance(current, dict) else None
            if (not isinstance(command, str) or not isinstance(args, list) or not all(isinstance(arg, str) for arg in args)
                    or (self.name == "antigravity" and any(current.get(key) for key in ("serverUrl", "url", "httpUrl")))
                    or not self.owned_codex({"transport": {"command": command, "args": args}})):
                raise ConnectionError(f"{self.client_title} 已有同名的自定义 MCP 配置，请先在客户端中为它改名。")
        if remove:
            if SERVER not in servers:
                return Status(True)
            del servers[SERVER]
        else:
            if self.json_current(current):
                self.output.mkdir(parents=True, exist_ok=True)
                return Status(True, True, True)
            entry = self.json_entry()
            if self.name == "antigravity" and current is not None:
                entry = {**current, "command": entry["command"], "args": entry["args"]}
                entry.pop("disabled", None)
            servers[SERVER] = entry
            self.output.mkdir(parents=True, exist_ok=True)
        path = self.config_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.read_json_config()[0] != raw:
            raise ConnectionError(f"{self.client_title} 配置已变化，请重新读取后再试。")
        replace_file(path, (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return self.status()
