"""AI 컨텍스트 계층 — "AI 에게 무엇을 얼마나 읽힐 것인가"를 담당한다.

구성:
  builder.py    ContextBuilder — 작업 프로파일(rules/context-map.yaml)에 따라
                최소 파일을 예산 안에서 골라 러너 중립 번들을 만든다
  selectors.py  Gradle 모듈 식별·계층 분류·도메인 매칭·제외/바이너리 판정
  gitdiff.py    작업 범위로 좁힌 git diff 수집 (실패는 사유로, 예외 아님)

프롬프트·규칙 본문은 코드에 담지 않는다 — SSOT 는 claude_docs/ 이고,
엔진 소유 조각은 .harness/prompts/ · .harness/rules/ 의 마크다운으로 둔다.
"""

from dataclasses import dataclass


@dataclass
class DocInfo:
    path: str  # 프로젝트 루트 기준 상대 경로 (POSIX 표기)
    chars: int
    lines: int


def inventory(ws):
    """claude_docs 아래 마크다운 문서의 목록과 크기. AI 로드 비용의 원장이다."""
    docs = []
    base = ws.docs_dir
    if not base.is_dir():
        return docs
    for p in sorted(base.rglob("*.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        docs.append(DocInfo(
            path=p.relative_to(ws.root).as_posix(),
            chars=len(text),
            lines=text.count("\n") + 1,
        ))
    return docs
