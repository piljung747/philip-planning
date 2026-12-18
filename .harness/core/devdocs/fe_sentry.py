"""프론트 오류 수집(Sentry) 설정 읽기 (스펙 0120 · ADR h0109).

`--fe` 저장소의 앱마다 package.json 의 @sentry/* 의존, next.config.* 의 withSentryConfig(tunnelRoute·소스맵),
instrumentation*.ts 의 런타임, Sentry.init 옵션을 읽는다. TypeScript 파서 없이 읽으므로 해석 한도를 둔다:
옵션 값이 식별자면 그 파일의 상수, 또는 그 파일이 같은 앱 안에서 import 한 모듈의 export 까지 한 단계만 따라가고,
함수는 `return <식> === '<값>'` 한 줄 꼴만 푼다. 그 밖은 값을 짓지 않고 None(코드 확인 불가)으로 둔다."""

import json
import re
from pathlib import Path

from core.devdocs import frontend
from core.devdocs.model import ev, line_of

TOOL = "Sentry"
# 표의 칸 — 서명(판정 대조)도 이 순서의 값이다. 근거 줄은 빼고 싣는다
FIELDS = (("tool", "도구"), ("runtimes", "런타임"), ("envs", "활성 환경"), ("sampling", "추적 샘플링"), ("transport", "전송 경로"),
          ("pii", "개인정보 전송"), ("filter", "이벤트 거르기"), ("sourcemaps", "소스맵 업로드"))
_SKIP_DIRS = {"node_modules", ".next", "e2e", "__tests__", "dist", "build", "coverage", ".turbo"}
_TEST = re.compile(r"\.(test|spec)\.[jt]sx?$")
_NUM = re.compile(r"^-?\d+(\.\d+)?$")
_STR = re.compile(r"""^(['"`])(.*)\1$""", re.S)
_ENV = re.compile(r"^process\.env\.([A-Z0-9_]+)$")
_ID = re.compile(r"^[A-Za-z_$][\w$]*$")
_CALL = re.compile(r"^([A-Za-z_$][\w$]*)\s*\((.*)\)$", re.S)
_TERNARY = re.compile(r"^(.+?)\?(.+?):(.+)$", re.S)
_EQ_RETURN = re.compile(r"""return\s+[\w$.?\[\]'"]+\s*===\s*(['"])([^'"]+)\1\s*;?\s*\}""")
_EQ_ARROW = re.compile(r"""=>\s*\(?\s*[\w$.?\[\]'"]+\s*===\s*(['"])([^'"]+)\1""")


# ── 작은 JS 식 도구 ─────────────────────────────────────────────
def _close(text, i):
    """text[i] 가 ( [ { 일 때 짝 닫는 문자의 오프셋. 문자열·정규식 리터럴 안의 괄호는 세지 않는다. 없으면 -1."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack, k, n = [], i, len(text)
    while k < n:
        ch = text[k]
        if ch in "'\"`":
            k = _skip_str(text, k)
            continue
        if ch == "/" and k + 1 < n and text[k + 1] not in "/*" and _regex_ok(text, k):
            k = _skip_regex(text, k)
            continue
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in ")]}":
            if not stack or stack.pop() != ch:
                return -1
            if not stack:
                return k
        k += 1
    return -1


def _skip_str(text, k):
    q, k = text[k], k + 1
    while k < len(text):
        if text[k] == "\\":
            k += 2
            continue
        if text[k] == q:
            return k + 1
        k += 1
    return k


def _regex_ok(text, k):
    j = k - 1
    while j >= 0 and text[j] in " \t\n":
        j -= 1
    return j < 0 or text[j] in "([{,=:;!&|?"


def _skip_regex(text, k):
    k += 1
    cls = False
    while k < len(text) and text[k] != "\n":
        ch = text[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "[":
            cls = True
        elif ch == "]":
            cls = False
        elif ch == "/" and not cls:
            return k + 1
        k += 1
    return k


def _split_top(body, sep=","):
    """최상위 sep 로 자른다 (괄호·문자열·정규식 안은 자르지 않는다). 각 조각의 body 안 시작 오프셋을 함께 돌려준다."""
    out, start, k, n = [], 0, 0, len(body)
    while k < n:
        ch = body[k]
        if ch in "'\"`":
            k = _skip_str(body, k)
            continue
        if ch == "/" and k + 1 < n and body[k + 1] not in "/*" and _regex_ok(body, k):
            k = _skip_regex(body, k)
            continue
        if ch in "([{":
            e = _close(body, k)
            if e < 0:
                break
            k = e + 1
            continue
        if ch == sep:
            out.append((body[start:k], start))
            start = k + 1
        k += 1
    out.append((body[start:], start))
    return [(s, o) for s, o in out if s.strip()]


def _object(text, brace):
    """text[brace] == '{' 인 객체 리터럴 → {키: (값 식, 값이 시작하는 text 안 오프셋)}. 축약형(`beforeSend,`)은 값이 키 이름이다. 펼침(...)은 건너뛴다."""
    end = _close(text, brace)
    if end < 0:
        return {}
    body = text[brace + 1:end]
    out = {}
    for part, off in _split_top(body):
        s = part.strip()
        if s.startswith("..."):
            continue
        m = re.match(r"""^(['"]?)([A-Za-z_$][\w$]*)\1\s*(:)?\s*""", s)
        if not m:
            continue
        lead = len(part) - len(part.lstrip())
        if m.group(3):
            rest = s[m.end():]
            val = rest.strip()
            at = brace + 1 + off + lead + m.end() + (len(rest) - len(rest.lstrip()))
        else:
            val, at = m.group(2), brace + 1 + off + lead
        out[m.group(2)] = (val, at)
    return out


def _call_args(text, paren):
    end = _close(text, paren)
    if end < 0:
        return []
    return [(s.strip(), paren + 1 + o + (len(s) - len(s.lstrip()))) for s, o in _split_top(text[paren + 1:end])]


# ── 값 풀기 ─────────────────────────────────────────────────────
class _Scope:
    """한 파일 기준 식별자 풀기 — 그 파일의 상수와, 그 파일이 같은 앱 안에서 import 한 모듈의 export 까지만 (한 단계)."""

    def __init__(self, app, path):
        self.app, self.path = app, Path(path)
        self.imports, self.decls, _ = app.parse(self.path)

    def _decl(self, name):
        if name in self.decls:
            return self.decls[name]
        for im in self.imports:
            if name in (im["local"] or []) or name in (im["names"] or []):
                target = self.app.resolve(im["spec"], self.path)
                if target is None:
                    return None
                return self.app.parse(target)[1].get(name)
        return None

    def const(self, name):
        """식별자 → 리터럴 값(숫자·문자열·불리언). 한 단계 너머나 리터럴이 아닌 값이면 None."""
        d = self._decl(name)
        if not d:
            return None
        m = re.search(r"\bconst\s+%s\s*(?::[^=]+)?=\s*([^;\n]+)" % re.escape(name), d)
        if not m:
            return None
        return _literal(re.sub(r"\s+as\s+const\s*$", "", m.group(1).strip()))

    def eq_value(self, name):
        """`return <식> === '<값>'` 한 줄 함수 → 그 값. 아니면 None."""
        d = self._decl(name)
        if not d:
            return None
        m = _EQ_RETURN.search(d) or _EQ_ARROW.search(d)
        return m.group(2) if m else None


def _literal(expr):
    e = expr.strip()
    if _NUM.match(e):
        return float(e) if "." in e else int(e)
    if e in ("true", "false"):
        return e == "true"
    m = _STR.match(e)
    if m and "${" not in m.group(2):
        return m.group(2)
    return None


def _value(scope, expr):
    """식 → 리터럴 값. 식별자는 한 단계 풀고, 못 풀면 None."""
    e = expr.strip()
    lit = _literal(e)
    if lit is not None:
        return lit
    if _ID.match(e):
        return scope.const(e)
    return None


def _num_text(v):
    return ("%g" % v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# ── 앱 하나 ─────────────────────────────────────────────────────
def _deps(app_dir):
    try:
        pkg = json.loads((app_dir / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for k in ("dependencies", "devDependencies"):
        for name, ver in (pkg.get(k) or {}).items():
            if name.startswith("@sentry/"):
                out[name] = str(ver)
    return dict(sorted(out.items()))


def _sources(base):
    for p in sorted(base.rglob("*")):
        if p.suffix not in frontend.EXTS or not p.is_file():
            continue
        rel = p.relative_to(base).parts
        if any(x in _SKIP_DIRS for x in rel[:-1]) or _TEST.search(p.name):
            continue
        yield p


def _first(base, names):
    for n in names:
        for e in frontend.EXTS + (".mjs", ".cjs"):
            p = base / (n + e)
            if p.is_file():
                return p
    return None


def _runtimes(app, base, evid):
    out = []
    client = _first(base, ("instrumentation-client", "sentry.client.config"))
    if client is not None:
        out.append("브라우저")
        evid.append(ev(app.rel(client), 1))
    inst = _first(base, ("instrumentation",))
    text = app.read(inst) if inst else ""
    for key, label, legacy in (("nodejs", "node", "sentry.server.config"), ("edge", "edge", "sentry.edge.config")):
        m = re.search(r"""NEXT_RUNTIME\s*===\s*['"]%s['"]""" % key, text)
        lp = _first(base, (legacy,))
        if m:
            out.append(label)
            evid.append(ev(app.rel(inst), line_of(text, m.start())))
        elif lp is not None:
            out.append(label)
            evid.append(ev(app.rel(lp), 1))
    return out


def _next_config(app, base, evid):
    """withSentryConfig 두 번째 인자 → (tunnel {"value","conditional"} 또는 None, 소스맵 문구 또는 None, 있음 여부)."""
    cfg = _first(base, ("next.config",))
    if cfg is None:
        return {"value": "", "conditional": False}, "없음", False
    text = app.read(cfg)
    m = re.search(r"\bwithSentryConfig\s*\(", text)
    if not m:
        return {"value": "", "conditional": False}, "없음", False
    evid.append(ev(app.rel(cfg), line_of(text, m.start())))
    args = _call_args(text, m.end() - 1)
    if len(args) < 2 or not args[1][0].startswith("{"):
        return {"value": "", "conditional": False}, "기본(켬)", True
    opts = _object(text, args[1][1])
    scope = _Scope(app, cfg)
    tunnel = {"value": "", "conditional": False}
    if "tunnelRoute" in opts:
        expr = opts["tunnelRoute"][0]
        t = _TERNARY.match(expr)
        if t and t.group(3).strip() in ("undefined", "null", "false", "''", '""'):
            v = _value(scope, t.group(2))
            tunnel = {"value": v, "conditional": True} if isinstance(v, str) else None
        else:
            v = _value(scope, expr)
            tunnel = {"value": v, "conditional": False} if isinstance(v, str) else (
                {"value": "", "conditional": False} if v is False else None)
    sm = "기본(켬)"
    if "sourcemaps" in opts and opts["sourcemaps"][0].startswith("{"):
        so = _object(text, opts["sourcemaps"][1])
        if "disable" in so:
            v = _literal(so["disable"][0])
            sm = "끔" if v is True else "켬" if v is False else "조건부"
    return tunnel, sm, True


_INIT = re.compile(r"\bSentry\.init\s*\(")


def _inits(app, base):
    """앱 소스의 Sentry.init 호출 → [(파일, 오프셋 '(' 위치)]."""
    out = []
    for p in _sources(base):
        text = app.read(p)
        for m in _INIT.finditer(text):
            out.append((p, m.end() - 1))
    return out


def _init_values(app, path, paren, evid):
    text = app.read(path)
    evid.append(ev(app.rel(path), line_of(text, paren)))
    args = _call_args(text, paren)
    if not args or not args[0][0].startswith("{"):
        return {}
    opts = _object(text, args[0][1])
    scope = _Scope(app, path)
    got = {}
    # 활성 환경
    if "enabled" in opts:
        e = opts["enabled"][0]
        lit = _value(scope, e)
        c = _CALL.match(e)
        if lit is True:
            got["envs"] = "항상"
        elif lit is False:
            got["envs"] = "꺼짐"
        elif c and _ID.match(c.group(1)) and scope.eq_value(c.group(1)):
            got["envs"] = scope.eq_value(c.group(1))
        else:
            m = re.match(r"""^[\w$.?\[\]'"]+\s*===\s*(['"])([^'"]+)\1$""", e)
            got["envs"] = m.group(2) if m else None
    else:
        got["envs"] = "지정 없음"
    if "environment" in opts:
        m = _ENV.match(opts["environment"][0])
        got["environment"] = "환경 변수 %s" % m.group(1) if m else (_value(scope, opts["environment"][0]) or None)
    # 추적 샘플링
    if "tracesSampleRate" in opts:
        got["sampling"] = _num_text(_value(scope, opts["tracesSampleRate"][0]))
    elif "tracesSampler" in opts:
        body = opts["tracesSampler"][0]
        vals, bad = [], False
        for tok in re.findall(r"(?<![\w$.])(\d+(?:\.\d+)?|[A-Z][A-Z0-9_]+)(?![\w$])", body):
            v = _literal(tok) if tok[0].isdigit() else scope.const(tok)
            t = _num_text(v)
            if t is None:
                bad = True
            elif t not in vals:
                vals.append(t)
        got["sampling"] = None if bad or not vals else "함수: %s" % " / ".join(vals)
    else:
        got["sampling"] = "지정 없음"
    # 개인정보 전송
    if "sendDefaultPii" in opts:
        v = _value(scope, opts["sendDefaultPii"][0])
        got["pii"] = "보냄" if v is True else "보내지 않음" if v is False else None
    else:
        got["pii"] = "지정 없음 (보내지 않음)"
    got["filter"] = "있음" if "beforeSend" in opts else "없음"
    # DSN — 값은 싣지 않는다. 환경 변수면 이름만, 리터럴이면 가린다
    if "dsn" in opts:
        d = opts["dsn"][0]
        m = _ENV.match(d)
        if m:
            got["dsn"] = "환경 변수 %s" % m.group(1)
        elif _literal(d) is not None or (_ID.match(d) and scope.const(d) is not None):
            got["dsn"] = "값 가림"
        else:
            got["dsn"] = None
    else:
        got["dsn"] = "지정 없음"
    return got


def _merge_inits(rows):
    """Sentry.init 이 여럿(옛 배치의 런타임별 설정)이면 같은 칸의 값을 합친다. 하나라도 못 읽었으면 None."""
    out = {}
    for r in rows:
        for k, v in r.items():
            if k in out and out[k] != v:
                out[k] = None if out[k] is None or v is None else "%s / %s" % (out[k], v)
            else:
                out.setdefault(k, v)
    return out


def analyze_app(app):
    base = app.base
    deps = _deps(base)
    row = {"app": app.name, "present": bool(deps), "deps": deps, "evidence": []}
    if not deps:
        return row
    evid = row["evidence"]
    tunnel, sm, wrapped = _next_config(app, base, evid)
    vals = _merge_inits([_init_values(app, p, o, evid) for p, o in _inits(app, base)])
    row.update({
        "tool": " · ".join("%s %s" % (k, v) for k, v in deps.items()),
        "runtimes": " · ".join(_runtimes(app, base, evid)) or "없음",
        "envs": vals.get("envs", "Sentry.init 없음"),
        "environment": vals.get("environment"),
        "sampling": vals.get("sampling", "Sentry.init 없음"),
        "tunnel": tunnel,
        "dsn": vals.get("dsn", "Sentry.init 없음"),
        "pii": vals.get("pii", "Sentry.init 없음"),
        "filter": vals.get("filter", "Sentry.init 없음"),
        "sourcemaps": sm,
        "wrapped": wrapped,
    })
    t = row["tunnel"]
    row["transport"] = None if t is None or row["dsn"] is None else "%s · DSN %s" % (
        ("tunnel %s%s" % (t["value"], " (조건부)" if t["conditional"] else "")) if t["value"] else "직접 전송", row["dsn"])
    return row


def analyze(fe_root):
    """fe_root 가 None 이면 {"given": False}. 앱마다 한 행 — Sentry 의존이 없는 앱도 present=False 행으로 싣는다."""
    if fe_root is None or not Path(fe_root).is_dir():
        return {"given": False, "apps": []}
    apps = [analyze_app(a) for a in frontend.find_apps(fe_root)]
    return {"given": True, "apps": apps}


def unresolved(fe):
    """읽지 못한 칸 → ["<앱>.<칸 이름>"]."""
    out = []
    for a in fe.get("apps") or []:
        if not a["present"]:
            continue
        for k, label in FIELDS:
            if a.get(k) is None:
                out.append("%s.%s" % (a["app"], label))
    return out


def signature(fe):
    """서명 항목 {"fe:<앱>": [칸 값…]} — 판정기가 문서↔코드를 대조한다. 근거 줄은 뺀다."""
    out = {}
    for a in fe.get("apps") or []:
        out["fe:" + a["app"]] = [a.get(k) for k, _ in FIELDS] if a["present"] else ["미도입"]
    return out


def collection(fe):
    """5절 흐름도 자동 노드·연결. 노드 id 는 fe-<앱>-browser · fe-<앱>-server · sentry 로 고정한다 (가이드가 같은 id 로 덮는다)."""
    nodes, edges = [], []
    on = [a for a in fe.get("apps") or [] if a["present"]]
    for a in on:
        b, s = "fe-%s-browser" % a["app"], "fe-%s-server" % a["app"]
        t = a.get("tunnel") or {}
        has_server = bool(t.get("value")) or "node" in a["runtimes"] or "edge" in a["runtimes"]
        nodes.append({"id": b, "label": "%s 브라우저" % a["app"], "group": "프론트", "role": "Sentry 브라우저 SDK"})
        if has_server:
            nodes.append({"id": s, "label": "%s Next 서버" % a["app"], "group": "프론트",
                          "role": "Sentry tunnel·서버 SDK" if t.get("value") else "Sentry 서버 SDK"})
        if t.get("value"):
            edges.append({"from": b, "to": s, "signal": "errors", "label": t["value"]})
            edges.append({"from": s, "to": "sentry", "signal": "errors"})
        else:
            edges.append({"from": b, "to": "sentry", "signal": "errors"})
            if has_server:
                edges.append({"from": s, "to": "sentry", "signal": "errors"})
    if on:
        nodes.append({"id": "sentry", "label": TOOL, "group": "외부", "role": "오류 이벤트 수집"})
    return nodes, edges
