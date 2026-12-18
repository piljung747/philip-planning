"""테스트 실행 캡처 — 안전 점검, Gradle init script, 실행, 캡처 집계 (스펙 0050).

흐름: `safety()` 가 테스트 프로파일의 DB·외부 주소를 읽어 실행해도 되는지 판정한다. `init_script()` 는
`core/devdocs/capture/` 의 기록기(Java)를 테스트 소스에 붙이고, 환경 변수로 바꿀 수 있는 외부 벤더 주소를
닫힌 로컬 포트로 돌린다. 실행은 사람이 `--run` 으로 고를 때만 한다. `aggregate()` 는 기록(JSONL)을 API 마다
성공 하나·오류 코드별 하나로 줄여 `api/test-examples.json` 에 둔다.

기록은 쓰는 순간 가려져 있다(기록기가 키 이름·값 모양으로 가린다). 이 모듈은 한 번 더 가린다.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from core.devdocs.model import digest, git_rev

CAPTURE_SRC = Path(__file__).resolve().parent / "capture"
BLACKHOLE = "http://127.0.0.1:9"
LOCAL_HOST = re.compile(r"^(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?(?:/|$)")
ENV_URL = re.compile(r"\$\{([A-Z][A-Z0-9_]*):(https?://[^}\s]+)\}")
LITERAL_URL = re.compile(r"""(?<![\w${:])(https?://[^\s"'}]+)""")
JDBC = re.compile(r"jdbc:[a-z0-9]+:[^\s\"']+")
OUTBOUND_KEY = re.compile(r"(url|uri|endpoint|host|address)$")
IGNORED_KEY = re.compile(r"origin|page|redirect|return|callback|link")
# 비밀 저장소·키 관리 — 테스트가 원래 쓰는 팀 개발 인프라라 막지 않고, 실행 전에 사람에게 보인다
INFRA = re.compile(r"(?i)vault|kms|secret")
MAX_ERRORS = 5
SECRET_KEY = re.compile(r"(?i)(password|passwd|pwd|token|secret|otp|authorization|cookie|apikey|api_key|credential|session"
                        r"|phone|mobile|email|bizNum|businessNum|residentNum|registrationNum|accountNum|cardNum|birth)")
JWT = re.compile(r"eyJ[\w-]{8,}\.[\w-]+\.[\w-]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"01[016789]-?\d{3,4}-?\d{4}")
MASK = "<REDACTED>"


def _config_files(be, services=None):
    """테스트가 읽는 설정 — 서비스 application.yml, local 프로파일 파일, 공통 모듈의 local 파일, 테스트 리소스."""
    be = Path(be)
    out = []
    for d in sorted(be.glob("apps/*")):
        if services and d.name not in services:
            continue
        for sub in ("src/main/resources", "src/test/resources"):
            for p in sorted((d / sub).glob("application*.y*ml")) + sorted((d / sub).glob("application*.properties")):
                if re.search(r"-(dev|stage|stg|prod|production)\.", p.name):
                    continue
                out.append(p)
    for p in sorted(be.glob("common/src/main/resources/application*local*.y*ml")):
        out.append(p)
    return out


def _local_block(text):
    """dev·stage·prod 프로파일 블록을 뺀 본문 — 테스트(local)에서 읽히지 않는 블록의 주소는 위험이 아니다."""
    keep = []
    for doc in re.split(r"(?m)^---\s*$", text):
        prof = re.search(r"on-profile:\s*['\"]?([^'\"\n]+)", doc)
        if prof and not re.search(r"\blocal\b|\btest\b", prof.group(1)):
            continue
        keep.append(doc)
    return "\n".join(keep)


def safety(be, services=None):
    """반환: {safe, datasources, blackholed{ENV: 원래 주소}, infra[], unsafe[], files[]}."""
    be = Path(be)
    res = {"datasources": [], "blackholed": {}, "infra": [], "unsafe": [], "files": []}
    for p in _config_files(be, services):
        rel = p.relative_to(be).as_posix()
        text = _local_block(p.read_text(encoding="utf-8", errors="replace"))
        text = "\n".join(l for l in text.split("\n") if not l.lstrip().startswith("#"))
        res["files"].append(rel)
        for m in JDBC.finditer(text):
            res["datasources"].append({"file": rel, "url": m.group(0)})
        for line in text.split("\n"):
            km = re.match(r"^\s*-?\s*([\w.-]+)\s*[:=]", line)
            key = (km.group(1) if km else "").lower()
            # 서버가 밖으로 부르는 주소만 본다. CORS origin·화면 링크 주소는 요청을 보내지 않는다
            if not OUTBOUND_KEY.search(key) or IGNORED_KEY.search(key):
                continue
            envd = set()
            for m in ENV_URL.finditer(line):
                envd.add(m.group(2))
                if not all(LOCAL_HOST.match(u.strip()) for u in m.group(2).split(",")):
                    res["blackholed"][m.group(1)] = m.group(2)
            for m in LITERAL_URL.finditer(line):
                url = m.group(1)
                if url in envd or any(url in e for e in envd) or all(LOCAL_HOST.match(u.strip()) for u in url.split(",")):
                    continue
                (res["infra"] if INFRA.search(url) else res["unsafe"]).append({"file": rel, "url": url})
    bad_db = [d for d in res["datasources"] if not re.match(r"jdbc:h2:|jdbc:hsqldb:|jdbc:derby:", d["url"])
              and not re.search(r"//(localhost|127\.0\.0\.1)[:/]", d["url"])]
    res["unsafeDatasources"] = bad_db
    res["safe"] = not res["unsafe"] and not bad_db
    return res


def load_config(out):
    """프로젝트별 캡처 설정 `api/test-capture.json` (커밋한다).

    systemProperties: 테스트 JVM 에 줄 값. `{random:32b64}` 는 실행마다 새 임의 키(32바이트 base64)로 바꾼다.
    offline: true 이면 위 값으로 비밀 저장소·키 관리 접속을 끊었다고 사람이 확인한 것이다. 그때는 --approve-env 가 필요 없다.
    """
    p = Path(out) / "api" / "test-capture.json"
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _props(cfg):
    import base64
    out = {}
    for k, v in (cfg.get("systemProperties") or {}).items():
        v = str(v)
        m = re.fullmatch(r"\{random:(\d+)b64\}", v)
        out[k] = base64.b64encode(os.urandom(int(m.group(1)))).decode() if m else v
    return out


def init_script(capture_file, projects, blackholed, props=None):
    """기록기를 테스트 소스에 붙이는 Gradle init script. 대상 저장소 파일은 고치지 않는다."""
    src = (CAPTURE_SRC / "java").as_posix()
    res = (CAPTURE_SRC / "resources").as_posix()
    envs = "\n".join("            environment '%s', '%s'" % (k, BLACKHOLE) for k in sorted(blackholed))
    envs += "".join("\n            systemProperty '%s', '%s'" % (k, str(v).replace("'", "\\'")) for k, v in sorted((props or {}).items()))
    names = ", ".join("'%s'" % p for p in projects)
    return """// harness dev-docs 테스트 캡처 (스펙 0050) — 실행마다 새로 만든다
allprojects {
    if (!([%(names)s].contains(path))) return
    plugins.withId('java') {
        sourceSets.test.java.srcDir '%(src)s'
        sourceSets.test.resources.srcDir '%(res)s'
        tasks.withType(Test).configureEach {
            systemProperty 'junit.jupiter.extensions.autodetection.enabled', 'true'
            systemProperty 'harness.capture.file', '%(file)s'
%(envs)s
            outputs.upToDateWhen { false }
        }
    }
}
""" % {"names": names, "src": src, "res": res, "file": Path(capture_file).as_posix(), "envs": envs}


def gradle_cmd(be):
    be = Path(be)
    if os.name == "nt" and (be / "gradlew.bat").is_file():
        return [str(be / "gradlew.bat")]
    if (be / "gradlew").is_file():
        return ["sh", str(be / "gradlew")] if os.name == "nt" else [str(be / "gradlew")]
    return [shutil.which("gradle") or "gradle"]


def uses_mockmvc(svc_dir):
    for p in Path(svc_dir).glob("src/*/java/**/*.java"):
        if "/src/main/" in p.as_posix():
            continue
        try:
            if "MockMvc" in p.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


def plan(be, services, tests, work, cfg=None):
    """실행 계획 — 무엇을 어디서 돌리는지와 안전 판정. 파일을 쓰지 않는다."""
    be = Path(be)
    cfg = cfg or {}
    # MockMvc 를 쓰는 모듈에만 붙인다 — WebFlux 게이트웨이·배치 모듈엔 서블릿 클래스가 없어 기록기가 컴파일되지 않는다
    svcs = [s for s in (services or sorted(d.name for d in be.glob("apps/*") if (d / "src/test").is_dir())) if uses_mockmvc(be / "apps" / s)]
    projects = [":apps:%s" % s for s in svcs]
    s = safety(be, svcs)
    if cfg.get("offline") and s["infra"]:
        # 비밀 저장소·키 관리 접속을 설정으로 끊었다 — 사람이 test-capture.json 에서 확인한 것이다
        s["disconnected"], s["infra"] = s["infra"], []
    cmd = gradle_cmd(be) + ["--init-script", str(Path(work) / "capture.init.gradle"), "--continue", "--max-workers=1"]
    for p in projects:
        cmd.append("%s:test" % p)
        for t in tests or []:
            cmd += ["--tests", t]
    return {"services": svcs, "projects": projects, "tests": tests or [], "safety": s, "command": cmd, "config": cfg,
            "captureFile": str(Path(work) / "capture.jsonl")}


def run(be, p, work, log, timeout=7200):
    """계획대로 테스트를 돌린다. 반환: (gradle 종료 코드, 캡처 행 수)."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    cap = Path(p["captureFile"])
    if cap.exists():
        cap.unlink()
    (work / "capture.init.gradle").write_text(init_script(cap, p["projects"], p["safety"]["blackholed"], _props(p.get("config") or {})),
                                            encoding="utf-8")
    log("테스트 실행: %s" % " ".join(p["command"]))
    r = subprocess.run(p["command"], cwd=str(be), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    (work / "gradle.log").write_text(_scrub_text((r.stdout or "") + "\n" + (r.stderr or "")), encoding="utf-8")
    rows = cap.read_text(encoding="utf-8").count("\n") if cap.is_file() else 0
    return r.returncode, rows


def _scrub_text(s):
    return PHONE.sub(MASK, EMAIL.sub(MASK, JWT.sub(MASK, s)))


def mask(v, key=""):
    """기록기 뒤의 두 번째 가림 — 구조와 타입을 지킨다."""
    if isinstance(v, dict):
        return {k: mask(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [mask(x, key) for x in v]
    if key and SECRET_KEY.search(key) and v is not None and not isinstance(v, bool):
        return 0 if isinstance(v, (int, float)) else MASK
    if isinstance(v, str):
        return _scrub_text(v)
    return v


def read_capture(path):
    rows = []
    if not Path(path).is_file():
        return rows
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def _api_of(row, by_handler):
    cands = by_handler.get((row.get("handlerClass"), row.get("handlerMethod"))) or []
    if len(cands) == 1:
        return cands[0]
    # 같은 이름의 컨트롤러가 여러 서비스에 있으면 경로 모양으로 가른다
    for a in cands:
        pat = "^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(a["path"])) + "$"
        if re.match(pat, row.get("uri") or ""):
            return a
    return None


def _code_of(body):
    return body.get("code") if isinstance(body, dict) else None


def source_digest(be, a, test_files):
    """예시의 낡음 판정 재료 — 컨트롤러·요청/응답 DTO·예시를 만든 테스트 파일의 내용."""
    be = Path(be)
    files = {a["evidence"]["file"]}
    for f in (a["params"].get("body") or {}).get("fields") or []:
        if (f.get("evidence") or {}).get("file"):
            files.add(f["evidence"]["file"])
    for f in a["response"].get("fields") or []:
        if (f.get("evidence") or {}).get("file"):
            files.add(f["evidence"]["file"])
    files |= set(test_files)
    parts = []
    for rel in sorted(files):
        p = be / rel
        parts.append([rel, p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None])
    return digest(parts)


def test_file_index(be):
    be = Path(be)
    idx = {}
    for p in sorted(be.glob("apps/*/src/*/java/**/*.java")):
        if "/src/main/" in p.as_posix():
            continue
        idx.setdefault(p.stem, p.relative_to(be).as_posix())
    return idx


def aggregate(rows, apis, be, run_meta):
    """캡처 행 → {API ID: {examples[], tests[]}}. 통과한 테스트의 응답만 예시로 쓴다."""
    by_handler = {}
    for a in apis:
        by_handler.setdefault((a["controller"], a["handler"]), []).append(a)
    tests = {(r["testClass"], r["testMethod"]): r for r in rows if r.get("kind") == "test"}
    files = test_file_index(be)
    out = {}
    for r in rows:
        if r.get("kind") != "http":
            continue
        a = _api_of(r, by_handler)
        if a is None:
            continue
        t = tests.get((r.get("testClass"), r.get("testMethod"))) or {}
        cls = (r.get("testClass") or "").split(".")[-1].split("$")[0]
        slot = out.setdefault(a["id"], {"examples": [], "tests": {}})
        tkey = "%s.%s" % (cls, r.get("testMethod"))
        slot["tests"].setdefault(tkey, {"class": cls, "method": r.get("testMethod"), "file": files.get(cls),
                                        "ok": t.get("ok"), "error": t.get("error")})
        if not t.get("ok"):
            continue
        status = r.get("status") or 0
        code = _code_of(r.get("responseBody"))
        kind = "success" if 200 <= status < 300 else "error"
        key = (kind, status, code if kind == "error" else None)
        if any((e["kind"], e["status"], e.get("code") if e["kind"] == "error" else None) == key for e in slot["examples"]):
            continue
        if kind == "error" and sum(1 for e in slot["examples"] if e["kind"] == "error") >= MAX_ERRORS:
            continue
        clients = {f["client"] for f in a.get("feign") or []} | {x["client"] for x in a.get("external") or []}
        mocked = sorted(set(t.get("mocks") or []) & clients)
        slot["examples"].append({
            "kind": kind, "status": status, "code": code,
            "request": {"method": r.get("method"), "uri": _scrub_text(r.get("uri") or ""), "query": mask(r.get("query")),
                        "params": mask(r.get("params")),
                        "headers": mask(r.get("headers") or {}), "body": mask(r.get("requestBody"))},
            "response": {"status": status, "contentType": r.get("responseType"), "body": mask(r.get("responseBody"))},
            "test": {"class": cls, "method": r.get("testMethod"), "file": files.get(cls)},
            "mocks": mocked, "allMocks": sorted(set(t.get("mocks") or [])),
            "verification": "MOCK_VERIFIED" if mocked else "RUNTIME_VERIFIED"})
    for aid, slot in out.items():
        slot["examples"].sort(key=lambda e: (e["kind"] != "success", e["status"], str(e.get("code"))))
        slot["tests"] = sorted(slot["tests"].values(), key=lambda t: (t["class"], t["method"] or ""))
    amap = {a["id"]: a for a in apis}
    for aid, slot in out.items():
        slot["sourceDigest"] = source_digest(be, amap[aid], [t["file"] for t in slot["tests"] if t["file"]])
    return {"run": run_meta, "apis": out}


def run_meta(be, p, rc, rows, at):
    rev = git_rev(be) or {}
    tests = [r for r in rows if r.get("kind") == "test"]
    return {"runId": "%s-%s" % (rev.get("commit") or "nogit", at.replace(":", "").replace("-", "")[:15]),
            "commit": rev.get("commit"), "dirty": rev.get("dirty"), "at": at, "services": p["services"],
            "tests": p["tests"], "exit": rc, "testsRun": len(tests), "testsPassed": sum(1 for t in tests if t.get("ok")),
            "httpRows": sum(1 for r in rows if r.get("kind") == "http"),
            "environment": "MockMvc · Spring 테스트 컨텍스트 · %s" % ", ".join(sorted({d["url"].split(";")[0] for d in p["safety"]["datasources"]})),
            "blackholed": sorted(p["safety"]["blackholed"]), "infra": sorted({x["url"] for x in p["safety"]["infra"]}),
            "disconnected": sorted({x["url"] for x in p["safety"].get("disconnected") or []}),
            "systemPropertyKeys": sorted((p.get("config") or {}).get("systemProperties") or {})}


def merge(old, new):
    """이번 실행이 다룬 API 는 새 결과로, 다루지 않은 API 는 앞 실행 결과를 그대로 둔다(실행 ID 가 남아 구분된다)."""
    apis = {}
    for aid, slot in ((old or {}).get("apis") or {}).items():
        apis[aid] = dict(slot, run=slot.get("run") or (old or {}).get("run"))
    for aid, slot in new["apis"].items():
        apis[aid] = dict(slot, run=new["run"])
    runs = [r for r in ((old or {}).get("runs") or []) if r.get("runId") != new["run"]["runId"]] + [new["run"]]
    return {"runs": runs[-20:], "apis": dict(sorted(apis.items()))}
