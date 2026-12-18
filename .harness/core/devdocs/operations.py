"""운영 매뉴얼 — 운영 산출물 4종의 입구와 DB 변경 적용 절차 (스펙 0080 · ADR 0081 추기 28).

운영 매뉴얼은 13번째 명세서가 아니다. 형상관리 및 배포·환경설정·로그 및 모니터링·외부시스템 연동 명세서를
상황별로 골라 보는 문서 지도이고, 새로 만드는 내용은 DB 변경 적용 한 장뿐이다. 그 한 장도 저장소 문서를
옮긴다: 규칙은 하네스가 설치한 `claude_docs/playbooks/manage-db-schema.md` 의 B·C 절, 목록은 `docs/ddl/*.sql`
머리 주석이다. 환경별 적용 여부는 DB 를 읽지 않으므로 싣지 않는다.
"""

import re
from pathlib import Path

from core.devdocs import schema_history

PLAYBOOK = "claude_docs/playbooks/manage-db-schema.md"
DDL_DIR = "docs/ddl"
# 플레이북에서 옮기는 절 — 제목 앞머리로 찾는다 (설치본마다 괄호 안 문구가 조금씩 다를 수 있다)
PLAYBOOK_SECTIONS = (("rules", "### B."), ("destructive", "### C."))

# 문서 지도 — (산출물 키, 이럴 때, 문서 이름, 바로 가기 [(절 앵커, 이름)], 무엇을 보나).
# 절 앵커는 각 렌더러의 toc id 다. 렌더러가 앵커를 바꾸면 test_dev_docs_operations 가 깨진다
MAP = (
    ("release", "배포한다", "형상관리 및 배포 명세서",
     (("branches", "1. 브랜치·환경 매핑"), ("targets", "4. 배포 대상"), ("approval", "5. 승인·롤백")),
     "배포 브랜치와 승인자, 롤백 범위, 첫 배포 전 사람 작업을 본다."),
    ("config", "설정을 바꾸거나 기동이 실패한다", "환경설정 명세서",
     (("local", "1. 로컬 실행 준비"), ("order", "3. 적용 순서"), ("settings", "4. 서비스 × 환경 설정"), ("env", "5. 환경 변수")),
     "어느 파일의 값이 이기는지, 환경마다 무엇이 다르고 어떤 환경 변수·Vault 이름이 있어야 하는지 본다."),
    ("monitoring", "장애가 났다", "로그 및 모니터링 명세서",
     (("incident", "7. 에러 시 필수 항목"), ("dashboards", "6. 대시보드"), ("collection", "5. 수집 경로·LGTM")),
     "점검 순서와 대시보드, 로그 쿼리를 본다. 로그에 찍힌 코드는 비즈니스 에러 코드 정의서에서 찾는다."),
    ("external", "외부 벤더 연동이 이상하다", "외부시스템 연동 명세서",
     (("x-vendors", "벤더"), ("x-webhooks", "수신 웹훅")),
     "환경별 스텁·실연동 모드와 설정 키, 웹훅 경로를 본다."),
)
# 운영 매뉴얼 아래로 접는 산출물 — 문서 지도의 줄과 같다. 배치 작업 명세서는 최상위 메뉴에 둔다 (요청자 2026-11-19)
GROUP = tuple(k for k, *_ in MAP)
PAGE = {"release": "release/index.html", "config": "config/index.html", "monitoring": "monitoring/index.html",
        "external": "external/index.html"}

# 링크 모음 — 사람이 주소를 적는 파일이다. build 는 이 파일이 없을 때만 첫 판을 한 번 쓰고, 있으면 읽기만 한다.
# 페이지(operations/links.html)는 매 build 마다 이 파일에서 다시 그린다
LINKS_FILE = "operations/links.json"
LINKS_PAGE = "links.html"
LINKS_TEMPLATE = {
    "note": "운영에 필요한 주소 모음이다. dev-docs build 는 이 파일이 없을 때만 한 번 만들고, 그 뒤로는 고치지 않는다. "
            "url 을 채우고 줄·묶음을 더하거나 뺀 뒤 build --only=operations 로 페이지를 다시 그린다. "
            "url 이 빈 줄은 '미기재' 로 보인다. 비밀번호·토큰·키는 적지 않는다",
    "groups": [
        {"title": "소스·CI/CD", "links": [
            {"name": "백엔드 저장소", "url": "", "note": ""},
            {"name": "프론트 저장소", "url": "", "note": ""},
            {"name": "CI/CD 실행 기록", "url": "", "note": ""},
            {"name": "릴리스·태그", "url": "", "note": ""}]},
        {"title": "서비스 주소", "links": [
            {"name": "dev 사용자 화면", "url": "", "note": ""},
            {"name": "dev 관리자 화면", "url": "", "note": ""},
            {"name": "stage 사용자 화면", "url": "", "note": ""},
            {"name": "stage 관리자 화면", "url": "", "note": ""},
            {"name": "prod 사용자 화면", "url": "", "note": ""},
            {"name": "prod 관리자 화면", "url": "", "note": ""}]},
        {"title": "인프라·운영 도구", "links": [
            {"name": "클러스터 콘솔", "url": "", "note": ""},
            {"name": "컨테이너 레지스트리", "url": "", "note": ""},
            {"name": "비밀 저장소(Vault 등)", "url": "", "note": ""}]},
        {"title": "모니터링", "links": [
            {"name": "대시보드(Grafana 등)", "url": "", "note": ""},
            {"name": "알림 채널", "url": "", "note": ""}]},
        {"title": "협업·문서", "links": [
            {"name": "이슈 트래커", "url": "", "note": ""},
            {"name": "기획·정책 문서", "url": "", "note": ""},
            {"name": "문서 모음(SharePoint 등)", "url": "", "note": ""},
            {"name": "디자인", "url": "", "note": ""}]},
    ],
}


def read_links(path):
    """링크 모음 파일을 읽어 묶음 목록으로 고른다. 모양이 틀린 줄은 건너뛰고 (묶음, 읽기 오류) 를 돌려준다."""
    import json
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return [], "파일이 없다"
    except ValueError as e:
        return [], "JSON 을 읽지 못했다: %s" % e
    groups = []
    for g in (raw.get("groups") if isinstance(raw, dict) else None) or []:
        if not isinstance(g, dict):
            continue
        links = [{"name": str(x.get("name") or "").strip(), "url": str(x.get("url") or "").strip(),
                  "note": str(x.get("note") or "").strip()}
                 for x in g.get("links") or [] if isinstance(x, dict) and (x.get("name") or x.get("url"))]
        groups.append({"title": str(g.get("title") or "").strip() or "기타", "links": links})
    return groups, None


_DB_RE = re.compile(r"\b([a-z][a-z0-9-]*-service) DB\b")
_ROLE_SUFFIX = re.compile(r"[-_](undo|rollback|revert|down|check|verify)$", re.I)


def analyze(be, md):
    """md 는 운영 산출물 4종을 분석한 뒤의 메타데이터다 — 없는 산출물의 줄은 문서 지도에서 뺀다."""
    be = Path(be)
    rows = []
    for key, when, title, anchors, what in MAP:
        if not (md.get(key) or {}).get("present"):
            continue
        rows.append({"kind": key, "when": when, "title": title, "page": PAGE[key], "what": what,
                     "anchors": [list(a) for a in anchors]})
    # 프로젝트 문서 — portal-guides.json 의 place=operations 항목을 엔진 줄 뒤에 목록 순서대로 (스펙 0121). 문장은 짓지 않는다
    for d in ((md.get("portal") or {}).get("docs") or []):
        if d["place"] == "operations":
            rows.append({"kind": "extra:" + d["id"], "when": d["when"], "title": d["title"], "page": d["href"], "what": d["what"],
                         "anchors": [list(a) for a in d["sections"]], "extra": True})
    return {"present": True, "map": rows, "ddl": ddl_catalog(be), "playbook": playbook(be)}


def ddl_catalog(be):
    """`docs/ddl/*.sql` 을 바탕 이름으로 묶는다 — 적용 파일 하나에 확인(-check)·되돌림(-undo) 파일이 붙는다.

    역할 판정은 스키마 이력과 같은 `schema_history.ddl_role` 이다. 적용 파일 없는 묶음은 뺀다.
    Flyway(`db/migration`) 저장소는 머리 주석 관례가 달라 이번 범위가 아니다 (스펙 0080 미해결 2)."""
    root = Path(be) / DDL_DIR
    if not root.is_dir():
        return {"dir": DDL_DIR, "present": False, "rows": []}
    groups = {}
    for f in sorted(root.glob("*.sql")):
        role = schema_history.ddl_role(f)
        base = _ROLE_SUFFIX.sub("", f.stem) if role != "apply" else f.stem
        groups.setdefault(base, {})[role] = f
    rows = []
    for base, g in sorted(groups.items()):
        main = g.get("apply")
        if main is None:
            continue
        svc, desc, order = _head(main)
        rel = lambda p: p.relative_to(be).as_posix() if p else None
        rows.append({"name": base, "date": _date(base), "service": svc, "desc": desc, "order": order,
                     "apply": rel(main), "check": rel(g.get("check")), "undo": rel(g.get("undo"))})
    return {"dir": DDL_DIR, "present": True, "rows": rows}


def _date(base):
    m = re.match(r"(\d{4})(\d{2})(\d{2})", base)
    return "%s-%s-%s" % m.groups() if m else ""


def _head(path):
    """머리 12줄의 `--` 주석에서 대상 DB·내용·적용 순서를 읽는다. 없으면 첫 주석 줄이 내용이다."""
    try:
        head = path.read_text(encoding="utf-8", errors="replace").splitlines()[:12]
    except OSError:
        return "", "", ""
    svc, desc, order = "", "", ""
    comments = [ln.lstrip("- ").strip() for ln in head if ln.startswith("--")]
    for t in comments:
        m = _DB_RE.search(t)
        if m and not svc:
            svc = m.group(1)
            desc = re.sub(r"^.*?\b[a-z][a-z0-9-]*-service DB\b\s*[·.:]?\s*", "", t)
        if re.match(r"^적용\s*순서\s*:", t) and not order:
            order = t.split(":", 1)[1].strip()
    if not desc:
        desc = next((t for t in comments if t and not re.match(r"^적용\s*순서\s*:", t)), "")
    return svc, desc, order


def playbook(be):
    """플레이북 B·C 절의 원문 줄. 대상 저장소에 플레이북이 없으면 None — 판정은 NOT_VERIFIED 다."""
    p = Path(be) / PLAYBOOK
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    secs = []
    for sid, prefix in PLAYBOOK_SECTIONS:
        for i, ln in enumerate(lines):
            if ln.startswith(prefix):
                j = i + 1
                while j < len(lines):
                    m = re.match(r"^(#{1,6})\s", lines[j])
                    if m and len(m.group(1)) <= 3:
                        break
                    j += 1
                secs.append({"id": sid, "title": ln.lstrip("#").strip(), "line": i + 1, "lines": lines[i + 1:j]})
                break
    return {"file": PLAYBOOK, "sections": secs}


def signature(op):
    """판정기가 db-changes.html 의 manifest 와 비교하는 값 — DDL 묶음마다 대상 DB·적용 순서·확인·되돌림 유무."""
    return {r["name"]: "%s|%s|check=%s|undo=%s" % (r["service"], r["order"], bool(r["check"]), bool(r["undo"]))
            for r in ((op or {}).get("ddl") or {}).get("rows") or []}


def counts(op):
    rows = ((op or {}).get("ddl") or {}).get("rows") or []
    return {"ddl": len(rows), "noUndo": sum(1 for r in rows if not r["undo"]),
            "withCheck": sum(1 for r in rows if r["check"]),
            "map": sum(1 for r in (op or {}).get("map") or [] if not r.get("extra"))}   # 연결 명세서 수 — 프로젝트 문서 줄은 세지 않는다
