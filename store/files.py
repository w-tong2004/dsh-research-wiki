"""Identify physical documents and register their paths in the source transaction."""

from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import os
from pathlib import Path


@dataclass(frozen=True)
class FileState:
    identity: str
    stamp: str
    reliable: bool


@lru_cache(maxsize=1)
def _windows_file_info_api():
    import ctypes
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_ = [("created", ctypes.c_int64), ("accessed", ctypes.c_int64),
                    ("written", ctypes.c_int64), ("changed", ctypes.c_int64),
                    ("attributes", wintypes.DWORD)]

    class IdInfo(ctypes.Structure):
        _fields_ = [("volume", ctypes.c_uint64), ("id", ctypes.c_ubyte * 16)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_info = kernel.GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    return kernel, get_info, BasicInfo, IdInfo


def _windows_metadata(stream):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel, get_info, BasicInfo, IdInfo = _windows_file_info_api()
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    basic, file_id = BasicInfo(), IdInfo()
    if not (get_info(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic))
            and get_info(handle, 18, ctypes.byref(file_id), ctypes.sizeof(file_id))):
        return None
    filesystem = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeInformationByHandleW(handle, None, 0, None, None, None,
                                                filesystem, len(filesystem)):
        return None
    if filesystem.value.upper() not in {"NTFS", "REFS"} or not basic.changed or not any(file_id.id):
        return None
    return f"win:{file_id.volume}:{bytes(file_id.id).hex()}", basic.changed, basic.written


def file_state(stream):
    stat = os.fstat(stream.fileno())
    if os.name == "nt":
        with suppress(AttributeError, OSError):
            metadata = _windows_metadata(stream)
            if metadata:
                identity, changed, written = metadata
                return FileState(identity, f"{identity}/{changed}/{written}/{stat.st_size}", True)
    elif stat.st_ino and stat.st_ctime_ns:
        identity = f"posix:{stat.st_dev}:{stat.st_ino}"
        return FileState(identity, f"{identity}/{stat.st_ctime_ns}/{stat.st_mtime_ns}/{stat.st_size}", True)
    return FileState("", f"weak:{stat.st_size}:{stat.st_mtime_ns}", False)


def ensure_schema(conn):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(tracked_files)")}
    for field in ("raw_digest", "physical_id"):
        if field not in columns:
            conn.execute(f"ALTER TABLE tracked_files ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS tracked_raw ON tracked_files(raw_digest)")
    conn.execute("CREATE INDEX IF NOT EXISTS tracked_id ON tracked_files(physical_id)")
    conn.execute("""CREATE TABLE IF NOT EXISTS file_copies (
        path_key TEXT PRIMARY KEY, source_id TEXT NOT NULL, raw_digest TEXT NOT NULL,
        physical_id TEXT NOT NULL, stamp TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS copies_sid ON file_copies(source_id)")


def _known(conn, key):
    if not conn:
        return None
    modern = conn.execute("SELECT 1 FROM sqlite_master WHERE name='file_copies'").fetchone()
    if not modern:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='tracked_files'").fetchone():
            return None
        legacy = conn.execute("SELECT * FROM tracked_files WHERE path_key=?", (key,)).fetchone()
        return {**dict(legacy), "copy": False, "raw_digest": "", "canonical_raw": "", "physical_id": ""} if legacy else None
    row = conn.execute("SELECT *, 0 AS copy, raw_digest AS canonical_raw FROM tracked_files WHERE path_key=?",
                       (key,)).fetchone()
    if not row:
        row = conn.execute("""SELECT a.*, 1 AS copy, f.raw_digest AS canonical_raw, f.excluded
            FROM file_copies a JOIN tracked_files f USING(source_id) WHERE a.path_key=?""", (key,)).fetchone()
    return dict(row) if row else None


def lookup(db, key):
    from . import library
    with library._connection(db) as conn:
        return _known(conn, key)


def result(meta, change, warnings=None):
    item = {key: meta[key] for key in ("source_id", "kind", "title", "digest", "status",
                                      "published_digest", "pending_update") if key in meta}
    item.update(change=change, needs_extraction=change != "excluded" and meta.get("status") == "pending")
    if warnings:
        item["warnings"] = warnings
    return item


def cached(db, registration, state, explicit_id, kind, title, from_sync):
    from . import library
    if not registration or explicit_id not in (None, registration["source_id"]):
        return None
    if registration["excluded"]:
        return result(registration, "excluded") if from_sync else None
    if not state.reliable or registration["stamp"] != state.stamp or not registration["raw_digest"]:
        return None
    if registration["copy"] and registration["raw_digest"] != registration["canonical_raw"]:
        return None
    with library._connection(db) as conn:
        if _known(conn, registration["path_key"]) != registration:
            return None
        meta = library._metadata(conn, registration["source_id"])
        if not meta or (kind and kind != meta["kind"]) or (title and title != meta["title"]):
            return None
        return result(meta, "duplicate" if registration["copy"] else "unchanged")


def _make_copy(conn, key, sid, raw, state):
    conn.execute("""INSERT INTO file_copies(path_key,source_id,raw_digest,physical_id,stamp) VALUES(?,?,?,?,?)
        ON CONFLICT(path_key) DO UPDATE SET source_id=excluded.source_id,raw_digest=excluded.raw_digest,
        physical_id=excluded.physical_id,stamp=excluded.stamp""", (key, sid, raw, state.identity, state.stamp))


def _legacy_identity(identity):
    if not identity:
        return ""
    system, volume, identifier = identity.split(":", 2)
    if system == "win":
        identifier = int.from_bytes(bytes.fromhex(identifier), "little")
    return f"{volume}:{identifier}:"


def _same_document_format(left, right):
    extensions = (Path(left).suffix.lower(), Path(right).suffix.lower())
    return extensions[0] == extensions[1] or all(ext in {".md", ".markdown"} for ext in extensions)


def register(db, path, state, raw, explicit_id, kind, title, from_sync, initial, document=None):
    """Return None when parsing is necessary. Decide and publish under one source write lock."""
    from . import library
    key = os.path.normcase(str(path))
    extension = path.suffix.lower()
    with library._connection(db, write=True, create=True) as conn:
        known = _known(conn, key)
        if known and known["excluded"] and from_sync:
            return result(known, "excluded")
        if known and known["stamp"] != state.stamp and (initial is None or known["stamp"] != initial["stamp"]):
            raise ValueError("File registration changed during import. Retry.")

        # Registered aliases must never publish a change over another physical original.
        # The user can split a diverged copy by importing it with an unused explicit ID.
        if known and known["copy"]:
            if explicit_id and explicit_id != known["source_id"]:
                if library._metadata(conn, explicit_id) or library._file_registration(conn, "source_id", explicit_id):
                    raise ValueError("Choose a new source_id to separate this copy.")
                if document is None:
                    return None
                conn.execute("DELETE FROM file_copies WHERE path_key=?", (key,))
                known = None
            elif known["canonical_raw"] != raw:
                canonical_path = conn.execute("SELECT path_key FROM tracked_files WHERE source_id=?",
                                              (known["source_id"],)).fetchone()[0]
                if explicit_id != known["source_id"] or os.path.exists(canonical_path):
                    raise ValueError(f"Copy now differs from source {known['source_id']!r}. "
                                     "Import it with a new source_id to split; if the original path is gone, "
                                     "its existing source_id explicitly accepts the new revision.")

        direct = known is not None and not known["copy"]
        owner = None
        if direct:
            if explicit_id and explicit_id != known["source_id"]:
                raise ValueError(f"Path belongs to source {known['source_id']!r}; choose a separate path for a new source.")
            if (known["physical_id"] and state.identity and known["physical_id"] != state.identity
                    and known["raw_digest"] != raw and explicit_id != known["source_id"] and not known["excluded"]):
                raise ValueError(f"A different file replaced this path. Import it explicitly with source_id "
                                 f"{known['source_id']!r} to accept it as a revision.")
            if known["raw_digest"] != raw and not explicit_id:
                collision = conn.execute("SELECT source_id FROM tracked_files WHERE raw_digest=? AND source_id<>? "
                                         "AND excluded=0 LIMIT 1", (raw, known["source_id"])).fetchone()
                if collision:
                    raise ValueError(f"These bytes now match registered source {collision[0]!r}; "
                                     "choose which source to retain before counting them independently.")
            owner = known
        elif known:
            owner = dict(conn.execute("SELECT * FROM tracked_files WHERE source_id=?", (known["source_id"],)).fetchone())
        else:
            matches = [dict(row) for row in conn.execute(
                "SELECT * FROM tracked_files WHERE raw_digest=? ORDER BY excluded, source_id", (raw,))
                if (_same_document_format(row["path_key"], key) or (state.identity == row["physical_id"]
                    and state.identity and extension != ".pdf" and Path(row["path_key"]).suffix.lower() != ".pdf"))]
            if kind:
                matches = [row for row in matches if not (meta := library._metadata(conn, row["source_id"]))
                           or meta["kind"] == kind]
            if explicit_id:
                matches = [row for row in matches if row["source_id"] == explicit_id]
            if len(matches) > 1:
                raise ValueError("Identical bytes match multiple registered sources; import with the intended source_id.")
            owner = matches[0] if matches else None
            if not owner and state.identity:
                old = conn.execute("SELECT * FROM tracked_files WHERE physical_id=? AND path_key<>?",
                                   (state.identity, key)).fetchall()
                missing = [dict(row) for row in old if not os.path.exists(row["path_key"])]
                if missing:
                    if explicit_id is None:
                        raise ValueError(f"A moved file also changed or its file ID was reused. Confirm source_id "
                                         f"{missing[0]['source_id']!r} for a revision or choose a new ID.")
                    owner = next((row for row in missing if row["source_id"] == explicit_id), None)
            if not owner and document is not None:
                # A pre-upgrade row has extracted text and the former dev/inode stamp, but
                # no original byte hash. Only matching file identity plus matching content
                # can silently relocate it. Other textual matches require disambiguation.
                text_hash = hashlib.sha256(document[0].encode("utf-8")).hexdigest()
                legacy = [dict(row) for row in conn.execute(
                    "SELECT * FROM tracked_files WHERE raw_digest='' AND digest=? AND path_key<>?",
                    (text_hash, key)) if _same_document_format(row["path_key"], key)]
                prefix = _legacy_identity(state.identity)
                for row in legacy:
                    if ((not explicit_id or explicit_id == row["source_id"]) and prefix
                            and row["stamp"].startswith(prefix) and not os.path.exists(row["path_key"])):
                        owner = row
                        break
                if legacy and not owner and not explicit_id:
                    raise ValueError("An older registration has identical extracted text but no original byte "
                                     "fingerprint. Sync its original path and retry, or choose a new source_id.")

        if owner and owner["excluded"] and from_sync:
            if owner["path_key"] != key:
                _make_copy(conn, key, owner["source_id"], raw, state)
            return result(owner, "excluded")
        moving = bool(owner and owner["path_key"] != key and not os.path.exists(owner["path_key"]))
        if owner and owner["path_key"] != key and not moving and not owner["excluded"]:
            previous = library._metadata(conn, owner["source_id"])
            if (kind and kind != previous["kind"]) or (title and title != previous["title"]):
                raise ValueError("A matching copy has different source metadata. Provide a new source_id "
                                 "to register it independently, or edit the canonical source.")
            _make_copy(conn, key, owner["source_id"], raw, state)
            return result(previous, "duplicate")
        if owner and owner["path_key"] != key and owner["excluded"]:
            # Manual re-import restores an excluded source from a verified alias.
            moving = True
        if moving:
            _make_copy(conn, owner["path_key"], owner["source_id"], owner["raw_digest"],
                       FileState(owner["physical_id"], owner["stamp"], True))
            conn.execute("DELETE FROM file_copies WHERE path_key=?", (key,))
            conn.execute("UPDATE tracked_files SET path_key=? WHERE source_id=?", (key, owner["source_id"]))

        sid = owner["source_id"] if owner else explicit_id or "file-" + hashlib.sha256(key.encode("utf-8")).hexdigest()
        previous = library._metadata(conn, sid)
        if previous and owner is None:
            # Legacy registrations have empty hashes but retain path ownership.
            existing_file = library._file_registration(conn, "source_id", sid)
            if not existing_file or existing_file["path_key"] != key:
                raise ValueError("Chosen source_id is already in use.")
        final_kind = kind or (previous and previous["kind"]) or ("paper" if extension == ".pdf" else "note")
        final_title = title or (previous and previous["title"]) or path.stem
        if (owner and not owner["excluded"] and previous and owner["raw_digest"] == raw
                and previous["kind"] == final_kind and previous["title"] == final_title):
            conn.execute("UPDATE tracked_files SET stamp=?,physical_id=? WHERE source_id=?", (state.stamp, state.identity, sid))
            return result(previous, "moved" if moving else "unchanged")
        if document is None:
            # A rename (with changed bytes) must commit with the content that justifies it.
            conn.rollback()
            return None
        content, warnings, ranges = document
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        meta = library.put(db, sid, final_kind, final_title, content, digest,
                           file_info={"path_key": key, "stamp": state.stamp, "allow_restore": not from_sync},
                           page_ranges=ranges, connection=conn)
        conn.execute("UPDATE tracked_files SET raw_digest=?,physical_id=? WHERE source_id=?",
                     (raw, state.identity, sid))
        change = "added" if not previous else "updated" if meta["changed"] else "moved" if moving else "unchanged"
        return result(meta, change, warnings)
