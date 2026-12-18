"""파일 교체 — 임시 파일을 대상 자리로 원자적으로 옮긴다.

Windows 는 대상 파일을 다른 프로세스(백신 실시간 검사·검색 색인·같은 파일을 읽는 스레드)가 잠깐 열고 있으면
`os.replace` 를 `PermissionError`(WinError 5)로 거부한다. 같은 프로세스가 혼자 3,000번 교체해도 44번 거부됐고,
읽는 스레드를 하나 붙이면 1,154번 거부됐다(2026-11-25 실측). 잠금은 수 밀리초 안에 풀리므로 짧게 다시 시도한다.
POSIX 에서는 열린 파일도 교체되므로 한 번에 끝난다.
"""

import os
import time

ATTEMPTS = 20
DELAY_S = 0.01


def replace(src, dst, attempts=ATTEMPTS, delay_s=DELAY_S):
    """`os.replace(src, dst)`. `PermissionError` 면 `attempts` 번까지 다시 시도하고, 그래도 안 되면 마지막 오류를 올린다."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay_s * (i + 1))


def target_root(args):
    """판정기가 들어갈 대상 루트. 위치 인자 `target` → 공통 옵션 `--project`/`-C` → 현재 폴더 순이다 (스펙 0153).

    공통 옵션은 모든 명령이 받는데, 위치 인자만 보던 판정기는 다른 폴더에서 `-C` 로 불리면 현재 폴더를 판정했다.
    """
    return getattr(args, "target", None) or getattr(args, "project", None) or "."
