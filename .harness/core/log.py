"""로깅 설정. 로그는 stderr 전용 — stdout 은 명령의 출력 계약만 담는다.

이 분리가 토큰 제어의 바닥이다: 호출자(사람·LLM·파이프)는 stdout 만 읽으면 되고,
진행 로그는 stderr 로 빠져 파이프라인과 --json 출력을 오염시키지 않는다.
"""

import logging
import sys
from pathlib import Path

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}

_cli_override = False
_file_handler = None


def setup(*, verbose=False, quiet=False):
    """CLI 플래그 기준 1차 설정. main() 이 명령 실행 전에 부른다."""
    global _cli_override
    root = logging.getLogger("harness")
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    root.addHandler(handler)
    if verbose:
        root.setLevel(logging.DEBUG)
    elif quiet:
        root.setLevel(logging.WARNING)
    else:
        root.setLevel(logging.INFO)
    _cli_override = verbose or quiet


def apply_config(level, logfile, root_dir=None):
    """harness.yaml 의 logging 설정 반영. 레벨은 CLI 플래그(-v/-q)가 우선한다."""
    global _file_handler
    root = logging.getLogger("harness")
    if level and not _cli_override:
        key = str(level).lower()
        if key in _LEVELS:
            root.setLevel(_LEVELS[key])
    if logfile and _file_handler is None:
        path = Path(logfile)
        if not path.is_absolute():
            path = Path(root_dir or ".") / path
        _file_handler = logging.FileHandler(path, encoding="utf-8")
        _file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        root.addHandler(_file_handler)


def get(name):
    return logging.getLogger("harness." + name)
