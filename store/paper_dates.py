"""Bibliographic dates for the full-library timeline. All lookups are local and read-only."""

from calendar import monthrange
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import urlsplit

from .cancellation import check_cancelled


_ARXIV_ID = re.compile(r"(\d{2})(\d{2})\.(\d{4,5})(?:v[1-9]\d*)?", re.I)
_ZOTERO_ID = re.compile(r"zotero-user-([A-Z0-9]{8})")
_BIB_YEAR = re.compile(r"(?:^|[.,;]\s+|\(\s*)((?:19|20)\d{2})[a-z]?(?=\s*(?:[.,;)]|$))")
_LABELED_ARXIV_PDF = re.compile(
    r"^[ \t]*PDF[ \t]*:[ \t]*https?://(?:www\.)?arxiv\.org/pdf/([\dv.]+?)(?:\.pdf)?/?[ \t]*\r?$", re.I | re.M
)


def _zotero_date(value):
    # Zotero stores a sortable SQL date followed by its display form. Zeros are
    # placeholders for an unknown month/day, not January or the first day.
    if not isinstance(value, str):
        return None
    match = re.match(r"^\s*((?:1\d{3}|20\d{2}))(?:-(\d{2})(?:-(\d{2}))?)?(?=\s|$)", value)
    if not match:
        return None
    year, month, day = (int(piece or 0) for piece in match.groups())
    if month > 12 or (day and (not month or day > monthrange(year, month)[1])):
        return None
    if len(set(re.findall(r"(?<!\d)(?:1\d{3}|20\d{2})(?!\d)", value))) > 1:
        return None
    return year, month or None


def _title_key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _arxiv_id(value):
    match = _ARXIV_ID.fullmatch(value)
    if not match:
        return None
    short_year, month = int(match[1]), int(match[2])
    if not 1 <= month <= 12 or (short_year, month) < (7, 4):
        return None
    return match[1] + match[2] + "." + match[3], 2000 + short_year, month


def _record_date(value, url, doi, basis, extra=None):
    date = _zotero_date(value)
    try:
        parsed = urlsplit(url or "")
        host = parsed.netloc.lower() if parsed.scheme.lower() in ("https", "http") else ""
        path = parsed.path.rstrip("/")
    except ValueError:
        host, path = "", ""
    doi = (doi or "").strip().lower()
    dois = {re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)}
    if host in ("doi.org", "dx.doi.org"):
        dois.add(path.lstrip("/").lower())
    # Only a recognized article URL or registered publisher DOI can establish
    # an event year. Cataloguing dates can postdate the conference.
    venue = None
    if host in ("proceedings.neurips.cc", "proceedings.iclr.cc"):
        venue = re.fullmatch(r"/paper_files/paper/(20\d\d)/(?:hash|file)/[\da-f]{32}[-\w]*\.(?:html|pdf)", path, re.I)
    elif host == "aclanthology.org":
        venue = re.fullmatch(r"/(20\d\d)\.[a-z][\w-]*\.\d+(?:\.pdf)?", path, re.I)
    years = {int(venue[1])} if venue else set()
    arxiv_ids = set()
    if host in ("arxiv.org", "www.arxiv.org"):
        id_path = re.fullmatch(r"/(?:abs|html)/([\dv.]+)|/pdf/([\dv.]+?)(?:\.pdf)?", path, re.I)
        if id_path and (identifier := _arxiv_id(id_path[1] or id_path[2])):
            arxiv_ids.add(identifier)
    for record in dois:
        acl = re.fullmatch(r"10\.18653/(?:v1/)?(20\d\d)\.[a-z][\w-]*\.\d+", record)
        icra = re.fullmatch(r"10\.1109/icra\d*\.(20\d\d)\.(\d+)", record)
        if acl:
            years.add(int(acl[1]))
        elif icra and host == "ieeexplore.ieee.org" and path in ("/document/" + icra[2], "/abstract/document/" + icra[2]):
            years.add(int(icra[1]))
        elif record.startswith("10.48550/arxiv."):
            if identifier := _arxiv_id(record.removeprefix("10.48550/arxiv.")):
                arxiv_ids.add(identifier)
    # Imported records may identify the source PDF separately from the final
    # proceedings URL. Accept only the item's explicitly labeled canonical PDF.
    for pdf_id in _LABELED_ARXIV_PDF.findall(extra or ""):
        if identifier := _arxiv_id(pdf_id):
            arxiv_ids.add(identifier)
    if len(arxiv_ids) == 1:
        (_, year, month), = arxiv_ids
        return year, month, "arxiv_id"
    if len(years) == 1:
        year, = years
        if not date or year != date[0]:
            return year, None, "proceedings"
    return (*date, basis) if date else None


def _backup_stamp(path):
    # Zotero's completed .bak is a standalone snapshot. Bypass SQLite's WAL
    # sidecar creation only for that file, when no journal contains changes.
    for suffix in ("-wal", "-journal"):
        journal = Path(str(path) + suffix)
        if journal.exists() and journal.stat().st_size:
            return None
    info = path.stat()
    return info.st_ino, info.st_size, info.st_mtime_ns


def _zotero_dates(papers):
    configured = os.environ.get("DSH_RESEARCH_WIKI_ZOTERO_DB")
    db = Path(configured).expanduser() if configured else Path.home() / "Zotero" / "zotero.sqlite"
    if not db.is_absolute():
        return {}
    keys = list(papers)
    for path, basis in ((db, "zotero"), (db.with_suffix(db.suffix + ".bak"), "zotero_backup")):
        try:
            uri = path.as_uri() + "?mode=ro"
            if basis == "zotero_backup":
                stamp = _backup_stamp(path)
                if stamp is None:
                    continue
                uri += "&immutable=1"
            else:
                with path.open("rb") as file:
                    wal_mode = file.read(20)[18:20] == b"\x02\x02"
                if wal_mode and not all(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm")):
                    continue
            with closing(sqlite3.connect(uri, uri=True, timeout=0)) as conn:
                conn.execute("BEGIN")
                result = {}
                for offset in range(0, len(keys), 400):
                    check_cancelled()
                    batch = keys[offset:offset + 400]
                    marks = ",".join("?" for _ in batch)
                    rows = conn.execute(f"""
                        SELECT i.key, MAX(CASE WHEN f.fieldName='title' THEN v.value END),
                               MAX(CASE WHEN f.fieldName='date' THEN v.value END),
                               MAX(CASE WHEN f.fieldName='url' THEN v.value END),
                               MAX(CASE WHEN f.fieldName='DOI' THEN v.value END),
                               MAX(CASE WHEN f.fieldName='extra' THEN v.value END)
                        FROM items i JOIN libraries l USING(libraryID) JOIN itemData d USING(itemID)
                        JOIN fields f USING(fieldID) JOIN itemDataValues v USING(valueID)
                        WHERE l.type='user' AND i.key IN ({marks}) AND f.fieldName IN ('title','date','url','DOI','extra')
                          AND NOT EXISTS(SELECT 1 FROM deletedItems x WHERE x.itemID=i.itemID)
                        GROUP BY i.itemID
                    """, batch)
                    for key, title, value, url, doi, extra in rows:
                        if isinstance(title, str) and title and _title_key(title) == _title_key(papers[key]["title"]):
                            if date := _record_date(value, url, doi, basis, extra):
                                result[key] = date
                # A readable live catalog is authoritative, even for a missing or deleted item.
                if basis == "zotero" or _backup_stamp(path) == stamp:
                    return result
        except (sqlite3.Error, OSError):
            check_cancelled()
            continue
    return {}


def apply_timeline_dates(papers):
    zotero = {}
    for sid, paper in papers.items():
        if paper["year_basis"] == "paper":
            continue
        if sid.lower().startswith("arxiv-"):
            if identifier := _arxiv_id(sid[6:]):
                _, year, month = identifier
                paper.update(year=year, month=month, year_basis="arxiv_id")
        elif match := _ZOTERO_ID.fullmatch(sid):
            zotero[match[1]] = paper
    if zotero:
        for key, (year, month, basis) in _zotero_dates(zotero).items():
            zotero[key].update(year=year, month=month, year_basis=basis)


def bibliography_years(quote, title):
    # Exclude the work's title, identifiers and access dates before looking for
    # the common "Author (year)" or "Title. year." bibliographic date positions.
    entry = re.split(r"(?i)\b(?:accessed|retrieved|https?://|doi:)", quote, maxsplit=1)[0]
    title_years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", title))
    return {int(year) for year in _BIB_YEAR.findall(entry) if year not in title_years}
