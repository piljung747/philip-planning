"""ERD — 관계 목록·근거·캔버스 데이터 (스펙 0079 · ADR 0081 추기 27).

관계의 대상은 물리 FK → 수동 보정(overrides) → 이름 규칙 → `[CROSS]` 표식 순서로 찾는다. FK 제약이 없는 관계는
mapper XML 의 JOIN 쌍이나 사람이 적은 근거(erd-guides.json 의 relations)가 있어야 확인됨이고, 없으면 추정이다.
화면은 DB 제약 여부를 가르지 않지만(요청자 2026-11-18) 데이터에는 종류(fk·logical·cross)를 남긴다. 대상 찾기와
판정에 쓰기 때문이다.
"""

import re

GUIDES = "erd/erd-guides.json"
FK, LOGICAL, CROSS = "fk", "logical", "cross"
# JOIN 별칭으로 읽지 않는 SQL 낱말
_KW = set("on where and or left right inner outer cross join select from as set values group order by limit having union "
          "exists in not null is case when then else end straight_join natural using".split())
_FROM = re.compile(r"\b(?:FROM|JOIN|,)\s+`?([A-Za-z_]\w*)`?(?:\s+(?:AS\s+)?([A-Za-z_]\w*))?", re.I)
_EQ = re.compile(r"\b([A-Za-z_]\w*)\.`?([A-Za-z_]\w*)`?\s*=\s*([A-Za-z_]\w*)\.`?([A-Za-z_]\w*)`?")


# ── 병합 DDL (erd/schema.sql) ─────────────────────────────────────
def col_type(c):
    t = c["type"]
    if c.get("length") is not None:
        t += "(%s%s)" % (c["length"], ",%s" % c["scale"] if c.get("scale") is not None else "")
    return t


def _q(s):
    return "'" + (s or "").replace("'", "''") + "'"


def table_ddl(t, fks):
    cols = []
    for c in t["columns"]:
        part = "%s %s%s" % (c["name"], col_type(c), " NOT NULL" if not c["nullable"] else "")
        if c.get("default") not in (None, "") and not str(c["default"]).upper().startswith("CURRENT_TIMESTAMP"):
            part += " DEFAULT %s" % c["default"]
        if c.get("description") or c.get("logical"):
            part += " COMMENT %s" % _q(("%s (%s)" % (c["logical"], c["description"])) if c.get("description") else c["logical"])
        cols.append(part)
    if t["primaryKey"]:
        cols.append("PRIMARY KEY (%s)" % ",".join(t["primaryKey"]))
    for f in fks:
        cols.append("FOREIGN KEY (%s) REFERENCES %s (%s)" % (",".join(f["columns"]), f["refTable"], ",".join(f["refColumns"])))
    return "CREATE TABLE %s (%s) COMMENT=%s;" % (t["name"], ",".join(cols), _q(t["logical"]))


# ── mapper XML JOIN 쌍 ───────────────────────────────────────────
def join_pairs(mapper_sql):
    """{frozenset({(테이블, 컬럼), (테이블, 컬럼)}): [mapper 파일]} — 별칭을 테이블로 풀어 `a.col = b.col` 을 모은다."""
    out = {}
    for v in (mapper_sql or {}).values():
        body = re.sub(r"<[^>]+>", " ", v.get("body") or "")
        alias = {}
        for a in _FROM.finditer(body):
            t, al = a.group(1).lower(), (a.group(2) or "").lower()
            if t in _KW:
                continue
            if al and al not in _KW:
                alias[al] = t
            alias.setdefault(t, t)
        f = (v.get("evidence") or {}).get("file") or ""
        for e in _EQ.finditer(body):
            a1, c1, a2, c2 = (x.lower() for x in e.groups())
            t1, t2 = alias.get(a1), alias.get(a2)
            if t1 and t2 and t1 != t2:
                files = out.setdefault(frozenset({(t1, c1), (t2, c2)}), [])
                if f and f not in files:
                    files.append(f)
    return out


# ── 관계 ─────────────────────────────────────────────────────────
def _evidence_of(g):
    if isinstance(g, str):
        return g.strip() or None
    if isinstance(g, dict):
        return (g.get("evidence") or "").strip() or None
    return None


def _card(t, cols):
    sets = [sorted(t["primaryKey"])] + [sorted(u["columns"]) for u in t["uniques"]]
    return "1:1" if sorted(cols) in sets else "N:1"


def analyze(all_tables, guides=None, joins=None, scope=None):
    """테이블 전부(서비스 범위로 거르기 전) → ERD 데이터. scope 는 실을 테이블 이름 집합(없으면 전부)이다.

    범위 밖이거나 저장소에 없는 대상은 ghosts 로 둔다. 판정 재료는 issues 다.
    """
    g = guides or {}
    overrides = g.get("overrides") or {}
    rel_guides = g.get("relations") or {}
    ext_owners = g.get("owners") or {}
    joins = joins or {}
    by_name = {t["name"]: t for t in all_tables}
    scope = set(by_name) if scope is None else set(scope)
    owner = {}
    for t in all_tables:
        if len(t["primaryKey"]) == 1 and t["primaryKey"][0] == "%s_id" % t["name"]:
            owner[t["primaryKey"][0]] = t["name"]
    owner_keys = sorted(owner, key=len, reverse=True)
    ext_keys = sorted(ext_owners, key=len, reverse=True)
    relations, ghosts, issues = [], {}, []

    def ghost(name, service, pk=None, unknown=False):
        if name not in ghosts:
            ghosts[name] = {"name": name, "service": service, "unknown": unknown,
                            "pk": [] if unknown else (pk or ["%s_id" % name])}
        return ghosts[name]

    def suffix_match(keys, col):
        return next((k for k in keys if col == k or col.endswith("_" + k)), None)

    for t in all_tables:
        if t["name"] not in scope:
            continue
        markers = {r["column"]: r for r in t.get("logicalRefs") or []}
        covered = set()
        for f in t["foreignKeys"]:
            covered.update(f["columns"])
            relations.append({"from": t["name"], "cols": list(f["columns"]), "to": f["refTable"], "toCols": list(f["refColumns"]),
                              "kind": FK, "name": f.get("name") or "", "basis": "fk", "marker": None})
        for c in t["columns"]:
            cn = c["name"]
            if cn in covered:
                continue
            key = "%s.%s" % (t["name"], cn)
            target = to_col = svc = None
            basis = None
            if key in overrides:
                v = overrides[key]
                if v is None:
                    continue
                if isinstance(v, str):
                    target = v
                else:
                    target, svc, to_col = v.get("table"), v.get("service"), v.get("column")
                basis = "override"
            if basis is None:
                pk = suffix_match(owner_keys, cn)
                if pk:
                    target, basis = owner[pk], "name"
            if basis is None:
                pk = suffix_match(ext_keys, cn)
                if pk:
                    o = ext_owners[pk] or {}
                    target, svc, to_col, basis = o.get("table"), o.get("service"), pk, "name"
            if basis is None and cn in markers:
                m = markers[cn]
                target, svc, basis = m.get("table") or ("?" + m["service"]), m["service"], "marker"
                to_col = m.get("refColumn")
            if not target:
                continue
            if target == t["name"] and cn in t["primaryKey"]:
                continue   # 자기 PK — 관계가 아니다
            tgt = by_name.get(target)
            if tgt is not None:
                svc = tgt["service"]
                to_col = to_col or (tgt["primaryKey"][0] if len(tgt["primaryKey"]) == 1 else None)
            relations.append({"from": t["name"], "cols": [cn], "to": target, "toCols": [to_col or "?"],
                              "kind": CROSS if svc != t["service"] else LOGICAL, "name": "", "basis": basis,
                              "marker": markers[cn]["service"] if cn in markers else None, "_svc": svc})
    for r in relations:
        src = by_name[r["from"]]
        tgt = by_name.get(r["to"])
        svc = tgt["service"] if tgt is not None else r.get("_svc")
        if r["to"] not in scope:
            ghost(r["to"], svc or "?", tgt["primaryKey"] if tgt is not None else (r["toCols"] if r["toCols"] != ["?"] else None),
                  unknown=r["to"].startswith("?"))
        r["toService"] = svc
        r["crossService"] = svc != src["service"]
        r["card"] = _card(src, r["cols"])
        r.pop("_svc", None)
        if r["kind"] == FK:
            r["evidence"], r["evidenceSource"], r["verified"] = None, None, True
            continue
        key = "%s.%s" % (r["from"], r["cols"][0])
        ev = _evidence_of(rel_guides.get(key))
        if ev:
            r["evidence"], r["evidenceSource"] = ev, "guide"
        else:
            files = joins.get(frozenset({(r["from"], r["cols"][0]), (r["to"], r["toCols"][0])}))
            r["evidence"] = ("mapper XML JOIN: %s" % ", ".join(sorted(p.rsplit("/", 1)[-1] for p in files)[:3])) if files else None
            r["evidenceSource"] = "join" if files else None
        r["verified"] = bool(r["evidence"])
        if r["marker"] and svc and not r["to"].startswith("?") and r["marker"] != svc:
            issues.append({"kind": "marker-mismatch", "target": key,
                           "detail": "[CROSS] %s 표시인데 대상은 %s 의 %s 다" % (r["marker"], svc, r["to"])})
        if not r["verified"]:
            issues.append({"kind": "unverified", "target": key, "detail": "%s → %s" % (key, r["to"])})
    nonfk = [r for r in relations if r["kind"] != FK]
    if nonfk and not (g.get("relationNotice") or "").strip():
        issues.append({"kind": "notice-missing", "target": GUIDES, "detail": "FK 제약 없는 관계 %d건" % len(nonfk)})
    cols = {"%s.%s" % (t["name"], c["name"]) for t in all_tables for c in t["columns"]}
    nonfk_keys = {"%s.%s" % (r["from"], r["cols"][0]) for r in nonfk}
    for k in sorted(set(overrides) - cols):
        issues.append({"kind": "stale-guide", "target": "overrides." + k, "detail": "그런 컬럼이 없다"})
    for k in sorted(rel_guides):
        if k.startswith("_"):
            continue
        if k not in cols:
            issues.append({"kind": "stale-guide", "target": "relations." + k, "detail": "그런 컬럼이 없다"})
        elif k not in nonfk_keys:
            issues.append({"kind": "stale-guide", "target": "relations." + k, "detail": "FK 제약 없는 관계가 아니다"})
    for k in sorted(set(g.get("layout") or {}) - set(by_name)):
        issues.append({"kind": "stale-guide", "target": "layout." + k, "detail": "그런 테이블이 없다"})
    linked = {frozenset({(r["from"], r["cols"][0]), (r["to"], r["toCols"][0])}) for r in relations if len(r["cols"]) == 1}
    pk1 = {t["name"]: t["primaryKey"][0] for t in all_tables if len(t["primaryKey"]) == 1}
    join_only = []
    for pair, files in joins.items():
        if pair in linked or len(pair) != 2:
            continue
        (t1, c1), (t2, c2) = sorted(pair)
        if t1 not in by_name or t2 not in by_name or (t1 not in scope and t2 not in scope):
            continue
        if pk1.get(t1) != c1 and pk1.get(t2) != c2:
            continue   # 키가 아닌 컬럼끼리의 JOIN(코드 값 등)은 관계 후보가 아니다
        join_only.append({"pair": "%s.%s = %s.%s" % (t1, c1, t2, c2), "files": sorted(files)[:3]})
    join_only.sort(key=lambda x: x["pair"])
    relations.sort(key=lambda r: (r["from"], r["cols"], r["to"]))
    return {"present": bool(scope), "relations": relations,
            "ghosts": sorted(ghosts.values(), key=lambda x: (x["service"], x["name"])),
            "notice": (g.get("relationNotice") or "").strip() or None,
            "layout": {k: v for k, v in (g.get("layout") or {}).items() if k in by_name},
            "issues": issues, "joinOnly": join_only,
            "counts": {"fk": len(relations) - len(nonfk), "nonFk": len(nonfk),
                       "verified": sum(1 for r in nonfk if r["verified"]),
                       "cross": sum(1 for r in relations if r["crossService"])}}


def rel_key(r):
    return "%s.%s" % (r["from"], ",".join(r["cols"]))


def signature(md):
    """안내 화면에 싣는 항목 서명 — 테이블의 컬럼과 관계의 대상. 근거 문장은 서명에 없다."""
    e = md.get("erd") or {}
    out = {t["name"]: [c["name"] for c in t["columns"]] for t in md["tables"]}
    for r in e.get("relations") or []:
        out[rel_key(r)] = "%s.%s" % (r["to"], ",".join(r["toCols"]))
    return out


def relations_of(md, table):
    """테이블명세서용 — (나가는 관계, 들어오는 관계)."""
    rs = (md.get("erd") or {}).get("relations") or []
    return [r for r in rs if r["from"] == table], [r for r in rs if r["to"] == table and r["from"] != table]


def proposals(e):
    """분석자 후보 — 관계 안내 질문에 쓸 수치, 근거 없는 관계, 관계로 잡히지 않은 JOIN 쌍."""
    return {"counts": e["counts"],
            "unverified": [{"key": rel_key(r), "to": "%s.%s" % (r["to"], ",".join(r["toCols"])), "basis": r["basis"],
                            "evidence": ""} for r in e["relations"] if r["kind"] != FK and not r["verified"]],
            "joinOnly": e["joinOnly"]}
