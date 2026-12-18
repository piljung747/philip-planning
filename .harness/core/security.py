"""보안 정적 판정 — 변경된 파일만 본다 (`claude_docs/conventions/security.md`).

두 축만 본다. 둘 다 **컴파일도 테스트도 기동도 전부 통과하는데 뚫리는** 부류고,
이 저장소의 어떤 게이트도 보지 않던 자리다 (smoke 는 인증 경계를 실기동으로 보고,
convention-audit 은 사람이 읽는다).

  1. MyBatis 매퍼 XML 의 ``${}`` — 파라미터가 아니라 **SQL 문자열이 된다** (인젝션).
     ``#{}`` 는 PreparedStatement 바인딩이라 안전하고, 생성기가 만드는 XML 은 전부
     ``#{}`` 다 — 즉 이 판정은 이미 실천되던 규칙을 고정하는 것이다.
  2. yml/properties 의 시크릿 하드코딩 — 한 번 커밋되면 이력에서 사라지지 않는다.
     파일에서 지우는 것은 대응이 아니고 **키 회전**만이 대응이다.

**둘 다 정당한 예외가 실재한다.** ``${}`` 는 컬럼명·정렬 방향에 문법상 불가피하고
(파라미터로 바인딩할 수 없다), local 프로파일에는 더미 시크릿을 두는 것이 정상
경로다. 예외를 판정기가 **추측하면** 오탐이 쌓이고, 오탐이 쌓이면 게이트 전체가
무시된다. 그래서 예외는 사람이 마커로 **선언**한다 — 같은 줄이나 바로 윗줄의
``SECURITY-OK: <사유>`` (``DOMAIN-STUB``·``SCHEMA-PLACEHOLDER`` 와 같은 규율).
**사유 없는 마커는 예외로 치지 않는다** — 빈 면제는 면제가 아니다.

한계 (아는 척하지 않는다):
- 변경분만 본다. 이미 들어 있는 결함은 그 파일을 건드릴 때 드러난다 — 레거시
  전수 검사를 게이트에 넣으면 첫날부터 빨간불이라 아무도 안 본다.
- ``${}`` 의 화이트리스트 대조가 Java 쪽에 실제로 있는지는 **판정하지 않는다.**
  기계가 볼 수 없는 것이라, 마커의 사유를 사람이 읽는 자리로 남긴다.
- 시크릿 판정은 yml/properties 의 키 이름만 본다. 자바 상수에 박은 키는 못 본다.
"""

import re

from core import log

_log = log.get("security")

# 마커는 **사유**를 요구한다. 주석 종료 기호(`-->`·`*/`)는 사유가 아니다 —
# 첫 판이 `<!-- SECURITY-OK: -->` 를 예외로 통과시켰다(회귀가 잡았다).
_MARKER_RE = re.compile(r"SECURITY-OK:\s*[^\s*/>#-]")

# 매퍼 XML 만 본다. 다른 XML(스프링 설정 등)의 ${} 는 프로퍼티 치환이라 정상이다.
_MAPPER_PARTS = ("resources/mapper/",)
_DOLLAR_RE = re.compile(r"\$\{")

_YML_SUFFIX = (".yml", ".yaml")
_PROP_SUFFIX = (".properties",)
# 키 **끝**이 민감어일 때만 잡는다. `access-token-ttl` 처럼 낱말이 섞여 들어간
# 설정을 잡으면 오탐이 규칙을 죽인다 (fe-check 의 localStorage 판정과 같은 저울).
_SECRET_KEY = r"(?:secret|password|passwd|token|api-?key|access-?key|private-?key|credential)"
_YML_RE = re.compile(r"^\s*[\w.\-]*" + _SECRET_KEY + r"\s*:\s*(?P<val>\S.*?)\s*$", re.I)
_PROP_RE = re.compile(r"^\s*[\w.\-]*" + _SECRET_KEY + r"\s*=\s*(?P<val>\S.*?)\s*$", re.I)
# 환경변수 참조는 하드코딩이 아니다 — 이 골격이 지시하는 정상 모양 그 자체다.
_ENV_REF_RE = re.compile(r"^[\"']?\$\{[^}]+\}[\"']?$")
# 값이 없는 선언(`secret:`)은 키만 있는 것이라 노출이 아니다.
_EMPTY_VAL = {"", '""', "''", "~", "null"}

# local 프로파일은 더미 시크릿의 자리다 (conventions/security.md 시크릿 표).
# 테스트 리소스도 같은 이유로 뺀다 — 고정 픽스처 값이 정상이다.
_LOCAL_HINTS = ("-local.", "local.yml", "local.yaml", "local.properties")
_TEST_PARTS = ("src/test/", "/test/resources/")


def _is_local_or_test(path):
    p = path.replace("\\", "/")
    if any(t in p for t in _TEST_PARTS):
        return True
    name = p.rsplit("/", 1)[-1]
    return any(h in name for h in _LOCAL_HINTS)


def _exempt(lines, idx):
    """같은 줄 또는 바로 윗줄의 사유 있는 마커."""
    if _MARKER_RE.search(lines[idx]):
        return True
    return idx > 0 and bool(_MARKER_RE.search(lines[idx - 1]))


def _read_lines(root, path):
    f = root / path
    try:
        if not f.is_file():
            return None  # 삭제된 파일 — 볼 것이 없다
        return f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        _log.warning("읽기 실패: %s (%s)", path, e)
        return None


def scan_paths(root, paths):
    """변경 경로 목록을 판정해 findings 를 돌려준다.

    각 finding: ``{"kind": "sql"|"secret", "path": ..., "line": int, "text": ...}``
    """
    findings = []
    for path in paths:
        p = path.replace("\\", "/")
        is_mapper = any(part in p for part in _MAPPER_PARTS) and p.endswith(".xml")
        is_yml = p.endswith(_YML_SUFFIX)
        is_prop = p.endswith(_PROP_SUFFIX)
        if not (is_mapper or is_yml or is_prop):
            continue
        lines = _read_lines(root, path)
        if lines is None:
            continue
        for i, line in enumerate(lines):
            stripped = line.strip()
            if is_mapper:
                if not _DOLLAR_RE.search(line) or _exempt(lines, i):
                    continue
                findings.append({"kind": "sql", "path": p, "line": i + 1,
                                 "text": stripped[:120]})
                continue
            # yml/properties — 주석은 값이 아니다
            if stripped.startswith("#") or _is_local_or_test(p):
                continue
            m = (_YML_RE if is_yml else _PROP_RE).match(line)
            if not m:
                continue
            val = m.group("val").split("#", 1)[0].strip()
            if val in _EMPTY_VAL or _ENV_REF_RE.match(val) or _exempt(lines, i):
                continue
            findings.append({"kind": "secret", "path": p, "line": i + 1,
                             "text": stripped.split(":", 1)[0][:80] if is_yml
                                     else stripped.split("=", 1)[0][:80]})
    return findings
