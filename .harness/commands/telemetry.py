"""`harness telemetry` — 세션의 하네스 버전과 게이트 판정을 텔레메트리 수집기로 보낸다 (스펙 0170 · ADR h0141).

사용법: telemetry send                              Claude Code 훅이 부른다 (표준 입력 = 훅 입력 JSON)
        telemetry enable --endpoint=<주소> [--header=<이름=값>]… [--relay-port=<포트>] [--yes]
        telemetry disable
        telemetry relay                             이 PC 의 중계기. send 가 띄운다 (스펙 0171 · ADR h0142)

  send     이 저장소의 세션 표식(`harness.session`)과, 게이트 장부에 새로 쌓인 줄(`harness.gate_run`)을
           OTLP 로그(HTTP·JSON)로 보낸다. 수신 설정이 없으면 아무것도 하지 않는다
  enable   수집 항목을 보여 주고 동의를 받은 뒤, 사용자 설정에 Claude Code 텔레메트리 설정과 전송 훅을 쓴다
  disable  enable 이 쓴 설정·훅·런처·상태를 지우고 중계기를 내린다
  relay    Claude Code 의 텔레메트리를 127.0.0.1 에서 받아, 등록된 하네스 세션의 것만 본문 없이 수집기로 넘긴다
           (로직은 core/telemetry_relay.py). send 는 돌 때마다 이것이 살아 있는지 보고 없으면 띄운다

종료 코드: send 는 **항상 0** 이고 아무것도 출력하지 않는다 — 훅이 세션을 막으면 안 된다.
           enable·disable 은 0 적용 / 1 거부(동의 없음·주소 형식·설정 파일을 읽을 수 없음).

왜 저장소의 엔진인가: 전송 로직과 하네스 버전을 읽는 규칙이 저장소 밖의 사본이 되면 하네스를 갱신해도
따라가지 않는다. 사용자 설정의 훅은 작은 런처(`hook.sh`)만 부르고, 런처가 세션이 도는 저장소의 이
커맨드를 찾아 부른다. 하네스가 없는 저장소에서는 런처가 엔진을 띄우지 않는다.

무엇을 보내지 않는가: 셸 명령어·파일 경로·대화 내용. 이벤트의 속성은 아래 `SESSION_ATTRS`·`GATE_ATTRS` 로
고정이다. 수신 설정 없이 돈 실행의 줄도 보내지 않는다 — 수신 설정이 있는 상태로 돈 세션만 등록하고,
등록된 세션의 등록 이후 줄만 내보낸다 (ADR h0141 결정 6).
"""

import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from core import gate_ledger
from core import project as core_project
from core import resources, telemetry_relay
from core.errors import EXIT_FAILURE, EXIT_OK

NAME = "telemetry"
HELP = "하네스 세션의 텔레메트리만 본문 없이 수집기로 — 전송·켜기·끄기·이 PC 의 중계기 (스펙 0170·0171)"

ENGINE_ROOT = Path(__file__).resolve().parents[2]
SERVICE = "harness"
EV_SESSION = "harness.session"
EV_GATE = "harness.gate_run"
EV_FAIL_ITEM = "harness.gate_fail_item"   # 실패한 항목 이름 하나 (ADR h0143 결정 5)
SESSION_ATTRS = ("session.id", "vcs.repository.name", "harness.version", "harness.rev", "harness.stack")
GATE_ATTRS = SESSION_ATTRS + ("gate.node", "gate.kind", "gate.runner", "gate.exit", "gate.verdict", "gate.pass",
                              "gate.fail", "gate.skip", "gate.warn", "gate.duration_ms", "gate.fail_items_more")
ITEM_ATTRS = SESSION_ATTRS + ("gate.node", "gate.runner", "gate.item")
VERDICT = {0: "pass", 1: "fail", 2: "not_run"}

HOOK_EVENTS = ("SessionStart", "Stop", "SessionEnd")
DIR_NAME = "harness-telemetry"
HOOK_FILE = "hook.sh"
HOOK_MARK = DIR_NAME + "/" + HOOK_FILE   # 사용자 설정에서 전송 훅을 알아보는 표지
ENV_FIXED = {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    # JSON 이어야 이 PC 의 중계기가 표준 라이브러리만으로 풀 수 있다 (ADR h0142)
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative",
    "OTEL_LOG_TOOL_DETAILS": "1",
    "OTEL_METRICS_INCLUDE_VERSION": "true",
    "OTEL_METRICS_INCLUDE_REPOSITORY": "true",
}
ENV_ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"
ENV_HEADERS = "OTEL_EXPORTER_OTLP_HEADERS"
ENV_ALL = tuple(ENV_FIXED) + (ENV_ENDPOINT, ENV_HEADERS)

HTTP_TIMEOUT = 3        # 연결·응답 각각의 상한(초)
POST_LIMIT = 7          # 요청 하나 전체의 상한(초) — 이름 풀이까지 포함한다
EVENT_BATCH = 500       # 한 요청에 싣는 이벤트 수. 줄 하나가 실패 항목 이벤트를 20개까지 더한다 (ADR h0143)
BATCH = 200             # 한 요청에 싣는 줄 수. 장애가 길었어도 요청 하나가 수집기 본문 한도를 넘지 않게 한다
LOCK_WAIT = 2.0         # 같은 장부를 다른 실행이 보내는 중이면 이만큼만 기다린다
LOCK_STALE = 30         # 이보다 오래된 잠금은 죽은 실행의 것으로 본다
SESSION_KEEP_DAYS = 14

LAUNCHER = r"""#!/usr/bin/env bash
# 하네스 텔레메트리 훅 런처 — `harness telemetry enable` 이 썼다. 손으로 고치지 않는다 (ADR h0141).
# 세션이 도는 저장소의 엔진을 찾아 `telemetry send` 를 부른다. 하네스가 없거나 그 커맨드가 없는 옛
# 설치본이면 엔진을 띄우지 않고 끝난다. 세션을 막지 않는다: 출력하지 않고 항상 0 으로 끝난다.
d="${CLAUDE_PROJECT_DIR:-$PWD}"
d="${d//\\//}"
while [ -n "$d" ]; do
  if [ -f "$d/harness" ] && [ -f "$d/.harness/commands/telemetry.py" ]; then
    bash "$d/harness" telemetry send >/dev/null 2>&1
    break
  fi
  case "$d" in */*) d="${d%/*}" ;; *) break ;; esac
done
exit 0
"""

CONSENT = """하네스 텔레메트리를 켠다. 하네스 세션의 기록만, 본문 없이 수집기로 나간다.

  수집기 주소: {endpoint}
  이 PC 의 중계기: {relay}  (Claude Code 는 여기로 보내고, 중계기가 걸러서 수집기로 넘긴다)

  나가는 것 — 하네스가 설치된 저장소에서 시작한 세션의 기록 전체
                (그 세션이 다른 폴더의 파일을 다뤄도 같은 세션의 기록이다)
    - 세션·모델·비용·토큰 수, 에이전트·스킬·도구·MCP 서버·플러그인의 이름과 성공 여부
    - 도구와 API 가 실패했을 때의 오류 메시지 500자까지
      (경로, 명령어의 일부, 실패한 명령의 출력이 섞여 있을 수 있다)
    - 계정 식별자와 이메일, 저장소 이름과 소유 조직, Claude Code 버전, 운영체제 종류
    - 세션 표식: 세션 식별자, 저장소 이름, 설치된 하네스의 버전·리비전·스택
    - 게이트 판정: 판정기 이름, 종료 코드, 통과·실패 수, 소요 시간, 실패한 판정 항목의 이름
      (항목의 이름은 판정기에 정해진 문구다. 실패한 파일의 이름과 내용은 나가지 않는다)
  나가지 않는 것
    - 하네스가 없는 저장소·폴더에서 시작한 세션의 기록 (이 PC 의 중계기가 버린다)
    - 본문은 나가지 않는다: 도구 입력, 셸 명령어, 파일 경로, 프롬프트와 응답

  바뀌는 파일: {settings}  (고치기 전 내용은 사본으로 남긴다)
  끄려면: harness telemetry disable
"""


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("action", choices=("send", "enable", "disable", "relay"))
    p.add_argument("--endpoint", metavar="주소", default="", help="enable: 수집기 주소 (http:// 또는 https://)")
    p.add_argument("--header", metavar="이름=값", action="append", default=[],
                   help="enable: 수집기 인증 헤더 (여러 번 줄 수 있다)")
    p.add_argument("--relay-port", metavar="포트", type=int, default=0,
                   help="enable: 이 PC 의 중계기가 들을 포트 (기본 %d)" % telemetry_relay.DEFAULT_PORT)
    p.add_argument("--yes", action="store_true", help="enable: 수집 항목에 동의한다 (입력을 받을 수 없는 실행에서 필수)")
    return p


# ── 설정 ─────────────────────────────────────────────────────────

def config_dir():
    custom = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(custom) if custom else Path.home() / ".claude"


def settings_path():
    return config_dir() / "settings.json"


def state_dir():
    return config_dir() / DIR_NAME / "state"


def _load_settings():
    """(설정 dict, 오류 문구). 파일이 없으면 빈 설정이다."""
    path = settings_path()
    if not path.is_file():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        return None, "사용자 설정을 읽을 수 없다 — %s (%s)" % (path, e)
    if not isinstance(data, dict):
        return None, "사용자 설정이 JSON 객체가 아니다 — %s" % path
    return data, ""


def _setting(name, user_env):
    """Claude Code 가 텔레메트리에 쓰는 값. 사용자 설정의 env 를 먼저 보고, 없으면 환경변수를 본다.

    Claude Code 에서는 사용자 설정이 셸 환경변수를 덮는다(실측). 같은 순서로 읽어야 하네스 이벤트와
    Claude Code 이벤트가 같은 수집기로 간다. 훅 프로세스에는 수신 주소가 전달되지 않는다(실측).
    """
    return str(user_env.get(name) or "") or os.environ.get(name) or ""


def relay_config():
    """이 PC 의 중계기 설정 (ADR h0142). 중계기 방식으로 켜지 않았으면 None."""
    return telemetry_relay.load_config(config_dir() / DIR_NAME)


def receiver():
    """(하네스 이벤트를 보낼 로그 수신 URL, 헤더 dict, 중계기 설정 또는 None).

    텔레메트리가 켜져 있지 않거나 수신 주소가 없으면 (None, {}, None). 중계기 방식으로 켰으면 수집기 주소와
    헤더는 중계기 설정에 있다 — 사용자 설정의 수신 주소는 중계기의 주소다. 중계기 설정이 없으면(스펙 0170
    으로 켠 상태) 종전대로 사용자 설정의 수신 주소가 곧 수집기다.
    """
    data, _ = _load_settings()
    user_env = (data or {}).get("env") or {}
    if not isinstance(user_env, dict):
        user_env = {}
    if _setting("CLAUDE_CODE_ENABLE_TELEMETRY", user_env).lower() not in ("1", "true"):
        return None, {}, None
    cfg = relay_config()
    # 중계기 설정 파일이 있는데 읽을 수 없으면 보내지 않는다 — 사용자 설정의 수신 주소는 중계기 주소라서,
    # 그리로 하네스 이벤트를 보내면 걸러져 사라진다. 다시 켜면 고쳐진다
    if cfg is None and telemetry_relay.config_path(config_dir() / DIR_NAME).is_file():
        return None, {}, None
    if cfg:
        given = cfg.get("headers")
        headers = {str(k): str(v) for k, v in given.items()} if isinstance(given, dict) else {}
        return str(cfg["endpoint"]).rstrip("/") + "/v1/logs", headers, cfg
    base = _setting(ENV_ENDPOINT, user_env)
    if not re.match(r"https?://", base):
        return None, {}, None
    headers = {}
    for pair in _setting(ENV_HEADERS, user_env).split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            if k.strip():
                # OTel 규격은 헤더 값을 퍼센트 인코딩한다 — 풀지 않으면 `Bearer%20x` 가 그대로 나간다
                headers[k.strip()] = urllib.parse.unquote(v.strip())
    return base.rstrip("/") + "/v1/logs", headers, None


# ── 저장소의 하네스 ───────────────────────────────────────────────

def harness_info(root):
    """{저장소 이름, 버전, 리비전, 스택}. 설치본은 설치 기록, 원본 저장소는 version.txt 와 현재 커밋."""
    root = Path(root)
    version, rev, stack = "unknown", "unknown", "unknown"
    rec = root / ".harness-version"
    if rec.is_file():
        kv = {}
        for row in rec.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in row and not row.startswith("#"):
                k, v = row.split("=", 1)
                kv[k.strip()] = v.strip()
        version, rev = kv.get("version") or version, kv.get("rev") or rev
        stack = core_project.manifest_stack(root) or stack
    elif (root / "version.txt").is_file():
        version = (root / "version.txt").read_text(encoding="utf-8", errors="replace").strip() or version
        rev = _git(root, "rev-parse", "--short=8", "HEAD") or rev
        stack = "source"
    url = _git(root, "remote", "get-url", "origin")
    # 마지막 조각만 쓴다 — 원격이 로컬 경로(C:\x\repo)여도 경로가 이름으로 나가지 않게 역슬래시도 가른다
    name = re.sub(r"\.git$", "", re.split(r"[/\\:]", url.rstrip("/\\"))[-1]) if url else ""
    return {"vcs.repository.name": name or root.name, "harness.version": version, "harness.rev": rev,
            "harness.stack": stack}


def _git(root, *argv):
    try:
        r = subprocess.run(["git", "-C", str(root), *argv], capture_output=True, text=True, timeout=2)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


# ── 세션 등록 ─────────────────────────────────────────────────────

def _session_file(sid):
    return state_dir() / ("session-%s.json" % sid)


def _session(sid):
    """등록된 세션의 기록, 없으면 None."""
    try:
        return json.loads(_session_file(sid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _register_session(sid):
    """수신 설정이 있는 상태로 돈 세션만 등록한다. 등록 시각 이후의 줄만 내보낸다 (ADR h0141 결정 6)."""
    rec = _session(sid)
    if rec is None:
        # 장부의 시각이 초 단위라 등록 시각도 초로 내린다 — 같은 초에 쓴 줄을 놓치지 않으려는 것
        rec = {"registered": int(time.time()), "announced": False}
        _write_json(_session_file(sid), rec)
    return rec


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _prune_sessions():
    limit = time.time() - SESSION_KEEP_DAYS * 86400
    for f in state_dir().glob("session-*.json"):
        try:
            if f.stat().st_mtime < limit:
                f.unlink()
        except OSError:
            pass


# ── 장부 ─────────────────────────────────────────────────────────

def _line_epoch(ts):
    """장부의 ts(2026-12-08T13:20:11+0900)를 epoch 초로. 못 읽으면 None."""
    try:
        return int(datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except (TypeError, ValueError):
        return None


class _Lock:
    """같은 장부의 전송을 줄 세운다. 기다려도 못 얻으면 이번 실행은 보내지 않는다 — 다른 실행이 보내는 중이다."""

    def __init__(self, path):
        self.path, self.held = path, False

    def __enter__(self):
        end = time.time() + LOCK_WAIT
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                os.close(os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                self.held = True
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > LOCK_STALE:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
            if time.time() >= end:
                return self
            time.sleep(0.05)

    def __exit__(self, *exc):
        if self.held:
            try:
                self.path.unlink()
            except OSError:
                pass
        return False


def _head(ledger):
    """장부 첫 줄의 지문. 장부는 붙이기만 하므로 첫 줄이 바뀌었으면 지워졌다 다시 생긴 것이다."""
    try:
        with ledger.open("rb") as fh:
            return hashlib.sha1(fh.readline(8192)).hexdigest()
    except OSError:
        return ""


def _read_position(offset_file):
    try:
        rec = json.loads(offset_file.read_text(encoding="utf-8"))
        return int(rec.get("off") or 0), str(rec.get("head") or "")
    except (OSError, ValueError, AttributeError, TypeError):
        return 0, ""


def _new_lines(ledger, offset_file):
    """(새 줄들의 [(dict, 그 줄 끝의 위치)], 첫 줄 지문). 쓰는 중인 마지막 줄은 다음 번에 읽는다."""
    try:
        size = ledger.stat().st_size
    except OSError:
        return [], ""
    head = _head(ledger)
    off, seen = _read_position(offset_file)
    # 위치가 크기를 넘거나 첫 줄이 달라졌으면 장부가 새로 시작된 것이다 — 처음부터 읽는다.
    # 크기만 보면, 다시 생긴 장부가 옛 위치보다 커졌을 때 앞쪽 줄을 건너뛴다
    if off > size or (off and seen != head):
        off = 0
    rows = []
    if off < size:
        with ledger.open("rb") as fh:
            fh.seek(off)
            chunk = fh.read()
        pos = off
        for raw in chunk[:chunk.rfind(b"\n") + 1].splitlines(keepends=True):
            pos += len(raw)
            try:
                row = json.loads(raw.decode("utf-8"))
            except ValueError:
                row = None
            rows.append((row if isinstance(row, dict) else None, pos))
    return rows, head


def _gate_events(row, sid, info_of):
    """장부 한 줄 → [(이벤트 이름, 속성, epoch 초)]. 판정 이벤트 하나와 실패 항목마다 하나다. 내보낼 줄이 아니면 []."""
    line_sid = row.get("session") if isinstance(row.get("session"), str) else ""
    owner = line_sid or sid
    rec = _session(owner)
    when = _line_epoch(row.get("ts"))
    # 등록된 적 없는 세션의 줄(수신 설정 없이 돈 실행)과 등록 전의 줄은 내보내지 않는다
    if rec is None or when is None or when < int(rec.get("registered") or 0):
        return []
    rc = row.get("exit")
    attrs = {"session.id": owner, **info_of}
    attrs.update({
        "gate.node": row.get("node"), "gate.kind": row.get("kind"), "gate.runner": row.get("runner"),
        "gate.exit": rc, "gate.verdict": VERDICT.get(rc, "error"),
        "gate.pass": row.get("pass"), "gate.fail": row.get("fail"), "gate.skip": row.get("skip"),
        "gate.warn": row.get("warn"), "gate.duration_ms": row.get("duration_ms"),
    })
    more = row.get("fail_items_more")
    if isinstance(more, int) and not isinstance(more, bool) and more > 0:
        attrs["gate.fail_items_more"] = more
    events = [(EV_GATE, {k: attrs[k] for k in GATE_ATTRS if attrs.get(k) is not None}, when)]
    # 실패 항목은 이름마다 이벤트 하나다 — 배열 속성으로 실으면 수집기에서 항목별로 세기 어렵다.
    # 손으로 고친 장부여도 상한을 넘지 않게 적재기와 같은 규칙으로 다시 거른다
    names = row.get("fail_items")
    if isinstance(names, list):
        for name in gate_ledger.clean_items([n for n in names if isinstance(n, str)])[0]:
            item = dict(attrs, **{"gate.item": name})
            events.append((EV_FAIL_ITEM, {k: item[k] for k in ITEM_ATTRS if item.get(k) is not None}, when))
    return events


# ── 전송 ─────────────────────────────────────────────────────────

def _attr(key, value):
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _post(url, headers, events):
    """events: [(이름, 속성, epoch 초 또는 None)]. 수신기가 2xx 로 답했으면 True."""
    now = time.time_ns()
    records = [{
        "timeUnixNano": str(when * 1_000_000_000 if when else now),
        "observedTimeUnixNano": str(now),
        "severityText": "INFO",
        "body": {"stringValue": name},
        "attributes": [_attr("event.name", name)] + [_attr(k, v) for k, v in attrs.items()],
    } for name, attrs, when in events]
    body = {"resourceLogs": [{
        "resource": {"attributes": [_attr("service.name", SERVICE)]},
        "scopeLogs": [{"scope": {"name": "harness-telemetry"}, "logRecords": records}],
    }]}
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", **headers})
    done = []

    def call():
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                done.append(200 <= resp.status < 300)
        except Exception:  # noqa: BLE001 — 수집기 상태가 세션을 막지 않는다
            done.append(False)

    # 소켓 상한은 이름 풀이(DNS)에는 걸리지 않는다 — 스레드로 돌려 전체에 상한을 건다
    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(POST_LIMIT)
    return bool(done and done[0])


def _send(args):
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        payload = {}
    sid = payload.get("session_id") or gate_ledger.session()
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9-]+", sid):
        return
    # 수신 설정이 없으면 보내지 않고 상태도 만들지 않는다. 이 세션이 전에 등록돼 있었으면 등록을 푼다 —
    # 설정만 지워 꺼 둔 동안의 줄이, 다시 켠 뒤 남아 있던 등록 때문에 나가는 것을 막는다 (다시 켜면
    # 그 시각으로 새로 등록되고 그 뒤의 줄만 나간다)
    url, headers, relay_cfg = receiver()
    if not url:
        try:
            _session_file(sid).unlink()
        except OSError:
            pass
        return
    # 세션 등록과 중계기 확인을 먼저 한다 — Claude Code 의 첫 내보내기가 오기 전에 "이 세션은 하네스
    # 세션이다" 가 적혀 있고 중계기가 떠 있어야 세션 초반의 기록이 넘어간다 (아래 git 호출은 그 뒤다).
    # 중계기가 죽어 있었으면 여기서 되살아난다. 띄운 뒤 기다리지 않는다
    _register_session(sid)
    if relay_cfg:
        try:
            telemetry_relay.ensure(relay_cfg, ENGINE_ROOT / ".harness" / "main.py", config_dir() / DIR_NAME,
                                   resources.harness_version())
        except Exception:  # noqa: BLE001 — 중계기를 못 띄워도 하네스 이벤트는 보낸다
            pass
    root = Path(os.path.abspath(args.project)) if args.project else ENGINE_ROOT
    info = harness_info(root)
    _prune_sessions()

    ledger = root / gate_ledger.LEDGER
    key = hashlib.sha1(str(ledger).lower().encode("utf-8")).hexdigest()[:16]
    offset_file = state_dir() / ("ledger-%s.offset" % key)
    with _Lock(state_dir() / ("ledger-%s.lock" % key)) as lock:
        if not lock.held:
            return
        # 잠금 안에서 다시 읽는다 — 같은 세션의 실행 둘이 겹치면 밖에서 읽은 값으로는 표식이 두 번 나간다
        session = _session(sid) or _register_session(sid)
        if not session.get("announced"):
            if not _post(url, headers, [(EV_SESSION, {"session.id": sid, **info}, None)]):
                return   # 표식도 줄도 다음 실행에서 다시 보낸다
            session["announced"] = True
            _write_json(_session_file(sid), session)
        rows, head = _new_lines(ledger, offset_file)
        events, count = [], 0
        for index, (row, pos) in enumerate(rows):
            events += _gate_events(row, sid, info) if row else []
            count += 1
            # 줄 수나 이벤트 수가 차면, 또는 마지막 줄이면 보낸다. 줄 하나의 이벤트는 한 묶음에 함께 간다
            if count < BATCH and len(events) < EVENT_BATCH and index + 1 < len(rows):
                continue
            if events and not _post(url, headers, events):
                return   # 위치를 옮기지 않는다 — 이 묶음부터 다음 실행에서 다시 보낸다
            _write_json(offset_file, {"off": pos, "head": head})
            events, count = [], 0


# ── 켜기·끄기 ─────────────────────────────────────────────────────

def _hook_command():
    return 'bash "%s"' % (config_dir() / DIR_NAME / HOOK_FILE).as_posix()


def _is_ours(hook):
    return isinstance(hook, dict) and HOOK_MARK in str(hook.get("command") or "").replace("\\", "/")


def _strip_hooks(data):
    """사용자 설정에서 전송 훅만 걷는다. 비게 된 묶음과 이벤트는 지운다. 다른 훅은 그대로 둔다."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list):
                kept.append(group)
                continue
            rest = [h for h in inner if not _is_ours(h)]
            if len(rest) == len(inner):
                kept.append(group)
            elif rest:
                kept.append({**group, "hooks": rest})
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del data["hooks"]


def _shape_error(data):
    """사용자 설정에서 우리가 고칠 자리(env·hooks)의 모양이 예상과 다르면 그 사유. 고치기 전에 본다 —
    모양이 다른 설정을 그대로 고치면 예외로 죽거나 원래 값을 말없이 지운다."""
    env = data.get("env")
    if env is not None and not isinstance(env, dict):
        return "`env` 가 객체가 아니다"
    hooks = data.get("hooks")
    if hooks is None:
        return ""
    if not isinstance(hooks, dict):
        return "`hooks` 가 객체가 아니다"
    for event, groups in hooks.items():
        if not isinstance(groups, list) or not all(isinstance(g, dict) for g in groups):
            return "`hooks.%s` 가 묶음의 배열이 아니다" % event
    return ""


def _prior_file():
    return config_dir() / DIR_NAME / "prior.json"


def _backup(path):
    if not path.is_file():
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name("%s.bak-harness-telemetry-%s" % (path.name, stamp))
    n = 1
    while bak.exists():   # 같은 초에 두 번 돌려도 앞의 사본을 덮지 않는다
        n += 1
        bak = path.with_name("%s.bak-harness-telemetry-%s-%d" % (path.name, stamp, n))
    shutil.copy2(path, bak)
    return bak


def _write_settings(data):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _enable(args):
    endpoint = args.endpoint.strip().rstrip("/")
    if not re.match(r"https?://[^\s/]+", endpoint):
        print("거부: --endpoint 는 http:// 또는 https:// 로 시작하는 수집기 주소여야 한다 (gRPC 주소는 지원하지 않는다)",
              file=sys.stderr)
        return EXIT_FAILURE
    for h in args.header:
        if "=" not in h or not h.split("=", 1)[0].strip() or "," in h:
            print("거부: --header 는 '이름=값' 꼴이고 쉼표를 담지 않는다 — %s" % h, file=sys.stderr)
            return EXIT_FAILURE
    data, err = _load_settings()
    if data is None or _shape_error(data):
        print("거부: %s" % (err or "사용자 설정의 모양이 예상과 다르다 — %s (%s)" % (_shape_error(data), settings_path())),
              file=sys.stderr)
        return EXIT_FAILURE

    port = args.relay_port or telemetry_relay.DEFAULT_PORT
    if not 1024 <= port <= 65535:
        print("거부: --relay-port 는 1024~65535 의 포트다 — %s" % port, file=sys.stderr)
        return EXIT_FAILURE
    relay_cfg = {"endpoint": endpoint, "port": port,
                 "headers": {h.split("=", 1)[0].strip(): h.split("=", 1)[1].strip() for h in args.header}}
    print(CONSENT.format(endpoint=endpoint, relay=telemetry_relay.local_url(relay_cfg), settings=settings_path()))
    if not args.yes:
        if not sys.stdin.isatty():
            print("거부: 동의가 필요하다 — 위 내용을 확인했으면 --yes 를 붙여 다시 실행한다", file=sys.stderr)
            return EXIT_FAILURE
        if input("위 내용에 동의하고 켤까요? [y/N] ").strip().lower() not in ("y", "yes"):
            print("거부: 동의하지 않았다 — 아무것도 바꾸지 않았다", file=sys.stderr)
            return EXIT_FAILURE

    bak = _backup(settings_path())
    env = data.setdefault("env", {})
    launcher = config_dir() / DIR_NAME / HOOK_FILE
    launcher.parent.mkdir(parents=True, exist_ok=True)
    # 처음 켤 때, 우리가 덮을 키의 원래 값을 적어 둔다 — 끌 때 그 값으로 되돌린다.
    # 다시 켜는 실행에서는 덮지 않는다(그때의 값은 이미 우리가 쓴 것이다)
    if not _prior_file().is_file():
        _write_json(_prior_file(), {k: env[k] for k in ENV_ALL if k in env})
    # 전의 설정으로 떠 있는 중계기는 내린다 — 다음 전송 동작이 새 설정으로 다시 띄운다
    old = relay_config()
    if old:
        telemetry_relay.shutdown(old, config_dir() / DIR_NAME)
    env.update(ENV_FIXED)
    # Claude Code 는 이 PC 의 중계기로 보낸다. 수집기 주소와 인증 헤더는 중계기 설정에만 둔다 (ADR h0142
    # 결정 5·8). 인증 헤더는 준 그대로 맞춘다 — 주지 않았으면 전의 헤더가 남지 않는다. 남으면 옛 수집기의
    # 토큰이 새 주소로 나간다
    env[ENV_ENDPOINT] = telemetry_relay.local_url(relay_cfg)
    env.pop(ENV_HEADERS, None)
    _write_json(telemetry_relay.config_path(config_dir() / DIR_NAME), relay_cfg)
    _strip_hooks(data)
    hooks = data.setdefault("hooks", {})
    for event in HOOK_EVENTS:
        hooks.setdefault(event, []).append(
            {"matcher": "", "hooks": [{"type": "command", "command": _hook_command(), "timeout": 15}]})
    launcher.write_text(LAUNCHER, encoding="utf-8", newline="\n")
    _write_settings(data)

    print("켰다: %s" % settings_path())
    if bak:
        print("  고치기 전 사본  %s" % bak)
    print("  새로 시작하는 Claude Code 세션부터 적용된다")
    return EXIT_OK


def _disable(args):
    data, err = _load_settings()
    if data is None or _shape_error(data):
        print("거부: %s" % (err or "사용자 설정의 모양이 예상과 다르다 — %s (%s)" % (_shape_error(data), settings_path())),
              file=sys.stderr)
        return EXIT_FAILURE
    if settings_path().is_file():
        bak = _backup(settings_path())
        try:
            prior = json.loads(_prior_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prior = {}
        env = data.get("env")
        if isinstance(env, dict):
            # 켜기가 쓴 키를 지우되, 켜기 전부터 있던 값은 그 값으로 되돌린다
            for key in ENV_ALL:
                env.pop(key, None)
            if isinstance(prior, dict):
                env.update({k: v for k, v in prior.items() if k in ENV_ALL})
            if not env:
                del data["env"]
        _strip_hooks(data)
        _write_settings(data)
        print("껐다: %s" % settings_path())
        print("  고치기 전 사본  %s" % bak)
    else:
        print("사용자 설정이 없다 — 바꿀 것이 없다: %s" % settings_path())
    # 떠 있는 중계기를 내리고, 중계기 설정·런처·상태를 지운다
    cfg = relay_config()
    if cfg:
        telemetry_relay.shutdown(cfg, config_dir() / DIR_NAME)
    shutil.rmtree(config_dir() / DIR_NAME, ignore_errors=True)
    return EXIT_OK


def run(args):
    if args.action == "send":
        try:
            _send(args)
        except Exception:  # noqa: BLE001 — 훅은 어떤 경우에도 세션을 막지 않는다
            pass
        return EXIT_OK
    if args.action == "relay":
        # 전송 동작이 부모와 끊어진 프로세스로 띄운다. 사람이 칠 일은 없다. 출력하지 않는다
        try:
            telemetry_relay.run(config_dir() / DIR_NAME, resources.harness_version())
        except Exception:  # noqa: BLE001
            pass
        return EXIT_OK
    if args.action == "enable":
        return _enable(args)
    return _disable(args)
