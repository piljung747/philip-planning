"""하네스 텔레메트리 중계기 — Claude Code 의 텔레메트리를 PC 안에서 받아, 등록된 하네스 세션의 것만
허용 목록으로 걸러 중앙 수집기로 넘긴다 (스펙 0171 · ADR h0142).

Claude Code 의 텔레메트리 설정은 사용자 단위라 하네스가 없는 저장소의 작업 기록도 함께 나가고, 상세 기록을
켜면 도구 입력 본문도 나간다. 이 중계기가 그 둘을 PC 밖으로 나가기 전에 막는다.

  받기      127.0.0.1 에서만 듣는다. POST /v1/logs · /v1/metrics (OTLP http/json)
  세션 판정  레코드·데이터 점의 session.id 가 상태 폴더에 등록돼 있어야 넘긴다 (등록은 `telemetry send` 가 한다)
  보류      등록되지 않은 세션의 로그는 잠시 쥐고 있다가, 등록되면 넘기고 아니면 버린다. 지표는 쥐지 않는다
            (누적 방식이라 다음 내보내기가 합계를 다시 싣는다)
  본문 삭제  속성은 허용 목록만 넘긴다. 모르는 속성은 버린다
  넘기기    중계기 설정(relay.json)의 수집기 주소로, 그 설정의 헤더를 붙여 보낸다. 닿지 못하면 버린다

보낸 쪽(Claude Code)에는 걸러 낸 결과와 무관하게 바로 성공으로 답한다 — 중계기가 내보내기를 늦추면 안 된다.
"""

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = 4319
CONFIG_FILE = "relay.json"
TOKEN_FILE = "relay.token"           # 떠 있는 중계기가 적어 두는 표지 — /shutdown 은 이것을 아는 쪽만 부른다
TOKEN_HEADER = "X-Harness-Relay-Token"
HEALTH_MARK = "harness_relay"
HOLD_SECONDS = 30          # 등록되지 않은 세션의 로그를 쥐고 있는 시간
IDLE_SECONDS = 1800        # 이 시간 동안 받은 것이 없으면 스스로 끝난다
ERROR_MAX = 500            # 오류 메시지 한 건의 상한(글자)
PENDING_PER_SESSION = 2000 # 쥐고 있는 레코드 수의 상한 — 세션마다
PENDING_TOTAL = 20000      # 쥐고 있는 레코드 수의 상한 — 전체
FORWARD_TIMEOUT = 3
HEALTH_TIMEOUT = 0.3

# 넘기는 속성 (ADR h0142 결정 4). 여기 없는 속성은 버린다 — Claude Code 가 본문이 든 새 속성을 더해도
# 이 목록에 넣기 전까지는 나가지 않는다. tool_input · tool_parameters · prompt · prompt_text · response ·
# hook_matcher · vcs.repository.url.full · managed_settings.* 는 일부러 없다.
ALLOWED = frozenset((
    # 식별자
    "session.id", "user.id", "user.email", "user.account_id", "user.account_uuid", "organization.id", "prompt.id",
    "request_id", "client_request_id", "agent_id", "tool_use_id", "message.uuid",
    # 이름
    "event.name", "model", "final_model", "agent.name", "agent_type", "agent.source", "skill.name", "skill.source",
    "tool_name", "tool_source", "query_source", "hook_event", "hook_name", "hook_source", "hook_type", "plugin.name",
    "plugin.scope", "plugin.version", "marketplace.name", "server_name", "server_scope", "transport_type",
    "terminal.type", "app.version", "vcs.repository.name", "vcs.owner.name", "vcs.provider.name",
    # 결과와 방식
    "success", "decision", "source", "status", "status_code", "classifier_verdict", "error_type", "invocation_trigger",
    "permission_mode", "effort", "speed", "start_type", "type", "enabled_via",
    # 수치
    "cost_usd", "cost_usd_micros", "total_tool_uses", "prompt_length", "response_length", "event.sequence",
    "event.timestamp",
    # 오류 메시지 — 어디서 왜 실패하는지를 알아야 하네스를 고친다 (스펙 0171, 요청자 확정). 길이는 자른다
    "error",
))
ALLOWED_SUFFIX = ("_tokens", "_ms", "_bytes", "_chars", "_count")
ALLOWED_PREFIX = ("num_", "is_", "has_")
RESOURCE_ALLOWED = frozenset(("service.name", "service.version", "host.arch", "os.type", "os.version"))
VALUE_MAX = 200            # 이름·식별자 값 한 건의 상한(글자) — 이름 자리에 긴 본문이 실려 오는 것을 막는다
# 지표와 데이터 점에서 넘기는 필드. exemplar 와 그 밖의 필드는 넘기지 않는다
METRIC_FIELDS = ("name", "description", "unit")
KIND_FIELDS = ("aggregationTemporality", "isMonotonic")
POINT_FIELDS = ("startTimeUnixNano", "timeUnixNano", "asDouble", "asInt", "count", "sum", "min", "max", "bucketCounts",
                "explicitBounds", "flags", "scale", "zeroCount", "positive", "negative", "quantileValues")
SESSION_RX = re.compile(r"[A-Za-z0-9-]+\Z")
METRIC_KINDS = ("sum", "gauge", "histogram", "exponentialHistogram", "summary")


# ── 설정 ─────────────────────────────────────────────────────────

def config_path(base):
    return Path(base) / CONFIG_FILE


def token_path(base):
    return Path(base) / TOKEN_FILE


def load_config(base):
    """중계기 설정 {endpoint, headers, port, …}. 없거나 수집기 주소가 없으면 None."""
    try:
        cfg = json.loads(config_path(base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict) or not re.match(r"https?://", str(cfg.get("endpoint") or "")):
        return None
    return cfg


def port_of(cfg):
    try:
        return int(cfg.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT


def local_url(cfg):
    return "http://%s:%d" % (HOST, port_of(cfg))


# ── 걸러 내기 ─────────────────────────────────────────────────────

def allowed(key):
    return key in ALLOWED or numeric_name(key)


def numeric_name(key):
    """이름의 꼴로 수치·불리언이라고 보는 속성 (`input_tokens`·`num_hooks`·`is_async` 등)."""
    return key not in ALLOWED and (key.endswith(ALLOWED_SUFFIX) or key.startswith(ALLOWED_PREFIX))


def _numeric(value):
    """값이 수치나 불리언인가. Claude Code 는 수치를 문자열로 보내기도 한다 (`"num_hooks": "4"`)."""
    if any(k in value for k in ("intValue", "doubleValue", "boolValue")):
        return True
    text = value.get("stringValue")
    return isinstance(text, str) and bool(re.fullmatch(r"-?\d+(\.\d+)?|true|false", text))


def clean_attributes(attributes, names=None):
    """허용된 속성만 남긴다. names 를 주면 그 이름만 허용한다(자원 속성)."""
    out = []
    for attr in attributes or []:
        key = attr.get("key") if isinstance(attr, dict) else None
        if not isinstance(key, str) or not (key in names if names is not None else allowed(key)):
            continue
        value = attr.get("value")
        if not isinstance(value, dict) or any(k in value for k in ("arrayValue", "kvlistValue", "bytesValue")):
            continue   # 묶음 값은 안을 알 수 없다 — 넘기지 않는다
        # 이름의 꼴만 보고 통과시킨 속성은 값이 수치·불리언일 때만 넘긴다 — 이름만 그럴듯한 본문을 막는다
        if names is None and numeric_name(key) and not _numeric(value):
            continue
        text = value.get("stringValue")
        if isinstance(text, str) and len(text) > (ERROR_MAX if key == "error" else VALUE_MAX):
            value = {"stringValue": text[:ERROR_MAX if key == "error" else VALUE_MAX]}
        out.append({"key": key, "value": value})
    return out


def clean_resource(resource):
    """자원에서 허용된 속성만 남긴다. OTEL_RESOURCE_ATTRIBUTES 로 붙인 임의의 속성은 넘기지 않는다."""
    attributes = resource.get("attributes") if isinstance(resource, dict) else None
    return {"attributes": clean_attributes(attributes, RESOURCE_ALLOWED)}


def clean_scope(scope):
    out = {}
    for key in ("name", "version"):
        if isinstance(scope, dict) and isinstance(scope.get(key), str):
            out[key] = scope[key][:VALUE_MAX]
    return out


def session_of(attributes):
    for attr in attributes or []:
        if isinstance(attr, dict) and attr.get("key") == "session.id":
            sid = (attr.get("value") or {}).get("stringValue")
            return sid if isinstance(sid, str) and SESSION_RX.match(sid) else ""
    return ""


def clean_record(record):
    """로그 레코드에서 시각·본문(이벤트 이름)·허용된 속성만 남긴다."""
    out = {k: record[k] for k in ("timeUnixNano", "observedTimeUnixNano", "severityNumber", "severityText")
           if k in record}
    body = record.get("body")
    if isinstance(body, dict) and isinstance(body.get("stringValue"), str):
        out["body"] = {"stringValue": body["stringValue"][:200]}
    out["attributes"] = clean_attributes(record.get("attributes"))
    return out


def split_logs(body, is_registered):
    """(지금 넘길 [(자원, scope, 레코드)], 쥐고 있을 {세션: [(자원, scope, 레코드)]}). 세션이 없는 레코드는 버린다."""
    now, hold = [], {}
    for rl in body.get("resourceLogs") or []:
        resource = clean_resource(rl.get("resource"))
        for sl in rl.get("scopeLogs") or []:
            scope = clean_scope(sl.get("scope"))
            for record in sl.get("logRecords") or []:
                if not isinstance(record, dict):
                    continue
                sid = session_of(record.get("attributes"))
                if not sid:
                    continue
                item = (resource, scope, clean_record(record))
                if is_registered(sid):
                    now.append(item)
                else:
                    hold.setdefault(sid, []).append(item)
    return now, hold


def logs_body(items):
    """[(자원, scope, 레코드)] 를 OTLP 로그 본문으로 묶는다. 자원·scope 가 같은 것끼리 모은다."""
    groups = {}
    for resource, scope, record in items:
        key = (json.dumps(resource, sort_keys=True), json.dumps(scope, sort_keys=True))
        groups.setdefault(key, (resource, scope, []))[2].append(record)
    by_resource = {}
    for (rkey, _skey), (resource, scope, records) in groups.items():
        by_resource.setdefault(rkey, (resource, []))[1].append({"scope": scope, "logRecords": records})
    return {"resourceLogs": [{"resource": resource, "scopeLogs": scopes} for resource, scopes in by_resource.values()]}


def clean_metrics(body, is_registered):
    """등록된 세션의 데이터 점만, 허용된 속성만 남긴 OTLP 지표 본문. 남는 것이 없으면 None."""
    resources = []
    for rm in body.get("resourceMetrics") or []:
        scopes = []
        for sm in rm.get("scopeMetrics") or []:
            metrics = []
            for metric in sm.get("metrics") or []:
                kind = next((k for k in METRIC_KINDS if isinstance(metric.get(k), dict)), None)
                if not kind:
                    continue
                points = []
                for point in metric[kind].get("dataPoints") or []:
                    if isinstance(point, dict) and is_registered(session_of(point.get("attributes"))):
                        # 골라 담는다 — 통째로 복사하면 exemplar 의 속성처럼 허용 목록을 거치지 않는 자리가 남는다
                        kept = {k: point[k] for k in POINT_FIELDS if k in point}
                        kept["attributes"] = clean_attributes(point.get("attributes"))
                        points.append(kept)
                if points:
                    out = {k: str(metric[k])[:VALUE_MAX] for k in METRIC_FIELDS if isinstance(metric.get(k), str)}
                    out[kind] = {**{k: metric[kind][k] for k in KIND_FIELDS if k in metric[kind]}, "dataPoints": points}
                    metrics.append(out)
            if metrics:
                scopes.append({"scope": clean_scope(sm.get("scope")), "metrics": metrics})
        if scopes:
            resources.append({"resource": clean_resource(rm.get("resource")), "scopeMetrics": scopes})
    return {"resourceMetrics": resources} if resources else None


# ── 서버 ─────────────────────────────────────────────────────────

class _Server(ThreadingHTTPServer):
    """같은 포트에 둘이 뜨지 못하게 한다.

    기본값(주소 재사용)이면 Windows 에서는 이미 듣고 있는 포트에 또 바인드가 된다(실측). 그러면 중계기가
    둘이 되어, 옛 설정을 쥔 하나가 내려가지 않은 채 계속 넘길 수 있다.

    Windows 밖에서는 주소 재사용을 켠다. 거기서는 그 옵션이 있어도 듣고 있는 포트에 또 바인드되지 않고,
    끄면 방금 내린 중계기의 포트를 한동안(TIME_WAIT) 다시 잡지 못한다. 그러면 옛 버전의 중계기를 내리고
    새로 띄우는 일이 실패한다(Linux CI 실측).
    """
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


class Relay:
    def __init__(self, base, cfg, version=""):
        self.base, self.cfg, self.version = Path(base), cfg, version
        self.token = secrets.token_hex(16)
        self.hold_seconds = float(cfg.get("hold_seconds") or HOLD_SECONDS)
        self.idle_seconds = float(cfg.get("idle_seconds") or IDLE_SECONDS)
        self.pending = {}          # 세션 → [(쥔 시각, 자원, scope, 레코드)]
        self.lock = threading.Lock()
        self.last = time.time()
        self.server = None

    def is_registered(self, sid):
        return bool(sid) and (self.base / "state" / ("session-%s.json" % sid)).is_file()

    def forward(self, path, body):
        # 수집기 주소와 헤더는 넘길 때마다 설정 파일에서 읽는다. 다시 켜서 주소가 바뀌었는데 이 중계기가
        # 내려가지 않은 경우에도 옛 수집기로 옛 토큰을 보내지 않는다. 설정이 없어졌으면(끄기) 넘기지 않는다
        cfg = load_config(self.base)
        if not cfg:
            return
        headers = {"Content-Type": "application/json"}
        given = cfg.get("headers")
        if isinstance(given, dict):
            headers.update({str(k): str(v) for k, v in given.items()})
        req = urllib.request.Request(str(cfg["endpoint"]).rstrip("/") + path,
                                     data=json.dumps(body).encode("utf-8"), headers=headers)
        try:
            urllib.request.urlopen(req, timeout=FORWARD_TIMEOUT).read()
        except Exception:  # noqa: BLE001 — 수집기에 닿지 못한 묶음은 버린다 (스펙 0171 하지 않는 것)
            pass

    def on_logs(self, body):
        now, hold = split_logs(body, self.is_registered)
        stamp = time.time()
        with self.lock:
            total = sum(len(v) for v in self.pending.values())
            for sid, items in hold.items():
                queue = self.pending.setdefault(sid, [])
                for item in items:
                    if len(queue) >= PENDING_PER_SESSION or total >= PENDING_TOTAL:
                        break
                    queue.append((stamp,) + item)
                    total += 1
        if now:
            self.forward("/v1/logs", logs_body(now))

    def on_metrics(self, body):
        cleaned = clean_metrics(body, self.is_registered)
        if cleaned:
            self.forward("/v1/metrics", cleaned)

    def sweep(self):
        """쥐고 있던 것 가운데 세션이 등록된 것은 넘기고, 시간이 지난 것은 버린다."""
        ready = []
        limit = time.time() - self.hold_seconds
        with self.lock:
            for sid in list(self.pending):
                if self.is_registered(sid):
                    ready.extend(item[1:] for item in self.pending.pop(sid))
                else:
                    kept = [item for item in self.pending[sid] if item[0] >= limit]
                    if kept:
                        self.pending[sid] = kept
                    else:
                        del self.pending[sid]
        if ready:
            self.forward("/v1/logs", logs_body(ready))

    def watch(self):
        while True:
            time.sleep(0.5)
            try:
                self.sweep()
            except Exception:  # noqa: BLE001
                pass
            if time.time() - self.last > self.idle_seconds:
                self.stop()
                return
            # 설정이 지워졌다(끄기) — 내리라는 요청이 닿지 못했어도 스스로 끝난다
            if not config_path(self.base).is_file():
                self.stop()
                return

    def stop(self):
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def serve(self):
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/health":
                    self._reply({HEALTH_MARK: True, "version": relay.version, "pid": os.getpid()})
                else:
                    self.send_error(404)

            def do_POST(self):
                if self.path == "/shutdown":
                    # 표지를 아는 쪽만 내릴 수 있다 — 웹 페이지가 루프백으로 요청을 보내 중계기를 내리는 것을 막는다
                    if self.headers.get(TOKEN_HEADER) != relay.token:
                        self.send_error(403)
                        return
                    self._reply({"stopping": True})
                    relay.stop()
                    return
                relay.last = time.time()
                try:
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                except (OSError, ValueError):
                    raw = b""
                # 걸러 낸 결과와 무관하게 먼저 성공으로 답한다 — 내보내기를 늦추지 않는다.
                # 보낸 쪽이 응답 전에 연결을 끊어도 이미 받은 기록은 처리한다
                try:
                    self._reply({})
                except OSError:
                    pass
                try:
                    body = json.loads(raw.decode("utf-8"))
                    if self.path == "/v1/logs":
                        relay.on_logs(body)
                    elif self.path == "/v1/metrics":
                        relay.on_metrics(body)
                except Exception:  # noqa: BLE001 — 깨진 요청 하나가 중계기를 죽이지 않는다
                    pass

            def log_message(self, *args):
                pass

        try:
            self.server = _Server((HOST, port_of(self.cfg)), Handler)
        except OSError:
            return False   # 포트를 누가 쓰고 있다 — 이미 뜬 중계기이거나 다른 프로그램이다
        self.server.daemon_threads = True
        try:
            token_path(self.base).write_text(self.token, encoding="utf-8")
        except OSError:
            pass
        threading.Thread(target=self.watch, daemon=True).start()
        self.server.serve_forever()
        self.server.server_close()
        return True


def run(base, version=""):
    """중계기를 이 프로세스에서 돌린다. 설정이 없으면 돌지 않는다."""
    cfg = load_config(base)
    if cfg:
        Relay(base, cfg, version).serve()


# ── 바깥에서 부르는 것 ────────────────────────────────────────────

def health(cfg):
    """(상태, 응답). 상태는 "relay"(중계기가 답했다) · "other"(다른 프로그램이 답했다) · "down"."""
    try:
        with urllib.request.urlopen(local_url(cfg) + "/health", timeout=HEALTH_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return ("relay", data) if isinstance(data, dict) and data.get(HEALTH_MARK) else ("other", None)
    except urllib.error.HTTPError:
        return "other", None
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
        return "down", None
    except ValueError:
        return "other", None


def _version_key(text):
    return tuple(int(n) for n in re.findall(r"\d+", str(text or ""))[:4])


def ensure(cfg, main_py, base, version=""):
    """중계기가 없으면 부모와 끊어진 프로세스로 띄운다. 띄운 뒤 기다리지 않는다 — 훅을 막지 않는다.

    그 포트에서 다른 프로그램이 답하면 띄우지 않는다. 떠 있는 중계기가 이 엔진보다 옛 버전이면 내리고 다시
    띄운다 — 중계기는 처음 띄운 저장소의 엔진으로 돌아서, 그대로 두면 옛 허용 목록이 계속 쓰인다. 새 버전이
    떠 있으면 건드리지 않는다(저장소마다 번갈아 내리고 띄우는 일이 없게). 띄웠으면 True.
    """
    state, data = health(cfg)
    if state == "other":
        return False
    if state == "relay":
        if not version or _version_key((data or {}).get("version")) >= _version_key(version):
            return False
        if not shutdown(cfg, base):
            return False
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED_PROCESS · NEW_PROCESS_GROUP · NO_WINDOW
    else:
        kw["start_new_session"] = True
    # 작업 디렉토리는 사용자 폴더다. 훅의 작업 디렉토리(저장소)를 물려받으면 Windows 에서 그 저장소·워크트리를
    # 중계기가 떠 있는 동안 지울 수 없다
    # 띄우는 쪽이 본 설정 폴더를 그대로 넘긴다 — 중계기가 다른 폴더의 설정·상태를 읽으면 엉뚱한 세션을 판정한다
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(Path(base).parent)}
    subprocess.Popen([sys.executable, str(main_py), "telemetry", "relay"], cwd=str(base), env=env, **kw)
    return True


def shutdown(cfg, base):
    """떠 있는 중계기를 내린다. 내렸으면 True."""
    if health(cfg)[0] != "relay":
        return False
    try:
        token = token_path(base).read_text(encoding="utf-8").strip()
        req = urllib.request.Request(local_url(cfg) + "/shutdown", data=b"", method="POST", headers={TOKEN_HEADER: token})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:  # noqa: BLE001
        return False
    for _ in range(40):
        if health(cfg)[0] == "down":
            return True
        time.sleep(0.05)
    return False
