"""빌드 로그 추출 — 전체를 넘기지 않고 오류 주변만 잘라낸다.

Gradle 빌드 로그는 수천 줄이지만 AI 판단에 필요한 것은 Error/Exception/FAILED
주변뿐이다. 매치 줄 앞뒤 창을 잡고, 겹치는 창은 병합하고, 전체 상한을 넘으면
앞부분만 남긴다 — 무엇을 잘랐는지는 note 로 알린다.
"""

import re

from core import log

_log = log.get("context.buildlog")

_ERR_RE = re.compile(
    r"(?i)\b(error|exception|failed|fatal)\b|BUILD FAILED|Caused by|^e:\s", re.M)

SKIP_MARK = "··· (중략) ···"


def extract(text, before=3, after=7, max_lines=200):
    """(추출 텍스트 | None, note | None). 오류 패턴이 없으면 (None, 사유)."""
    if not text or not text.strip():
        return None, "빌드 로그가 비어 있다"
    lines = text.splitlines()
    hits = [i for i, line in enumerate(lines) if _ERR_RE.search(line)]
    if not hits:
        return None, "오류 패턴(Error/Exception/FAILED) 없음"

    # 매치 앞뒤 창을 잡고 겹치면 병합한다
    windows = []
    for i in hits:
        start, end = max(0, i - before), min(len(lines), i + after + 1)
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    out = []
    for idx, (start, end) in enumerate(windows):
        if idx > 0:
            out.append(SKIP_MARK)
        out.extend(lines[start:end])

    note = f"오류 구간 {len(windows)}곳 / 전체 {len(lines)}줄 중 {len(out)}줄"
    if max_lines and len(out) > max_lines:
        out = out[:max_lines]
        note += f" → 상한 {max_lines}줄로 잘림"
    _log.debug("빌드 로그 추출: %s", note)
    return "\n".join(out), note
