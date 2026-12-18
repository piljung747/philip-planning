"""통합 테스트 컨텍스트 분열 판정 (스펙 0152 · ADR h0118 · `playbooks/write-tests.md`).

스프링은 컨텍스트 설정이 같은 테스트 클래스끼리만 컨텍스트를 같이 쓴다. 클래스가
대역·프로퍼티·프로파일을 직접 선언하면 컨텍스트가 클래스 수만큼 뜨고, 캐시 축출이
JVM 공유 내장 Redis 를 내려 순서 의존 실패까지 낸다(mnalist-server 239개 → 38개).
설정은 서비스의 공통 베이스 하나가 소유하고, 테스트 파일은 상속만 한다.

예외는 판정기가 추측하지 않고 파일의 ``CONTEXT-OK: <사유>`` 로 선언한다
(``SECURITY-OK`` 와 같은 규율이고, 사유 없는 마커는 예외가 아니다).

변경분만 본다. 기존 설치본이 갱신 직후 한꺼번에 실패하지 않고, 고치는 파일부터
규칙으로 옮겨 간다. ``scan_tree`` 는 템플릿 회귀(생성 직후 위반 0건)용이다.
"""

import re
from pathlib import Path

CONTEXT_ANNOTATIONS = frozenset({
    "SpringBootTest", "AutoConfigureMockMvc", "ActiveProfiles", "TestPropertySource",
    "MockBean", "SpyBean", "MockitoBean", "MockitoSpyBean", "DirtiesContext",
    "ContextConfiguration",
})
# 슬라이스는 애초에 전체 컨텍스트를 띄우지 않아 공통 베이스로 묶을 대상이 아니다.
SLICE_ANNOTATIONS = frozenset({
    "WebMvcTest", "MybatisTest", "DataJpaTest", "JsonTest", "RestClientTest",
})

_TEST_SRC = "src/test/java/"

# 주석 종료 기호(`*/`)는 사유가 아니다(security 와 같은 문자 집합). 파일 전체에서 찾으므로
# 사유는 같은 줄이어야 한다. `\s` 로 두면 다음 줄의 코드가 사유로 읽힌다.
_MARKER_RE = re.compile(r"CONTEXT-OK:[ \t]*[^\s*/>#-]")

_TEXT_BLOCK_RE = re.compile(r'"""[\s\S]*?"""')
_LITERAL_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\[^\n]{1,6}?|[^\'\\\n])\'')
_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/|//[^\n]*")
_ANNOTATION_RE = re.compile(r"@\s*((?:[A-Za-z_$][\w$]*\s*\.\s*)*[A-Za-z_$][\w$]*)")


def _without_literals(text):
    # 문자열을 주석보다 먼저 지운다. 거꾸로 하면 "http://…" 의 // 뒤를 주석으로 지워
    # 같은 줄의 어노테이션을 놓친다 (mnalist 에서 실제로 파일 하나를 놓쳤다).
    text = _TEXT_BLOCK_RE.sub('""', text)
    return _LITERAL_RE.sub('""', text)


def _annotations(code):
    return {re.sub(r"\s", "", m).rsplit(".", 1)[-1] for m in _ANNOTATION_RE.findall(code)}


def _judge(text):
    code = _without_literals(text)
    # 마커는 리뷰가 읽는 선언이라 주석 안의 것만 인정한다. 문자열 속 "CONTEXT-OK: x" 는 선언이 아니다
    if _MARKER_RE.search("\n".join(_COMMENT_RE.findall(code))):
        return []
    names = _annotations(_COMMENT_RE.sub(" ", code))
    if names & SLICE_ANNOTATIONS:
        return []
    return sorted(names & CONTEXT_ANNOTATIONS)


def _is_test_source(rel):
    return _TEST_SRC in rel and rel.endswith(".java")


def _finding(root, rel):
    f = root / rel
    if not f.is_file():
        return None
    found = _judge(f.read_text(encoding="utf-8", errors="replace"))
    return {"path": rel, "annotations": found} if found else None


def scan_paths(root, paths):
    """변경 경로(루트 기준 상대) 중 테스트 소스를 판정한다. 읽기 실패는 OSError 로 올린다."""
    root = Path(root)
    findings = []
    for path in paths:
        rel = path.replace("\\", "/")
        if not _is_test_source(rel):
            continue
        f = _finding(root, rel)
        if f:
            findings.append(f)
    return findings


def scan_tree(root):
    """``root`` 아래 테스트 소스 전체를 판정한다 (생성기 템플릿 회귀용)."""
    root = Path(root)
    rels = sorted(p.relative_to(root).as_posix()
                  for p in root.glob("**/src/test/java/**/*.java"))
    return [f for f in (_finding(root, rel) for rel in rels) if f]
