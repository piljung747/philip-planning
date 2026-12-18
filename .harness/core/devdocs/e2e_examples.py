"""e2e 소스의 API 호출에서 요청 예시 값을 정적으로 뽑는다 (스펙 0045 A10 · 요청자 2026-11-10).

`request.get|post|put|patch|delete(URL, { params, data, headers })` 호출만 본다. URL 은 그 파일(과 상대 import 한
도우미)의 상수·경로 함수·템플릿 문자열을 따라 복원하고, 값은 **리터럴만** 쓴다. 변수·계산식(`loginId`·`dtOf(400)`)은
값을 지어내지 않고 자리표시로 남긴다. 화면 조작으로 브라우저가 보낸 요청은 소스에 없어 잡히지 않는다.
비밀번호·토큰·OTP·인증 헤더 값은 가린다.
"""

import json
import re
from pathlib import Path

from core.devdocs.frontend import _strip_ts
from core.devdocs.model import ev, line_of, match_close, split_top

CALL = re.compile(r"\brequest\.(get|post|put|patch|delete)\s*\(")
SECRET_KEY = re.compile(r"(?i)pass(word)?|token|secret|otp|authorization|cookie|credential")
MASK = "********"
NONLIT = object()


def e2e_files(fe_root):
    fe_root = Path(fe_root)
    out = []
    for g in ("apps/*/e2e/**/*.ts", "e2e/**/*.ts", "apps/*/tests/e2e/**/*.ts"):
        out += [p for p in sorted(fe_root.glob(g)) if "node_modules" not in p.parts]
    return out


def _defs(text):
    """파일 최상위 `const 이름 = 식` → {이름: 식}, 화살표 함수 → {이름: (파라미터, 본문 식)}."""
    consts, funcs = {}, {}
    found = list(re.finditer(r"^(?:export\s+)?const\s+(\w+)\s*(?::[^=]+)?=\s*", text, re.M))
    found += [m for m in re.finditer(r"^[ \t]+const\s+(\w+)\s*(?::[^=]+)?=\s*", text, re.M)]
    for m in found:
        if m.group(1) in consts or m.group(1) in funcs:
            continue
        start = m.end()
        expr = _expr_at(text, start)
        fm = re.match(r"^\(([^)]*)\)\s*(?::[^=]+)?=>\s*(.+)$", expr, re.S)
        if fm:
            params = [re.split(r"[?:=\s]", p.strip())[0] for p in fm.group(1).split(",") if p.strip()]
            funcs[m.group(1)] = (params, fm.group(2).strip())
        else:
            consts[m.group(1)] = expr.strip()
    return consts, funcs


def _expr_at(text, start):
    """start 부터 최상위 `;` 또는 줄 끝(괄호 밖)까지의 식."""
    depth, i, quote = 0, start, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                break
        elif ch in ";\n" and depth == 0:
            break
        i += 1
    return text[start:i]


class Var:
    """리터럴이 아닌 값의 원식 — 같은 파일 정의로 리터럴을 찾을 수 있으면 푼다."""

    def __init__(self, expr):
        self.expr = expr.strip()


class Scope:
    def __init__(self, consts, funcs, parent=None):
        self.consts, self.funcs, self.parent = consts, funcs, parent

    def const(self, n):
        return self.consts.get(n) if n in self.consts else (self.parent.const(n) if self.parent else None)

    def func(self, n):
        return self.funcs.get(n) if n in self.funcs else (self.parent.func(n) if self.parent else None)


def literal(expr):
    """JS 리터럴 → 값. 리터럴이 아니면 NONLIT."""
    e = expr.strip()
    if not e:
        return NONLIT
    if e[0] in "'\"" and e[-1] == e[0] and len(e) >= 2:
        return e[1:-1].replace("\\'", "'").replace('\\"', '"')
    if e[0] == "`" and e[-1] == "`" and "${" not in e:
        return e[1:-1]
    if re.fullmatch(r"-?[\d_]+(\.\d+)?", e):
        v = e.replace("_", "")
        return float(v) if "." in v else int(v)
    if e in ("true", "false"):
        return e == "true"
    if e == "null":
        return None
    if e.startswith("[") and e.endswith("]"):
        items = [literal(x) for x in split_top(e[1:-1])]
        return NONLIT if any(x is NONLIT for x in items) else items
    if e.startswith("{") and e.endswith("}"):
        obj = parse_obj(e)
        return obj if obj is not None else NONLIT
    return NONLIT


def parse_obj(text):
    """객체 리터럴 → {키: 값|NONLIT}. 펼치기(...x)는 건너뛴다."""
    t = text.strip()
    if not (t.startswith("{") and t.endswith("}")):
        return None
    out = {}
    for part in split_top(t[1:-1]):
        part = part.strip()
        if not part or part.startswith("..."):
            continue
        m = re.match(r"^(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_$][\w$]*))\s*:\s*(.+)$", part, re.S)
        if m:
            v = literal(m.group(4))
            out[m.group(1) or m.group(2) or m.group(3)] = Var(m.group(4)) if v is NONLIT else v
        elif re.fullmatch(r"[A-Za-z_$][\w$]*", part):
            out[part] = Var(part)   # 단축 속성 — 변수 값이다
    return out


def _member_expr(obj_text, key):
    t = (obj_text or "").strip()
    t = re.sub(r"\s+as\s+const\s*$", "", t)
    if not (t.startswith("{") and t.endswith("}")):
        return None
    for part in split_top(t[1:-1]):
        m = re.match(r"^%s\s*:\s*(.+)$" % re.escape(key), part.strip(), re.S)
        if m:
            return m.group(1).strip()
    return None


def eval_url(expr, scope, depth=0):
    """URL 식 → 문자열. 값을 모르는 자리는 `{이름}` 으로 둔다. 경로로 풀 수 없으면 None."""
    e = expr.strip()
    while e.endswith("!"):
        e = e[:-1].rstrip()   # TS non-null 단언 (bannerId!)
    if depth > 6 or not e:
        return None
    lit = literal(e)
    if isinstance(lit, str):
        return lit
    if isinstance(lit, (int, float)) and not isinstance(lit, bool):
        return str(lit)   # 경로 조각의 숫자 (`/orders/${7001}`)
    if e.startswith("`") and e.endswith("`"):
        body, out, i = e[1:-1], [], 0
        while i < len(body):
            if body.startswith("${", i):
                j = match_close(body, i + 1, "{", "}")
                inner = body[i + 2:j]
                v = eval_url(inner, scope, depth + 1)
                out.append(v if v is not None else "{%s}" % re.sub(r"\W+", "_", inner).strip("_")[:30])
                i = j + 1
            else:
                out.append(body[i])
                i += 1
        return "".join(out)
    m = re.fullmatch(r"([A-Za-z_$][\w$]*)", e)
    if m:
        c = scope.const(e)
        return eval_url(c, scope, depth + 1) if c else None
    m = re.fullmatch(r"([A-Za-z_$][\w$]*)\.([A-Za-z_$][\w$]*)", e)
    if m:
        # 객체 상수의 멤버 (ORDER_API.LIST) — 값 식을 꺼내 평가한다. 함수 값(DETAIL: (id) => …)은 호출식에서 다룬다
        c = scope.const(m.group(1))
        member = _member_expr(c, m.group(2)) if c else None
        return eval_url(member, scope, depth + 1) if member else None
    mm = re.fullmatch(r"([A-Za-z_$][\w$]*)\.([A-Za-z_$][\w$]*)\s*\((.*)\)", e, re.S)
    if mm:
        c = scope.const(mm.group(1))
        member = _member_expr(c, mm.group(2)) if c else None
        fm = re.match(r"^\(([^)]*)\)\s*(?::[^=]+)?=>\s*(.+)$", member or "", re.S)
        if fm:
            params = [re.split(r"[?:=\s]", x.strip())[0] for x in fm.group(1).split(",") if x.strip()]
            tmp = Scope({}, {"__m": (params, fm.group(2).strip())}, scope)
            return eval_url("__m(%s)" % mm.group(3), tmp, depth + 1)
        return None
    m = re.fullmatch(r"([A-Za-z_$][\w$]*)\s*\((.*)\)", e, re.S)
    if m:
        name, args = m.group(1), split_top(m.group(2))
        f = scope.func(name)
        if f:
            params, body = f
            sub = {}
            for k, p in enumerate(params):
                a = args[k] if k < len(args) else ""
                v = literal(a) if a else NONLIT
                if v is NONLIT and a:
                    v = resolve(Var(a), scope)   # 상수 인자(SEED_ORDER_ID!)는 정의를 따라간다
                sub[p] = repr(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else (
                    "'%s'" % v if isinstance(v, str) else None)
            consts = {p: (sub[p] if sub[p] is not None else "`{%s}`" % p) for p in params}
            return eval_url(body, Scope(consts, {}, scope), depth + 1)
        if len(args) == 1:
            # toGatewayUrl(…) 처럼 경로 하나를 받아 감싸는 도우미 — 안쪽 경로를 쓴다
            inner = eval_url(args[0], scope, depth + 1)
            if inner and inner.startswith("/"):
                return inner
    return None


def _segments(path):
    return [s for s in path.split("/") if s]


def match_api(method, path, apis_by_method, rewrite):
    """복원한 경로(값 또는 `{이름}`)에 맞는 백엔드 API 와 경로 변수 값."""
    cands = [path]
    if rewrite:
        rp = rewrite(method, path)
        if rp and rp != path:
            cands.append(rp)
    for p in cands:
        segs = _segments(p)
        best = None
        for a in apis_by_method.get(method, []):
            bs = _segments(a["path"])
            if len(bs) != len(segs):
                continue
            vals, score = {}, 0
            for b, s in zip(bs, segs):
                bm = re.fullmatch(r"\{(\w+)(?::[^}]*)?\}", b)
                if bm:
                    if not re.fullmatch(r"\{[^}]*\}", s):
                        vals[bm.group(1)] = s
                    continue
                if b != s:
                    break
                score += 1
            else:
                if best is None or score > best[0]:
                    best = (score, a, vals)
        if best:
            return best[1], best[2]
    return None, {}


def resolve(d, scope, depth=0):
    """Var 를 같은 파일·import 정의의 리터럴로 푼다. 못 풀면 NONLIT (값을 지어내지 않는다)."""
    if isinstance(d, Var):
        e = d.expr.rstrip("!").strip()
        if depth < 4 and re.fullmatch(r"[A-Za-z_$][\w$]*", e):
            c = scope.const(e)
            if c is not None:
                v = literal(c)
                return resolve(Var(c), scope, depth + 1) if v is NONLIT else resolve(v, scope, depth + 1)
        return NONLIT
    if isinstance(d, dict):
        return {k: resolve(v, scope, depth) for k, v in d.items()}
    if isinstance(d, list):
        return [resolve(v, scope, depth) for v in d]
    return d


def _mask(d):
    if isinstance(d, dict):
        return {k: (MASK if SECRET_KEY.search(k) and v is not NONLIT else _mask(v)) for k, v in d.items()}
    if isinstance(d, list):
        return [_mask(x) for x in d]
    return d


def _count(d):
    if isinstance(d, dict):
        return sum(_count(v) for v in d.values())
    if isinstance(d, list):
        return sum(_count(v) for v in d)
    return 0 if d is NONLIT else 1


def _plain(d):
    """NONLIT 을 지운 값과 자리표시 키 목록."""
    holes = []

    def walk(x, prefix):
        if isinstance(x, dict):
            out = {}
            for k, v in x.items():
                if v is NONLIT:
                    holes.append(prefix + k)
                else:
                    out[k] = walk(v, prefix + k + ".")
            return out
        if isinstance(x, list):
            return [walk(v, prefix) for v in x]
        return x
    return walk(d, ""), holes


def collect(fe_root, apis, rewrite=None):
    """API ID → 예시 {path, query, headers, body, holes, evidence}. 리터럴 값이 가장 많은 호출 하나를 고른다."""
    fe_root = Path(fe_root)
    by_method = {}
    for a in apis:
        if not a["internal"]:
            by_method.setdefault(a["method"], []).append(a)
    files = e2e_files(fe_root)
    cache, visiting = {}, set()

    def app_root(f):
        parts = f.resolve().parts
        for i in range(len(parts) - 1, 0, -1):
            if parts[i] in ("e2e", "tests"):
                return Path(*parts[:i])
        return fe_root

    def scope_of(f):
        f = f.resolve()
        if f in cache:
            return cache[f]
        if f in visiting:
            return None   # import 순환 — 이 경로에서는 더 따라가지 않는다
        visiting.add(f)
        text = _strip_ts(f.read_text(encoding="utf-8", errors="replace"))
        consts, funcs = _defs(text)
        for spec in re.findall(r"""from\s+['"]((?:\.|@/)[^'"]+)['"]""", text):
            base = (app_root(f) / spec[2:]) if spec.startswith("@/") else (f.parent / spec)
            for cand in (Path(str(base) + ".ts"), base / "index.ts", base / "constants.ts"):
                if cand.is_file():
                    ps = scope_of(cand)
                    if ps:
                        consts = {**ps.consts, **consts}
                        funcs = {**ps.funcs, **funcs}
                    break
        visiting.discard(f)
        cache[f] = Scope(consts, funcs)
        return cache[f]

    best = {}
    for f in files:
        text = _strip_ts(f.read_text(encoding="utf-8", errors="replace"))
        scope = scope_of(f)
        if scope is None:
            continue
        rel = f.resolve().relative_to(fe_root.resolve()).as_posix()
        for m in CALL.finditer(text):
            open_at = m.end() - 1
            close_at = match_close(text, open_at)
            if close_at < 0:
                continue
            args = split_top(text[open_at + 1:close_at])
            if not args:
                continue
            url = eval_url(args[0], scope)
            if not url or not url.startswith("/"):
                continue
            path, _, qs = url.partition("?")
            method = m.group(1).upper()
            api, path_vals = match_api(method, path, by_method, rewrite)
            if api is None:
                continue
            opts = parse_obj(args[1]) if len(args) > 1 else {}
            opts = resolve(opts or {}, scope)
            query = {}
            for pair in [p for p in qs.split("&") if p]:
                k, _, v = pair.partition("=")
                query[k] = NONLIT if re.fullmatch(r"\{[^}]*\}", v) else (int(v) if v.isdigit() else v)
            if isinstance(opts.get("params"), dict):
                query.update(opts["params"])
            body = opts.get("data") if isinstance(opts.get("data"), (dict, list)) else None
            headers = opts.get("headers") if isinstance(opts.get("headers"), dict) else {}
            ex = {"path": path_vals, "query": _mask(query), "headers": _mask(headers),
                  "body": _mask(body) if body is not None else None}
            score = len(path_vals) + _count(ex["query"]) + _count(ex["body"] or {})
            if api["id"] not in best or score > best[api["id"]][0]:
                best[api["id"]] = (score, ex, ev(rel, line_of(text, m.start()), api["handler"]))
    out = {}
    for aid, (score, ex, evid) in best.items():
        q, qh = _plain(ex["query"])
        h, hh = _plain(ex["headers"])
        b, bh = _plain(ex["body"]) if ex["body"] is not None else (None, [])
        out[aid] = {"path": ex["path"], "query": q, "headers": h, "body": b,
                    "holes": qh + ["header:" + x for x in hh] + ["body:" + x for x in bh],
                    "literals": score, "evidence": evid}
    return out


def dumps(v):
    return json.dumps(v, ensure_ascii=False, indent=2)
