"""배치 작업 명세서 — Spring Batch Job 정의와 스케줄러 매니페스트를 읽는다 (스펙 0073).

원본은 둘이다. Job 은 `new JobBuilder("이름", …)` 가 있는 설정 클래스에서, 스케줄은 `deploy/{배치 모듈}/{환경}/*.yaml`
의 CronJob 에서 읽는다. 환경 디렉터리 이름은 가정하지 않는다 — 하네스 골격은 live, 프로젝트는 prod 를 쓰기도 한다.
Job 의 한국어 이름·설명은 코드에 없으므로 사람이 적는 batch/job-guides.json 에서만 받는다. 짓지 않는다.
분석자가 저장소 근거로 적은 초안은 항목에 "status": "추정" 이 달려 있고, 사람이 지우기 전까지 추정으로 싣는다 (스펙 0082).
"""

import re
from pathlib import Path

from core.devdocs.model import CONFIRMED, INFERRED, UNKNOWN, ev, line_of, match_close, strip_java

GUIDES = "batch/job-guides.json"
GUESS = "추정"   # 분석자가 저장소 근거로 적은 초안 항목의 status
AUTO_PARAMS = ("run.timestamp",)   # 실행기가 실행마다 더하는 파라미터 — Job 이 읽는 값이 아니다
_FRAMEWORK = ("org.springframework.", "java.", "javax.", "jakarta.", "lombok.")
_PRIMITIVE = {"String", "int", "long", "Integer", "Long", "boolean", "Boolean", "double", "Double"}
WEEKDAY = {"0": "일", "1": "월", "2": "화", "3": "수", "4": "목", "5": "금", "6": "토", "7": "일",
           "SUN": "일", "MON": "월", "TUE": "화", "WED": "수", "THU": "목", "FRI": "금", "SAT": "토"}


# ── Job 정의 ────────────────────────────────────────────────────
def _read(root, rel, cache):
    if rel not in cache:
        raw = (Path(root) / rel).read_text(encoding="utf-8")
        cache[rel] = (raw, strip_java(raw))
    return cache[rel]


def _literal(raw, code, a, b):
    """code[a:b] 첫 문자열 리터럴의 원문 값 (strip_java 가 문자열을 공백으로 지워 둔다)."""
    m = re.search(r'"([^"\n]*)"', raw[a:b])
    return m.group(1) if m else None


def _const(t, name, ix):
    """상수 이름 → 문자열 값. 같은 클래스 상수만 본다."""
    c = (t.constants or {}).get(name) if t else None
    if not c:
        return None
    m = re.match(r'\s*"([^"]*)"\s*;?\s*$', c["value_raw"])
    return m.group(1) if m else None


def _dep_kind(type_name, owner, ix, feign_names):
    simple = re.sub(r"<.*$", "", type_name)
    imp = (owner.imports or {}).get(simple, "")
    if simple in _PRIMITIVE or imp.startswith(_FRAMEWORK):
        return None
    if simple in feign_names or ".internalclient." in imp:
        return "internal-client"
    if ".externalclient." in imp:
        return "external-client"
    t = ix.get(simple, owner)
    if simple.endswith("Mapper") or (t is not None and ix.has(t, "Mapper")):
        return "Mapper"
    if t is None and not imp:
        return None   # 같은 패키지 타입도 아닌 이름 — 제네릭 변수 등
    return "기타"


def _deps_of(items, owner, ix, feign_names, seg="", backend=None):
    """items 는 (타입, 변수 이름). internal-client 는 seg 안에서 부르는 메서드와 그 대상 내부 API 를 함께 싣는다."""
    seen, uniq = {}, []
    for typ, var in items:
        k = _dep_kind(typ, owner, ix, feign_names)
        if not k:
            continue
        t = re.sub(r"<.*$", "", typ)
        d = seen.get((k, t))
        if d is None:
            d = seen[(k, t)] = {"kind": k, "type": t}
            uniq.append(d)
        if k == "internal-client" and var and seg:
            names = d.setdefault("calls", [])
            for m in re.finditer(r"(?<![\w.])%s\s*\.\s*(\w+)\s*\(" % re.escape(var), seg):
                if m.group(1) not in names:
                    names.append(m.group(1))
    for d in uniq:
        if "calls" in d:
            d["calls"] = [_call(backend, d["type"], m) for m in sorted(d["calls"])]
    return uniq


def _call(backend, client, method):
    """Feign 메서드 하나 — 대상 서비스·HTTP 메서드·경로. 읽지 못한 칸은 None 이다."""
    tgt = (backend.feign_target(client, method) if backend is not None else None) or {}
    return {"method": method, "service": tgt.get("service"), "httpMethod": tgt.get("method"), "path": tgt.get("path")}


def _params_in(raw, code, a, b, owner, ix):
    """Job 파라미터 키 — getJobParameters() 로 읽는 키와 #{jobParameters['키']} (스펙 0073 §2)."""
    keys = []
    seg = code[a:b]
    holders = set(re.findall(r"(\w+)\s*=\s*[^;=]*?getJobParameters\(\)\s*;", seg))
    calls = [m for m in re.finditer(r"getJobParameters\(\)\s*\.\s*(?:get|getString|getLong|getDate|getDouble|getLocalDate|getLocalDateTime)\(\s*([^)]*?)\s*\)", seg)]
    for hname in holders:
        calls += list(re.finditer(r"\b%s\s*\.\s*(?:get|getString|getLong|getDate|getDouble|getLocalDate|getLocalDateTime)\(\s*([^)]*?)\s*\)" % re.escape(hname), seg))
    for m in calls:
        arg = m.group(1).strip()
        off = a + m.start(1)
        if not arg:
            continue
        if re.fullmatch(r"[A-Za-z_]\w*", arg):
            val = _const(owner, arg, ix)   # 상수 이름 — 같은 클래스의 문자열 상수만 푼다
        else:
            val = _literal(raw, code, off, off + len(m.group(1)) + 1)
        if val:
            keys.append({"key": val, "evidence": ev(owner.file, line_of(raw, off))})
    for m in re.finditer(r"jobParameters\[\s*['\"]([\w.\-]+)['\"]\s*\]", raw[a:b]):
        keys.append({"key": m.group(1), "evidence": ev(owner.file, line_of(raw, a + m.start()))})
    seen, out = set(), []
    for k in keys:
        if k["key"] not in seen:
            seen.add(k["key"])
            out.append(k)
    return out


def _unit(role, var, step_m, cfg, ix, root, cache, feign_names, backend=None):
    """스텝이 쓰는 처리 단위(Tasklet·Reader·Processor·Writer) 하나 — 클래스이거나 같은 설정의 @Bean 메서드다."""
    ptype = next((p["type"] for p in step_m["params"] if p["name"] == var), None)
    bean = next((m for m in cfg.methods if m["name"] == var and any(a["name"] == "Bean" for a in m["annotations"])), None)
    t = ix.get(ptype, cfg) if ptype else None
    if t is not None and t.kind == "class" and not (bean and ptype and ptype.startswith("Item")):
        raw, code = _read(root, t.file, cache)
        return {"role": role, "name": t.name, "form": "class", "evidence": ev(t.file, t.line, t.name),
                "deps": _deps_of([(f["type"], f["name"]) for f in t.field_list], t, ix, feign_names, code, backend),
                "params": _params_in(raw, code, 0, len(code), t, ix)}
    if bean is not None:
        raw, code = _read(root, cfg.file, cache)
        a, b = bean["body"] if bean["body"] else (0, 0)
        # @Value("#{jobParameters['키']}") 는 본문이 아니라 파라미터 자리에 있다 — 앞 메서드 본문 끝부터 본다
        a = max([m["body"][1] for m in cfg.methods if m["body"] and m["body"][1] < a] or [0])
        return {"role": role, "name": "%s()" % bean["name"], "form": "bean", "returnType": bean["returnType"],
                "evidence": ev(cfg.file, bean["line"], bean["name"]),
                "deps": _deps_of([(p["type"], p["name"]) for p in bean["params"]], cfg, ix, feign_names, code[a:b], backend),
                "params": _params_in(raw, code, a, b, cfg, ix)}
    return {"role": role, "name": ptype or var, "form": UNKNOWN, "evidence": ev(cfg.file, step_m["line"]), "deps": [], "params": []}


def _step(cfg, var, ix, root, cache, feign_names, backend=None):
    raw, code = _read(root, cfg.file, cache)
    m = next((x for x in cfg.methods if x["name"] == var and x["body"]), None)
    if m is None:
        return {"bean": var, "name": var, "type": UNKNOWN, "units": [], "evidence": ev(cfg.file, cfg.line)}
    a, b = m["body"]
    sm = re.search(r"new\s+StepBuilder\s*\(", code[a:b])
    name = _literal(raw, code, a + sm.end(), b) if sm else var
    seg = code[a:b]
    units, chunk = [], None
    tm = re.search(r"\.\s*tasklet\s*\(\s*(\w+)", seg)
    if tm:
        units.append(_unit("tasklet", tm.group(1), m, cfg, ix, root, cache, feign_names, backend))
        stype = "Tasklet"
    elif re.search(r"\.\s*(?:<[^>]*>\s*)?chunk\s*\(", seg):
        stype = "Chunk"
        cm = re.search(r"chunk\s*\(\s*([\w.]+)", seg)
        if cm:
            size = cm.group(1)
            chunk = _const(cfg, size, ix) if not size.isdigit() else size
            if chunk is None and size in (cfg.constants or {}):
                chunk = cfg.constants[size]["value_raw"].rstrip(";").strip()
            chunk = chunk or size
        for role in ("reader", "processor", "writer"):
            rm = re.search(r"\.\s*%s\s*\(\s*(\w+)" % role, seg)
            if rm:
                units.append(_unit(role, rm.group(1), m, cfg, ix, root, cache, feign_names, backend))
    else:
        stype = UNKNOWN
    return {"bean": var, "name": name or var, "type": stype, "chunkSize": chunk, "units": units,
            "evidence": ev(cfg.file, m["line"], var)}


def jobs(root, backend):
    """Job 목록. backend 는 dev-docs 의 Backend(Java 색인)다."""
    ix = backend.ix
    feign_names = {t.name for t in ix.types if ix.has(t, "FeignClient")}
    cache, out = {}, []
    for t in ix.types:
        if not t.methods:
            continue
        try:
            raw, code = _read(root, t.file, cache)
        except (OSError, UnicodeDecodeError):
            continue
        if "JobBuilder" not in code:
            continue
        for m in t.methods:
            if not m["body"]:
                continue
            a, b = m["body"]
            jm = re.search(r"new\s+JobBuilder\s*\(", code[a:b])
            if not jm:
                continue
            name = _literal(raw, code, a + jm.end(), b)
            if not name:
                continue
            seq = [x.group(1) for x in re.finditer(r"\.\s*(?:start|next|flow)\s*\(\s*(\w+)\s*(?:\(\s*\))?\s*\)", code[a:b])]
            steps = [_step(t, v, ix, root, cache, feign_names, backend) for v in seq]
            out.append({"name": name, "bean": m["name"], "module": t.module, "config": t.name,
                        "evidence": ev(t.file, line_of(raw, a + jm.start()), m["name"]), "steps": steps})
    return sorted(out, key=lambda j: j["name"])


def runner(root, backend, modules):
    """실행기 계약 — 종료 코드와 Job 지정 방식. CommandLineRunner 구현체에서 읽은 경우에만 싣는다."""
    ix = backend.ix
    for t in ix.types:
        if t.module not in modules or "CommandLineRunner" not in (t.implements or []):
            continue
        raw, code = _read(root, t.file, {})
        if "job.name" not in raw:
            continue
        codes = []
        for m in re.finditer(r"\bexitCode\s*=\s*(\(?[^;]+?\)?)\s*;", code):
            expr = m.group(1)
            cond = _enclosing(code, raw, m.start())
            tern = re.search(r"\?\s*(\d+)\s*:\s*(\d+)", expr)
            if tern:
                cm = re.search(r"\(([^?]+)\)\s*\?", raw[m.start(1):m.start(1) + len(expr)])
                c = re.sub(r"\s+", " ", cm.group(1)).strip() if cm else ""
                codes.append({"code": int(tern.group(1)), "when": c, "evidence": ev(t.file, line_of(raw, m.start()))})
                codes.append({"code": int(tern.group(2)), "when": "그 밖 (%s 아님)" % c if c else "그 밖", "evidence": ev(t.file, line_of(raw, m.start()))})
            elif re.fullmatch(r"\d+", expr.strip()):
                if expr.strip() == "0" and not cond:
                    continue   # 필드 초기값
                codes.append({"code": int(expr.strip()), "when": cond or "-", "evidence": ev(t.file, line_of(raw, m.start()))})
        return {"class": t.name, "evidence": ev(t.file, t.line, t.name), "args": "--job.name=" in raw or '"job.name"' in raw,
                "env": [k for k in ("JOB_NAME", "PARAMS") if '"%s"' % k in raw],
                "autoParams": [p for p in AUTO_PARAMS if '"%s"' % p in raw], "exitCodes": codes}
    return None


def _enclosing(code, raw, off):
    """off 를 감싼 가장 가까운 if(…)·catch(…) 의 조건 원문."""
    depth, k = 0, off
    while k > 0:
        k -= 1
        ch = code[k]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                head = code[max(0, k - 400):k].rstrip()
                if head.endswith(")"):
                    close = len(head) - 1
                    d, j = 0, close
                    while j >= 0:
                        if head[j] == ")":
                            d += 1
                        elif head[j] == "(":
                            d -= 1
                            if d == 0:
                                break
                        j -= 1
                    kw = re.search(r"(if|catch)\s*$", head[:j])
                    if kw:
                        base = max(0, k - 400)
                        text = raw[base + j + 1:base + close]
                        return "%s (%s)" % (kw.group(1), re.sub(r"\s+", " ", text).strip())
                    if re.search(r"\b(run|execute|main)\s*$", head[:j].rstrip()):
                        return ""
            else:
                depth -= 1
    return ""


# ── 스케줄러 매니페스트 ──────────────────────────────────────────
def _scalar(v):
    v = v.strip()
    if not v:
        return None
    if v[0] in "\"'" and v[-1] == v[0] and len(v) >= 2:
        return v[1:-1]
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        return [_scalar(x) for x in _split_flow(inner)] if inner else []
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if v in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def _split_flow(s):
    out, cur, q = [], [], None
    for ch in s:
        if q:
            cur.append(ch)
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur.append(ch)
        elif ch == ",":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        out.append("".join(cur))
    return out


def _strip_comment(line):
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def parse_yaml(text):
    """매니페스트에 쓰는 부분 YAML(블록 맵·리스트·흐름 리스트·스칼라)만 읽는다. 문서마다 (값, 머리 주석, 시작 줄)."""
    docs, cur, head, start, body_seen = [], [], [], 1, False
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"^---\s*$", line):
            docs.append((cur, head, start))
            cur, head, start, body_seen = [], [], no + 1, False
            continue
        if not body_seen and line.strip().startswith("#"):
            head.append(line.strip().lstrip("#").strip())
            continue
        s = _strip_comment(line)
        if s.strip():
            body_seen = True
            cur.append((len(s) - len(s.lstrip(" ")), s.strip(), no))
    docs.append((cur, head, start))
    out = []
    for lines, head, start in docs:
        if not lines:
            continue
        val, _ = _block(lines, 0, lines[0][0])
        out.append((val, head, start))
    return out


def _block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        res = []
        while i < len(lines) and lines[i][0] == indent and (lines[i][1].startswith("- ") or lines[i][1] == "-"):
            rest = lines[i][1][1:].strip()
            if not rest:
                v, i = _block(lines, i + 1, lines[i + 1][0]) if i + 1 < len(lines) and lines[i + 1][0] > indent else (None, i + 1)
                res.append(v)
                continue
            if re.match(r"^[\w.\-/\"']+\s*:(\s|$)", rest) and not rest.startswith(("\"", "'")) or re.match(r"^[\w.\-/]+\s*:(\s|$)", rest):
                sub_indent = indent + 2
                sub = [(sub_indent, rest, lines[i][2])]
                j = i + 1
                while j < len(lines) and lines[j][0] > indent:
                    sub.append(lines[j])
                    j += 1
                v, _ = _block(sub, 0, sub_indent)
                res.append(v)
                i = j
            else:
                res.append(_scalar(rest))
                i += 1
        return res, i
    res = {}
    while i < len(lines) and lines[i][0] == indent:
        m = re.match(r"^([^:]+?)\s*:(?:\s+(.*))?$", lines[i][1])
        if not m:
            i += 1
            continue
        key, val = m.group(1).strip().strip("\"'"), (m.group(2) or "").strip()
        if val in ("|", ">", "|-", ">-"):
            j, buf = i + 1, []
            while j < len(lines) and lines[j][0] > indent:
                buf.append(lines[j][1])
                j += 1
            res[key] = "\n".join(buf)
            i = j
        elif val:
            res[key] = _scalar(val)
            i += 1
        elif i + 1 < len(lines) and (lines[i + 1][0] > indent or (lines[i + 1][0] == indent and lines[i + 1][1].startswith("- "))):
            v, i = _block(lines, i + 1, lines[i + 1][0])
            res[key] = v
        else:
            res[key] = None
            i += 1
    return res, i


def _get(d, *path):
    for p in path:
        if isinstance(p, int):
            if not isinstance(d, list) or len(d) <= p:
                return None
        elif not isinstance(d, dict):
            return None
        d = d[p]
    return d


def manifests(root, modules):
    """CronJob 매니페스트. 환경은 deploy/{모듈}/ 바로 아래 디렉터리 이름이다(가정하지 않는다)."""
    root = Path(root)
    out = []
    for mod in sorted(modules):
        base = root / "deploy" / mod
        if not base.is_dir():
            continue
        files = sorted(list(base.glob("*.yaml")) + list(base.glob("*.yml")) + list(base.glob("*/*.yaml")) + list(base.glob("*/*.yml")))
        for p in files:
            rel = p.relative_to(root).as_posix()
            env = p.parent.name if p.parent != base else None
            try:
                docs = parse_yaml(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, IndexError, KeyError):
                continue
            for d, head, start in docs:
                if not isinstance(d, dict) or d.get("kind") != "CronJob":
                    continue
                spec = d.get("spec") or {}
                jspec = _get(spec, "jobTemplate", "spec") or {}
                cont = _get(jspec, "template", "spec", "containers", 0) or {}
                tokens = [str(x) for x in (cont.get("args") or []) + (cont.get("command") or [])] if isinstance(cont.get("args") or [], list) else []
                job, via = None, None
                for tok in tokens:
                    m = re.match(r"^--job\.name=(.+)$", tok)
                    if m:
                        job, via = m.group(1), "args"
                if job is None:
                    for e in cont.get("env") or []:
                        if isinstance(e, dict) and e.get("name") == "JOB_NAME" and e.get("value") is not None:
                            job, via = str(e["value"]), "env JOB_NAME"
                out.append({"file": rel, "line": start, "env": env, "module": mod, "name": _get(d, "metadata", "name"),
                            "job": job, "via": via, "comment": " ".join(head).strip() or None,
                            "schedule": spec.get("schedule"), "timeZone": spec.get("timeZone"),
                            "concurrencyPolicy": spec.get("concurrencyPolicy"),
                            "startingDeadlineSeconds": spec.get("startingDeadlineSeconds"), "suspend": spec.get("suspend"),
                            "backoffLimit": jspec.get("backoffLimit"), "ttlSecondsAfterFinished": jspec.get("ttlSecondsAfterFinished"),
                            "evidence": ev(rel, start)})
    return out


# ── 크론 식 번역 ─────────────────────────────────────────────────
def _hm(h, m):
    return "%02d:%02d" % (int(h), int(m))


def cron_text(expr):
    """정해진 규칙에 있는 5칸 크론 식만 문장으로 바꾼다. 규칙에 없으면 None — 원문만 보인다 (스펙 0073 §2)."""
    if not isinstance(expr, str):
        return None
    f = expr.split()
    if len(f) != 5:
        return None
    mi, hr, dom, mon, dow = f
    num = lambda x: re.fullmatch(r"\d{1,2}", x) is not None
    if mon != "*":
        return None
    if dom == "*" and dow == "*":
        m = re.fullmatch(r"\*/(\d+)", mi)
        if m and hr == "*":
            return "%s분마다" % m.group(1)
        if num(mi) and hr == "*":
            return "매시 정각" if int(mi) == 0 else "매시 %d분" % int(mi)
        m = re.fullmatch(r"\*/(\d+)", hr)
        if num(mi) and m:
            return "%s시간마다 %s" % (m.group(1), "정각" if int(mi) == 0 else "%d분" % int(mi))
        if num(mi) and num(hr):
            return "매일 %s" % _hm(hr, mi)
        if num(mi) and re.fullmatch(r"\d{1,2}(,\d{1,2})+", hr):
            return "매일 %s" % ", ".join(_hm(x, mi) for x in hr.split(","))
        return None
    if not (num(mi) and num(hr)):
        return None
    if dom == "*" and dow != "*":
        if dow == "1-5":
            return "평일(월~금) %s" % _hm(hr, mi)
        days = dow.upper().split(",")
        if all(d in WEEKDAY for d in days):
            return "매주 %s요일 %s" % ("·".join(WEEKDAY[d] for d in days), _hm(hr, mi))
        return None
    if dow == "*" and re.fullmatch(r"\d{1,2}(,\d{1,2})*", dom):
        return "매월 %s일 %s" % (",".join(dom.split(",")), _hm(hr, mi))
    return None


# ── 묶기·점검 ───────────────────────────────────────────────────
SCHEDULE_KEYS = ("schedule", "timeZone", "concurrencyPolicy")


def analyze(root, backend, guides):
    """md["batch"]. Job 이 하나도 없으면 present=False 로 둔다 — 배치가 없는 프로젝트다."""
    js = jobs(root, backend) if backend else []
    if not js:
        return {"present": False, "jobs": [], "manifests": [], "envs": [], "runner": None, "issues": [], "guidesFile": GUIDES}
    modules = sorted({j["module"] for j in js})
    mans = manifests(root, modules)
    envs = sorted({m["env"] for m in mans if m["env"]})
    names = {j["name"] for j in js}
    issues = []
    guides = guides or {}
    for j in js:
        g = guides.get(j["name"]) or {}
        j["title"] = (g.get("name") or "").strip() or None
        j["description"] = (g.get("description") or "").strip() or None
        j["titleStatus"] = (INFERRED if g.get("status") == GUESS else CONFIRMED) if j["title"] else UNKNOWN
        mine = [m for m in mans if m["job"] == j["name"]]
        j["schedules"] = {(m["env"] or "-"): {k: m.get(k) for k in SCHEDULE_KEYS + ("startingDeadlineSeconds", "backoffLimit", "ttlSecondsAfterFinished", "suspend")}
                          for m in mine}
        j["manifests"] = [{"env": m["env"], "file": m["file"], "name": m["name"], "via": m["via"], "comment": m["comment"]} for m in mine]
        j["diffKeys"] = sorted({k for k in SCHEDULE_KEYS if len({repr(s.get(k)) for s in j["schedules"].values()}) > 1})
        params = []
        for s in j["steps"]:
            for u in s["units"]:
                for p in u["params"]:
                    if p["key"] not in [x["key"] for x in params]:
                        params.append({"key": p["key"], "readBy": u["name"], "evidence": p["evidence"]})
        j["params"] = params
        j["deps"] = []
        for s in j["steps"]:
            for u in s["units"]:
                for d in u["deps"]:
                    have = next((x for x in j["deps"] if (x["kind"], x["type"]) == (d["kind"], d["type"])), None)
                    if have is None:
                        j["deps"].append(dict(d, calls=list(d["calls"])) if "calls" in d else dict(d))
                    elif "calls" in d:
                        have.setdefault("calls", []).extend(c for c in d["calls"] if c not in have["calls"])
        if not mine:
            issues.append({"verdict": "WARN", "kind": "noManifest", "job": j["name"], "text": "매니페스트가 어느 환경에도 없다"})
        elif envs:
            have = {m["env"] for m in mine}
            lack = [e for e in envs if e not in have]
            if lack:
                issues.append({"verdict": "WARN", "kind": "envGap", "job": j["name"], "text": "매니페스트가 없는 환경: %s" % ", ".join(lack)})
        if j["diffKeys"]:
            issues.append({"verdict": "WARN", "kind": "envDiff", "job": j["name"], "text": "환경마다 다른 값: %s" % ", ".join(j["diffKeys"])})
        if not j["title"]:
            issues.append({"verdict": "WARN", "kind": "noGuide", "job": j["name"], "text": "%s 에 이름이 없다 (이름 미확정)" % GUIDES})
        elif j["titleStatus"] == INFERRED:
            issues.append({"verdict": "WARN", "kind": "guessGuide", "job": j["name"],
                           "text": "이름 '%s' 는 추정이다 — %s 에서 status 를 지워 확정한다" % (j["title"], GUIDES)})
    for m in mans:
        if not m["job"]:
            issues.append({"verdict": "FAIL", "kind": "noJobArg", "job": m["name"], "text": "%s 가 Job 을 지정하지 않는다 (실행하면 종료 코드 2)" % m["file"]})
        elif m["job"] not in names:
            issues.append({"verdict": "FAIL", "kind": "unknownJob", "job": m["job"], "text": "%s 가 가리키는 Job 이 없다 (실행하면 종료 코드 2)" % m["file"]})
        if not m["timeZone"]:
            issues.append({"verdict": "WARN", "kind": "noTimeZone", "job": m["job"] or m["name"], "text": "%s 에 timeZone 이 없다 (클러스터 기본 시간대)" % m["file"]})
    for k in sorted(guides):
        if k not in names:
            issues.append({"verdict": "WARN", "kind": "staleGuide", "job": k, "text": "%s 에 있는데 Job 이 없는 키" % GUIDES})
    return {"present": True, "modules": modules, "jobs": js, "manifests": mans, "envs": envs,
            "runner": runner(root, backend, modules), "issues": issues, "guidesFile": GUIDES}


def proposals(b):
    """이름이 없는 Job — 사람이 채워 job-guides.json 에 옮긴다. 문장은 비워 두고 참고로 매니페스트 머리 주석만 단다."""
    out = {}
    for j in b.get("jobs") or []:
        if j.get("title"):
            continue
        out[j["name"]] = {"name": "", "description": "",
                          "참고_매니페스트_주석": sorted({m["comment"] for m in j["manifests"] if m.get("comment")})}
    return out


def signature(j):
    """문서↔코드 대조에 쓰는 Job 한 건의 요약 — 근거 줄은 뺀다."""
    steps = ",".join("%s:%s" % (s["name"], s["type"]) for s in j["steps"])
    sch = ";".join("%s=%s|%s" % (e, s.get("schedule"), s.get("timeZone")) for e, s in sorted(j["schedules"].items()))
    return "%s / %s" % (steps, sch)
