"""용어사전 — SSOT `claude_docs/glossary.md` 를 원본으로 렌더하고 코드와 대조한다 (스펙 0053·0056).

원본을 고치거나 대체하지 않는다. 표준 용어·동의어·물리명·비고는 glossary 행 그대로이고, 사용 금지 용어는 비고의
"… 는 위반" 문장 안의 백틱 식별자에서만 읽는다. 사용처(테이블·컬럼·API)는 물리명과 코드 식별자가 정확히 같을 때만 잇는다.
분류는 원본의 절(출처)과 행의 모양으로 정하고, 정하지 못하면 미분류로 둔다. 쉬운 설명은 원문 첫 문장이 정의일 때만 그대로 쓰고,
아니면 행의 값으로 구성하거나 사람이 검토한 가이드(glossary/term-guides.json)에서 받는다. 코드에만 있는 낱말은 후보로만 낸다.
"""

import hashlib
import re
from pathlib import Path

from commands.naming_candidates import read_glossary, tokens
from core.devdocs.model import CONFIRMED, INFERRED, MISMATCH, ev

IDENT = re.compile(r"`([A-Za-z][A-Za-z0-9_.{}/-]*)`")
FORBID = re.compile(r"\*\*([^*]*?위반[^*]*?)\*\*")
CATEGORIES = ("비즈니스", "개발 공통", "명명 규칙", "미분류")
CODE_ELEMENT = re.compile(r"^[A-Z][a-z]\w*(?:Adapter|Controller|Service|Mapper|Client|Request|Response|Test|Config|Configuration|"
                          r"Properties|Port|Store|Policy|Row|Exception|Handler|Job|Tasklet|Codes?|Labels|Generator|Issuer|Filter|Factory)$")
DEV_SECTION = re.compile(r"BE 전용|상수|유틸|DDL|프로젝트 식별자")
RULE_SECTION = re.compile(r"규약|규칙|명명")
HTTP_VERB = {"GET", "POST", "PUT", "PATCH", "DELETE"}
# 원문 첫 문장이 정의가 아니라 이름 규칙일 때의 표지 — 이런 문장은 쉬운 설명으로 쓰지 않는다
RULE_SENTENCE = re.compile(r"^(?:접미어|접두어|접미|접두)\b|쓰지 않는다|쓴다$|전용$|금지|위반|^Mapper|^`")
STATUS_LABEL = {"정의 확인": CONFIRMED, "코드 사용 확인": CONFIRMED, "검토 필요": INFERRED, "용어 충돌": MISMATCH, "확인 불가": "UNKNOWN"}


def _snake(s):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", s).lower()


def load(be):
    p = Path(be) / "claude_docs" / "glossary.md"
    if not p.is_file():
        return None, []
    rows, _, _ = read_glossary(p.read_text(encoding="utf-8"))
    return "claude_docs/glossary.md", rows


def md_text(s):
    """Markdown 을 평문으로 — 쉬운 설명·검색용. 렌더는 render_terms.md_html 이 한다."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s or "")
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    return re.sub(r"`([^`]+)`", r"\1", s).strip()


def first_sentence(text):
    t = md_text(text)
    m = re.match(r"(.+?(?:다|요|음|임)\.|.+?[.!?])(?:\s|$)", t)
    return (m.group(1) if m else t).strip()


def _norm(x):
    x = re.sub(r"\(.*?\)|\s+|[·,]", "", x or "")
    return x.replace("아이디", "ID").replace("일자", "일").lower()


def _same_spelling(a, b):
    na, nb = _norm(a), _norm(b)
    return na == nb or (len(na) == len(nb) and sorted(na) == sorted(nb)) or (bool(na) and bool(nb) and (na in nb or nb in na))


def _template_rows():
    """하네스 공통 용어 템플릿의 (논리명, 첫 물리명) — 같은 행이면 하네스 공통으로 표시한다."""
    p = Path(__file__).resolve().parents[3] / ".claude/skills/new-backend-project/templates/harness/glossary.md"
    if not p.is_file():
        return set()
    rows, _, _ = read_glossary(p.read_text(encoding="utf-8"))
    return {(r["logical"], (IDENT.findall(r["phys"]) or [""])[0]) for r in rows}


def classify(r, idents, section):
    """(분류, 근거). 출처 절이 먼저고, 업무 절 안의 코드 요소·상수는 개발 공통이다."""
    top = r.get("top") or section
    first = idents[0] if idents else ""
    if "{" in (r["phys"] or "") or RULE_SECTION.search(top or ""):
        return "명명 규칙", "이름 틀({대상})을 정하는 행이거나 규약 절에 있다"
    if (top or "").startswith("공통"):
        return "개발 공통", "원본의 '공통 용어' 절"
    if "도메인" in (top or "") or "업무" in (top or ""):
        if DEV_SECTION.search(section or ""):
            return "개발 공통", "업무 절 안의 개발 전용 소절(%s)" % section
        if CODE_ELEMENT.match(first):
            return "개발 공통", "코드 구성 요소 이름(%s)" % first
        return "비즈니스", "원본의 '업무 도메인 용어' 절(%s)" % section
    return "미분류", "분류 규칙에 맞는 절이 아니다(%s) — 검토 대상" % (section or "절 없음")


# 정의가 아니라 경위·참조인 문장 — 스펙·ADR 번호, 폐기 표기, 화면 항목 번호
NOT_DEFINITION = re.compile(r"스펙 \d|ADR \d|^폐기|^[A-Z]{1,3}-\d|\b[A-Z]{1,3}-\d+ ")
ACRONYM = re.compile(r"^(?:ID|NDA|PASS|OTP|IP|API|SMS|PDF|URL|FAQ|CMS|DI|PK|M&A|VAT)$")


def plain_enough(raw_sentence):
    """코드를 몰라도 읽히는 문장인가 — 백틱 코드·영문 식별자(약어 제외)·경로가 없어야 한다."""
    if "`" in raw_sentence or re.search(r"[/_]|\w+\(\)", raw_sentence):
        return False
    return not [w for w in re.findall(r"[A-Za-z][A-Za-z0-9&]+", raw_sentence) if not ACRONYM.match(w)]


def _plain(t, note):
    """쉬운 설명과 출처. 원문 첫 문장이 읽히는 정의면 발췌, 이름 규칙뿐이면 행 값으로 구성, 둘 다 아니면 없음."""
    if note:
        raw_first = re.match(r"(.+?(?:다|요|음|임)\.|.+?[.!?])(?:\s|$)", note.strip())
        raw_first = raw_first.group(1) if raw_first else note.strip()
        fs = first_sentence(note)
        if re.search(r"같은 것이다|같은 뜻이다", fs) and t["synonyms"]:
            return "'%s' 와(과) 같은 뜻입니다." % "', '".join(t["synonyms"]), "원문 값으로 구성"
        if len(fs) >= 8 and re.search(r"[가-힣]", fs) and not RULE_SENTENCE.search(fs) and not NOT_DEFINITION.search(fs) \
                and len(fs) <= 160 and plain_enough(raw_first):
            return fs, "원문 첫 문장"
    ident = (t["identifiers"] or [""])[0]
    pos = "끝" if re.search(r"접미", note or "") else ("앞" if re.search(r"접두", note or "") else None)
    if ident and t["category"] in ("개발 공통", "명명 규칙") and re.fullmatch(r"[a-z][A-Za-z]*", ident):
        abbr = (t.get("abbr") or "").strip("`")
        s = "코드와 데이터베이스 이름에서 '%s' 을(를) 나타내는 영문 낱말은 %s%s 입니다." % (
            t["term"], ident, " (줄여서 %s)" % abbr if abbr else "")
        if pos:
            s += " 이름 %s에 붙입니다." % pos
        return s, "원문 값으로 구성"
    return None, None


def build(be, md, rows, source, guides=None, out_dir=None, decisions=None):
    if not rows:
        return {"source": None, "terms": [], "codeOnly": [], "conflicts": [], "categories": {}}
    tables = {t["name"]: t for t in md["tables"]}
    columns = {}
    for t in md["tables"]:
        for c in t["columns"]:
            columns.setdefault(c["name"], []).append((t["name"], c))
    fields = {}
    for a in md["apis"]:
        for part in ("path", "query", "header"):
            for f in a["params"].get(part) or []:
                fields.setdefault(f.get("wireName") or f["name"], set()).add(a["id"])
        for f in (a["params"].get("body") or {}).get("fields") or []:
            fields.setdefault(f["name"].split(".")[-1].split("[")[0], set()).add(a["id"])
        for f in a["response"].get("fields") or []:
            fields.setdefault(f["name"].split(".")[-1].split("[")[0], set()).add(a["id"])
    err_names = {c["name"] for c in (md.get("errors") or {}).get("codes") or []}
    flows = [(s["id"], s.get("name") or s["id"]) for s in md.get("sequences") or []]
    tmpl = _template_rows()
    tops = _top_sections(Path(be) / (source or "claude_docs/glossary.md"))
    terms = []
    for r in rows:
        if not r["logical"] or r["logical"] in ("-", "논리명"):
            continue
        idents = IDENT.findall(r["phys"])
        forbidden = sorted({x for seg in FORBID.findall(r["note"] or "") for x in IDENT.findall(seg)})
        syn = [s.strip() for s in re.split(r"[,，、]", r["syn"] or "") if s.strip() and s.strip() != "-"]
        rel_tables, rel_cols, rel_apis = set(), set(), set()
        for i in idents:
            sn = _snake(i) if not i.isupper() else i.lower()
            if sn in tables:
                rel_tables.add(sn)
            for tn, _ in columns.get(sn, []):
                rel_cols.add("%s.%s" % (tn, sn))
            rel_apis |= fields.get(i, set())
        note = (r["note"] or "").strip()
        top = _top_of(tops, r["line"])
        cat, why = classify(dict(r, top=top), idents, r["section"])
        t = {"term": r["logical"], "synonyms": syn, "identifiers": idents, "abbr": None if r["abbr"] in ("", "-") else r["abbr"],
             "definition": None if note in ("", "-") else note, "domain": r["section"], "topSection": top,
             "category": cat, "categoryReason": why,
             "origin": "하네스 공통" if (r["logical"], (idents or [""])[0]) in tmpl else "프로젝트",
             "forbidden": forbidden, "tables": sorted(rel_tables), "columns": sorted(rel_cols)[:30],
             "apis": sorted(rel_apis)[:30], "apiCount": len(rel_apis),
             "errors": sorted(i for i in idents if i in err_names),
             "sequences": [fid for fid, nm in flows if len(r["logical"]) >= 2 and r["logical"] in nm][:5],
             "raw": r["raw"], "evidence": ev(source, r["line"]), "status": CONFIRMED, "issues": []}
        t["summary"], t["summarySource"] = _plain(t, t["definition"])
        t["rowDigest"] = hashlib.sha1((r["raw"] or "").encode("utf-8")).hexdigest()[:12]
        terms.append(t)
    # 같은 용어·식별자 행이 여럿이면 둘째부터 문서 순서 번호를 붙인다 — 한 키로 묶으면 가이드의 rowDigest 가
    # 늘 다른 행과 어긋난다. 첫 행은 번호 없이 두어 겹치지 않던 키의 term-guides.json 을 그대로 쓴다 (이슈 #371)
    seen = {}
    for t in terms:
        base = "%s|%s" % (t["term"], (t["identifiers"] or [""])[0])
        seen[base] = seen.get(base, 0) + 1
        t["key"] = base if seen[base] == 1 else "%s#%d" % (base, seen[base])
    conflicts = _conflicts(terms, columns)
    stale_decisions = _apply_decisions(conflicts, decisions or {})
    by_key = {}
    for c in conflicts:
        for k in c["terms"]:
            by_key.setdefault(k, []).append(c)
    for t in terms:
        k = key_of(t)
        cs = by_key.get(k, [])
        if any(c["isConflict"] for c in cs):
            t["review"] = "용어 충돌"
        elif any(c["needsReview"] for c in cs) or not t["definition"] or t["category"] == "미분류":
            t["review"] = "검토 필요"
        elif not t["identifiers"] and t["category"] != "명명 규칙":
            t["review"] = "확인 불가"
        else:
            t["review"] = "코드 사용 확인" if (t["tables"] or t["columns"] or t["apis"] or t["errors"]) else "정의 확인"
        t["status"] = STATUS_LABEL[t["review"]]
        t["conflictRefs"] = [c["id"] for c in cs]
        if not t["definition"]:
            t["issues"].append("정의(비고) 없음")
        if t["review"] == "용어 충돌":
            t["issues"].append("충돌")
        g = (guides or {}).get(k)
        t["guide"] = _guide(t, g) if g else None
    return {"source": source, "terms": terms, "codeOnly": _code_only(terms, tables, fields), "conflicts": conflicts,
            "staleDecisions": stale_decisions,
            "categories": {c: sum(1 for t in terms if t["category"] == c) for c in CATEGORIES}}


def key_of(t):
    return t.get("key") or "%s|%s" % (t["term"], (t["identifiers"] or [""])[0])


def _top_sections(p):
    out = []
    try:
        for i, l in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
            if l.startswith("## "):
                out.append((i, l[3:].strip()))
    except OSError:
        pass
    return out


def _top_of(tops, line):
    cur = None
    for i, name in tops:
        if i <= line:
            cur = name
    return cur


def _guide(t, g):
    """term-guides.json 한 항목. 원문 행이 바뀌면(rowDigest) 숨기고, 확정은 사람(reviewedBy)이 적어야 한다."""
    stale = bool(g.get("rowDigest")) and g["rowDigest"] != t["rowDigest"]
    return {"summary": (g.get("summary") or "").strip() or None, "example": (g.get("example") or "").strip() or None,
            "status": "확정" if g.get("status") == "확정" and g.get("reviewedBy") else "검토 전 제안",
            "reviewedBy": g.get("reviewedBy"), "stale": stale,
            "problems": ["가이드를 쓴 뒤 원문 행이 바뀌었다 (rowDigest 불일치)"] if stale else []}


DECISIONS = "glossary/term-decisions.json"
# 사람이 인정할 수 있는 갈래 → (판단 값, 인정한 뒤의 갈래 이름)
ACCEPTED = {"의미 충돌": ("인정", "인정된 다의어"), "문맥별 이름": ("인정", "인정된 문맥별 이름"),
            "같은 논리명의 다른 물리명": ("인정", "인정된 다른 물리명"),
            # 비고가 다른 테이블의 컬럼을 인용해 엔진이 그 컬럼의 이름으로 잘못 읽은 것 — 키는 '테이블.컬럼|용어' 다
            "SSOT↔스키마 주석 불일치": ("비교 대상 아님", "비교 대상 아님(사람 판단)")}


def _apply_decisions(conflicts, decisions):
    """사람이 인정한 판단(glossary/term-decisions.json 의 decisions)을 적용한다. 같은 키·같은 갈래·같은 이름 묶음일 때만
    인정하고, 다르면 인정을 풀어 다시 검토 대상으로 둔다 — 새 뜻이 더해지면 그 판단은 낡았다. 반환: 낡은 판단의 키 목록."""
    used, stale = set(), []
    for c in conflicts:
        if c["kind"] not in ACCEPTED:
            continue
        key = c["key"] if c["kind"] != "SSOT↔스키마 주석 불일치" else "%s|%s" % (c["key"], c["values"][0])
        d = decisions.get(key)
        if not d:
            continue
        used.add(key)
        want, label = ACCEPTED[c["kind"]]
        if d.get("kind") != c["kind"] or d.get("decision") != want or sorted(d.get("values") or []) != sorted(c["values"]):
            stale.append(key)
            continue
        c.update(kind=label, isConflict=False, needsReview=False,
                 accepted={k: d.get(k) for k in ("reason", "decidedBy", "decidedAt")},
                 action="조치 없음: 사람이 인정했다 (%s)%s" % (DECISIONS, ". 사유: " + d["reason"] if d.get("reason") else ""))
    stale += sorted(k for k in decisions if k not in used)
    return stale


def _conflicts(terms, columns):
    """불일치 후보를 갈래로 나눈다. 같은 뜻의 표기 차이·유사어·값 공유는 충돌이 아니다."""
    out = []

    def add(kind, key, ts, values, reason, action, conflict=False, review=False, evidence=None):
        out.append({"id": "c%d" % (len(out) + 1), "kind": kind, "key": key, "terms": [key_of(t) for t in ts],
                    "values": values, "definitions": [(t["term"], md_text(t["definition"] or "")[:200], t["evidence"]) for t in ts],
                    "reason": reason, "action": action, "isConflict": conflict, "needsReview": review,
                    "evidence": evidence or (ts[0]["evidence"] if ts else None)})

    # 공통 용어의 물리명·약어 — 여러 대상이 붙여 쓰는 낱말이라 대상마다 논리명이 달라도 충돌이 아니다
    common = set()
    for t in terms:
        if t["category"] == "개발 공통" and (t.get("topSection") or "").startswith("공통"):
            common.update(t["identifiers"][:1])
            if t.get("abbr"):
                common.add(t["abbr"].strip("`"))
    by_phys, by_logical = {}, {}
    for t in terms:
        if t["identifiers"]:
            by_phys.setdefault(t["identifiers"][0], []).append(t)
            by_logical.setdefault(t["term"], []).append(t)
    for phys, ts in sorted(by_phys.items()):
        names = sorted({t["term"] for t in ts})
        if len(names) < 2:
            continue
        a = ts[0]
        # 모든 이름 쌍이 어느 한쪽 행의 동의어로 적혀 있어야 허용된 유사어다
        syns = {}
        for t in ts:
            syns.setdefault(_norm(t["term"]), set()).update(_norm(x) for x in t["synonyms"])
        syn_ok = all(_norm(b) in syns.get(_norm(a), set()) or _norm(a) in syns.get(_norm(b), set())
                     for i, a in enumerate(names) for b in names[i + 1:])
        if syn_ok:
            add("허용된 유사어", phys, ts, names, "서로를 동의어로 적었다", "조치 없음")
        elif all(_same_spelling(names[0], n) for n in names[1:]):
            add("표기 차이", phys, ts, names, "괄호 속 문맥·띄어쓰기·어순만 다르다", "조치 없음 — 필요하면 한 표기로 맞춘다")
        elif phys in HTTP_VERB or re.fullmatch(r"[A-Z][A-Z0-9_]+", phys) or CODE_ELEMENT.match(phys):
            add("코드 요소 공유", phys, ts, names, "같은 값·클래스를 여러 기능의 용어가 함께 쓴다", "조치 없음 — 행마다 문맥이 적혀 있다")
        elif phys in common or phys.split(".")[-1] in common:
            add("공통 낱말 재사용", phys, ts, names, "공통 용어의 낱말(%s)을 대상마다 붙여 쓴다" % phys.split(".")[-1],
                "조치 없음 — 대상별 이름은 각 행의 문맥이다")
        elif _shares_word(names):
            add("문맥별 이름", phys, ts, names, "같은 물리명을 문맥마다 다른 이름으로 부른다", "한 표준 용어와 문맥 수식어로 정리할지 검토", review=True)
        else:
            add("의미 충돌", phys, ts, names, "같은 물리명에 뜻이 다른 논리명이 붙었다", "어느 뜻이 표준인지 정하고 다른 쪽 물리명을 바꿀지 검토",
                conflict=True)
    for lg, ts in sorted(by_logical.items()):
        ps = sorted({t["identifiers"][0] for t in ts})
        if len(ts) < 2 or len(ps) < 2:
            continue
        roots = [{w.rstrip("s") for w in tokens(p.split(".")[-1])} for p in ps]   # 복수형(orders)과 단수(orderId)를 같은 낱말로
        if set.intersection(*roots):
            add("같은 개념의 다른 형태", lg, ts, ps, "물리명이 같은 낱말을 공유한다(테이블·필드·컬럼 형태)", "조치 없음")
        else:
            add("같은 논리명의 다른 물리명", lg, ts, ps, "한 논리명에 서로 다른 물리명이 있다", "물리명을 하나로 정할지 검토", review=True)
    for t in terms:
        for i in t["identifiers"][:1]:
            sn = _snake(i) if not i.isupper() else i.lower()
            # 용어 행이 가리키는 테이블의 컬럼만 비교한다. 행이 테이블을 가리키지 않으면 그 용어가 어느 컬럼의 이름인지 알 수 없다 —
            # 협의 내역의 '등록 회원' 을 배너·FAQ 의 register_member_id 에, 알림 본문 필드 묶음을 negotiation_stop.stop_reason 에 대지 않는다
            hits = columns.get(sn, [])
            row = "%s %s" % (t.get("raw") or "", t.get("definition") or "")
            # 행이 `테이블.컬럼` 으로 그 컬럼을 가리키거나 테이블 이름 자체를 백틱으로 적은 것만 인정한다 — 비고는 다른 테이블을 지나가며 언급한다
            named = [x for x in hits if re.search(r"(?<![\w.])%s\.%s(?![\w])" % (re.escape(x[0]), re.escape(sn)), row)
                     or re.search(r"`%s`" % re.escape(x[0]), row)]
            if not named:
                # 행이 테이블을 가리키지 않아도, 물리명이 하나뿐인 용어이고 그 컬럼이 한 테이블에만 있으면 그 컬럼의 이름이다.
                # 여러 필드를 묶은 행('UN-1 값 필드' 등)은 어느 컬럼 이야기인지 알 수 없어 비교하지 않는다
                if len(t["identifiers"]) == 1 and len({tn for tn, _ in hits}) == 1:
                    named = hits
                else:
                    continue
            for tn, c in named:
                lg = c.get("logical") or ""
                if not lg or any(_same_spelling(lg, x) for x in [t["term"]] + t["synonyms"]):
                    continue
                add("SSOT↔스키마 주석 불일치", "%s.%s" % (tn, sn), [t], [t["term"], lg],
                    "컬럼 주석(schema COMMENT)의 이름이 표준 용어·동의어와 다르다", "컬럼 주석을 표준 용어로 맞출지, 동의어로 등록할지 검토",
                    review=True, evidence=c.get("evidence"))
    return out


def _shares_word(names):
    ws = [set(re.findall(r"[가-힣A-Za-z]{2,}", re.sub(r"\(.*?\)", "", n))) for n in names]
    return bool(set.intersection(*ws)) if ws else False


def _bases(w):
    """영어 낱말의 원형 후보 — 복수형·과거형·진행형과 부정 접두 un. 용어사전에는 원형만 적는다."""
    out = {w}
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""), ("ing", "e")):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            out.add(w[:-len(suf)] + rep)
    if w.startswith("un") and len(w) > 4:
        out |= _bases(w[2:])
    return out


def _code_only(terms, tables, fields):
    known = set()
    for t in terms:
        for i in t["identifiers"]:
            known.update(tokens(i.replace(".", "_")))
        # 약어 칸(req·calc 등)도 등록된 낱말이다
        if t.get("abbr"):
            known.update(tokens(t["abbr"].strip("`").replace(".", "_")))
    seen = {}
    for tn, t in tables.items():
        for w in tn.split("_"):
            seen.setdefault(w, {"tables": set(), "columns": set(), "apis": set()})["tables"].add(tn)
        for c in t["columns"]:
            for w in c["name"].split("_"):
                seen.setdefault(w, {"tables": set(), "columns": set(), "apis": set()})["columns"].add("%s.%s" % (tn, c["name"]))
    for f, ids in fields.items():
        for w in tokens(f):
            seen.setdefault(w, {"tables": set(), "columns": set(), "apis": set()})["apis"].update(ids)
    out = []
    for w, u in sorted(seen.items()):
        if len(w) < 2 or w.isdigit() or _bases(w) & known:
            continue
        out.append({"word": w, "count": len(u["tables"]) + len(u["columns"]) + len(u["apis"]), "tables": sorted(u["tables"])[:5],
                    "columns": sorted(u["columns"])[:5], "apis": sorted(u["apis"])[:5], "status": INFERRED})
    out.sort(key=lambda x: (-x["count"], x["word"]))
    return out


def proposals(terms):
    """쉬운 설명이 없거나 낡은 용어 — dev-docs-analyst 가 원문·코드를 읽고 채울 재료. 문장은 비워 둔다."""
    out = {}
    for t in terms:
        g = t.get("guide")
        if t["summary"] and t["summarySource"] == "원문 첫 문장" and not g:
            continue
        if g and not g["stale"]:
            continue
        out[key_of(t)] = {"term": t["term"], "identifiers": t["identifiers"], "category": t["category"], "definition": t["definition"],
                          "currentSummary": t["summary"], "evidence": "%s:%s" % (t["evidence"]["file"], t["evidence"]["line"]),
                          "rowDigest": t["rowDigest"], "summary": None, "example": None, "status": "검토 전 제안"}
    return out
