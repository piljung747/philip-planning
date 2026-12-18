#!/usr/bin/env python3
"""Harness Engine CLI 진입점.

실행:  python .harness/main.py <command> [옵션]
종료:  0 통과 / 1 결함·실패·인자 오류 / 2 환경 오류·미실행  (core/errors.py — 셸 하네스와 동일 규약)

인자 오류(모르는 플래그·잘못된 값)는 2 가 아니라 1 이다 (이슈 #50) — argparse 기본(2)을
그대로 두면 '미실행'으로 읽혀, 잘못된 플래그로 판정이 한 번도 안 돈 채 게이트 요약이
아무 일 없던 것처럼 보인다. 서브커맨드 없는 실행(help)은 종전대로 2(미실행)다.

이 파일은 라우팅과 공통 오류 처리만 한다 — 로직은 commands/·core/ 에 있다.
"""

import argparse
import os
import sys
import time
from pathlib import Path

# 어디서 실행돼도(python .harness/main.py, 절대 경로 호출) 형제 패키지를 찾도록
# 자기 위치를 import 경로 맨 앞에 둔다
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import commands  # noqa: E402
from core import errors, gate_ledger, log  # noqa: E402


def _utf8_streams():
    r"""Windows 콘솔 기본 인코딩(cp949)에서 한글 출력이 깨지지 않게 utf-8 로 고정한다.

    줄끝도 LF 로 고정한다 — Windows 텍스트 모드는 "\n" 을 "\r\n" 으로 바꾸는데, 같은
    판정을 내는 셸 도구는 LF 를 낸다. 줄끝이 갈리면 "셸판과 문자 단위로 같은 출력"
    (ADR 0029 이관 규약)이 성립하지 않고, 출력을 대조하는 회귀·외부 오케스트레이터가
    환경마다 다른 바이트를 본다 (스펙 0011 A3 대조에서 적발 — 전 커맨드에 걸린 자리다).
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except (AttributeError, ValueError):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass


class _ArgErrorIsFailure(argparse.ArgumentParser):
    """인자 오류를 미실행(2)이 아니라 오류(1)로 끝낸다 (이슈 #50).

    argparse 기본 error() 는 exit 2 인데 이 CLI 의 2 는 '미실행'이다 — graph-run 경유
    게이트에서 `unrecognized arguments` 가 SKIP(2) 로 끝나면 요약만 보는 쪽은 아무 일도
    없던 것으로 읽는다 (실측: `check --rerun` 이 미실행으로 끝나 테스트가 한 번도 안 돈
    채 초록으로 보고될 자리였다). 오류(1)면 체인이 실패로 멈추고 호출자가 플래그를 고친다.
    add_subparsers 는 부모 클래스로 서브파서를 만들므로 전 커맨드에 함께 적용된다.
    """

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: 인자 오류: {message}", file=sys.stderr)
        print("  → 인자 오류는 미실행(2)이 아니라 오류(1)다 — 플래그·인자를 확인한다 (이슈 #50)",
              file=sys.stderr)
        raise SystemExit(errors.EXIT_FAILURE)


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", "-C", metavar="경로",
                        help="프로젝트 루트 (기본: 현재 위치에서 위로 탐색)")
    common.add_argument("--verbose", "-v", action="store_true", help="debug 로그 (stderr)")
    common.add_argument("--quiet", "-q", action="store_true", help="warning 이상만")
    common.add_argument("--json", action="store_true", help="stdout 을 JSON 으로 (기계 소비용)")

    parser = _ArgErrorIsFailure(
        prog="harness",
        description="du-nbiz AI Harness Engine — 셸 하네스의 Python 이전 기반",
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for mod in commands.load_all():
        p = mod.register(sub, common)
        # gate 는 판정기 커맨드만 둔다 — 이 실행이 판정이면 (노드 id, 대상 경로), 아니면 None (ADR h0140)
        p.set_defaults(_run=mod.run, _gate=getattr(mod, "gate", None))
    return parser


def main(argv=None):
    _utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "_run", None):
        parser.print_help()
        return errors.EXIT_ENVIRONMENT  # 판정이 실행되지 않았다 — 통과(0)로 세지 않는다
    log.setup(verbose=args.verbose, quiet=args.quiet)
    gate = _declared_gate(args)
    t0 = time.monotonic()
    code = _dispatch(args)
    if gate:
        # 판정기는 어떻게 불리든 자기 실행을 장부에 남긴다. 적재는 종료 코드를 바꾸지 않는다
        gate_ledger.record(gate[0], gate[1], code, int((time.monotonic() - t0) * 1000))
    return code


def _declared_gate(args):
    declare = getattr(args, "_gate", None)
    if not declare:
        return None
    try:
        got = declare(args)
        if not got:
            return None
        # 대상 경로는 판정 **전에** 절대 경로로 푼다 — 커맨드가 작업 디렉토리를 대상으로 옮기므로,
        # 끝난 뒤에 상대 경로를 풀면 다른 디렉토리를 가리킨다
        # resolve() 가 아니라 abspath 다 — 심볼릭 링크와 대소문자를 실제 값으로 바꾸면, 셸이 쓰는
        # 논리 경로($PWD)와 표기가 갈려 같은 프로젝트가 두 대상으로 보인다
        return got[0], Path(os.path.abspath(got[1] or "."))
    except Exception:  # noqa: BLE001 — 선언이 깨져도 판정은 돈다
        return None


def _dispatch(args):
    gate_ledger.reset()   # 같은 프로세스의 앞선 호출이 남긴 수치·이름이 이 실행의 줄에 섞이지 않게 한다
    try:
        return int(args._run(args) or 0)
    except errors.HarnessError as e:
        print(f"오류: {e}", file=sys.stderr)
        if e.hint:
            print(f"  → {e.hint}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("중단됨", file=sys.stderr)
        return 130
    except Exception:
        # 예상 밖 — 스택을 남기고 '환경' 코드로 끝낸다 (결함 판정 1 과 섞지 않는다)
        log.get("main").exception("예상하지 못한 오류")
        return errors.EXIT_ENVIRONMENT

if __name__ == "__main__":
    sys.exit(main())
