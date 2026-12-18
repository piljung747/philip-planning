"""subprocess 래퍼. 실패 코드·stdout·stderr 를 뭉개지 않는다.

- shell=False 고정 — 인용 사고와 플랫폼별 셸 차이를 원천 차단한다.
- 실행 파일은 shutil.which 로 먼저 찾는다 — Windows 에서 .bat/.cmd/.exe 확장자를
  해석해 주고, 없으면 "명령 실패"가 아니라 "환경 문제"(exit 2)로 구분된다.
- 출력은 utf-8 + errors="replace" — 인코딩 깨진 한 줄이 전체 실행을 죽이면 안 된다.
"""

import shutil
import subprocess
import time
from dataclasses import dataclass, field

from core import log
from core.errors import EnvError, HarnessError

_log = log.get("proc")


@dataclass
class ProcResult:
    cmd: list
    returncode: int
    stdout: str
    stderr: str
    duration: float = field(default=0.0)

    @property
    def ok(self):
        return self.returncode == 0

    def tail(self, n=5):
        """오류 보고용 — stderr(없으면 stdout) 마지막 n 줄."""
        text = (self.stderr or self.stdout or "").strip()
        return "\n".join(text.splitlines()[-n:])


def which(name):
    return shutil.which(name)


def run(cmd, *, cwd=None, timeout=None, check=False, env=None, input=None):
    """cmd 는 리스트만 받는다 (문자열 셸 라인 금지).

    check=True 면 비-0 종료를 HarnessError 로 올린다 (stderr 꼬리 포함).
    check=False 면 반환값의 returncode 를 호출자가 직접 판정한다.
    input 은 stdin 으로 전달한다 — 긴 컨텍스트는 인자로 넘기면
    Windows 명령줄 길이 제한(~32KB)에 걸리므로 반드시 stdin 을 쓴다.
    """
    if isinstance(cmd, str):
        raise ValueError("cmd 는 리스트여야 한다 — 셸 문자열은 받지 않는다")
    exe = shutil.which(cmd[0])
    if exe is None:
        raise EnvError(f"실행 파일이 없다: {cmd[0]}", hint="PATH 를 확인하거나 도구를 설치한다")
    t0 = time.monotonic()
    try:
        cp = subprocess.run(
            [exe, *cmd[1:]],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            input=input,
        )
    except subprocess.TimeoutExpired as e:
        raise EnvError(f"시간 초과({timeout}s): {' '.join(cmd)}") from e
    except OSError as e:
        raise EnvError(f"실행 실패: {' '.join(cmd)} — {e}") from e
    result = ProcResult(
        cmd=[exe, *cmd[1:]],
        returncode=cp.returncode,
        stdout=cp.stdout or "",
        stderr=cp.stderr or "",
        duration=time.monotonic() - t0,
    )
    _log.debug("run %s → exit %d (%.2fs)", " ".join(cmd), result.returncode, result.duration)
    if check and not result.ok:
        raise HarnessError(
            f"명령 실패(exit {result.returncode}): {' '.join(cmd)}\n{result.tail()}"
        )
    return result
