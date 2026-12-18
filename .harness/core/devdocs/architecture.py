"""소프트웨어 구성도 (C4 Context·Container·Component, 스펙 0078).

재료는 대부분 다른 산출물이 이미 모은 메타데이터다 — 화면(screens)·API 호출 체인·Feign 클라이언트·게이트웨이·
테이블·배치 Job·외부 벤더. 메타데이터에 없는 세 가지만 저장소에서 더 읽는다:
  - 앱 모듈 목록: settings.gradle 의 include ':apps:<이름>' (services 는 테이블·API 가 있는 서비스만 모은다)
  - 호출하는 쪽: 앱 소스가 import 한 internal-client 타입 (feignClients 에는 호출받는 쪽만 있다)
  - 라우트 대상: 게이트웨이 라우트의 uri (backend._gateway 가 읽는다)
사람·표시 이름·설명은 architecture/architecture-guides.json 에서만 받고, 가이드가 자동 값을 이긴다."""

import re
from pathlib import Path

GUIDES = Path("architecture") / "architecture-guides.json"

KIND_LABEL = {"person": "사람", "web": "웹 앱", "gateway": "API 게이트웨이", "service": "서비스", "batch": "배치",
              "database": "DB", "cache": "캐시", "volume": "볼륨", "external": "외부 시스템"}
REL_LABEL = {"uses": "사용", "api": "API 호출", "route": "라우팅", "feign": "Feign", "db": "읽기·쓰기", "cache": "캐시",
             "volume": "파일", "vendor": "외부 연동", "webhook": "웹훅", "manual": "수기"}
DEFAULT_TECH = {"gateway": "Spring Cloud Gateway", "service": "Spring Boot", "batch": "Spring Batch", "database": "RDB",
                "cache": "Redis", "volume": "PersistentVolume"}
APP_INCLUDE = re.compile(r"""include\s*\(?\s*['"]:apps:([\w.-]+)['"]""")
URI_REF = re.compile(r"\$\{([A-Z][A-Z0-9_]*_SERVICE_URI)(?::([^}]*))?\}")
DOMAIN_RE = re.compile(r"/(?:api|internal)/v\d+/([^/]+)/")
IMPORT_RE = re.compile(r"^import\s+([\w.]+)\.(\w+)\s*;", re.M)


def _ev(file, line=None, symbol=None):
    e = {"file": file}
    if line:
        e["line"] = line
    if symbol:
        e["symbol"] = symbol
    return e


def _read(p):
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _line_of(text, pos):
    return text.count("\n", 0, pos) + 1


# ── 저장소에서 더 읽는 것 ───────────────────────────────────────────
def app_modules(be):
    """settings.gradle 의 앱 모듈. 주석 줄은 건너뛴다."""
    for name in ("settings.gradle", "settings.gradle.kts"):
        p = be / name
        if p.is_file():
            out = []
            for n, line in enumerate(_read(p).split("\n"), 1):
                if line.strip().startswith("//"):
                    continue
                for m in APP_INCLUDE.finditer(line):
                    out.append({"key": m.group(1), "evidence": _ev(name, n)})
            return out
    return [{"key": d.name, "evidence": _ev("apps/%s" % d.name)} for d in sorted((be / "apps").glob("*")) if (d / "src").is_dir()]


def app_kind(key):
    k = key.lower()
    return "gateway" if "gateway" in k else "batch" if "batch" in k else "service"


def _yml_path(app):
    return "apps/%s/src/main/resources/application.yml" % app


def server_port(text):
    """최상위 server: 블록의 port. 자리표시면 기본값을 쓴다."""
    in_server = False
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            in_server = line.rstrip() == "server:"
            continue
        if in_server:
            m = re.match(r"\s+port:\s*(?:\$\{[^:}]+:)?(\d+)", line)
            if m and len(line) - len(line.lstrip()) <= 2:
                return int(m.group(1))
    return None


def service_of_env(env, apps):
    """MEMBER_SERVICE_URI → member-service. 앱 모듈에 없으면 None."""
    name = env[:-len("_URI")].lower().replace("_", "-")
    return name if name in apps else None


def resolve_uri(uri, apps, ports):
    """라우트 uri 의 대상 앱. 환경 변수 이름 → lb:// 이름 → 기본 주소 포트 순서로 본다."""
    if not uri:
        return None, None
    m = URI_REF.search(uri)
    if m:
        hit = service_of_env(m.group(1), apps)
        if hit:
            return hit, "환경 변수 %s" % m.group(1)
        uri = m.group(2) or ""
    lb = re.match(r"lb://([\w.-]+)", uri)
    if lb and lb.group(1) in apps:
        return lb.group(1), "lb://"
    pm = re.search(r":(\d+)(?:/|$)", uri)
    if pm:
        port = int(pm.group(1))
        hits = [a for a, p in ports.items() if p == port]
        if len(hits) == 1:
            return hits[0], "기본 주소 포트 %d" % port
    return None, None


def route_id_target(route_id, apps):
    """uri 로 정하지 못한 라우트 — 하네스 게이트웨이 생성기의 id 규칙({서비스} 또는 {서비스}-…)으로 찾는다. 가장 긴 앱 이름이 이긴다."""
    hits = [a for a in apps if route_id == a or route_id.startswith(a + "-")]
    if not hits:
        return None, None
    return max(hits, key=len), "라우트 id"


def uri_keys(text, rel, apps):
    """앱 yml 의 다른 서비스 주소 키 → {대상 앱: 근거}."""
    out = {}
    for m in URI_REF.finditer(text):
        tgt = service_of_env(m.group(1), apps)
        if tgt and tgt not in out:
            out[tgt] = {"env": m.group(1), "evidence": _ev(rel, _line_of(text, m.start()), m.group(1))}
    return out


def datasource_ref(text, rel):
    """datasource url 의 자리표시 이름 — 값은 싣지 않는다 (Vault·환경 변수)."""
    for m in re.finditer(r"^\s+url:\s*(\$\{[^}]*\})", text, re.M):
        if "db" in m.group(1).lower() or "datasource" in m.group(1).lower():
            return {"ref": m.group(1), "evidence": _ev(rel, _line_of(text, m.start()))}
    return None


def _client_pkgs(feign):
    """Feign 클라이언트 타입 이름 → (패키지, 대상 서비스, 근거)."""
    out = {}
    for f in feign:
        file = (f.get("evidence") or {}).get("file") or ""
        m = re.search(r"src/main/java/(.+)/\w+\.java$", file)
        pkg = m.group(1).replace("/", ".") if m else None
        out.setdefault(f["client"], {"pkg": pkg, "service": f["service"], "endpoints": set(), "file": file, "line": (f.get("evidence") or {}).get("line")})
        out[f["client"]]["endpoints"].add("%s %s" % (f["method"], f["path"]))
    return out


def client_imports(be, app, clients):
    """앱 소스가 import 한 internal-client 타입 → 첫 근거."""
    found = {}
    # 앱 모듈 안에 직접 선언한 Feign 클라이언트 — import 없이 같은 모듈에서 쓴다
    for name, c in clients.items():
        if (c.get("file") or "").startswith("apps/%s/" % app):
            found[name] = _ev(c["file"], c.get("line"), name)
    root = be / "apps" / app / "src" / "main" / "java"
    if not root.is_dir():
        return found
    names = re.compile(r"\b(%s)\b" % "|".join(sorted(map(re.escape, clients), key=len, reverse=True))) if clients else None
    for p in sorted(root.rglob("*.java")):
        text = _read(p)
        rel = p.relative_to(be).as_posix()
        other = set()   # 같은 이름의 다른 패키지 타입을 import 한 파일은 이름만으로 잇지 않는다
        for m in IMPORT_RE.finditer(text):
            c = clients.get(m.group(2))
            if c and (c["pkg"] is None or c["pkg"] == m.group(1)):
                if m.group(2) not in found:
                    found[m.group(2)] = _ev(rel, _line_of(text, m.start()), m.group(2))
            else:
                other.add(m.group(2))
        # import 없이 쓰는 경우(와일드카드 import·같은 패키지) — 타입 이름이 코드에 나오면 잇는다
        for m in (names.finditer(text) if names else ()):
            n = m.group(1)
            if n not in found and n not in other:
                found[n] = _ev(rel, _line_of(text, m.start()), n)
    return found


def volumes(be, app):
    """배포 매니페스트에서 PVC 로 마운트한 경로. 운영 → 스테이지 → 개발 순서로 처음 찾은 판 하나만 본다."""
    d = be / "deploy" / app
    files = sorted(d.glob("*deployment*.y*ml"), key=lambda p: (0 if p.name.startswith("prod") else 1 if p.name.startswith("stage") else 2, p.name))
    for p in files:
        text = _read(p)
        claims = {m.group(1): (m.group(2), _line_of(text, m.start()))
                  for m in re.finditer(r"-\s*name:\s*(\S+)\s*\n\s*persistentVolumeClaim:\s*\n\s*claimName:\s*(\S+)", text)}
        if not claims:
            continue
        mounts = {}
        for m in re.finditer(r"-\s*name:\s*(\S+)\s*\n\s*mountPath:\s*(\S+)", text):
            if m.group(1) in claims:
                mounts.setdefault(m.group(1), []).append(m.group(2))
        rel = p.relative_to(be).as_posix()
        return [{"claim": c, "volume": v, "mounts": mounts.get(v, []), "evidence": _ev(rel, ln, c)} for v, (c, ln) in sorted(claims.items())]
    return []


# ── 컴포넌트 ─────────────────────────────────────────────────────
def domain_of(file):
    """컨트롤러 파일 경로의 도메인 패키지. (api|internal)/v<n>/<도메인>/ 이 아니면 controller 디렉터리의 부모."""
    m = DOMAIN_RE.search(file or "")
    if m:
        return m.group(1)
    parts = (file or "").split("/")[:-1]
    if "controller" in parts:
        i = len(parts) - 1 - parts[::-1].index("controller")
        if i > 0:
            return parts[i - 1]
    return parts[-1] if parts else "-"


def _norm(path):
    return re.sub(r"\{[^}]*\}", "{}", path or "")


def _walk(nodes, kind):
    for n in nodes or []:
        if n.get("kind") == kind:
            yield n
        yield from _walk(n.get("children"), kind)


def _port_vendor(vendors):
    out = {}
    for v in vendors:
        for p in v.get("ports") or []:
            out[p["name"]] = v["key"]
        for c in v.get("clients") or []:
            out[c["name"]] = v["key"]
    return out


def _vendor_callers(ext):
    """외부 연동 메타데이터에서 벤더를 부르는 API id·Job 이름. 포트를 거친 호출은 체인이 포트에서 멈추므로
    API 의 체인(`external`)만으로는 빠진다 — 외부 연동 분석이 포트 메서드·클라이언트 연산마다 모은 호출자를 쓴다 (스펙 0081)."""
    apis, jobs = {}, {}
    for v in (ext or {}).get("vendors") or []:
        for p in v.get("ports") or []:
            for m in p.get("methods") or []:
                for c in m.get("callers") or []:
                    apis.setdefault(c["api"], set()).add(v["key"])
        for cl in v.get("clients") or []:
            for o in cl.get("operations") or []:
                for c in o.get("callers") or []:
                    apis.setdefault(c["api"], set()).add(v["key"])
        for j in v.get("jobs") or []:
            jobs.setdefault(j, set()).add(v["key"])
    return apis, jobs


def port_feign(backend, md):
    """API 체인이 인터페이스에서 멈춘 자리 → 같은 앱 구현의 같은 메서드가 부르는 Feign. {API id: [feign 노드]}.
    호출 체인은 구현이 저장소 전체에서 하나일 때만 따라간다. 공통 모듈의 포트를 앱마다 구현하면 체인이 포트에서 멈춘다 (스펙 0081)."""
    out = {}
    if backend is None:
        return out
    ix = backend.ix

    def feigns(nodes):
        for n in nodes or []:
            if n.get("kind") == "feign":
                yield n
            yield from feigns(n.get("children"))

    def walk(nodes, a, acc):
        for n in nodes or []:
            if n.get("kind") == "component" and not n.get("children"):
                t = ix.get(n.get("type") or "")
                if t is not None and t.kind == "interface":
                    for impl in sorted((i for i in ix.implementations(t) if i.module == a["service"]), key=lambda i: i.file):
                        mm = impl.method(n.get("method"), n.get("argc"))
                        for f in feigns(backend.chain(impl, mm) if mm else []):
                            acc.append({"client": f["type"], "method": f["method"], "target": f.get("target")})
            walk(n.get("children"), a, acc)
    for a in md.get("apis") or []:
        acc = []
        walk(a.get("chain"), a, acc)
        if acc:
            out[a["id"]] = acc
    return out


def components(md, imports_by_app, clients, app_keys, via_port=None):
    """앱마다 도메인 패키지 컴포넌트. 배치 앱은 Job 이 컴포넌트다."""
    pv = _port_vendor((md.get("external") or {}).get("vendors") or [])
    v_apis, v_jobs = _vendor_callers(md.get("external"))
    via_port = via_port or {}
    callers_of = {}   # (서비스, METHOD, 경로) → {호출 앱: 클라이언트 집합}
    for app, imps in imports_by_app.items():
        for cname in imps:
            c = clients[cname]
            for ep in c["endpoints"]:
                meth, path = ep.split(" ", 1)
                callers_of.setdefault((c["service"], meth, _norm(path)), {}).setdefault(app, set()).add(cname)
    tables_of = {t["name"]: t for t in md.get("tables") or []}
    out = {}
    for a in md.get("apis") or []:
        if a["service"] not in app_keys:
            continue
        dom = domain_of((a.get("evidence") or {}).get("file"))
        key = "%s:%s" % (a["service"], dom)
        c = out.setdefault(key, {"key": key, "app": a["service"], "domain": dom, "kind": "domain", "public": [], "internal": [],
                                 "tables": set(), "feign": {}, "vendors": set(), "redis": False, "callers": set(), "callerClients": {},
                                 "gateway": False, "package": None})
        if c["package"] is None:
            f = (a.get("evidence") or {}).get("file") or ""
            m = re.search(r"(.*/(?:api|internal)/v\d+/%s)/" % re.escape(dom), f)
            c["package"] = (m.group(1) if m else f.rsplit("/", 2)[0])
        (c["internal"] if a.get("internal") else c["public"]).append(a["id"])
        if not a.get("internal"):
            c["gateway"] = True
        c["tables"].update(t for t in a.get("tables") or [] if t in tables_of)
        for f in (a.get("feign") or []) + via_port.get(a["id"], []):
            tgt = (f.get("target") or {}).get("service")
            if tgt and tgt != a["service"]:
                c["feign"].setdefault(tgt, set()).add("%s.%s" % (f["client"], f["method"]))
        for x in a.get("external") or []:
            v = pv.get(x.get("client"))
            if v:
                c["vendors"].add(v)
        c["vendors"] |= v_apis.get(a["id"], set())
        if any(True for _ in _walk(a.get("chain"), "redis")):
            c["redis"] = True
        if a.get("internal"):
            # 들어오는 호출은 METHOD + 경로로 짝짓는다. 메서드 이름은 여러 클라이언트에 겹친다 (confirmLogin)
            for s, cl in callers_of.get((a["service"], a["method"], _norm(a["path"])), {}).items():
                if s != a["service"]:
                    c["callers"].add(s)
                    c["callerClients"].setdefault(s, set()).update(cl)
    for j in (md.get("batch") or {}).get("jobs") or []:
        if j.get("module") not in app_keys:
            continue
        key = "%s:%s" % (j["module"], j["name"])
        c = {"key": key, "app": j["module"], "domain": j["name"], "kind": "job", "title": j.get("title"), "public": [], "internal": [],
             "tables": set(), "feign": {}, "vendors": set(v_jobs.get(j["name"], set())), "redis": False, "callers": set(),
             "callerClients": {}, "gateway": False, "package": (j.get("evidence") or {}).get("file", "").rsplit("/", 2)[0]}
        for d in j.get("deps") or []:
            for call in d.get("calls") or []:
                if call.get("service") and call["service"] != j["module"]:
                    c["feign"].setdefault(call["service"], set()).add("%s.%s" % (d["type"], call["method"]))
        out[key] = c
    res = []
    for c in sorted(out.values(), key=lambda c: (c["app"], c["domain"])):
        c["tables"] = sorted(c["tables"])
        c["feign"] = {k: sorted(v) for k, v in sorted(c["feign"].items())}
        c["vendors"] = sorted(c["vendors"])
        c["callers"] = sorted(c["callers"])
        c["callerClients"] = {k: sorted(v) for k, v in sorted(c["callerClients"].items())}
        res.append(c)
    return res


# ── 조립 ──────────────────────────────────────────────────────────
def _mode_summary(app_modes):
    """벤더 apps[<앱>].deploy → 'dev live · prod live'."""
    dep = (app_modes or {}).get("deploy") or {}
    vals = {e: (v or {}).get("value") for e, v in dep.items() if (v or {}).get("value")}
    if not vals:
        return None
    if len(set(vals.values())) == 1:
        return "전 환경 %s" % next(iter(vals.values()))
    return " · ".join("%s %s" % (e, vals[e]) for e in sorted(vals))


def analyze(be, backend, md, guides):
    be = Path(be)
    guides = guides or {}
    gel = guides.get("elements") or {}
    protocols = {k: v for k, v in (guides.get("protocols") or {}).items() if v}
    mods = app_modules(be)
    app_keys = [m["key"] for m in mods]
    if not app_keys:
        return {"present": False}
    texts = {a: _read(be / _yml_path(a)) for a in app_keys}
    ports = {a: server_port(t) for a, t in texts.items()}
    elements, rels, issues = [], [], []

    def add_el(key, kind, auto_name, evidence=None, tech=None, port=None, extra=None, source="auto"):
        g = gel.get(key) or {}
        el = {"key": key, "kind": kind, "name": g.get("name") or auto_name, "nameSource": "guide" if g.get("name") else source,
              "description": g.get("description") or "", "tech": g.get("tech") or tech or DEFAULT_TECH.get(kind) or "",
              "port": port, "evidence": evidence, "source": source}
        if extra:
            el.update(extra)
        elements.append(el)
        return el

    def add_rel(src, dst, kind, text="", count=None, evidence=None):
        rels.append({"from": src, "to": dst, "kind": kind, "text": text, "count": count, "evidence": evidence or []})

    # 앱 컨테이너
    for m in mods:
        a = m["key"]
        add_el(a, app_kind(a), a, evidence=m["evidence"], port=ports.get(a))
    gateway = next((a for a in app_keys if app_kind(a) == "gateway"), None)

    # 웹 앱 — 화면이 부르는 API 수
    screens = md.get("screens") or []
    for app in sorted({s.get("app") for s in screens if s.get("app")}):
        sc = [s for s in screens if s.get("app") == app]
        apis = {c.get("apiId") for s in sc for c in s.get("apis") or [] if c.get("apiId")}
        add_el(app, "web", app, extra={"screens": len(sc)})
        if gateway:
            add_rel(app, gateway, "api", "API %d개" % len(apis), len(apis))
        else:
            by = {}
            for aid in apis:
                svc = aid.split(".", 1)[0]
                by[svc] = by.get(svc, 0) + 1
            for svc, n in sorted(by.items()):
                add_rel(app, svc, "api", "API %d개" % n, n)

    # 게이트웨이 → 서비스
    gw = (backend.gateway if backend else None) or md.get("gateway") or {}
    pub = {p["pattern"] for p in gw.get("public") or []}
    by_target = {}
    for r in gw.get("routes") or []:
        tgt, how = resolve_uri(r.get("uri"), app_keys, ports)
        if not tgt:
            tgt, how = route_id_target(r["id"], app_keys)
        if not tgt:
            issues.append({"kind": "routeUnresolved", "target": r["id"], "detail": "라우트 uri %s 의 대상 앱을 정하지 못했다" % (r.get("uri") or "(없음)"),
                           "evidence": r.get("evidence")})
            continue
        b = by_target.setdefault(tgt, {"routes": 0, "public": 0, "evidence": []})
        b["routes"] += 1
        b["public"] += 1 if any(p in pub for p in r.get("paths") or []) else 0
        b["evidence"].append(r.get("evidence"))
    if gateway:
        for tgt, b in sorted(by_target.items()):
            add_rel(gateway, tgt, "route", "라우트 %d개%s" % (b["routes"], " · 공개 %d" % b["public"] if b["public"] else ""), b["routes"],
                    [e for e in b["evidence"] if e][:1])

    # 서비스 → 서비스 (internal-client import)
    clients = _client_pkgs(md.get("feignClients") or [])
    imports_by_app = {}
    for a in app_keys:
        imps = client_imports(be, a, clients)
        imports_by_app[a] = imps
        by = {}
        for cname, ev in imps.items():
            c = clients[cname]
            if c["service"] == a:
                continue
            t = by.setdefault(c["service"], {"clients": set(), "endpoints": set(), "evidence": []})
            t["clients"].add(cname)
            t["endpoints"] |= c["endpoints"]
            t["evidence"].append(ev)
        declared = uri_keys(texts[a], _yml_path(a), app_keys)
        for tgt, t in sorted(by.items()):
            add_rel(a, tgt, "feign", "클라이언트 %d · 엔드포인트 %d" % (len(t["clients"]), len(t["endpoints"])), len(t["endpoints"]), t["evidence"][:1])
            if tgt not in declared and app_kind(a) != "gateway":
                issues.append({"kind": "uriMissing", "target": "%s → %s" % (a, tgt),
                               "detail": "%s 를 부르는데 %s 에 주소 키가 없다" % (", ".join(sorted(t["clients"])), _yml_path(a)), "evidence": t["evidence"][0]})
        if app_kind(a) != "gateway":
            for tgt, d in sorted(declared.items()):
                if tgt != a and tgt not in by:
                    issues.append({"kind": "uriUnused", "target": "%s → %s" % (a, tgt),
                                   "detail": "주소 키 %s 가 있는데 %s 의 클라이언트를 import 하지 않는다" % (d["env"], tgt), "evidence": d["evidence"]})

    # DB — 테이블을 가진 서비스마다 하나
    tbl = {}
    for t in md.get("tables") or []:
        tbl.setdefault(t["service"], []).append(t["name"])
    for svc in sorted(tbl):
        if svc not in app_keys:
            continue
        ds = datasource_ref(texts.get(svc, ""), _yml_path(svc))
        key = "%s-db" % svc
        add_el(key, "database", "%s DB" % svc, evidence=(ds or {}).get("evidence"), extra={"tables": len(tbl[svc]), "ref": (ds or {}).get("ref"), "owner": svc})
        add_rel(svc, key, "db", "테이블 %d개" % len(tbl[svc]), len(tbl[svc]))

    # 캐시 — 호출 체인에 redis 노드가 있는 서비스
    rs = {}
    for a in md.get("apis") or []:
        for n in _walk(a.get("chain"), "redis"):
            rs.setdefault(a["service"], {"apis": set(), "evidence": _ev(n.get("file"), n.get("line"), n.get("type"))})["apis"].add(a["id"])
    if rs:
        add_el("redis", "cache", "Redis", evidence=next(iter(rs.values()))["evidence"])
        for svc, r in sorted(rs.items()):
            add_rel(svc, "redis", "cache", "API %d개" % len(r["apis"]), len(r["apis"]), [r["evidence"]])

    # 볼륨 — 배포 매니페스트의 PVC
    for a in app_keys:
        for v in volumes(be, a):
            key = "volume:%s" % v["claim"]
            if not any(e["key"] == key for e in elements):
                add_el(key, "volume", v["claim"], evidence=v["evidence"], extra={"mounts": []})
            el = next(e for e in elements if e["key"] == key)
            el["mounts"] = sorted(set(el["mounts"]) | set(v["mounts"]))
            add_rel(a, key, "volume", ", ".join(v["mounts"][:2]) + (" 외 %d" % (len(v["mounts"]) - 2) if len(v["mounts"]) > 2 else ""),
                    len(v["mounts"]), [v["evidence"]])

    # 외부 시스템 — 외부시스템 연동 명세서의 벤더·웹훅
    ext = md.get("external") or {}
    for v in ext.get("vendors") or []:
        # 통신 방식 — 가이드가 이기고, 없으면 HTTP 라이브러리를 쓰는 클라이언트가 있을 때만 HTTPS 다. 그 밖에는 짓지 않는다 (스펙 0081)
        # 클라이언트 목록에는 SDK 래퍼(소켓 전문 등)도 들어 있다 — 외부 연동 분석이 HTTP 라이브러리를 확인한 클라이언트(transport=HTTP)만 센다
        proto = protocols.get(v["key"]) or ("HTTPS" if any(c.get("transport") == "HTTP" for c in v.get("clients") or []) else "")
        add_el(v["key"], "external", v.get("title") or v["key"], evidence=(v.get("ports") or [{}])[0].get("evidence"),
               extra={"vendor": True, "protocol": proto,
                      "protocolSource": "guide" if protocols.get(v["key"]) else ("auto" if proto else "")})
        if not (gel.get(v["key"]) or {}).get("description") and v.get("description"):
            elements[-1]["description"] = v["description"]
        for app in sorted((v.get("apps") or {})):
            if app in app_keys:
                add_rel(app, v["key"], "vendor", _mode_summary(v["apps"][app]) or "", None)
    for w in ext.get("webhooks") or []:
        if w.get("vendor") and gateway:
            add_rel(w["vendor"], gateway, "webhook", "%s %s" % (w.get("httpMethod") or "", w.get("path") or ""), None, (w.get("evidence") or [])[:1])
            rels[-1]["api"] = w.get("api")

    # 수기 외부 시스템 — 코드로 잡히지 않는 것
    for s in guides.get("systems") or []:
        if not s.get("key"):
            continue
        add_el(s["key"], s.get("kind") or "external", s.get("name") or s["key"], source="guide",
               extra={"vendor": False})
        for u in s.get("usedBy") or []:
            add_rel(u, s["key"], "manual", s.get("label") or "", None)
        for u in s.get("calls") or []:
            add_rel(s["key"], u, "manual", s.get("label") or "", None)

    # 사람
    people = []
    for p in guides.get("people") or []:
        if not p.get("key"):
            continue
        people.append({"key": p["key"], "kind": "person", "name": p.get("name") or p["key"], "description": p.get("description") or "",
                       "uses": [u for u in p.get("uses") or []], "source": "guide"})
        for u in p.get("uses") or []:
            add_rel(p["key"], u, "uses", p.get("label") or "", None)
    if not people:
        issues.append({"kind": "noPeople", "target": GUIDES.as_posix(), "detail": "사람(액터)이 없다 — people 에 적는다", "evidence": None})

    comps = components(md, imports_by_app, clients, set(app_keys), port_feign(backend, md))
    # 웹훅을 받는 컴포넌트 — 외부 연동 메타데이터가 웹훅 경로에 이은 API 가 속한 컴포넌트다
    comp_of_api = {aid: c["key"] for c in comps for aid in c["public"] + c["internal"]}
    for r in rels:
        if r["kind"] == "webhook":
            ck = comp_of_api.get(r.pop("api", None))
            r["app"], r["component"] = (ck.split(":", 1)[0], ck) if ck else (None, None)
    keys = {e["key"] for e in elements} | {p["key"] for p in people}
    for k in sorted(gel):
        # 컴포넌트 키(`앱:도메인`)도 elements 로 이름·설명을 받으므로 낡은 키가 아니다
        if k not in keys and k not in {c["key"] for c in comps}:
            issues.append({"kind": "staleGuide", "target": k, "detail": "가이드 elements 에 있는데 수집 결과에 없다", "evidence": None})
    for r in rels:
        for end in ("from", "to"):
            if r[end] not in keys:
                issues.append({"kind": "staleGuide", "target": r[end], "detail": "관계의 한쪽 끝(%s)이 구성 요소에 없다" % r[end], "evidence": None})

    for c in comps:
        g = gel.get(c["key"]) or {}
        c["name"] = g.get("name") or c.get("title") or c["domain"]
        c["nameSource"] = "guide" if g.get("name") else ("auto" if not c.get("title") else "batch")
        c["description"] = g.get("description") or ""
    sysg = guides.get("system") or {}
    labels = _labels(guides)
    issues += label_issues(rels, comps, labels)
    return {"present": True, "guidesFile": GUIDES.as_posix(), "system": {"name": sysg.get("name") or "", "description": sysg.get("description") or ""},
            "guideMeta": {k: guides.get(k) for k in ("status", "reviewedBy", "updatedAt")},
            "elements": elements, "people": people, "relations": rels, "components": comps, "issues": issues,
            "purposes": _purposes(guides), "labels": labels}


PURPOSE_KEYS = ("feign", "feignClients", "vendors", "webhooks")


def _purposes(guides):
    """Feign·외부 연동의 목적 문장. 코드로 알 수 없어 가이드 purposes 에서만 받는다. 빈 문장은 없는 것으로 본다 (스펙 0081)."""
    p = (guides or {}).get("purposes") or {}
    return {k: {kk: vv for kk, vv in sorted((p.get(k) or {}).items()) if isinstance(vv, str) and vv.strip()} for k in PURPOSE_KEYS}


LABEL_KEYS = PURPOSE_KEYS + ("componentVendors",)
INFERRED_STATUS = "추정"


def _labels(guides):
    """선 위 짧은 문구 (스펙 0115). 문자열은 확정, {text, status: "추정"} 은 분석자 초안이다. status 가 "추정" 이 아닌 객체는 확정으로 읽고,
    빈 문구는 없는 것으로 본다. 반환: {키: {항목: {"text", "inferred"}}}"""
    lb = (guides or {}).get("labels") or {}
    out = {}
    for k in LABEL_KEYS:
        items = {}
        for kk, vv in sorted((lb.get(k) or {}).items()):
            if isinstance(vv, str) and vv.strip():
                items[kk] = {"text": vv.strip(), "inferred": False}
            elif isinstance(vv, dict) and isinstance(vv.get("text"), str) and vv["text"].strip():
                items[kk] = {"text": vv["text"].strip(), "inferred": vv.get("status") == INFERRED_STATUS}
        out[k] = items
    return out


def call_targets(rels, comps):
    """목적 문장·짧은 문구가 있어야 하는 호출. purposes 와 labels 가 같은 대상을 쓴다 (componentVendors 는 선택 키라 빠진다)."""
    return {"feign": {"%s>%s" % (r["from"], r["to"]) for r in rels if r["kind"] == "feign"},
            "feignClients": {m.split(".", 1)[0] for c in comps for ms in c["feign"].values() for m in ms} |
                            {cl for c in comps for cls in (c.get("callerClients") or {}).values() for cl in cls},
            "vendors": {"%s>%s" % (r["from"], r["to"]) for r in rels if r["kind"] == "vendor"},
            "webhooks": {r["from"] for r in rels if r["kind"] == "webhook"}}


def label_issues(rels, comps, labels):
    """문구가 없는 호출(noLabel)·문구가 추정인 호출(guessLabel)·수집 결과에 없는 labels 키(staleGuide) (스펙 0115)."""
    want = call_targets(rels, comps)
    want["componentVendors"] = {"%s>%s" % (c["key"], v) for c in comps for v in c["vendors"]}
    out = []
    for k in PURPOSE_KEYS:
        for x in sorted(want[k] - set(labels[k])):
            out.append({"kind": "noLabel", "target": "labels.%s %s" % (k, x), "detail": "선 위 문구가 없다 — 가이드 초안 단계에서 채운다", "evidence": None})
    for k in LABEL_KEYS:
        for x, v in labels[k].items():
            if x not in want[k]:
                out.append({"kind": "staleGuide", "target": "labels.%s %s" % (k, x), "detail": "가이드 labels 에 있는데 수집 결과에 없다", "evidence": None})
            elif v["inferred"]:
                out.append({"kind": "guessLabel", "target": "labels.%s %s" % (k, x), "detail": "선 위 문구가 추정이다 — 값을 문자열로 바꾸면 확정된다",
                            "evidence": None})
    return out


def label_proposals(arch):
    """문구가 없는 호출 — 값은 비워 둔다. 분석자가 가이드 labels 에 {text, status: "추정"} 으로 채운다 (스펙 0115)."""
    want = call_targets(arch.get("relations") or [], arch.get("components") or [])
    have = arch.get("labels") or {}
    return {k: {x: "" for x in sorted(want[k] - set(have.get(k) or {}))} for k in PURPOSE_KEYS}


# ── 비교 서명 ─────────────────────────────────────────────────────
def signature(arch):
    """변경 비교 — 구성 요소와 관계의 존재만 본다. 건수는 API 하나에도 흔들리므로 빼고(스펙 0078 A6), 근거 줄도 뺀다."""
    out = {}
    for e in (arch.get("elements") or []) + (arch.get("people") or []):
        out["요소 %s" % e["key"]] = "%s|%s" % (e["kind"], e["name"])
    for r in arch.get("relations") or []:
        out["관계 %s → %s (%s)" % (r["from"], r["to"], r["kind"])] = "1"
    for c in arch.get("components") or []:
        out["컴포넌트 %s" % c["key"]] = "|".join([c["name"], ",".join(sorted(c["feign"])), ",".join(c["vendors"]), ",".join(c["callers"]),
                                               "redis" if c["redis"] else "", "gw" if c["gateway"] else ""])
    return out


def proposals(arch, guides):
    """가이드에 설명이 없는 구성 요소 — 문장은 비워 둔다. 사람이 채워 elements 로 옮긴다."""
    gel = (guides or {}).get("elements") or {}
    out = {}
    for e in arch.get("elements") or []:
        if not (gel.get(e["key"]) or {}).get("description"):
            out[e["key"]] = {"name": e["name"], "description": "", "tech": e.get("tech") or ""}
    return out


def purpose_proposals(arch):
    """목적 문장이 빈 호출과 통신 방식을 정하지 못한 벤더 — 값은 비워 둔다. 사람이 채워 가이드의 purposes·protocols 로 옮긴다."""
    have = arch.get("purposes") or {}
    want = call_targets(arch.get("relations") or [], arch.get("components") or [])
    out = {k: {x: "" for x in sorted(v - set(have.get(k) or {}))} for k, v in want.items()}
    out["protocols"] = {e["key"]: "" for e in arch.get("elements") or [] if e["kind"] == "external" and e.get("vendor") and not e.get("protocol")}
    return out
