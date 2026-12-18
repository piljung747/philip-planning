"""schema.sql 분석 — 테이블·컬럼·키·인덱스·논리 참조 (스펙 0043).

논리명은 `COMMENT` 다 (ADR 0072). 설명은 `COMMENT '논리명 (설명)'` 의 괄호 안이다. COMMENT 가 없으면
지어내지 않고 상태를 UNKNOWN 으로 둔다. 다른 서비스 식별자는 FK 가 아니라 `/* [CROSS] 서비스 */`
표식으로 적는 규약이라, 그 표식은 물리 FK 와 구분해 논리 참조(kind=logical)로 기록한다.
"""

import re
from pathlib import Path

from core.devdocs.model import CONFIRMED, INFERRED, UNKNOWN, ev, line_of, match_close, scrub, split_top

SCHEMA_GLOB = "apps/*/src/main/resources/db/schema.sql"
CROSS = re.compile(r"\[CROSS\]\s*([a-z][\w-]*)")
COL = re.compile(r"^`?(\w+)`?\s+([A-Za-z]+)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?(.*)$", re.S)
KEYWORDS = {"PRIMARY", "CONSTRAINT", "UNIQUE", "KEY", "INDEX", "FOREIGN", "CHECK", "FULLTEXT"}


def _blank_sql(text, keep_strings=False):
    """`--`·`/* */` 주석(그리고 keep_strings 가 아니면 문자열 안쪽)을 공백으로 — 오프셋 보존."""
    out = list(text)
    i, n = 0, len(text)

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]
        if text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif c == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and j + 1 < n and text[j + 1] == "'":
                    j += 2
                    continue
                if text[j] == "'":
                    break
                j += 1
            if not keep_strings:
                blank(i + 1, j)
            i = j + 1
        else:
            i += 1
    return "".join(out)


def split_logical(comment):
    """`논리명 (설명)` → (논리명, 설명). 괄호로 끝나지 않으면 설명은 빈 값."""
    comment = (comment or "").strip()
    m = re.match(r"^(.*?\S)\s*\((.*)\)$", comment, re.S)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return comment, ""


def _cols(text):
    return [c.strip().strip("`") for c in text.split(",") if c.strip()]


def _sql_str(s):
    return s.replace("''", "'")


def _comments_before(raw, start):
    """CREATE TABLE 바로 위 연속된 `--` 줄 (가까운 줄부터 위로). 첫 줄은 논리명 머리라 따로 돌려준다."""
    lines = raw[:start].split("\n")
    if lines and not lines[-1].strip():
        lines = lines[:-1]
    block = []
    for l in reversed(lines):
        s = l.strip()
        if s.startswith("--"):
            block.append(s[2:].strip())
        else:
            break
    block.reverse()
    return block


def parse_schema(text, rel, service):
    """schema.sql 하나 → 테이블 목록. 근거 줄은 원문 줄 번호다."""
    code = _blank_sql(text)            # 구조 판정용 (주석·문자열 안쪽 공백)
    with_str = _blank_sql(text, True)  # 값 읽기용 (주석만 공백)
    tables = {}
    for m in re.finditer(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(\w+)`?\s*\(", code, re.I):
        name = m.group(1).lower()
        open_at = m.end() - 1
        close_at = match_close(code, open_at)
        if close_at < 0:
            continue
        tail = re.match(r"[^;]*;", code[close_at:])
        tail_end = close_at + (tail.end() if tail else 1)
        tcomment = re.search(r"COMMENT\s*=?\s*'((?:[^']|'')*)'", with_str[close_at:tail_end], re.I)
        head = _comments_before(text, m.start())
        logical, desc = split_logical(_sql_str(tcomment.group(1)) if tcomment else "")
        t = {"name": name, "service": service, "logical": logical, "description": desc,
             "logicalStatus": CONFIRMED if logical else UNKNOWN,
             "purpose": [h for h in head if h and not h.startswith("[CROSS]")][1:] if head else [],
             "columns": [], "primaryKey": [], "uniques": [], "indexes": [], "foreignKeys": [],
             "logicalRefs": [], "mappers": [], "entities": [],
             "evidence": ev(rel, line_of(text, m.start()), name), "status": CONFIRMED}
        body_start = open_at + 1
        items, pos = [], body_start
        for part in split_top(code[body_start:close_at]):
            idx = code.find(part, pos)
            items.append((idx, idx + len(part)))
            pos = idx + len(part)
        pending_cross = None
        prev_end = body_start
        for a, b in items:
            # 앞 항목의 같은 줄 꼬리를 뺀, 이 항목 위의 독립 주석 줄만 본다
            between = text[prev_end:a]
            own_lines = between.split("\n", 1)[1] if "\n" in between else ""
            cm = CROSS.search(own_lines)
            if cm:
                pending_cross = cm.group(1)
            prev_end = b
            item = with_str[a:b].strip()
            raw_item = text[a:b]
            # 같은 줄 끝의 /* [CROSS] … */ 는 쉼표 뒤에 있다 — 다음 항목 앞 공백에서 줄바꿈 전까지 본다
            nl = text.find("\n", b)
            same_line = text[b:nl if nl >= 0 else len(text)]
            first = item.split()[0].upper() if item.split() else ""
            ln = line_of(text, a + (len(raw_item) - len(raw_item.lstrip())))
            if first in KEYWORDS:
                _constraint(t, item, rel, ln)
                continue
            cmatch = COL.match(item)
            if not cmatch:
                continue
            cname, ctype, clen, cscale, rest = cmatch.groups()
            comment = re.search(r"\bCOMMENT\s+'((?:[^']|'')*)'", rest, re.I)
            clog, cdesc = split_logical(_sql_str(comment.group(1)) if comment else "")
            default = re.search(r"\bDEFAULT\s+('(?:[^']|'')*'|\S+(?:\(\d*\))?)", rest, re.I)
            onupd = re.search(r"\bON\s+UPDATE\s+(\S+)", rest, re.I)
            col = {"name": cname.lower(), "logical": clog, "description": cdesc,
                   "logicalStatus": CONFIRMED if clog else UNKNOWN,
                   "type": ctype.upper(), "length": int(clen) if clen else None,
                   "scale": int(cscale) if cscale else None,
                   "unsigned": bool(re.search(r"\bUNSIGNED\b", rest, re.I)),
                   "nullable": not re.search(r"\bNOT\s+NULL\b", rest, re.I),
                   "default": scrub(default.group(1)) if default else None,
                   "onUpdate": onupd.group(1) if onupd else None,
                   "autoIncrement": bool(re.search(r"\bAUTO_INCREMENT\b", rest, re.I)),
                   "pk": bool(re.search(r"\bPRIMARY\s+KEY\b", rest, re.I)),
                   "unique": bool(re.search(r"\bUNIQUE\b", rest, re.I)),
                   "fk": None, "evidence": ev(rel, ln, "%s.%s" % (name, cname.lower()))}
            inline = CROSS.search(raw_item + same_line)
            svc = inline.group(1) if inline else pending_cross
            if svc:
                t["logicalRefs"].append({"column": col["name"], "service": svc, "table": None,
                                         "kind": "logical", "status": INFERRED, "evidence": col["evidence"]})
            pending_cross = None
            t["columns"].append(col)
        for c in t["columns"]:
            if c["pk"] and c["name"] not in t["primaryKey"]:
                t["primaryKey"].append(c["name"])
        tables[name] = t
    _indexes(code, text, rel, tables)
    _alter_fks(code, text, rel, tables)
    for t in tables.values():
        pk = set(t["primaryKey"])
        uniq_single = {u["columns"][0] for u in t["uniques"] if len(u["columns"]) == 1}
        for c in t["columns"]:
            c["pk"] = c["name"] in pk
            c["unique"] = c["unique"] or c["name"] in uniq_single
            fk = next((f for f in t["foreignKeys"] if c["name"] in f["columns"]), None)
            if fk:
                c["fk"] = {"table": fk["refTable"], "column": fk["refColumns"][fk["columns"].index(c["name"])]
                           if len(fk["refColumns"]) == len(fk["columns"]) else None}
    return list(tables.values())


def _constraint(t, item, rel, ln):
    up = item.upper()
    name = re.match(r"CONSTRAINT\s+`?(\w+)`?", item, re.I)
    cname = name.group(1) if name else None
    pk = re.search(r"PRIMARY\s+KEY\s*\(([^)]*)\)", item, re.I)
    if pk:
        t["primaryKey"] = _cols(pk.group(1))
        return
    fk = re.search(r"FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+`?(\w+)`?\s*\(([^)]*)\)", item, re.I)
    if fk:
        t["foreignKeys"].append({"name": cname, "columns": _cols(fk.group(1)), "refTable": fk.group(2).lower(),
                                 "refColumns": _cols(fk.group(3)), "kind": "physical",
                                 "onDelete": (re.search(r"ON\s+DELETE\s+(CASCADE|SET\s+NULL|RESTRICT|NO\s+ACTION)",
                                                        item, re.I) or [None, None])[1],
                                 "evidence": ev(rel, ln, cname or "")})
        return
    uq = re.search(r"UNIQUE\s*(?:KEY|INDEX)?\s*`?(\w+)?`?\s*\(([^)]*)\)", item, re.I)
    if uq and "UNIQUE" in up:
        t["uniques"].append({"name": cname or uq.group(1), "columns": _cols(uq.group(2)), "evidence": ev(rel, ln)})
        return
    ix = re.search(r"(?:FULLTEXT\s+)?(?:KEY|INDEX)\s+`?(\w+)`?\s*\(([^)]*)\)", item, re.I)
    if ix:
        t["indexes"].append({"name": ix.group(1), "columns": _cols(ix.group(2)), "unique": False,
                             "evidence": ev(rel, ln)})


def _indexes(code, text, rel, tables):
    for m in re.finditer(r"\bCREATE\s+(UNIQUE\s+)?INDEX\s+`?(\w+)`?\s+ON\s+`?(\w+)`?\s*\(([^)]*)\)", code, re.I):
        t = tables.get(m.group(3).lower())
        if not t:
            continue
        # 바로 위 `--` 주석은 인덱스를 둔 이유다 — ERD 상세 패널이 싣는다 (스펙 0079)
        note = " ".join(x for x in _comments_before(text, m.start()) if x)
        entry = {"name": m.group(2), "columns": _cols(m.group(4)), "unique": bool(m.group(1)), "note": note or None,
                 "evidence": ev(rel, line_of(text, m.start()))}
        t["indexes"].append(entry)
        if entry["unique"]:
            t["uniques"].append({"name": entry["name"], "columns": entry["columns"], "evidence": entry["evidence"]})


def _alter_fks(code, text, rel, tables):
    pat = (r"\bALTER\s+TABLE\s+`?(\w+)`?\s+ADD\s+(?:CONSTRAINT\s+`?(\w+)`?\s+)?FOREIGN\s+KEY\s*\(([^)]*)\)"
           r"\s*REFERENCES\s+`?(\w+)`?\s*\(([^)]*)\)")
    for m in re.finditer(pat, code, re.I):
        t = tables.get(m.group(1).lower())
        if t:
            t["foreignKeys"].append({"name": m.group(2), "columns": _cols(m.group(3)), "refTable": m.group(4).lower(),
                                     "refColumns": _cols(m.group(5)), "kind": "physical", "onDelete": None,
                                     "evidence": ev(rel, line_of(text, m.start()), m.group(2) or "")})


def resolve_logical_refs(tables):
    """[CROSS] 논리 참조의 대상 테이블을 컬럼 이름으로 추정한다 — `register_member_id` → member 서비스의 `member`.

    추정이라 상태는 INFERRED 로 둔다. 대상 서비스에 맞는 테이블이 없으면 table 은 None 이다.
    """
    by_service = {}
    for t in tables:
        by_service.setdefault(t["service"], {})[t["name"]] = t
    for t in tables:
        for ref in t["logicalRefs"]:
            cands = by_service.get(ref["service"], {})
            stem = re.sub(r"_id$", "", ref["column"])
            parts = stem.split("_")
            for k in range(len(parts)):
                cand = "_".join(parts[k:])
                if cand in cands:
                    pk = cands[cand]["primaryKey"]
                    ref["table"] = cand
                    ref["refColumn"] = pk[0] if len(pk) == 1 else None
                    break


def analyze(root):
    """apps/*/src/main/resources/db/schema.sql 전부 → 테이블 목록 (서비스명 순)."""
    root = Path(root)
    out = []
    for p in sorted(root.glob(SCHEMA_GLOB)):
        rel = p.relative_to(root).as_posix()
        service = rel.split("/")[1]
        out.extend(parse_schema(p.read_text(encoding="utf-8"), rel, service))
    resolve_logical_refs(out)
    return out
