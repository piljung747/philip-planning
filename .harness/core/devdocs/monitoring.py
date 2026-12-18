"""로그 및 모니터링 명세서 분석 (스펙 0074).

로그 한 줄의 모양·MDC 키·로그 종류별 줄 모양은 공통 lib jar 의 상수가 정한다 — jar 클래스 파일의 상수 풀을 읽는다.
환경별 레벨·추적 설정은 application*.yml 에서 읽는다. 수집기·저장소·Grafana 는 저장소 밖이라
사람이 적는 monitoring/monitoring-guides.json 과, Viewer 권한으로 내보낸 monitoring/dashboards/*.json 에서만 받는다.
뜻·설명 문장은 짓지 않는다 — 가이드에 없으면 비워 둔다."""

import json
import re
import struct
import zipfile
from pathlib import Path

from core.devdocs import fe_sentry
from core.devdocs import guides as guides_mod
from core.devdocs.model import CONFIRMED, SECRET, UNKNOWN, ev

GUIDES = Path("monitoring") / "monitoring-guides.json"
DASH_DIR = Path("monitoring") / "dashboards"
ENVS = ("기본", "local", "dev", "stage", "prod")
# 환경별 표에 싣는 키 — 이 접두로 시작하는 키만 (스펙 0074 §2)
SETTING_PREFIXES = ("logging.", "management.tracing.", "management.otlp.", "management.endpoints.web.exposure.include",
                    "datau.logging.", "datau.observability.", "datau.trace.", "jdbc.datasource-proxy.enabled")
DEP_STATUSES = ("502", "503")
# 연결 종류별 흐름도 선 색 — 표의 표기는 render_monitoring.SIGNAL_LABEL. errors 는 프론트 오류 이벤트(Sentry, 스펙 0120)
SIGNAL_STROKE = {"logs": "stroke:#2f7d4a", "traces": "stroke:#3b5fc0", "metrics": "stroke:#b26b00", "events": "stroke:#8a4fbf",
                 "errors": "stroke:#c0392b"}
_KEYLIKE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$")
_MARKER = re.compile(r"static\s+final\s+String\s+(\w+_LOG_MARKER)\s*=\s*\"([^\"]+)\"")


# ── jar 상수 ────────────────────────────────────────────────────
# 정적 초기화(<clinit>)를 훑을 때 건너뛸 피연산자 바이트 수. 표에 없는 명령은 0, 가변 길이(tableswitch·lookupswitch·wide)는 멈춘다
_OPERANDS = {**{op: 1 for op in (0x10, 0x12, 0x15, 0x16, 0x17, 0x18, 0x19, 0x36, 0x37, 0x38, 0x39, 0x3a, 0xa9, 0xbc)},
             **{op: 2 for op in (0x11, 0x13, 0x14, 0x84, 0xbb, 0xbd, 0xc0, 0xc1, 0xc6, 0xc7, *range(0x99, 0xa9), *range(0xb2, 0xb9))},
             0xc5: 3, 0xb9: 4, 0xba: 4, 0xc8: 4, 0xc9: 4}
_STOP = (0xaa, 0xab, 0xc4)


def class_constants(data):
    """클래스 파일 하나 → {"name", "super", "interfaces", "strings"(상수 풀 순서), "fields": {이름: (서술자, 정적 여부, 상수 값)},
    "statics": [(필드 이름, [new 뒤에 쌓은 문자열·정수 리터럴])]}. statics 는 <clinit> 에서 자기 타입 정적 필드에 넣는 값이다
    (enum 상수·SimpleErrorCode 상수의 생성자 인자). 형식이 틀리면 None."""
    try:
        if data[:4] != b"\xca\xfe\xba\xbe":
            return None
        n = struct.unpack(">H", data[8:10])[0]
        pos, utf8, strings_idx, classes, ints, refs = 10, {}, [], {}, {}, {}
        i = 1
        while i < n:
            tag = data[pos]
            pos += 1
            if tag == 1:
                ln = struct.unpack(">H", data[pos:pos + 2])[0]
                utf8[i] = data[pos + 2:pos + 2 + ln].decode("utf-8", "replace")
                pos += 2 + ln
            elif tag == 3:
                ints[i] = struct.unpack(">i", data[pos:pos + 4])[0]
                pos += 4
            elif tag == 4:
                pos += 4
            elif tag in (5, 6):
                pos += 8
                i += 1
            elif tag == 7:
                classes[i] = struct.unpack(">H", data[pos:pos + 2])[0]
                pos += 2
            elif tag == 8:
                strings_idx.append((i, struct.unpack(">H", data[pos:pos + 2])[0]))
                pos += 2
            elif tag in (16, 19, 20):
                pos += 2
            elif tag == 15:
                pos += 3
            elif tag in (9, 12):
                refs[i] = struct.unpack(">HH", data[pos:pos + 4])
                pos += 4
            elif tag in (10, 11, 17, 18):
                pos += 4
            else:
                return None
            i += 1
        str_of = {ci: utf8.get(ui) for ci, ui in strings_idx}
        this, sup = struct.unpack(">HH", data[pos + 2:pos + 6])
        pos += 6
        ic = struct.unpack(">H", data[pos:pos + 2])[0]
        interfaces = [utf8.get(classes.get(struct.unpack(">H", data[pos + 2 + 2 * k:pos + 4 + 2 * k])[0]), "") for k in range(ic)]
        pos += 2 + 2 * ic
        fc = struct.unpack(">H", data[pos:pos + 2])[0]
        pos += 2
        fields = {}
        for _ in range(fc):
            acc, ni, di, ac = struct.unpack(">HHHH", data[pos:pos + 8])
            pos += 8
            const = None
            for _ in range(ac):
                an, al = struct.unpack(">HI", data[pos:pos + 6])
                if utf8.get(an) == "ConstantValue" and al == 2:
                    const = str_of.get(struct.unpack(">H", data[pos + 6:pos + 8])[0])
                pos += 6 + al
            fields[utf8.get(ni)] = (utf8.get(di), bool(acc & 0x0008), const)
        name = utf8.get(classes.get(this), "")
        statics = []
        mc = struct.unpack(">H", data[pos:pos + 2])[0]
        pos += 2
        for _ in range(mc):
            _, ni, _, ac = struct.unpack(">HHHH", data[pos:pos + 8])
            pos += 8
            for _ in range(ac):
                an, al = struct.unpack(">HI", data[pos:pos + 6])
                if utf8.get(ni) == "<clinit>" and utf8.get(an) == "Code":
                    cl = struct.unpack(">I", data[pos + 10:pos + 14])[0]
                    statics = _clinit_statics(data[pos + 14:pos + 14 + cl], "L%s;" % name, str_of, ints, refs, utf8)
                pos += 6 + al
        return {"name": name, "super": utf8.get(classes.get(sup), ""), "interfaces": interfaces,
                "strings": [str_of[ci] for ci, _ in strings_idx if str_of.get(ci) is not None], "fields": fields, "statics": statics}
    except (IndexError, struct.error):
        return None


def _clinit_statics(code, own, str_of, ints, refs, utf8):
    """<clinit> 바이트코드에서 `new 자기타입 … putstatic 자기타입필드` 사이에 쌓은 문자열·정수 리터럴을 모은다.
    값을 계산하지 않는다 — 리터럴이 아닌 인자(다른 메서드 호출 결과 등)는 목록에 없다."""
    out, frame, pc = [], [], 0
    while pc < len(code):
        op = code[pc]
        if op in _STOP:
            break
        if op == 0xbb:
            frame = []
        elif 0x02 <= op <= 0x08:
            frame.append(op - 0x03)
        elif op == 0x10:
            frame.append(struct.unpack(">b", code[pc + 1:pc + 2])[0])
        elif op == 0x11:
            frame.append(struct.unpack(">h", code[pc + 1:pc + 3])[0])
        elif op in (0x12, 0x13):
            ci = code[pc + 1] if op == 0x12 else struct.unpack(">H", code[pc + 1:pc + 3])[0]
            if ci in str_of:
                frame.append(str_of[ci])
            elif ci in ints:
                frame.append(ints[ci])
        elif op == 0xb3:
            ref = refs.get(struct.unpack(">H", code[pc + 1:pc + 3])[0])
            nat = refs.get(ref[1]) if ref else None
            if nat and utf8.get(nat[1]) == own:
                out.append((utf8.get(nat[0]), frame))
            frame = []
        pc += 1 + _OPERANDS.get(op, 0)
    return out


def _lib_jars(be):
    return sorted(p for p in Path(be).glob("libs/*.jar") if "java-common" in p.name)


def library_error_codes(be):
    """공통 lib jar 의 ErrorCode 구현 클래스가 정적 초기화에서 만드는 상수 → {이름: 코드 값·메시지·HTTP 상태}.
    생성자 리터럴 인자에서 문자열 첫째가 코드, 둘째가 메시지, 100~599 정수가 HTTP 상태다. enum 은 이름·순번 인자를 뺀다 (이슈 #371)."""
    out = {}
    for jar in _lib_jars(be):
        rel = jar.relative_to(be).as_posix()
        try:
            zf = zipfile.ZipFile(jar)
        except (OSError, zipfile.BadZipFile):
            continue
        with zf:
            for info in zf.infolist():
                if not info.filename.endswith(".class") or "$" in info.filename:
                    continue
                c = class_constants(zf.read(info))
                if not c or not c["statics"] or not any(i.split("/")[-1] == "ErrorCode" for i in c["interfaces"]):
                    continue
                cname = c["name"].split("/")[-1]
                where = "%s!%s" % (rel, c["name"].replace("/", "."))
                for name, args in c["statics"]:
                    vals = list(args)
                    if c["super"] == "java/lang/Enum":
                        vals = [v for k, v in enumerate(vals) if k > 1 or not ((k == 0 and v == name) or (k == 1 and isinstance(v, int)))]
                    strs = [v for v in vals if isinstance(v, str)]
                    http = next((v for v in vals if isinstance(v, int) and 100 <= v <= 599), None)
                    out.setdefault(name, {"name": name, "code": strs[0] if strs else None, "message": strs[1] if len(strs) > 1 else None,
                                          "httpStatus": http, "class": cname, "status": CONFIRMED if strs else UNKNOWN,
                                          "evidence": ev(where, None, name)})
    return out


def _snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def library(be):
    """공통 lib jar 에서 레벨 칸 패턴·MDC 키·enum 값·줄 모양·로거 이름·라이브러리 기본값을 읽는다."""
    out = {"jars": [], "levelPattern": None, "patternEvidence": None, "mdcKeys": {}, "enums": {}, "lines": [], "loggers": {},
           "defaults": []}
    for jar in _lib_jars(be):
        rel = jar.relative_to(be).as_posix()
        out["jars"].append(jar.name)
        try:
            zf = zipfile.ZipFile(jar)
        except (OSError, zipfile.BadZipFile):
            continue
        with zf:
            for info in zf.infolist():
                if not info.filename.endswith(".class") or "$" in info.filename:
                    continue
                c = class_constants(zf.read(info))
                if not c:
                    continue
                cname = c["name"].split("/")[-1]
                where = "%s!%s" % (rel, c["name"].replace("/", "."))
                for s in c["strings"]:
                    if "%X{" in s and "%5p" in s and out["levelPattern"] is None:
                        out["levelPattern"], out["patternEvidence"] = s, ev(where, None, cname)
                if cname.endswith("MdcKeys"):
                    for f, (desc, static, const) in c["fields"].items():
                        if static and desc == "Ljava/lang/String;" and const:
                            out["mdcKeys"][const] = {"constant": "%s.%s" % (cname, f), "evidence": ev(where, None, cname)}
                own = "L%s;" % c["name"]
                consts = [f for f, (desc, static, _) in c["fields"].items() if static and desc == own]
                if consts and all(f.isupper() for f in consts):
                    vals = [f.lower() for f in consts if f.lower() in c["strings"]]
                    if vals:
                        out["enums"][_snake(cname)] = {"class": cname, "values": vals, "evidence": ev(where, None, cname)}
                for f, (desc, static, const) in c["fields"].items():
                    if f == "LOGGER_NAME" and const:
                        out["loggers"][cname] = const
                for s in c["strings"]:
                    if "{}" in s and (re.search(r"\w+=\{\}", s) or re.match(r"^[A-Z][A-Za-z ]+: .*\{\}", s)):
                        out["lines"].append({"class": cname, "format": s, "evidence": ev(where, None, cname)})
                if "EnvironmentPostProcessor" in cname:
                    ss = c["strings"]
                    for i, s in enumerate(ss):
                        if _KEYLIKE.match(s) and not s.startswith("datau"):
                            nxt = ss[i + 1] if i + 1 < len(ss) else None
                            val = nxt if nxt is not None and not _KEYLIKE.match(nxt) and nxt != c["name"] else None
                            out["defaults"].append({"key": s, "value": val, "evidence": ev(where, None, cname)})
    # 같은 형식 문자열이 여러 클래스에 있으면 한 번만 — 처음 나온 클래스 기준
    seen, lines = set(), []
    for ln in out["lines"]:
        if ln["format"] not in seen:
            seen.add(ln["format"])
            lines.append(ln)
    out["lines"] = sorted(lines, key=lambda x: (x["class"], x["format"]))
    out["defaults"] = [d for d in out["defaults"] if d["key"] != "datauObservabilityDefaults"]
    return out


def pattern_fields(pattern):
    """레벨 칸 패턴 → 대괄호 안의 칸 목록. [{"index", "raw", "kind"(mdc·property·literal), "key"}]."""
    if not pattern:
        return []
    m = re.search(r"\[(.*)\]", pattern)
    if not m:
        return []
    out = []
    for i, raw in enumerate(_split_fields(m.group(1)), 1):
        mx = re.fullmatch(r"%X\{([^:}]+)(?::-[^}]*)?\}", raw.strip())
        mp = re.fullmatch(r"\$\{([^:}]+)(?::[^}]*)?\}", raw.strip())
        if mx:
            out.append({"index": i, "raw": raw, "kind": "mdc", "key": mx.group(1)})
        elif mp:
            out.append({"index": i, "raw": raw, "kind": "property", "key": mp.group(1)})
        else:
            out.append({"index": i, "raw": raw, "kind": "literal", "key": raw})
    return out


def _split_fields(s):
    """쉼표로 칸을 나눈다 — {} 안의 쉼표는 나누지 않는다."""
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


# ── yml ─────────────────────────────────────────────────────────
def flatten_yaml(text, file_profile=None):
    """application*.yml 을 문서별 평탄 키로. 리스트는 쉼표로 이은 값 하나로 싣는다. [(프로파일 또는 None, {키: (값, 줄)})]."""
    docs, cur, stack, last = [], {}, [], None
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"^---\s*$", line):
            docs.append(cur)
            cur, stack, last = {}, [], None
            continue
        s = line.split(" #", 1)[0].rstrip() if not line.lstrip().startswith("#") else ""
        if not s.strip():
            continue
        ind = len(s) - len(s.lstrip())
        if s.lstrip().startswith("- "):
            if last and last[1] < ind:
                item = s.lstrip()[2:].strip().strip("\"'")
                old = cur.get(last[0])
                cur[last[0]] = ((old[0] + ", " if old and old[0] else "") + item, old[1] if old else no)
            continue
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
            if val.startswith("[") and val.endswith("]"):
                val = ", ".join(x.strip().strip("\"'") for x in val[1:-1].split(",") if x.strip())
            cur[path] = (val, no)
            last = None
        else:
            stack.append((ind, key))
            last = (path, ind)
    docs.append(cur)
    out = []
    for d in docs:
        if not d:
            continue
        prof = (d.get("spring.config.activate.on-profile") or d.get("spring.profiles") or (None,))[0] or file_profile
        out.append((prof, d))
    return out


def show_value(v):
    """표시 값 — ${자리} 는 자리 이름만, 비밀 모양은 가린다."""
    ph = re.fullmatch(r"\$\{([^:}]+)(?::([^}]*))?\}", v or "")
    if ph:
        return {"placeholder": ph.group(1), "default": ph.group(2)}
    if SECRET.search(v or ""):
        return {"masked": True}
    return {"value": v}


def _wanted(k):
    return any(k == p or k.startswith(p) for p in SETTING_PREFIXES) and not k.startswith("logging.pattern.") or k == "logging.pattern.level"


def settings(be):
    """공통 yml 의 환경 × 키 표와 앱별 재정의 목록."""
    be = Path(be)
    common, apps, pattern_override = {}, [], None
    for p in sorted(be.glob("common/src/main/resources/application-common*.yml")):
        fm = re.match(r"application-common(?:-(\w+))?\.yml$", p.name)
        env = (fm.group(1) if fm else None) or "기본"
        rel = p.relative_to(be).as_posix()
        for prof, d in flatten_yaml(p.read_text(encoding="utf-8"), None if env == "기본" else env):
            for k, (v, no) in d.items():
                if _wanted(k):
                    common.setdefault(k, {})[prof or env] = dict(show_value(v), evidence=ev(rel, no))
                    if k == "logging.pattern.level":
                        pattern_override = (v, ev(rel, no))
    for p in sorted(be.glob("apps/*/src/main/resources/application*.yml")):
        app = p.parts[-5]
        fm = re.match(r"application(?:-(\w+))?\.yml$", p.name)
        rel = p.relative_to(be).as_posix()
        for prof, d in flatten_yaml(p.read_text(encoding="utf-8"), fm.group(1) if fm else None):
            for k, (v, no) in d.items():
                if _wanted(k):
                    apps.append(dict(show_value(v), app=app, env=prof or "기본", key=k, evidence=ev(rel, no)))
                    if k == "logging.pattern.level":
                        pattern_override = (v, ev(rel, no))
    envs = [e for e in ENVS if any(e in row for row in common.values())]
    envs += sorted({e for row in common.values() for e in row} - set(envs))
    rows = [{"key": k, "values": common[k]} for k in sorted(common)]
    return {"envs": envs, "rows": rows, "apps": sorted(apps, key=lambda a: (a["app"], a["key"], a["env"])), "patternOverride": pattern_override}


# ── 규약 문서의 레벨 표 ──────────────────────────────────────────
def level_tables(be):
    """conventions/logging.md 에서 머리 칸에 '레벨' 이 있는 표를 옮긴다. [{"title", "header", "rows", "evidence"}]."""
    p = Path(be) / "claude_docs" / "conventions" / "logging.md"
    if not p.is_file():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    out, title, i = [], "", 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#"):
            title = ln.lstrip("#").strip()
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            header = [c.strip() for c in ln.strip().strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            if "레벨" in header:
                out.append({"title": title, "header": header, "rows": rows, "evidence": ev("claude_docs/conventions/logging.md", i + 1)})
            i = j
            continue
        i += 1
    return out


# ── 로그 표식 ───────────────────────────────────────────────────
def markers(be):
    be = Path(be)
    out = []
    for p in sorted(list(be.glob("apps/*/src/main/java/**/*.java")) + list(be.glob("common/src/main/java/**/*.java"))):
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for m in _MARKER.finditer(text):
            rel = p.relative_to(be).as_posix()
            svc = p.parts[len(be.parts) + 1] if p.parts[len(be.parts)] == "apps" else "common"
            out.append({"name": m.group(1), "value": m.group(2), "service": svc, "class": p.stem,
                        "evidence": ev(rel, text[:m.start()].count("\n") + 1, "%s.%s" % (p.stem, m.group(1)))})
    return out


# ── 대시보드 ────────────────────────────────────────────────────
def _dash_of(obj):
    return obj.get("dashboard") if isinstance(obj, dict) and isinstance(obj.get("dashboard"), dict) else obj


def _ds_type(ds):
    if isinstance(ds, dict):
        return ds.get("type") or ds.get("uid")
    return ds


def _panel(pn, row):
    targets = [t for t in pn.get("targets") or [] if isinstance(t, dict)]
    exprs = [e for e in ((t.get("expr") or t.get("query") or "") for t in targets) if isinstance(e, str) and e]
    ds = _ds_type(pn.get("datasource")) or (_ds_type(targets[0].get("datasource")) if targets else None)
    return {"id": pn.get("id"), "title": pn.get("title") or "", "type": pn.get("type"), "datasource": ds, "row": row, "queries": exprs}


def load_dashboards(root):
    """monitoring/dashboards/*.json — API 응답 모양({"dashboard": …})과 UI 내보내기 모양 둘 다 받는다."""
    out = []
    for p in sorted((Path(root) / DASH_DIR).glob("*.json")):
        try:
            d = _dash_of(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not d.get("uid"):
            continue
        panels, row = [], None
        # 펼친 행은 뒤따르는 패널이 그 행에 속하고, 접힌 행은 패널을 안에 품는다
        for pn in d.get("panels") or []:
            if pn.get("type") == "row":
                row = pn.get("title")
                panels += [_panel(x, row) for x in pn.get("panels") or []]
                continue
            panels.append(_panel(pn, row))
        variables = []
        for v in (d.get("templating") or {}).get("list") or []:
            q = v.get("query")
            q = q.get("query") if isinstance(q, dict) else q
            variables.append({"name": v.get("name"), "type": v.get("type"), "query": q if isinstance(q, str) else None})
        out.append({"uid": d["uid"], "title": d.get("title") or d["uid"], "tags": sorted(d.get("tags") or []),
                    "variables": variables, "panels": panels, "file": (DASH_DIR / p.name).as_posix()})
    return out


def dep_code_sets(dashboards):
    """대시보드 쿼리에서 `BizException: code=(a|b|…)` 정규식의 코드 집합을 모은다. {uid: set}."""
    out = {}
    for d in dashboards:
        codes = set()
        for pn in d["panels"]:
            for q in pn["queries"]:
                for m in re.finditer(r"code=\(([0-9|]+)\)", q):
                    codes |= set(m.group(1).split("|"))
        if codes:
            out[d["uid"]] = codes
    return out


# ── 묶기 ───────────────────────────────────────────────────────
def _edge_key(e):
    f, t = e.get("from"), e.get("to")
    return "%s>%s" % (f, t) if isinstance(f, str) and f and isinstance(t, str) and t else None


def _collection(coll, fe):
    """가이드 collection 의 nodes·edges 를 공통 로더로 검사하고 프론트 Sentry 자동 노드·연결과 합친다 (ADR h0109).
    반환: (합친 collection, 모양 오류). 같은 id 의 노드·같은 from·to 의 연결은 가이드 칸이 이긴다."""
    coll = dict(coll or {})
    gn, en = guides_mod.items(coll.get("nodes"), "collection.nodes")
    ge, ee = guides_mod.items(coll.get("edges"), "collection.edges", key=_edge_key)
    an, ae = fe_sentry.collection(fe)
    nodes = guides_mod.merge(an, gn, fields=("label", "group", "kind", "where", "role", "notes"))
    edges = guides_mod.merge(ae, ge, key=_edge_key, fields=("label", "signal", "notes"))
    if nodes or "nodes" in coll:
        coll["nodes"] = nodes
    if edges or "edges" in coll:
        coll["edges"] = edges
    return coll, en + ee


def analyze(be, md, guides, dashboards, fe=None):
    """md 는 지금까지 만든 메타데이터(errors·services 를 쓴다). guides 는 monitoring-guides.json 내용.
    fe 는 fe_sentry.analyze 결과다 (없으면 프론트 저장소 미지정으로 본다 — 스펙 0120)."""
    guides = guides or {}
    fe = fe or {"given": False, "apps": []}
    lib = library(be)
    st = settings(be)
    pattern, pev, psrc = lib["levelPattern"], lib["patternEvidence"], "library"
    if st["patternOverride"]:
        pattern, pev = st["patternOverride"]
        psrc = "yml"
    fields = pattern_fields(pattern)
    gm = guides.get("mdc") or {}
    keys = {}
    for k, v in lib["mdcKeys"].items():
        keys[k] = {"key": k, "constant": v["constant"], "inPattern": False, "evidence": v["evidence"]}
    for f in fields:
        if f["kind"] == "mdc":
            keys.setdefault(f["key"], {"key": f["key"], "constant": None, "evidence": pev})["inPattern"] = True
    for k, row in keys.items():
        e = lib["enums"].get(k)
        row["values"] = e["values"] if e else []
        row["valuesFrom"] = e["class"] if e else None
        g = gm.get(k) or {}
        row["meaning"] = g.get("meaning") if isinstance(g, dict) else g
        row["setBy"] = g.get("setBy") if isinstance(g, dict) else None
    mdc = sorted(keys.values(), key=lambda r: (not r["inPattern"], _field_index(fields, r["key"]), r["key"]))
    codes = (md.get("errors") or {}).get("codes") or []
    dep = [{"name": c["name"], "code": c.get("code"), "httpStatus": c.get("httpStatus"), "message": c.get("message")}
           for c in codes if str(c.get("httpStatus")) in DEP_STATUSES]
    coll, shape = _collection(guides.get("collection"), fe)
    graf = guides.get("grafana") or {}
    base = (graf.get("baseUrl") or "").strip().rstrip("/") or None
    # 실제 주소를 저장소에 두지 않는 프로젝트는 주소가 적힌 저장소 밖 문서(접속 안내)를 가리킨다
    doc = graf.get("accessDoc") if isinstance(graf.get("accessDoc"), dict) and (graf.get("accessDoc") or {}).get("url") else None
    dmap = {d["uid"]: d for d in dashboards}
    gdash = guides.get("dashboards") or []
    dash_rows = []
    for g in gdash:
        d = dmap.get(g.get("uid"))
        dash_rows.append({"uid": g.get("uid"), "title": g.get("title") or (d and d["title"]) or g.get("uid"), "purpose": g.get("purpose"),
                          "keyPanels": g.get("keyPanels") or [], "url": "%s/d/%s" % (base, g["uid"]) if base and g.get("uid") else None,
                          "export": d})
    for d in dashboards:
        if d["uid"] not in {g.get("uid") for g in gdash}:
            dash_rows.append({"uid": d["uid"], "title": d["title"], "purpose": None, "keyPanels": [],
                              "url": "%s/d/%s" % (base, d["uid"]) if base else None, "export": d})
    incident = guides.get("incident") or []
    issues = []
    if not pattern:
        issues.append({"kind": "noPattern", "target": "레벨 칸 패턴", "detail": "libs/ 의 공통 lib jar 에서 패턴을 찾지 못했다"})
    pf = (coll.get("parser") or {}).get("levelFields")
    if pf and fields and len(pf) != len(fields):
        issues.append({"kind": "collectorFields", "target": "수집기 파싱 칸",
                       "detail": "수집기는 %d칸(%s)으로 읽고 앱은 %d칸(%s)을 쓴다" % (len(pf), ",".join(pf), len(fields), ",".join(f["key"] for f in fields))})
    for r in mdc:
        if not r["meaning"]:
            issues.append({"kind": "noMeaning", "target": r["key"], "detail": "monitoring-guides.json 의 mdc 에 뜻이 없다"})
    for k in sorted(set(gm) - set(keys)):
        issues.append({"kind": "staleMeaning", "target": k, "detail": "lib·패턴에 없는 MDC 키의 뜻이다"})
    if not base and not doc:
        issues.append({"kind": "noBaseUrl", "target": "grafana.baseUrl", "detail": "Grafana 주소가 비어 있어 대시보드 링크를 만들지 못했다"})
    depset = {str(c["code"]) for c in dep if c.get("code")}
    for uid, cs in sorted(dep_code_sets(dashboards).items()):
        if cs != depset:
            issues.append({"kind": "depCodeDrift", "target": uid,
                           "detail": "대시보드에만 있음 %s / 에러 코드 정의서에만 있음 %s" % (",".join(sorted(cs - depset)) or "-",
                                                                         ",".join(sorted(depset - cs)) or "-")})
    for st_ in incident:
        uid, pt = st_.get("dashboard"), st_.get("panel")
        if not uid or not dashboards:
            continue
        d = dmap.get(uid)
        if d is None or (pt and pt not in {p["title"] for p in d["panels"]}):
            issues.append({"kind": "brokenRef", "target": "%s / %s" % (uid, pt or "-"),
                           "detail": "장애 대응 단계 '%s' 가 가리키는 대시보드·패널이 내보낸 JSON 에 없다" % (st_.get("title") or "")})
    for x in fe_sentry.unresolved(fe):
        issues.append({"kind": "feUnresolved", "target": x, "detail": "프론트 Sentry 설정 값을 코드에서 읽지 못했다 (import 한 단계·한 줄 함수 밖)"})
    for x in shape:
        issues.append({"kind": "guideShape", "target": x["target"], "detail": "monitoring-guides.json 항목 모양이 틀려 싣지 않았다: %s" % x["detail"]})
    fe_on = any(a["present"] for a in fe.get("apps") or [])
    return {"present": bool(pattern or lib["mdcKeys"] or guides or fe_on), "frontend": fe,
            "library": {"jars": lib["jars"], "loggers": lib["loggers"], "lines": lib["lines"], "defaults": lib["defaults"]},
            "pattern": {"value": pattern, "source": psrc, "evidence": pev, "fields": fields},
            "mdc": mdc, "levelTables": level_tables(be), "settings": st, "markers": markers(be), "dependencyCodes": dep,
            "collection": coll, "grafana": {"baseUrl": base, "accessDoc": doc, "folder": graf.get("folder"), "viewerNote": graf.get("viewerNote")},
            "dashboards": dash_rows, "incident": incident, "services": md.get("services") or [], "issues": issues,
            "guideMeta": {k: guides.get(k) for k in ("status", "reviewedBy", "updatedAt") if k in guides}}


def _field_index(fields, key):
    for f in fields:
        if f["key"] == key:
            return f["index"]
    return 99


def signature(mon):
    """판정기·변경 이력이 대조할 항목별 서명 — 근거 줄은 뺀다."""
    items = {"pattern": mon["pattern"]["value"] or ""}
    for r in mon["mdc"]:
        items["mdc:" + r["key"]] = [r["inPattern"], r["values"], r["meaning"] or ""]
    for row in mon["settings"]["rows"]:
        items["setting:" + row["key"]] = {e: {k: v for k, v in x.items() if k != "evidence"} for e, x in row["values"].items()}
    for d in mon["dashboards"]:
        items["dashboard:" + (d["uid"] or "-")] = [p["title"] for p in (d["export"] or {}).get("panels", [])]
    for m in mon["markers"]:
        items["marker:" + m["name"]] = m["value"]
    fe = mon.get("frontend") or {}
    if fe.get("given"):
        items.update(fe_sentry.signature(fe))
    return items


def mermaid_collection(mon):
    """수집 경로 흐름도 (Mermaid flowchart). 앱 노드는 서비스 목록으로 채운다."""
    coll = mon["collection"]
    nodes, edges = coll.get("nodes") or [], coll.get("edges") or []
    if not nodes:
        return None
    lines = ["flowchart LR"]
    groups = {}
    for n in nodes:
        groups.setdefault(n.get("group") or "", []).append(n)
    svc = mon["services"]

    def nid(x):
        return re.sub(r"[^A-Za-z0-9_]", "_", x)

    def lab(n):
        t = n.get("label") or n["id"]
        if n["id"] == "apps" and svc:
            t += "<br/>" + "<br/>".join(svc)
        if n.get("where"):
            t += "<br/><small>%s</small>" % n["where"]
        return t.replace('"', "'")

    for g, ns in groups.items():
        if g:
            lines.append('  subgraph %s["%s"]' % (nid("g_" + g), g.replace('"', "'")))
        for n in ns:
            shape = ('[("%s")]' if n.get("kind") == "store" else '(["%s"])' if n.get("kind") == "ui" else '["%s"]') % lab(n)
            lines.append("    %s%s" % (nid(n["id"]), shape))
        if g:
            lines.append("  end")
    styles = SIGNAL_STROKE
    link_styles = []
    for i, e in enumerate(edges):
        label = (e.get("label") or e.get("signal") or "").replace('"', "'")
        lines.append('  %s -->|"%s"| %s' % (nid(e["from"]), label, nid(e["to"])) if label else "  %s --> %s" % (nid(e["from"]), nid(e["to"])))
        if e.get("signal") in styles:
            link_styles.append("  linkStyle %d %s,stroke-width:2px" % (i, styles[e["signal"]]))
    return "\n".join(lines + link_styles)


def mermaid_incident(mon):
    """장애 대응 단계 흐름도 — 가이드의 순서대로 가로로 잇는다. 대시보드·패널은 표가 맡고 그림에는 단계 이름만 싣는다."""
    steps = mon["incident"]
    if not steps:
        return None
    lines = ["flowchart LR"]
    for i, s in enumerate(steps):
        t = ("%s. %s" % (s.get("step") or i + 1, s.get("title") or "")).replace('"', "'")
        lines.append('  S%d["%s"]' % (i, t))
        if i:
            lines.append("  S%d --> S%d" % (i - 1, i))
    return "\n".join(lines)
