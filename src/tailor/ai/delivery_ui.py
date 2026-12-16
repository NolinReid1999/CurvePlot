"""Local native handoff for MCP plotting with a nonmodal progress notice."""

import json
import os
import socket
import sys
from pathlib import Path

from PySide6 import QtCore, QtNetwork
from shiboken6 import isValid

from tailor.ai.delivery import MAX_MESSAGE, bundle, endpoint
from tailor.ai.live_ui import LiveProjects


class JobDelivery(QtCore.QObject):
    def __init__(self, window, address):
        self.projects = window.projects
        super().__init__(self.projects)
        self.server = QtNetwork.QLocalServer(self)
        self.server.setSocketOptions(QtNetwork.QLocalServer.UserAccessOption)
        if not self.server.listen(str(address)):
            if sys.platform == "win32":
                return
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(address))
                except ConnectionRefusedError:
                    QtNetwork.QLocalServer.removeServer(str(address))
                except OSError:
                    return
                else:
                    return
            if not self.server.listen(str(address)):
                return
        self.peers = set()
        self.finished = set()
        self.jobs = {}
        self.live = LiveProjects(self)
        self.server.newConnection.connect(self.accept, QtCore.Qt.QueuedConnection)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.finish_ready)

    def accept(self):
        while self.server.hasPendingConnections():
            peer = self.server.nextPendingConnection()
            if peer is None or not isValid(peer):
                continue
            self.peers.add(peer)
            peer.readyRead.connect(lambda peer=peer: self.read(peer), QtCore.Qt.QueuedConnection)
            peer.disconnected.connect(lambda peer=peer: self.remove(peer), QtCore.Qt.QueuedConnection)
            peer.setReadBufferSize(MAX_MESSAGE)
            QtCore.QTimer.singleShot(0, self, lambda peer=peer: self.read(peer))

    def connected(self, peer):
        return peer in self.peers and isValid(peer)

    def reply(self, peer, status, **fields):
        peer.write((json.dumps({"status": status, **fields}, ensure_ascii=False) + "\n").encode())
        peer.flush()

    def read(self, peer):
        while self.connected(peer) and peer not in self.finished and peer.canReadLine():
            try:
                data = json.loads(bytes(peer.readLine(MAX_MESSAGE)))
                action = data["action"]
                if not isinstance(data.get("id"), str) or len(data["id"]) != 32:
                    raise ValueError()
                if action == "live" and peer not in self.jobs:
                    self.jobs[peer] = (data["id"], None, None)
                    self.live.command(peer, data["operation"], data["request"])
                elif action == "start" and peer not in self.jobs:
                    owner = self.projects.active
                    notice = getattr(owner, "_notice", None)
                    if notice is not None:
                        notice.begin(data["id"], "AI 正在生成工程…")
                    self.jobs[peer] = (data["id"], None, notice)
                    self.reply(peer, "started")
                elif action == "open" and peer in self.jobs:
                    token, opening, notice = self.jobs[peer]
                    path = Path(data["path"])
                    if token != data["id"] or opening or not path.is_absolute() or path.suffix.lower() != ".cur" or not path.is_file():
                        raise ValueError()
                    owner = self.projects.active
                    opened = owner.open_project_dialog(filename=path) if owner else None
                    if opened is None:
                        self.reply(peer, "open_failed")
                        self.finish(peer)
                    else:
                        self.jobs[peer] = (token, opened, notice)
                        self.timer.start()
                else:
                    raise ValueError()
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.reply(peer, "open_failed")
                self.finish(peer)
        if self.connected(peer) and peer.bytesAvailable() >= MAX_MESSAGE:
            self.remove(peer)

    def finish_ready(self):
        active = False
        for peer, (_, owner, _) in list(self.jobs.items()):
            if owner is not None:
                if not isValid(owner):
                    self.reply(peer, "open_failed")
                    self.finish(peer)
                elif not owner.graph_initialization_busy():
                    self.reply(peer, "opened")
                    self.finish(peer)
                else:
                    active = True
        if not active:
            self.timer.stop()

    def finish(self, peer):
        self.finished.add(peer)
        job = self.jobs.pop(peer, None)
        if job and job[2] is not None and isValid(job[2]):
            job[2].finish(job[0])

    def remove(self, peer):
        if peer not in self.peers:
            return
        self.peers.remove(peer)
        self.live.cancel(peer)
        self.finish(peer)
        self.finished.discard(peer)
        if isValid(peer):
            peer.disconnectFromServer()
            peer.deleteLater()


def _normalize_address(raw):
    text = str(raw)
    if sys.platform == "win32":
        prefix = "\\\\.\\pipe\\"
        return text[len(prefix):] if text.lower().startswith(prefix) else text
    return Path(text)


def install(window):
    override = os.environ.get("CURVE_LIVE_SOCKET")
    app = bundle()
    if app is not None or override:
        try:
            address = _normalize_address(override) if override else endpoint(app)
            delivery = JobDelivery(window, address)
            delivery.address = address
            return delivery
        except OSError:
            return None
    return None


def ensure_live_socket(window):
    """Ensure a local live IPC socket/pipe is listening (works in both bundled app and dev runs)."""
    existing = getattr(window.projects, "_ai_delivery", None) or getattr(window.projects, "_acp_delivery", None)
    if existing is not None and getattr(existing, "server", None) and existing.server.isListening():
        saved = getattr(existing, "address", None)
        if saved:
            return saved
        if sys.platform == "win32":
            return _normalize_address(existing.server.serverName() or existing.server.fullServerName())
        return Path(existing.server.fullServerName())
    override = os.environ.get("CURVE_LIVE_SOCKET")
    app = bundle()
    try:
        if override:
            address = _normalize_address(override)
        elif app is not None:
            address = endpoint(app)
        elif sys.platform == "win32":
            address = f"CurvePlot-AI-Live-{os.getpid()}"
        else:
            root = Path("/tmp") / f"curve-ai-{os.getuid()}"
            root.mkdir(mode=0o700, exist_ok=True)
            address = root / f"live-{os.getpid()}.sock"
        delivery = JobDelivery(window, address)
        if delivery.server.isListening():
            delivery.address = address
            window.projects._acp_delivery = delivery
            return address
    except OSError:
        return None
    return None
