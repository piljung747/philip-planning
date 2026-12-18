"""외부시스템 연동 명세서 — 벤더 설정 클래스와 스텁·실연동 전환 조건을 읽는다 (스펙 0075).

벤더의 표지는 하나다. `@ConfigurationProperties(prefix = P)` 가 있고, 어딘가에서 `@ConditionalOnProperty(name = "P.mode")`
로 스텁과 실연동을 가르면 P 를 벤더로 본다. 모듈 위치(external-client·앱)는 가리지 않는다 — 앱 안에서 벤더 SDK 를 부르는
연동(PASS 등)도 같은 규칙으로 잡힌다. 벤더의 한국어 이름·용도는 코드에 없으므로 external/vendor-guides.json 에서만 받는다.
비밀값은 싣지 않는다 — 인증은 방식·헤더 이름까지, 설정은 키 이름과 `${…}` 자리 이름까지만 싣는다.
"""

import re
from pathlib import Path

from core.devdocs.java_index import ann_strings, ann_value
from core.devdocs.model import CONFIRMED, INFERRED, SECRET, ev

GUIDES = "external/vendor-guides.json"
GUESS = "추정"   # 엔진이 vendor-guides.json 에 채운 항목의 status
SECRET_KEY = re.compile(r"(?i)(key|secret|token|password|passwd|username|credential|cert)")
_HTTP_CALL = {"getForObject": "GET", "getForEntity": "GET", "postForObject": "POST", "postForEntity": "POST",
              "postForLocation": "POST", "put": "PUT", "delete": "DELETE", "patchForObject": "PATCH"}
_STD_HEADERS = {"content-type", "accept", "user-agent"}
NO_PATH = "경로 없음(SDK 또는 미확인)"
_HTTP = re.compile(r"\b(RestTemplate|WebClient|RestClient|HttpClient)\b")


# ── 설정 클래스·전환 조건 ─────────────────────────────────────────
def _str_or_const(expr, t, ix):
    """어노테이션 인자 원문 → 문자열. 리터럴이거나 같은 클래스(또는 바깥 클래스) 상수만 푼다."""
    if expr is None:
        return None
    s = ann_strings(expr)
    if s:
        return s[0]
    name = expr.strip().split(".")[-1]
    owners = [t] + ([ix.get(t.outer, t)] if getattr(t, "outer", None) else [])
    for o in owners:
        c = (getattr(o, "constants", None) or {}).get(name) if o else None
        if c:
            v = ann_strings(c["value_raw"])
            if v:
                return v[0]
    return None


def _cond(anns, t, ix):
    """@ConditionalOnProperty → (속성 이름, havingValue, matchIfMissing). 없으면 None."""
    a = next((x for x in anns if x["name"] == "ConditionalOnProperty"), None)
    if a is None:
        return None
    args = a["args"]
    first = args.split(",")[0] if "=" not in args.split(",")[0] else None
    name = _str_or_const(ann_value(args, "name") or ann_value(args, "value") or first, t, ix)
    prefix = _str_or_const(ann_value(args, "prefix"), t, ix)
    if prefix and name:
        name = "%s.%s" % (prefix.rstrip("."), name)
    hv = _str_or_const(ann_value(args, "havingValue"), t, ix)
    mim = (ann_value(args, "matchIfMissing") or "").strip() == "true"
    return (name, hv, mim) if name else None


def _props_classes(ix):
    out = {}
    for t in ix.types:
        a = next((x for x in t.annotations if x["name"] == "ConfigurationProperties"), None)
        if a is None:
            continue
        prefix = _str_or_const(ann_value(a["args"], "prefix") or ann_value(a["args"], "value") or a["args"], t, ix)
        if not prefix:
            continue
        out.setdefault(prefix, []).append(t)
    return out


def _kebab(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


def _constructed(t, m):
    """@Bean 메서드 본문의 `new X(` — 실제로 만드는 클래스."""
    if not m.get("body"):
        return None
    a, b = m["body"]
    mm = re.search(r"\bnew\s+(\w+)\s*\(", t.code[a:b])
    return mm.group(1) if mm else None


def _switches(ix):
    """mode 조건이 붙은 클래스·@Bean 메서드. 조건이 붙은 설정 클래스 안의 @Bean 은 그 조건을 물려받는다."""
    out = []
    for t in ix.types:
        tc = _cond(t.annotations, t, ix)
        is_cfg = any(x["name"] == "Configuration" for x in t.annotations)
        if tc and not is_cfg:
            out.append({"form": "class", "name": t.name, "class": t.name, "type": t, "cond": tc,
                        "evidence": ev(t.file, t.line, t.name)})
        for m in t.methods:
            if not any(x["name"] == "Bean" for x in m["annotations"]):
                continue
            mc = _cond(m["annotations"], t, ix) or (tc if is_cfg else None)
            if not mc:
                continue
            made = _constructed(t, m) or m["returnType"].split("<")[0]
            out.append({"form": "bean", "name": "%s.%s()" % (t.name, m["name"]), "class": made, "type": ix.get(made, t),
                        "returns": m["returnType"].split("<")[0], "cond": mc, "evidence": ev(t.file, m["line"], m["name"])})
    return out


# ── 클라이언트 연산 ─────────────────────────────────────────────
def _body(t, m):
    a, b = m["body"]
    return a, b, t.code[a:b], t.raw[a:b]


def _const_str(t, name):
    c = (t.constants or {}).get(name)
    if not c:
        return None
    v = ann_strings(c["value_raw"])
    return v[0] if v else None


def _op_of(t, m, depth=0, seen=None):
    """메서드 하나의 HTTP 메서드·경로. 같은 클래스 private 메서드를 두 단계까지 따라간다."""
    seen = seen if seen is not None else set()
    seen.add(m["name"])
    a, b, code, raw = _body(t, m)
    verb = None
    vm = re.search(r"\bHttpMethod\.(GET|POST|PUT|DELETE|PATCH)\b", code)
    if vm:
        verb = vm.group(1)
    else:
        for k, v in _HTTP_CALL.items():
            if re.search(r"\.\s*%s\s*\(" % k, code):
                verb = v
                break
    paths = [s for s in re.findall(r'"(/[^"\s]*)"', raw) if not s.endswith((".pdf", ".json", ".html"))]
    for cn in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", code):
        v = _const_str(t, cn)
        if v and v.startswith("/") and v not in paths:
            paths.append(v)
    if (verb is None or not paths) and depth < 2:
        for pm in re.finditer(r"(?<![.\w])(\w+)\s*\(", code):
            own = next((x for x in t.methods if x["name"] == pm.group(1) and x.get("body") and x["name"] not in seen), None)
            if own is None:
                continue
            v2, p2 = _op_of(t, own, depth + 1, seen)
            verb = verb or v2
            if not paths:
                paths = p2
            if verb and paths:
                break
    return verb, paths


def _public_methods(t):
    out = []
    for m in t.methods:
        if not m.get("body") or m.get("static"):
            continue
        # 공개 여부는 선언 줄 원문으로 본다 — 색인은 접근 제한자를 버린다
        line = t.raw.splitlines()[m["line"] - 1] if m["line"] - 1 < len(t.raw.splitlines()) else ""
        if re.search(r"\bpublic\b", line) or t.kind == "interface":
            out.append(m)
    return out


def _auth(t):
    raw, code = t.raw, t.code
    out = []
    if re.search(r"\.setBasicAuth\s*\(", code):
        out.append({"scheme": "Basic", "header": "Authorization"})
    if re.search(r"\.setBearerAuth\s*\(", code):
        out.append({"scheme": "Bearer", "header": "Authorization"})
    # 헤더 객체에 대한 set·add 만 본다 — JSON 노드의 set("buttons", …) 같은 호출을 헤더로 읽지 않는다
    for m in re.finditer(r"\b(?:\w*[hH]eaders|getHeaders\(\s*\))\s*\.\s*(?:set|add)\s*\(\s*", code):
        arg_raw = raw[m.end():m.end() + 120]
        lit = re.match(r'"([^"]+)"', arg_raw)
        name = lit.group(1) if lit else None
        if name is None:
            cm = re.match(r"([A-Z][A-Z0-9_]{2,})\b", code[m.end():m.end() + 80])
            name = _const_str(t, cm.group(1)) if cm else None
        if not name or name.lower() in _STD_HEADERS or not re.fullmatch(r"[A-Za-z][\w-]*", name):
            continue
        if not any(x["header"] == name for x in out):
            out.append({"scheme": "헤더", "header": name})
    return out


def _client_info(t):
    ops = []
    for m in _public_methods(t):
        verb, paths = _op_of(t, m)
        ops.append({"method": m["name"], "httpMethod": verb, "paths": paths, "returnType": m["returnType"],
                    "evidence": ev(t.file, m["line"], "%s.%s" % (t.name, m["name"]))})
    http = bool(_HTTP.search(t.code))
    return {"name": t.name, "module": t.module, "transport": "HTTP" if http else "SDK·기타", "auth": _auth(t) if http else [],
            "operations": ops, "evidence": ev(t.file, t.line, t.name)}


# ── yml ─────────────────────────────────────────────────────────
def flatten_yaml(text, file_profile=None):
    """application*.yml 을 문서별 평탄 키로. 리스트 항목은 건너뛴다. [(프로파일 또는 None, {키: (값, 줄)})]."""
    docs, cur, stack = [], {}, []
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"^---\s*$", line):
            docs.append(cur)
            cur, stack = {}, []
            continue
        s = line.split(" #", 1)[0].rstrip() if not line.lstrip().startswith("#") else ""
        if not s.strip() or s.lstrip().startswith("- ") or s.strip() == "-":
            continue
        ind = len(s) - len(s.lstrip())
        m = re.match(r"^\s*([^:#][^:]*?)\s*:(?:\s+(.*))?$", s)
        if not m:
            continue
        while stack and stack[-1][0] >= ind:
            stack.pop()
        key = m.group(1).strip().strip("\"'")
        path = ".".join([k for _, k in stack] + [key])
        val = (m.group(2) or "").strip()
        if val:
            if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0]:
                val = val[1:-1]
            cur[path] = (val, no)
        else:
            stack.append((ind, key))
    docs.append(cur)
    out = []
    for d in docs:
        if not d:
            continue
        prof = (d.get("spring.config.activate.on-profile") or d.get("spring.profiles") or (None,))[0] or file_profile
        out.append((prof, d))
    return out


def _placeholder(v):
    m = re.fullmatch(r"\$\{([^:}]+)(?::([^}]*))?\}", v or "")
    return (m.group(1), m.group(2)) if m else None


def mask(key, v):
    """설정 값 표시 — 비밀 키 이름이거나 비밀 모양이면 값을 숨기고 자리 이름만 남긴다."""
    ph = _placeholder(v)
    leaf = key.split(".")[-1]
    if SECRET_KEY.search(leaf):
        return {"placeholder": ph[0], "masked": True} if ph else {"masked": True}
    if ph:
        return {"placeholder": ph[0], "default": ph[1]}
    if SECRET.search(v or ""):
        return {"masked": True}
    return {"value": v}


def _app_ymls(root):
    out = {}
    for p in sorted(Path(root).glob("apps/*/src/main/resources/application*.yml")):
        app = p.parts[-5]
        rel = p.relative_to(root).as_posix()
        fm = re.match(r"application-(\w+)\.yml$", p.name)
        text = p.read_text(encoding="utf-8")
        out.setdefault(app, []).append((rel, text, fm.group(1) if fm else None))
    return out


# ── 추정 이름 ───────────────────────────────────────────────────
INVENTORY = "claude_docs/project.md"


def inventory_names(root):
    """project.md §6 벤더 표의 첫 칸 `이름(`키`, 메모)` → {키: {name, note}}. 표가 없으면 빈 사전이다."""
    try:
        text = (Path(root) / INVENTORY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    sec = re.search(r"^##\s*6\b.*?(?=^##\s|\Z)", text, re.S | re.M)
    out = {}
    for line in (sec.group(0) if sec else "").splitlines():
        cell = line.split("|")[1].strip() if line.startswith("|") and line.count("|") >= 2 else ""
        m = re.match(r"^([^(|`]+?)\s*\(\s*`([\w.\-]+)`\s*(?:,\s*([^)]*))?\)", cell)
        if m:
            out.setdefault(m.group(2), {"name": m.group(1).strip(), "note": (m.group(3) or "").replace("`", "").strip() or None})
    return out


def _key_name(key):
    """벤더 키만 있을 때의 추정 이름 — 짧은 키는 약어로 보고 대문자로 쓴다(pass → PASS)."""
    return key.upper() if len(key) <= 6 else key[:1].upper() + key[1:]


# ── 묶기 ────────────────────────────────────────────────────────
def analyze(root, backend, md, guides, webhook_guides=None):
    """md["external"]. 벤더가 하나도 없으면 present=False 다."""
    if backend is None:
        return {"present": False, "vendors": [], "webhooks": [], "issues": [], "guidesFile": GUIDES}
    ix = backend.ix
    props = _props_classes(ix)
    sws = _switches(ix)
    vendors = []
    for prefix in sorted(props):
        mode = prefix + ".mode"
        mine = [s for s in sws if s["cond"][0] == mode]
        if not mine:
            continue
        vendors.append(_vendor(root, backend, prefix, props[prefix], mine))
    if not vendors:
        return {"present": False, "vendors": [], "webhooks": [], "issues": [], "guidesFile": GUIDES}
    guides = guides or {}
    ymls = _app_ymls(root)
    deploys = deploy_envs(root, sorted(ymls))
    known = inventory_names(root)
    for v in vendors:
        g = guides.get(v["key"]) or {}
        v["title"] = (g.get("name") or "").strip() or None
        v["description"] = (g.get("description") or "").strip() or None
        v["contact"] = (g.get("contact") or "").strip() or None
        v["titleStatus"], v["titleSource"] = (CONFIRMED, GUIDES) if v["title"] else (INFERRED, None)
        if v["title"] and g.get("status") == GUESS:
            # 엔진이 채워 둔 추정 항목 — 사람이 status 를 지우거나 "확정" 으로 바꾸기 전까지 추정이다
            v["titleStatus"], v["titleSource"] = INFERRED, g.get("source") or GUIDES
        if not v["title"]:
            # 가이드가 없으면 추정 이름을 보인다 — 비워 두지 않는다 (요청자 2026-11-16). 확정은 가이드가 한다
            inv = known.get(v["key"])
            if inv:
                v["title"], v["titleSource"] = inv["name"], "project.md §6"
                v["description"] = v["description"] or inv["note"]
            else:
                v["title"], v["titleSource"] = _key_name(v["key"]), "벤더 키"
        _modes(v, ymls, deploys)
        _callers(v, backend, md)
    webhooks = _webhooks(backend, md, vendors, webhook_guides or {})
    issues = _issues(vendors, webhooks, guides, backend)
    return {"present": True, "vendors": vendors, "webhooks": webhooks, "issues": issues, "guidesFile": GUIDES}


def _vendor(root, backend, prefix, pclasses, mine):
    ix = backend.ix
    key = prefix.split(".")[-1]
    ports, clients, switches = {}, {}, []
    for s in mine:
        name, hv, mim = s["cond"]
        t = s["type"]
        port = None
        if t is not None:
            impl = [i for i in (t.implements or []) if ix.get(i, t) is not None]
            port = impl[0] if impl else None
        if port is None and s["form"] == "bean" and s.get("returns") and s["returns"] != s["class"]:
            rt = ix.get(s["returns"], t) if t is not None else None
            if rt is not None and rt.kind == "interface":
                port = rt.name
        switches.append({"form": s["form"], "name": s["name"], "class": s["class"], "port": port,
                         "value": hv, "matchIfMissing": mim, "module": t.module if t is not None else None,
                         "evidence": s["evidence"]})
        if port:
            p = ports.setdefault(port, {"name": port, "stub": [], "live": [], "other": [], "module": None, "methods": []})
            side = "stub" if hv == "stub" else "live" if hv == "live" else "other"
            if s["class"] not in [x["class"] for x in p[side]]:
                p[side].append({"class": s["class"], "matchIfMissing": mim, "evidence": s["evidence"]})
        elif (hv == "live" and t is not None and t.kind == "class" and _HTTP.search(t.code)
              and not any(x["name"] in ("Configuration", "RestController", "Controller") for x in t.annotations)):
            clients[t.name] = t
    # 스텁 없이 실연동만 있고 다른 포트의 실연동 구현이 필드로 쓰는 인터페이스는 포트가 아니라 전송 계층이다(SDK 래퍼 등)
    live_fields = {f["type"].split("<")[0] for p in ports.values() for x in p["live"]
                   for lt in [ix.get(x["class"])] if lt is not None for f in lt.field_list}
    for name in [n for n, p in ports.items() if p["live"] and not p["stub"] and n in live_fields]:
        for x in ports.pop(name)["live"]:
            lt = ix.get(x["class"])
            if lt is not None:
                clients[lt.name] = lt
        for sw in switches:
            if sw["port"] == name:
                sw["port"], sw["role"] = None, "client"
    for p in ports.values():
        pt = ix.get(p["name"])
        p["module"] = pt.module if pt is not None else None
        p["evidence"] = ev(pt.file, pt.line, pt.name) if pt is not None else None
    cl = {n: _client_info(t) for n, t in sorted(clients.items())}
    for p in ports.values():
        pt = ix.get(p["name"])
        pm = [m for m in (pt.methods if pt is not None else []) if not m.get("static")]
        for m in pm:
            calls = []
            for live in p["live"]:
                lt = ix.get(live["class"])
                lm = lt.method(m["name"], len(m.get("params") or [])) if lt is not None else None
                for c in _calls_deep(backend, lt, lm):
                    if c.get("type") in cl and c["method"] not in [x["method"] for x in calls if x["client"] == c["type"]]:
                        calls.append({"client": c["type"], "method": c["method"]})
            p["methods"].append({"name": m["name"], "clientCalls": calls, "callers": [], "evidence": ev(pt.file, m["line"], m["name"])})
    fields = []
    for t in pclasses:
        for f in t.field_list:
            if f["name"] == "mode":
                continue
            fields.append({"key": "%s.%s" % (prefix, _kebab(f["name"])), "field": f["name"], "type": f["type"], "class": t.name})
    seen, uniq = set(), []
    for f in fields:
        if f["key"] not in seen:
            seen.add(f["key"])
            uniq.append(f)
    return {"key": key, "prefix": prefix, "modeProperty": prefix + ".mode",
            "propsClasses": [{"name": t.name, "module": t.module, "evidence": ev(t.file, t.line, t.name)} for t in pclasses],
            "modules": sorted({t.module for t in pclasses} | {s["module"] for s in switches if s["module"]}),
            "switches": switches, "ports": sorted(ports.values(), key=lambda p: p["name"]),
            "clients": list(cl.values()), "settings": sorted(uniq, key=lambda f: f["key"])}


def _calls_deep(backend, t, m, depth=0):
    if t is None or m is None:
        return []
    out = []
    for c in backend.calls(t, m):
        if c["kind"] == "private" and depth < 2:
            out += _calls_deep(backend, t, t.method(c["method"], c.get("argc")), depth + 1)
        elif c["kind"] != "throw":
            out.append(c)
    return out


def _env_rank(e):
    order = ("local", "dev", "stage", "staging", "prod", "live")
    return (order.index(e) if e in order else len(order), e)


def deploy_envs(root, apps):
    """배포 매니페스트의 컨테이너 환경 변수 — {앱: {환경: {변수: (값, 근거)}}}.
    환경은 deploy/{앱}/{환경}/*.yaml 의 디렉터리 이름, 아니면 deploy/{앱}/{환경}-*.yaml 의 파일 이름 앞마디다(가정하지 않는다)."""
    out = {}
    for app in apps:
        base = Path(root) / "deploy" / app
        if not base.is_dir():
            continue
        for p in sorted(list(base.glob("*.y*ml")) + list(base.glob("*/*.y*ml"))):
            rel = p.relative_to(root).as_posix()
            env = p.parent.name if p.parent != base else p.name.split("-")[0].split(".")[0]
            try:
                lines = p.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            # 변수가 하나도 없는 매니페스트도 그 환경이 있다는 근거다 — 빠뜨리면 기본값으로 도는 환경이 표에서 사라진다
            out.setdefault(app, {}).setdefault(env, {})
            for i, line in enumerate(lines):
                m = re.match(r"^\s*-\s*name:\s*['\"]?([A-Za-z_][\w]*)['\"]?\s*$", line)
                if not m:
                    continue
                for nxt in lines[i + 1:i + 3]:
                    vm = re.match(r"^\s*value:\s*['\"]?([^'\"#]*?)['\"]?\s*(?:#.*)?$", nxt)
                    if vm:
                        out.setdefault(app, {}).setdefault(env, {})[m.group(1)] = (vm.group(1).strip(), ev(rel, i + 2))
                        break
    return out


def _effective(cells, envs):
    """배포 환경별 실효 mode — 매니페스트 환경 변수가 이기고, 없으면 같은 이름 프로파일 문서, 없으면 기본 문서의 기본값이다."""
    base = cells.get("기본") or {}
    out = {}
    for env, vars_ in envs.items():
        var = base.get("env")
        if var and var in vars_:
            val, e = vars_[var]
            out[env] = {"value": val, "source": "매니페스트 %s" % var, "evidence": e}
        elif env in cells:
            out[env] = {"value": cells[env]["value"], "source": "프로파일 %s" % env, "evidence": cells[env]["evidence"]}
        elif base:
            out[env] = {"value": base.get("value"), "source": "기본값", "evidence": base.get("evidence")}
    return out


def _modes(v, ymls, deploys):
    """앱 × 프로파일의 mode 값과 벤더 설정 키 값(가려서). 벤더를 쓰는 앱은 yml 에 prefix 키가 있거나 전환 지점이 있는 앱이다."""
    apps = {}
    vault = {}
    word = re.compile(r"(?:^|[-_.])%s(?:$|[-_.])" % re.escape(v["key"]))
    for app, files in sorted(ymls.items()):
        docs = []
        for rel, text, fprof in files:
            for prof, d in flatten_yaml(text, fprof):
                docs.append((rel, prof, d))
            for m in re.finditer(r"vault://[^\"'\s]+", text):
                seg = m.group(0).rstrip("/").split("/")
                if word.search(seg[-1]):
                    env = seg[-2] if len(seg) >= 2 else "-"
                    item = vault.setdefault(seg[-1], {"name": seg[-1], "envs": [], "apps": []})
                    if env not in item["envs"]:
                        item["envs"].append(env)
                    if app not in item["apps"]:
                        item["apps"].append(app)
        uses = any(k == v["modeProperty"] or k.startswith(v["prefix"] + ".") for _, _, d in docs for k in d)
        if not uses and app not in v["modules"]:
            continue
        cells, settings = {}, {}
        for rel, prof, d in docs:
            label = prof or "기본"
            if v["modeProperty"] in d:
                val, no = d[v["modeProperty"]]
                ph = _placeholder(val)
                cells[label] = {"raw": val, "value": ph[1] if ph else val, "env": ph[0] if ph else None,
                                "evidence": ev(rel, no)}
            for k, (val, no) in d.items():
                if k.startswith(v["prefix"] + ".") and k != v["modeProperty"]:
                    settings.setdefault(k, {})[label] = dict(mask(k, val), evidence=ev(rel, no))
        apps[app] = {"modes": cells, "settings": settings, "profiles": [p or "기본" for _, p, _ in docs],
                     "deploy": _effective(cells, deploys.get(app) or {})}
    v["apps"] = apps
    v["profiles"] = _profile_order(apps)
    v["deployEnvs"] = sorted({e for a in apps.values() for e in a["deploy"]}, key=_env_rank)
    v["vault"] = sorted(vault.values(), key=lambda x: x["name"])
    known = {f["key"] for f in v["settings"]}
    for a in apps.values():
        for k in a["settings"]:
            if k not in known:
                v["settings"].append({"key": k, "field": None, "type": None, "class": None})
                known.add(k)
    v["settings"].sort(key=lambda f: f["key"])


def _profile_order(apps):
    seen = ["기본"]
    for a in apps.values():
        for p in a["profiles"]:
            if p not in seen:
                seen.append(p)
    return seen


def _touch_types(v):
    ts = set()
    for p in v["ports"]:
        ts.add(p["name"])
        ts.update(x["class"] for side in ("stub", "live", "other") for x in p[side])
    ts.update(c["name"] for c in v["clients"])
    return ts


def _callers(v, backend, md):
    """호출 체인에서 벤더의 포트·구현·클라이언트를 지나는 API. 포트 메서드별로 붙이고, 포트 밖 직접 호출은 클라이언트 연산에 붙인다."""
    touch = _touch_types(v)
    pmeth = {(p["name"], m["name"]): m for p in v["ports"] for m in p["methods"]}
    cops = {(c["name"], o["method"]): o for c in v["clients"] for o in c["operations"]}
    for o in cops.values():
        o["callers"] = []

    def walk(nodes, a):
        for n in nodes:
            t, meth = n.get("type"), n.get("method")
            if t in touch:
                tgt = pmeth.get((t, meth)) or cops.get((t, meth))
                if tgt is None:
                    # 구현 클래스를 직접 부른 경우 — 그 클래스가 구현한 포트의 같은 메서드로 본다
                    for p in v["ports"]:
                        if t in [x["class"] for side in ("stub", "live") for x in p[side]] and (p["name"], meth) in pmeth:
                            tgt = pmeth[(p["name"], meth)]
                if tgt is not None and a["id"] not in [c["api"] for c in tgt["callers"]]:
                    tgt["callers"].append({"api": a["id"], "service": a["service"], "method": a["method"], "path": a["path"],
                                           "title": a.get("title"), "internal": a.get("internal")})
            walk(n.get("children") or [], a)
    for a in md.get("apis") or []:
        walk(a.get("chain") or [], a)
    # 포트를 거친 호출은 체인이 포트에서 멈춘다 — 실연동 구현이 부르는 클라이언트 연산에 그 API 를 옮겨 붙인다
    for p in v["ports"]:
        for m in p["methods"]:
            for cc in m["clientCalls"]:
                o = cops.get((cc["client"], cc["method"]))
                if o is None:
                    continue
                o.setdefault("via", [])
                via = "%s.%s" % (p["name"], m["name"])
                if via not in o["via"]:
                    o["via"].append(via)
                for c in m["callers"]:
                    if c["api"] not in [x["api"] for x in o["callers"]]:
                        o["callers"].append(c)
    jobs = ((md.get("batch") or {}).get("jobs")) or []
    v["jobs"] = sorted({j["name"] for j in jobs for d in j.get("deps") or [] if d.get("type") in touch})


# ── 웹훅 ───────────────────────────────────────────────────────
def _webhooks(backend, md, vendors, wguides):
    gw = backend.gateway or {}
    out = []
    for pub in gw.get("public") or []:
        pat = pub["pattern"]
        apis = [a for a in md.get("apis") or [] if a["path"] == pat or (backend._seg_match(pat, a["path"]) and "*" not in pat)]
        hook_like = "webhook" in pat.lower()
        for a in apis or ([None] if hook_like else []):
            vkey, how = None, None
            if pat in wguides:
                vkey, how = wguides[pat], "가이드 지정"
            elif a is not None:
                cond = a.get("condition") or ""
                for v in vendors:
                    if v["modeProperty"] in cond:
                        vkey, how = v["key"], "전환 조건 (%s)" % v["modeProperty"]
                        break
                if vkey is None:
                    segs = set(re.split(r"[/\-_{}.]+", a["path"].lower()))
                    segs |= {w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", a["controller"])}
                    for v in vendors:
                        if v["key"].lower() in segs:
                            vkey, how = v["key"], "경로·클래스 이름"
                            break
            if vkey is None and not hook_like:
                continue
            # 게이트웨이는 order 순으로 처음 맞는 라우트로 보낸다 — 정확 일치가 없으면 패턴 라우트가 받는다
            routes = ([r for r in gw.get("routes") or [] if pat in r["paths"]]
                      or [r for r in gw.get("routes") or [] if any(backend._seg_match(x, pat) for x in r["paths"])])
            r = routes[0] if routes else None
            mode = None
            if a is not None and a.get("condition"):
                hm = re.search(r'havingValue\s*=\s*"(\w+)"', a["condition"])
                mode = hm.group(1) if hm else None
            out.append({"path": pat, "vendor": vkey, "linkedBy": how, "api": a["id"] if a else None,
                        "service": a["service"] if a else None, "httpMethod": a["method"] if a else None,
                        "handler": "%s.%s" % (a["controller"], a["handler"]) if a else None,
                        "headers": [p.get("wireName") or p["name"] for p in (a["params"]["header"] if a else [])],
                        "mode": mode, "route": r["id"] if r else None, "routeMethods": r["methods"] if r else [],
                        "routeExact": bool(r) and all("*" not in x and "{" not in x for x in r["paths"]),
                        "evidence": [pub["evidence"]] + ([a["evidence"]] if a else []) + ([r["evidence"]] if r else [])})
    return out


# ── 점검 ───────────────────────────────────────────────────────
def _issues(vendors, webhooks, guides, backend):
    issues = []
    for v in vendors:
        k = v["key"]
        for p in v["ports"]:
            if p["stub"] and not p["live"]:
                issues.append({"verdict": "WARN", "kind": "stubOnly", "vendor": k, "text": "%s 에 스텁 구현만 있다" % p["name"]})
            if p["live"] and not p["stub"]:
                issues.append({"verdict": "WARN", "kind": "liveOnly", "vendor": k,
                               "text": "%s 에 실연동 구현만 있다 (stub 에서는 빈이 없다)" % p["name"]})
            dup = [x["class"] for side in ("stub", "live", "other") for x in p[side] if x["matchIfMissing"]]
            if len(dup) > 1:
                issues.append({"verdict": "FAIL", "kind": "dupDefault", "vendor": k,
                               "text": "%s 에 matchIfMissing=true 가 둘 이상이다: %s (같은 타입 빈 둘로 기동 실패)" % (p["name"], ", ".join(dup))})
        for app, a in v["apps"].items():
            if not a["modes"]:
                issues.append({"verdict": "WARN", "kind": "noMode", "vendor": k,
                               "text": "%s 의 어느 프로파일에서도 %s 값을 읽지 못했다" % (app, v["modeProperty"])})
        for p in v["ports"]:
            for m in p["methods"]:
                if not m["callers"] and not v.get("jobs"):
                    issues.append({"verdict": "WARN", "kind": "unused", "vendor": k,
                                   "text": "%s.%s 를 지나는 API·Job 이 없다" % (p["name"], m["name"])})
        if v["titleStatus"] == INFERRED:
            issues.append({"verdict": "WARN", "kind": "noGuide", "vendor": k,
                           "text": "이름 '%s' 는 %s 에서 추정했다 — %s 로 확정한다" % (v["title"], v["titleSource"], GUIDES)})
    for w in webhooks:
        if not w["vendor"]:
            issues.append({"verdict": "WARN", "kind": "orphanHook", "vendor": None,
                           "text": "공개 경로 %s 가 웹훅 모양인데 벤더에 연결되지 않았다" % w["path"]})
        elif w["route"] and not (w["routeExact"] and w["routeMethods"]):
            issues.append({"verdict": "WARN", "kind": "looseRoute", "vendor": w["vendor"],
                           "text": "웹훅 %s 의 게이트웨이 라우트 %s 가 정확 일치·메서드 제한이 아니다" % (w["path"], w["route"])})
    keys = {v["key"] for v in vendors}
    for g in sorted(guides):
        if g not in keys:
            issues.append({"verdict": "WARN", "kind": "staleGuide", "vendor": g, "text": "%s 에 있는데 벤더가 없는 키" % GUIDES})
    return issues


def fill_guides(doc, x):
    """vendor-guides.json 에 없는 벤더만 추정 이름으로 채운다 (요청자 2026-11-16). 사람이 적은 항목은 건드리지 않는다.
    채운 항목은 status=추정 이다 — 사람이 고친 뒤 status 를 지우거나 "확정" 으로 바꾸면 확정이다. 바뀐 게 없으면 None."""
    doc = dict(doc or {})
    guides = dict(doc.get("guides") or {})
    added = False
    for v in x.get("vendors") or []:
        if v["key"] in guides:
            continue
        guides[v["key"]] = {"name": v["title"] or v["key"], "description": v.get("description") or "", "contact": "",
                            "status": GUESS, "source": v.get("titleSource") or "벤더 키"}
        added = True
    if not added:
        return None
    doc["guides"] = guides
    doc.setdefault("note", "벤더 키 → {name, description, contact}. status=추정 은 엔진이 채운 추정이다 — 고친 뒤 status 를 지우거나 \"확정\" 으로 바꾼다. "
                           "webhooks 에 {경로: 벤더 키} 를 적으면 웹훅 연결을 지정한다")
    return doc


def signature(v):
    """문서↔코드 대조용 벤더 요약 — 근거 줄은 뺀다."""
    ops = ";".join("%s.%s=%s %s" % (c["name"], o["method"], o["httpMethod"] or "-", ",".join(o["paths"]) or "-")
                   for c in v["clients"] for o in c["operations"])
    modes = ";".join("%s:%s" % (app, ",".join("%s=%s" % (p, c["value"]) for p, c in sorted(list(a["modes"].items()) + list(a["deploy"].items()))))
                     for app, a in sorted(v["apps"].items()))
    return "%s / %s / %s" % (",".join(p["name"] for p in v["ports"]), ops, modes)
