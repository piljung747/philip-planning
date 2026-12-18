"""테이블별 스키마 변경 이력 (스펙 0061).

데이터가 아니라 테이블 정의의 변경을 다룬다. 원천은 테이블명세서와 같은 `schema.sql` 이고, 과거 변경은
Git 에 커밋된 판본을 차례로 비교해 복원한다. 그래서 모든 변경 이벤트에 그 변경이 들어온 커밋이 근거로 붙는다.

- 비교 단위는 기준 브랜치의 첫 부모 경로(first-parent)다. 머지 커밋이면 그 머지가 들여온 커밋을 함께 적는다.
- 같은 단계에서 바뀐 DDL·Migration 파일(`docs/ddl/*.sql`, Flyway `db/migration/*.sql`)을 근거로 잇는다.
  이름 변경(RENAME)은 그 DDL 에 이름 변경 문장이 있을 때만 확정한다. 없으면 삭제+추가로 두고 후보만 적는다.
- DB 에 실제로 적용됐는지는 읽을 수 없다(적용 기록이 없다). 그래서 적용 여부는 항상 미검증이다.
- 커밋되지 않은 작업 트리의 차이는 이력에 넣지 않고 '미커밋 변경' 으로만 보인다. 커밋되면 그때 기록된다.
- 이벤트 ID 는 내용과 커밋으로 정해진다. 같은 판본을 몇 번 분석해도 이벤트가 늘지 않는다.
- 저장은 `history/schema/` 의 두 파일이다. 임시 파일에 쓴 뒤 바꿔 끼워, 중간에 실패해도 반쯤 쓴 파일이 남지 않는다.
  이벤트를 먼저 쓰고 상태를 나중에 쓴다. 그 사이에 실패하면 다음 실행이 같은 단계를 다시 비교하고, ID 로 중복을 거른다.
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from core import fsutil
from core.devdocs import schema_sql

STORE = Path("history") / "schema"
MIGRATION_GLOBS = ("docs/ddl/*.sql", "apps/*/src/main/resources/db/migration/*.sql", "src/main/resources/db/migration/*.sql")
STATE_VERSION = 2   # 이벤트 모양이 바뀌면 올린다 — 다음 실행이 처음부터 다시 비교해 같은 ID 의 이벤트를 새 모양으로 바꾼다

LABEL = {
    "TABLE_CREATED": "테이블 생성", "TABLE_DROPPED": "테이블 삭제", "TABLE_RENAMED": "테이블 이름 변경",
    "TABLE_COMMENT_CHANGED": "테이블 설명 변경",
    "COLUMN_ADDED": "컬럼 추가", "COLUMN_DROPPED": "컬럼 삭제", "COLUMN_RENAMED": "컬럼 이름 변경",
    "COLUMN_TYPE_CHANGED": "컬럼 타입 변경", "COLUMN_NULLABLE_CHANGED": "NULL 허용 변경",
    "COLUMN_DEFAULT_CHANGED": "기본값 변경", "COLUMN_COMMENT_CHANGED": "컬럼 설명 변경",
    "PRIMARY_KEY_CHANGED": "PK 변경", "FOREIGN_KEY_ADDED": "FK 추가", "FOREIGN_KEY_DROPPED": "FK 삭제",
    "UNIQUE_CONSTRAINT_CHANGED": "UNIQUE 제약 변경", "INDEX_ADDED": "인덱스 추가", "INDEX_DROPPED": "인덱스 삭제",
    "INDEX_CHANGED": "인덱스 변경", "BASELINE": "기준선 등록",
}
# 추가·수정·삭제 갈래 — 화면 필터의 값이다
ACTION = {"TABLE_CREATED": "add", "COLUMN_ADDED": "add", "FOREIGN_KEY_ADDED": "add", "INDEX_ADDED": "add",
          "TABLE_DROPPED": "drop", "COLUMN_DROPPED": "drop", "FOREIGN_KEY_DROPPED": "drop", "INDEX_DROPPED": "drop",
          "BASELINE": "baseline"}
COLUMN_ORDER = ("COLUMN_RENAMED", "COLUMN_TYPE_CHANGED", "COLUMN_NULLABLE_CHANGED", "COLUMN_DEFAULT_CHANGED", "COLUMN_COMMENT_CHANGED")
FIELD_LABEL = {"name": "이름", "type": "타입", "nullable": "NULL 허용", "default": "기본값", "onUpdate": "ON UPDATE",
               "autoIncrement": "자동 증가", "logical": "논리명", "description": "설명", "columns": "컬럼",
               "unique": "UNIQUE", "refTable": "참조 테이블", "refColumns": "참조 컬럼", "primaryKey": "PK"}


def action_of(e):
    return ACTION.get(e["type"], "modify")


# ── 스냅샷 ───────────────────────────────────────────────────────
def type_text(c):
    t = c["type"]
    if c.get("length") is not None:
        t += "(%d%s)" % (c["length"], ",%d" % c["scale"] if c.get("scale") is not None else "")
    return t + (" UNSIGNED" if c.get("unsigned") else "")


def compact(t, file):
    """비교에 쓰는 테이블 정의 — 근거 줄 번호처럼 위치만 바뀌는 값은 뺀다."""
    keys = {}
    for ix in t["indexes"]:
        keys[ix["name"]] = {"columns": ix["columns"], "unique": bool(ix["unique"])}
    for u in t["uniques"]:
        keys.setdefault(u["name"] or "uq(" + ",".join(u["columns"]) + ")", {"columns": u["columns"], "unique": True})
    single = {tuple(v["columns"]) for v in keys.values() if v["unique"]}
    for c in t["columns"]:
        if c.get("unique") and (c["name"],) not in single:   # 컬럼 정의 안의 UNIQUE
            keys["uq(%s)" % c["name"]] = {"columns": [c["name"]], "unique": True}
    return {"service": t["service"], "name": t["name"], "file": file, "logical": t.get("logical"), "description": t.get("description"),
            "columns": [{"name": c["name"], "type": type_text(c), "nullable": c["nullable"], "default": c.get("default"),
                         "onUpdate": c.get("onUpdate"), "autoIncrement": bool(c.get("autoIncrement")),
                         "logical": c.get("logical"), "description": c.get("description")} for c in t["columns"]],
            "primaryKey": list(t["primaryKey"]),
            "keys": keys,
            "foreignKeys": {(f["name"] or "fk(" + ",".join(f["columns"]) + ")"): {"columns": f["columns"], "refTable": f["refTable"],
                                                                                "refColumns": f["refColumns"]} for f in t["foreignKeys"]}}


def snapshot(tables):
    return {"%s/%s" % (t["service"], t["name"]): compact(t, (t.get("evidence") or {}).get("file")) for t in tables}


def _parse_file(text, rel):
    service = rel.split("/")[1] if rel.startswith("apps/") else "app"
    return {"%s/%s" % (service, t["name"]): compact(t, rel) for t in schema_sql.parse_schema(text, rel, service)}


# ── DDL 근거 ─────────────────────────────────────────────────────
def statements(text):
    """DDL 파일 → 문장 목록 (주석을 지우고 `;` 로 나눈다)."""
    code = schema_sql._blank_sql(text, True)
    return [re.sub(r"\s+", " ", s).strip() for s in code.split(";") if s.strip()]


RENAME_TABLE = (re.compile(r"\bRENAME\s+TABLE\s+`?(\w+)`?\s+TO\s+`?(\w+)`?", re.I),
                re.compile(r"\bALTER\s+TABLE\s+`?(\w+)`?\s+RENAME\s+(?:TO|AS)\s+`?(\w+)`?", re.I))
RENAME_COLUMN = (re.compile(r"\bALTER\s+TABLE\s+`?(\w+)`?.*?\bRENAME\s+COLUMN\s+`?(\w+)`?\s+TO\s+`?(\w+)`?", re.I),
                 re.compile(r"\bALTER\s+TABLE\s+`?(\w+)`?.*?\bCHANGE\s+(?:COLUMN\s+)?`?(\w+)`?\s+`?(\w+)`?\s", re.I))


def renames(stmts):
    """DDL 문장에 적힌 이름 변경 — ({(옛 테이블, 새 테이블)}, {(테이블, 옛 컬럼, 새 컬럼)})."""
    tbl, col = set(), set()
    for _, s in stmts:
        for rx in RENAME_TABLE:
            for m in rx.finditer(s):
                tbl.add((m.group(1).lower(), m.group(2).lower()))
        for rx in RENAME_COLUMN:
            for m in rx.finditer(s):
                if m.group(2).lower() != m.group(3).lower():
                    col.add((m.group(1).lower(), m.group(2).lower(), m.group(3).lower()))
    return tbl, col


def _mentions(s, *names):
    return all(re.search(r"(?<![\w])`?%s`?(?![\w])" % re.escape(n), s, re.I) for n in names if n)


def ddl_role(f):
    """적용 DDL 과 되돌리기·확인 DDL 을 가른다 — 파일 이름의 관례(-undo·-rollback·-check)로만."""
    stem = Path(f).stem.lower()
    if re.search(r"[-_](undo|rollback|revert|down)$", stem):
        return "undo"
    if re.search(r"[-_](check|verify)$", stem):
        return "check"
    return "apply"


def link_ddl(stmts, table, target=None):
    """이 변경을 담은 DDL — 테이블(과 대상 컬럼·인덱스) 이름이 모두 나오는 문장만, 파일마다 하나로 묶는다."""
    by = {}
    for f, s in stmts:
        if _mentions(s, table, target if target and not target.startswith(("uq(", "fk(")) else None):
            by.setdefault(f, []).append(s)
    out = [{"file": f, "migration": Path(f).stem, "role": ddl_role(f), "sql": ";\n".join(ss)[:800]} for f, ss in by.items()]
    return sorted(out, key=lambda d: (d["role"] != "apply", d["file"]))[:5]


# ── 비교 ─────────────────────────────────────────────────────────
def _changes(o, n, fields):
    return [{"field": k, "before": o.get(k), "after": n.get(k)} for k in fields if o.get(k) != n.get(k)]


def _shrinks(before, after):
    """타입이 좁아졌는가 — 길이가 줄거나 계열이 바뀌면 후보로 본다."""
    mb, ma = re.match(r"(\w+)(?:\((\d+))?", before or ""), re.match(r"(\w+)(?:\((\d+))?", after or "")
    if not mb or not ma:
        return False
    if mb.group(1) != ma.group(1):
        return True
    return bool(mb.group(2) and ma.group(2) and int(ma.group(2)) < int(mb.group(2)))


def _risk(types, changes):
    r = []
    if "TABLE_DROPPED" in types:
        r.append("테이블 삭제")
    if "COLUMN_DROPPED" in types:
        r.append("컬럼 삭제")
    for c in changes:
        if c["field"] == "type" and _shrinks(c["before"], c["after"]):
            r.append("타입 축소·변경")
        if c["field"] == "nullable" and c["before"] and not c["after"]:
            r.append("NOT NULL 추가")
    if {"PRIMARY_KEY_CHANGED", "FOREIGN_KEY_ADDED", "FOREIGN_KEY_DROPPED"} & set(types):
        r.append("PK·FK 변경")
    return r


def diff_table(old, new):
    """같은 테이블의 두 정의 → 이벤트 초안 목록 (테이블 단위 생성·삭제·이름 변경은 호출자가 정한다)."""
    ev = []
    ch = _changes(old, new, ("logical", "description"))
    if ch:
        ev.append({"types": ["TABLE_COMMENT_CHANGED"], "target": None, "targetKind": "table", "changes": ch})
    oc, nc = {c["name"]: c for c in old["columns"]}, {c["name"]: c for c in new["columns"]}
    for name in [c["name"] for c in new["columns"]]:
        if name in oc:
            ch = _changes(oc[name], nc[name], ("type", "nullable", "default", "onUpdate", "autoIncrement", "logical", "description"))
            if ch:
                kinds = {"type": "COLUMN_TYPE_CHANGED", "nullable": "COLUMN_NULLABLE_CHANGED", "default": "COLUMN_DEFAULT_CHANGED",
                         "onUpdate": "COLUMN_DEFAULT_CHANGED", "autoIncrement": "COLUMN_DEFAULT_CHANGED",
                         "logical": "COLUMN_COMMENT_CHANGED", "description": "COLUMN_COMMENT_CHANGED"}
                types = sorted({kinds[c["field"]] for c in ch}, key=COLUMN_ORDER.index)
                ev.append({"types": types, "target": name, "targetKind": "column", "changes": ch,
                           "before": oc[name], "after": nc[name]})
        else:
            ev.append({"types": ["COLUMN_ADDED"], "target": name, "targetKind": "column", "changes": [], "after": nc[name]})
    for name in [c["name"] for c in old["columns"]]:
        if name not in nc:
            ev.append({"types": ["COLUMN_DROPPED"], "target": name, "targetKind": "column", "changes": [], "before": oc[name]})
    if old["primaryKey"] != new["primaryKey"]:
        ev.append({"types": ["PRIMARY_KEY_CHANGED"], "target": None, "targetKind": "key",
                   "changes": [{"field": "primaryKey", "before": old["primaryKey"], "after": new["primaryKey"]}]})
    for name in sorted(set(old["keys"]) | set(new["keys"])):
        o, n = old["keys"].get(name), new["keys"].get(name)
        if o == n:
            continue
        uniq = (o or n)["unique"] or bool(n and n["unique"])
        if uniq:
            act = "추가" if not o else "삭제" if not n else "변경"
            ev.append({"types": ["UNIQUE_CONSTRAINT_CHANGED"], "target": name, "targetKind": "key", "keyAction": act,
                       "changes": _changes(o or {}, n or {}, ("columns", "unique")), "before": o, "after": n})
        else:
            t = "INDEX_ADDED" if not o else "INDEX_DROPPED" if not n else "INDEX_CHANGED"
            ev.append({"types": [t], "target": name, "targetKind": "index", "changes": _changes(o or {}, n or {}, ("columns", "unique")),
                       "before": o, "after": n})
    for name in sorted(set(old["foreignKeys"]) | set(new["foreignKeys"])):
        o, n = old["foreignKeys"].get(name), new["foreignKeys"].get(name)
        if o == n:
            continue
        if o:
            ev.append({"types": ["FOREIGN_KEY_DROPPED"], "target": name, "targetKind": "key", "changes": [], "before": o})
        if n:
            ev.append({"types": ["FOREIGN_KEY_ADDED"], "target": name, "targetKind": "key", "changes": [], "after": n})
    return ev


def _apply_column_renames(drafts, table, col_renames):
    """DDL 이 이름 변경을 말하는 컬럼 쌍은 삭제+추가를 이름 변경 하나로 합친다. 근거가 없으면 후보만 적는다."""
    added = {d["target"]: d for d in drafts if d["types"] == ["COLUMN_ADDED"]}
    dropped = {d["target"]: d for d in drafts if d["types"] == ["COLUMN_DROPPED"]}
    out = [d for d in drafts if d not in added.values() and d not in dropped.values()]
    used = set()
    for t, a, b in col_renames:
        if t == table and a in dropped and b in added:
            o, n = dropped[a]["before"], added[b]["after"]
            ch = [{"field": "name", "before": a, "after": b}] + _changes(o, n, ("type", "nullable", "default", "onUpdate",
                                                                             "autoIncrement", "logical", "description"))
            kinds = {"name": "COLUMN_RENAMED", "type": "COLUMN_TYPE_CHANGED", "nullable": "COLUMN_NULLABLE_CHANGED",
                     "default": "COLUMN_DEFAULT_CHANGED", "onUpdate": "COLUMN_DEFAULT_CHANGED", "autoIncrement": "COLUMN_DEFAULT_CHANGED",
                     "logical": "COLUMN_COMMENT_CHANGED", "description": "COLUMN_COMMENT_CHANGED"}
            out.append({"types": sorted({kinds[c["field"]] for c in ch}, key=COLUMN_ORDER.index), "target": b, "targetKind": "column",
                        "changes": ch, "before": o, "after": n, "renameFrom": a, "renameEvidence": "DDL"})
            used |= {a, b}
    rest_add = [d for k, d in added.items() if k not in used]
    rest_drop = [d for k, d in dropped.items() if k not in used]
    if len(rest_add) == 1 and len(rest_drop) == 1 and rest_add[0]["after"]["type"] == rest_drop[0]["before"]["type"]:
        rest_add[0]["renameCandidate"] = rest_drop[0]["target"]   # 근거 없는 후보 — 확정하지 않는다
    return out + rest_add + rest_drop


def _event_id(table_id, d, commit):
    raw = json.dumps([table_id, d["types"], d.get("target"), d.get("before"), d.get("after"), d.get("changes"), commit],
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _new_id(key, commit):
    return "T" + hashlib.sha1(("%s@%s" % (key, commit)).encode("utf-8")).hexdigest()[:10]


def step_events(old, new, ids, stmts, commit_info, source):
    """두 스냅샷(서비스/테이블 → 정의) 사이의 이벤트. ids(서비스/테이블 → 내부 ID)를 갱신한다."""
    tbl_renames, col_renames = renames(stmts)
    commit = (commit_info or {}).get("sha")
    events = []
    gone = [k for k in old if k not in new]
    born = [k for k in new if k not in old]
    renamed = {}
    for k in gone:
        svc, name = k.split("/", 1)
        for a, b in tbl_renames:
            nk = "%s/%s" % (svc, b)
            if a == name and nk in born and nk not in renamed.values():
                renamed[k] = nk
    for k in sorted(set(old) & set(new)) + sorted(renamed):
        nk = renamed.get(k, k)
        o, n = old[k], new[nk]
        if k != nk:
            ids[nk] = ids.pop(k, None) or _new_id(nk, commit)
        tid = ids.setdefault(nk, _new_id(nk, commit))
        drafts = []
        if k != nk:
            drafts.append({"types": ["TABLE_RENAMED"], "target": None, "targetKind": "table", "renameEvidence": "DDL",
                           "changes": [{"field": "name", "before": o["name"], "after": n["name"]}]})
        drafts += _apply_column_renames(diff_table(o, n), n["name"], col_renames)
        for d in drafts:
            events.append(_finish(d, tid, n, stmts, commit_info, source, old_name=o["name"]))
    for k in sorted(born):
        if k in renamed.values():
            continue
        n = new[k]
        tid = ids.setdefault(k, _new_id(k, commit))
        events.append(_finish({"types": ["TABLE_CREATED"], "target": None, "targetKind": "table", "changes": [],
                               "after": {"columns": len(n["columns"]), "primaryKey": n["primaryKey"]}}, tid, n, stmts, commit_info, source))
    for k in sorted(gone):
        if k in renamed:
            continue
        o = old[k]
        tid = ids.setdefault(k, _new_id(k, commit))
        events.append(_finish({"types": ["TABLE_DROPPED"], "target": None, "targetKind": "table", "changes": [],
                               "before": {"columns": len(o["columns"]), "primaryKey": o["primaryKey"]}}, tid, o, stmts, commit_info, source))
    return events


def _finish(d, tid, t, stmts, commit_info, source, old_name=None):
    ddl = link_ddl(stmts, t["name"], d.get("target") if d["targetKind"] != "table" else None)
    if not ddl and old_name and old_name != t["name"]:
        ddl = link_ddl(stmts, old_name, d.get("target") if d["targetKind"] != "table" else None)
    if d.get("renameFrom") and not ddl:
        ddl = link_ddl(stmts, t["name"], d["renameFrom"])
    e = dict(d)
    e.update({"tableId": tid, "table": t["name"], "service": t["service"], "file": t.get("file"), "type": d["types"][0],
              "commit": commit_info, "source": source, "ddl": ddl,
              "risk": _risk(d["types"], d.get("changes") or []),
              "verify": {"schema": "CONFIRMED" if source == "git" else "UNCOMMITTED" if source == "worktree" else "BASELINE",
                         "migration": "LINKED" if any(d["role"] == "apply" for d in ddl) else "UNDO_ONLY" if ddl else "NONE", "db": "NOT_VERIFIED",
                         "rename": "CONFIRMED" if d.get("renameEvidence") else ("CANDIDATE" if d.get("renameCandidate") else None)}})
    e["id"] = _event_id(tid, d, (commit_info or {}).get("sha") or source)
    return e


# ── Git ──────────────────────────────────────────────────────────
def _git(root, *args, timeout=120):
    r = subprocess.run(["git", "-C", str(root)] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return r.stdout if r.returncode == 0 else None


class _Blobs:
    """`git cat-file --batch` 하나로 판본 내용을 읽는다 — 커밋마다 프로세스를 띄우지 않는다."""

    def __init__(self, root):
        self.p = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read(self, rev, path):
        self.p.stdin.write(("%s:%s\n" % (rev, path)).encode("utf-8"))
        self.p.stdin.flush()
        head = self.p.stdout.readline().decode("utf-8", "replace").split()
        if len(head) < 3 or head[1] == "missing":
            return None
        data = self.p.stdout.read(int(head[2]))
        self.p.stdout.read(1)
        return data.decode("utf-8", "replace")

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except (OSError, subprocess.SubprocessError):
            self.p.kill()
        finally:
            self.p.stdout.close()


def _steps(root, since):
    """기준 브랜치 첫 부모 경로에서 schema.sql 이 바뀐 커밋 (오래된 것부터)."""
    rng = ["%s..HEAD" % since] if since else ["HEAD"]
    out = _git(root, "log", "--first-parent", "--reverse", "--format=%H%x09%P%x09%cI%x09%s", *rng, "--", schema_sql.SCHEMA_GLOB)
    steps = []
    for line in (out or "").splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        sha, parents, at, subject = parts
        ps = parents.split()
        steps.append({"sha": sha, "parent": ps[0] if ps else None, "merge": len(ps) > 1, "at": at, "subject": subject})
    return steps


def _changed(root, step, globs, diff_filter=None):
    args = ["diff", "--name-only"] + (["--diff-filter=" + diff_filter] if diff_filter else [])
    if step["parent"]:
        out = _git(root, *args, step["parent"], step["sha"], "--", *globs)
    else:
        out = _git(root, "show", "--name-only", "--format=", step["sha"], "--", *globs)
    return [x for x in (out or "").splitlines() if x.strip()]


def _introduced(root, step):
    """머지 커밋이 들여온 커밋 — 변경이 실제로 작성된 커밋을 근거로 함께 남긴다."""
    if not step["merge"]:
        return []
    out = _git(root, "log", "--no-merges", "--format=%h%x09%cI%x09%s", "%s..%s" % (step["parent"], step["sha"]), "--",
               schema_sql.SCHEMA_GLOB, *MIGRATION_GLOBS)
    rows = [ln.split("\t", 2) for ln in (out or "").splitlines() if ln.count("\t") >= 2]
    return [{"sha": a, "at": b, "subject": c[:120]} for a, b, c in rows[:6]]


def _ancestor(root, a):
    r = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", a, "HEAD"], capture_output=True)
    return r.returncode == 0


# ── 저장 ─────────────────────────────────────────────────────────
def _read(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _atomic(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        fsutil.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load(out):
    d = Path(out) / STORE
    return _read(d / "events.json", {"events": []}).get("events") or [], _read(d / "state.json", {}) or {}


def collect(be, out, tables, now):
    """이력을 갱신한 결과를 돌려준다(쓰지 않는다). 쓰는 것은 save 다 — 판정(check)은 쓰지 않는다."""
    be = Path(be)
    events, state = load(out)
    known = {e["id"] for e in events}
    ids = dict(state.get("ids") or {})
    snap = state.get("snapshot")
    since = state.get("lastCommit")
    is_git = _git(be, "rev-parse", "HEAD") is not None
    added = []
    note = None
    if is_git:
        if state and state.get("version") != STATE_VERSION:
            since, snap = None, None   # 모양이 바뀌었다 — 처음부터 다시 비교하고 같은 ID 는 새 모양으로 바꾼다
            known = set()
        if since and not _ancestor(be, since):
            note = "기준 커밋 %s 가 지금 HEAD 의 조상이 아니다 — 처음부터 다시 비교했다 (기존 이벤트는 지우지 않는다)" % since[:8]
            since, snap = None, None
        shallow = (_git(be, "rev-parse", "--is-shallow-repository") or "").strip() == "true"
        steps = _steps(be, since)
        blobs = _Blobs(be)
        try:
            files = {}
            cur = dict(snap or {})
            if not since:
                cur = {}
            for k, v in cur.items():
                files.setdefault(v["file"], {})[k] = v
            for i, st in enumerate(steps):
                changed = _changed(be, st, [schema_sql.SCHEMA_GLOB])
                ddl_files = _changed(be, st, list(MIGRATION_GLOBS), "AMR")
                stmts = [(f, s) for f in ddl_files for s in statements(blobs.read(st["sha"], f) or "")]
                new = dict(cur)
                for f in changed:
                    for k in list(files.get(f, {})):
                        new.pop(k, None)
                    text = blobs.read(st["sha"], f)
                    parsed = _parse_file(text, f) if text is not None else {}
                    files[f] = parsed
                    new.update(parsed)
                info = {"sha": st["sha"][:8], "at": st["at"], "subject": st["subject"][:160], "merge": st["merge"],
                        "introduced": _introduced(be, st)}
                first = not since and i == 0 and shallow
                src = "baseline" if first else "git"
                for e in step_events(cur, new, ids, stmts, info, src):
                    if first:
                        e.update({"type": "BASELINE", "types": ["BASELINE"]})
                    if e["id"] not in known:
                        known.add(e["id"])
                        added.append(e)
                cur = new
        finally:
            blobs.close()
        head = (_git(be, "rev-parse", "HEAD") or "").strip()
        committed = cur
    else:
        head = None
        committed = snap
        if snap is None:   # git 이 아니면 지금 구조를 기준선으로 등록한다 — 과거 이력은 지어내지 않는다
            committed = snapshot(tables)
            for e in step_events({}, committed, ids, [], {"sha": None, "at": now, "subject": "기준선 등록"}, "baseline"):
                e.update({"type": "BASELINE", "types": ["BASELINE"]})
                added.append(e)
        else:
            cur = snapshot(tables)
            for e in step_events(snap, cur, ids, [], {"sha": None, "at": now, "subject": "스냅샷 비교"}, "snapshot"):
                if e["id"] not in known:
                    added.append(e)
            committed = cur
    # 커밋되지 않은 차이 — 이력에 넣지 않고 보이기만 한다
    pending = []
    if is_git:
        work = snapshot(tables)
        pending = step_events(committed, work, dict(ids), [], {"sha": None, "at": now, "subject": "미커밋 변경"}, "worktree")
    fresh = {e["id"] for e in added}
    all_events = [e for e in events if e["id"] not in fresh] + added   # 다시 만든 이벤트는 새 모양으로, 재현되지 않은 이벤트는 그대로 둔다
    reach = None
    if is_git:
        # 도달 여부는 조상 여부다 — 첫 부모 줄만 보면 PR 머지로 들어온 브랜치 커밋이 빠진다 (#412). 수집의 첫 부모 걷기와는 별개다
        reach = {s[:8] for s in (_git(be, "rev-list", "HEAD") or "").split()}
        for e in all_events:
            if e["source"] == "git":
                e["reachable"] = (e.get("commit") or {}).get("sha") in reach
    new_state = {"version": STATE_VERSION, "lastCommit": head, "ids": ids, "snapshot": committed, "collectedAt": now,
                 "git": is_git, "migrationGlobs": list(MIGRATION_GLOBS)}
    return {"events": all_events, "added": added, "pending": pending, "state": new_state, "note": note,
            "changed": bool(added) or state.get("lastCommit") != head or not state}


def save(out, res):
    """이벤트를 먼저, 상태를 나중에 쓴다. 상태가 낡은 채로 남아도 다음 실행이 같은 단계를 다시 비교하고 ID 로 거른다."""
    d = Path(out) / STORE
    if res["added"] or not (d / "events.json").is_file():
        _atomic(d / "events.json", {"version": STATE_VERSION, "events": sorted(res["events"], key=_order)})
    _atomic(d / "state.json", res["state"])


def _order(e):
    return ((e.get("commit") or {}).get("at") or "", e["tableId"], e["type"], e.get("target") or "")


# ── 화면용 ───────────────────────────────────────────────────────
def view(res, tables, be=None):
    """테이블명세서에 싣는 모양 — 테이블별로 나누고 최신순으로 둔다. 삭제된 테이블의 이력도 남긴다."""
    by = {}
    for e in sorted(res["events"], key=_order, reverse=True):
        by.setdefault(e["tableId"], []).append(e)
    ids = res["state"]["ids"]
    live = {"%s/%s" % (t["service"], t["name"]) for t in tables}
    dropped = []
    for key, tid in sorted(ids.items()):
        if key not in live and by.get(tid) and by[tid][0]["type"] == "TABLE_DROPPED":
            dropped.append({"key": key, "tableId": tid, "service": key.split("/")[0], "name": key.split("/", 1)[1]})
    pend = {}
    for e in res["pending"]:
        pend.setdefault("%s/%s" % (e["service"], e["table"]), []).append(e)
    baseline_only = not any(e["source"] in ("git", "snapshot") for e in res["events"])
    return {"colRefs": col_refs(tables, be) if be else {}, "byTable": by, "ids": ids, "dropped": dropped, "pending": pend, "note": res.get("note"),
            "lastCommit": res["state"].get("lastCommit"), "collectedAt": res["state"].get("collectedAt"),
            "git": res["state"].get("git"), "baselineOnly": baseline_only, "total": len(res["events"])}


def col_refs(tables, be):
    """컬럼 → 그 컬럼 이름이 나오는 Mapper 파일. 영향 후보를 코드에서 확인한 연결로만 보이려는 것이다."""
    out, cache = {}, {}
    for t in tables:
        files = sorted({(m.get("evidence") or {}).get("file") for m in t.get("mappers") or []} - {None})
        cols = {}
        for f in files:
            if f not in cache:
                try:
                    cache[f] = (Path(be) / f).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    cache[f] = ""
            for c in t["columns"]:
                if re.search(r"(?<![\w])%s(?![\w])" % re.escape(c["name"]), cache[f]):
                    cols.setdefault(c["name"], []).append(f)
        if cols:
            out["%s/%s" % (t["service"], t["name"])] = cols
    return out


def summary(e):
    """기본 화면 한 줄 — 무엇이 어떻게 바뀌었나."""
    t = e["type"]
    tgt = e.get("target")
    if t in ("TABLE_CREATED",):
        return "테이블 정의 추가 (컬럼 %s개)" % ((e.get("after") or {}).get("columns") or 0)
    if t == "TABLE_DROPPED":
        return "테이블 정의 삭제"
    if t == "BASELINE":
        return "현재 구조를 기준선으로 등록 (이전 변경 이력은 확인되지 않음)"
    if t == "COLUMN_ADDED":
        a = e.get("after") or {}
        return "%s 컬럼 추가 — %s%s" % (tgt, a.get("type"), "" if a.get("nullable", True) else " NOT NULL")
    if t == "COLUMN_DROPPED":
        return "%s 컬럼 삭제" % tgt
    if t in ("INDEX_ADDED", "INDEX_DROPPED", "INDEX_CHANGED"):
        x = e.get("after") or e.get("before") or {}
        return "%s %s (%s)" % (tgt, LABEL[t].replace("인덱스 ", ""), ", ".join(x.get("columns") or []))
    if t in ("FOREIGN_KEY_ADDED", "FOREIGN_KEY_DROPPED"):
        x = e.get("after") or e.get("before") or {}
        return "%s → %s(%s)" % (", ".join(x.get("columns") or []), x.get("refTable"), ", ".join(x.get("refColumns") or []))
    if t == "UNIQUE_CONSTRAINT_CHANGED":
        x = e.get("after") or e.get("before") or {}
        return "%s %s (%s)" % (tgt, e.get("keyAction") or "변경", ", ".join(x.get("columns") or []))
    parts = []
    for c in e.get("changes") or []:
        parts.append("%s %s → %s" % (FIELD_LABEL.get(c["field"], c["field"]), _v(c["before"]), _v(c["after"])))
    head = (tgt + " ") if tgt else ""
    return head + " · ".join(parts)


def _v(x):
    if x is None or x == "":
        return "없음"
    if isinstance(x, bool):
        return "Y" if x else "N"
    if isinstance(x, list):
        return ", ".join(map(str, x)) or "없음"
    s = str(x)
    return s if len(s) <= 40 else s[:38] + "…"
