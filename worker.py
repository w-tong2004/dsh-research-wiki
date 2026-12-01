"""Execute local Research Wiki requests over stdin (one-shot JSON or NDJSON)."""

import hashlib
from bisect import bisect_right
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

from collections import deque
from time import monotonic, time_ns
from store import cancellation, deployment, files, knowledge, library


SUPPORTED = {".pdf", ".md", ".markdown", ".txt"}
TYPES = {"paper", "chat", "note", "trajectory", "exemplar"}


# Retired actions stay recognizable for old clients, without loading their engines.
RETIRED_ACTIONS = {
    "graph": "library_lineage",
    **dict.fromkeys(("graph_hierarchy", "graph_neighbors", "graph_edge_evidence", "paths",
                     "communities"), "paper_relations"),
    **dict.fromkeys(("paper_matrix", "scan_disagreements", "analyze", "scan_next", "scan_commit", "disagreement_candidates",
                     "disagreement_targets", "disagreement_overview", "disagreement_finish"), "project_compare"),
    **dict.fromkeys(("ontology_align", "ontology_rebuild", "ontology_suggest"), "list_aliases"),
    "compile_wiki": "project_export", "wiki_lint": "project_materials",
}


def text_arg(value, name):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


def absolute(value, name):
    path = Path(text_arg(value, name))
    if not path.is_absolute():
        raise ValueError(f"{name} must be an absolute path")
    return path


def select_kind(value):
    if value not in TYPES:
        raise ValueError("kind must be paper, chat, note, trajectory or exemplar")
    return value


def digest(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def pdf_text(stream):
    from store import pdf_ast
    return pdf_ast.pdf_text(stream, _legacy_pdf_text)


def _legacy_pdf_text(stream):
    # A private installation supports Desktop without changing its Python environment.
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_DATA_HOME")
    base = Path(base) if base else Path.home() / ".local" / "share"
    private = base / "DeepSeekHarness" / "research-wiki-runtime" / "python"
    if private.is_dir():
        sys.path.append(str(private))
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF input requires pypdf in the plugin worker Python environment") from exc
    pages = []
    ranges = []
    length = 0
    unreadable = []
    reader = PdfReader(stream)
    for number, page in enumerate(reader.pages, 1):
        body = (page.extract_text() or "").strip()
        if not body:
            unreadable.append(number)
            continue
        prefix = f"[PDF {number}]\n"
        start = length + len(prefix) + (2 if pages else 0)
        length = start + len(body)
        ranges.append({"page": number, "start": start, "end": length})
        pages.append(prefix + body)
    if not pages:
        raise ValueError("PDF has no extractable text. Supply an OCR text/PDF version.")
    warnings = ["PDF pages without extractable text: " + ", ".join(map(str, unreadable))] if unreadable else []
    return "\n\n".join(pages), warnings, ranges


def ingest_result(meta, change, warnings=None):
    return files.result(meta, change, warnings)


def import_file(db, args, *, from_sync=False):
    path = absolute(args["path"], "path").resolve(strict=True)
    started_at = time_ns()
    if not path.is_file() or path.suffix.lower() not in SUPPORTED:
        raise ValueError("Expected a PDF, Markdown or TXT file")
    key = os.path.normcase(str(path))
    tracked = files.lookup(db, key)
    sid = text_arg(args["source_id"], "source_id") if "source_id" in args else None
    kind = select_kind(args["kind"]) if args.get("kind") is not None else None
    title = text_arg(args["title"], "title") if "title" in args else None
    verify = args.get("verify", False)
    if type(verify) is not bool:
        raise ValueError("verify must be a boolean")
    with path.open("rb") as source:
        state = files.file_state(source)
        if not verify:
            cached = files.cached(db, tracked, state, sid, kind, title, from_sync)
            if cached is not None:
                return {**cached, "path": str(path)}
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as snapshot:
            hasher = hashlib.sha256()
            while block := source.read(1024 * 1024):
                hasher.update(block)
                snapshot.write(block)
            raw = hasher.hexdigest()
            def check_unchanged():
                with path.open("rb") as current:
                    if state != files.file_state(source) or state != files.file_state(current):
                        raise ValueError("File changed while being read. Retry the import.")
                    if not state.reliable:
                        current_hash = hashlib.sha256()
                        while block := current.read(1024 * 1024):
                            current_hash.update(block)
                        if current_hash.hexdigest() != raw:
                            raise ValueError("File bytes changed during import. Retry the import.")

            check_unchanged()
            params = (db, path, state, raw, sid, kind, title, from_sync, tracked)
            existing = files.register(*params)
            if existing is not None:
                return {**existing, "path": str(path)}
            snapshot.seek(0)
            if path.suffix.lower() == ".pdf":
                from store import import_issues
                try:
                    document = pdf_text(snapshot)
                except ValueError as error:
                    if "no extractable text" in str(error).lower():
                        check_unchanged()
                        import_issues.record(db, path, started_at, "未提取到原文。完成 OCR 后重新导入此文件。")
                    raise
            else:
                body = snapshot.read().decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
                document = (body, [], None)
            check_unchanged()
            result = {**files.register(*params, document=document), "path": str(path)}
            if path.suffix.lower() == ".pdf":
                missing_pages = [warning for warning in document[1] if warning.startswith("PDF pages without extractable text:")]
                import_issues.record(db, path, started_at, " ".join(missing_pages))
            return result


def import_source(db, args, *, create_or_replay=False):
    if "path" in args and "content" in args:
        raise ValueError("Supply exactly one of path or content")
    if "path" in args:
        if create_or_replay:
            raise ValueError("This operation registers inline content only")
        if "expected_digest" in args:
            raise ValueError("expected_digest is supported on inline source updates")
        return import_file(db, args)
    sid = text_arg(args.get("source_id"), "source_id")
    content = text_arg(args.get("content"), "content")
    content_digest = digest(content)
    with library._connection(db, write=True, create=True) as conn:
        previous = library._metadata(conn, sid)
        title = text_arg(args.get("title") or (previous and previous["title"]) or sid, "title")
        kind = select_kind(args.get("kind") or (previous and previous["kind"]) or "note")
        metadata_changed = previous is not None and (kind, title) != (previous["kind"], previous["title"])
        if create_or_replay and previous and (previous["digest"] != content_digest or metadata_changed):
            raise ValueError("source_id already exists; read the source and pass its expected_digest to update it")
        expected = args.get("expected_digest")
        meta = library.put(db, sid, kind, title, content, content_digest, connection=conn, expected_digest=expected)
        changed = meta["changed"] or (expected is not None and metadata_changed)
        return ingest_result(meta, "added" if previous is None else ("updated" if changed else "unchanged"))


def ordinary_path(path):
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def sync(db, args):
    root = absolute(args.get("directory"), "directory").resolve(strict=True)
    if not root.is_dir():
        raise ValueError("directory must be a folder")
    offset, limit = args.get("offset", 0), args.get("limit", 40)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Invalid offset or limit (1–200)")
    if args.get("kind"):
        select_kind(args["kind"])
    verify = args.get("verify", False)
    if type(verify) is not bool:
        raise ValueError("verify must be a boolean")
    cursor = args.get("cursor")
    register_all = args.get("register_all", False)
    if type(register_all) is not bool or (register_all and (cursor is not None or offset or "limit" in args)):
        raise ValueError("register_all takes one whole directory without pagination")
    if cursor is not None:
        if offset or not isinstance(cursor, str) or not cursor or "\x00" in cursor:
            raise ValueError("Use the next_cursor alone to continue scanning.")
        try:
            cursor_root, last_key = json.loads(cursor)
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid scan cursor") from exc
        if cursor_root != os.path.normcase(str(root)) or not isinstance(last_key, str):
            raise ValueError("Scan cursor belongs to another directory or is invalid")
    paths, errors = [], []
    error_count = 0
    def record_error(path, exc):
        nonlocal error_count
        error_count += 1
        if not register_all or len(errors) < 40:
            errors.append({"path": str(path), "error": str(exc)})
    def on_error(exc):
        record_error(exc.filename, exc)
    for folder, directories, filenames in os.walk(root, onerror=on_error):
        parent = Path(folder)
        safe_dirs = []
        for name in directories:
            try:
                if ordinary_path(parent / name):
                    safe_dirs.append(name)
            except OSError as exc:
                on_error(exc)
        directories[:] = sorted(safe_dirs)
        for name in sorted(filenames):
            path = parent / name
            if path.suffix.lower() not in SUPPORTED:
                continue
            try:
                if ordinary_path(path) and path.is_file():
                    paths.append(path)
            except OSError as exc:
                on_error(exc)
    paths.sort(key=lambda path: os.path.normcase(str(path)))
    if cursor is not None:
        offset = bisect_right(paths, last_key, key=lambda path: os.path.normcase(str(path)))
    batch = paths if register_all else paths[offset:offset + limit]
    items = []
    counts = {key: 0 for key in ("added", "updated", "unchanged", "moved", "duplicate", "excluded", "errors")}
    for path in batch:
        cancellation.check_cancelled()
        try:
            item = import_file(db, {"path": str(path), "kind": args.get("kind"), "verify": verify}, from_sync=True)
            counts[item["change"]] += 1
            if not register_all:
                items.append(item)
        except Exception as exc:
            record_error(path, exc)
    counts["errors"] = error_count
    more = not register_all and offset + limit < len(paths)
    next_cursor = json.dumps([os.path.normcase(str(root)), os.path.normcase(str(batch[-1]))]) if more else None
    return {"items": items, "counts": counts, "errors": errors, "errors_truncated": error_count > len(errors), "files_found": len(paths),
            "next_cursor": next_cursor, "next_offset": offset + limit if more else None}


def search_library(db, query, limit=12, include_raw=False, include_titles=False):
    result = library.search(db, query, limit, include_titles=include_titles)
    if not include_raw:
        return result
    result["raw_hits"] = library.raw_search(db, query, limit)
    return result


def dispatch(request):
    path = deployment.resolved(absolute(request["db"], "db"))
    db = str(path)
    action, args = request["action"], request.get("args", {})
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    if action in RETIRED_ACTIONS:
        return {"retired": True, "action": action, "replacement": RETIRED_ACTIONS[action],
                "protocol_version": 1}
    deployment.check_request(path, action, args)
    if action in {"task_enqueue_index", "task_claim", "task_renew", "task_finish", "task_status", "index_task_batch",
                  "extraction_claim", "extraction_renew", "extraction_finish"}:
        from store import task_lease
        return task_lease.dispatch(db, action, args)
    if action in {"checkpoint", "finalize", "commit"}:
        from store import task_lease
        fields = dict(args)
        with task_lease.credential(fields.pop("lease_token", None)):
            return getattr(library, action)(db, **fields)
    if action == "capabilities":
        from store.search_index import FORMAT
        return {"version": "1.2.1", "protocol_version": 1, "schema_version": library._SCHEMA_VERSION,
                "index_format": FORMAT, "navigation": ["search", "libraryLineage", "projects", "experience"],
                "retired_actions": sorted(RETIRED_ACTIONS)}
    if action.startswith(("project_", "archive_")):
        from store import workspace
        return workspace.dispatch(db, action, args)
    if action in {"source_export", "experience_export"}:
        from store import selected_export
        return getattr(selected_export, action)(db, **args)
    if action.startswith("experience_"):
        from store import experience
        return experience.dispatch(db, action, args)
    if action.startswith("ccfa_"):
        from store import ccfa_builtin
        return ccfa_builtin.dispatch(db, action, args)
    if action in {"search_v1", "hybrid_search", "discover", "search"}:
        from store import search_v1
        if action == "search_v1":
            return search_v1.search(db, **args)
        if action == "discover":
            return search_v1.discover(db, args["query"], args.get("limit", 12))
        if action == "search":
            legacy = search_library(db, args["query"], args.get("limit", 12),
                                    args.get("include_raw", False), args.get("include_titles", False))
            return {**legacy, **search_v1.search(db, args["query"], args.get("limit", 12), mode="keyword")}
        return search_v1.search(db, args["query"], args.get("limit", 12), source_id=args.get("source_id"))
    if action == "sections":
        from store.pdf_ast import sections
        return sections(db, **args)
    if action == "vocabulary":
        return knowledge.vocabulary(db, limit=args.get("limit", 40))
    if action == "prepare_candidates":
        from store.extraction import prepare_candidates
        return prepare_candidates(**args)
    if action == "import":
        return import_source(db, args)
    if action == "import_if_absent":
        return import_source(db, args, create_or_replay=True)
    if action == "sync":
        return sync(db, args)
    if action in {"index_status", "job_status", "index_batch", "build_index", "rollback_index"}:
        from store import search_v1
        if action in {"index_batch", "build_index"}:
            return search_v1.build_index(db, **args)
        if action == "rollback_index":
            return search_v1.rollback_index(db)
        index = search_v1.index_status(db)
        if action == "index_status":
            return index
        from store import batch
        with library._connection(db) as conn:
            from store import task_lease
            return {**batch.counts(conn), "index": index, "background_tasks": task_lease.status(db)}
    if action in {"batch_overview", "batch_targets", "batch_failure"}:
        from store import batch
        operation = {"batch_overview": batch.overview, "batch_targets": batch.targets, "batch_failure": batch.record_failure}
        return operation[action](db, **args)
    if action == "remove":
        return {"removed": library.remove(db, args["source_id"], expected_digest=args.get("expected_digest"))}
    if action == "library_lineage":
        from store.paper_lineage import library_lineage
        return library_lineage(db, **args)
    if action == "paper_lineage":
        from store.paper_lineage import lineage
        return lineage(db, **args)
    if action == "paper_relations":
        from store.paper_relations import relations
        return relations(db, **args)
    if action == "read":
        data = library.read_source(db, **args)
        if data is None:
            raise ValueError("Source not found")
        backing = library.source_path(db, args["source_id"])
        if backing and data.get("snapshot") != "published":
            data["path"] = backing["path_key"]
        return data
    if action == "status":
        return {"library_path": db, **library.status(db, **args)}
    handlers = {
        "compare": library.compare, "page": library.page,
        "discussion_notes": library.discussion_notes, "discussion_save": library.discussion_save,
        "progress": library.progress,
        "review": library.review, "add_alias": knowledge.add_alias, "remove_alias": knowledge.remove_alias,
        "list_aliases": knowledge.list_aliases, "vocabulary": knowledge.vocabulary,
        "save_disagreement": knowledge.save_disagreement,
        "read_disagreement": knowledge.read_disagreement, "list_disagreements": knowledge.list_disagreements,
    }
    if action not in handlers:
        raise ValueError("Unknown research wiki action")
    return handlers[action](db, **args)


def handle_request(raw):
    request_id = None
    try:
        request = json.loads(raw.decode("utf-8-sig"))
        request_id = request.get("id")
        response = {"ok": True, "result": dispatch(request)}
    except Exception as error:
        response = {"ok": False, "error": str(error)}
    if request_id is not None:
        response["id"] = request_id
    return response


class ProtocolInput:
    """The host sends at most one active RPC. Poll for cancellation at safe points."""
    def __init__(self, max_bytes):
        self.max_bytes = max_bytes
        self.fd = sys.stdin.fileno()
        self.buffer = bytearray()
        self.queued = deque()
        self.eof = False
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            self.handle = msvcrt.get_osfhandle(self.fd)
            self.available = wintypes.DWORD()
            self.peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
            self.peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                  ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            self.peek.restype = wintypes.BOOL

    def ready(self):
        if os.name == "nt":
            import ctypes
            return self.peek(self.handle, None, 0, None, ctypes.byref(self.available), None) and self.available.value
        import select
        return bool(select.select([self.fd], [], [], 0)[0])

    def frame(self, blocking):
        while True:
            end = self.buffer.find(10)
            if end > self.max_bytes or (end < 0 and len(self.buffer) > self.max_bytes):
                raise ValueError("Wiki request exceeds the input limit")
            if end >= 0:
                frame = bytes(self.buffer[:end])
                del self.buffer[:end + 1]
                return frame
            if self.eof or (not blocking and not self.ready()):
                return None
            chunk = os.read(self.fd, 65536)
            if not chunk:
                self.eof = True
                if self.buffer:
                    raise ValueError("Incomplete worker request")
                return None
            self.buffer.extend(chunk)

    def cancel_probe(self, request_id):
        stopped = False
        checked = 0.0
        def probe():
            nonlocal stopped, checked
            now = monotonic()
            if not stopped and now - checked > 0.025:
                checked = now
                while (frame := self.frame(False)) is not None:
                    message = json.loads(frame.decode("utf-8-sig"))
                    if "cancel" in message:
                        stopped |= message["cancel"] == request_id
                    elif len(self.queued) < 64:
                        self.queued.append(frame)
                    else:
                        raise ValueError("Too many waiting requests")
            return stopped
        return probe


def serve():
    max_bytes = 16 * 1024 * 1024
    stream = ProtocolInput(max_bytes)
    while True:
        frame = stream.queued.popleft() if stream.queued else stream.frame(True)
        if frame is None:
            return 0
        message = json.loads(frame.decode("utf-8-sig"))
        if "cancel" in message:
            continue
        cancellation.bind(stream.cancel_probe(message.get("id")))
        try:
            cancellation.check_cancelled()
            response = handle_request(frame)
        except InterruptedError as error:
            response = {"id": message.get("id"), "ok": False, "error": str(error)}
        finally:
            cancellation.bind(None)
        encoded = json.dumps(response, ensure_ascii=False).encode("utf-8")
        if len(encoded) > max_bytes:
            encoded = json.dumps({"id": message.get("id"), "ok": False, "error": "Wiki response exceeds the worker output limit. Try a smaller page."}).encode()
        sys.stdout.buffer.write(encoded + bytes([10]))
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    if sys.argv[1:] == ["--stdio"]:
        sys.exit(serve())
    response = handle_request(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode("utf-8"))
    sys.exit(0 if response["ok"] else 1)
