"""프론트 분석 — Next App Router 화면·권한·API 호출·화면 이동 (스펙 0046).

화면 분류 기준:
  page.tsx                      화면 (screen)
  @slot/…/page.tsx, (.)x/page   모달 화면 (modal) — 병렬·인터셉트 라우트
  layout.tsx                    레이아웃 (layout) — 화면이 아니라 화면을 감싸는 틀
  그 밖의 컴포넌트·다이얼로그       화면이 아니다. 소속 화면의 구성 요소다

관련 API 는 페이지에서 import 를 **가져온 이름 단위로** 따라가 도달한 `services/<도메인>` 함수만 붙인다.
파일 단위로 따라가면 barrel(index.ts)과 도메인 훅 파일 하나가 그 도메인의 API 전부를 끌고 와서,
감사로그 화면에 역할 삭제 API 가 붙는 식의 오답이 나온다 (M&ALIST 실측).
"""

import json
import re
from pathlib import Path

from core.devdocs.model import CONFIRMED, MISMATCH, UNKNOWN, ev, line_of

EXTS = (".tsx", ".ts", ".jsx", ".js")
IMPORT = re.compile(r"""\b(import|export)\s+(type\s+)?([\s\S]*?)\s*from\s+['"]([^'"]+)['"]""")
DYN_IMPORT = re.compile(r"""import\(\s*['"]([^'"]+)['"]\s*\)""")
HTTP = re.compile(r"\b\w*(?:[hH]ttp[cC]lient|[aA]pi|axios|[cC]lient)\.(get|post|put|patch|delete)\s*(?:<[\s\S]*?>)?\s*\(\s*"
                  r"(?:([A-Z][A-Z0-9_]*_API)\.([A-Z][A-Z0-9_]*)|['\"`]([^'\"`]+)['\"`])")
TOP_DECL = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:const|let|function|class|interface|type|enum)\s+(\w+)", re.M)
IDENT = re.compile(r"\b[A-Za-z_$][\w$]*\b")


def _strip_ts(text):
    """// 주석과 /* */ 주석을 지운다 (문자열은 경로라 남긴다). 줄 수는 보존한다."""
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    return re.sub(r"(?<![:'\"`\\])//[^\n]*", "", text)


def _tpl_to_path(s):
    return re.sub(r"\$\{\s*([\w.]+)\s*\}", lambda m: "{%s}" % m.group(1).split(".")[-1], s).split("?")[0]


def _norm(p):
    return re.sub(r"\{[^}]+\}", "{}", (p or "").rstrip("/") or "/")


def _object_paths(body):
    """객체 리터럴의 `KEY: …` 마다 처음 나오는 경로 리터럴(`/` 로 시작) — 블록 화살표 함수 본문도 본다."""
    keys = list(re.finditer(r"(?m)^\s*([A-Z][A-Z0-9_]*)\s*:", body))
    out = []
    for i, k in enumerate(keys):
        end = keys[i + 1].start() if i + 1 < len(keys) else len(body)
        lit = re.search(r"[`'\"](/[^`'\"]*)[`'\"]", body[k.end():end])
        if lit:
            out.append((k.group(1), lit.group(1), k.start()))
    return out


def _js_regex(text, start):
    """text[start] 이 `/` 인 정규식 리터럴의 (본문, 끝 오프셋) — 문자 클래스 안의 `/` 를 끝으로 보지 않는다."""
    i, in_class = start + 1, False
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            return text[start + 1:i], i
        elif ch == "\n":
            return None, i
        i += 1
    return None, i


def _js_to_py_regex(body):
    return body.replace("\\/", "/")


class App:
    def __init__(self, root, name, base):
        self.root, self.name, self.base = Path(root), name, Path(base)
        self.base_res = self.base.resolve()
        self.root_res = self.root.resolve()
        self.alias = self._alias()
        self.cache, self.resolved, self.parsed, self.services = {}, {}, {}, {}

    def _alias(self):
        for cfg in ("tsconfig.json", "jsconfig.json"):
            p = self.base / cfg
            if p.is_file():
                try:
                    text = re.sub(r"(?m)^\s*//[^\n]*", "", p.read_text(encoding="utf-8"))
                    paths = json.loads(re.sub(r",\s*([}\]])", r"\1", text)).get("compilerOptions", {}).get("paths", {})
                except (ValueError, OSError):
                    paths = {}
                out = {k[:-1]: (self.base / v[0].rstrip("*")).resolve() for k, v in paths.items() if k.endswith("/*") and v}
                if out:
                    return out
        return {"@/": self.base_res}

    def rel(self, p):
        return Path(p).resolve().relative_to(self.root_res).as_posix()

    def read(self, p):
        p = Path(p)
        if p not in self.cache:
            try:
                self.cache[p] = _strip_ts(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                self.cache[p] = ""
        return self.cache[p]

    def resolve(self, spec, frm):
        key = (spec, str(Path(frm).parent))
        if key in self.resolved:
            return self.resolved[key]
        base = None
        for k, v in self.alias.items():
            if spec.startswith(k):
                base = v / spec[len(k):]
                break
        if base is None and spec.startswith("."):
            base = Path(frm).parent / spec
        found = None
        if base is not None:
            for cand in [base] + [Path(str(base) + e) for e in EXTS] + [base / ("index" + e) for e in EXTS]:
                if cand.is_file():
                    c = cand.resolve()
                    if str(c).startswith(str(self.base_res)):
                        found = c
                    break
        self.resolved[key] = found
        return found

    def parse(self, p):
        """파일 → (imports [(spec, names|None, re_export)], decls {이름: 본문}, default 본문)."""
        if p in self.parsed:
            return self.parsed[p]
        text = self.read(p)
        imports = []
        for m in IMPORT.finditer(text):
            clause = m.group(3)
            names = []
            inner = re.search(r"\{([^}]*)\}", clause)
            if inner:
                names += [re.split(r"\s+as\s+", n.strip())[0].replace("type ", "").strip()
                          for n in inner.group(1).split(",") if n.strip()]
            lead = re.sub(r"\{[^}]*\}", "", clause).replace(",", " ").split()
            star = "*" in clause
            names += [w for w in lead if w not in ("*", "as", "type") and re.match(r"^[A-Za-z_$]", w)]
            imports.append({"spec": m.group(4), "names": None if star else names,
                            "export": m.group(1) == "export", "local": _local_names(clause)})
        for m in DYN_IMPORT.finditer(text):
            imports.append({"spec": m.group(1), "names": None, "export": False, "local": []})
        decls = {}
        heads = list(TOP_DECL.finditer(text))
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            decls.setdefault(h.group(1), "")
            decls[h.group(1)] += text[h.start():end]
        dm = re.search(r"^export\s+default\s+", text, re.M)
        default = text[dm.start():] if dm else ""
        self.parsed[p] = (imports, decls, default)
        return self.parsed[p]


def _local_names(clause):
    """import 절에서 이 파일 안에서 쓰는 이름 (`a as b` 면 b)."""
    out = []
    inner = re.search(r"\{([^}]*)\}", clause)
    if inner:
        for n in inner.group(1).split(","):
            n = n.replace("type ", "").strip()
            if n:
                out.append(re.split(r"\s+as\s+", n)[-1].strip())
    for w in re.sub(r"\{[^}]*\}", "", clause).replace(",", " ").split():
        if w not in ("*", "as", "type") and re.match(r"^[A-Za-z_$]", w):
            out.append(w)
    return out


def _service_module(rel):
    parts = rel.split("/")
    if "services" in parts:
        i = parts.index("services")
        if i + 1 < len(parts) and "." not in parts[i + 1]:
            return "/".join(parts[:i + 2])
    return None


def _service_functions(app, mod_rel):
    """services/<도메인> 의 export 함수 → 호출 [(메서드, 경로, 근거)] (같은 모듈 함수 한 단계 펼침)."""
    if mod_rel in app.services:
        return app.services[mod_rel]
    mod = app.root / mod_rel
    consts, funcs = {}, {}
    files = [f for f in sorted(mod.glob("*.ts")) if not f.name.endswith((".test.ts", ".spec.ts"))]
    for f in files:
        text = app.read(f)
        for om in re.finditer(r"export\s+const\s+([A-Z][A-Z0-9_]*_API)\s*=\s*\{", text):
            end = text.find("} as const", om.end())
            end = end if end > 0 else len(text)
            for key, path, off in _object_paths(text[om.end():end]):
                consts[(om.group(1), key)] = (_tpl_to_path(path),
                                              ev(app.rel(f), line_of(text, om.end() + off), "%s.%s" % (om.group(1), key)))
    for f in files:
        text = app.read(f)
        heads = list(re.finditer(r"^export\s+(?:const\s+(\w+)\s*=|(?:async\s+)?function\s+(\w+))", text, re.M))
        for i, h in enumerate(heads):
            name = h.group(1) or h.group(2)
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            body = text[h.start():end]
            calls = []
            for cm in HTTP.finditer(body):
                at = ev(app.rel(f), line_of(text, h.start() + cm.start()), name)
                if cm.group(2):
                    path, cev = consts.get((cm.group(2), cm.group(3)), (None, None))
                    calls.append({"method": cm.group(1).upper(), "path": path, "const": "%s.%s" % (cm.group(2), cm.group(3)),
                                  "evidence": cev or at})
                else:
                    calls.append({"method": cm.group(1).upper(), "path": _tpl_to_path(cm.group(4)), "const": None,
                                  "evidence": at})
            funcs[name] = {"calls": calls, "body": body}
    out = {}
    for name, fn in funcs.items():
        calls = list(fn["calls"])
        for other, ofn in funcs.items():
            if other != name and re.search(r"\b%s\s*\(" % re.escape(other), fn["body"]):
                calls += [c for c in ofn["calls"] if c not in calls]
        out[name] = calls
    app.services[mod_rel] = out
    return out


def _routes_map(app):
    """ROUTES 상수 → {키: 경로} (`:param` 표기)."""
    for f in sorted(app.base.glob("constants/*.ts")) + sorted(app.base.glob("shared/**/*.ts")):
        text = app.read(f)
        m = re.search(r"export\s+const\s+ROUTES\s*=\s*\{", text)
        if m:
            return {k: re.sub(r"\{(\w+)\}", r":\1", _tpl_to_path(p)) for k, p, _ in _object_paths(text[m.end():])}
    return {}


def _permission_rules(app):
    for f in sorted(app.base.rglob("route-permission.ts")):
        if "node_modules" in f.parts:
            continue
        text = app.read(f)
        m = re.search(r"ROUTE_PERMISSION_RULES[^=]*=\s*\[", text)
        if not m:
            continue
        rules = []
        for pm in re.finditer(r"\{\s*pattern:\s*/", text[m.end():]):
            at = m.end() + pm.end() - 1
            body, end = _js_regex(text, at)
            if body is None:
                continue
            close = text.find("}", end)
            rest = text[end:close]
            access = re.search(r"access:\s*(\w+)", rest)
            path = re.search(r"path:\s*'([^']+)'", rest)
            menu = re.search(r"menuCode:\s*(?:[\w]+\.)?(\w+)", rest)
            rules.append({"regex": _js_to_py_regex(body), "access": access.group(1) if access else None,
                          "path": path.group(1) if path else None, "menuCode": menu.group(1) if menu else None,
                          "editRequired": bool(re.search(r"editRequired:\s*true", rest)),
                          "evidence": ev(app.rel(f), line_of(text, at))})
        return rules
    return None


def _match_rule(rules, url):
    sample = re.sub(r":(\w+)\*?\??", "1", url)
    hits = []
    for r in rules:
        try:
            if re.match(r["regex"], sample):
                hits.append(r)
        except re.error:
            continue
    if not hits:
        return None
    exact = [r for r in hits if r["path"] == url]
    if exact:
        return exact[0]
    return max(hits, key=lambda r: sum(1 for s in (r["path"] or "").split("/") if s and not s.startswith(":")))


def _member_value(app, f, obj, key, depth=0):
    """파일 f 에서 `obj = { key: 값 }` 의 문자열 값을 따라간다 — 값이 다른 상수(`X.Y`)면 그 상수로 간다."""
    if depth > 5 or f is None:
        return None
    text = app.read(f)
    om = re.search(r"\b(?:const|let)\s+%s\b[^=]*=\s*\{" % re.escape(obj), text)
    if om:
        seg = text[om.end():]
        km = re.search(r"(?m)^\s*%s\s*:\s*([^,\n]+)" % re.escape(key), seg)
        if not km:
            return None
        val = km.group(1).strip()
        lit = re.match(r"^(['\"`])(.*)\1$", val)
        if lit:
            return lit.group(2)
        ref = re.match(r"^([A-Za-z_]\w*)\.([A-Za-z_]\w*)$", val)
        if ref:
            return _member_value(app, f, ref.group(1), ref.group(2), depth + 1)
        return None
    imports, _, _ = app.parse(f)
    for imp in imports:
        if obj in imp["local"]:
            return _member_value(app, app.resolve(imp["spec"], f), obj, key, depth + 1)
    return None


def _title(app, page):
    text = app.read(page)
    m = re.search(r"\btitle\s*:\s*(['\"`])([^'\"`]+)\1", text)
    if m:
        return m.group(2), CONFIRMED
    m = re.search(r"\btitle\s*:\s*([A-Za-z_]\w*)\.([A-Za-z_]\w*)", text)
    if m:
        v = _member_value(app, Path(page), m.group(1), m.group(2))
        if v:
            return v, CONFIRMED
    return "", UNKNOWN


def _segments(rel_dir):
    """app/ 아래 디렉토리 → (url, groups, kind)."""
    url, groups, kind = [], [], "screen"
    for s in [s for s in rel_dir.split("/") if s]:
        if re.match(r"^\(\.+\)", s):
            kind = "modal"
            s = re.sub(r"^\(\.+\)", "", s)
            if not s:
                continue
        if s.startswith("(") and s.endswith(")"):
            groups.append(s[1:-1])
            continue
        if s.startswith("@"):
            kind = "modal"
            continue
        m = re.match(r"^\[\[\.\.\.(\w+)\]\]$", s) or re.match(r"^\[\.\.\.(\w+)\]$", s) or re.match(r"^\[(\w+)\]$", s)
        if m:
            url.append(":" + m.group(1) + ("*?" if s.startswith("[[") else ("*" if "..." in s else "")))
        else:
            url.append(s)
    return "/" + "/".join(url), groups, kind


def find_apps(fe_root):
    fe_root = Path(fe_root)
    if (fe_root / "app").is_dir():
        return [App(fe_root, fe_root.name, fe_root)]
    return [App(fe_root, d.name, d) for d in sorted(fe_root.glob("apps/*")) if (d / "app").is_dir()]


def _trace(app, page, routes):
    """페이지에서 가져온 이름 단위로 import 를 따라가 서비스 함수 호출과 ROUTES 참조를 모은다."""
    page = Path(page).resolve()
    visited, wanted, links = {}, {}, set()
    stack = [(page, None)]
    while stack:
        f, names = stack.pop()
        done = visited.get(f, set())
        if done == "ALL":
            continue
        if names is None:
            visited[f] = "ALL"
        else:
            fresh = set(names) - done
            if not fresh:
                continue
            visited[f] = done | fresh
            names = sorted(fresh)
        imports, decls, default = app.parse(f)
        text = app.read(f)
        if names is None:
            scope = text
        else:
            need, scope_parts, seen_n = list(names), [], set()
            while need:
                n = need.pop()
                if n in seen_n:
                    continue
                seen_n.add(n)
                body = decls.get(n) or (default if n == "default" else "")
                scope_parts.append(body)
                for ident in set(IDENT.findall(body)) & (set(decls) - seen_n):
                    need.append(ident)
            scope = "\n".join(scope_parts)
        idents = set(IDENT.findall(scope))
        links.update(re.findall(r"\bROUTES\.([A-Z][A-Z0-9_]*)", scope))
        for imp in imports:
            target = app.resolve(imp["spec"], f)
            if target is None:
                continue
            if imp["export"]:
                # 재수출: 요청된 이름이 이 줄로 나가면 따라간다
                if imp["names"] is None:
                    if names is None:
                        stack.append((target, None))
                    else:
                        stack.append((target, list(names)))
                    continue
                hit = [n for n in imp["names"] if names is None or n in names]
                if hit:
                    stack.append((target, hit))
                continue
            used = [n for n, l in zip(imp["names"] or [], imp["local"]) if l in idents] if imp["names"] is not None \
                else (None if set(imp["local"]) & idents else [])
            if used == []:
                continue
            mod = _service_module(app.rel(target))
            if mod:
                wanted.setdefault(mod, set()).update(used or [])
                continue
            stack.append((target, used))
    apis, seen = [], set()
    for mod, fnames in sorted(wanted.items()):
        fns = _service_functions(app, mod)
        for n in sorted(fnames):
            for c in fns.get(n, []):
                k = (c["method"], c["path"])
                if k in seen:
                    continue
                seen.add(k)
                apis.append({"method": c["method"], "path": c["path"], "via": "%s.%s" % (mod.split("/")[-1], n),
                             "const": c["const"], "evidence": c["evidence"]})
    return apis, sorted(routes[k] for k in links if k in routes), len(visited)


def analyze(fe_root, backend_apis=None, rewrite=None):
    """프론트 저장소 → 화면 목록. backend_apis 가 있으면 관련 API 를 백엔드 API 식별자에 잇는다.

    rewrite(method, path) 는 게이트웨이 RewritePath 를 적용한 경로를 돌려주는 함수다 (없으면 그대로).
    """
    be_index = {}
    for a in backend_apis or []:
        if not a["internal"]:
            be_index.setdefault((a["method"], a["normPath"]), []).append(a["id"])
    screens = []
    for app in find_apps(fe_root):
        rules = _permission_rules(app)
        routes = _routes_map(app)
        appdir = app.base / "app"
        files = [p for p in sorted(appdir.rglob("*")) if p.is_file() and p.stem in ("page", "layout")
                 and p.suffix in EXTS and not any(part.startswith("_") for part in p.relative_to(appdir).parts)]
        for p in files:
            rel_dir = p.parent.relative_to(appdir).as_posix()
            url, groups, kind = _segments("" if rel_dir == "." else rel_dir)
            if p.stem == "layout":
                kind = "layout"
            # 레이아웃은 라우트 그룹마다 있어 URL 이 겹친다 — 그룹 경로로 가른다
            sid = {"screen": "%s:%s" % (app.name, url), "modal": "%s:%s#modal" % (app.name, url)}.get(kind) or \
                "%s:%s#layout" % (app.name, "/" + rel_dir if rel_dir not in ("", ".") else "/")
            if any(s["id"] == sid for s in screens):
                sid = "%s#%s" % (sid, "/".join(groups) or kind)
            name, name_status = _title(app, p) if kind != "layout" else ("", None)
            rule = _match_rule(rules, url) if rules and kind != "layout" else None
            apis, links, ncomp = _trace(app, p, routes)
            for c in apis:
                ids, note = None, None
                if c["path"]:
                    ids = be_index.get((c["method"], _norm(c["path"])))
                    if not ids and rewrite:
                        rp = rewrite(c["method"], c["path"])
                        if rp and rp != c["path"]:
                            ids = be_index.get((c["method"], _norm(rp)))
                            note = "게이트웨이 RewritePath → %s" % rp if ids else None
                c["apiId"] = ids[0] if ids else None
                c["status"] = CONFIRMED if ids else (MISMATCH if backend_apis is not None and c["path"] else UNKNOWN)
                if note:
                    c["note"] = note
            screens.append({
                "id": sid, "app": app.name, "url": url, "kind": kind, "groups": groups,
                "menu": url.strip("/").split("/")[0] or "/",
                "name": name, "nameStatus": name_status,
                "access": rule["access"] if rule else None, "menuCode": rule["menuCode"] if rule else None,
                "editRequired": rule["editRequired"] if rule else None,
                "accessStatus": None if kind == "layout" else (CONFIRMED if rule else UNKNOWN),
                "accessEvidence": rule["evidence"] if rule else None,
                "loginRequired": (rule["access"] not in ("PUBLIC", "GUEST_ONLY")) if rule else None,
                "apis": apis, "links": links, "components": ncomp,
                "file": app.rel(p), "evidence": ev(app.rel(p), 1, sid), "status": CONFIRMED,
                "design": None, "sequences": [],
                "accessNote": None if rules is not None else "route-permission.ts(ROUTE_PERMISSION_RULES) 가 없다"})
    return screens
