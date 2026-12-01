"""Offline exports of one pinned source or one currently valid experience card."""

import csv
import io
import json

from . import experience, library


def _text(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def _document(fmt, name, title, records):
    if fmt not in ("markdown", "csv"):
        raise ValueError("format must be markdown or csv")
    buffer = io.StringIO(newline="")
    if fmt == "csv":
        writer = csv.writer(buffer)
        writer.writerow(["字段", "内容"])
        for field, value in records:
            cell = _text(value)
            writer.writerow([field, "'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell])
    else:
        buffer.write("# " + title + "\n")
        for field, value in records:
            buffer.write("\n## " + field + "\n\n" + _text(value) + "\n")
    return {"format": fmt, "filename": name + (".csv" if fmt == "csv" else ".md"), "content": buffer.getvalue()}


def source_export(db, source_id, digest, format="markdown"):
    """Use the same historical revision and visibility checks as the reader."""
    digest = library._digest(digest)
    first = library.read_source(db, source_id, digest=digest, limit=120000)
    if not first:
        raise ValueError("Selected source is unavailable")
    parts = [first["content"]]
    part = first
    while part["next_offset"] is not None:
        part = library.read_source(db, source_id, digest=digest, offset=part["next_offset"], limit=120000)
        if not part:
            raise ValueError("Selected source revision is unavailable")
        parts.append(part["content"])
    records = [("资料类型", first["kind"]), ("来源", source_id), ("版本", first["digest"])]
    if first.get("discussion_origin"):
        records.append(("讨论依据", first["discussion_origin"]))
    records.append(("原文", "".join(parts)))
    return _document(format, "source-" + first["digest"][:16], first["title"], records)


def experience_export(db, uri, format="markdown"):
    card = experience.dispatch(db, "experience_resolve", {"uri": uri, "level": "L2"})
    records = [("卡片", uri), ("适用条件", card["trigger"]), ("步骤", "\n".join(card["steps"])),
               ("验收方法", card.get("verification_rule", "")), ("结果", card["result"]),
               ("适用边界", card.get("failure_boundary") or card.get("hard_constraint") or "未记录"),
               ("验收原文", card["source"]["quote"]), ("来源与位置", card["source"])]
    records.extend(("执行证据 " + str(i), ref) for i, ref in enumerate(card.get("trace", []), 1))
    return _document(format, "experience-" + card["exp_id"], card["title"], records)
