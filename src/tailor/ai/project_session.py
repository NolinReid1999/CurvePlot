"""A bounded project cache with a durable, local journal of field edits."""

import copy
import hashlib
import json
import os
import secrets
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid5

from tailor.ai.edit_contracts import Edit
from tailor.ai.edit_project import Graph, abort, find_graph, read_model, verify_source


def identity(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_json(path, value):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".draft-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def file_lock(path):
    # This lock coordinates the local MCP clients. The GUI's own autosave is
    # independent, so the original file's fingerprint is also checked at commit.
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            if not stream.tell():
                stream.write(b"\x00")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX)
            yield


def apply_batch(model, batch):
    # The adapters edit the selected graph record. Other graphs, source fit
    # records and worksheet data are shared read-only across a transaction.
    graph_id, original = find_graph(model, batch["graph"])
    record = copy.deepcopy(original)
    candidate = {**model, "plots": list(model["plots"]), "multiplots": list(model["multiplots"])}
    collection = "multiplots" if "plots" in record else "plots"
    index = next(i for i, item in enumerate(model[collection]) if item is original)
    candidate[collection][index] = record
    kind = batch.get("kind")
    if kind == "theme":
        from tailor import drawing_templates as dt

        template = dt.find_theme(batch["theme"])
        if template is None:
            abort("unknown_theme", f"找不到主题「{batch['theme']}」。")
        source_styles = {p["id"]: p.get("curve_style", {}) for p in model.get("plots", [])}
        dt.apply_theme_to_record(record, template, source_styles=source_styles)
        changes = [{"id": "theme", "changes": {"theme": {"requested": batch["theme"], "applied": template.get("key", template["id"])}}}]
        return candidate, graph_id, changes, record != original
    if kind == "palette":
        from tailor import drawing_templates as dt

        palette = dt.find_palette(batch["palette"])
        if palette is None:
            abort("unknown_palette", f"找不到配色板「{batch['palette']}」。")
        source_styles = {p["id"]: p.get("curve_style", {}) for p in model.get("plots", [])}
        dt.apply_palette_to_record(record, palette, source_styles=source_styles, focus_index=batch.get("focus_index"))
        changes = [{"id": "palette", "changes": {"palette": {"requested": batch["palette"], "applied": palette["id"]}}}]
        return candidate, graph_id, changes, record != original
    namespace = UUID(batch["id"])
    numbers = iter(range(1001))
    graph = Graph(candidate, graph_id, record, identifier=lambda: uuid5(namespace, str(next(numbers))).hex)
    changes = graph.apply([Edit.model_validate(patch) for patch in batch["patches"]])
    changed = record != original or candidate["plot_num"] != model["plot_num"]
    return candidate, graph_id, changes, changed


class ProjectSession:
    def __init__(self, path, directory):
        self.path = path
        self.id = hashlib.sha256(os.fsencode(path)).hexdigest()[:32]
        self.recovery = directory / (self.id + ".json")
        self.lockfile = directory / (self.id + ".lock")
        self.model = None
        self.version = None
        self.loaded_from = None
        self.revision = None
        self.batches = []

    def info(self):
        return {"project_path": str(self.path), "session_id": self.id,
                "version": self.version, "dirty": bool(self.batches)}

    def load(self, expected=None):
        current = identity(self.path)
        revision = identity(self.recovery)
        if self.model is not None and current == self.loaded_from and revision == self.revision:
            self.check_version(expected)
            return
        version, model, edit_error = read_model(self.path, expected, report_editability=True)
        try:
            journal = json.loads(self.recovery.read_text(encoding="utf-8")) if revision else {}
        except ValueError:
            abort("invalid_recovery", "草稿恢复记录无法读取。原工程保持不变。")
        if not isinstance(journal, dict):
            abort("invalid_recovery", "草稿恢复记录无法读取。原工程保持不变。")
        if journal and journal.get("committing") != version:
            if journal.get("schema") != 1 or not isinstance(journal.get("batches"), list):
                abort("invalid_recovery", "草稿恢复记录无法读取。原工程保持不变。")
            if journal.get("base") != version:
                abort("recovery_conflict", "原工程在草稿生成后已改变。请另存原工程副本或明确丢弃旧草稿。")
            if edit_error:
                raise edit_error
            for batch in journal["batches"]:
                model, _, _, _ = apply_batch(model, batch)
        else:
            journal = {}
        if current != identity(self.path) or revision != identity(self.recovery):
            abort("stale_project", "工程或草稿在读取期间已改变，请重试。")
        self.model, self.version, self.loaded_from, self.revision = model, version, current, revision
        self.batches = journal.get("batches", [])
        self.edit_error = edit_error

    def prepare_worker(self, expected, *, editing):
        # The offscreen worker loads the full model itself. Only deserialize
        # here when it needs a draft model as its input.
        revision = identity(self.recovery)
        if revision or self.model is not None:
            self.load(expected)
            if editing and self.edit_error:
                raise self.edit_error
            return
        self.loaded_from = identity(self.path)
        self.version = digest(self.path)
        self.revision, self.batches = None, []
        self.check_version(expected)
        self.check_unchanged()

    def check_version(self, expected):
        if expected and self.version != expected:
            abort("stale_project", "工程已改变，请重新检查工程。")

    def edit(self, request):
        if self.edit_error:
            raise self.edit_error
        batch = {"id": secrets.token_hex(16), "graph": request.graph,
                 "patches": [item.model_dump() for item in request.patches]}
        candidate, graph, changes, changed = apply_batch(self.model, batch)
        batch["graph"] = graph
        batch["axis"] = [entry for entry in changes if entry["id"].startswith("axis:")]
        return candidate, graph, changes, batch if changed else None

    def edit_theme(self, request):
        if self.edit_error:
            raise self.edit_error
        batch = {"id": secrets.token_hex(16), "kind": "theme", "graph": request.graph, "theme": request.theme}
        candidate, graph, changes, changed = apply_batch(self.model, batch)
        batch["graph"] = graph
        return candidate, graph, changes, batch if changed else None

    def edit_palette(self, request):
        if self.edit_error:
            raise self.edit_error
        batch = {"id": secrets.token_hex(16), "kind": "palette", "graph": request.graph,
                 "palette": request.palette, "focus_index": request.focus_index}
        candidate, graph, changes, changed = apply_batch(self.model, batch)
        batch["graph"] = graph
        return candidate, graph, changes, batch if changed else None

    def check_unchanged(self, *, hash_file=False):
        if identity(self.path) != self.loaded_from or identity(self.recovery) != self.revision:
            abort("stale_project", "保存前发现工程或草稿已变化，请重新打开当前工程。")
        if hash_file:
            verify_source(self.path, self.version)

    def record(self, model, batch):
        if len(self.batches) >= 1000:
            abort("draft_full", "草稿已积累 1000 批修改，请先保存。")
        with file_lock(self.lockfile):
            self.check_unchanged()
            batches = [*self.batches, batch]
            atomic_json(self.recovery, {"schema": 1, "base": self.version, "batches": batches})
            self.model, self.batches, self.revision = model, batches, identity(self.recovery)

    def discard(self, expected=None):
        with file_lock(self.lockfile):
            if expected:
                verify_source(self.path, expected)
            self.recovery.unlink(missing_ok=True)
            self.model = None

    def finish(self):
        self.model = None
        try:
            self.recovery.unlink(missing_ok=True)
        except OSError:
            # The replacement is already committed; do not report save failure.
            pass

    def save_as(self, staged, destination):
        with file_lock(self.lockfile):
            self.check_unchanged(hash_file=True)
            try:
                os.link(staged, destination)
            except FileExistsError:
                abort("output_exists", "指定的工程文件已存在。")
            self.finish()

    def commit(self, staged, saved_version):
        # The native writer already fsyncs the staged file. Make a second
        # durable copy only when the source is on a different volume.
        candidate = staged
        try:
            if staged.stat().st_dev != self.path.parent.stat().st_dev:
                fd, temporary = tempfile.mkstemp(prefix=".curve-save-", dir=self.path.parent)
                candidate = Path(temporary)
                with os.fdopen(fd, "wb") as output, staged.open("rb") as source:
                    shutil.copyfileobj(source, output)
                    output.flush()
                    os.fsync(output.fileno())
            with file_lock(self.lockfile):
                self.check_unchanged(hash_file=True)
                os.chmod(candidate, stat.S_IMODE(self.path.stat().st_mode))
                if self.batches:
                    atomic_json(self.recovery, {"schema": 1, "base": self.version,
                                                "batches": self.batches, "committing": saved_version})
                    self.revision = identity(self.recovery)
                self.check_unchanged()
                os.replace(candidate, self.path)
                self.finish()
        finally:
            if candidate != staged:
                candidate.unlink(missing_ok=True)


def axis_checks(batches):
    graphs = {}
    for batch in batches:
        for entry in batch.get("axis", []):
            changes = graphs.setdefault(batch["graph"], {}).setdefault(entry["id"], {})
            fields = entry["changes"]
            if "major" in fields:
                changes.pop("major_count", None)
            if "major_count" in fields:
                changes.pop("major", None)
            changes.update(fields)
    return {graph: [{"id": key, "changes": fields} for key, fields in entries.items()]
            for graph, entries in graphs.items()}


def native_check_needed(batches):
    # Style-only changes use the native model decoder. Axis interactions and
    # structural changes additionally exercise the existing rendered document.
    for batch in batches:
        if batch.get("axis"):
            return True
        for patch in batch.get("patches", ()):
            if "action" in patch["changes"] or any(
                key.endswith(":new") for key in patch["targets"]
            ) or {"x_axis", "y_axis"} & patch["changes"].keys():
                return True
    return False
