"""API 마다 요청·응답 예시를 고르고 검증 상태를 단다 (스펙 0050).

근거의 우선순위는 다음과 같다. 위에 있는 근거가 있으면 아래 근거로 값을 채우지 않는다.

요청  RUNTIME_VERIFIED  테스트 실행에서 캡처한 요청 (통과한 테스트, 낡지 않음)
      FIXTURE_BASED     e2e 소스, 그다음 백엔드 테스트 소스에 리터럴로 적힌 값
      SCHEMA_ONLY       DTO 타입으로 만든 자리표시
응답  RUNTIME_VERIFIED  실행 캡처 — 이 API 가 부르는 이웃 서비스·벤더 클라이언트를 테스트가 Mock 으로 바꾸지 않았다
      MOCK_VERIFIED     실행 캡처 — 이웃 서비스·벤더 응답은 Mock 이 만들었다
      TEST_ASSERTED     테스트 코드가 단언한 상태 코드·필드만 (전체 응답이 아니다)
      SCHEMA_ONLY       DTO 구조만. 값은 실제 응답이 아니다
캡처 뒤에 컨트롤러·DTO·테스트 파일이 바뀌었으면 그 캡처는 낡음(stale)이고 검증 건수에 세지 않는다.
"""

from core.devdocs import testcap

RUNTIME, MOCK, ASSERTED, FIXTURE, SCHEMA, NONE = (
    "RUNTIME_VERIFIED", "MOCK_VERIFIED", "TEST_ASSERTED", "FIXTURE_BASED", "SCHEMA_ONLY", "NOT_VERIFIED")
LABEL = {RUNTIME: "실행 검증", MOCK: "실행 검증(Mock 의존)", ASSERTED: "테스트 단언", FIXTURE: "테스트 데이터",
         SCHEMA: "DTO 구조만", NONE: "검증 없음"}
MAX_ASSERTED = 6


def _compact(c):
    out = {k: c[k] for k in ("file", "line", "class", "method", "isTest", "status") if k in c}
    out["asserted"] = testcap.mask(c.get("asserted") or {})
    return out


def _pick(calls, n=20):
    """API 예시에 남길 테스트 호출 — n 건으로 자르되, 서로 다른 오류 코드를 단언한 호출은 빠뜨리지 않는다.
    오류코드 정의서의 검증이 이 목록에서 코드 단언을 찾기 때문이다. 순서는 원래 순서다."""
    keep, codes = set(), set()
    for k, c in enumerate(calls):
        code = (c.get("asserted") or {}).get("$.code")
        if code is not None and code not in codes:
            codes.add(code)
            keep.add(k)
    for k in range(len(calls)):
        if len(keep) >= n:
            break
        keep.add(k)
    return [c for k, c in enumerate(calls) if k in keep]


def attach(apis, linked, captured, be):
    """apis 의 각 항목에 `examples` 를 단다. captured 는 api/test-examples.json 내용(없으면 None)."""
    cap_apis = (captured or {}).get("apis") or {}
    for a in apis:
        calls = linked.get(a["id"], [])
        cap = cap_apis.get(a["id"])
        stale = False
        if cap:
            now = testcap.source_digest(be, a, [t["file"] for t in cap.get("tests") or [] if t.get("file")])
            stale = now != cap.get("sourceDigest")
        live = [] if not cap or stale else [e for e in cap.get("examples") or []]
        a["examples"] = {
            "request": _request(a, calls, live),
            "responses": _responses(a, calls, live),
            "tests": [_compact(c) for c in _pick(calls)],
            "testCount": len(calls),
            "captured": None if not cap else {"run": cap.get("run"), "stale": stale, "tests": cap.get("tests") or [],
                                              "staleExamples": len(cap.get("examples") or []) if stale else 0},
        }
    return apis


def _request(a, calls, live):
    for e in live:
        if e["kind"] == "success":
            return {"status": RUNTIME, "from": "capture", "request": e["request"], "test": e["test"]}
    if live:
        return {"status": RUNTIME, "from": "capture", "request": live[0]["request"], "test": live[0]["test"]}
    # e2e 리터럴이 백엔드 테스트 리터럴보다 먼저다 — 게이트웨이를 거친 실제 화면 요청 모양이고, 요청자가 먼저 고른 근거다 (스펙 0045 A10)
    e2e = a.get("e2eExample") or {}
    if e2e.get("literals"):
        return {"status": FIXTURE, "from": "e2e", "test": e2e.get("evidence")}
    # 테스트 소스에 리터럴로 적힌 본문·질의 — 성공을 기대한 호출을 먼저 쓴다
    lit = [c for c in calls if c.get("bodySource") in ("literal", "map") or c.get("query")]
    lit.sort(key=lambda c: (not (isinstance(c.get("status"), int) and 200 <= c["status"] < 300), c["file"], c["line"]))
    if lit:
        c = lit[0]
        # 테스트 리터럴에도 이메일·전화번호 모양 시드가 있다 — 캡처와 같은 규칙으로 가린다
        return {"status": FIXTURE, "from": "test", "request": {"method": c["httpMethod"], "uri": c["path"],
                                                               "query": testcap.mask(c.get("query")),
                                                               "headers": {h: "<값>" for h in c.get("headers") or []},
                                                               "body": testcap.mask(c.get("body"))},
                "test": {"class": c["class"], "method": c["method"], "file": c["file"], "line": c["line"]}}
    return {"status": SCHEMA, "from": "schema"}


def _responses(a, calls, live):
    out = []
    seen = set()
    for e in live:
        out.append({"kind": e["kind"], "status": e["status"], "code": e.get("code"), "verification": e["verification"],
                    "scope": "full", "body": e["response"]["body"], "contentType": e["response"].get("contentType"),
                    "mocks": e.get("mocks") or [], "test": e["test"]})
        seen.add((e["status"], e.get("code") if e["kind"] == "error" else None))
    # 실행 캡처가 없는 상태·오류 코드는 테스트 단언으로 보탠다. 단언한 필드만 근거다
    asserted = []
    for c in calls:
        st = c.get("status")
        if not isinstance(st, int):
            continue
        code = (c.get("asserted") or {}).get("$.code")
        kind = "success" if 200 <= st < 300 else "error"
        key = (st, code if kind == "error" else None)
        if key in seen:
            continue
        seen.add(key)
        asserted.append({"kind": kind, "status": st, "code": code, "verification": ASSERTED, "scope": "partial",
                         "fields": testcap.mask(c.get("asserted") or {}), "test": {"class": c["class"], "method": c["method"],
                                                                     "file": c["file"], "line": c["line"]}})
    asserted.sort(key=lambda r: (r["kind"] != "success", -len(r["fields"]), r["status"]))
    out += asserted[:MAX_ASSERTED]
    if not any(r["kind"] == "success" for r in out):
        out.insert(0, {"kind": "success", "status": 200, "verification": SCHEMA, "scope": "schema"})
    out.sort(key=lambda r: (r["kind"] != "success", r["status"]))
    return out


def response_level(a):
    """API 의 응답 근거 수준 — 가장 강한 근거 하나."""
    rank = [RUNTIME, MOCK, ASSERTED, SCHEMA]
    vs = [r["verification"] for r in (a.get("examples") or {}).get("responses") or []]
    return next((v for v in rank if v in vs), NONE)


def mismatches(a):
    """예시와 DTO 의 어긋남 — 요청 본문에 DTO 에 없는 키, 응답 data 에 DTO 에 없는 키."""
    ex = a.get("examples") or {}
    out = []
    body = ((ex.get("request") or {}).get("request") or {}).get("body")
    fields = {f.get("wireName") or f["name"] for f in (a["params"].get("body") or {}).get("fields") or []}
    if isinstance(body, dict) and fields:
        extra = sorted(k for k in body if k not in {x.split(".")[0].split("[")[0] for x in fields})
        if extra:
            out.append("요청 본문에 DTO 에 없는 키: %s" % ", ".join(extra[:5]))
    rfields = {f["name"].split(".")[0].split("[")[0] for f in a["response"].get("fields") or []}
    for r in ex.get("responses") or []:
        if r.get("scope") != "full" or r["kind"] != "success" or not rfields:
            continue
        data = r.get("body")
        if a["response"].get("enveloped") and isinstance(data, dict):
            data = data.get("data")
        if isinstance(data, list):
            data = data[0] if data else None
        if isinstance(data, dict):
            extra = sorted(k for k in data if k not in rfields)
            if extra and not a["response"].get("many"):
                out.append("응답 data 에 DTO 에 없는 키: %s" % ", ".join(extra[:5]))
    return out
