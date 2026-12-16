"""Find desktop clients from the same Windows registrations Explorer uses."""

import json
import os
import re
import shutil
import subprocess
import winreg
from pathlib import Path


EXECUTABLES = {
    "codex": ("codex.exe", "codex.cmd"),
    "claude_code": ("claude.exe", "claude.cmd", "claude.bat"),
    "claude_desktop": ("Claude.exe",),
    "antigravity": ("Antigravity.exe", "Antigravity IDE.exe", "antigravity-ide.exe", "agy.exe", "agy.cmd"),
    "cursor": ("Cursor.exe", "cursor.cmd", "cursor.exe"),
    "gemini_cli": ("gemini.cmd", "gemini.exe", "gemini.bat"),
    "dsh": ("dsh.exe", "dsh.cmd"),
    "workbuddy": ("WorkBuddy.exe", "Tencent WorkBuddy.exe"),
    "opencode": ("opencode.exe", "opencode.cmd", "opencode.bat"),
}
PRODUCTS = {
    "codex": ("Codex",),
    "claude_code": ("Claude Code",),
    "claude_desktop": ("Claude", "AnthropicClaude"),
    "antigravity": ("Antigravity", "Antigravity IDE", "Google Antigravity"),
    "cursor": ("Cursor",),
    "gemini_cli": ("Gemini CLI",),
    "dsh": ("DeepSeek Harness",),
    "workbuddy": ("WorkBuddy", "Tencent WorkBuddy", "腾讯WorkBuddy"),
    "opencode": ("OpenCode",),
}
CURRENT_VERSION = r"Software\Microsoft\Windows\CurrentVersion"


def registered_paths(name):
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            access = winreg.KEY_READ | view
            for exe in EXECUTABLES[name]:
                try:
                    with winreg.OpenKey(hive, CURRENT_VERSION + "\\App Paths\\" + exe, 0, access) as key:
                        yield Path(os.path.expandvars(winreg.QueryValueEx(key, "")[0].strip('"')))
                except (OSError, TypeError):
                    continue
            try:
                with winreg.OpenKey(hive, CURRENT_VERSION + r"\Uninstall", 0, access) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for i in range(count):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, i), 0, access) as app:
                                title = winreg.QueryValueEx(app, "DisplayName")[0]
                                if not any(re.match(re.escape(p) + r"(?:$|[ (]|-)", title, re.I)
                                           for p in PRODUCTS[name]):
                                    continue
                                for field in ("InstallLocation", "DisplayIcon"):
                                    try:
                                        path = winreg.QueryValueEx(app, field)[0]
                                    except OSError:
                                        continue
                                    if path:
                                        if field == "DisplayIcon":
                                            path = re.sub(r",\s*-?\d+$", "", path)
                                        yield Path(os.path.expandvars(path.strip('" ')))
                        except (OSError, TypeError):
                            continue
            except OSError:
                continue


def codex_package(env):
    powershell = Path(env.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-AppxPackage -Name OpenAI.Codex | ForEach-Object InstallLocation | ConvertTo-Json -Compress"],
            env=env, capture_output=True, encoding="utf-8-sig", errors="replace",
            timeout=6, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        paths = json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if isinstance(paths, str):
        paths = [paths]
    return next((Path(path) for path in paths if isinstance(path, str)), None)


def candidates(name, path):
    if path.suffix.lower() in (".exe", ".cmd", ".bat"):
        if path.name.casefold() in {exe.casefold() for exe in EXECUTABLES[name]}:
            yield path
        path = path.parent
    if name == "dsh":
        yield path / "resources/runtime/cli/bin/dsh.cmd"
        yield path / "resources/runtime/cli/bin/dsh.exe"
    elif name == "codex":
        yield path / "app/resources/codex.exe"
        yield path / "resources/codex.exe"
    elif name == "cursor":
        yield path / "resources/app/bin/cursor.cmd"
        yield path / "Cursor.exe"
    elif name == "antigravity":
        yield path / "resources/app/bin/agy.cmd"
        yield path / "resources/app/bin/agy.exe"
    for exe in EXECUTABLES[name]:
        yield path / exe


def discover(name, home, env):
    if name not in EXECUTABLES:
        return None
    local = Path(env.get("LOCALAPPDATA", home / "AppData/Local"))
    roaming = Path(env.get("APPDATA", home / "AppData/Roaming"))
    roots = [
        local / "Microsoft/WindowsApps",
        roaming / "npm",
        home / ".local/bin",
        home / ".cargo/bin",
        home / "bin",
        home / ".opencode/bin",
        home / ".claude/local",
    ]
    for folder in (local / "Programs", local, env.get("ProgramFiles"), env.get("ProgramFiles(x86)")):
        if folder:
            roots.extend(Path(folder) / product for product in PRODUCTS[name])
            if name == "workbuddy":
                roots.append(Path(folder) / "Tencent/WorkBuddy")
            elif name == "antigravity":
                roots.extend(Path(folder) / "Google" / product for product in PRODUCTS[name])
    for command in EXECUTABLES[name]:
        found = shutil.which(command, path=env.get("PATH", os.defpath))
        if found:
            return Path(found).absolute()
    for root in (*roots, *registered_paths(name)):
        for candidate in candidates(name, root):
            if candidate.is_file():
                return candidate.absolute()
    if name == "codex":
        package = codex_package(env)
        if package:
            return next((p for p in candidates(name, package) if p.is_file()), None)
    return None


def harness_command(executable):
    if executable.suffix.lower() != ".cmd" or executable.parent.name != "bin":
        return None
    root = executable.parents[4] if len(executable.parents) > 4 else None
    if root is None:
        return None
    electron = root / "DeepSeek Harness.exe"
    archive = root / "resources/app.asar"
    if electron.is_file() and archive.is_file():
        script = archive / "dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
        return [str(electron), "--expose-internals", str(script)]
    return None
