"""정합성 판정 — 문서↔코드·문서↔문서 (스펙 0048 · ADR 0081 결정 8).

판정 기준:
  FAIL          문서가 코드보다 낡았다(문서에 없는 항목·코드에 없는 항목), 확인 상태 MISMATCH,
                교차 참조가 끊겼다, Mermaid 구문 오류, 확정 흐름의 단계가 구현에 없다
  WARN          확인 상태 UNKNOWN·INFERRED (코드에서 확정하지 못한 값이 문서에 남아 있다),
                SQL 이 가리키지만 schema.sql 에 없는 테이블 (정규식 오탐 가능성 때문에 FAIL 이 아니다)
  NOT_VERIFIED  대조할 재료가 없다 (프론트 미지정·Playwright 없음)
  PASS          대조했고 차이가 없다
계약 필드 실측은 contract-check 의 몫이라 여기서 다시 하지 않는다.
"""

import json
import re
from pathlib import Path

from core import gate_ledger
from core.devdocs import errorcatalog
from core.devdocs.model import CONFIRMED, INFERRED, MISMATCH, UNKNOWN

PASS, WARN, FAIL, NV = "PASS", "WARN", "FAIL", "NOT_VERIFIED"
SHOW = 12


def read_manifest(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'<script type="application/json" id="dd-manifest">(.*?)</script>', text, re.S)
    if not m:
        return None
    return json.loads(m.group(1).replace("<\\/", "</"))


def _names(xs):
    xs = sorted(xs)
    return ", ".join(xs[:SHOW]) + (" 외 %d건" % (len(xs) - SHOW) if len(xs) > SHOW else "")


class Report:
    def __init__(self):
        self.checks = []

    def add(self, area, verdict, name, detail="", item=None):
        # 장부에 싣는 이름 (ADR h0143). name 에는 건수·식별자가 들어가므로 실패가 될 수 있는 자리는 item 을 준다
        if verdict == FAIL:
            gate_ledger.fail_item("%s: %s" % (area, name if item is None else item))
        self.checks.append({"area": area, "verdict": verdict, "name": name, "detail": detail})

    def summary(self):
        out = {PASS: 0, WARN: 0, FAIL: 0, NV: 0}
        for c in self.checks:
            out[c["verdict"]] += 1
        return out

    def exit_code(self):
        s = self.summary()
        if s[FAIL]:
            return 1
        if not s[PASS] and not s[WARN]:
            return 2
        return 0


def _diff_items(rep, area, label, doc, now):
    if doc is None:
        rep.add(area, FAIL, "%s 문서가 없다" % label, "build 로 생성한다", item="문서가 없다")
        return
    added = set(now) - set(doc)
    removed = set(doc) - set(now)
    changed = {k for k in set(now) & set(doc) if now[k] != doc[k]}
    if added:
        rep.add(area, FAIL, "%s: 코드에 있는데 문서에 없다 %d건" % (label, len(added)), _names(added), item="코드에 있는데 문서에 없다")
    if removed:
        rep.add(area, FAIL, "%s: 문서에 있는데 코드에 없다 %d건" % (label, len(removed)), _names(removed), item="문서에 있는데 코드에 없다")
    if changed:
        rep.add(area, FAIL, "%s: 내용이 코드와 다르다 %d건" % (label, len(changed)), _names(changed), item="내용이 코드와 다르다")
    if not (added or removed or changed):
        rep.add(area, PASS, "%s ↔ 코드 일치 (%d건)" % (label, len(now)))


def run(out_dir, md, flows_def, fe_given, mermaid_results):
    """md 는 지금 분석한 메타데이터, out_dir 는 커밋된 산출물. 반환: Report."""
    from core.devdocs.render import _type_text
    out_dir = Path(out_dir)
    rep = Report()

    # ── 문서 ↔ 코드 ────────────────────────────────────────────
    now_tables = {t["name"]: [c["name"] + ":" + _type_text(c) + (":PK" if c["pk"] else "") +
                              (":FK>" + c["fk"]["table"] if c.get("fk") else "") for c in t["columns"]] for t in md["tables"]}
    man = read_manifest(out_dir / "tables" / "index.html")
    _diff_items(rep, "테이블명세서", "테이블명세서", man and man["items"], now_tables)
    _schema_history(rep, md)
    now_apis = {a["id"]: "%s %s" % (a["method"], a["path"]) for a in md["apis"]}
    man = read_manifest(out_dir / "api" / "index.html")
    _diff_items(rep, "API명세서", "API명세서", man and man["items"], now_apis)
    # 화면목록은 페이지를 두지 않는다 (요청자 2026-11-10). 화면 분석은 아래 교차 판정(화면 → API)의 재료다
    if not fe_given:
        rep.add("교차 검증", NV, "프론트 저장소를 지정하지 않아 화면이 부르는 API 를 대조하지 않았다", "--fe=<경로>")
    now_seq = {s["id"]: s["refs"]["apis"] for s in md["sequences"]}
    man = read_manifest(out_dir / "sequences" / "index.html")
    if not flows_def:
        rep.add("시퀀스", NV, "흐름 정의(sequences/flows.json)가 없다", "flows-propose 로 후보를 만들고 사람이 확정한다")
    else:
        _diff_items(rep, "시퀀스", "시퀀스다이어그램", man and man["items"], now_seq)

    # ── 확인 상태 ─────────────────────────────────────────────
    unk_logical = ["%s.%s" % (t["name"], c["name"]) for t in md["tables"] for c in t["columns"] if c["logicalStatus"] == UNKNOWN]
    unk_logical += [t["name"] for t in md["tables"] if t["logicalStatus"] == UNKNOWN]
    rep.add("테이블명세서", WARN if unk_logical else PASS,
            "논리명(COMMENT) 없는 테이블·컬럼 %d건" % len(unk_logical), _names(unk_logical))
    unk_auth = ["%s %s" % (a["method"], a["path"]) for a in md["apis"] if a["authStatus"] == UNKNOWN]
    rep.add("API명세서", WARN if unk_auth else PASS, "인증·권한을 확인하지 못한 API %d건" % len(unk_auth), _names(unk_auth))
    inf_title = [a["id"] for a in md["apis"] if a.get("titleStatus") == INFERRED]
    rep.add("API명세서", WARN if inf_title else PASS, "명칭이 추정인 API %d건 (api/api-names.json 으로 확정)" % len(inf_title),
            _names(inf_title))
    unk_err = ["%s(%s)" % (e["name"], a["id"]) for a in md["apis"] for e in a["errors"]
               if e["status"] == UNKNOWN and not e.get("library")]   # 공통 lib 코드는 값을 못 읽어도 프로젝트가 고칠 것이 없다
    if unk_err:
        rep.add("API명세서", WARN, "코드 값을 확인하지 못한 오류 상수 %d건" % len(unk_err), _names(unk_err))
    if fe_given:
        mism = ["%s → %s %s" % (s["id"], c["method"], c["path"]) for s in md["screens"] for c in s["apis"] if c["status"] == MISMATCH]
        rep.add("교차 검증", FAIL if mism else PASS, "화면이 부르는 API 가 백엔드에 없다 %d건" % len(mism), _names(mism), item="화면이 부르는 API 가 백엔드에 없다")
        unk_c = ["%s → %s" % (s["id"], c["via"]) for s in md["screens"] for c in s["apis"] if c["status"] == UNKNOWN]
        if unk_c:
            rep.add("교차 검증", WARN, "화면의 API 호출 중 경로를 확인하지 못한 것 %d건" % len(unk_c), _names(unk_c))

    # ── 교차 검증 ─────────────────────────────────────────────
    table_names = set(now_tables)
    api_ids = set(now_apis)
    missing_t = sorted({"%s(%s)" % (t, a["id"]) for a in md["apis"] for t in a["tables"] if t not in table_names})
    rep.add("교차 검증", WARN if missing_t else PASS,
            "API 가 쓰는 테이블이 테이블명세서에 없다 %d건" % len(missing_t),
            (_names(missing_t) + " — Mapper SQL 이 다른 DB(배치 메타 등)나 별칭을 가리키는지 확인") if missing_t else "")
    if fe_given:
        dangling = ["%s → %s" % (s["id"], c["apiId"]) for s in md["screens"] for c in s["apis"]
                    if c.get("apiId") and c["apiId"] not in api_ids]
        rep.add("교차 검증", FAIL if dangling else PASS, "화면의 관련 API 가 API명세서에 없다 %d건" % len(dangling), _names(dangling), item="화면의 관련 API 가 API명세서에 없다")
    for f in flows_def or []:
        if not f.get("confirmed"):
            continue
        bad = [s for s in f.get("steps", []) if s not in api_ids and s not in {x["id"] for x in md["screens"]}]
        if bad:
            rep.add("시퀀스", FAIL, "확정 흐름 %s 의 단계가 구현에 없다" % f["id"], _names(bad), item="확정 흐름의 단계가 구현에 없다")
    for s in md["sequences"]:
        if s["syntax"]["builtin"]:
            rep.add("시퀀스", FAIL, "%s 구문 오류(내장 검사)" % s["id"], "; ".join(s["syntax"]["builtin"][:3]), item="구문 오류(내장 검사)")
    if md["sequences"]:
        if mermaid_results is None:
            rep.add("시퀀스", NV, "Mermaid parse 검증을 하지 못했다 (Playwright 없음)", "내장 부분 문법 검사만 했다")
        else:
            bad = [k for k, v in mermaid_results.items() if not v.get("ok")]
            rep.add("시퀀스", FAIL if bad else PASS, "Mermaid parse %d/%d 통과" % (len(mermaid_results) - len(bad), len(mermaid_results)),
                    _names(bad), item="Mermaid parse 실패")
            # 렌더 점검 — 문법이 맞아도 참여자 머리가 겹치거나 글자가 잘리면 읽을 수 없다. 렌더 실패만 FAIL 이다
            rends = {k: v.get("render") for k, v in mermaid_results.items() if v.get("ok") and v.get("render")}
            broken = [k for k, r in rends.items() if not r.get("ok")]
            ugly = ["%s(겹침 %d·잘림 %d)" % (k, r.get("overlaps", 0), len(r.get("clipped") or [])) for k, r in rends.items()
                    if r.get("ok") and (r.get("overlaps") or r.get("clipped"))]
            if rends:
                rep.add("시퀀스", FAIL if broken else (WARN if ugly else PASS),
                        "렌더 점검 %d/%d 깨끗함 (참여자 겹침·글자 잘림)" % (len(rends) - len(broken) - len(ugly), len(rends)),
                        _names(broken + ugly), item="렌더 점검 실패")
    # 저장소·서비스 간 추적 — 코드에서 찾은 DB·Redis 가 그림에 없으면 FAIL, 대상 서비스 코드가 없으면 NOT_VERIFIED (스펙 0051)
    st = [(s["id"], s.get("storage")) for s in md["sequences"] if s.get("storage")]
    if st:
        miss = ["%s: %s" % (i, ", ".join(sorted(set(r["storages"]) - set(r["drawn"])))) for i, r in st if r["verdict"] == "FAIL"]
        unk = sorted({u for _, r in st for u in r["unverifiedServices"]})
        rep.add("시퀀스", FAIL if miss else (NV if unk else PASS),
                "저장소·서비스 간 추적 (DB %d · Redis %d 접근, 서비스 간 호출 %d 중 내부 추적 %d)"
                % (sum(r["db"] for _, r in st), sum(r["redis"] for _, r in st), sum(r["feign"] for _, r in st),
                   sum(r["followed"] for _, r in st)),
                "; ".join(miss[:3]) if miss else (("내부 구현 미확인: " + ", ".join(unk)) if unk else ""), item="저장소·서비스 간 추적 누락")
    # 가독성 점검 — 골든 예시와 구조가 다르다는 것만으로 틀린 그림은 아니어서 WARN 까지만 낸다 (스펙 0049)
    weak = ["%s/%s: %s" % (s["id"], v, ", ".join(c["item"] for c in q["checks"] if not c["ok"]))
            for s in md["sequences"] for v, q in (s.get("quality") or {}).items() if q["verdict"] != "PASS"]
    if md["sequences"]:
        total = sum(len(s.get("quality") or {}) for s in md["sequences"])
        rep.add("시퀀스", WARN if weak else PASS, "가독성 점검 %d/%d 통과 (골든 예시 대조)" % (total - len(weak), total),
                "; ".join(weak[:5]))
    for s in md["sequences"]:
        noted = [e for e in s["errors"] if e.startswith("Note ")]
        if noted:
            rep.add("시퀀스", WARN, "%s 정책 Note 근거 확인 실패 %d건 (그리지 않았다)" % (s["id"], len(noted)), "; ".join(noted[:3]))

    _erd(rep, md, out_dir)
    _examples(rep, md, out_dir)
    _terms(rep, md, out_dir)
    _batch(rep, md, out_dir)
    _monitoring(rep, md, out_dir)
    _external(rep, md, out_dir)
    _release(rep, md, out_dir)
    _config(rep, md, out_dir)
    _architecture(rep, md, out_dir)
    _operations(rep, md, out_dir)
    _portal(rep, md, out_dir)
    return rep


BATCH_AREA = "배치 작업 명세서"
_BATCH_CHECKS = (("unknownJob", FAIL, "매니페스트가 가리키는 Job 이 없다"), ("noJobArg", FAIL, "Job 을 지정하지 않은 매니페스트"),
                 ("noManifest", WARN, "매니페스트가 없는 Job"), ("envGap", WARN, "일부 환경에만 매니페스트가 있는 Job"),
                 ("envDiff", WARN, "환경마다 스케줄·시간대·동시 실행이 다른 Job"), ("noTimeZone", WARN, "timeZone 이 없는 매니페스트"),
                 ("noGuide", WARN, "이름이 없는 Job (batch/job-guides.json)"),
                 ("guessGuide", WARN, "이름이 추정인 Job (batch/job-guides.json 으로 확정)"), ("staleGuide", WARN, "Job 이 없는 이름 가이드 키"))


def _batch(rep, md, out_dir):
    """배치 작업 명세서 (스펙 0073). 배치가 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import batch as batch_mod
    b = md.get("batch") or {}
    if not b.get("present"):
        return
    now = {j["name"]: batch_mod.signature(j) for j in b["jobs"]}
    man = read_manifest(Path(out_dir) / "batch" / "index.html")
    _diff_items(rep, BATCH_AREA, "배치 작업 명세서", man and man["items"], now)
    for kind, verdict, label in _BATCH_CHECKS:
        xs = [i for i in b["issues"] if i["kind"] == kind]
        rep.add(BATCH_AREA, verdict if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["job"] or "-" for i in xs}), item=kind)


def _terms(rep, md, out_dir):
    """용어사전·비즈니스 에러 코드 정의서 (스펙 0052·0053)."""
    cat, g = md.get("errors") or {}, md.get("glossary") or {}
    codes = cat.get("codes") or []
    if codes:
        _diff_items(rep, "에러 코드", "비즈니스 에러 코드 정의서", (read_manifest(Path(out_dir) / "errors" / "index.html") or {}).get("items"),
                    {c["name"]: c["code"] for c in codes})
        dup = sorted({c["code"] for c in codes if any(i.startswith("같은 코드 값") for i in c["issues"])})
        rep.add("에러 코드", WARN if dup else PASS, "같은 코드 값을 여러 상수가 쓴다 %d건" % len(dup), _names(dup))
        mm = ["%s(%s): %s" % (c["code"], c["name"], "; ".join("HTTP %s·%s API" % (m["status"], len(m["apis"])) for m in c["mismatch"])) for c in codes if c["mismatch"]]
        rep.add("에러 코드", WARN if mm else PASS, "테스트 실제 응답이 정의와 다른 코드 %d건 (최종 응답 기준으로 기록)" % len(mm), "; ".join(mm[:3]))
        unused = [c["name"] for c in codes if not c["sites"] and not c["references"]]
        rep.add("에러 코드", WARN if unused else PASS, "정의만 있고 쓰지 않는 코드 %d건" % len(unused), _names(unused))
        nodef = [c["name"] for c in codes if not c["httpStatus"] or not c["message"]]
        rep.add("에러 코드", WARN if nodef else PASS, "HTTP 상태·메시지를 정의에서 읽지 못한 코드 %d건" % len(nodef), _names(nodef))
        und = [u["name"] for u in cat.get("undefined") or []]
        rep.add("에러 코드", WARN if und else PASS, "오류코드 상수가 아닌 예외 응답 %d종 (라이브러리 공통 코드일 수 있다)" % len(und), _names(und))
        lib = cat.get("library") or []
        if lib:
            rep.add("에러 코드", PASS, "라이브러리 공통 코드 %d종 (값을 읽은 것 %d종)" % (len(lib), sum(1 for x in lib if x.get("code"))),
                    _names([x["name"] for x in lib]))
        # 호출 흐름에서 찾지 못하고 테스트로만 확인한 API 오류 — 공통 처리(권한 인터셉터·세션 확인·공통 예외 처리기), 다른 서비스가
        # 돌려준 오류, 엔진이 아직 따라가지 못하는 호출(정적 도우미 클래스 등)에서 온다.
        # build 가 API명세서 오류 목록에 '테스트 확인' 으로 싣는다. 판정할 결함이 아니라 정보다 (요청자 2026-11-20)
        seen = sorted({"%s:%s" % (a["id"].split(".")[-1], e["name"]) for a in md["apis"] for e in a["errors"] if e.get("observed")})
        rep.add("에러 코드", PASS, "호출 흐름에서 찾지 못하고 테스트로 확인한 API 오류 %d건 (정보: API명세서 오류 목록에 싣는다)" % len(seen),
                _names(seen))
        ver = sum(1 for c in codes if c["verification"] in CODE_VERIFIED)
        rep.add("에러 코드", PASS if ver else NV, "코드까지 테스트로 확인한 오류코드 %d/%d (나머지는 미검증으로 표시)" % (ver, len(codes)))
        only = [c["name"] for c in codes if c["verification"] == "STATUS_ONLY"]
        rep.add("에러 코드", WARN if only else PASS, "HTTP 상태만 확인한 오류코드 %d건 (코드 검증으로 세지 않는다)" % len(only), _names(only))
        failed = sorted({"%s.%s" % (r["test"]["class"], r["test"]["method"]) for c in codes for r in c["tests"]
                         if r["executed"] == "실패" and r.get("test")})
        rep.add("에러 코드", WARN if failed else PASS, "검증 근거 테스트 중 실행에 실패한 것 %d건" % len(failed), _names(failed))
        sites = [s for c in codes for s in c["sites"]]
        rep.add("에러 코드", PASS, "발생 조건을 코드에서 읽은 지점 %d/%d (나머지는 메서드 안에 조건이 없다)"
                % (sum(1 for x in sites if x["conditions"]), len(sites)))
        # 쉬운 설명 가이드 (스펙 0055) — 근거가 맞지 않거나 코드가 바뀐 가이드는 기본 화면에 올리지 않는다
        gs = [(c, (c.get("plain") or {}).get("guide")) for c in codes]
        bad = ["%s: %s" % (c["name"], "; ".join(g["problems"])) for c, g in gs if g and g["problems"]]
        rep.add("에러 코드", WARN if bad else PASS, "근거가 맞지 않거나 낡은 쉬운 설명 가이드 %d건" % len(bad), "; ".join(bad[:3]))
        done = sum(1 for c, g in gs if g and g["status"] == "확정" and not g["problems"])
        rep.add("에러 코드", PASS if done == len(codes) else NV,
                "쉬운 설명을 사람이 검토한 오류 %d/%d (나머지는 상세 발생 조건 확인 필요로 보인다 — errors/error-guides.proposed.json)" % (done, len(codes)))
        sec = ["%s:%s" % (c["name"], x["kind"]) for c in codes for x in c.get("security") or [] if x["level"].startswith("검토")]
        rep.add("에러 코드", WARN if sec else PASS, "인증·권한 오류의 보안 검토 항목 %d건 (의심 — 확정 아님)" % len(sec), _names(sec))
    if not g.get("source"):
        rep.add("용어사전", NV, "용어사전 원본이 없다", "claude_docs/glossary.md")
        return
    terms = g["terms"]
    _diff_items(rep, "용어사전", "용어사전", (read_manifest(Path(out_dir) / "glossary" / "index.html") or {}).get("items"),
                {"%s|%s" % (t["term"], (t["identifiers"] or [""])[0]): t["identifiers"] for t in terms})
    # 불일치 후보를 갈래로 나눈다 (스펙 0056) — 표기 차이·유사어·값 공유는 충돌이 아니다
    real = [c for c in g["conflicts"] if c.get("isConflict")]
    rev = [c for c in g["conflicts"] if c.get("needsReview")]
    rep.add("용어사전", WARN if real else PASS, "뜻이 다른 용어 충돌 %d건 (담당자 검토 대상)" % len(real), _names(sorted({c["key"] for c in real})))
    rep.add("용어사전", WARN if rev else PASS, "표기·이름 검토 항목 %d건 (문맥별 이름·스키마 주석 차이 등)" % len(rev),
            "; ".join("%s %d" % (k, sum(1 for c in rev if c["kind"] == k)) for k in sorted({c["kind"] for c in rev})))
    sd = g.get("staleDecisions") or []
    rep.add("용어사전", WARN if sd else PASS, "낡은 인정 판단 %d건 (이름 묶음이 바뀌었거나 항목이 없어졌다: glossary/term-decisions.json)" % len(sd),
            _names(sd))
    info = [c for c in g["conflicts"] if not c.get("isConflict") and not c.get("needsReview")]
    rep.add("용어사전", PASS, "충돌이 아닌 차이 %d건 (허용된 유사어·표기 차이·코드 요소 공유·사람이 인정한 것 등)" % len(info))
    unc = [t["term"] for t in terms if t.get("category") == "미분류"]
    rep.add("용어사전", WARN if unc else PASS, "분류하지 못한 용어 %d건" % len(unc), _names(unc))
    stale = [t["term"] for t in terms if (t.get("guide") or {}).get("stale")]
    rep.add("용어사전", WARN if stale else PASS, "원문이 바뀌어 다시 검토할 쉬운 설명 %d건" % len(stale), _names(stale))
    nodef = [t["term"] for t in terms if not t["definition"]]
    rep.add("용어사전", WARN if nodef else PASS, "정의(비고) 없는 용어 %d건" % len(nodef), _names(nodef))
    rep.add("용어사전", WARN if g["codeOnly"] else PASS, "코드에만 있는 낱말 %d개 (용어사전 미등록)" % len(g["codeOnly"]),
            _names([x["word"] for x in g["codeOnly"]]))
    names = {c["name"] for c in codes}
    # 비고가 "에러코드 …" 로 시작하는 행의 대문자 식별자는 오류코드 상수여야 한다
    ghost = sorted({i for t in terms if (t["definition"] or "").startswith("에러코드")
                    for i in t["identifiers"] if re.fullmatch(r"[A-Z][A-Z0-9_]{3,}", i) and i not in names})
    rep.add("용어사전", WARN if ghost else PASS, "용어사전의 오류코드 식별자 중 코드에 없는 것 %d건" % len(ghost), _names(ghost))
    linked = sum(1 for t in terms if t["tables"] or t["columns"] or t["apis"])
    rep.add("용어사전", PASS, "코드 사용처를 확인한 표준 용어 %d/%d" % (linked, len(terms)))


def check_keys(checks):
    """검증 항목별 판정 — 이름의 건수는 지워 실행 사이에 같은 항목으로 맞춘다. 개요의 '검증 상태 변경' 재료다 (스펙 0057)."""
    return {re.sub(r"\d+(?:[./]\d+)?", "N", "%s|%s" % (c["area"], c["name"].split(" (")[0])): c["verdict"] for c in checks}


def _schema_history(rep, md):
    """테이블별 스키마 변경 이력 (스펙 0061) — 이력이 지금 구조와 맞는지, 중복이 없는지, 근거가 있는지 본다."""
    sv, res = md.get("_schemaView"), md.get("_schemaRes")
    if not sv or not res:
        return
    A = "스키마 이력"
    events = res["events"]
    ids = [e["id"] for e in events]
    dup = len(ids) - len(set(ids))
    rep.add(A, FAIL if dup else PASS, "변경 이벤트 중복 %d건 (이벤트 %d건)" % (dup, len(events)), item="변경 이벤트 중복")
    reg = set(res["state"]["ids"].values())
    orphan = [e["id"] for e in events if e["tableId"] not in reg]
    rep.add(A, FAIL if orphan else PASS, "테이블 식별자 없는 이벤트 %d건 — 테이블별 분리" % len(orphan), _names(orphan[:6]), item="테이블 식별자 없는 이벤트")
    if res["state"].get("git"):
        snap = res["state"]["snapshot"]
        live = {"%s/%s" % (t["service"], t["name"]) for t in md["tables"]}
        pend = res["pending"]
        miss = sorted(live - set(snap))
        if pend or miss:
            rep.add(A, WARN, "커밋되지 않은 스키마 차이 %d건 — 커밋되면 이력에 기록된다" % len(pend),
                    _names(["%s %s" % (e["table"], e.get("target") or e["type"]) for e in pend[:6]]))
        else:
            rep.add(A, PASS, "이력의 마지막 구조가 지금 schema.sql 과 같다 (테이블 %d개, 기준 %s)" % (len(live), (res["state"]["lastCommit"] or "")[:8]))
        nocommit = [e["id"] for e in events if e["source"] == "git" and not (e.get("commit") or {}).get("sha")]
        rep.add(A, FAIL if nocommit else PASS, "Git 근거 커밋 없는 이벤트 %d건" % len(nocommit), item="Git 근거 커밋 없는 이벤트")
        gone = [e for e in events if e.get("reachable") is False]
        if gone:
            rep.add(A, WARN, "지금 HEAD 이력에 없는 커밋의 이벤트 %d건 — 브랜치가 바뀌었거나 이력이 다시 쓰였다" % len(gone),
                    _names(sorted({(e.get("commit") or {}).get("sha") for e in gone})[:6]))
    else:
        rep.add(A, NV, "Git 이력이 없어 스냅샷끼리 비교한다 — 과거 변경은 복원하지 않았다", "")
    cand = [e for e in events if e.get("renameCandidate")]
    if cand:
        rep.add(A, NV, "이름 변경 후보 %d건 — 근거 DDL 이 없어 삭제+추가로 두었다" % len(cand),
                _names(["%s.%s→%s" % (e["table"], e["renameCandidate"], e["target"]) for e in cand[:6]]))
    linked = sum(1 for e in events if (e.get("verify") or {}).get("migration") == "LINKED")
    rep.add(A, NV, "DB 적용 여부 미검증 — 적용 기록(Flyway 등)을 읽을 수 없다. 같은 변경의 DDL 연결 %d/%d건" % (linked, len(events)), "")


def schema_history_metrics(md):
    res = md.get("_schemaRes")
    if not res:
        return {}
    ev = res["events"]
    return {"schemaEvents": len(ev), "schemaEventsAdded": len(res["added"]), "schemaPending": len(res["pending"]),
            "schemaDdlLinked": sum(1 for e in ev if (e.get("verify") or {}).get("migration") == "LINKED"),
            "schemaRenameCandidates": sum(1 for e in ev if e.get("renameCandidate"))}


CODE_VERIFIED = ("RUNTIME_VERIFIED", "MOCK_VERIFIED", "TEST_ASSERTED")


def terms_metrics(md):
    cat, g = md.get("errors") or {}, md.get("glossary") or {}
    codes, terms = cat.get("codes") or [], g.get("terms") or []
    out = {}
    if codes:
        ver = sum(1 for c in codes if c["verification"] in CODE_VERIFIED)
        sites = [s for c in codes for s in c["sites"]]
        out.update({"errorCodes": len(codes), "errorCodesVerified": ver, "errorVerificationRate": round(ver / len(codes), 4),
                    "errorCodesStatusOnly": sum(1 for c in codes if c["verification"] == "STATUS_ONLY"),
                    "errorCodesMessageChecked": sum(1 for c in codes if (c.get("checks") or {}).get("message")),
                    "errorSites": len(sites), "errorSitesWithCondition": sum(1 for x in sites if x["conditions"]),
                    "errorGuidesConfirmed": sum(1 for c in codes if ((c.get("plain") or {}).get("guide") or {}).get("status") == "확정"),
                    "errorGuidesProposed": sum(1 for c in codes if ((c.get("plain") or {}).get("guide") or {}).get("status") == "검토 전 제안"),
                    "errorSecurityReview": sum(1 for c in codes for x in c.get("security") or [] if x["level"].startswith("검토")),
                    "errorCodesUnused": sum(1 for c in codes if not c["sites"] and not c["references"]),
                    "errorCodesMismatch": sum(1 for c in codes if c["mismatch"]),
                    "errorCodesDuplicated": sum(1 for c in codes if any(i.startswith("같은 코드 값") for i in c["issues"])),
                    "errorUndefined": len(cat.get("undefined") or [])})
    if terms:
        out.update({"glossaryTerms": len(terms), "glossaryLinkedTerms": sum(1 for t in terms if t["tables"] or t["columns"] or t["apis"]),
                    "glossaryConflicts": sum(1 for c in g["conflicts"] if c.get("isConflict")),
                    "glossaryReviewItems": sum(1 for c in g["conflicts"] if c.get("needsReview")),
                    "glossaryDifferences": len(g["conflicts"]), "glossaryCodeOnlyWords": len(g["codeOnly"]),
                    "glossaryUnclassified": sum(1 for t in terms if t.get("category") == "미분류"),
                    "glossaryPlainSummaries": sum(1 for t in terms if t.get("summary") or (t.get("guide") or {}).get("summary")),
                    "glossaryNoDefinition": sum(1 for t in terms if not t["definition"])})
    return out


# 산출물에 남으면 안 되는 값 모양 — 예시는 가려진 뒤에만 문서에 들어간다
LEAK = re.compile(r"eyJ[\w-]{8,}\.[\w-]+\.[\w-]+|[\w.+-]+@(?!example\.)[\w-]+\.(?:com|net|kr|co\.kr|io)\b|\b01[016789]-?\d{3,4}-?\d{4}\b")


def _examples(rep, md, out_dir):
    """테스트 기반 예시의 정합성 (스펙 0050). 테스트가 없거나 낡은 것은 WARN, 민감값이 새면 FAIL 이다."""
    from core.devdocs.api_examples import mismatches
    apis = [a for a in md["apis"] if a.get("examples") is not None]
    if not apis:
        return
    area = "API 예시"
    caps = [a for a in apis if (a["examples"].get("captured"))]
    if not caps:
        rep.add(area, NV, "테스트 실행 캡처가 없다 — 응답 예시는 테스트 단언·DTO 구조뿐이다", "dev-docs test-capture --run")
    stale = [a["id"] for a in caps if a["examples"]["captured"].get("stale")]
    rep.add(area, WARN if stale else PASS, "실행 캡처 뒤 코드·테스트가 바뀐 API %d건 (낡은 예시)" % len(stale), _names(stale))
    none = [a["id"] for a in apis if not a["examples"].get("testCount") and not a["examples"].get("captured") and not a["internal"]]
    # 정보로만 싣는다 — API 마다 테스트를 두라는 규약은 없고, API명세서가 API 마다 "테스트 근거 없음" 을 이미 적는다 (요청자 2026-11-20)
    rep.add(area, PASS, "테스트 근거가 없는 외부 API %d건 (정보: API명세서에 API 마다 표시)" % len(none), _names(none))
    bad = ["%s: %s" % (a["id"], m) for a in apis for m in mismatches(a)]
    rep.add(area, WARN if bad else PASS, "예시와 DTO 불일치 %d건" % len(bad), "; ".join(bad[:5]))
    # 경로가 리터럴로 다 풀렸는데도 맞는 API 가 없는 테스트 호출 — 옛 경로이거나 지운 API 를 부른다
    # 다만 404 를 단언하면 폐기한 표면이 정말 없는지 확인하는 의도된 호출이다 — WARN 에서 빼고 따로 싣는다 (이슈 #371)
    orphans = [o for o in md.get("testOrphans") or [] if "{" not in o["path"]]
    shown = lambda o: "%s %s (%s:%s)" % (o["httpMethod"], o["path"], o["file"].split("/")[-1], o["line"])  # noqa: E731
    lost = [shown(o) for o in orphans if o.get("status") != 404]
    gone = [shown(o) for o in orphans if o.get("status") == 404]
    rep.add(area, WARN if lost else PASS, "어느 API 에도 맞지 않는 테스트 호출 %d건" % len(lost), "; ".join(lost[:5]))
    if gone:
        rep.add(area, PASS, "없는 경로에 404 를 단언하는 테스트 호출 %d건 (폐기 표면 확인)" % len(gone), "; ".join(gone[:5]))
    leaked = []
    for rel in ("api/index.html", "api/test-examples.json"):
        p = Path(out_dir) / rel
        if p.is_file():
            leaked += ["%s: %s" % (rel, m.group(0)[:12] + "…") for m in LEAK.finditer(p.read_text(encoding="utf-8", errors="replace"))]
    rep.add(area, FAIL if leaked else PASS, "민감값 마스킹 (토큰·이메일·전화번호 모양) %s" % ("누출 %d건" % len(leaked) if leaked else "통과"),
            "; ".join(leaked[:3]), item="민감값 마스킹 누출")


def example_metrics(md):
    """예시 근거 지표 — 요청과 응답을 따로 센다. 낡은 캡처는 검증 건수에 넣지 않는다."""
    from core.devdocs.api_examples import response_level, mismatches
    apis = [a for a in md["apis"] if a.get("examples") is not None]
    if not apis:
        return {}
    req = [a["examples"]["request"]["status"] for a in apis]
    res = [response_level(a) for a in apis]
    n = len(apis)
    return {
        "apiTotal": n,
        "apiWithTests": sum(1 for a in apis if a["examples"].get("testCount") or a["examples"].get("captured")),
        "apiNoTests": sum(1 for a in apis if not a["examples"].get("testCount") and not a["examples"].get("captured")),
        "requestRuntime": req.count("RUNTIME_VERIFIED"), "requestFixture": req.count("FIXTURE_BASED"),
        "requestSchemaOnly": req.count("SCHEMA_ONLY"),
        "responseRuntime": res.count("RUNTIME_VERIFIED"), "responseMock": res.count("MOCK_VERIFIED"),
        "responseAsserted": res.count("TEST_ASSERTED"), "responseSchemaOnly": res.count("SCHEMA_ONLY"),
        "exampleDtoMismatch": sum(len(mismatches(a)) for a in apis),
        "staleExamples": sum(1 for a in apis if (a["examples"].get("captured") or {}).get("stale")),
        "requestTestBasedRate": round((req.count("RUNTIME_VERIFIED") + req.count("FIXTURE_BASED")) / n, 4),
        "responseTestBasedRate": round((n - res.count("SCHEMA_ONLY") - res.count("NOT_VERIFIED")) / n, 4),
    }


def metrics(md, rep, fe_given, flows_def, mermaid_results, elapsed):
    """평가 지표 — 측정하지 못한 값은 None (지어내지 않는다)."""
    items = [c for t in md["tables"] for c in t["columns"]] + md["apis"] + md["screens"]
    with_ev = sum(1 for x in items if (x.get("evidence") or {}).get("file") and (x.get("evidence") or {}).get("line"))
    cross = [c for c in rep.checks if c["area"] == "교차 검증"]
    cross_rate = (sum(1 for c in cross if c["verdict"] == PASS) / len(cross)) if cross else None
    statuses = ([c["logicalStatus"] for t in md["tables"] for c in t["columns"]] + [a["authStatus"] for a in md["apis"]] +
                [a.get("titleStatus") for a in md["apis"] if a.get("titleStatus")] +
                [c["status"] for s in md["screens"] for c in s["apis"]])
    confirmed_flows = [f for f in flows_def or [] if f.get("confirmed")]
    seq_ok = [s for s in md["sequences"] if not s["syntax"]["builtin"] and not s["errors"]]

    def doc_rate(area):
        c = [x for x in rep.checks if x["area"] == area and ("코드에 있는데 문서에 없다" in x["name"] or "코드 일치" in x["name"])]
        if not c:
            return None
        if any(x["verdict"] == PASS for x in c):
            return 1.0
        m = re.search(r"(\d+)건", next(x["name"] for x in c if x["verdict"] == FAIL))
        total = {"테이블명세서": len(md["tables"]), "API명세서": len(md["apis"])}.get(area)
        return (total - int(m.group(1))) / total if (m and total) else None
    return {
        "apiDocumentedRate": doc_rate("API명세서"),
        "tableDocumentedRate": doc_rate("테이블명세서"),
        "flowsDefined": len(flows_def or []), "flowsConfirmed": len(confirmed_flows),
        "flowDiagramRate": (len(seq_ok) / len(confirmed_flows)) if confirmed_flows else None,
        "crossCheckPassRate": cross_rate,
        "mermaidPassRate": (sum(1 for v in mermaid_results.values() if v.get("ok")) / len(mermaid_results)) if mermaid_results else None,
        "evidenceRate": (with_ev / len(items)) if items else None,
        "unknownCount": sum(1 for s in statuses if s == UNKNOWN),
        "inferredCount": sum(1 for s in statuses if s == INFERRED),
        "mismatchCount": sum(1 for s in statuses if s == MISMATCH),
        "confirmedCount": sum(1 for s in statuses if s == CONFIRMED),
        "generationFailures": sum(len(s["errors"]) for s in md["sequences"]),
        "durationSec": round(elapsed, 1),
        "tokens": None,
        **example_metrics(md),
        **terms_metrics(md),
        **schema_history_metrics(md),
        "maskingVerdict": next((c["verdict"] for c in rep.checks if c["name"].startswith("민감값 마스킹")), None),
    }


MONITORING_AREA = "로그 및 모니터링 명세서"
_MONITORING_CHECKS = (("noPattern", "공통 lib jar 에서 읽지 못한 레벨 칸 패턴"), ("collectorFields", "앱 레벨 칸과 개수가 다른 수집기 파싱 칸"),
                      ("noMeaning", "뜻이 없는 MDC 키 (monitoring/monitoring-guides.json)"), ("staleMeaning", "lib·패턴에 없는 MDC 키의 뜻"),
                      ("noBaseUrl", "비어 있는 Grafana 주소"), ("depCodeDrift", "HTTP 502·503 업무 코드와 다른 대시보드 Dependency 코드 목록"),
                      ("brokenRef", "내보낸 대시보드에 없는 장애 대응 단계의 패널 참조"),
                      ("feUnresolved", "코드에서 읽지 못한 프론트 Sentry 설정 값"), ("guideShape", "모양이 틀려 싣지 않은 가이드 항목 (monitoring/monitoring-guides.json)"))


def _monitoring(rep, md, out_dir):
    """로그 및 모니터링 명세서 (스펙 0074). lib jar 도 가이드도 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import monitoring
    mo = md.get("monitoring") or {}
    fe_given = (mo.get("frontend") or {}).get("given")
    if not mo.get("present"):
        if not fe_given:
            # 프론트 Sentry 만으로 만든 문서인데 이번에는 프론트를 모른다 — 대조할 재료가 없다고 알린다 (스펙 0120 A8)
            man = read_manifest(Path(out_dir) / "monitoring" / "index.html")
            if man and any(k.startswith("fe:") for k in man["items"]):
                rep.add(MONITORING_AREA, NV, "프론트 오류 수집 — 프론트 저장소 미지정", "build·check 에 --fe 를 준다")
        return
    man = read_manifest(Path(out_dir) / "monitoring" / "index.html")
    doc = man and man["items"]
    if not fe_given:
        # 프론트 저장소를 모르면 프론트 항목은 양쪽 모두 대조하지 않는다 — 문서에만 남은 fe: 항목을 '코드에 없다' 로 보지 않는다 (스펙 0120)
        doc = None if doc is None else {k: v for k, v in doc.items() if not k.startswith("fe:")}
        rep.add(MONITORING_AREA, NV, "프론트 오류 수집 — 프론트 저장소 미지정", "build·check 에 --fe 를 준다")
    _diff_items(rep, MONITORING_AREA, "로그 및 모니터링 명세서", doc, monitoring.signature(mo))
    for kind, label in _MONITORING_CHECKS:
        xs = [i for i in mo["issues"] if i["kind"] == kind]
        rep.add(MONITORING_AREA, WARN if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["target"] for i in xs}))


EXTERNAL_AREA = "외부시스템 연동 명세서"
_EXTERNAL_CHECKS = (("dupDefault", FAIL, "matchIfMissing 기본 구현이 둘 이상인 포트"), ("stubOnly", WARN, "스텁 구현만 있는 포트"),
                    ("liveOnly", WARN, "실연동 구현만 있는 포트"), ("noMode", WARN, "mode 값을 읽지 못한 서비스"),
                    ("orphanHook", WARN, "벤더에 연결되지 않은 웹훅 모양 공개 경로"), ("looseRoute", WARN, "정확 일치·메서드 제한이 아닌 웹훅 라우트"),
                    ("unused", WARN, "지나는 API·Job 이 없는 포트 메서드"), ("noGuide", WARN, "이름이 추정인 벤더 (external/vendor-guides.json 으로 확정)"),
                    ("staleGuide", WARN, "벤더가 없는 이름 가이드 키"))


def _external(rep, md, out_dir):
    """외부시스템 연동 명세서 (스펙 0075). 외부 연동이 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import external as ext
    x = md.get("external") or {}
    if not x.get("present"):
        return
    now = {v["key"]: ext.signature(v) for v in x["vendors"]}
    man = read_manifest(Path(out_dir) / "external" / "index.html")
    _diff_items(rep, EXTERNAL_AREA, "외부시스템 연동 명세서", man and man["items"], now)
    for kind, verdict, label in _EXTERNAL_CHECKS:
        xs = [i for i in x["issues"] if i["kind"] == kind]
        rep.add(EXTERNAL_AREA, verdict if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["vendor"] or "-" for i in xs}), item=kind)
    # 호출 API 링크가 가리키는 항목이 API명세서에 실제로 있는지 (스펙 0075 A6)
    api_ids = {a["id"] for a in md.get("apis") or []}
    linked = {c["api"] for v in x["vendors"] for p in v["ports"] for m in p["methods"] for c in m["callers"]}
    linked |= {c["api"] for v in x["vendors"] for cl in v["clients"] for o in cl["operations"] for c in o.get("callers") or []}
    linked |= {w["api"] for w in x["webhooks"] if w["api"]}
    dangling = linked - api_ids
    rep.add(EXTERNAL_AREA, FAIL if dangling else PASS, "API명세서에 없는 호출 API 링크 %d건" % len(dangling), _names(dangling), item="API명세서에 없는 호출 API 링크")


RELEASE_AREA = "형상관리 및 배포 명세서"
_RELEASE_CHECKS = (("missingManifest", "매니페스트가 없는 서비스·환경"), ("serviceListDrift", "앱 목록과 다른 워크플로 서비스 목록"),
                   ("portDrift", "server.port 와 다른 컨테이너 포트"), ("imageRepo", "워크플로 기준과 다른 매니페스트 이미지 저장소"),
                   ("noReleaseTag", "릴리스 태그가 없는 서비스"), ("unknownBranchPrefix", "규칙 밖 브랜치 접두 (release/release-guides.json)"),
                   ("noGuideField", "비어 있는 가이드 항목 (release/release-guides.json)"))


def _release(rep, md, out_dir):
    """형상관리 및 배포 명세서 (스펙 0076). 워크플로·매니페스트·가이드가 모두 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import release
    r = md.get("release") or {}
    if not r.get("present"):
        return
    man = read_manifest(Path(out_dir) / "release" / "index.html")
    _diff_items(rep, RELEASE_AREA, "형상관리 및 배포 명세서", man and man["items"], release.signature(r))
    for kind, label in _RELEASE_CHECKS:
        xs = [i for i in r["issues"] if i["kind"] == kind]
        rep.add(RELEASE_AREA, WARN if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["target"] for i in xs}))


CONFIG_AREA = "환경설정 명세서"
_CONFIG_CHECKS = (("unresolved", "배포 환경에서 해석되지 않는 ${…} 자리"), ("unusedVault", "읽는 키가 없는 Vault import"),
                  ("unusedEnv", "읽는 키도 용도도 없는 매니페스트 환경 변수 (config/config-guides.json envVars)"),
                  ("literalSecret", "local 밖 프로파일에 평문으로 적힌 비밀 이름 키"),
                  ("noDescription", "주석도 가이드 설명도 없는 프로젝트 설정 키"), ("staleGuide", "없는 키·변수를 가리키는 가이드 항목"))


def _config(rep, md, out_dir):
    """환경설정 명세서 (스펙 0077). 앱 yml 이 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import envconfig
    cf = md.get("config") or {}
    if not cf.get("present"):
        return
    man = read_manifest(Path(out_dir) / "config" / "index.html")
    _diff_items(rep, CONFIG_AREA, "환경설정 명세서", man and man["items"], envconfig.signature(cf))
    for kind, label in _CONFIG_CHECKS:
        xs = [i for i in cf["issues"] if i["kind"] == kind]
        rep.add(CONFIG_AREA, WARN if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["target"] for i in xs}))


ARCHITECTURE_AREA = "소프트웨어 구성도"
_ARCH_CHECKS = (("routeUnresolved", "대상 앱을 정하지 못한 게이트웨이 라우트"), ("uriMissing", "주소 키 없이 다른 서비스를 부르는 앱"),
                ("uriUnused", "호출 없는 다른 서비스 주소 키"), ("noPeople", "사람(액터) 미기재 (architecture/architecture-guides.json)"),
                ("staleGuide", "수집 결과에 없는 가이드 키"), ("noLabel", "선 위 문구가 없는 호출"),
                ("guessLabel", "선 위 문구가 추정인 호출 (architecture-guides.json 의 labels 로 확정)"))


def _architecture(rep, md, out_dir):
    """소프트웨어 구성도 (스펙 0078·0115). 앱 모듈이 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import architecture as arch
    a = md.get("architecture") or {}
    if not a.get("present"):
        return
    man = read_manifest(Path(out_dir) / "architecture" / "index.html")
    _diff_items(rep, ARCHITECTURE_AREA, "소프트웨어 구성도", man and man["items"], arch.signature(a))
    for kind, label in _ARCH_CHECKS:
        xs = [i for i in a["issues"] if i["kind"] == kind]
        rep.add(ARCHITECTURE_AREA, WARN if xs else PASS, "%s %d건" % (label, len(xs)), _names({i["target"] for i in xs}))


_ERD_CHECKS = (("marker-mismatch", FAIL, "[CROSS] 표시와 코드로 확인한 대상 서비스가 다른 관계"),
               ("unverified", WARN, "코드 근거 없는 FK 제약 없는 관계(추정)"),
               ("notice-missing", WARN, "관계 안내(relationNotice)가 없는 erd-guides.json"),
               ("stale-guide", WARN, "지금 테이블·컬럼에 없는 erd-guides.json 키"))


def _erd(rep, md, out_dir):
    """ERD (스펙 0079). 테이블이 없는 프로젝트는 판정하지 않는다."""
    from core.devdocs import erd
    e = md.get("erd") or {}
    if not e.get("present"):
        return
    man = read_manifest(Path(out_dir) / "erd" / "index.html")
    _diff_items(rep, "ERD", "ERD", man and man["items"], erd.signature(md))
    for kind, verdict, label in _ERD_CHECKS:
        xs = [i for i in e["issues"] if i["kind"] == kind]
        rep.add("ERD", verdict if xs else PASS, "%s %d건" % (label, len(xs)),
                "; ".join(i["detail"] if kind == "marker-mismatch" else i["target"] for i in xs[:8]) +
                (" 외 %d건" % (len(xs) - 8) if len(xs) > 8 else ""), item=kind)


OPERATIONS_AREA = "운영 매뉴얼"
PORTAL_AREA = "포털 프로젝트 문서"


def _portal(rep, md, out_dir):
    """포털 프로젝트 문서 (스펙 0121). portal-guides.json 이 없으면 판정하지 않는다."""
    from core.devdocs import portal
    po = md.get("portal") or {}
    if not po.get("present"):
        return
    n, broken = portal.broken_links(out_dir, po.get("docs") or [])
    rep.add(PORTAL_AREA, FAIL if broken else PASS, "프로젝트 문서 링크 %d/%d 이 대상 문서·절에 닿는다" % (n - len(broken), n), _names(set(broken)), item="프로젝트 문서 링크가 대상에 닿지 않는다")
    bad = po.get("issues") or []
    rep.add(PORTAL_AREA, WARN if bad else PASS, "모양이 틀려 싣지 않은 항목 (%s) %d건" % (portal.FILE, len(bad)),
            _names({"%s: %s" % (i["target"], i["detail"]) for i in bad}))


def _operations(rep, md, out_dir):
    """운영 매뉴얼 (스펙 0080). DDL 목록 ↔ docs/ddl, 문서 지도 링크 ↔ 대상 페이지의 절 id, 규칙 원문(플레이북) 유무."""
    from core.devdocs import operations
    op = md.get("operations") or {}
    if not op.get("present"):
        return
    out_dir = Path(out_dir)
    if (op.get("ddl") or {}).get("rows"):
        man = read_manifest(out_dir / "operations" / "db-changes.html")
        _diff_items(rep, OPERATIONS_AREA, "DDL 목록", man and man["items"], operations.signature(op))
    if not ((op.get("playbook") or {}).get("sections")):
        rep.add(OPERATIONS_AREA, NV, "DB 변경 규칙 원문이 없다", "%s 의 B·C 절을 찾지 못했다" % operations.PLAYBOOK)
    try:
        text = (out_dir / "operations" / "index.html").read_text(encoding="utf-8")
    except OSError:
        rep.add(OPERATIONS_AREA, FAIL, "운영 매뉴얼 문서가 없다", "build 로 생성한다")
        return
    broken, n, ids = [], 0, {}
    for src, anc in re.findall(r'data-view="([^"]+)" data-anchor="([^"]*)"', text):
        n += 1
        target = (out_dir / "operations" / src).resolve()
        if target not in ids:
            try:
                ids[target] = set(re.findall(r'\sid="([^"]+)"', target.read_text(encoding="utf-8")))
            except OSError:
                ids[target] = None
        if ids[target] is None or (anc and anc not in ids[target]):
            broken.append("%s#%s" % (src, anc) if anc else src)
    rep.add(OPERATIONS_AREA, FAIL if broken else PASS, "문서 지도 링크 %d/%d 이 대상 문서·절에 닿는다" % (n - len(broken), n),
            _names(set(broken)), item="문서 지도 링크가 대상에 닿지 않는다")
