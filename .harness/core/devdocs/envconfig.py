"""환경설정 명세서 — 앱마다 yml 층을 Spring 순서대로 겹쳐 환경별 실효값을 낸다 (스펙 0077).

층은 앱 application.yml 의 문서를 파일 안 순서대로 읽고, 문서가 import 한 파일을 그 문서 바로 뒤에 끼운다.
그 다음에 application-{프로파일}.yml, 마지막이 배포 매니페스트 환경 변수다. 나중 층이 이긴다.
비밀값은 싣지 않는다 — Vault 는 KV 이름만, 비밀 이름 키는 값을 가린다. Vault 경로의 끝 마디를 속성 이름으로 본다
(KV 경로 안 필드 이름이 경로 끝 이름과 같다는 관례, deploy/README.md).
"""

import re
from pathlib import Path

from core.devdocs.model import SECRET, ev

GUIDES = "config/config-guides.json"
GUESS = "추정"   # 이름·코드로 짐작해 적은 가이드 항목의 status — 페이지는 설명 뒤에 노란 추정 배지만 붙인다
SECRET_KEY = re.compile(r"(?i)(?:^|[-_.])(secret|password|passwd|api-?key|token|credentials?|hash-?key|encryption-key|private-key|username)$")
_PH = re.compile(r"\$\{([^:}\s]+)(?::([^}]*))?\}")
# 기본값 없는 비밀 자리(${external-pass-host}) — 이런 키가 이어지면 첫 키 위 주석이 묶음 전체(자격증명 묶음)를 설명한다.
# 모양이 다른 키(리터럴·${대문자:기본})가 끼면 묶음이 끝난다 — 형제 키 주석이 엉뚱하게 번지지 않게 좁힌다
_SECRET_SLOT = re.compile(r"\$\{[a-z][a-z0-9.\-]*\}")
_SYSTEM = re.compile(r"^(java|user|os|file|line|path)\.")


def placeholders(s):
    """값 안의 ${이름:기본} — 기본값 안의 중첩 자리까지 괄호를 세어 읽는다. [(시작, 끝, 이름, 기본 또는 None)]."""
    out, i = [], 0
    s = s or ""
    while True:
        i = s.find("${", i)
        if i < 0:
            return out
        depth, j = 0, i
        while j < len(s):
            if s.startswith("${", j):
                depth += 1
                j += 2
                continue
            if s[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(s):
            return out
        body = s[i + 2:j]
        name, sep, default = body.partition(":")
        out.append((i, j + 1, name.strip(), default if sep else None))
        i = j + 1
_ENV_ORDER = ("local", "dev", "stage", "staging", "prod", "live")
MAX_LIST = 6
PARENT_MAX = 8


def env_rank(e):
    return (_ENV_ORDER.index(e) if e in _ENV_ORDER else len(_ENV_ORDER), e)


# ── yml 읽기 ─────────────────────────────────────────────────────
def _strip_comment(s):
    """줄 끝 주석을 뗀다 — 따옴표 안의 # 는 남긴다. (본문, 주석)."""
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip(), s[i + 1:].strip()
    return s.rstrip(), None


def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
        return v[1:-1]
    return v


def parse_docs(text):
    """yml 한 파일을 문서 목록으로. 문서마다 평탄 키·import·자리·주석을 담는다.
    키 값: {value, line, comment, list}. 맵의 목록은 항목 수만 남긴다(값은 통째로 바뀌므로 한 칸이다)."""
    docs = []

    def new(start):
        return {"start": start, "entries": {}, "imports": [], "placeholders": [], "notes": {}}

    # carry: 빈 줄 없이 이어진 같은 들여쓰기의 값 키들은 첫 키 위 주석을 함께 받는다 — 한 주석이 묶음을 설명하는 관례다
    cur, stack, pending, block, carry = new(1), [], [], None, None
    for no, raw in enumerate(text.splitlines(), 1):
        if re.match(r"^---\s*$", raw):
            docs.append(cur)
            cur, stack, pending, block, carry = new(no + 1), [], [], None, None
            continue
        if not raw.strip():
            pending, carry = [], None
            continue
        ind = len(raw) - len(raw.lstrip())
        if block is not None:
            if ind > block:
                continue
            block = None
        if raw.lstrip().startswith("#"):
            pending.append(raw.strip()[1:].strip())
            continue
        body, tail = _strip_comment(raw)
        if not body.strip():
            continue
        note = " ".join(x for x in pending + ([tail] if tail else []) if x) or None
        above = " ".join(x for x in pending if x) or None
        pending = []
        item = re.match(r"^(\s*)-\s?(.*)$", body)
        if item:
            # 앞 맵 항목의 표지("[]")는 같은 들여쓰기의 다음 항목에서 닫힌다
            while stack and (stack[-1][0] > ind or (stack[-1][0] == ind and stack[-1][1] == "[]")):
                stack.pop()
            owner = ".".join(k for _, k in stack)
            rest = item.group(2).strip()
            km = re.match(r"^([^:#\s][^:]*?)\s*:(?:\s+(.*))?$", rest) if not rest.startswith(("\"", "'", "[", "{")) else None
            if "[]" not in owner.split("."):
                e = cur["entries"].setdefault(owner, {"value": None, "line": no, "comment": None, "list": []})
                e["list"] = e.get("list") or []
                if km:
                    e["mapItems"] = e.get("mapItems", 0) + 1
                else:
                    e["list"].append(_unquote(rest))
                    if owner == "spring.config.import":
                        cur["imports"].append((_unquote(rest), no))
            for _, _, name, default in placeholders(rest):
                cur["placeholders"].append((name, default, owner + ("[]" if km else ""), no))
            if km:
                # 맵 항목의 하위 키는 목록 안이다 — 평탄 키로 싣지 않는다
                lead = body.lstrip()
                stack.append((ind, "[]"))
                stack.append((ind + len(lead) - len(lead[1:].lstrip()), km.group(1).strip()))
                if km.group(2) and km.group(2).strip() in ("|", ">", "|-", ">-"):
                    block = ind
            continue
        m = re.match(r"^\s*([^:#][^:]*?)\s*:(?:\s+(.*))?$", body)
        if not m:
            continue
        while stack and stack[-1][0] >= ind:
            stack.pop()
        key = _unquote(m.group(1).strip())
        path = ".".join([k for _, k in stack] + [key])
        val = (m.group(2) or "").strip()
        inside = "[]" in path.split(".")
        for _, _, name, default in placeholders(val):
            cur["placeholders"].append((name, default, path, no))
        if val in ("|", ">", "|-", ">-"):
            block = ind
            if not inside:
                cur["entries"][path] = {"value": "(여러 줄 값)", "line": no, "comment": note}
            continue
        if carry and ind < carry[0]:
            carry = None
        if val:
            shared = None
            secret_slot = bool(_SECRET_SLOT.fullmatch(_unquote(val)))
            if above:
                carry = (ind, above, path) if secret_slot else None
            elif carry and carry[0] == ind and not note and secret_slot:
                note, shared = carry[1], carry[2]
            else:
                carry = None
            if not inside:
                cur["entries"][path] = {"value": _unquote(val), "line": no, "comment": note}
                if shared:
                    cur["entries"][path]["commentOf"] = shared
                if path == "spring.config.import":
                    cur["imports"].append((_unquote(val), no))
        else:
            if carry and carry[0] == ind:
                carry = None   # 값 없는 키(하위 묶음)가 끼면 묶음이 끝난다
            if note and not inside:
                cur["notes"][path] = note
            stack.append((ind, key))
            if not inside:
                # 값 없이 끝나는 키 — 다음 줄이 목록이면 그 목록의 주인이다
                cur["_open"] = (path, no, note)
    docs.append(cur)
    out = []
    for d in docs:
        for k, e in list(d["entries"].items()):
            if e.get("list") is not None and e.get("value") is None:
                e["value"] = e["list"]
        for k, e in d["entries"].items():
            if e.get("comment") is None and isinstance(e.get("value"), list):
                e["comment"] = d["notes"].get(k)
        d.pop("_open", None)
        if d["entries"] or d["imports"]:
            prof = d["entries"].get("spring.config.activate.on-profile") or d["entries"].get("spring.profiles")
            d["onProfile"] = prof["value"] if prof and isinstance(prof["value"], str) else None
            out.append(d)
    return out


def profile_applies(expr, profile):
    """on-profile 식 — `a | b`, `a, b`, `!a`, `a & b`. 식이 없으면 늘 적용된다."""
    if not expr:
        return True
    for alt in re.split(r"\s*[|,]\s*", expr.strip().strip("()")):
        terms = [t.strip().strip("()") for t in alt.split("&")]
        if all((t[1:].strip() != profile) if t.startswith("!") else (t == profile) for t in terms if t):
            return True
    return False


def expr_profiles(expr):
    return [t.strip().lstrip("!").strip("()") for t in re.split(r"[|,&]", expr or "") if t.strip().lstrip("!").strip("()")]


# ── 파일 찾기 ─────────────────────────────────────────────────────
def _resource_roots(root):
    """classpath 로 읽히는 resources — 앱 자신과 공통 모듈(common·libs 밖 모듈)."""
    root = Path(root)
    return [p for p in sorted(root.glob("*/src/main/resources")) if p.is_dir()]


def app_names(root):
    return sorted(p.parts[-4] for p in Path(root).glob("apps/*/src/main/resources") if any(p.glob("application*.yml")))


class Source:
    """파일 읽기 캐시 — 경로(저장소 기준) → 문서 목록."""

    def __init__(self, root):
        self.root = Path(root)
        self.cache = {}

    def docs(self, rel):
        if rel not in self.cache:
            p = self.root / rel
            try:
                self.cache[rel] = parse_docs(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                self.cache[rel] = None
        return self.cache[rel]

    def find_classpath(self, app, name):
        """classpath:<name> — 앱 resources 가 먼저, 다음은 공통 모듈 resources."""
        cands = [self.root / "apps" / app / "src/main/resources" / name] + [r / name for r in _resource_roots(self.root)]
        for c in cands:
            if c.is_file():
                return c.relative_to(self.root).as_posix()
        return None


def _subst_profile(item, profile):
    return re.sub(r"\$\{spring\.profiles\.active(?::[^}]*)?\}", profile, item)


def _layers(src, app, profile):
    """앱 × 프로파일의 층 목록 — [(종류, 파일, 문서 또는 None, 조건)], Vault import [(이름, 접두, 근거)],
    configtree import [(경로, optional, 근거)]."""
    out, vault, trees, seen = [], [], [], set()

    def walk(rel, kind, depth=0):
        docs = src.docs(rel)
        if docs is None or rel in seen and depth > 0:
            return
        seen.add(rel)
        for d in docs:
            if not profile_applies(d.get("onProfile"), profile):
                continue
            out.append({"kind": kind, "file": rel, "doc": d})
            for item, no in d["imports"]:
                it = _subst_profile(item, profile)
                opt = it.startswith("optional:")
                it = it[len("optional:"):] if opt else it
                if it.startswith("vault://"):
                    seg = it[len("vault://"):].rstrip("/").split("/")
                    vault.append({"name": seg[-1], "prefix": "/".join(seg[:-1]), "evidence": ev(rel, no)})
                elif it.startswith("configtree:"):
                    trees.append({"path": it[len("configtree:"):], "optional": opt, "evidence": ev(rel, no)})
                elif it.startswith("classpath:"):
                    target = src.find_classpath(app, it[len("classpath:"):].lstrip("/"))
                    if target:
                        walk(target, "import", depth + 1)
                    else:
                        out.append({"kind": "missing", "file": it, "doc": None, "optional": opt, "evidence": ev(rel, no)})

    walk("apps/%s/src/main/resources/application.yml" % app, "app")
    pf = "apps/%s/src/main/resources/application-%s.yml" % (app, profile)
    if (src.root / pf).is_file():
        walk(pf, "profileFile")
    return out, vault, trees


def structure(src, app):
    """프로파일과 무관한 층 구조 — 흐름도용. import 자리는 {profile} 로 남긴다."""
    out = []

    def walk(rel, kind, depth=0):
        docs = src.docs(rel)
        if docs is None or depth > 3:
            return
        for d in docs:
            nv = sum(1 for it, _ in d["imports"] if it.startswith("vault://"))
            out.append({"kind": kind, "file": rel, "onProfile": d.get("onProfile"), "line": d["start"], "vault": nv,
                        "keys": len(d["entries"])})
            for item, _ in d["imports"]:
                if item.startswith("classpath:"):
                    name = re.sub(r"\$\{spring\.profiles\.active(?::[^}]*)?\}", "{profile}", item[len("classpath:"):])
                    if "{profile}" in name:
                        out.append({"kind": "import", "file": name, "onProfile": None, "line": None, "vault": 0, "keys": None,
                                    "perProfile": True})
                    else:
                        t = src.find_classpath(app, name)
                        if t:
                            walk(t, "import", depth + 1)
                        else:
                            out.append({"kind": "missing", "file": name, "onProfile": None, "line": None, "vault": 0, "keys": None})

    walk("apps/%s/src/main/resources/application.yml" % app, "app")
    pfs = sorted(p.name for p in (src.root / "apps" / app / "src/main/resources").glob("application-*.yml"))
    if pfs:
        out.append({"kind": "profileFile", "file": "application-{profile}.yml", "onProfile": None, "line": None, "vault": 0,
                    "keys": None, "files": pfs})
    return out


# ── @ConfigurationProperties ─────────────────────────────────────
_CP = re.compile(r'@ConfigurationProperties\(\s*(?:(?:prefix|value)\s*=\s*)?"([^"]+)"')


def _kebab(name):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"-\1", name).lower()


def bound_properties(root, app):
    """앱과 공유 모듈의 @ConfigurationProperties 필드 → [(키, 클래스)]. 환경 변수가 yml 없이 직접 묶이는 자리를 찾는 데만 쓴다."""
    root = Path(root)
    dirs = [root / "apps" / app / "src/main/java"] + [p for p in root.glob("*/src/main/java") if p.parts[-4] != "apps"]
    out = []
    for d in dirs:
        for f in d.rglob("*.java") if d.is_dir() else []:
            try:
                text = f.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            m = _CP.search(text)
            if not m:
                continue
            cls = f.stem
            rec = re.search(r"\brecord\s+%s\s*\(([^)]*)\)" % re.escape(cls), text, re.S)
            if rec:
                comps = re.sub(r"@\w+(?:\([^)]*\))?|<[^>]*>", "", rec.group(1))
                names = re.findall(r"(\w+)\s*(?:,|$)", comps.strip())
            else:
                names = re.findall(r"^\s*private\s+(?!static)[\w<>,.\s\[\]]+?\s+(\w+)\s*(?:=[^;]*)?;", text, re.M)
            out.extend(("%s.%s" % (m.group(1), _kebab(n)), cls) for n in names)
    return out


# ── 배포 매니페스트 ────────────────────────────────────────────────
def deploy_envs(root, apps):
    """{앱: {환경: {변수: {value 또는 valueFrom, evidence}}}}. 환경은 deploy/{앱}/{환경}/ 디렉터리, 아니면 {환경}-*.yaml 앞마디다."""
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
            if not re.search(r"^\s*kind:\s*(Deployment|CronJob|Job|StatefulSet|DaemonSet)\s*$", "\n".join(lines), re.M):
                continue
            vars_ = out.setdefault(app, {}).setdefault(env, {})
            for i, line in enumerate(lines):
                m = re.match(r"^(\s*)-\s*name:\s*['\"]?([A-Za-z_]\w*)['\"]?\s*$", line)
                if not m:
                    continue
                ind = len(m.group(1))
                for j in range(i + 1, min(i + 6, len(lines))):
                    nxt = lines[j]
                    if re.match(r"^\s*-\s", nxt) or (nxt.strip() and len(nxt) - len(nxt.lstrip()) <= ind):
                        break
                    vm = re.match(r"^\s*value:\s*(.*?)\s*$", nxt)
                    if vm:
                        vars_.setdefault(m.group(2), {"value": _unquote(_strip_comment(vm.group(1))[0]), "evidence": ev(rel, j + 1)})
                        break
                    fm = re.match(r"^\s*(fieldRef|secretKeyRef|configMapKeyRef|resourceFieldRef):\s*$", nxt)
                    if fm:
                        detail = []
                        for k in lines[j + 1:j + 4]:
                            km = re.match(r"^\s*(fieldPath|name|key|resource):\s*(\S+)\s*$", k)
                            if km:
                                detail.append("%s=%s" % (km.group(1), km.group(2)))
                        vars_.setdefault(m.group(2), {"valueFrom": "%s %s" % (fm.group(1), " ".join(detail)), "evidence": ev(rel, j + 1)})
                        break
    return out


# ── 값 풀기 ─────────────────────────────────────────────────────
def canon(key):
    """완화 바인딩 이름 — 점은 밑줄, 대시는 지우고, 대문자."""
    return re.sub(r"[\[\]]", "", key).replace(".", "_").replace("-", "").upper()


def is_secret_key(key):
    return bool(SECRET_KEY.search(key.split(".")[-1]))


def _shown(v):
    if isinstance(v, list):
        return "[%s]" % ", ".join(v)
    return v


def _resolve(raw, ctx, depth=0):
    """값 안의 ${…} 를 푼다. 반환: (보일 값, 출처 목록, 가림 여부, 해석 불가 이름 목록)."""
    srcs, bad = [], []
    state = {"masked": False}
    if not isinstance(raw, str) or "${" not in raw or depth > 4:
        return raw, srcs, False, bad

    def one(name, default):
        if name in ctx["env"]:
            e = ctx["env"][name]
            srcs.append({"kind": "env", "name": name, "evidence": e.get("evidence")})
            return e.get("value") if "value" in e else "(%s)" % e.get("valueFrom")
        if name in ctx["props"]:
            v, s2, m2, b2 = _resolve(ctx["props"][name]["raw"], ctx, depth + 1)
            srcs.append({"kind": "prop", "name": name})
            srcs.extend(s2)
            bad.extend(b2)
            state["masked"] = state["masked"] or m2
            return "" if v is None else str(_shown(v))
        if name in ctx["vault"]:
            srcs.append({"kind": "vault", "name": name, "evidence": ctx["vault"][name]["evidence"]})
            state["masked"] = True
            return "⟨Vault %s⟩" % name
        if default is not None:
            v, s2, m2, b2 = _resolve(default, ctx, depth + 1)
            srcs.append({"kind": "default", "name": name})
            srcs.extend(s2)
            bad.extend(b2)
            state["masked"] = state["masked"] or m2
            return v
        if _SYSTEM.match(name):
            srcs.append({"kind": "system", "name": name})
            return "⟨시스템 속성 %s⟩" % name
        if not ctx.get("deployed") and re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
            # 배포 매니페스트가 없는 환경(local)은 개발자가 셸에 넣는 변수다 — 결함이 아니라 준비물이다
            srcs.append({"kind": "requiredEnv", "name": name})
            return "⟨환경 변수 %s⟩" % name
        bad.append(name)
        return "⟨해석 불가 %s⟩" % name

    parts, last = [], 0
    for st, en, name, default in placeholders(raw):
        parts.append(raw[last:st])
        parts.append(str(one(name, default)))
        last = en
    parts.append(raw[last:])
    return "".join(parts), srcs, state["masked"], bad


def effective(src, app, profile, env_vars, deployed=True, bound_props=()):
    """앱 × 프로파일(× 매니페스트 변수)의 실효 설정. {키: 칸}, 층 목록, vault 목록."""
    layers, vault, trees = _layers(src, app, profile)
    props = {}
    for ly in layers:
        d = ly.get("doc")
        if not d:
            continue
        for k, e in d["entries"].items():
            if k.startswith("spring.config.activate.") or k == "spring.config.import":
                continue
            props[k] = {"raw": e["value"], "file": ly["file"], "line": e["line"], "comment": e.get("comment"), "commentOf": e.get("commentOf"),
                        "notes": d["notes"], "mapItems": e.get("mapItems"), "layer": ly["kind"]}
    vmap = {v["name"]: v for v in vault}
    ctx = {"env": env_vars or {}, "props": props, "vault": vmap, "deployed": deployed}
    cells, unresolved = {}, []
    by_canon = {}
    for k in props:
        by_canon.setdefault(canon(k), []).append(k)
    for k, p in props.items():
        if p["mapItems"]:
            cell = {"value": "(목록 %d항목)" % p["mapItems"], "sources": [], "masked": False}
        else:
            v, srcs, masked, bad = _resolve(p["raw"], ctx)
            cell = {"value": _shown(v), "sources": srcs, "masked": masked}
            if isinstance(p["raw"], str) and p["raw"] != v:
                cell["raw"] = p["raw"]
            for b in bad:
                unresolved.append({"key": k, "name": b, "evidence": ev(p["file"], p["line"])})
        cell["evidence"] = ev(p["file"], p["line"])
        cell["layer"] = p["layer"]
        cells[k] = cell
    # 완화 바인딩 — 매니페스트 변수가 키를 직접 덮는다. yml 에 없는 키는 @ConfigurationProperties 필드에서 찾는다
    for key, cls in bound_props:
        if key not in props:
            by_canon.setdefault(canon(key), []).append(key)
            props[key] = {"raw": None, "file": None, "line": None, "comment": None, "notes": {}, "mapItems": None,
                          "layer": "bound", "class": cls}
    for var, e in (env_vars or {}).items():
        for k in by_canon.get(var, []):
            if any(x["kind"] == "env" and x["name"] == var for x in (cells.get(k) or {}).get("sources") or []):
                continue   # 자리로 이미 같은 변수를 읽었다 — 같은 값이다
            cells[k] = {"value": e.get("value", "(%s)" % e.get("valueFrom")), "sources": [{"kind": "env", "name": var, "evidence": e.get("evidence")}],
                        "masked": False, "evidence": e.get("evidence"), "layer": "manifest", "bound": True,
                        "raw": _shown(props[k]["raw"]), "class": props[k].get("class")}
    for k, c in cells.items():
        via_vault = any(s["kind"] == "vault" for s in c.get("sources") or [])
        if is_secret_key(k) and not re.fullmatch(r"(?i)true|false", str(c.get("value"))):
            # 빈 값("")·빈 목록은 비밀이 아니다 — 읽지 않는 자리를 비워 둔 것이다
            if not c.get("sources") and c.get("value") not in ("", "[]", None) and                     not re.fullmatch(r"(?i)true|false|\d+[a-z]{0,2}", str(c.get("value"))):
                c["literalSecret"] = True
            c["masked"] = True
        elif isinstance(c.get("value"), str) and SECRET.search(c["value"]):
            c["masked"] = True
        if c["masked"]:
            # Vault 로 풀린 값은 이름 표지만 남는다. 그 밖의 가린 값은 원문 자리(${…})도 기본값을 품을 수 있어 지운다
            if not via_vault:
                c["value"] = None
                c.pop("raw", None)
    return cells, layers, vault, props, unresolved, trees


def _guide(g):
    """가이드 값 — 문자열 또는 {description, status}. (설명, 상태)."""
    if not g:
        return None, None
    return (g, None) if isinstance(g, str) else (g.get("description"), g.get("status"))


def local_readiness(app, cells, vault, trees, out):
    """배포 매니페스트가 없는 local 에서 개발자가 손으로 준비해야 하는 것 — 셸 환경 변수·configtree 디렉토리·Vault 접근.
    out 은 {항목 이름: 항목} 이고 앱을 모은다. 준비 방법은 짓지 않는다 — config-guides.json 의 local 에 사람이 적는다."""
    def add(kind, name, evidence, readers=()):
        it = out.setdefault(name, {"kind": kind, "name": name, "apps": set(), "readers": set(), "evidence": evidence})
        it["apps"].add(app)
        it["readers"].update(readers)
    for k, c in sorted(cells.items()):
        for s in c.get("sources") or []:
            if s["kind"] == "requiredEnv":
                add("env", s["name"], c.get("evidence"), [k])
    for t in trees:
        add("configtree", t["path"], t["evidence"])
    by_prefix = {}
    for v in vault:
        by_prefix.setdefault(v["prefix"], []).append(v)
    for prefix, vs in sorted(by_prefix.items()):
        add("vault", prefix, vs[0]["evidence"], [v["name"] for v in vs])


def _describe(k, props_any, guides):
    g = (guides.get("keys") or {}).get(k)
    if g:
        st = None if isinstance(g, str) else g.get("status")
        return {"text": g if isinstance(g, str) else g.get("description"), "source": "guide", "status": st}
    p = props_any.get(k)
    if not p:
        return None
    if p.get("comment"):
        if p.get("commentOf"):
            return {"text": p["comment"], "source": "shared", "of": p["commentOf"], "evidence": ev(p["file"], p["line"])}
        return {"text": p["comment"], "source": "comment", "evidence": ev(p["file"], p["line"])}
    parts = k.split(".")
    for i in range(len(parts) - 1, 0, -1):
        anc = ".".join(parts[:i])
        n = p["notes"].get(anc)
        if n:
            # 넓은 묶음(datau.mnalist 같은 뿌리)의 주석은 그 아래 모든 키의 설명이 아니다 — 키 여덟 개 이하 묶음만 잇는다
            if sum(1 for x in props_any if x.startswith(anc + ".")) <= PARENT_MAX:
                return {"text": n, "source": "parent", "of": anc}
            return None
    return None


def config_prefix(root):
    try:
        text = (Path(root) / "claude_docs/project.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    m = re.search(r"\|\s*`\{CONFIG_PREFIX\}`\s*\|\s*`([^`]+)`", text)
    return m.group(1) if m else None


def _group(k):
    parts = k.split(".")
    return ".".join(parts[:2]) if len(parts) > 2 else parts[0]


# ── 묶기 ────────────────────────────────────────────────────────
COMMON = "공통"
LOCAL_ORDER = ("env", "configtree", "vault")


def analyze(root, guides=None):
    """md["config"]. yml 이 없는 프로젝트는 present=False 다."""
    guides = guides or {}
    root = Path(root)
    apps = app_names(root)
    if not apps:
        return {"present": False}
    src = Source(root)
    deploys = deploy_envs(root, apps)
    prefix = config_prefix(root)

    def in_scope(k):
        # 표와 판정은 프로젝트 고유 설정({CONFIG_PREFIX} 아래)만 다룬다. spring·kms·jdbc 같은 라이브러리·프레임워크 키는
        # 프로젝트마다 같은 배선이라 뺀다. 접두를 등록하지 않은 프로젝트는 전부 싣고 미등록을 알린다
        return not prefix or k.startswith(prefix + ".")

    # 프로파일 — yml 이 말하는 이름과 매니페스트가 켜는 이름
    yml_profiles = set()
    for rel in [p.relative_to(root).as_posix() for r in _resource_roots(root) for p in r.glob("application*.yml")] + \
               [p.relative_to(root).as_posix() for p in root.glob("apps/*/src/main/resources/application*.yml")]:
        fm = re.match(r"application-(?:data-)?(?:common-)?(\w+)\.yml$", Path(rel).name)
        if fm and fm.group(1) != "common":
            yml_profiles.add(fm.group(1))
        for d in src.docs(rel) or []:
            yml_profiles.update(expr_profiles(d.get("onProfile")))

    out_apps, envs_all, nodesc = [], set(), {}
    env_index, vault_index, local_index, issues = {}, {}, {}, []
    all_keys = set()
    for app in apps:
        app_docs = src.docs("apps/%s/src/main/resources/application.yml" % app) or []
        act = next((d["entries"]["spring.profiles.active"]["value"] for d in app_docs if "spring.profiles.active" in d["entries"]), None)
        default_prof = (_PH.fullmatch(act).group(2) if act and _PH.fullmatch(act) else act) or "default"
        cols = []
        for env, vars_ in sorted((deploys.get(app) or {}).items(), key=lambda x: env_rank(x[0])):
            spa = vars_.get("SPRING_PROFILES_ACTIVE")
            cols.append({"env": env, "profile": (spa or {}).get("value") or default_prof, "vars": vars_, "deployed": True})
        covered = {c["profile"] for c in cols}
        for p in sorted(yml_profiles - covered, key=env_rank):
            cols.append({"env": p, "profile": p, "vars": {}, "deployed": False})
        cols.sort(key=lambda c: env_rank(c["env"]))
        envs_all.update(c["env"] for c in cols)
        rows, colinfo, props_any = {}, [], {}
        bound = bound_properties(root, app)
        used_vault = set()
        for c in cols:
            cells, layers, vault, props, unresolved, trees = effective(src, app, c["profile"], c["vars"], c["deployed"], bound)
            if c["profile"] == "local" and not c["deployed"]:
                local_readiness(app, cells, vault, trees, local_index)
            for k, p in props.items():
                props_any.setdefault(k, p)
            for k, cell in cells.items():
                rows.setdefault(k, {})[c["env"]] = cell
                used_vault.update(s["name"] for s in cell.get("sources") or [] if s["kind"] == "vault")
                if cell.get("literalSecret") and c["profile"] != "local" and in_scope(k):
                    issues.append({"kind": "literalSecret", "target": "%s %s %s" % (app, c["env"], k),
                                   "detail": "비밀 이름 키에 자리 없는 값이 적혀 있다", "evidence": cell.get("evidence")})
            for u in unresolved:
                if not in_scope(u["key"]):
                    continue
                issues.append({"kind": "unresolved", "target": "%s %s %s" % (app, c["env"], u["key"]),
                               "detail": "${%s} 를 매니페스트·Vault·기본값 어디서도 풀지 못한다 — 기동에 실패한다" % u["name"],
                               "evidence": u["evidence"]})
            # 자리로 쓰인 이름 — 리스트 항목(게이트웨이 routes 의 uri 등)까지 본다
            ph_names = {}
            for ly in layers:
                for name, default, owner, no in (ly.get("doc") or {}).get("placeholders", []):
                    ph_names.setdefault(name, []).append({"key": owner, "default": default, "evidence": ev(ly["file"], no)})
            for v in vault:
                vi = vault_index.setdefault(v["name"], {"name": v["name"], "cells": {}, "readers": set()})
                vi["cells"].setdefault(app, {})[c["env"]] = {"prefix": v["prefix"], "evidence": v["evidence"]}
                for r in ph_names.get(v["name"], []):
                    vi["readers"].add("%s:%s" % (app, r["key"]))
                if v["name"] not in ph_names:
                    issues.append({"kind": "unusedVault", "target": "%s %s %s" % (app, c["env"], v["name"]),
                                   "detail": "import 했지만 읽는 키가 없다", "evidence": v["evidence"]})
            for var, e in c["vars"].items():
                ei = env_index.setdefault(var, {"name": var, "cells": {}, "readers": {}, "defaults": {}})
                ei["cells"].setdefault(app, {})[c["env"]] = {k: e[k] for k in ("value", "valueFrom", "evidence") if k in e}
                if is_secret_key(var.lower().replace("_", "-")) or SECRET.search(e.get("value") or ""):
                    ei["cells"][app][c["env"]] = {"masked": True, "evidence": e.get("evidence")}
                readers = [r["key"] for r in ph_names.get(var, [])] + [k for k in props if canon(k) == var]
                for r in readers:
                    ei["readers"].setdefault(app, set()).add(r)
            for name, rs in ph_names.items():
                if re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
                    ei = env_index.setdefault(name, {"name": name, "cells": {}, "readers": {}, "defaults": {}})
                    for r in rs:
                        ei["readers"].setdefault(app, set()).add(r["key"])
                        if r["default"] is not None:
                            ei["defaults"].setdefault(app, r["default"])
            colinfo.append({"env": c["env"], "profile": c["profile"], "deployed": c["deployed"],
                            "layers": [{"kind": ly["kind"], "file": ly["file"], "onProfile": (ly.get("doc") or {}).get("onProfile"),
                                        "line": (ly.get("doc") or {}).get("start"), "optional": ly.get("optional")} for ly in layers]
                            + ([{"kind": "manifest", "file": sorted({e["evidence"]["file"] for e in c["vars"].values() if e.get("evidence")}),
                                 "count": len(c["vars"])}] if c["deployed"] else []),
                            "vault": [{"name": v["name"], "prefix": v["prefix"]} for v in vault]})
        keys = []
        all_keys.update(rows)
        for k in sorted(rows):
            if not in_scope(k):
                continue
            cellmap = rows[k]
            d = _describe(k, props_any, guides)
            common_only = all((cl.get("evidence") or {}).get("file", "").startswith("common/") and cl.get("layer") != "manifest"
                              for cl in cellmap.values())
            vals = {repr(_cell_sig(cellmap.get(c["env"]))) for c in cols}
            keys.append({"key": k, "group": _group(k), "cells": cellmap, "description": d, "common": common_only,
                         "differs": len(vals) > 1, "secret": is_secret_key(k)})
            if prefix and k.startswith(prefix + ".") and not d:
                nodesc.setdefault(k, {"apps": [], "evidence": (next(iter(cellmap.values())) or {}).get("evidence")})["apps"].append(app)
        out_apps.append({"name": app, "defaultProfile": default_prof, "columns": colinfo, "keys": keys,
                         "structure": structure(src, app)})

    for k, x in sorted(nodesc.items()):
        issues.append({"kind": "noDescription", "target": k, "detail": "주석도 가이드 설명도 없다 (%s)" % ", ".join(x["apps"]),
                       "evidence": x["evidence"]})
    # 환경 변수 — 읽는 키가 없으면 가이드 설명을 요구한다
    eguides = guides.get("envVars") or {}
    env_list = []
    for name, ei in sorted(env_index.items()):
        readers = {a: sorted(r) for a, r in ei["readers"].items()}
        g = eguides.get(name)
        item = {"name": name, "cells": ei["cells"], "readers": readers, "defaults": ei["defaults"],
                "description": (g if isinstance(g, str) else (g or {}).get("description")) if g else None,
                "descriptionStatus": None if not g or isinstance(g, str) else g.get("status")}
        env_list.append(item)
        for app, cells in ei["cells"].items():
            if not readers.get(app) and not item["description"]:
                issues.append({"kind": "unusedEnv", "target": "%s %s" % (app, name),
                               "detail": "yml 에서 읽는 키가 없고 가이드 설명도 없다 (%s)" % ", ".join(sorted(cells)),
                               "evidence": next(iter(cells.values())).get("evidence")})
    vault_list = [{"name": v["name"], "cells": v["cells"], "readers": sorted(v["readers"])} for _, v in sorted(vault_index.items())]
    # 로컬 실행 준비 — 준비 방법은 사람이 적는다. 비어 있으면 알린다
    lguides = guides.get("local") or {}
    local_list = []
    for name, it in sorted(local_index.items(), key=lambda x: (LOCAL_ORDER.index(x[1]["kind"]), x[0])):
        desc, status = _guide(lguides.get(name))
        # 준비 순서 — 명령을 한 줄씩 따라 하도록 단계 목록으로도 받는다
        g = lguides.get(name)
        steps = [x for x in (g.get("steps") or []) if isinstance(x, str) and x.strip()] if isinstance(g, dict) else []
        local_list.append({"kind": it["kind"], "name": name, "apps": sorted(it["apps"]), "readers": sorted(it["readers"]),
                           "evidence": it["evidence"], "description": desc, "descriptionStatus": status, "steps": steps})
        if not desc and not steps:
            issues.append({"kind": "noLocalGuide", "target": name,
                           "detail": "local 에서 사람이 준비해야 하는데 config-guides.json 의 local 에 준비 방법이 없다 (%s)" % ", ".join(sorted(it["apps"])),
                           "evidence": it["evidence"]})
    for v in sorted(lguides):
        if v not in local_index:
            issues.append({"kind": "staleGuide", "target": v, "detail": "가이드의 local 이 가리키는 항목이 local 설정에 없다", "evidence": None})

    # 가이드가 가리키는 대상이 실재하는가
    allkeys = all_keys   # 표에서 뺀 키를 가리키는 가이드도 낡은 것이 아니다
    if not prefix:
        issues.append({"kind": "noConfigPrefix", "target": "{CONFIG_PREFIX}",
                       "detail": "project.md 에 {CONFIG_PREFIX} 가 없어 라이브러리·프레임워크 키까지 모두 실었다", "evidence": None})
    for k in sorted(guides.get("keys") or {}):
        if k not in allkeys:
            issues.append({"kind": "staleGuide", "target": k, "detail": "가이드의 keys 가 가리키는 키가 yml 에 없다", "evidence": None})
    for v in sorted(eguides):
        if v not in env_index:
            issues.append({"kind": "staleGuide", "target": v, "detail": "가이드의 envVars 가 가리키는 변수가 매니페스트·yml 에 없다", "evidence": None})

    # 중복 판정 정리 — 같은 대상은 한 번만
    seen, uniq = set(), []
    for i in issues:
        sig = (i["kind"], i["target"])
        if sig not in seen:
            seen.add(sig)
            uniq.append(i)
    gm = {k: guides.get(k) for k in ("status", "reviewedBy", "updatedAt") if guides.get(k)}
    return {"present": True, "apps": out_apps, "envs": sorted(envs_all, key=env_rank), "profiles": sorted(yml_profiles, key=env_rank),
            "envVars": env_list, "vault": vault_list, "local": local_list, "issues": uniq, "configPrefix": prefix, "guideMeta": gm}


def _cell_sig(c):
    if c is None:
        return None
    if c.get("masked"):
        vs = [s["name"] for s in c.get("sources") or [] if s["kind"] == "vault"]
        return "masked:" + ",".join(vs)
    return str(c.get("value"))


def signature(cf):
    """변경 비교 서명 — 근거 줄을 빼고 값만. 앱|환경|키 → 값, 변수·Vault 이름."""
    out = {}
    for a in cf.get("apps") or []:
        for k in a["keys"]:
            for env, c in k["cells"].items():
                out["%s|%s|%s" % (a["name"], env, k["key"])] = _cell_sig(c)
    for e in cf.get("envVars") or []:
        for app, cells in e["cells"].items():
            for env, c in cells.items():
                out["env|%s|%s|%s" % (e["name"], app, env)] = "masked" if c.get("masked") else (c.get("value") or c.get("valueFrom"))
    for v in cf.get("vault") or []:
        for app, cells in v["cells"].items():
            for env, c in cells.items():
                out["vault|%s|%s|%s" % (v["name"], app, env)] = c["prefix"]
    return out


def mermaid_chain(app):
    """앱의 적용 순서 흐름도 — 위에서 아래로, 아래가 이긴다. 이어진 프로파일 문서는 켜진 것 하나만 적용되므로 나란히 둔다."""
    lines = ["flowchart TB"]
    prev = []
    groups, cur = [], []
    for s in app["structure"]:
        if s.get("onProfile"):
            cur.append(s)
            continue
        if cur:
            groups.append(cur)
            cur = []
        groups.append([s])
    if cur:
        groups.append(cur)
    n = 0
    for g in groups:
        ids = []
        if len(g) > 1:
            lines.append('  subgraph g%d["프로파일 문서 — 켜진 프로파일과 맞는 것만"]' % n)
        for s in g:
            nid = "n%d" % n
            n += 1
            name = Path(s["file"]).name if "/" in s["file"] else s["file"]
            cond = ("on-profile: %s" % s["onProfile"]) if s.get("onProfile") else (
                "프로파일마다" if s.get("perProfile") or s["kind"] == "profileFile" else "항상")
            extra = []
            if s.get("vault"):
                extra.append("Vault %d개" % s["vault"])
            if s["kind"] == "missing":
                extra.append("파일 없음")
            if s["kind"] == "profileFile":
                extra.append(", ".join(s.get("files") or []))
            label = "%s<br/>%s%s" % (_mm(name), _mm(cond), ("<br/>" + _mm(" · ".join(extra))) if extra else "")
            lines.append(("  " if len(g) == 1 else "    ") + (('%s[["%s"]]' if s["kind"] == "import" else '%s["%s"]') % (nid, label)))
            ids.append(nid)
        if len(g) > 1:
            lines.append("  end")
        for p in prev:
            for i in ids:
                lines.append("  %s --> %s" % (p, i))
        prev = ids
    if any(c["deployed"] for c in app["columns"]):
        envs = [c["env"] for c in app["columns"] if c["deployed"]]
        lines.append('  m["배포 매니페스트 env<br/>%s"]' % _mm(" · ".join(envs)))
        for p in prev:
            lines.append("  %s --> m" % p)
        prev = ["m"]
    lines.append('  eff(("실효값"))')
    for p in prev:
        lines.append("  %s --> eff" % p)
    return "\n".join(lines)


def _mm(s):
    return str(s).replace('"', "'").replace("<", "‹").replace(">", "›").replace("{", "｛").replace("}", "｝")
