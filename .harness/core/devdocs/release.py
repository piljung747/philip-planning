"""형상관리 및 배포 명세서 분석 (스펙 0076).

브랜치 → 환경 매핑·파이프라인은 .github/workflows/*.yml, 배포 대상은 deploy/ 아래 k8s 매니페스트,
버전은 git 태그(와 release-please 설정이 있으면 그 설정)에서 읽는다. 브랜치 역할·접두 규칙·승인·롤백 절차는
저장소 밖 운영이라 사람이 적는 release/release-guides.json 에서만 받는다. 뜻·설명 문장은 짓지 않는다."""

import json
import re
import subprocess
from pathlib import Path

from core.devdocs.model import ev, scrub

GUIDES = Path("release") / "release-guides.json"
DEFAULT_ENVS = ("local", "dev", "stage", "prod", "live")
_TAG = re.compile(r"^(?:(.+)-)?v(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")
_MERGE = re.compile(r"^Merge pull request #(\d+) from ([^/\s]+)/(\S+)")
_CASE = re.compile(r"case\s+\"?\$\{\{\s*github\.ref_name\s*\}\}\"?\s+in(.*?)\besac\b", re.S)
_ARM = re.compile(r"^[ \t]*([\w./*|-]+)\)[ \t]*$", re.M)
_OUT = re.compile(r"echo\s+[\"']?([\w-]+)=([^\"'\s>]*)[\"']?\s*>>\s*\"?\$GITHUB_OUTPUT")
_SECRET_REF = re.compile(r"secrets\.([A-Za-z0-9_]+)")
_ADR = re.compile(r"ADR\s+(h?\d{4})")   # h = 하네스 ADR 접두 대역 (스펙 0122)
_SCRIPT = re.compile(r"(?:^|\s)(?:bash\s+|sh\s+|\./)?((?:\.github|scripts|ci)/[\w./-]+\.sh)\b")
_ENV_REF = re.compile(r"env\.([A-Z][A-Z0-9_]*)")
_KEY = re.compile(r"""^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[\w.\-/$]+)\s*:(?:\s|$)""")
GUIDE_FIELDS = ("branches", "branchRules", "approval", "rollback")
EXAMPLES = 3


# ── 작은 YAML 읽개 ──────────────────────────────────────────────
# 워크플로·k8s 매니페스트에 쓰이는 블록 형식(맵·목록·블록 스칼라·흐름 목록)만 읽는다. 값은 모두 문자열로 둔다
# (불·숫자로 바꾸지 않는다 — `on` 키와 "false" 같은 값을 원문대로 싣기 위해서다). 키·항목마다 줄 번호를 남긴다.
class YMap(dict):
    def __init__(self):
        super().__init__()
        self.lines = {}


class YSeq(list):
    def __init__(self):
        super().__init__()
        self.lines = []


def _strip_comment(s):
    q = None
    for i, c in enumerate(s):
        if q:
            if c == q:
                q = None
        elif c in "\"'" and (i == 0 or s[i - 1] in " \t[{,:"):
            q = c
        elif c == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _unquote(s):
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return s[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


def _scalar(s):
    s = _strip_comment(s).strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        out = YSeq()
        for part in ([] if not inner else re.findall(r"""\s*("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^,]+)\s*(?:,|$)""", inner)):
            out.append(_unquote(part.strip()))
        return out
    if s == "{}":
        return YMap()
    return _unquote(s)


class _Parser:
    def __init__(self, lines, base):
        self.L, self.i, self.base = lines, 0, base

    def _peek(self):
        while self.i < len(self.L):
            raw = self.L[self.i]
            st = raw.strip()
            if not st or st.startswith("#"):
                self.i += 1
                continue
            return len(raw) - len(raw.lstrip(" ")), raw.strip()
        return None

    def node(self, indent):
        p = self._peek()
        if p is None:
            return None
        return self.seq(p[0]) if p[1] == "-" or p[1].startswith("- ") else self.map(p[0])

    def map(self, indent):
        m = YMap()
        while True:
            p = self._peek()
            if p is None or p[0] < indent:
                break
            if p[0] > indent or p[1] == "-" or p[1].startswith("- "):
                if p[0] == indent:
                    break
                self.i += 1
                continue
            km = _KEY.match(p[1])
            if not km:
                self.i += 1
                continue
            key = _unquote(km.group(1))
            ln = self.base + self.i + 1
            rest = p[1][km.end():]
            self.i += 1
            m[key] = self.value(rest, indent)
            m.lines[key] = ln
        return m

    def value(self, rest, indent):
        r = _strip_comment(rest).strip()
        if r[:1] in ("|", ">") and re.fullmatch(r"[|>][+-]?\d?", r):
            return self.block(indent)
        if r == "":
            p = self._peek()
            if p and (p[0] > indent or (p[0] == indent and (p[1] == "-" or p[1].startswith("- ")))):
                return self.node(p[0])
            return None
        return _scalar(r)

    def block(self, indent):
        out, bi = [], None
        while self.i < len(self.L):
            raw = self.L[self.i]
            if raw.strip():
                ind = len(raw) - len(raw.lstrip(" "))
                if ind <= indent:
                    break
                bi = ind if bi is None else bi
                out.append(raw[bi:] if len(raw) >= bi else raw.strip())
            else:
                out.append("")
            self.i += 1
        while out and not out[-1]:
            out.pop()
        return "\n".join(out)

    def seq(self, indent):
        s = YSeq()
        while True:
            p = self._peek()
            if p is None or p[0] != indent or not (p[1] == "-" or p[1].startswith("- ")):
                break
            ln = self.base + self.i + 1
            item = p[1][1:].strip()
            if not item:
                self.i += 1
                q = self._peek()
                val = self.node(q[0]) if q and q[0] > indent else None
            elif _KEY.match(item) or item == "-" or item.startswith("- "):
                # "- key: v" 는 그 자리에서 시작하는 맵이다 — 줄을 들여쓴 맵으로 바꿔 다시 읽는다
                sub = indent + (len(p[1]) - len(item))
                self.L[self.i] = " " * sub + item
                val = self.node(sub)
            else:
                self.i += 1
                val = _scalar(item)
            s.append(val)
            s.lines.append(ln)
        return s


def yaml_docs(text):
    """YAML 문서 여러 개(---) → [(시작 줄, 값)]."""
    lines = text.replace("\r\n", "\n").replace("\t", "  ").split("\n")
    docs, cur, start = [], [], 0
    for idx, ln in enumerate(lines):
        if re.match(r"^(---|\.\.\.)\s*(#.*)?$", ln):
            docs.append((start, cur))
            cur, start = [], idx + 1
        else:
            cur.append(ln)
    docs.append((start, cur))
    out = []
    for st, ls in docs:
        if any(x.strip() and not x.strip().startswith("#") for x in ls):
            out.append((st + 1, _Parser(list(ls), st).node(0)))
    return out


def yaml_one(text):
    d = yaml_docs(text)
    return d[0][1] if d else None


def _get(obj, *path):
    for k in path:
        if isinstance(obj, dict):
            obj = obj.get(k)
        elif isinstance(obj, list) and isinstance(k, int) and -len(obj) <= k < len(obj):
            obj = obj[k]
        else:
            return None
    return obj


def _as_list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def _rel(be, p):
    return Path(p).relative_to(be).as_posix()


def _read(p):
    try:
        return Path(p).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _git(be, *args):
    try:
        r = subprocess.run(["git", "-C", str(be)] + list(args), capture_output=True, text=True, encoding="utf-8", timeout=60)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


# ── 앱 목록 ────────────────────────────────────────────────────
def settings_apps(be):
    for name in ("settings.gradle", "settings.gradle.kts"):
        text = _read(Path(be) / name)
        if text is None:
            continue
        live = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("//"))
        return sorted(set(re.findall(r"""include\s*\(?\s*['"]:apps:([\w-]+)['"]""", live)))
    return []


def server_port(be, svc):
    for name in ("application.yml", "application.yaml"):
        text = _read(Path(be) / "apps" / svc / "src" / "main" / "resources" / name)
        if text is None:
            continue
        for _, doc in yaml_docs(text):
            v = _get(doc, "server", "port")
            if isinstance(v, str):
                m = re.fullmatch(r"\$\{[^:}]+:(\d+)\}", v.strip())
                return m.group(1) if m else (v.strip() if v.strip().isdigit() else None)
    return None


# ── 워크플로 ───────────────────────────────────────────────────
def _env_value(v):
    if not isinstance(v, str):
        return {"value": json.dumps(v, ensure_ascii=False) if v is not None else ""}
    if "secrets." in v:
        return {"masked": True}
    return {"value": scrub(v)}


def _triggers(on):
    if isinstance(on, str):
        return [{"event": on}]
    if isinstance(on, list):
        return [{"event": e} for e in on if isinstance(e, str)]
    out = []
    for ev_, spec in (on or {}).items():
        t = {"event": ev_}
        if isinstance(spec, dict):
            for k in ("branches", "branches-ignore", "tags", "paths", "types", "workflows"):
                if spec.get(k) is not None:
                    t[k] = [str(x) for x in _as_list(spec.get(k))]
            inputs = spec.get("inputs")
            if isinstance(inputs, dict):
                t["inputs"] = [{"name": n, "type": _get(i, "type"), "description": _get(i, "description"), "default": _get(i, "default"),
                                "options": [str(x) for x in _as_list(_get(i, "options"))]} for n, i in inputs.items()]
        out.append(t)
    return out


def _step(s, rel, ln):
    run = s.get("run") if isinstance(s.get("run"), str) else None
    w = s.get("with") if isinstance(s.get("with"), dict) else {}
    with_ = {k: ("(secret)" if isinstance(v, str) and "secrets." in v else scrub(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)))
             for k, v in w.items()}
    return {"id": s.get("id"), "name": s.get("name") or (s.get("uses") or (run or "").strip().split("\n")[0][:60] or "-"),
            "uses": s.get("uses"), "if": s.get("if"), "run": run, "with": with_, "continueOnError": s.get("continue-on-error"),
            "evidence": ev(rel, ln)}


def _job(jid, j, rel, ln):
    env_ = j.get("environment")
    env_ = env_.get("name") if isinstance(env_, dict) else env_
    conc = j.get("concurrency")
    if isinstance(conc, dict):
        conc = {"group": conc.get("group"), "cancelInProgress": conc.get("cancel-in-progress")}
    elif conc is not None:
        conc = {"group": conc, "cancelInProgress": None}
    perms = j.get("permissions")
    perms = dict(perms) if isinstance(perms, dict) else perms
    steps = j.get("steps") or []
    matrix = _get(j, "strategy", "matrix")
    return {"id": jid, "name": j.get("name") or jid, "needs": [str(x) for x in _as_list(j.get("needs"))], "if": j.get("if"),
            "environment": env_, "concurrency": conc, "permissions": perms, "runsOn": j.get("runs-on"),
            "matrix": {k: str(v) for k, v in matrix.items()} if isinstance(matrix, dict) else None,
            "uses": j.get("uses"),
            "steps": [_step(s, rel, steps.lines[i] if isinstance(steps, YSeq) and i < len(steps.lines) else ln)
                      for i, s in enumerate(steps) if isinstance(s, dict)],
            "evidence": ev(rel, ln)}


def read_workflows(be):
    root = Path(be) / ".github" / "workflows"
    out = []
    if not root.is_dir():
        return out
    for p in sorted(list(root.glob("*.yml")) + list(root.glob("*.yaml"))):
        text = _read(p)
        if text is None:
            continue
        rel = _rel(be, p)
        doc = yaml_one(text)
        if not isinstance(doc, dict):
            out.append({"file": rel, "name": p.stem, "error": "YAML 을 읽지 못했다", "triggers": [], "env": {}, "jobs": [], "secrets": [],
                        "deploys": False, "raw": text})
            continue
        jobs = doc.get("jobs") if isinstance(doc.get("jobs"), dict) else {}
        out.append({"file": rel, "name": doc.get("name") or p.stem, "triggers": _triggers(doc.get("on")),
                    "env": {k: _env_value(v) for k, v in (doc.get("env") or {}).items()} if isinstance(doc.get("env"), dict) else {},
                    "permissions": dict(doc["permissions"]) if isinstance(doc.get("permissions"), dict) else doc.get("permissions"),
                    "jobs": [_job(jid, j, rel, jobs.lines.get(jid, 1)) for jid, j in jobs.items() if isinstance(j, dict)],
                    "secrets": sorted(set(_SECRET_REF.findall(text))),
                    "deploys": bool(re.search(r"kubectl|k8s-deploy|helm\s|kustomize", text)), "raw": text})
    return out


def branch_mapping(workflows):
    """run 스크립트의 case "${{ github.ref_name }}" 가지 → {브랜치: {출력 키: 값}}. 배포 워크플로를 먼저 본다."""
    for wf in sorted(workflows, key=lambda w: not w["deploys"]):
        for j in wf["jobs"]:
            for s in j["steps"]:
                if not s["run"]:
                    continue
                m = _CASE.search(s["run"])
                if not m:
                    continue
                body = m.group(1)
                arms = list(_ARM.finditer(body))
                rows = []
                for i, a in enumerate(arms):
                    seg = body[a.end():arms[i + 1].start() if i + 1 < len(arms) else len(body)]
                    seg = seg.split(";;")[0]
                    vals = {k: v for k, v in _OUT.findall(seg)}
                    for b in a.group(1).split("|"):
                        rows.append({"branch": b, "values": vals})
                return {"rows": rows, "keys": sorted({k for r in rows for k in r["values"]}), "workflow": wf["file"],
                        "job": j["id"], "step": s["name"], "stepId": s["id"], "evidence": s["evidence"]}
    return None


def _env_key(keys):
    for k in keys:
        if re.search(r"(^|[-_])env(ironment)?($|[-_])", k, re.I):
            return k
    return None


def _push_branches(wf):
    for t in wf["triggers"]:
        if t["event"] == "push":
            return t.get("branches") or []
    return []


def _dispatch_options(wf):
    for t in wf["triggers"]:
        if t["event"] == "workflow_dispatch":
            for i in t.get("inputs") or []:
                if i.get("options"):
                    return {"input": i["name"], "options": [o for o in i["options"] if o != "all"]}
    return None


def _filter_keys(wf):
    for j in wf["jobs"]:
        for s in j["steps"]:
            if (s["uses"] or "").startswith("dorny/paths-filter") and isinstance(s["with"].get("filters"), str):
                doc = yaml_one(s["with"]["filters"])
                if isinstance(doc, dict):
                    return sorted(doc)
    return None


def scripts_of(be, workflows):
    seen, out = set(), []
    for wf in workflows:
        for j in wf["jobs"]:
            for s in j["steps"]:
                for path in _SCRIPT.findall(s["run"] or ""):
                    if path in seen:
                        continue
                    seen.add(path)
                    text = _read(Path(be) / path)
                    if text is None:
                        out.append({"path": path, "header": None, "usedBy": [], "raw": ""})
                        continue
                    head = []
                    for ln in text.splitlines()[1 if text.startswith("#!") else 0:]:
                        if ln.startswith("#"):
                            head.append(ln[1:][1:] if ln[1:2] == " " else ln[1:])
                        elif head or ln.strip():
                            break
                    out.append({"path": path, "header": "\n".join(head).strip() or None, "usedBy": [], "raw": text})
    for sc in out:
        for wf in workflows:
            for j in wf["jobs"]:
                for s in j["steps"]:
                    if sc["path"] in (s["run"] or ""):
                        sc["usedBy"].append({"workflow": wf["file"], "job": j["id"], "step": s["name"]})
    return out


def adr_refs(be, texts):
    nums = sorted({n for t in texts for n in _ADR.findall(t or "")})
    root = Path(be) / "claude_docs" / "decisions"
    out = []
    for n in nums:
        f = next(iter(sorted(root.glob("%s-*.md" % n))), None) if root.is_dir() else None
        title = None
        if f:
            first = (_read(f) or "").splitlines()[:1]
            title = re.sub(r"^#\s*h?\d+\.\s*", "", first[0]).strip() if first else None
        out.append({"number": n, "title": title, "file": _rel(be, f) if f else None})
    return out


# ── 태그·release-please ───────────────────────────────────────
def tag_groups(be):
    raw = _git(be, "for-each-ref", "refs/tags", "--format=%(refname:short)%09%(creatordate:short)")
    if raw is None:
        return None
    groups = {}
    for ln in raw.splitlines():
        if "\t" not in ln:
            continue
        name, date = ln.split("\t", 1)
        m = _TAG.match(name)
        if not m:
            continue
        g = groups.setdefault(m.group(1) or "(저장소)", [])
        g.append((tuple(int(x) for x in m.group(2, 3, 4)), name, date))
    out = []
    for g, xs in sorted(groups.items()):
        xs.sort()
        out.append({"name": g, "count": len(xs), "latest": xs[-1][1], "latestDate": xs[-1][2], "first": xs[0][1], "firstDate": xs[0][2]})
    return out


def release_please(be):
    cfg = _read(Path(be) / "release-please-config.json")
    if cfg is None:
        return None
    try:
        c = json.loads(cfg)
    except ValueError:
        return {"error": "release-please-config.json 을 읽지 못했다", "packages": []}
    try:
        man = json.loads(_read(Path(be) / ".release-please-manifest.json") or "{}")
    except ValueError:
        man = {}
    pk = []
    for path, p in (c.get("packages") or {}).items():
        p = p or {}
        comp = p.get("component") or p.get("package-name") or Path(path).name
        sep = p.get("tag-separator", c.get("tag-separator", "-"))
        incl_c = p.get("include-component-in-tag", c.get("include-component-in-tag", True))
        incl_v = p.get("include-v-in-tag", c.get("include-v-in-tag", True))
        fmt = ("%s%s" % (comp, sep) if incl_c else "") + ("v" if incl_v else "") + "{semver}"
        pk.append({"path": path, "component": comp, "releaseType": p.get("release-type") or c.get("release-type"),
                   "tagFormat": fmt, "version": man.get(path)})
    return {"releaseType": c.get("release-type"), "packages": pk, "file": "release-please-config.json"}


# ── 머지 기록의 브랜치 접두 ────────────────────────────────────
def merge_prefixes(be, rules):
    raw = _git(be, "log", "--merges", "--format=%H%x09%cs%x09%s", "HEAD")
    if raw is None:
        return None
    since = (rules or {}).get("since") or ""
    ignore = set((rules or {}).get("ignore") or [])
    agg, total, skipped = {}, 0, 0
    for ln in raw.splitlines():
        parts = ln.split("\t", 2)
        if len(parts) < 3:
            continue
        sha, date, subj = parts
        m = _MERGE.match(subj)
        if not m:
            continue
        if since and date < since:
            continue
        branch = m.group(3)
        prefix = branch.split("/", 1)[0] if "/" in branch else branch
        if branch in ignore or prefix in ignore:
            skipped += 1
            continue
        total += 1
        a = agg.setdefault(prefix, {"prefix": prefix, "count": 0, "lastDate": date, "examples": []})
        a["count"] += 1
        a["lastDate"] = max(a["lastDate"], date)
        a["examples"].append({"pr": m.group(1), "branch": branch, "date": date})
    # 예시는 가장 먼저 머지된 브랜치 셋 — 새 PR 이 머지돼도 바뀌지 않는다 (요청자 2026-11-17). git log 는 새것부터라 뒤에서 자른다
    for a in agg.values():
        a["examples"] = sorted(a["examples"], key=lambda e: (e["date"], int(e["pr"])))[:EXAMPLES]
    rows = sorted(agg.values(), key=lambda r: (-r["count"], r["prefix"]))
    return {"rows": rows, "total": total, "ignored": skipped, "since": since or None}


# ── 매니페스트 ──────────────────────────────────────────────────
def _container(spec):
    cs = _get(spec, "containers") or []
    return cs[0] if cs and isinstance(cs[0], dict) else {}


def _probe(c, key):
    hg = _get(c, key, "httpGet")
    if isinstance(hg, dict):
        return "%s:%s" % (hg.get("path") or "/", hg.get("port") or "-")
    if _get(c, key, "tcpSocket"):
        return "tcp:%s" % _get(c, key, "tcpSocket", "port")
    return None


def _image_repo(img):
    if not img:
        return None, None
    last = img.rsplit("/", 1)[-1]
    if ":" in last:
        return img.rsplit(":", 1)[0], img.rsplit(":", 1)[1]
    return img, None


def _resource(doc, rel, ln):
    kind = doc.get("kind")
    r = {"kind": kind, "name": _get(doc, "metadata", "name"), "namespace": _get(doc, "metadata", "namespace"), "evidence": ev(rel, ln)}
    pod = None
    if kind in ("Deployment", "StatefulSet", "DaemonSet"):
        r["replicas"] = _get(doc, "spec", "replicas")
        r["strategy"] = _get(doc, "spec", "strategy", "type") or _get(doc, "spec", "updateStrategy", "type")
        pod = _get(doc, "spec", "template", "spec")
    elif kind == "CronJob":
        r["schedule"] = _get(doc, "spec", "schedule")
        pod = _get(doc, "spec", "jobTemplate", "spec", "template", "spec")
    elif kind == "Job":
        pod = _get(doc, "spec", "template", "spec")
    elif kind == "Service":
        r["type"] = _get(doc, "spec", "type") or "ClusterIP"
        r["ports"] = ["%s→%s" % (p.get("port"), p.get("targetPort") or p.get("port")) for p in (_get(doc, "spec", "ports") or []) if isinstance(p, dict)]
    elif kind == "Ingress":
        r["hosts"] = [x.get("host") for x in (_get(doc, "spec", "rules") or []) if isinstance(x, dict) and x.get("host")]
        r["tls"] = bool(_get(doc, "spec", "tls"))
    elif kind in ("PersistentVolume", "PersistentVolumeClaim"):
        r["storage"] = _get(doc, "spec", "capacity", "storage") or _get(doc, "spec", "resources", "requests", "storage")
        r["accessModes"] = [str(x) for x in _as_list(_get(doc, "spec", "accessModes"))]
    if isinstance(pod, dict):
        c = _container(pod)
        repo, tag = _image_repo(c.get("image"))
        r.update({"image": c.get("image"), "imageRepo": repo, "imageTag": tag, "container": c.get("name"),
                  "ports": [str(p.get("containerPort")) for p in (c.get("ports") or []) if isinstance(p, dict) and p.get("containerPort")],
                  "envCount": len(c.get("env") or []) + len(c.get("envFrom") or []),
                  "readiness": _probe(c, "readinessProbe"), "liveness": _probe(c, "livenessProbe"),
                  "resources": {k: dict(v) for k, v in (c.get("resources") or {}).items() if isinstance(v, dict)} or None,
                  "nodeSelector": ", ".join("%s=%s" % kv for kv in (pod.get("nodeSelector") or {}).items()) or None,
                  "serviceAccount": pod.get("serviceAccountName")})
    return r


def read_manifests(be, envs):
    root = Path(be) / "deploy"
    out = []
    if not root.is_dir():
        return out
    for p in sorted(list(root.rglob("*.yaml")) + list(root.rglob("*.yml"))):
        parts = p.relative_to(root).parts
        if len(parts) < 2:
            continue
        svc = parts[0]
        env_ = None
        if len(parts) >= 3 and parts[-2] in envs:
            env_ = parts[-2]
        else:
            head = p.stem.split("-", 1)[0]
            env_ = head if head in envs else None
        text = _read(p)
        if text is None:
            continue
        rel = _rel(be, p)
        for ln, doc in yaml_docs(text):
            if isinstance(doc, dict) and doc.get("kind"):
                r = _resource(doc, rel, ln)
                r.update({"service": svc, "env": env_ or "-", "file": rel})
                out.append(r)
    return out


def dockerfiles(be):
    out = []
    for p in sorted([Path(be) / "Dockerfile"] + list((Path(be) / "apps").glob("*/Dockerfile"))):
        text = _read(p)
        if text is None:
            continue
        out.append({"file": _rel(be, p), "from": re.findall(r"(?im)^FROM\s+(\S+)", text), "args": re.findall(r"(?im)^ARG\s+(\w+)", text),
                    "entrypoint": (re.findall(r"(?im)^ENTRYPOINT\s+(.+)$", text) or [None])[-1]})
    return out


def repo_web(be):
    """GitHub 원격이면 (저장소 웹 주소, 기본 브랜치). 산출물 위치와 무관하게 README 로 링크하려고 쓴다."""
    url = (_git(be, "remote", "get-url", "origin") or "").strip()
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    if not m:
        return None
    head = (_git(be, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "").strip()
    return {"url": "https://github.com/" + m.group(1), "branch": head.split("/", 1)[1] if "/" in head else "HEAD"}


def _gh_anchor(title):
    """GitHub 이 Markdown 제목에 붙이는 앵커 — 소문자, 문장부호 제거, 공백은 '-'."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", title.strip().lower()))


def readme_human_work(be, web=None):
    p = Path(be) / "deploy" / "README.md"
    text = _read(p)
    if text is None:
        return []
    out = []
    rel = _rel(be, p)
    for i, ln in enumerate(text.splitlines(), 1):
        m = re.match(r"^(#{2,4})\s+(.*사람 작업.*)$", ln)
        if m:
            title = m.group(2).strip()
            link = "%s/blob/%s/%s#%s" % (web["url"], web["branch"], rel, _gh_anchor(title)) if web else None
            out.append({"title": title, "level": len(m.group(1)), "link": link, "evidence": ev(rel, i)})
    return out


# ── 분석 ───────────────────────────────────────────────────────
def analyze(be, md, guides):
    """guides 는 release-guides.json 내용."""
    guides = guides or {}
    be = Path(be)
    apps = settings_apps(be)
    wfs = read_workflows(be)
    mapping = branch_mapping(wfs)
    env_key = _env_key(mapping["keys"]) if mapping else None
    envs = set(DEFAULT_ENVS) | {r["values"].get(env_key) for r in (mapping or {}).get("rows", []) if env_key and r["values"].get(env_key)}
    envs |= {b.get("env") for b in guides.get("branches") or [] if b.get("env")}
    deploy_wf = next((w for w in wfs if w["deploys"]), None)
    manifests = read_manifests(be, envs)
    rp = release_please(be)
    tags = tag_groups(be)
    rules = guides.get("branchRules") or {}
    merges = merge_prefixes(be, rules)
    scripts = scripts_of(be, wfs)
    adrs = adr_refs(be, [w["raw"] for w in wfs] + [s["raw"] for s in scripts])
    image_base = None
    if deploy_wf:
        for k, v in deploy_wf["env"].items():
            if re.search(r"IMAGE|REGISTRY", k) and v.get("value"):
                image_base = {"key": k, "value": v["value"].rstrip("/")}
                break
    build_tags = []
    for wf in wfs:
        for j in wf["jobs"]:
            for s in j["steps"]:
                if (s["uses"] or "").startswith("docker/build-push-action") and s["with"].get("tags"):
                    build_tags.append({"workflow": wf["file"], "job": j["id"], "step": s["name"], "tags": s["with"]["tags"], "evidence": s["evidence"]})
    deployers, guards, rollbacks, environments = [], [], [], []
    for wf in wfs:
        for k, v in wf["env"].items():
            if re.search(r"(DEPLOYERS|APPROVERS)$", k) and v.get("value"):
                deployers.append({"workflow": wf["file"], "key": k, "accounts": [a.strip() for a in v["value"].split(",") if a.strip()]})
        dkeys = {d["key"] for d in deployers if d["workflow"] == wf["file"]}
        for j in wf["jobs"]:
            if j["environment"]:
                environments.append({"workflow": wf["file"], "job": j["id"], "expr": j["environment"], "evidence": j["evidence"]})
            for s in j["steps"]:
                refs = set(_ENV_REF.findall((s["if"] or "") + " " + (s["run"] or "")))
                if refs & dkeys:
                    guards.append({"workflow": wf["file"], "job": j["id"], "step": s["name"], "if": s["if"], "evidence": s["evidence"]})
                if re.search(r"rollout\s+undo|helm\s+rollback", s["run"] or ""):
                    rollbacks.append({"workflow": wf["file"], "job": j["id"], "step": s["name"], "if": s["if"], "evidence": s["evidence"]})
    ports = {a: server_port(be, a) for a in apps}
    web = repo_web(be)

    issues = []
    map_envs = sorted({r["values"].get(env_key) for r in mapping["rows"] if r["values"].get(env_key)}) if mapping and env_key else []
    have = {(m["service"], m["env"]) for m in manifests}
    if manifests:
        for a in apps:
            for e in map_envs:
                if (a, e) not in have:
                    issues.append({"kind": "missingManifest", "target": "%s / %s" % (a, e), "detail": "deploy/ 에 이 환경의 매니페스트가 없다"})
    if deploy_wf:
        lists = {"settings.gradle 앱": apps}
        opt = _dispatch_options(deploy_wf)
        if opt:
            lists["수동 실행 선택지(%s)" % opt["input"]] = opt["options"]
        fk = _filter_keys(deploy_wf)
        if fk is not None:
            lists["경로 필터 키"] = fk
        base_name, base = "settings.gradle 앱", set(apps)
        for name, xs in lists.items():
            if name == base_name:
                continue
            only_l, only_b = sorted(set(xs) - base), sorted(base - set(xs))
            if only_l or only_b:
                issues.append({"kind": "serviceListDrift", "target": name,
                               "detail": "이 목록에만 있음 %s / 앱 목록에만 있음 %s" % (",".join(only_l) or "-", ",".join(only_b) or "-")})
    for m in manifests:
        if m["kind"] not in ("Deployment", "StatefulSet", "CronJob", "Job", "DaemonSet"):
            continue
        sp = ports.get(m["service"])
        if sp and m.get("ports") and sp not in m["ports"]:
            issues.append({"kind": "portDrift", "target": "%s / %s" % (m["service"], m["env"]),
                           "detail": "컨테이너 포트 %s, application.yml server.port %s" % (",".join(m["ports"]), sp)})
        if image_base and m.get("imageRepo") and m["service"] in apps and m["imageRepo"] != "%s/%s" % (image_base["value"], m["service"]):
            issues.append({"kind": "imageRepo", "target": "%s / %s" % (m["service"], m["env"]),
                           "detail": "매니페스트 %s, 워크플로 기준 %s/%s" % (m["imageRepo"], image_base["value"], m["service"])})
    if tags:
        named = {t["name"] for t in tags}
        for svc in sorted({m["service"] for m in manifests if m["service"] in apps}):
            if svc not in named:
                issues.append({"kind": "noReleaseTag", "target": svc, "detail": "매니페스트는 있지만 %s-v* 태그가 없다" % svc})
    if merges and rules.get("prefixes"):
        allowed = {p.get("prefix") for p in rules["prefixes"]}
        for r in merges["rows"]:
            if r["prefix"] not in allowed:
                issues.append({"kind": "unknownBranchPrefix", "target": r["prefix"],
                               "detail": "규칙 밖 접두로 머지된 브랜치가 있다 (예: %s)" % r["examples"][0]["branch"]})
    need = list(GUIDE_FIELDS) + ([] if rp else ["versioning"])
    for f in need:
        if not guides.get(f) or (f == "rollback" and not (guides.get(f) or {}).get("manual")):
            issues.append({"kind": "noGuideField", "target": f, "detail": "release-guides.json 의 %s 가 비어 있다" % f})
    for w in wfs:
        if w.get("error"):
            issues.append({"kind": "noGuideField", "target": w["file"], "detail": w["error"]})

    for w in wfs:
        w.pop("raw", None)
    for s in scripts:
        s.pop("raw", None)
    present = bool(wfs or manifests or guides)
    return {"present": present, "apps": apps, "ports": ports, "workflows": wfs, "deployWorkflow": deploy_wf["file"] if deploy_wf else None,
            "mapping": mapping, "envKey": env_key, "envs": map_envs, "pushBranches": _push_branches(deploy_wf) if deploy_wf else [],
            "manifests": manifests, "dockerfiles": dockerfiles(be), "imageBase": image_base, "buildTags": build_tags,
            "releasePlease": rp, "tags": tags, "merges": merges, "scripts": scripts, "adrs": adrs,
            "deployers": deployers, "guards": guards, "rollbacks": rollbacks, "environments": environments,
            "humanWork": readme_human_work(be, web), "web": web,
            "guide": {"branches": guides.get("branches") or [], "branchRules": rules, "versioning": guides.get("versioning") or {},
                      "approval": guides.get("approval") or [], "rollback": guides.get("rollback") or {}, "notes": guides.get("notes")},
            "guideMeta": guides.get("meta") or {}, "issues": issues}


def signature(rel):
    """판정기·변경 이력이 대조할 항목별 서명 — 근거 줄과 배포마다 바뀌는 최신 태그·머지 건수는 뺀다."""
    items = {}
    for r in (rel.get("mapping") or {}).get("rows", []):
        items["branch:" + r["branch"]] = r["values"]
    for w in rel["workflows"]:
        items["workflow:" + w["file"]] = {"triggers": w["triggers"],
                                          "jobs": {j["id"]: {"needs": j["needs"], "if": j["if"], "environment": j["environment"],
                                                             "steps": [[s["name"], s["uses"], s["if"]] for s in j["steps"]]} for j in w["jobs"]}}
    for m in rel["manifests"]:
        k = "manifest:%s/%s/%s/%s" % (m["service"], m["env"], m["kind"], m["name"])
        items[k] = {x: m.get(x) for x in ("replicas", "strategy", "imageRepo", "ports", "nodeSelector", "readiness", "liveness",
                                          "schedule", "type", "hosts", "storage", "serviceAccount")}
    items["tagGroups"] = sorted(t["name"] for t in rel["tags"] or [])
    items["prefixRules"] = sorted(p.get("prefix") or "" for p in rel["guide"]["branchRules"].get("prefixes") or [])
    return items


# ── Mermaid ───────────────────────────────────────────────────
def _lab(s, n=60):
    s = re.sub(r"\$\{\{\s*(.*?)\s*\}\}", r"\1", str(s or ""))
    s = s if len(s) <= n else s[:n - 1] + "…"
    return s.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _nid(prefix, s):
    return prefix + re.sub(r"[^A-Za-z0-9]", "_", s)


def mermaid_branches(rel):
    mp = rel.get("mapping")
    gb = rel["guide"]["branches"]
    if not mp and not gb:
        return None
    lines = ["flowchart LR"]
    pref = [p.get("prefix") for p in rel["guide"]["branchRules"].get("prefixes") or [] if p.get("prefix")]
    lines.append('  work["작업 브랜치<br/>%s"]' % _lab(" · ".join(p + "/" for p in pref[:6]) or "규칙 미기재"))
    names = []
    for r in (mp or {}).get("rows", []):
        names.append(r["branch"])
    for b in gb:
        if b.get("name") and b["name"] not in names:
            names.append(b["name"])
    gmap = {b.get("name"): b for b in gb}
    for n in names:
        lines.append('  %s["%s"]' % (_nid("b_", n), _lab(n)))
    edges = 0
    for n in names:
        for src in _as_list((gmap.get(n) or {}).get("mergeFrom")):
            s_id = "work" if src in ("work", "작업 브랜치") else _nid("b_", src)
            if src not in names and s_id != "work":
                lines.append('  %s["%s"]' % (s_id, _lab(src)))
            how = (gmap.get(n) or {}).get("mergeMethod") or ""
            lines.append("  %s -->%s %s" % (s_id, ('|"%s"|' % _lab(how, 40)) if how else "", _nid("b_", n)))
            edges += 1
    if not edges and names:
        lines.append("  work -.-> %s" % _nid("b_", names[0]))
    key = rel.get("envKey")
    for r in (mp or {}).get("rows", []):
        e = r["values"].get(key) if key else None
        if not e:
            continue
        extra = [v for k, v in r["values"].items() if k != key][:1]
        lines.append('  %s(["%s%s"])' % (_nid("e_", r["branch"]), _lab(e), ("<br/>" + _lab(extra[0], 40)) if extra else ""))
        lines.append('  %s ==>|"배포"| %s' % (_nid("b_", r["branch"]), _nid("e_", r["branch"])))
    lines.append("  classDef env fill:#e8f1ff,stroke:#3b5fc0")
    envs = [_nid("e_", r["branch"]) for r in (mp or {}).get("rows", []) if key and r["values"].get(key)]
    if envs:
        lines.append("  class %s env" % ",".join(envs))
    return "\n".join(lines)


STEP_COLUMN = 7


def mermaid_pipeline(wf):
    """job 은 가로로 잇고, job 안의 step 은 번호를 붙여 STEP_COLUMN 개씩 세로 칸으로 나눈다.
    한 줄로 이으면 step 이 스무 개인 job 이 화면 몇 장 높이가 된다. 칸 사이는 보이지 않는 연결(~~~)이라
    순서는 번호로 읽는다 — 칸 안쪽 노드에 바깥 연결을 걸면 Mermaid 가 칸의 방향을 무시한다."""
    if not wf or not wf["jobs"]:
        return None
    lines = ['%%{init: {"flowchart": {"rankSpacing": 28, "nodeSpacing": 18}}}%%', "flowchart LR"]
    trig = []
    for t in wf["triggers"]:
        trig.append(t["event"] + ((" " + "·".join(t["branches"])) if t.get("branches") else ""))
    lines.append('  trig(["%s"])' % _lab(" / ".join(trig), 80))
    cond, col_ids = [], []
    for j in wf["jobs"]:
        jid = _nid("j_", j["id"])
        lines.append('  subgraph %s["%s"]' % (jid, _lab(j["name"])))
        lines.append("    direction LR")
        steps = j["steps"]
        cols = [steps[i:i + STEP_COLUMN] for i in range(0, len(steps), STEP_COLUMN)]
        for c, col in enumerate(cols):
            cid = "%s_c%d" % (jid, c)
            col_ids.append(cid)
            lines.append('    subgraph %s[" "]' % cid)
            lines.append("      direction TB")
            prev = None
            for k, s in enumerate(col):
                n = c * STEP_COLUMN + k
                sid = "%s_s%d" % (jid, n)
                lines.append('      %s["%d. %s"]' % (sid, n + 1, _lab(s["name"], 44)))
                if s["if"]:
                    cond.append(sid)
                if prev:
                    lines.append("      %s --> %s" % (prev, sid))
                prev = sid
            lines.append("    end")
            if c:
                lines.append("    %s_c%d ~~~ %s" % (jid, c - 1, cid))
        if not steps:
            lines.append('    %s_none["%s"]' % (jid, _lab(j["uses"] or "step 없음")))
        lines.append("  end")
    for j in wf["jobs"]:
        if not j["needs"]:
            lines.append("  trig --> %s" % _nid("j_", j["id"]))
        for n in j["needs"]:
            lines.append('  %s -->%s %s' % (_nid("j_", n), ('|"%s"|' % _lab(j["if"], 40)) if j["if"] else "", _nid("j_", j["id"])))
    lines.append("  classDef cond stroke-dasharray: 4 3")
    for cid in col_ids:
        lines.append("  style %s fill:none,stroke:none" % cid)
    if cond:
        lines.append("  class %s cond" % ",".join(cond))
    return "\n".join(lines)
