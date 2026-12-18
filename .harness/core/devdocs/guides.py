"""가이드 JSON 확장 공통 로더 (ADR h0109).

새 확장은 키 하나에 객체 배열로 받고, 항목마다 파일 안에서 유일한 식별자를 둔다. 엔진 자동 항목과 식별자가 같으면
가이드가 칸 단위로 이긴다. 모양이 틀린 항목은 산출물에 싣지 않고 (통과 항목, 모양 오류) 로 함께 돌려준다 —
판정기는 모양 오류를 판정 항목 guideShape(WARN)로 옮긴다. 조용히 버리지 않는다."""

import json
from pathlib import Path


def read(path):
    """가이드 파일 → (내용 dict, 읽기 오류). 파일이 없으면 ({}, None) — 없는 것은 오류가 아니다."""
    p = Path(path)
    if not p.is_file():
        return {}, None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        return {}, "읽지 못했다: %s" % e
    except ValueError as e:
        return {}, "JSON 을 읽지 못했다: %s" % e
    if not isinstance(raw, dict):
        return {}, "최상위가 객체가 아니다"
    return raw, None


def _key_of(item, key):
    if callable(key):
        return key(item)
    v = item.get(key)
    return v.strip() if isinstance(v, str) and v.strip() else None


def items(raw, where, key="id", required=(), check=None):
    """객체 배열 하나를 검사한다. raw 는 배열(없으면 None), where 는 오류 문구에 쓰는 위치(예: "collection.nodes").
    key 는 식별자 칸 이름이거나 항목 → 식별자 함수다. required 는 비어 있으면 안 되는 칸, check 는 항목 → 오류 문구(없으면 None).
    반환: (통과 항목 목록, [{"target", "detail"}])."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [{"target": where, "detail": "배열이 아니다"}]
    ok, errors, seen = [], [], set()
    for i, it in enumerate(raw):
        at = "%s[%d]" % (where, i)
        if not isinstance(it, dict):
            errors.append({"target": at, "detail": "객체가 아니다"})
            continue
        ident = _key_of(it, key)
        if ident is None:
            errors.append({"target": at, "detail": "식별자(%s)가 없다" % (key if isinstance(key, str) else "from·to")})
            continue
        at = "%s %s" % (where, ident)
        missing = [k for k in required if not (isinstance(it.get(k), str) and it[k].strip())]
        if missing:
            errors.append({"target": at, "detail": "비어 있는 필수 칸: %s" % ", ".join(missing)})
            continue
        if ident in seen:
            errors.append({"target": at, "detail": "식별자가 겹친다"})
            continue
        why = check(it) if check else None
        if why:
            errors.append({"target": at, "detail": why})
            continue
        seen.add(ident)
        ok.append(it)
    return ok, errors


def merge(auto, guide, key="id", fields=None):
    """자동 항목과 가이드 항목을 합친다. 식별자가 같으면 가이드의 칸(fields 가 있으면 그 칸만)이 이기고 자리는 자동 항목의 자리다.
    자동에 없는 가이드 항목은 뒤에 수기 항목으로 붙는다. 자동 항목에는 "auto": True 가 남는다."""
    gmap = {_key_of(g, key): g for g in guide}
    out, used = [], set()
    for a in auto:
        k = _key_of(a, key)
        g = gmap.get(k)
        row = dict(a, auto=True)
        if g is not None:
            used.add(k)
            row.update({f: v for f, v in g.items() if (fields is None or f in fields) and v not in (None, "")})
        out.append(row)
    out += [g for g in guide if _key_of(g, key) not in used]
    return out
