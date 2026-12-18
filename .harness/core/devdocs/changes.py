"""산출물 변경 이력 — 직전 메타데이터와 이번 메타데이터를 항목 단위로 비교한다.

종류별 다이제스트(ADR 0081 결정 9)는 무엇이 바뀌었는지만 알려 준다. 개요의 변경 이력은 어떤 테이블·컬럼·API·흐름이
더해지고 빠지고 바뀌었는지를 보여야 하므로 여기서 항목 키로 맞춰 본다. 근거 위치(evidence)는 비교에서 뺀다 — 코드
위쪽에 줄 하나만 더해도 아래 항목의 줄 번호가 모두 밀려 바뀌지 않은 항목이 바뀐 것으로 보인다. 호출 흐름(chain)의
줄 번호(line·defLine·sqlEvidence)도 같은 이유로 뺀다.
"""

import json

from core.devdocs.model import digest

# 비교에서 빼는 값 — 줄 번호처럼 내용과 무관하게 흔들리는 것과, 실행 환경에 따라 달라지는 구문 검증 결과
_SKIP = {"evidence", "sqlEvidence", "line", "defLine", "syntax", "render"}

API_AREAS = {"title": "명칭", "path": "경로", "method": "메서드", "params": "요청", "response": "응답", "auth": "권한",
             "errors": "에러", "chain": "호출 흐름", "tables": "테이블", "external": "외부 호출", "feign": "서비스 간 호출",
             "screens": "화면", "e2eExample": "요청 예시", "transactional": "트랜잭션", "status": "확인 상태"}
TABLE_AREAS = {"logical": "논리명", "primaryKey": "PK", "foreignKeys": "FK", "indexes": "인덱스", "uniques": "유니크",
               "logicalRefs": "논리 참조", "apis": "사용 API", "mappers": "매퍼", "description": "설명"}


ERROR_AREAS = {"code": "코드", "httpStatus": "HTTP 상태", "message": "메시지", "sites": "발생 위치", "apis": "관련 API",
               "verification": "검증 상태", "checks": "검증 항목", "causes": "발생 원인", "security": "보안 검토", "title": "에러명", "description": "설명", "issues": "점검", "mismatch": "실제 응답"}
TERM_AREAS = {"definition": "정의", "synonyms": "유사어", "identifiers": "식별자", "forbidden": "사용 금지", "domain": "도메인",
              "tables": "사용 테이블", "columns": "사용 컬럼", "apis": "사용 API", "status": "상태"}


BATCH_AREAS = {"title": "이름", "description": "설명", "steps": "스텝", "params": "파라미터", "deps": "의존성", "schedules": "스케줄"}
EXTERNAL_AREAS = {"title": "이름", "description": "설명", "ports": "포트", "clients": "연산·경로·인증", "apps": "환경별 모드", "settings": "설정 키"}


def _clean(v):
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if k not in _SKIP}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    return v


def _areas(old, new, names):
    out = []
    for k in sorted(set(old) | set(new)):
        if k in _SKIP or k == "columns":
            continue
        if _clean(old.get(k)) != _clean(new.get(k)):
            out.append(names.get(k, k))
    return sorted(set(out))


ALL_AREAS = {}


def _short(v):
    s = json.dumps(_clean(v), ensure_ascii=False, sort_keys=True) if not isinstance(v, str) else v
    return s if len(s) <= 160 else s[:159] + "…"


def _before_after(o, n):
    """바뀐 칸의 변경 전후 값 — 개요에서 펼쳐 본다. 긴 값은 잘라 둔다 (스펙 0057)."""
    out = []
    for k in sorted(set(o) | set(n)):
        if k in _SKIP or k in ("chain", "examples", "raw"):
            continue
        if _clean(o.get(k)) != _clean(n.get(k)):
            out.append({"field": ALL_AREAS.get(k, k), "before": _short(o.get(k)), "after": _short(n.get(k))})
    return out[:6]


def _items(old_list, new_list, key, label, detail, fields=None):
    # fields 가 있으면 그 칸만 비교한다 — 원본에서 오는 칸만 보고 생성기가 덧붙인 파생 칸은 뺀다 (스펙 0057)
    pick = (lambda x: {k: x.get(k) for k in fields}) if fields else (lambda x: x)
    old = {key(x): pick(x) for x in old_list}
    new = {key(x): pick(x) for x in new_list}
    res = {"added": [label(new[k]) for k in sorted(new) if k not in old],
           "removed": [label(old[k]) for k in sorted(old) if k not in new],
           "changed": [],
           # 표시 이름 → 항목 키 — 개요가 산출물 페이지의 그 항목으로 잇는다
           "keys": {label(x): k for k, x in list(new.items()) + list(old.items())
                    if k not in old or k not in new or digest(_clean(old[k])) != digest(_clean(new[k]))}}
    for k in sorted(set(old) & set(new)):
        if digest(_clean(old[k])) != digest(_clean(new[k])):
            res["changed"].append({"item": label(new[k]), "detail": detail(old[k], new[k]), "diff": _before_after(old[k], new[k])})
    return res


def _table_detail(o, n):
    oc = {c["name"]: c for c in o.get("columns") or []}
    nc = {c["name"]: c for c in n.get("columns") or []}
    parts = []
    add = [c for c in nc if c not in oc]
    rem = [c for c in oc if c not in nc]
    chg = [c for c in nc if c in oc and _clean(oc[c]) != _clean(nc[c])]
    if add:
        parts.append("컬럼 추가 " + ", ".join(add))
    if rem:
        parts.append("컬럼 삭제 " + ", ".join(rem))
    if chg:
        parts.append("컬럼 변경 " + ", ".join(chg))
    areas = _areas(o, n, TABLE_AREAS)
    if areas:
        parts.append("그 밖에 " + ", ".join(areas))
    return " · ".join(parts)


def _api_detail(o, n):
    return ", ".join(_areas(o, n, API_AREAS))


def _seq_detail(o, n):
    if _clean(o.get("steps")) != _clean(n.get("steps")):
        return "단계 %d → %d" % (len(o.get("steps") or []), len(n.get("steps") or []))
    return ", ".join(_areas(o, n, {"name": "이름", "refs": "참조", "description": "설명", "errors": "에러"}))


def _batch_detail(o, n):
    """Job 변경 부위 — 스케줄은 바뀐 환경을 함께 적는다 (스펙 0073 A7)."""
    parts = [BATCH_AREAS[k] for k in ("title", "description", "steps", "params", "deps") if _clean(o.get(k)) != _clean(n.get(k))]
    os_, ns = o.get("schedules") or {}, n.get("schedules") or {}
    envs = [e for e in sorted(set(os_) | set(ns)) if os_.get(e) != ns.get(e)]
    if envs:
        parts.append("스케줄(%s)" % ", ".join(envs))
    return ", ".join(parts)


def _mon_items(md):
    mo = (md or {}).get("monitoring") or {}
    if not mo.get("present"):
        return []
    from core.devdocs import monitoring
    return [{"key": k, "sig": v} for k, v in sorted(monitoring.signature(mo).items())]


def _rel_items(md):
    r = (md or {}).get("release") or {}
    if not r.get("present"):
        return []
    from core.devdocs import release
    return [{"key": k, "sig": v} for k, v in sorted(release.signature(r).items())]


def _arch_items(md):
    ar = (md or {}).get("architecture") or {}
    if not ar.get("present"):
        return []
    from core.devdocs import architecture
    return [{"key": k, "sig": v} for k, v in sorted(architecture.signature(ar).items())]


def _erd_items(md):
    e = (md or {}).get("erd") or {}
    if not e.get("relations"):
        return []
    from core.devdocs import erd
    return [{"key": erd.rel_key(r), "sig": "%s.%s" % (r["to"], ",".join(r["toCols"]))} for r in e["relations"]]


def _cfg_items(md):
    cf = (md or {}).get("config") or {}
    if not cf.get("present"):
        return []
    from core.devdocs import envconfig
    return [{"key": k, "sig": v} for k, v in sorted(envconfig.signature(cf).items())]


def _ops_items(md):
    op = (md or {}).get("operations") or {}
    if not ((op.get("ddl") or {}).get("rows")):
        return []
    from core.devdocs import operations
    return [{"key": k, "sig": v} for k, v in sorted(operations.signature(op).items())]


def _external_detail(o, n):
    """벤더 변경 부위 — 환경별 모드는 바뀐 서비스를 함께 적는다 (스펙 0075 A9)."""
    parts = [EXTERNAL_AREAS[k] for k in ("title", "description", "ports", "clients", "settings") if _clean(o.get(k)) != _clean(n.get(k))]
    oa, na = o.get("apps") or {}, n.get("apps") or {}
    apps = [a for a in sorted(set(oa) | set(na)) if _clean(oa.get(a)) != _clean(na.get(a))]
    if apps:
        parts.append("환경별 모드(%s)" % ", ".join(apps))
    return ", ".join(parts)


def diff(prev, md):
    """직전 메타데이터(prev, 없으면 None)와 이번 메타데이터의 항목 변경. 최초 생성이면 개수만 남긴다."""
    # 테이블·API 가 없는 배치 전용 서비스도 두 번째 생성부터 Job 변경을 남긴다 (스펙 0073 A7)
    if not prev or not (any(prev.get(k) for k in ("tables", "apis", "sequences")) or (prev.get("batch") or {}).get("jobs")):
        return {"initial": True, "counts": {"tables": len(md["tables"]), "apis": len(md["apis"]),
                                            "sequences": len(md["sequences"])}}
    return {
        # ERD 관계의 생성·삭제와 대상 변경 (스펙 0079) — 근거 문장은 서명에 없다
        "erd": _items(_erd_items(prev), _erd_items(md), lambda x: x["key"], lambda x: "%s → %s" % (x["key"], x["sig"]),
                      lambda o, n: "%s → %s" % (o["sig"], n["sig"]), fields=("key", "sig")),
        "tables": _items(prev.get("tables") or [], md["tables"], lambda t: t["name"],
                         lambda t: "%s (%s)" % (t["name"], t.get("logical") or "-"), _table_detail),
        "apis": _items(prev.get("apis") or [], md["apis"], lambda a: a["id"],
                       lambda a: "[%s] %s %s %s" % (a["service"], a["method"], a["path"], a.get("title") or a["name"]), _api_detail),
        "sequences": _items(prev.get("sequences") or [], md["sequences"], lambda s: s["id"],
                            lambda s: s.get("name") or s["id"], _seq_detail),
        # 오류코드 추가·삭제·수정과 용어 정의 변경 (스펙 0052·0053)
        "errors": _items(((prev.get("errors") or {}).get("codes")) or [], (md.get("errors") or {}).get("codes") or [],
                         lambda c: c["name"], lambda c: "%s %s" % (c.get("code") or "-", c["name"]),
                         lambda o, n: ", ".join(_areas(o, n, ERROR_AREAS)), fields=("name", "code", "httpStatus", "message", "sites", "apis", "verification", "title", "description")),
        # 외부 벤더 추가·삭제·수정 (스펙 0075) — 근거 줄은 _clean 이 뺀다
        "external": _items(((prev.get("external") or {}).get("vendors")) or [], (md.get("external") or {}).get("vendors") or [],
                           lambda v: v["key"], lambda v: "%s %s" % (v["key"], "(%s)" % v["title"] if v.get("title") else ""),
                           _external_detail, fields=("key", "title", "description", "ports", "clients", "apps", "settings")),
        # 배치 Job 추가·삭제·수정 (스펙 0073) — 근거 줄은 _clean 이 뺀다
        "batch": _items(((prev.get("batch") or {}).get("jobs")) or [], (md.get("batch") or {}).get("jobs") or [],
                        lambda j: j["name"], lambda j: "%s %s" % (j["name"], "(%s)" % j["title"] if j.get("title") else ""),
                        _batch_detail, fields=("name", "title", "description", "steps", "params", "deps", "schedules")),
        # 로그 모양·MDC 키·환경 설정·대시보드 패널·로그 표식 (스펙 0074) — 근거 줄을 뺀 서명으로 비교한다
        "monitoring": _items(_mon_items(prev), _mon_items(md), lambda x: x["key"], lambda x: x["key"],
                             lambda o, n: "내용", fields=("key", "sig")),
        # 브랜치 매핑·워크플로·매니페스트·태그 형식·접두 규칙 (스펙 0076) — 최신 태그·머지 건수는 서명에 없다
        "release": _items(_rel_items(prev), _rel_items(md), lambda x: x["key"], lambda x: x["key"],
                          lambda o, n: "내용", fields=("key", "sig")),
        # 앱 × 환경 × 키의 실효값·환경 변수·Vault 이름 (스펙 0077) — 근거 줄을 뺀 서명으로 비교한다
        "config": _items(_cfg_items(prev), _cfg_items(md), lambda x: x["key"], lambda x: x["key"],
                         lambda o, n: "%s → %s" % (o["sig"], n["sig"]), fields=("key", "sig")),
        # 구성 요소·관계·컴포넌트의 존재 (스펙 0078) — 건수는 서명에 없다
        "architecture": _items(_arch_items(prev), _arch_items(md), lambda x: x["key"], lambda x: x["key"],
                               lambda o, n: "내용", fields=("key", "sig")),
        # 운영 매뉴얼의 DDL 묶음 — 대상 DB·적용 순서·확인·되돌림 유무 (스펙 0080). 문서 지도의 줄은 다른 산출물 존재에 딸려 서명에 없다
        "operations": _items(_ops_items(prev), _ops_items(md), lambda x: x["key"], lambda x: x["key"],
                             lambda o, n: "%s → %s" % (o["sig"], n["sig"]), fields=("key", "sig")),
        "glossary": _items(((prev.get("glossary") or {}).get("terms")) or [], (md.get("glossary") or {}).get("terms") or [],
                           lambda t: "%s|%s" % (t["term"], (t["identifiers"] or [""])[0]), lambda t: t["term"],
                           lambda o, n: ", ".join(_areas(o, n, TERM_AREAS)),
                           fields=("term", "synonyms", "identifiers", "abbr", "definition", "domain", "forbidden", "tables", "columns", "apis")),
    }


for _m in (TERM_AREAS, ERROR_AREAS, TABLE_AREAS, API_AREAS, BATCH_AREAS, EXTERNAL_AREAS):
    ALL_AREAS.update(_m)


def count(ch):
    """변경 건수 — 0 이면 바뀐 항목이 없다."""
    if not ch:
        return 0
    if ch.get("initial"):
        return sum(ch["counts"].values())
    return sum(len(v["added"]) + len(v["removed"]) + len(v["changed"]) for k, v in ch.items())
