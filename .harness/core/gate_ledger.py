"""게이트 장부 적재기 (엔진) — 엔진이 판정하는 판정기의 실행 한 줄을 쓴다 (ADR h0140 · 스펙 0169).

판정기인 커맨드 모듈은 `gate(args)` 를 둔다. 이 실행이 판정이면 `(노드 id, 대상 경로)` 를,
조회·계획처럼 판정하지 않는 호출이면 None 을 돌려준다. main() 이 그 선언이 있는 실행의
종료 코드와 소요 시간을 `record()` 에 넘긴다. 통과·실패 수는 커맨드가 보고서 수치를 만드는
자리에서 `counts()` 로 알린다.

줄 모양(ADR 0022 결정 4)은 셸 적재기 `.claude/skills/graph-check/lib/gate-ledger.sh` 와 같아야
한다 — 한쪽만 고치면 tests/test_gate_self_record.py 의 대조가 실패한다.

적재는 판정을 건드리지 않는다: 출력하지 않고, 실패를 삼키고, 종료 코드를 바꾸지 않는다.
"""

import datetime
import os
import re
from pathlib import Path

LEDGER = Path("_workspace") / "metrics" / "gate-runs.jsonl"
RUNNER_ENV = "HARNESS_GATE_RUNNER"
OFF_ENV = "HARNESS_GATE_LEDGER"
SESSION_ENV = "CLAUDE_CODE_SESSION_ID"

ITEM_MAX = 20        # 한 실행에 싣는 실패 항목 이름의 수 (ADR h0143 결정 3)
ITEM_CHARS = 120     # 이름 하나의 상한(글자)

_counts = {}
_items = []


def counts(passed=None, failed=None, skipped=None, warned=None):
    """이 실행의 판정 수치. 세지 않는 값은 None 으로 둔다 — 없는 수치를 지어내지 않는다."""
    _counts.update(passed=passed, failed=failed, skipped=skipped, warned=warned)


def fail_item(name):
    """실패한 항목의 이름 하나 (ADR h0143). 판정기는 실패 수를 올리는 자리에서 부른다.

    이름은 변하지 않는 문구여야 한다 — 대상 저장소의 파일 이름·건수를 넣지 않는다. 같은 종류의 실패가
    어느 저장소에서 나든 같은 이름으로 모여야 집계가 된다 (tests/test_gate_fail_items.py 가 지킨다).
    """
    _items.append(name)


def reset():
    """이 프로세스에 남은 수치와 이름을 버린다. main() 이 커맨드를 돌리기 전에 부른다."""
    _counts.clear()
    del _items[:]


def clean_items(names):
    """(실을 이름들, 싣지 못한 수). 줄바꿈·탭을 지우고, 자르고, 같은 이름은 한 번만, 받은 순서로 싣는다."""
    seen = []
    for name in names:
        text = "".join(c for c in str(name) if c not in "\n\r\t")[:ITEM_CHARS]
        if text and text not in seen:
            seen.append(text)
    return seen[:ITEM_MAX], max(0, len(seen) - ITEM_MAX)


def runner():
    value = os.environ.get(RUNNER_ENV, "")
    return value if re.fullmatch(r"[a-z0-9-]+", value) else "manual"


def _jesc(text):
    text = str(text).replace("\\", "\\\\").replace('"', '\\"')
    return "".join(c for c in text if c not in "\n\r\t")


def _num(value):
    return "null" if value is None else str(int(value))


def session():
    """이 실행이 Claude Code 세션 안에서 돌았으면 그 세션 식별자, 아니면 "". 식별자 꼴이 아니면 쓰지 않는다."""
    value = os.environ.get(SESSION_ENV, "")
    return value if re.fullmatch(r"[A-Za-z0-9-]+", value) else ""


def line(node, exit_code, duration_ms, target, kind="verifier", run_by=None, passed=None, failed=None,
         skipped=None, warned=None, ts=None, session_id=None, fail_items=None):
    """장부 한 줄. 셸 적재기의 printf 와 글자 단위로 같은 모양이다.

    session_id 는 선택 키다 (ADR h0141 결정 5). None 이면 환경에서 읽고, "" 이면 싣지 않는다.
    fail_items 도 선택 키다 (ADR h0143 결정 4). 이름이 없으면 줄은 그 키가 생기기 전과 같다.
    """
    ts = ts or datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
    warn = "" if warned is None else ',"warn":%d' % int(warned)
    sid = session() if session_id is None else session_id
    sess = ',"session":"%s"' % sid if sid else ""
    names, more = clean_items(fail_items or [])
    if names:
        sess += ',"fail_items":[%s]' % ",".join('"%s"' % _jesc(n) for n in names)
    if more:
        sess += ',"fail_items_more":%d' % more
    return ('{"ts":"%s","node":"%s","kind":"%s","runner":"%s","exit":%d,"duration_ms":%s,'
            '"pass":%s,"fail":%s,"skip":%s%s,"target":"%s"%s}\n'
            % (ts, _jesc(node), _jesc(kind), _jesc(run_by or runner()), int(exit_code), _num(duration_ms),
               _num(passed), _num(failed), _num(skipped), warn, _jesc(target), sess))


def record(node, target, exit_code, duration_ms=None):
    """판정기 실행 한 건을 대상 프로젝트의 장부에 붙인다. 어떤 실패도 호출자에게 올리지 않는다."""
    try:
        got = dict(_counts)
        names = list(_items)
        reset()
        # graph-run 의 실행 전 정의 검사처럼 체인의 일부가 아닌 내부 호출은 남기지 않는다
        if os.environ.get(OFF_ENV) == "off":
            return
        # 수치는 판정을 끝낸 실행(0·1)에만 싣는다. 미실행(2)과 그 밖의 종료는 세다 만 값이다
        if int(exit_code) not in (0, 1):
            got, names = {}, []
        # 셸 적재기의 $PWD 와 같은 논리 경로를 쓴다 (resolve 는 링크·대소문자를 바꿔 표기가 갈린다)
        root = Path(os.path.abspath(target or "."))
        if not root.is_dir():
            return
        path = root / LEDGER
        path.parent.mkdir(parents=True, exist_ok=True)
        text = line(node, exit_code, duration_ms, root.as_posix(), passed=got.get("passed"),
                    failed=got.get("failed"), skipped=got.get("skipped"), warned=got.get("warned"),
                    fail_items=names)
        # 추가 모드 + 한 번의 쓰기 — 동시에 도는 판정기끼리 줄이 섞이지 않게 한다
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, text.encode("utf-8"))
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001 — 지표는 게이트가 아니다 (ADR 0022 결정 3)
        pass
