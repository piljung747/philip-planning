"""백엔드 테스트 코드의 MockMvc 호출 정적 분석 — API 와 테스트를 잇고, 테스트가 단언한 값을 모은다 (스펙 0050).

읽는 것: 요청 빌더 `get|post|put|patch|delete(경로, …)` 와 이어지는 `.param`·`.header`·`.content`,
그리고 `.andExpect(status().isXxx())`·`jsonPath("$.a").value(…)`. 경로는 문자열 리터럴, `static final` 상수
(같은 파일·부모 클래스·static import), 도우미 매개변수로 넘긴 인자, 경로를 돌려주는 한 줄 메서드로만 푼다.
그 밖의 식은 `{식}` 자리표시로 두고 지어내지 않는다.

정적 분석이 확인하는 것은 "테스트가 이 값을 보냈다·기대했다" 까지다. 실제 응답 전체는 실행 캡처(`testcap`)만 안다.
"""

import json
import re
from pathlib import Path

from core.devdocs.e2e_examples import match_api
from core.devdocs.model import line_of, match_close, split_top, strip_java

TEST_GLOBS = ("apps/*/src/test/java/**/*.java", "apps/*/src/integrationTest/java/**/*.java")
VERBS = ("get", "post", "put", "patch", "delete")
STATUS = {"isOk": 200, "isCreated": 201, "isAccepted": 202, "isNoContent": 204, "isBadRequest": 400, "isUnauthorized": 401,
          "isForbidden": 403, "isNotFound": 404, "isMethodNotAllowed": 405, "isConflict": 409, "isGone": 410,
          "isUnprocessableEntity": 422, "isLocked": 423, "isTooManyRequests": 429, "isInternalServerError": 500,
          "isBadGateway": 502, "isServiceUnavailable": 503, "is2xxSuccessful": "2xx", "is4xxClientError": "4xx",
          "is5xxServerError": "5xx"}
PRESENCE = {"exists": "(있음)", "doesNotExist": "(없음)", "isNotEmpty": "(비어 있지 않음)", "isEmpty": "(비어 있음)",
            "isArray": "(배열)", "isNumber": "(숫자)", "isMap": "(객체)", "isString": "(문자열)", "isBoolean": "(불리언)"}
HOLE = object()


def test_files(be):
    seen = []
    for g in TEST_GLOBS:
        seen += sorted(Path(be).glob(g))
    return seen


def _consts(code, raw, known=None):
    """같은 파일의 `static final` 문자열·숫자 상수 (텍스트 블록 포함). known 은 부모 클래스 등에서 이미 푼 상수다."""
    out = {}
    look = dict(known or {})
    for m in re.finditer(r"\bstatic\s+final\s+(?:String|long|int|Long|Integer|var)\s+(\w+)\s*=\s*", code):
        end = code.find(";", m.end())
        if end < 0:
            continue
        rhs = raw[m.end():end].strip()
        v = _lit(rhs, look)
        if v is HOLE and "+" in rhs:
            # BASE + "/x" 처럼 앞서 정의한 상수를 이은 경로 상수
            parts = [_lit(x, look) for x in split_top(rhs, "+")]
            v = HOLE if any(x is HOLE for x in parts) else "".join(str(x) for x in parts)
        if v is not HOLE:
            out[m.group(1)] = look[m.group(1)] = v
    return out


def _lit(expr, consts):
    """리터럴 하나 → 값. 상수 이름도 푼다. 못 풀면 HOLE."""
    e = expr.strip()
    if e.startswith('"""'):
        body = e[3:e.rfind('"""')]
        lines = body.split("\n")[1:] if body.startswith("\n") else body.split("\n")
        ind = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
        return "\n".join(l[ind:] for l in lines).rstrip("\n").rstrip() + ("" if not body.endswith("\n") else "")
    m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', e)
    if m:
        return re.sub(r"\\(.)", lambda k: {"n": "\n", "t": "\t", "r": "\r"}.get(k.group(1), k.group(1)), m.group(1))
    m = re.fullmatch(r"(-?\d+)[lL]?", e)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"-?\d+\.\d+[dDfF]?", e)
    if m:
        return float(e.rstrip("dDfF"))
    if e in ("true", "false"):
        return e == "true"
    if e == "null":
        return None
    # `MnalistErrorCodes.X.getCode()` 처럼 오류 상수에서 값을 꺼내는 것도 같은 상수다
    m = re.fullmatch(r"(?:\w+\.)?([A-Z][A-Z0-9_]*)(?:\s*\.\s*getCode\s*\(\s*\))?", e)
    if m and m.group(1) in consts:
        return consts[m.group(1)]
    return HOLE


def _path(expr, consts):
    """경로 식 → 문자열. 리터럴·상수가 아닌 조각은 {식} 자리표시다."""
    parts = split_top(expr, "+")
    out = ""
    for p in parts:
        v = _lit(p, consts)
        if v is HOLE:
            name = re.sub(r"[^\w]+", "_", p.strip()).strip("_")[:20] or "값"
            out += "{%s}" % name
        else:
            out += str(v)
    return out


def _map_of(expr, consts):
    """`Map.of("k", v, …)` → dict. 값이 리터럴·상수가 아니면 그 칸은 HOLE."""
    m = re.match(r"\s*Map\.of(?:Entries)?\s*\(", expr)
    if not m:
        return None
    close = match_close(expr, m.end() - 1)
    args = split_top(expr[m.end():close], ",") if close > 0 else []
    if len(args) % 2:
        return None
    out = {}
    for k, v in zip(args[::2], args[1::2]):
        kk = _lit(k, consts)
        if not isinstance(kk, str):
            return None
        vv = _map_of(v, consts)
        out[kk] = vv if vv is not None else _lit(v, consts)
    return out


def _body(expr, consts):
    """`.content(…)` 인자 → (본문, 출처). 출처: literal·map·unknown."""
    e = expr.strip()
    w = re.match(r"\s*\w+\.writeValueAs(?:String|Bytes)\s*\(", e)
    if w:
        close = match_close(e, w.end() - 1)
        inner = e[w.end():close] if close > 0 else ""
        m = _map_of(inner, consts)
        if m is not None:
            return m, "map"
        v = _lit(inner, consts)
        return (None, "unknown") if v is HOLE else (v, "literal")
    v = _lit(e, consts)
    if isinstance(v, str):
        try:
            return json.loads(v), "literal"
        except ValueError:
            return v, "literal"
    return None, "unknown"


def _enclosing(code, raw, pos):
    """호출을 담은 메서드 이름·@Test 여부·본문 끝 위치."""
    best = None
    for m in re.finditer(r"\b(?:void|MvcResult|ResultActions|String|[A-Z]\w*)\s+(\w+)\s*\([^;{]*\)\s*(?:throws[^{]*)?\{", code[:pos]):
        best = m
    if not best:
        return None, False, len(code)
    head = code[max(0, best.start() - 300):best.start()]
    end = match_close(code, best.end() - 1, "{", "}")
    return best.group(1), bool(re.search(r"@(?:Test|ParameterizedTest|RepeatedTest)\b", head)), end if end > 0 else len(code)


def _index(be, svc):
    return {p.stem: p for p in sorted((Path(be) / "apps" / svc / "src").glob("*/java/**/*.java"))}


def _inherited(code, path, index, depth=0):
    """부모 테스트 클래스(같은 서비스 테스트 트리)의 상수 — 경로 상수를 TestBase 에 두는 관례가 흔하다."""
    m = re.search(r"\bclass\s+%s\b[^{]*?\bextends\s+([\w.]+)" % re.escape(path.stem), code)
    if not m or depth > 3:
        return {}
    parent = index.get(m.group(1).split(".")[-1])
    if parent is None:
        return {}
    try:
        praw = parent.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    pcode = strip_java(praw)
    out = _inherited(pcode, parent, index, depth + 1)
    out.update(_consts(pcode, praw, out))
    return out


def _expects(chain, consts):
    status, asserted = None, {}
    for m in re.finditer(r"status\(\)\.(\w+)\(([^()]*)\)", chain):
        name, arg = m.group(1), m.group(2).strip()
        if name == "is":
            v = _lit(arg, consts)
            status = v if isinstance(v, int) else status
        elif name in STATUS:
            status = STATUS[name]
    for m in re.finditer(r'jsonPath\(\s*"([^"]+)"\s*\)\s*\.\s*(\w+)\s*\(', chain):
        path, kind = m.group(1), m.group(2)
        if kind == "value":
            close = match_close(chain, m.end() - 1)
            v = _lit(chain[m.end():close], consts) if close > 0 else HOLE
            asserted[path] = "(식)" if v is HOLE else v
        elif kind in PRESENCE:
            asserted[path] = PRESENCE[kind]
    return status, asserted


KEYWORDS = {"if", "for", "while", "switch", "catch", "synchronized", "try", "return", "new"}
# 정적 가져오기(`get(…)`)와 전체 이름(`org.…MockMvcRequestBuilders.get(…)`, 줄을 나눈 것 포함) 둘 다 요청 빌더다
BUILDER = re.compile(r"(?:\bMockMvcRequestBuilders\s*\.\s*|(?<![\w.]))(%s)\s*\(" % "|".join(VERBS))
DEPTH = 4   # 경로를 매개변수로 넘기는 도우미를 거슬러 올라가는 최대 단계


def _args(code, raw, open_pos):
    """code[open_pos] 이 '(' 인 호출의 인자 → [(원문, 시작 오프셋)]. 구조는 code(문자열을 지운 본문)에서, 값은 raw 에서 읽는다."""
    close = match_close(code, open_pos)
    if close < 0:
        return None, -1
    out, depth, cur = [], 0, open_pos + 1
    for k in range(open_pos + 1, close):
        ch = code[k]
        if ch in "(<{[":
            depth += 1
        elif ch in ")>}]":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append((raw[cur:k], cur))
            cur = k + 1
    if raw[cur:close].strip():
        out.append((raw[cur:close], cur))
    return out, close


class _File:
    """테스트 파일 하나 — 원문·주석 지운 본문·상수·메서드 정의."""

    def __init__(self, path, rel, raw, consts):
        self.path, self.rel, self.raw, self.code, self.consts = path, rel, raw, strip_java(raw), consts
        self.methods = []   # (이름, 매개변수 이름 목록, 정의 시작, 본문 끝)
        for m in re.finditer(r"\b(\w+)\s*\(([^;{()]*)\)\s*(?:throws[^{]*)?\{", self.code):
            if m.group(1) in KEYWORDS:
                continue
            end = match_close(self.code, m.end() - 1, "{", "}")
            names = [x.strip().split()[-1].lstrip(".") for x in m.group(2).split(",") if x.strip()]
            self.methods.append((m.group(1), names, m.start(), end if end > 0 else len(self.code)))

    def method_at(self, pos):
        """pos 를 담은 가장 안쪽 메서드."""
        best = None
        for meth in self.methods:
            if meth[2] <= pos <= meth[3] and (best is None or meth[2] > best[2]):
                best = meth
        return best


class _Service:
    """한 서비스의 테스트 파일 묶음 — 도우미 메서드를 파일 너머로 따라가는 데 쓴다."""

    def __init__(self, files):
        self.files = files
        self._calls = {}
        self._req = {}

    def call_sites(self, name, owner):
        """name(…) 을 부르는 자리 — owner 파일과, owner 클래스 이름을 언급하는 파일(상속·지원 클래스 사용)에서만 찾는다."""
        key = (name, owner.rel)
        if key not in self._calls:
            out = []
            for f in self.files:
                if f is not owner and not re.search(r"\b%s\b" % re.escape(owner.path.stem), f.code):
                    continue
                for cm in re.finditer(r"(?<![\w])%s\s*\(" % re.escape(name), f.code):
                    # `support.adminGet(…)` 처럼 변수에 단 호출은 받고, `…).header(…)` 같은 연쇄 호출의 메서드는 뺀다
                    before = f.code[max(0, cm.start() - 200):cm.start()].rstrip()
                    if before.endswith(".") and not re.search(r"(?<![\w.])[a-z]\w*$", before[:-1].rstrip()):
                        continue
                    args, close = _args(f.code, f.raw, cm.end() - 1)
                    # 정의 자리(`… name(String path, …) {`)는 부르는 자리가 아니다
                    if args is None or re.match(r"\s*(?:throws[^{;]*)?\{", f.code[close + 1:close + 200]):
                        continue
                    out.append((f, cm.start(), args))
            self._calls[key] = out
        return self._calls[key]

    def is_request(self, name):
        """새 요청을 만드는 메서드인가 — 빌더 동사이거나, 본문에 빌더가 있는 도우미. 받은 요청을 보내고 단언만 하는
        `expectCode(request, …)` 같은 단언 도우미는 아니다."""
        if name in VERBS:
            return True
        if name not in self._req:
            self._req[name] = any(meth == name and BUILDER.search(f.code, start, end)
                                  for f in self.files for meth, _, start, end in f.methods)
        return self._req[name]

    def returning(self, name, caller, argc):
        """`name(…) { return 식; }` 처럼 경로를 돌려주는 한 줄 메서드 → (파일, 식, 매개변수).

        같은 이름의 private 도우미가 파일마다 따로 있는 일이 흔해서, 부른 파일의 정의를 먼저 보고 인자 수가 맞는 것만 고른다."""
        for f in [caller] + [x for x in self.files if x is not caller]:
            for meth, params, start, end in f.methods:
                if meth != name or len(params) != argc:
                    continue
                body = f.code[f.code.find("{", start) + 1:end].strip()
                if body.startswith("return ") and body.count(";") == 1:
                    s = f.code.find("return", start) + len("return")
                    e = f.code.find(";", s)
                    return f, f.raw[s:e], params
        return None


def _stmt(code, pos):
    """pos 를 담은 문장의 (시작, 끝) — 앞의 `;`·`{`·`}` 다음부터 뒤의 `;` 까지."""
    start = max(code.rfind(";", 0, pos), code.rfind("{", 0, pos), code.rfind("}", 0, pos)) + 1
    end = code.find(";", pos)
    return start, (end if end > 0 else len(code))


def _climb(f, pos, svc, depth=0):
    """요청을 실제로 보내고 단언하는 자리 [(파일, 위치)]. 빌더나 그 실행 결과가 `return …;` 으로 돌려지는 도우미 안에
    있으면 그 도우미를 부르는 자리로 거슬러 올라간다 — 단언은 대개 부르는 자리에 있다. 부르는 자리가 없으면 제자리다."""
    start, end = _stmt(f.code, pos)
    stmt = f.code[start:end]
    if depth >= DEPTH or not stmt.lstrip().startswith("return"):
        return [(f, pos)]
    meth = f.method_at(pos)
    sites = svc.call_sites(meth[0], f) if meth else []
    out = []
    for cf, cpos, _ in sites:
        out += _climb(cf, cpos, svc, depth + 1)
    return out or [(f, pos)]


def _assert_helper(svc, name, caller, argc):
    """`void expectCode(… request, int status, String code) { mvc.perform(request).andExpect(status().is(status))
    .andExpect(jsonPath("$.code").value(code)); }` 처럼 매개변수로 단언하는 도우미 → (상태 인자 자리, 코드 인자 자리)."""
    for f in [caller] + [x for x in svc.files if x is not caller]:
        for meth, params, start, end in f.methods:
            if meth != name or len(params) != argc:
                continue
            body = f.code[start:end]
            sm = re.search(r"status\(\)\s*\.\s*is\(\s*(\w+)\s*\)", body)
            cm = re.search(r'jsonPath\(\s*\S*?\)\s*\.\s*value\(\s*(\w+)\s*\)', f.raw[start:end])
            si = params.index(sm.group(1)) if sm and sm.group(1) in params else None
            ci = params.index(cm.group(1)) if cm and cm.group(1) in params and '"$.code"' in f.raw[start:end] else None
            if si is not None or ci is not None:
                return si, ci
    return None


ASSERTJ_CODE = re.compile(r'assertThat\(\s*(?:\w+\s*\.\s*)?\w*[cC]ode\w*\s*\((?:[^;]*?)\)\s*\)\s*\.\s*isEqualTo\(([^()]*)\)')


def _nested_in_request(af, at, svc):
    """at 의 호출이 같은 문장의 다른 요청(빌더·요청 도우미)의 인자 안에 있는가 — 그러면 그 문장의 단언은 바깥 요청의 것이다.
    예: `perform(passwordUpdate(forcedChangePending(id), pw)).andExpect(…)` 의 forcedChangePending."""
    start, _ = _stmt(af.code, at)
    for om in re.finditer(r"(?<![\w.])(\w+)\s*\(", af.code[start:at]):
        close = match_close(af.code, start + om.end() - 1)
        if close > at and svc.is_request(om.group(1)):
            return True
    return False


def _site_expects(af, at, svc):
    """요청을 보내는 자리의 문장에서 읽는 단언 — `.andExpect(…)`, 단언 도우미의 인자, 그리고 이어지는 AssertJ 코드 단언."""
    start, end = _stmt(af.code, at)
    status, asserted = _expects(af.raw[start:end], af.consts)
    for hm in re.finditer(r"(?<![\w.])([a-z]\w*)\s*\(", af.code[start:end]):
        args, _ = _args(af.code, af.raw, start + hm.end() - 1)
        hit = _assert_helper(svc, hm.group(1), af, len(args or [])) if args else None
        if not hit:
            continue
        si, ci = hit
        if si is not None:
            v = _lit(args[si][0], af.consts)
            status = v if isinstance(v, int) else status
        if ci is not None:
            v = _lit(args[ci][0], af.consts)
            if v is not HOLE:
                asserted.setdefault("$.code", v)
    return status, asserted


def _code_param(f, pos, region):
    """단언한 코드 값이 감싼 메서드의 매개변수면 (메서드 이름, 매개변수 자리). 아니면 None."""
    meth = f.method_at(pos)
    if not meth:
        return None
    for m in list(re.finditer(r'jsonPath\(\s*"\$\.code"\s*\)\s*\.\s*value\(\s*(\w+)\s*\)', region)) + list(ASSERTJ_CODE.finditer(region)):
        name = m.group(1).strip()
        if name in meth[1] and name not in f.consts:
            return meth[0], meth[1].index(name)
    return None


def _eval(expr, f, svc, bind, depth=0):
    """경로 식 → 문자열. `+` 조각마다 푼다: 매개변수 묶음(bind), 경로를 돌려주는 메서드 호출, 리터럴·상수. 못 푼 조각은 {식}."""
    out = ""
    for part in split_top(expr, "+"):
        t = part.strip()
        if t in bind:
            out += bind[t]
            continue
        call = re.fullmatch(r"([a-z]\w*)\s*\((.*)\)", t, re.S)
        if call and call.group(1) not in VERBS and depth < DEPTH:
            cargs = split_top(call.group(2), ",") if call.group(2).strip() else []
            hit = svc.returning(call.group(1), f, len(cargs))
            if hit:
                rf, rexpr, params = hit
                inner = {pn: _eval(a, f, svc, bind, depth + 1) for pn, a in zip(params, cargs)}
                out += _eval(rexpr, rf, svc, inner, depth + 1)
                continue
        out += _path(t, f.consts)
    return out


def _resolve(expr, f, pos, svc, depth=0):
    """요청 빌더의 경로 식 → [(경로, 파일, 위치)]. 경로의 앞 조각이 감싼 메서드의 매개변수면 그 메서드를 부르는 자리로
    거슬러 올라가 인자로 푼다(최대 DEPTH 단계). 위치는 경로 값이 적힌 자리다."""
    parts = split_top(expr, "+")
    head = parts[0].strip() if parts else ""
    meth = f.method_at(pos)
    if meth and re.fullmatch(r"[a-z]\w*", head) and head in meth[1] and head not in f.consts:
        if depth >= DEPTH:
            return []
        i = meth[1].index(head)
        tail = _eval(" + ".join(parts[1:]), f, svc, {}) if len(parts) > 1 else ""
        out = []
        for cf, cpos, args in svc.call_sites(meth[0], f):
            if len(args) > i:
                for v, af, apos in _resolve(args[i][0], cf, cpos, svc, depth + 1):
                    out.append((v + tail, af, apos))
        return out
    v = _eval(expr, f, svc, {})
    return [(v, f, pos)] if v.startswith("/") else []


def analyze(be, apis, error_codes=None):
    """반환: ({API ID: [테스트 호출]}, [API 에 닿지 않는 호출]). 테스트는 자기 서비스의 API 만 부른다고 본다.

    요청 빌더(`get(…)`·`post(…)` 등)를 `.perform(` 괄호 안에서만이 아니라 파일 어디서든 찾는다. 지원 클래스의 도우미
    메서드가 빌더를 만들어 돌려주거나, `withSession(post(…))` 처럼 감싸 넘기거나, 경로를 매개변수로 받아 빌더를 만드는
    테스트가 흔하기 때문이다. 경로가 매개변수면 그 메서드를 부르는 자리의 인자로 풀고(최대 DEPTH 단계), 호출 위치는
    경로 값이 적힌 자리(대개 테스트 메서드)로 남긴다."""
    be = Path(be)
    consts_ec = {e["name"]: e["code"] for e in (error_codes or []) if e.get("code")}
    by_svc = {}
    for a in apis:
        by_svc.setdefault(a["service"], {}).setdefault(a["method"], []).append(a)
    services, svc_index = {}, {}
    for p in test_files(be):
        rel = p.relative_to(be).as_posix()
        svc = rel.split("/")[1]
        try:
            raw = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        code = strip_java(raw)
        if svc not in svc_index:   # setdefault 는 인자를 매번 계산한다 — 서비스 소스 전체 glob 이 테스트 파일마다 돌았다
            svc_index[svc] = _index(be, svc)
        index = svc_index[svc]
        consts = dict(consts_ec)
        consts.update(_imported(code, index))
        consts.update(_inherited(code, p, index))
        consts.update(_consts(code, raw, consts))
        services.setdefault(svc, []).append(_File(p, rel, raw, consts))
    linked, orphans = {}, []
    for svc, files in services.items():
        group = _Service(files)
        for f in files:
            if "MockMvcRequestBuilders" not in f.raw:
                continue
            code, raw, consts = f.code, f.raw, f.consts
            for bm in BUILDER.finditer(code):
                args, bclose = _args(code, raw, bm.end() - 1)
                if not args:
                    continue
                end = code.find(";", bclose)
                end = end if end > 0 else bclose
                rest = raw[bclose + 1:end]
                query, headers, body, source = {}, [], None, None
                for pm in re.finditer(r"\.(?:param|queryParam)\s*\(", rest):
                    pc = match_close(rest, pm.end() - 1)
                    pa = split_top(rest[pm.end():pc], ",") if pc > 0 else []
                    k = _lit(pa[0], consts) if pa else HOLE
                    if isinstance(k, str):
                        v = _lit(pa[1], consts) if len(pa) > 1 else HOLE
                        query[k] = "{값}" if v is HOLE else v
                for hm in re.finditer(r'\.header\s*\(\s*([^,]+),', rest):
                    hk = _lit(hm.group(1), consts)
                    headers.append(hk if isinstance(hk, str) else hm.group(1).strip())
                cm = re.search(r"\.content\s*\(", rest)
                if cm:
                    cc = match_close(rest, cm.end() - 1)
                    body, source = _body(rest[cm.end():cc], consts) if cc > 0 else (None, "unknown")
                status, asserted = _expects(raw[bclose:end], consts)
                seen = set()
                # 끝내 풀지 못한 경로도 전처럼 자리표시 경로로 남긴다 — 판정기는 리터럴로 다 풀린 호출만 경고에 센다
                # 다만 `.perform(` 바로 안의 빌더만이다 — 테스트가 정의한 `post(long id, …)` 같은 도우미는 빌더가 아니다
                found = _resolve(args[0][0], f, bm.start(), group)
                if not found and re.search(r"\.perform\s*\(\s*$", code[max(0, bm.start() - 80):bm.start()]):
                    found = [(_path(args[0][0], consts), f, bm.start())]
                for path, at_file, at in found:
                    for v, _ in args[1:]:
                        lv = _lit(v, consts)
                        path = re.sub(r"\{[^}/]+\}", str(lv) if lv is not HOLE else "{값}", path, count=1)
                    path = path.split("?")[0]
                    # 도우미가 돌려준 빌더는 부르는 자리에서 보내고 단언한다 — 그 자리를 호출 위치로 삼는다
                    for sf, sp in _climb(at_file, at, group):
                        if (path, sf.rel, sp) in seen:
                            continue
                        seen.add((path, sf.rel, sp))
                        method, is_test, mend = _enclosing(sf.code, sf.raw, sp)
                        st, asserted_at = (status, dict(asserted))
                        nested = (sf, sp) != (f, bm.start()) and _nested_in_request(sf, sp, group)
                        if (sf, sp) != (f, bm.start()) and not nested:
                            s2, a2 = _site_expects(sf, sp, group)
                            st = s2 if s2 is not None else st
                            for k, v in a2.items():
                                asserted_at.setdefault(k, v)
                        # 응답 본문을 꺼내 AssertJ 로 단언하는 모양: assertThat(bodyOf(result).get("code")).isEqualTo("400006"),
                        # assertThat(codeOf(result)).isEqualTo("400013")
                        region = "" if nested else sf.raw[_stmt(sf.code, sp)[0]:mend]
                        for am in re.finditer(r'\.get\(\s*"(\w+)"\s*\)\s*\)\s*\.isEqualTo\(([^()]*)\)', region):
                            av = _lit(am.group(2), sf.consts)
                            if av is not HOLE:
                                asserted_at.setdefault("$." + am.group(1), av)
                        for am in ASSERTJ_CODE.finditer(region):
                            av = _lit(am.group(1), sf.consts)
                            if av is not HOLE:
                                asserted_at.setdefault("$.code", av)
                        # 코드를 매개변수로 받아 단언하는 도우미(`assertDraftRejected(code)`)면 부르는 자리의 인자가 코드다
                        sites = [(sf, sp, asserted_at)]
                        if asserted_at.get("$.code") in (None, "(식)"):   # 단언은 했지만 값이 식이면 그 식이 매개변수인지 본다
                            cp = _code_param(sf, sp, region)
                            if cp is not None:
                                meth, i = cp
                                sites = []
                                for cf, cpos, cargs in group.call_sites(meth, sf):
                                    if len(cargs) > i:
                                        cv = _lit(cargs[i][0], cf.consts)
                                        sites.append((cf, cpos, dict(asserted_at, **({} if cv is HOLE else {"$.code": cv}))))  # 식 자리를 인자 값으로 바꾼다
                                sites = sites or [(sf, sp, asserted_at)]
                        for cf, cpos, ca in sites:
                            cmethod, cis_test, _ = _enclosing(cf.code, cf.raw, cpos)
                            call = {"file": cf.rel, "line": line_of(cf.raw, cpos), "class": cf.path.stem,
                                    "method": cmethod, "isTest": cis_test, "httpMethod": bm.group(1).upper(), "path": path,
                                    "status": st, "asserted": ca, "query": query, "headers": headers,
                                    "body": _clean(body), "bodySource": source}
                            api, _ = match_api(call["httpMethod"], path, by_svc.get(svc, {}), None)
                            if api is None:
                                orphans.append(call)
                            else:
                                linked.setdefault(api["id"], []).append(call)
    return linked, orphans


def _imported(code, index):
    """다른 테스트 클래스에서 가져온 상수 — `import static …Cls.NAME;`·`import static …Cls.*;`·본문의 `Cls.NAME`."""
    classes = set(re.findall(r"import\s+static\s+[\w.]*?\.([A-Z]\w*)\.(?:[A-Z][A-Z0-9_]*|\*)\s*;", code))
    classes |= set(re.findall(r"(?<![\w.])([A-Z]\w*)\.[A-Z][A-Z0-9_]*\b", code))
    out = {}
    for c in sorted(classes):
        path = index.get(c)
        if path is None or "/src/test/" not in path.as_posix():
            continue
        try:
            craw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out.update(_consts(strip_java(craw), craw, out))
    return out


def _clean(v):
    """HOLE 을 JSON 에 쓸 수 있는 자리표시로."""
    if v is HOLE:
        return "{값}"
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    return v
