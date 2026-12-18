"""git diff 수집 — 작업 범위(pathspec)로 좁히고 줄 예산으로 자른다.

diff 는 보조 정보다 — git 이 없거나 저장소가 아니어도 컨텍스트 조립 전체가
죽으면 안 된다. 실패는 예외가 아니라 (None, 사유) 로 알린다.
"""

from core import log, proc

_log = log.get("context.git")


def collect(root, pathspecs=None, max_lines=400):
    """(diff_text | None, note | None).

    HEAD 기준 diff (스테이징 + 작업 트리). 첫 커밋 전이라 HEAD 가 없으면
    인덱스 대비 diff 로 폴백한다. 추적되지 않은 새 파일은 diff 에 안 나온다.
    """
    if proc.which("git") is None:
        return None, "git 미설치"
    # quotepath=false — 한글 경로가 diff 헤더에서 octal 로 깨지지 않게 (pipeline 과 동일)
    base = ["git", "-C", str(root), "-c", "core.quotepath=false"]
    r = proc.run(base + ["rev-parse", "--is-inside-work-tree"])
    if not r.ok:
        return None, "git 저장소가 아니다"
    spec = ["--", *pathspecs] if pathspecs else []
    r = proc.run(base + ["diff", "HEAD"] + spec)
    if not r.ok:
        r = proc.run(base + ["diff"] + spec)
        if not r.ok:
            return None, f"git diff 실패: {r.tail(1)}"
    text = r.stdout.strip()
    if not text:
        return None, "변경 없음"
    lines = text.splitlines()
    if max_lines and len(lines) > max_lines:
        _log.debug("diff %d줄 → %d줄로 잘림", len(lines), max_lines)
        return "\n".join(lines[:max_lines]), f"{len(lines)}줄 중 앞 {max_lines}줄만 포함"
    return text, None
