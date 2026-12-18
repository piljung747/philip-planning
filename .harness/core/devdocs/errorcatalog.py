"""비즈니스 에러 코드 정의서 — 오류코드 정의·발생 지점·관련 API·테스트 검증을 한 곳에 모은다 (스펙 0052).

새로 정의하지 않는다. 분석기가 읽은 오류코드 상수(코드·HTTP 상태·메시지)를 기준으로, 서비스 코드의 모든 `throw new …Exception(…)`
지점과 그 직전 조건문, 그 오류가 나갈 수 있는 API(호출 체인), 테스트 단언(`$.code`)과 실행 캡처의 실제 응답을 붙인다.
공통 예외 처리기가 저장소 밖 라이브러리에 있으면 최종 응답 규칙은 테스트 응답으로만 확인한다.
"""

import json
import re
from pathlib import Path

from core.devdocs import errorcond
from core.devdocs.model import CONFIRMED, UNKNOWN, ev, line_of, match_close

RUNTIME, MOCK, ASSERTED, NONE = "RUNTIME_VERIFIED", "MOCK_VERIFIED", "TEST_ASSERTED", "NOT_VERIFIED"


def collect_sites(backend, codes):
    """오류코드별 발생 지점 — 직접 던지는 곳(throw)과 오류코드를 고르기만 하는 곳(indirect).

    지점마다 바깥 블록에서 모은 조건(코드 원문과 한국어), 근처 주석, 감사·로그 호출을 붙인다."""
    sites = {}
    qual = re.compile(r"\b(?:\w*ErrorCodes?\.)([A-Z][A-Z0-9_]{2,})\b")
    for t in backend.ix.types:
        if "/src/main/" not in t.file:
            continue
        lines = t.raw.split("\n")
        for m in t.methods:
            if not m.get("body"):
                continue
            a, b = m["body"]
            spans = []
            for em in re.finditer(r"new\s+(\w*Exception)\s*\(", t.code[a:b]):
                open_at = a + em.end() - 1
                close_at = match_close(t.code, open_at)
                if close_at < 0:
                    continue
                spans.append((a + em.start(), close_at))
                args = t.raw[open_at + 1:close_at]
                names = [n for n in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", args) if n in codes]
                if not names and "Biz" in em.group(1):
                    names = [n for n in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", args) if n not in ("TRUE", "FALSE")][:1]
                for n in dict.fromkeys(names):
                    sites.setdefault(n, []).append(_site(t, m, lines, a + em.start(), n, "throw", em.group(1), (open_at + 1, close_at)))
            # 오류코드를 고르는 곳 — 던지는 식 밖에서 상수를 쓰면 그 문장(return·대입·삼항)을 조건과 함께 남긴다
            for qm in qual.finditer(t.code[a:b]):
                pos = a + qm.start()
                n = t.raw[a + qm.start(1):a + qm.end(1)]
                if n not in codes or any(x <= pos <= y for x, y in spans):
                    continue
                end = t.code.find(";", pos)
                st = errorcond._boundary_back(t.code, pos, a - 1)
                sites.setdefault(n, []).append(_site(t, m, lines, pos, n, "indirect", None, (st + 1, end if end > 0 else pos)))
    return sites


def _callers(t, m):
    """오류코드를 고르는 메서드를 같은 클래스에서 부르는 곳과 그 조건."""
    out = []
    for mm in t.methods:
        if mm is m or not mm.get("body"):
            continue
        a, b = mm["body"]
        for cm in re.finditer(r"(?<![.\w])%s\s*\(" % re.escape(m["name"]), t.code[a:b]):
            parts = errorcond.trace(t, mm, a + cm.start(), m["name"])
            out.append({"method": mm["name"], "condition": errorcond.sentence(parts),
                        "conditionCode": " → ".join(p["code"] for p in parts) or None,
                        "evidence": ev(t.file, line_of(t.raw, a + cm.start()), "%s.%s" % (t.name, mm["name"]))})
    return out[:5]


AUDIT = re.compile(r"\b(audit\w*|log\.(?:warn|info|error))\s*\(")


def _site(t, m, lines, pos, name, kind, exception, args_span):
    parts = errorcond.trace(t, m, pos, name, args_span)
    line = line_of(t.raw, pos)
    head = errorcond.stmt_line(t, m, pos)
    # 지점 바로 위·조건 머리 위·메서드 위의 주석 — 코드에 적힌 정책 설명이다. 줄 번호로 중복을 지운다
    notes = {}
    for ln in [head, line] + [x[k] for x in parts for k in ("line", "switchLine") if x.get(k)] + [m["line"]]:
        for k, c in errorcond.comments_above(lines, ln, 6):
            notes.setdefault(k, c)
    # 같은 블록 안, 지점 앞의 감사·로그 호출 — 개발자가 원인을 찾을 기록이다. 안쪽 형제 블록의 호출은 뺀다
    blk = errorcond.enclosing_open(t.code, pos, m["body"][0] - 1)
    traces = []
    for am in AUDIT.finditer(t.code, blk, pos):
        between = t.code[blk + 1:am.start()]
        if between.count("{") != between.count("}"):
            continue
        close = match_close(t.code, am.end() - 1)
        if close > 0:
            traces.append({"call": re.sub(r"\s+", " ", t.raw[am.start():close + 1])[:160], "evidence": ev(t.file, line_of(t.raw, am.start()))})
    stmt = re.sub(r"\s+", " ", t.raw[args_span[0]:args_span[1]]).strip()[:200] if kind == "indirect" else None
    return {"service": t.module, "owner": t.name, "method": m["name"], "kind": kind, "exception": exception,
            "conditions": parts, "condition": errorcond.sentence(parts),
            "conditionCode": " → ".join(p["code"] for p in parts) or None,
            "constants": errorcond.constants_in(parts), "statement": stmt,
            "comments": [{"text": c, "evidence": ev(t.file, ln)} for ln, c in sorted(notes.items())],
            "callers": _callers(t, m) if kind == "indirect" else [],
            "traces": traces[-3:], "methodLine": m["line"], "file": t.file,
            "evidence": ev(t.file, line, "%s.%s" % (t.name, m["name"]))}


def _band(raw_lines, line):
    # 정의 줄 또는 그다음 두 줄 — 상수명과 값이 줄을 나눠 적힌다
    text = " ".join(raw_lines[line - 1:line + 2]) if 0 < line <= len(raw_lines) else ""
    m = re.search(r"code\(\s*(\w+?)_UPPER_CODE", text)
    return m.group(1) if m else None


def error_of_response(by_code, r):
    """테스트가 확인한 오류 응답 → 오류 상수. 코드 값이 같은 다른 오류(라이브러리 입력값 오류 900002 와 409 중복 등)를
    섞지 않게, 메시지를 확인했으면 메시지로, 아니면 HTTP 상태까지 정의와 같은 상수만 고른다. 없으면 None."""
    cands = by_code.get(str(r.get("code"))) or []
    body = r.get("body") if isinstance(r.get("body"), dict) else {}
    msg = body.get("message") or (r.get("fields") or {}).get("$.message")
    for c in cands:
        if msg:
            if same_message(c.get("message"), msg):
                return c
        elif isinstance(r.get("status"), int) and c.get("httpStatus") == r["status"]:
            return c
    return None


def add_observed_errors(apis, error_codes):
    """테스트로 그 API 의 응답임을 확인했지만 호출 흐름에서 찾지 못한 오류를 API 오류 목록에 싣는다 — 권한 인터셉터·
    세션 확인·공통 예외 처리기, 다른 서비스가 돌려준 오류, 엔진이 따라가지 못하는 호출(정적 도우미 클래스 등)에서 난다.
    `observed` 로 표시하고 근거는 그 테스트다."""
    by_code = {}
    for c in error_codes:
        if c.get("code"):
            by_code.setdefault(str(c["code"]), []).append(c)
    for a in apis:
        listed = {e["name"] for e in a["errors"]}
        added = False
        for r in (a.get("examples") or {}).get("responses") or []:
            if r.get("kind") != "error" or not r.get("code"):
                continue
            c = error_of_response(by_code, r)
            if not c or c["name"] in listed:
                continue
            t = r.get("test") or {}
            a["errors"].append({"name": c["name"], "code": c["code"], "message": c.get("message"),
                                "httpStatus": c.get("httpStatus"), "status": CONFIRMED, "library": bool(c.get("library")),
                                "observed": True, "evidence": ev(t.get("file"), t.get("line"))})
            listed.add(c["name"])
            added = True
        if added:
            a["errors"].sort(key=lambda e: e["name"])


def same_message(defined, actual):
    """정의 메시지의 {n}·%s 자리표시는 아무 값이나 받는다 — 서식을 채운 실제 응답을 불일치로 보지 않는다."""
    if not defined or not actual:
        return True
    pat = re.escape(defined)
    pat = re.sub(r"\\{[^}]*\\}|%[sd]", ".+", pat)
    return re.fullmatch(pat, actual, re.S) is not None


STATUS_ONLY = "STATUS_ONLY"
RANK = [RUNTIME, MOCK, ASSERTED, STATUS_ONLY, NONE]
AUTHISH = re.compile(r"CREDENTIAL|LOGIN|PASSWORD|LOCK|TOKEN|SESSION|AUTH|OTP|PERMISSION|FORBIDDEN|UNAUTHORI|ACCOUNT|DENIED")
STATE = re.compile(r"LOCK|INACTIVE|DORMAN|SUSPEND|WITHDRAW|DELETED")
NOTFOUND = re.compile(r"NOT_REGISTERED|UNREGISTERED|NOT_FOUND|NOT_EXIST")
PWWRONG = re.compile(r"PASSWORD_MISMATCH|PASSWORD.*(?:FAIL|WRONG)|MISMATCHED|!\s*\w*(?:passwordEncoder|encoder)\.matches")
INTERNAL = re.compile(r"Exception|NullPointer|StackTrace|\bSQL\b|\.java\b|\bcom\.\w+\.|\bselect\s+\w|\binsert\s+into|\btable\b|\bDB\b|서버 내부", re.I)
EXISTENCE = re.compile(r"(?:존재하지 않는|등록되지 않은|가입되지 않은|(?<!수 )없는)\s*(?:아이디|계정|회원|이메일)")


def build(be, backend, md, glossary_rows=None, guides=None):
    be = Path(be)
    codes = backend.error_codes
    raw_cache = {}

    def lines_of(rel):
        if rel not in raw_cache:
            try:
                raw_cache[rel] = (be / rel).read_text(encoding="utf-8", errors="replace").split("\n")
            except OSError:
                raw_cache[rel] = []
        return raw_cache[rel]

    # 발생 지점 — 서비스·공통 모듈의 모든 메서드에서 (API 체인에서 닿지 않는 배치·내부 경로 포함)
    sites = collect_sites(backend, codes)
    # 직접 throw 하지 않아도 상수를 참조하는 곳 — 변수로 넘겨 던지는 경우를 '미사용' 으로 오판하지 않으려는 것이다
    refs = {}
    for t in backend.ix.types:
        if "/src/main/" not in t.file:
            continue
        for name in set(re.findall(r"\b(?:\w*ErrorCodes\.)?([A-Z][A-Z0-9_]{2,})\b", t.code)) & set(codes):
            if codes[name]["evidence"]["file"] != t.file:
                refs.setdefault(name, []).append(t.file)
    apis = {a["id"]: a for a in md["apis"]}
    by_api = {}
    for a in md["apis"]:
        for e in a["errors"]:
            by_api.setdefault(e["name"], []).append(a["id"])
    throws_at, reaches = _flows(md["apis"])
    handlers = _handlers(backend)
    static_by, runtime_by, ran = _test_index(md["apis"])
    gl = {}
    for r in glossary_rows or []:
        for ph in re.findall(r"`([A-Z][A-Z0-9_]{2,})`", r["phys"]):
            gl.setdefault(ph, r)
    docs = _doc_index(be)
    modules = _gradle_modules(be)
    by_code = {}
    for e in codes.values():
        if e.get("code"):
            by_code.setdefault(e["code"], []).append(e["name"])
    out = []
    for name, e in sorted(codes.items(), key=lambda kv: (kv[1].get("code") or "~", kv[0])):
        ss = sites.get(name, [])
        for s in ss:
            key = (s["file"], s["evidence"]["line"], name) if s["kind"] == "throw" else (s["owner"], s["method"])
            s["flows"] = (throws_at if s["kind"] == "throw" else reaches).get(key, [])[:3]
            s["handler"] = _handler_for(s, handlers)
        code, http, msg = e.get("code"), e.get("httpStatus"), e.get("message")
        tests = _tests_of(name, code, http, msg, by_api.get(name, []), apis, static_by, runtime_by, ran)
        verification = min((r["level"] for r in tests["rows"]), key=RANK.index, default=NONE)
        issues = []
        if len(by_code.get(code, [])) > 1:
            issues.append("같은 코드 값을 쓰는 상수: %s" % ", ".join(n for n in by_code[code] if n != name))
        if not ss and not refs.get(name):
            issues.append("정의만 있고 던지거나 참조하는 곳이 없다")
        if not http or not msg:
            issues.append("HTTP 상태 또는 메시지가 정의에서 읽히지 않는다")
        # 실제 응답이 정의와 다르면 (상태·메시지) 조합별로 묶는다 — 같은 코드 값을 다른 오류(라이브러리 공통 코드 등)가 쓰는 신호다
        diff = {}
        for r in tests["rows"]:
            if r["kind"] == "runtime" and not (r["statusOk"] and r["messageOk"] is not False):
                diff.setdefault((r["status"], r["message"]), set()).add(r["api"])
        mismatch = []
        for (st, m), ids in sorted(diff.items(), key=lambda kv: -len(kv[1])):
            mismatch.append({"status": st, "message": m, "apis": sorted(ids)})
            issues.append("실제 응답(HTTP %s · \"%s\")이 정의(HTTP %s · \"%s\")와 다르다 — API %d개. 같은 코드 값을 다른 오류가 쓰고 있을 수 있다"
                          % (st, m or "-", http, msg or "-", len(ids)))
        g = gl.get(name)
        # 오류코드를 고르는 메서드까지 닿는 API 도 이 오류가 나는 API 다 (스펙 0055 — 100023 이 '내부 처리' 로 보였다)
        api_ids = sorted(set(by_api.get(name, [])) | {f["api"] for s in ss for f in s["flows"]})
        seen_ids = sorted({r["api"] for r in tests["rows"] if r["level"] != STATUS_ONLY} - set(api_ids))
        out.append({
            "name": name, "code": code, "httpStatus": http, "message": msg,
            "band": _band(lines_of(e["evidence"]["file"]), e["evidence"]["line"]), "class": e.get("class"),
            "services": sorted({s["service"] for s in ss}),
            "title": g["logical"] if g else None, "description": g["note"] if g else None,
            "glossary": {"line": g["line"], "section": g["section"], "term": g["logical"]} if g else None,
            "displayName": g["logical"] if g else derived_name(msg), "nameSource": "용어사전" if g else ("사용자 메시지에서 만든 이름(추정)" if msg else None),
            "summary": _summary(http, msg, ss), "causes": _causes(ss),
            "policies": _policies(ss, docs.get(name, []) + docs.get(str(code), [])),
            "devChecks": _dev_checks(ss, tests["rows"], mismatch, modules),
            "retry": retry_of(http),
            "sites": ss, "references": sorted(set(refs.get(name, [])))[:10], "apis": api_ids,
            "apiRefs": [_api_ref(apis[i], "호출 체인") for i in api_ids if i in apis] + [_api_ref(apis[i], "테스트 응답") for i in seen_ids if i in apis],
            "verification": verification, "checks": tests["checks"], "tests": tests["rows"][:40], "testCount": len(tests["rows"]),
            "issues": sorted(set(issues)), "mismatch": mismatch, "evidence": e["evidence"],
            "status": "MISMATCH" if mismatch else (e.get("status") or CONFIRMED),
        })
    _security(out)
    _plain(out, apis, guides or {}, domains(be), be)
    # 정의되지 않은 오류 — 던지는데 오류코드 상수가 아니다 (라이브러리 공통 코드일 수 있다)
    # 그중 공통 lib 의 표준 오류(StandardErrorType.X 로 던지거나 재정의·jar 에서 값을 읽은 이름)는 라이브러리 공통 코드로 따로 싣는다 (이슈 #371)
    libs = getattr(backend, "library_error_codes", {}) or {}
    qualified = set()
    for t in backend.ix.types:
        if "/src/main/" in t.file and "StandardErrorType" in t.code:
            qualified.update(re.findall(r"\bStandardErrorType\s*\.\s*([A-Z][A-Z0-9_]+)\b", t.code))
    lib_names = (set(libs) | qualified) - set(codes)
    library = []
    for n, s in sorted(sites.items()):
        if n in lib_names:
            e = libs.get(n) or {}
            library.append({"name": n, "code": e.get("code"), "httpStatus": e.get("httpStatus"), "message": e.get("message"),
                            "overriddenBy": e.get("overriddenBy"), "evidence": e.get("evidence"), "sites": s,
                            "apis": sorted(set(by_api.get(n, [])))})
    undefined = [{"name": n, "sites": s, "apis": sorted(set(by_api.get(n, [])))} for n, s in sorted(sites.items())
                 if n not in codes and n not in lib_names]
    # 테스트에서 실제로 받은 코드 중 정의에 없는 값
    known = {str(e.get("code")) for e in codes.values()}
    observed = [{"code": c, "items": [{"api": aid, "status": r["status"], "message": (r.get("body") or {}).get("message") if isinstance(r.get("body"), dict) else None}
                                      for aid, r in v[:5]]}
                for c, v in sorted(runtime_by.items()) if c not in known and re.fullmatch(r"\d{3,}", c)]
    observed += [{"code": c, "items": [{"api": aid, "status": t["status"], "message": None} for aid, t in v[:5]]}
                 for c, v in sorted(static_by.items()) if c not in known and c not in runtime_by]
    return {"codes": out, "undefined": undefined, "library": library, "observedUndefined": observed,
            "handlers": handlers, "classes": sorted({e.get("class") for e in codes.values() if e.get("class")})}


def derived_name(message):
    """에러명이 없을 때 사용자 메시지 첫 문장을 명사형으로 줄인다. 뜻을 더하지 않는다."""
    if not message:
        return None
    first = re.split(r"(?<=[.!?])\s+", message.strip())[0].rstrip(".!? ")
    for a, b in (("입니다", ""), ("습니다", "음"), ("합니다", "함"), ("세요", "세요")):
        if first.endswith(a):
            first = first[:len(first) - len(a)] + b
            break
    first = re.sub(r"\{[^}]*\}", "N", first)
    return first.strip()


def retry_of(http):
    """재시도 가능 여부 — 코드에 재시도 규칙이 없어 HTTP 상태로만 판단한 추정이다."""
    if not isinstance(http, int):
        return {"text": "판단 재료 없음 (HTTP 상태를 읽지 못했다)", "basis": None}
    table = {400: "같은 요청은 다시 보내도 같은 결과다. 입력을 고친 뒤 다시 보낸다",
             401: "같은 자격 증명으로는 다시 실패한다. 자격 증명을 고치거나 다시 로그인한 뒤 보낸다",
             403: "권한이나 계정 상태가 바뀌기 전에는 다시 보내도 같은 결과다",
             404: "대상이 생기기 전에는 다시 보내도 같은 결과다",
             409: "현재 상태가 바뀌기 전에는 다시 보내도 같은 결과다. 상태를 다시 조회한 뒤 판단한다",
             410: "다시 보내도 같은 결과다", 422: "입력을 고친 뒤 다시 보낸다",
             423: "잠금이 풀린 뒤 다시 보낼 수 있다", 429: "시간이 지난 뒤 다시 보낼 수 있다"}
    if http in table:
        text = table[http]
    elif http >= 500:
        text = "일시 장애라면 시간이 지난 뒤 다시 보낼 수 있다. 같은 오류가 이어지면 서버 쪽을 점검한다"
    else:
        text = "HTTP %s 에 맞춘 규칙이 없다" % http
    return {"text": text, "basis": "HTTP %s 로 판단한 추정 — 코드에 재시도 규칙이 없다" % http}


def _summary(http, msg, ss):
    throw = [s for s in ss if s["kind"] == "throw"]
    pick = [s for s in ss if s["kind"] == "indirect"]
    if not ss:
        where = "서비스 코드에서 던지는 곳을 찾지 못했다"
    else:
        owners = sorted({"%s.%s" % (s["owner"], s["method"]) for s in ss})
        where = "%s 가 처리한다 (%s)" % (", ".join(owners[:3]) + (" 외 %d개 메서드" % (len(owners) - 3) if len(owners) > 3 else ""),
                                    ", ".join(x for x in (("던지는 곳 %d" % len(throw)) if throw else "",
                                                         ("코드를 고르는 곳 %d" % len(pick)) if pick else "") if x))
    return "HTTP %s 로 응답하고 사용자에게 \"%s\" 를 보이는 오류다. %s." % (http or "?", msg or "메시지 미확인", where)


def _causes(ss):
    out, seen = [], set()
    for s in ss:
        text = s["condition"] or ("메서드 안에는 조건이 없다 — 이 메서드가 불리면 던진다. 아래 호출 흐름을 본다" if s["kind"] == "throw"
                                  else "메서드 안에는 조건이 없다")
        key = (s["owner"], s["method"], text)
        if key in seen:
            continue
        seen.add(key)
        out.append({"text": text, "where": "%s.%s" % (s["owner"], s["method"]), "kind": s["kind"], "evidence": s["evidence"]})
    return out


def _policies(ss, doc_hits):
    out, seen = [], set()
    for s in ss:
        for c in s["comments"]:
            k = (c["evidence"]["file"], c["evidence"]["line"])
            if k in seen:
                continue
            seen.add(k)
            out.append({"kind": "ADR·규약 예외" if re.search(r"ADR\s*\d|CONVENTION-EXCEPTION", c["text"]) else "코드 주석",
                        "text": c["text"], "evidence": c["evidence"]})
    for d in doc_hits:
        k = (d["evidence"]["file"], d["evidence"]["line"])
        if k not in seen:
            seen.add(k)
            out.append(d)
    return out[:12]


def _dev_checks(ss, rows, mismatch, modules):
    """검증된 절차(테스트로 재현됨)와 제안(코드 근거에서 만든 점검 순서, 실행으로 확인하지 않음)을 나눈다."""
    verified, seen = [], set()
    for r in rows:
        if r["level"] in (RUNTIME, MOCK, ASSERTED) and r.get("test") and (r["test"]["class"], r["test"]["method"]) not in seen:
            seen.add((r["test"]["class"], r["test"]["method"]))
            svc = (r["test"].get("file") or "").split("/")[1] if (r["test"].get("file") or "").startswith("apps/") else None
            mod = modules.get(svc)
            verified.append({"test": r["test"], "executed": r["executed"], "level": r["level"],
                             "command": ("./gradlew %s:test --tests '*%s.%s'" % (mod, r["test"]["class"], r["test"]["method"])) if mod else None})
    suggested = []
    for s in ss[:6]:
        short = "%s:%s" % (s["file"].split("/")[-1], s["evidence"]["line"])
        if s["conditionCode"]:
            suggested.append({"text": "%s 의 조건 `%s` 가 실제 요청에서 참이었는지 확인한다" % (short, s["conditionCode"]), "evidence": s["evidence"]})
        else:
            suggested.append({"text": "%s 를 부른 상위 호출 흐름에서 어떤 분기로 들어왔는지 확인한다" % short, "evidence": s["evidence"]})
        for tr in s["traces"]:
            suggested.append({"text": "같은 분기의 감사·로그 기록 `%s` 로 실제 원인을 가른다" % tr["call"], "evidence": tr["evidence"]})
    if mismatch:
        suggested.append({"text": "테스트 실제 응답이 정의와 다르다. 같은 코드 값을 쓰는 다른 오류(라이브러리 공통 코드 등)가 먼저 응답하는지 확인한다", "evidence": None})
    return {"verified": verified[:6], "suggested": suggested[:10]}


def _api_ref(a, source):
    return {"id": a["id"], "method": a["method"], "path": a["path"], "name": a.get("title") or a["name"],
            "service": a["service"], "source": source}


def _flows(apis):
    """API 호출 트리에서 던지는 지점과 메서드까지의 경로. (파일, 줄, 오류) → 경로들, (타입, 메서드) → 경로들."""
    throws_at, reaches = {}, {}
    for a in apis:
        head = "%s.%s" % (a["controller"], a["handler"])

        def walk(nodes, stack):
            for n in nodes:
                if n["kind"] == "throw":
                    lst = throws_at.setdefault((n["file"], n["line"], n["error"]), [])
                    if len(lst) < 5:
                        lst.append({"api": a["id"], "path": stack})
                elif n.get("children") is not None:
                    here = stack + ["%s.%s" % (n["type"], n["method"])]
                    lst = reaches.setdefault((n["type"], n["method"]), [])
                    if len(lst) < 5:
                        lst.append({"api": a["id"], "path": here})
                    walk(n["children"], here)

        walk(a.get("chain") or [], [head])
    return throws_at, reaches


def _handler_for(s, handlers):
    if s["kind"] != "throw":
        return {"text": "이 코드를 받아 던지는 곳의 예외 처리기를 따른다", "evidence": None}
    for h in handlers:
        if h["service"] == s["service"] and s["exception"] in h["handles"]:
            return {"text": "`%s.%s` 가 `%s` 를 받아 응답한다 — 응답 상태: %s" % (h["class"], h["method"], s["exception"], h["status"]), "evidence": h["evidence"]}
    return {"text": "`%s` — 저장소 밖 공통 처리기(라이브러리)가 응답한다. 최종 응답은 테스트로만 확인한다" % (s["exception"] or "예외"), "evidence": None}


def _test_index(apis):
    """코드 값별 정적 단언·실행 캡처, API 별 실행 결과(통과 여부)."""
    static_by, runtime_by, ran = {}, {}, {}
    for a in apis:
        ex = a.get("examples") or {}
        cap = ex.get("captured") or {}
        ran[a["id"]] = {(t.get("class"), t.get("method")): bool(t.get("ok")) for t in cap.get("tests") or []}
        for t in ex.get("tests") or []:
            c = (t.get("asserted") or {}).get("$.code")
            if c is not None and re.fullmatch(r"\d{3,}", str(c)) and (t.get("status") is None or t["status"] >= 400):
                static_by.setdefault(str(c), []).append((a["id"], t))
        for r in ex.get("responses") or []:
            if r.get("kind") == "error" and r.get("code") and r.get("verification") in (RUNTIME, MOCK):
                runtime_by.setdefault(str(r["code"]), []).append((a["id"], r))
    return static_by, runtime_by, ran


def _executed(ran, api, test):
    if not test:
        return "실행 기록 없음"
    ok = ran.get(api, {}).get((test.get("class"), test.get("method")))
    return "통과" if ok else ("실패" if ok is False else "실행 기록 없음")


def _tests_of(name, code, http, msg, thrown_at, apis, static_by, runtime_by, ran):
    """테스트 근거를 실행 캡처·정적 단언·HTTP 상태만 확인 셋으로 나누고, 여섯 항목을 따로 판정한다."""
    rows = []
    for aid, r in runtime_by.get(str(code), []):
        body = r.get("body") if isinstance(r.get("body"), dict) else {}
        m = body.get("message")
        rows.append({"kind": "runtime", "level": r["verification"], "api": aid, "test": r.get("test"), "executed": "통과",
                     "status": r.get("status"), "statusOk": r.get("status") == http, "codeOk": True,
                     "message": m, "messageOk": None if not m else same_message(msg, m),
                     "body": "전체 응답 캡처" if r.get("scope") == "full" else ("일부" if body else None)})
    for aid, t in static_by.get(str(code), []):
        asserted = t.get("asserted") or {}
        am = asserted.get("$.message")
        others = sorted(k for k in asserted if k not in ("$.code", "$.message"))
        rows.append({"kind": "static", "level": ASSERTED, "api": aid,
                     "test": {"class": t["class"], "method": t["method"], "file": t["file"], "line": t["line"]},
                     "executed": _executed(ran, aid, t), "status": t.get("status"), "statusOk": t.get("status") == http if t.get("status") else None,
                     "codeOk": True, "message": am if isinstance(am, str) else None,
                     "messageOk": None if am is None else (isinstance(am, str) and same_message(msg, am)),
                     "body": ", ".join(others) or None})
    # HTTP 상태만 확인 — 이 코드를 던질 수 있는 API 에서 같은 상태를 기대했지만 코드는 단언하지 않았다. 다른 오류일 수 있어 검증으로 세지 않는다
    for aid in thrown_at:
        a = apis.get(aid) or {}
        for t in (a.get("examples") or {}).get("tests") or []:
            if "$.code" in (t.get("asserted") or {}) or t.get("status") != http or not http:
                continue
            rows.append({"kind": "status", "level": STATUS_ONLY, "api": aid,
                         "test": {"class": t["class"], "method": t["method"], "file": t["file"], "line": t["line"]},
                         "executed": _executed(ran, aid, t), "status": t["status"], "statusOk": True, "codeOk": None,
                         "message": None, "messageOk": None, "body": None})
    real = [r for r in rows if r["kind"] != "status"]
    good_rt = [r for r in real if r["kind"] == "runtime" and r["statusOk"] and r["messageOk"] is not False]
    for r in rows:
        if r["kind"] == "runtime" and r not in good_rt:
            r["level"] = NONE   # 코드 값만 같고 상태·메시지가 다르다 — 이 상수의 오류로 세지 않는다
    checks = {
        "exists": bool(rows),
        "executed": any(r["executed"] == "통과" for r in rows),
        "http": any(r["statusOk"] for r in good_rt) or any(r["kind"] == "static" and r["statusOk"] for r in real),
        "code": bool(good_rt) or any(r["kind"] == "static" for r in real),
        "message": any(r["messageOk"] for r in good_rt) or any(r["kind"] == "static" and r["messageOk"] for r in real),
        "body": any(r["body"] == "전체 응답 캡처" for r in good_rt) or any(r["kind"] == "static" and r["body"] for r in real),
    }
    rows.sort(key=lambda r: (RANK.index(r["level"]), r["api"]))
    return {"rows": rows, "checks": checks}


def _doc_index(be):
    """스펙·ADR 문서에서 오류코드 이름·값이 나온 줄 — 관련 비즈니스 정책의 출처다."""
    out = {}
    root = be / "claude_docs"
    for sub, kind in (("specs", "스펙"), ("decisions", "ADR")):
        for p in sorted((root / sub).glob("*.md")) if (root / sub).is_dir() else []:
            try:
                lines = p.read_text(encoding="utf-8").split("\n")
            except (OSError, UnicodeDecodeError):
                continue
            title = next((l.lstrip("# ").strip() for l in lines if l.startswith("# ")), p.stem)
            rel = p.relative_to(be).as_posix()
            for i, l in enumerate(lines, 1):
                for tok in set(re.findall(r"\b(\d{6}|[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+)\b", l)):
                    lst = out.setdefault(tok, [])
                    if len(lst) < 4 and not any(x["evidence"]["file"] == rel for x in lst):
                        lst.append({"kind": kind, "text": "%s — %s" % (title[:60], re.sub(r"\s+", " ", l.strip())[:160]), "evidence": ev(rel, i)})
    return out


def _gradle_modules(be):
    """settings.gradle 의 include → 서비스 이름별 Gradle 경로. 없으면 테스트 명령을 만들지 않는다."""
    out = {}
    for name in ("settings.gradle", "settings.gradle.kts"):
        p = be / name
        if p.is_file():
            for inc in re.findall(r"""['"](:?[\w.:/-]+)['"]""", p.read_text(encoding="utf-8", errors="replace")):
                mod = inc if inc.startswith(":") else ":" + inc
                out.setdefault(mod.split(":")[-1], mod)
    return out


def _cond_all(s):
    return " / 부르는 곳: ".join([s.get("conditionCode") or ""] + [x.get("conditionCode") or "" for x in s.get("callers") or []])


def _security(entries):
    """인증·권한 오류의 보안 검토 항목 — 코드 근거로 의심만 올리고 확정하지 않는다. 테스트 이름은 근거로 쓰지 않는다."""
    by_api = {}
    for c in entries:
        c["security"] = []
        for s in c["sites"]:
            keys = [f["api"] for f in s.get("flows") or []] or (
                ["%s.%s" % (s["owner"], x["method"]) for x in s.get("callers") or []] or ["%s.%s" % (s["owner"], s["method"])])
            for k in dict.fromkeys(keys):
                by_api.setdefault(k, []).append((c, s))
    for c in entries:
        if not (AUTHISH.search(c["name"]) or c["band"] == "AUTH"):
            continue
        items = c["security"]
        msgs = [c["message"] or ""] + [m["message"] or "" for m in c["mismatch"]]
        for m in msgs:
            if INTERNAL.search(m):
                items.append({"kind": "메시지의 내부 구현 정보", "level": "검토 필요",
                              "detail": "사용자 메시지에 내부 구현을 드러낼 수 있는 낱말이 있다: \"%s\"" % m, "evidence": c["evidence"]})
            if EXISTENCE.search(m):
                items.append({"kind": "계정 존재 노출", "level": "검토 필요",
                              "detail": "사용자 메시지가 계정이 없다는 사실을 알린다: \"%s\"" % m, "evidence": c["evidence"]})
        # 이름이 인증·인가 실패를 직접 말할 때만 본다 — VERIFICATION_SESSION_EXPIRED·…_PERMISSION_UPDATE_NOT_AVAILABLE 은 업무 상태다
        expect = 401 if re.search(r"CREDENTIAL|UNAUTHENTICATED|UNAUTHORIZED|(?:^|_)TOKEN_(?:EXPIRED|INVALID)|INVALID_TOKEN|"
                                  r"^(?:AUTH_|LOGIN_)?SESSION_EXPIRED$|LOGIN_REQUIRED", c["name"]) else (
            403 if re.search(r"(?:PERMISSION_DENIED|ACCESS_DENIED|FORBIDDEN)$", c["name"]) else None)
        if expect and c["httpStatus"] and c["httpStatus"] != expect:
            items.append({"kind": "HTTP 상태와 오류 코드의 일관성", "level": "검토 필요",
                          "detail": "이름(%s)으로는 HTTP %s 가 어울리지만 정의는 HTTP %s 다" % (c["name"], expect, c["httpStatus"]), "evidence": c["evidence"]})
        for m in c["mismatch"]:
            items.append({"kind": "HTTP 상태와 오류 코드의 일관성", "level": "검토 필요",
                          "detail": "테스트 실제 응답이 HTTP %s 다 (정의 %s, API %d개)" % (m["status"], c["httpStatus"], len(m["apis"])), "evidence": c["evidence"]})
        if STATE.search(c["name"]):
            for s in c["sites"]:
                if PWWRONG.search(_cond_all(s)):
                    # 코드에 수용 근거(ADR·CONVENTION-EXCEPTION·수용)가 있으면 사람이 이미 정한 것이라 검토 대상에서 뺀다.
                    # ADR 을 단 주석을 먼저 근거로 보인다 — 결정의 출처가 가장 분명하다
                    accepted = sorted((x["text"] for x in s["comments"] if re.search(r"ADR\s*\d|CONVENTION-EXCEPTION|수용", x["text"])),
                                      key=lambda t: 0 if re.search(r"ADR\s*\d|CONVENTION-EXCEPTION", t) else 1)
                    items.append({"kind": "계정 상태 노출", "level": "수용 (코드에 근거)" if accepted else "검토 필요",
                                  "detail": "비밀번호가 틀린 분기(`%s`)에서도 이 상태 코드로 응답한다. 계정이 있고 이 상태라는 사실이 드러난다%s"
                                            % (_cond_all(s).strip(), (". 근거 주석: " + accepted[0]) if accepted else ""),
                                  "evidence": s["evidence"]})
    # 계정 없음과 비밀번호 불일치 — 같은 API 에서 서로 다른 코드로 갈리면 계정 존재가 드러난다
    for aid, pairs in by_api.items():
        nf = {c["name"] for c, s in pairs if NOTFOUND.search(_cond_all(s)) and (AUTHISH.search(c["name"]) or c["band"] == "AUTH")}
        pw = {c["name"] for c, s in pairs if PWWRONG.search(_cond_all(s)) and not STATE.search(c["name"])}
        if not nf or not pw:
            continue
        shared = nf & pw
        for c, s in pairs:
            if c["name"] not in nf | pw or any(x.get("api") == aid for x in c["security"]):
                continue
            if shared:
                c["security"].append({"kind": "계정 존재 노출", "level": "확인", "api": aid,
                                      "detail": "%s 에서 계정이 없을 때와 비밀번호가 틀릴 때 같은 코드(%s)로 응답한다" % (aid, ", ".join(sorted(shared))),
                                      "evidence": s["evidence"]})
            else:
                c["security"].append({"kind": "계정 존재 노출", "level": "검토 필요", "api": aid,
                                      "detail": "%s 에서 계정이 없을 때(%s)와 비밀번호가 틀릴 때(%s) 응답 코드가 다르다"
                                                % (aid, ", ".join(sorted(nf)), ", ".join(sorted(pw))), "evidence": s["evidence"]})


def _handlers(backend):
    """저장소 안의 예외 처리기 — 어떤 예외를 받아 어떤 상태로 응답하는지. 공통 처리기가 라이브러리면 여기 없다."""
    out = []
    for t in backend.ix.types:
        if not backend.ix.has(t, "RestControllerAdvice", "ControllerAdvice"):
            continue
        for m in t.methods:
            for a in m.get("annotations") or []:
                if a["name"] == "ExceptionHandler":
                    body = t.raw[m["body"][0]:m["body"][1]] if m.get("body") else ""
                    status = "오류코드의 HTTP 상태" if "getHttpStatus()" in body else (
                        (re.search(r"HttpStatus\.(\w+)", body) or [None, "확인 불가"])[1])
                    out.append({"service": t.module, "class": t.name, "method": m["name"], "handles": re.findall(r"(\w+)\.class", a.get("args") or ""),
                                "status": status, "evidence": ev(t.file, m["line"], "%s.%s" % (t.name, m["name"]))})
    return out


# ── 쉬운 설명 (스펙 0055) ─────────────────────────────────────────
# HTTP 상태의 일반적 뜻 — 표준 의미라 코드 밖 지식이지만 오류마다 지어낸 것이 아니다
HTTP_MEANING = {400: "입력값이나 요청 조건이 맞지 않아 거절된 경우", 401: "인증에 실패한 경우",
                403: "권한이나 계정 상태 때문에 거절된 경우", 404: "요청한 대상을 찾지 못한 경우",
                409: "현재 상태와 맞지 않아 처리하지 못한 경우", 410: "더 이상 쓸 수 없는 대상인 경우",
                422: "입력값을 처리할 수 없는 경우", 423: "잠겨 있어 처리하지 못한 경우", 429: "요청이 너무 많아 제한된 경우",
                500: "서버 내부 처리에 실패한 경우", 502: "외부 연동 응답을 받지 못한 경우", 503: "서비스를 잠시 쓸 수 없는 경우",
                504: "외부 연동 응답이 늦어 실패한 경우"}
IMPERATIVE = re.compile(r"[^.!?]*(?:주세요|바랍니다|하십시오|문의|확인해)[^.!?]*[.!?]?")
GUIDE_FIELDS = ("title", "summary", "situations", "userGuide", "opsChecks")


def domains(be):
    """업무 분류 — project.md `## 5.` 표의 대역 번호별 책임 칸 첫머리. 서비스와 다른 축이다."""
    p = Path(be) / "claude_docs" / "project.md"
    out = {}
    if not p.is_file():
        return out
    lines = p.read_text(encoding="utf-8").split("\n")
    head = None
    for i, l in enumerate(lines, 1):
        if not l.startswith("|"):
            head = None if not l.strip() else head
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if "UPPER_CODE" in cells and "책임" in cells:
            head = (cells.index("UPPER_CODE"), cells.index("책임"))
            continue
        if head and len(cells) > max(head) and re.fullmatch(r"\d{3}", cells[head[0]]):
            label = re.split(r"[·(—.,;]| 소유| 에러", re.sub(r"[*`]", "", cells[head[1]]))[0].strip()
            out[cells[head[0]]] = {"label": label or cells[head[0]], "evidence": ev("claude_docs/project.md", i)}
    return out


def code_digest(c):
    """가이드가 쓰인 뒤 코드가 바뀌었는지 — 메시지·상태·발생 조건이 바뀌면 다시 검토한다."""
    import hashlib
    key = json.dumps([c["message"], c["httpStatus"], sorted((s["file"], s["conditionCode"] or "") for s in c["sites"])], ensure_ascii=False)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _plain(entries, apis, guides, doms, be):
    """기본 화면용 쉬운 설명. 엔진은 응답 메시지·HTTP 상태의 뜻·API 이름만 확정으로 쓴다.
    발생 상황·대응의 쉬운 문장은 error-guides.json 에서 받고, 근거 줄이 그 오류의 발생 파일에 있는지 확인한다."""
    for c in entries:
        num = (c["code"] or "")[:3] if re.fullmatch(r"\d{6}", c["code"] or "") else None
        d = doms.get(num) if num else None
        c["domain"] = {"key": num or (c.get("band") or "기타"), "label": d["label"] if d else (c.get("band") or "분류 없음"),
                       "evidence": d["evidence"] if d else None}
        api_refs = [r for r in c["apiRefs"] if r["source"] == "호출 체인"]
        where = "·".join(dict.fromkeys(r["name"] for r in api_refs[:3])) + (" 등" if len(api_refs) > 3 else "")
        meaning = HTTP_MEANING.get(c["httpStatus"], "요청을 처리하지 못한 경우")
        summary = ("%s 요청이 %s입니다." % (where, meaning) if where else "%s 처리 중 %s입니다." % ("내부" if c["sites"] else "이 오류가", meaning))
        situations = []
        for r in api_refs[:3]:
            n = sum(1 for s in c["sites"] for f in s.get("flows") or [] if f["api"] == r["id"])
            situations.append({"text": "%s(%s %s) 요청을 처리할 때 — 코드상 조건 %d가지" % (r["name"], r["method"], r["path"], max(n, 1)), "evidence": None})
        if not api_refs and c["sites"]:
            situations.append({"text": "화면 요청이 아닌 내부 처리(서비스 간 호출·배치 등)에서 — 코드상 조건 %d가지" % len(c["sites"]), "evidence": None})
        imp = [m.group(0).strip() for m in IMPERATIVE.finditer(c["message"] or "") if m.group(0).strip()]
        user = ({"text": " ".join(imp), "source": "응답 메시지"} if imp else
                {"text": c["retry"]["text"], "source": "HTTP 상태로 판단한 추정"})
        ops = []
        reasons = sorted({m for s in c["sites"] for t in s["traces"] for m in re.findall(r'"([A-Z][A-Z0-9_]{2,})"', t["call"])})
        if reasons:
            ops.append({"text": "감사·로그 기록의 사유 값으로 원인을 가릅니다: %s" % ", ".join(reasons[:5]), "evidence": None})
        nver = len(c["devChecks"]["verified"])
        if nver:
            ops.append({"text": "이 오류를 재현하는 테스트가 %d건 있습니다 (개발자 상세)" % nver, "evidence": None})
        if c["mismatch"]:
            ops.append({"text": "테스트 실제 응답이 정의와 다릅니다. 같은 코드 값을 쓰는 다른 오류가 먼저 응답하는지 확인합니다", "evidence": None})
        if any(x["level"].startswith("검토") for x in c.get("security") or []):
            ops.append({"text": "보안 검토 항목이 있습니다 (개발자 상세)", "evidence": None})
        if not ops:
            ops.append({"text": "검증된 점검 절차가 없습니다. 개발자 상세의 발생 위치와 조건을 확인합니다", "evidence": None})
        c["plain"] = {"title": c["displayName"], "titleSource": c["nameSource"], "summary": summary, "summarySource": "응답 메시지·HTTP 상태·API 이름",
                      "situations": situations, "situationsNeedReview": True, "userGuide": user, "opsChecks": ops[:3],
                      "guide": None}
        c["codeDigest"] = code_digest(c)
        g = guides.get(c["name"])
        if g:
            c["plain"]["guide"] = _apply_guide(c, g, be)


def _apply_guide(c, g, be):
    """error-guides.json 한 항목을 검사해 기본 화면에 올린다. 근거가 맞지 않는 문장은 올리지 않는다."""
    files = {s["file"] for s in c["sites"]} | {x["evidence"]["file"] for s in c["sites"] for x in s["comments"]}
    problems = []

    def ok_ev(e):
        if not e:
            return False
        m = re.match(r"^(.+):(\d+)$", str(e))
        if not m or m.group(1) not in files:
            return False
        try:
            n = len((Path(be) / m.group(1)).read_text(encoding="utf-8", errors="replace").split("\n"))
        except OSError:
            return False
        return 0 < int(m.group(2)) <= n

    out = {"status": "확정" if g.get("status") == "확정" and g.get("reviewedBy") else "검토 전 제안",
           "reviewedBy": g.get("reviewedBy"), "stale": bool(g.get("codeDigest")) and g.get("codeDigest") != c["codeDigest"]}
    for k in ("title", "summary"):
        if isinstance(g.get(k), str) and g[k].strip():
            out[k] = g[k].strip()
    for k in ("situations", "opsChecks"):
        items = []
        for x in g.get(k) or []:
            x = x if isinstance(x, dict) else {"text": str(x)}
            if k == "situations" and not ok_ev(x.get("evidence")):
                problems.append("%s 의 근거가 이 오류의 발생 파일·줄이 아니다: %s" % (k, x.get("evidence")))
                continue
            items.append({"text": x.get("text", ""), "evidence": x.get("evidence"), "verified": bool(x.get("verified"))})
        if items:
            out[k] = items[:3]
    if isinstance(g.get("userGuide"), str) and g["userGuide"].strip():
        out["userGuide"] = g["userGuide"].strip()
    if out["stale"]:
        problems.append("가이드를 쓴 뒤 메시지·HTTP 상태·발생 조건이 바뀌었다 (codeDigest 불일치)")
    out["problems"] = problems
    return out


def proposals(entries):
    """가이드가 없거나 낡은 오류 — dev-docs-analyst 가 코드를 읽고 쉬운 문장을 제안할 재료다. 문장은 비워 둔다."""
    out = {}
    for c in entries:
        g = (c.get("plain") or {}).get("guide")
        if g and not g["stale"] and not g["problems"]:
            continue
        out[c["name"]] = {
            "code": c["code"], "httpStatus": c["httpStatus"], "message": c["message"], "codeDigest": c["codeDigest"],
            "apis": ["%s %s %s" % (r["method"], r["path"], r["name"]) for r in c["apiRefs"]],
            "sites": [{"evidence": "%s:%s" % (s["file"], s["evidence"]["line"]), "condition": s["condition"], "conditionCode": s["conditionCode"]}
                      for s in c["sites"][:8]],
            "comments": sorted({x["text"] for s in c["sites"] for x in s["comments"]})[:6],
            "title": None, "summary": None, "situations": [], "userGuide": None, "opsChecks": [], "status": "검토 전 제안"}
    return out
