"""시퀀스다이어그램 — 확정 흐름의 Mermaid 생성·후보 제안·문법 검사·가독성 점검 (스펙 0047·0049).

다이어그램의 화살표는 전부 백엔드 분석의 호출 체인에서 온다. 흐름 정의(flows.json)는 어떤 화면과
API 를 한 흐름으로 묶을지와 정책 Note(근거 위치 필수)만 정하고, 호출 관계를 지어 넣는 자리가 없다.

기준 예시(골든)는 `.claude/skills/dev-docs/references/sequence-golden.mmd` 다. 그 구조를 따른다:
autonumber, 영역별 box, 실선 요청·점선 응답, API·서비스 활성화, 정책 Note, alt 정상/else 예외.
체인은 그대로 그리지 않고 줄인다. private·보조 컴포넌트(어댑터·저장소·잠금)는 서비스에 흡수하고
Mapper 는 서비스 → DB 화살표 하나로, Feign 은 대상 내부 API 의 명칭으로 적는다.
"""

import re
from pathlib import Path

from commands.naming_candidates import tokens
from core.devdocs.model import CONFIRMED, INFERRED

BLOCK_OPEN = ("alt", "opt", "loop", "par", "rect", "critical", "break")
BLOCK_MID = ("else", "and", "option")
ARROW = re.compile(r"^\s*([A-Za-z]\w*)\s*(-->>|->>|--\)|-\)|-->|->|--x|-x)\s*([+-]?)([A-Za-z]\w*)\s*:\s*(.*)$")

# 영역 — 순서가 곧 좌→우 배치다. 색은 HTML 디자인 시스템의 밝은 테마 값이고 뷰어가 어두운 테마에서 바꿔 그린다
AREAS = (("user", None, None), ("fe", "Frontend", "rgb(235,245,255)"), ("be", "Backend", "rgb(237,250,243)"),
         ("db", "Storage", "rgb(243,243,240)"), ("ext", "External", "rgb(245,238,252)"))
# Redis 연산 → 문구. 모르는 연산은 이름 그대로 둔다 (지어내지 않는다)
REDIS_OP = {"set": "저장", "setIfAbsent": "없을 때만 저장(잠금)", "setIfPresent": "있을 때만 갱신", "get": "조회", "getAndDelete": "조회 후 삭제",
            "multiGet": "조회", "delete": "삭제", "unlink": "삭제", "increment": "증가", "decrement": "감소", "expire": "만료 설정",
            "hasKey": "존재 확인", "members": "목록 조회", "add": "추가", "remove": "제거", "put": "저장", "putAll": "저장",
            "entries": "조회", "execute": "스크립트 실행(원자 처리)", "keys": "키 조회", "size": "건수 조회",
            "getExpire": "남은 만료 시간 조회", "persist": "만료 해제", "expireAt": "만료 시각 설정", "rightPush": "추가", "leftPush": "추가",
            "range": "목록 조회", "increment ": "증가"}
OP_KO = {"SELECT": "조회", "INSERT": "등록", "UPDATE": "수정", "DELETE": "삭제", "MERGE": "저장", "REPLACE": "저장"}
ROLE_SUFFIX = ("ServiceImpl", "Service", "Controller", "Facade", "UseCase", "Adapter", "Manager", "Handler")
MAX_ERRORS = 3          # 다이어그램에 그리는 예외 분기 수 — 나머지는 한 분기로 묶고 HTML 표에 전부 적는다
MSG_MAX = 36
NOTE_MAX = 40
VIEWS = ("technical", "business")
UNVERIFIED = "내부 구현 미확인"
_HTTP_WEIGHT = {409: 0, 423: 0, 403: 1, 401: 1, 404: 2, 400: 3}
SPLIT_AT = 30           # 기술 시퀀스 메시지가 이보다 많고 API 가 둘 이상이면 API 단계마다 나눠 그린다
_RANK = {"gateway": 0, "ctrl": 1, "comp": 2, "system": 2, "svc": 3, "db": 0, "redis": 1}
VIEW_LABEL = {"technical": "기술", "business": "비즈니스"}


def _label(s, n=120):
    s = re.sub(r"[;#\n\r]", lambda m: {";": ",", "#": "#35;"}.get(m.group(0), " "), str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "flow"


class _Builder:
    def __init__(self):
        self.parts, self.alias, self.lines, self.indent = [], {}, [], 1

    def p(self, key, label, area, actor=False, meta=None):
        if key not in self.alias:
            a = "P%d" % (len(self.alias) + 1)
            self.alias[key] = a
            self.parts.append({"alias": a, "label": _label(label, 40), "area": area, "actor": actor, "key": key,
                               **(meta or {})})
        return self.alias[key]

    def line(self, s):
        self.lines.append("    " * self.indent + s)

    def msg(self, src, arrow, dst, text):
        self.line("%s%s%s: %s" % (src, arrow, dst, _label(text, MSG_MAX)))

    def note(self, over, text):
        self.line("Note over %s: %s" % (",".join(over), _label(text, NOTE_MAX)))

    def open(self, kw, text=""):
        self.line(("%s %s" % (kw, _label(text, MSG_MAX))).rstrip())
        self.indent += 1

    def mid(self, kw, text=""):
        self.indent -= 1
        self.open(kw, text)

    def close(self):
        self.indent -= 1
        self.line("end")

    def text(self, title):
        head = ["sequenceDiagram", "    title %s" % _label(title), "    autonumber"]
        for area, name, color in AREAS:
            # 영역 안에서는 호출 깊이 순서다: 게이트웨이 → API → 서비스 → 다른 서비스
            ps = sorted((p for p in self.parts if p["area"] == area), key=lambda p: _RANK.get(p["key"].split(":")[0], 9))
            # 영역에 참여자가 하나뿐이면 묶지 않는다(전체가 셋 이하인 그림의 Frontend·Backend 포함) — 상자가 오히려 읽기를 방해한다
            # 저장소는 하나여도 Storage 로 묶는다 — DB·Redis 의 소유 서비스를 영역 이름과 함께 읽게 하려는 것이다
            boxed = bool(ps) and bool(name) and (len(ps) > 1 or area == "db" or (area == "fe" and len(self.parts) > 3)
                                                  or (area == "be" and len(self.parts) > 3))
            if boxed:
                head.append("    box %s %s" % (color, name))
            for p in ps:
                head.append("%s%s %s as %s" % ("        " if boxed else "    ", "actor" if p["actor"] else "participant",
                                               p["alias"], p["label"]))
            if boxed:
                head.append("    end")
        return "\n".join(head + self.lines) + "\n"


# ── 체인 → 사건 ─────────────────────────────────────────────────────
def _events(nodes, owner, out, loop=False, service=None, follow=None, depth=0):
    """호출 트리를 의미 있는 사건(DB·Redis·서비스 간·외부·예외)의 순서로 편다. private·보조 컴포넌트 호출 자체는 버린다.

    follow 가 있으면 서비스 간 호출의 대상 내부 API 를 찾아 그 체인도 편다(remote). 대상의 DB·Redis 는 대상 서비스 소유다.
    """
    for n in nodes:
        k = n["kind"]
        lp = loop or bool(n.get("loop"))
        if k == "throw":
            out.append({"k": "err", "name": n["error"], "ec": n.get("errorCode") or {}, "file": n.get("file"), "line": n.get("line")})
        elif k == "mapper":
            if n.get("tables"):
                out.append({"k": "db", "op": (n.get("op") or "SQL").upper(), "tables": list(n["tables"]), "owner": owner, "loop": lp,
                            "service": service, "evidence": n.get("sqlEvidence"),
                            "methods": ["%s.%s" % (n["type"], n["method"])]})
        elif k == "redis":
            out.append({"k": "redis", "op": n["method"], "subject": n["type"], "ttl": n.get("ttl"), "owner": owner, "loop": lp,
                        "async": bool(n.get("async")), "service": service,
                        "evidence": {"file": n.get("file"), "line": n.get("line")}})
        elif k == "feign":
            tgt = n.get("target") or {}
            e = {"k": "feign", "target": tgt, "type": n["type"], "method": n["method"], "async": bool(n.get("async")),
                 "owner": owner, "loop": lp, "service": service, "remote": None, "remoteApi": None,
                 "remoteReason": None}
            if follow is not None and depth >= 1:
                e["remoteReason"] = "depth"     # 한 단계만 따라간다 — 대상 코드가 없는 것이 아니다
            elif follow is not None:
                ra = follow(tgt)
                if ra is None:
                    e["remoteReason"] = "notfound"
                else:
                    e["remoteApi"] = ra["id"]
                    e["remote"] = _compress([x for x in _events(ra["chain"], "svc:" + ra["service"], [], False, ra["service"],
                                                                 follow, depth + 1) if x["k"] != "err"])
            out.append(e)
        elif k == "external":
            out.append({"k": "ext", "type": n["type"], "method": n["method"], "async": bool(n.get("async")), "owner": owner, "loop": lp,
                        "service": service})
        elif k in ("component", "private"):
            _events(n.get("children") or [], owner, out, lp, service, follow, depth)
    return out


def _significant(n):
    if n["kind"] in ("mapper", "feign", "external", "throw", "redis"):
        return n["kind"] != "mapper" or bool(n.get("tables"))
    return any(_significant(c) for c in n.get("children") or [])


class Context:
    """다이어그램 문구의 재료 — 명칭 추정기·테이블 논리명·API 색인·근거 확인 루트."""

    def __init__(self, namer=None, tables=(), apis=(), project="", be=None, fe=None):
        self.namer = namer
        self.logical = {t["name"]: re.sub(r"\s*\(.*\)$", "", t.get("logical") or "") or t["name"] for t in tables}
        self.by_route = {(a["service"], a["method"], _norm(a["path"])): a for a in apis}
        self.services = {a["service"] for a in apis}
        self.project = project or "서비스"
        self.be, self.fe = (Path(be) if be else None), (Path(fe) if fe else None)

    def ko(self, ident):
        """식별자 → 한국어 낱말 (용어사전·테이블 논리명). 풀지 못한 낱말은 원어로 남는다."""
        if self.namer is None:
            return ident
        return " ".join(w for w in self.namer._word(tokens(ident)) if w)

    def role(self, cls, kind):
        base = cls
        for suf in ROLE_SUFFIX:
            if base.endswith(suf) and len(base) > len(suf):
                base = base[:-len(suf)]
                break
        return "%s %s" % (self.ko(base), kind)

    def phrase(self, method):
        if self.namer is None:
            return method
        return self.namer.name({"id": "\0", "handler": method})[0] or method

    def tables_text(self, tables):
        names = list(dict.fromkeys(self.logical.get(t, t) for t in tables))
        return "·".join(names) if len(names) <= 2 else "%s·%s 외 %d건" % (names[0], names[1], len(names) - 2)

    def feign_named(self, tgt):
        return (tgt.get("service"), tgt.get("method"), _norm(tgt.get("path"))) in self.by_route

    def remote(self, tgt):
        """서비스 간 호출의 대상 내부 API — 같은 저장소에 그 서비스 코드가 있을 때만."""
        return self.by_route.get((tgt.get("service"), tgt.get("method"), _norm(tgt.get("path"))))

    def known_service(self, svc):
        return svc in self.services

    def redis_text(self, e):
        """Redis 접근 문구 — 저장 클래스 이름(역할)과 연산, 코드에서 읽은 TTL 만."""
        base = re.sub(r"^Redis", "", e["subject"])
        base = re.sub(r"(Store|Repository|Cache|Service)$", "", base) or e["subject"]
        op = REDIS_OP.get(e["op"], e["op"])
        return "%s %s%s" % (self.ko(base), op, (" (TTL %s)" % e["ttl"]) if e.get("ttl") else "")

    def feign_title(self, tgt):
        a = self.by_route.get((tgt.get("service"), tgt.get("method"), _norm(tgt.get("path"))))
        return (a or {}).get("title") or "%s %s" % (tgt.get("method") or "", tgt.get("path") or "")


def _norm(p):
    return re.sub(r"\{[^}]+\}", "{}", p or "")


def _compress(events):
    """같은 대상 재호출을 지우고, 이어지는 같은 동작의 DB 접근을 한 화살표로 합친다."""
    out, seen = [], set()
    for e in events:
        if e["k"] == "err":
            out.append(e)
            continue
        if e["k"] == "db":
            key = ("db", e["owner"], e["op"], tuple(e["tables"]), tuple(e.get("methods") or ()))
        elif e["k"] == "feign":
            key = ("feign", e["owner"], e["target"].get("method"), e["target"].get("path") or e["method"])
        elif e["k"] == "redis":
            key = ("redis", e["owner"], e["subject"], e["op"])
        else:
            key = ("ext", e["owner"], e["type"], e["method"])
        if key in seen:
            continue
        seen.add(key)
        prev = out[-1] if out else None
        if e["k"] == "db" and prev and prev["k"] == "db" and prev["owner"] == e["owner"] and prev["op"] == e["op"] \
                and prev["loop"] == e["loop"]:
            prev["tables"] = list(dict.fromkeys(prev["tables"] + e["tables"]))
            prev["methods"] = list(dict.fromkeys((prev.get("methods") or []) + (e.get("methods") or [])))
            continue
        out.append(dict(e))
    return out


def _errors(events):
    """예외 분기 — 코드가 확인된 업무 오류를 앞에, 같은 코드는 한 번만."""
    seen, out = set(), []
    for e in events:
        if e["k"] != "err":
            continue
        key = e["ec"].get("code") or e["name"]
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    # 업무상 중요한 거절(상태 충돌·제한 초과 409/423, 권한 403/401, 없음 404)을 입력 검증(400)보다 먼저 그린다
    out.sort(key=lambda e: (0 if e["ec"].get("code") else 1, _HTTP_WEIGHT.get(e["ec"].get("httpStatus"), 4)))
    return out


def _is_write(e):
    if e["k"] == "db":
        return e["op"] != "SELECT"
    if e["k"] == "feign":
        return (e["target"].get("method") or "GET") != "GET"
    return e["k"] == "ext"


def _err_text(e):
    return e["ec"].get("message") or "%s (코드 미확인)" % e["name"]


def _actor_label(a):
    auth = a["auth"]
    if auth.get("adminMenu") or any("ADMIN" in r.upper() for r in auth.get("roles") or []) or "/admin/" in a["path"]:
        return "관리자"
    if auth.get("authenticated") is False:
        return "사용자"
    return "회원" if auth.get("roles") else "사용자"


def _split(events):
    """마지막 예외 지점에서 나눈다. 그 뒤의 호출은 모든 검사를 통과했을 때만 일어나므로 alt 정상 분기에 넣는다."""
    last = max((i for i, e in enumerate(events) if e["k"] == "err"), default=-1)
    return ([e for e in events[:last + 1] if e["k"] != "err"], [e for e in events[last + 1:] if e["k"] != "err"],
            _errors(events))


# ── 정책 Note ──────────────────────────────────────────────────────
def check_notes(flow, ctx):
    """흐름 정의의 Note 를 근거 위치로 확인한다. 반환: (쓸 Note 목록, 오류 목록)."""
    good, errs = [], []
    for i, n in enumerate(flow.get("notes") or []):
        text, ev = (n.get("text") or "").strip(), (n.get("evidence") or "").strip()
        m = re.match(r"^(fe:)?(.+?):(\d+)$", ev)
        if not text or not m:
            errs.append("Note %d: 문구와 근거 위치(경로:줄)가 있어야 한다. 근거 없는 정책은 그리지 않는다" % (i + 1))
            continue
        root = ctx.fe if m.group(1) else ctx.be
        p = (root / m.group(2)) if root else None
        if p is None or not p.is_file():
            errs.append("Note %d: 근거 파일이 없다: %s" % (i + 1, ev))
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").split("\n")
        ln = int(m.group(3))
        if not 1 <= ln <= len(lines):
            errs.append("Note %d: 근거 줄이 파일 범위 밖이다: %s" % (i + 1, ev))
            continue
        q = (n.get("quote") or "").strip()
        if q and q not in "\n".join(lines[max(0, ln - 4):ln + 3]):
            errs.append("Note %d: 근거 줄 근처(±3줄)에 인용 문구가 없다: %s" % (i + 1, ev))
            continue
        good.append({"text": text, "evidence": {"file": ("fe:" if m.group(1) else "") + m.group(2), "line": ln},
                     "over": n.get("over") or "svc", "api": n.get("api"), "quote": q or None})
    return good, errs


# ── 기술 시퀀스 ─────────────────────────────────────────────────────
def _segments(flow, apis_by_id, screens_by_id):
    """흐름 단계 → [(화면 또는 None, API)] 와 오류. 화면 단계는 뒤따르는 API 들의 호출자다."""
    segs, errs, screen = [], [], None
    for step in flow.get("steps", []):
        if step in screens_by_id:
            screen = screens_by_id[step]
            continue
        a = apis_by_id.get(step)
        if a is None:
            errs.append("정의된 단계가 구현에 없다: %s" % step)
            continue
        segs.append((screen, a))
    return segs, errs


def _api_parts(a, ctx=None):
    """API 한 건의 참여자 후보와 사건. 최상위 컴포넌트 중 의미 있는 호출이 있는 것만 참여자가 된다."""
    owners, events = [], []
    follow = ctx.remote if ctx is not None else None
    svc = a["service"]
    for n in a["chain"]:
        if n["kind"] == "component" and _significant(n):
            key = "comp:" + n["type"]
            if key not in [k for k, _ in owners]:
                owners.append((key, n))
            _events(n.get("children") or [], key, events, bool(n.get("loop")), svc, follow)
        elif n["kind"] in ("component", "private"):
            _events(n.get("children") or [], "api", events, bool(n.get("loop")), svc, follow)
        else:
            _events([n], "api", events, False, svc, follow)
    return owners, _compress(events)


def render_technical(flow, segs, ctx, has_gateway, notes, part=None):
    b = _Builder()
    said = set()
    info = {"participants": b.parts, "errors": [], "results": [], "writes": []}
    user = b.p("user", _actor_label(segs[0][1]), "user", actor=True)
    for screen, a in segs:
        caller, gw = user, None
        title = a.get("title") or a["name"]
        if screen is not None:
            caller = b.p("screen:" + screen["app"], "%s 화면" % screen["app"], "fe",
                         meta={"cls": screen.get("file") or screen["id"], "evidence": screen.get("evidence")})
            b.msg(user, "->>", caller, title)
        api = b.p("ctrl:" + a["controller"], ctx.role(a["controller"], "API"), "be",
                  meta={"cls": "%s (%s)" % (a["controller"], a["service"]), "evidence": a["evidence"]})
        owners, events = _api_parts(a, ctx)
        if has_gateway and not a["internal"]:
            gw = b.p("gateway", "API 게이트웨이", "be", meta={"cls": "api-gateway", "evidence": (a["auth"].get("evidence") or [None])[0]})
            b.msg(caller, "->>", gw, "%s %s" % (a["method"], a["path"]))
            roles = a["auth"].get("roles") or []
            auth = "공개 경로" if a["auth"].get("authenticated") is False else \
                ("인증 · 역할 %s" % "/".join(roles) if roles else "인증 필요")
            if auth not in said:    # 한 흐름에서 같은 게이트웨이 조건을 API 마다 되풀이하지 않는다
                said.add(auth)
                b.note([gw], auth)
            b.msg(gw, "->>+", api, "%s 로 전달" % (a["auth"].get("route") or a["service"]))
        else:
            b.msg(caller, "->>+", api, "%s %s" % (a["method"], a["path"]))
        if a["auth"].get("adminMenu"):
            b.note([api], "메뉴 권한 %s %s" % (a["auth"]["adminMenu"], "/".join(a["auth"]["adminActions"])))
        alias = {"api": api}
        for key, n in owners:
            alias[key] = b.p(key, ctx.role(n["type"], "서비스"), "be",
                             meta={"cls": n["type"], "evidence": {"file": n.get("file"), "line": n.get("defLine")}})
        main = alias[owners[0][0]] if owners else api
        if owners:
            b.msg(api, "->>+", main, title)
        if a.get("transactional") or (owners and owners[0][1].get("transactional")):
            b.note([main], "한 트랜잭션으로 처리")
        pre, post, errs = _split(events)

        def emit(evs):
            i = 0
            while i < len(evs):
                j = i + 1
                if evs[i]["loop"]:
                    while j < len(evs) and evs[j]["loop"]:
                        j += 1
                    b.open("loop", "반복 처리")
                for e in evs[i:j]:
                    _emit_event(b, e, alias.get(e["owner"], main), a, ctx, info)
                if evs[i]["loop"]:
                    b.close()
                i = j

        emit(pre)
        for n in notes:
            if n.get("api") in (None, a["id"]):
                over = {"api": api, "gw": b.alias.get("gateway", api), "db": b.alias.get("db:" + a["service"], main)}
                b.note([over.get(n["over"], main)], n["text"])
        resp = "200 %s" % (a["response"].get("item") or "빈 응답")
        done = "%s 완료" % title
        if errs:
            b.open("alt", "정상 처리")
        emit(post)
        if owners:
            b.msg(main, "-->>", api, done)
        _reply(b, api, gw, caller, resp, resp.split(" ")[0] + " 응답 전달")
        if caller != user:
            b.msg(caller, "-->>", user, done)
        info["results"].append({"api": a["id"], "text": done, "response": resp})
        shown = errs[:MAX_ERRORS]
        for e in shown:
            b.mid("else", _err_text(e))
            if owners:
                b.msg(main, "-->>", api, "오류 %s" % (e["ec"].get("code") or e["name"]))
            st = e["ec"].get("httpStatus") or ""
            _reply(b, api, gw, caller, "%s 오류 응답" % st, "%s 오류 전달" % st)
            if caller != user:
                b.msg(caller, "-->>", user, "오류 안내")
        if len(errs) > MAX_ERRORS:
            b.mid("else", "그 밖의 오류 %d건" % (len(errs) - MAX_ERRORS))
            _reply(b, api, gw, caller, "오류 응답 (예외 표 참조)", "오류 전달")
        if errs:
            b.close()
        info["errors"] += [{"api": a["id"], "name": e["name"], "code": e["ec"].get("code"), "httpStatus": e["ec"].get("httpStatus"),
                            "message": e["ec"].get("message"), "shown": e in shown,
                            "evidence": {"file": e.get("file"), "line": e.get("line")}} for e in errs]
        if owners:
            b.line("deactivate %s" % main)
        b.line("deactivate %s" % api)
    title = "%s · 기술" % (flow.get("name") or flow.get("id"))
    if part:
        title += " %d/%d (%s)" % (part[0], part[1], segs[0][1].get("title") or segs[0][1]["name"])
    return b.text(title), info


def _reply(b, api, gw, caller, text, relay):
    """응답 경로 — 게이트웨이를 거친 요청은 응답도 게이트웨이를 거쳐 돌아간다 (스펙 0051)."""
    if gw is None:
        b.msg(api, "-->>", caller, text)
        return
    b.msg(api, "-->>", gw, text)
    b.msg(gw, "-->>", caller, relay.strip())


def _emit_event(b, e, src, a, ctx, info):
    arrow = "-)" if e.get("async") else "->>"
    svc = e.get("service") or a["service"]
    if e["k"] == "redis":
        rd = b.p("redis:" + svc, "%s Redis" % svc, "db", meta={"cls": "Redis (%s)" % svc, "evidence": e.get("evidence")})
        b.msg(src, arrow, rd, ctx.redis_text(e))
        info.setdefault("storage", []).append({"api": a["id"], "service": svc, "store": "%s Redis" % svc, "op": e["op"],
                                               "target": e["subject"], "detail": ctx.redis_text(e), "ttl": e.get("ttl"),
                                               "evidence": e.get("evidence")})
        if e["op"] not in ("get", "multiGet", "hasKey", "members", "entries", "keys", "size"):
            info["writes"].append({"api": a["id"], "op": "REDIS", "tables": [], "text": ctx.redis_text(e)})
        return
    if e["k"] == "db":
        db = b.p("db:" + svc, "%s DB" % svc, "db", meta={"cls": ", ".join(e["tables"]), "evidence": e.get("evidence")})
        ms = e.get("methods") or []
        b.msg(src, arrow, db, "%s %s%s" % (ctx.tables_text(e["tables"]), OP_KO.get(e["op"], "처리"),
                                           (" (%d건)" % len(ms)) if len(ms) > 1 else ""))
        info.setdefault("storage", []).append({"api": a["id"], "service": svc, "store": "%s DB" % svc, "op": e["op"],
                                               "target": ", ".join(e["tables"]), "detail": ", ".join(ms), "ttl": None,
                                               "evidence": e.get("evidence")})
        if e["op"] != "SELECT":
            info["writes"].append({"api": a["id"], "op": e["op"], "tables": e["tables"]})
    elif e["k"] == "feign":
        tgt = e["target"]
        svc = tgt.get("service") or e["type"]
        other = b.p("svc:" + svc, svc, "be", meta={"cls": e["type"], "evidence": tgt.get("evidence")})
        title, named = ctx.feign_title(tgt), ctx.feign_named(tgt)
        sync = not e.get("async")
        b.msg(src, "->>+" if sync else arrow, other, title)
        if e.get("remote") is not None:
            # 대상 서비스 내부 — 그 서비스의 DB·Redis 접근을 대상 참여자에서 그린다 (스펙 0051)
            for x in e["remote"]:
                _emit_event(b, x, other, a, ctx, info)
        elif e.get("remoteReason") == "notfound" or not ctx.known_service(svc):
            b.note([other], UNVERIFIED)
        get = (tgt.get("method") or "GET") == "GET"
        if sync:
            b.msg(other, "-->>-", src, ("%s 결과" % title if named else "조회 결과") if get else ("%s 완료" % title if named else "처리 완료"))
        if not get:
            info["writes"].append({"api": a["id"], "op": "CALL", "tables": [], "text": title})
    elif e["k"] == "ext":
        ext = b.p("ext:" + e["type"], "%s (외부)" % (re.sub(r"(Client|Api|Adapter)$", "", e["type"]) or e["type"]), "ext",
                  meta={"cls": e["type"]})
        b.msg(src, arrow, ext, ctx.phrase(e["method"]))


# ── 비즈니스 시퀀스 ───────────────────────────────────────────────────
def render_business(flow, segs, ctx, notes):
    """업무 주체·시스템·외부만. 구현 계층은 접고 상태 변경과 결과만 남긴다."""
    b = _Builder()
    user = b.p("user", _actor_label(segs[0][1]), "user", actor=True)
    sys_ = b.p("system", "%s 시스템" % ctx.project, "be", meta={"cls": ", ".join(sorted({a["service"] for _, a in segs}))})
    for _, a in segs:
        _, events = _api_parts(a, ctx)
        title = a.get("title") or a["name"]
        b.msg(user, "->>+", sys_, title)
        if a["auth"].get("adminMenu"):
            b.note([sys_], "메뉴 권한 %s" % a["auth"]["adminMenu"])
        elif a["auth"].get("authenticated") is False:
            b.note([sys_], "로그인 없이 이용")
        pre, post, errs = _split(events)
        for e in pre:
            if e["k"] == "ext":
                _biz_ext(b, sys_, e, ctx)
        for n in notes:
            if n.get("api") in (None, a["id"]):
                b.note([sys_], n["text"])
        if errs:
            b.open("alt", "정상 처리")
        by_op = {}
        for e in _flat(post):
            if e["k"] == "db" and e["op"] != "SELECT":
                by_op.setdefault(e["op"], []).extend(e["tables"])
        for op, ts in by_op.items():
            b.msg(sys_, "->>", sys_, "%s %s" % (ctx.tables_text(ts), OP_KO.get(op, "처리")))
        for e in post:
            if e["k"] == "feign" and (e["target"].get("method") or "GET") != "GET":
                b.msg(sys_, "-)" if e.get("async") else "->>", sys_, ctx.feign_title(e["target"]))
            elif e["k"] == "ext":
                _biz_ext(b, sys_, e, ctx)
        b.msg(sys_, "-->>", user, "%s 완료" % title)
        for e in errs[:MAX_ERRORS]:
            b.mid("else", _err_text(e))
            b.msg(sys_, "-->>", user, "%s 안내" % ("거절" if (e["ec"].get("httpStatus") or 0) in (403, 409) else "오류"))
        if len(errs) > MAX_ERRORS:
            b.mid("else", "그 밖의 오류 %d건" % (len(errs) - MAX_ERRORS))
            b.msg(sys_, "-->>", user, "오류 안내")
        if errs:
            b.close()
        b.line("deactivate %s" % sys_)
    return b.text("%s · 비즈니스" % (flow.get("name") or flow.get("id")))


def _biz_ext(b, sys_, e, ctx):
    ext = b.p("ext:" + e["type"], "%s (외부)" % (re.sub(r"(Client|Api|Adapter)$", "", e["type"]) or e["type"]), "ext")
    b.msg(sys_, "-)" if e.get("async") else "->>", ext, ctx.phrase(e["method"]))


def _flat(events):
    """서비스 간 호출의 대상 내부 사건까지 편 목록 — 비즈니스 시퀀스는 어느 서비스의 상태 변경이든 시스템의 변경으로 본다."""
    out = []
    for e in events:
        out.append(e)
        out += _flat(e.get("remote") or [])
    return out


def storage_report(segs, ctx, views):
    """저장소·서비스 간 추적 점검 (스펙 0051) — 코드에서 찾은 DB·Redis 접근이 기술 시퀀스에 그려졌는지, 서비스 간 호출의
    대상 내부를 따라갔는지. 대상 서비스 코드가 저장소에 없으면 그 호출의 내부는 NOT_VERIFIED 다."""
    evs = _flat([e for _, a in segs for e in _api_parts(a, ctx)[1]])
    tech = "\n".join(v for k, v in views.items() if k.startswith("technical"))
    db = [e for e in evs if e["k"] == "db"]
    rd = [e for e in evs if e["k"] == "redis"]
    feign = [e for e in evs if e["k"] == "feign"]
    followed = [e for e in feign if e.get("remote") is not None]
    unknown = sorted({"%s (%s.%s)" % (e["target"].get("service") or "?", e["type"], e["method"]) for e in feign
                      if e.get("remoteReason") == "notfound"})
    owners = sorted({"%s %s" % (e.get("service"), "DB" if e["k"] == "db" else "Redis") for e in db + rd})
    drawn = [o for o in owners if " as %s" % o in tech]
    verdict = "FAIL" if len(drawn) < len(owners) else ("NOT_VERIFIED" if unknown else "PASS")
    return {"db": len(db), "redis": len(rd), "storages": owners, "drawn": drawn, "feign": len(feign),
            "followed": len(followed), "unverifiedServices": unknown, "verdict": verdict}


def wants_business(segs):
    """비즈니스 시퀀스가 기술 시퀀스와 다른 정보를 주는가 — 상태 변경이나 예외가 있을 때만 만든다."""
    return any(e["k"] == "err" or _is_write(e) for _, a in segs for e in _api_parts(a)[1])


# ── 문법 검사 ─────────────────────────────────────────────────────
def validate(text):
    """내장 부분 문법 검사 — 생성기가 쓰는 문법만 안다. 반환: 오류 목록 (빈 목록이면 통과)."""
    errs = []
    lines = text.split("\n")
    if not lines or lines[0].strip() != "sequenceDiagram":
        return ["첫 줄이 sequenceDiagram 이 아니다"]
    declared, stack, active = set(), [], {}

    def act(p, d, n):
        active[p] = active.get(p, 0) + d
        if active[p] < 0:
            errs.append("%d행: 활성화되지 않은 %s 를 비활성화한다" % (n, p))
            active[p] = 0

    for n, raw in enumerate(lines[1:], 2):
        s = raw.strip()
        if not s or s.startswith("%%"):
            continue
        m = re.match(r"^(participant|actor)\s+([A-Za-z]\w*)(\s+as\s+(.+))?$", s)
        if m:
            if stack and stack[-1][0] != "box":
                errs.append("%d행: 참여자 선언이 블록 안에 있다" % n)
            declared.add(m.group(2))
            continue
        if s.startswith("title ") or s == "autonumber":
            continue
        kw = s.split()[0]
        if kw == "box":
            if stack:
                errs.append("%d행: box 는 최상위에만 둔다" % n)
            stack.append(("box", n))
            continue
        if kw in BLOCK_OPEN:
            stack.append((kw, n))
            continue
        if kw in BLOCK_MID:
            if not stack or stack[-1][0] == "box":
                errs.append("%d행: 블록 밖의 %s" % (n, kw))
            continue
        if s == "end":
            if not stack:
                errs.append("%d행: 짝 없는 end" % n)
            else:
                stack.pop()
            continue
        nm = re.match(r"^Note\s+(over|left of|right of)\s+([\w, ]+):\s*(.+)$", s)
        if nm:
            for p in [x.strip() for x in nm.group(2).split(",")]:
                if p not in declared:
                    errs.append("%d행: 선언하지 않은 참여자 %s" % (n, p))
            continue
        am = ARROW.match(s)
        if am:
            for p in (am.group(1), am.group(4)):
                if p not in declared:
                    errs.append("%d행: 선언하지 않은 참여자 %s" % (n, p))
            if ";" in am.group(5):
                errs.append("%d행: 메시지에 ; 가 있다" % n)
            if am.group(3) == "+":
                act(am.group(4), 1, n)
            elif am.group(3) == "-":
                act(am.group(1), -1, n)
            continue
        am2 = re.match(r"^(activate|deactivate)\s+(\w+)$", s)
        if am2:
            if am2.group(2) not in declared:
                errs.append("%d행: 선언하지 않은 참여자 %s" % (n, am2.group(2)))
            act(am2.group(2), 1 if am2.group(1) == "activate" else -1, n)
            continue
        errs.append("%d행: 알 수 없는 문장: %s" % (n, s[:60]))
    for kw, n in stack:
        errs.append("%d행: 닫히지 않은 %s" % (n, kw))
    for p, c in sorted(active.items()):
        if c:
            errs.append("활성화가 닫히지 않았다: %s (%d)" % (p, c))
    return errs


# ── 가독성 점검 (골든 예시 대조) ──────────────────────────────────────
CODE_LIKE = re.compile(r"\w\(\)|\b[a-z]+[A-Z]\w*\b|\b\w+(Mapper|Adapter|Impl|Repository|Store)\b")
VAGUE = ("정상 처리 완료", "데이터 반환", "반환", "응답", "repository 호출", "처리 결과")


def quality(text, has_errors, policy_texts=None):
    """골든 예시의 구조 기준으로 읽기 쉬운지 본다. 판정은 PASS·WARN 뿐이다 — 모양이 달라도 틀린 그림은 아니다.

    policy_texts 는 흐름 정의(flows.json)에 사람이 적은 정책 Note 문장이다. 주면 Note 한도는 그 문장만 센다 —
    엔진이 붙이는 인증·메뉴 권한·트랜잭션 Note 는 흐름마다 0~3개로 달라서, 함께 세면 정책 Note 둘만 적어도 한도를 넘는다."""
    lines = [l.strip() for l in text.split("\n")]
    parts = [l for l in lines if re.match(r"^(participant|actor)\s", l)]
    msgs = [m for m in (ARROW.match(l) for l in lines) if m]
    # "내부 구현 미확인" 은 정책이 아니라 상태 표시라 Note 수에 넣지 않는다
    notes = [l for l in lines if l.startswith("Note ") and not l.endswith(": " + UNVERIFIED)]
    # 그림의 Note 는 _label 로 바꾼 문장(40자 자름·; # 치환)이라 원문도 같은 모양으로 바꿔 대조한다
    drawn = None if policy_texts is None else {_label(t, NOTE_MAX) for t in policy_texts}
    policy = notes if drawn is None else [l for l in notes if l.split(": ", 1)[-1] in drawn]
    blocks = [l for l in lines if l.split(" ")[0] in ("alt", "opt", "loop", "par")]
    elses = [l for l in lines if l.split(" ")[0] == "else"]
    labels = [m.group(5) for m in msgs]
    # 경로(/v1/…)와 경로 변수({memberId})는 계약 그대로 적는 것이라 코드식으로 보지 않는다
    odd = [x for x in labels if CODE_LIKE.search(re.sub(r"\{[^}]*\}|(?<!\S)/\S*", "", x))] + [x for x in labels if x.strip() in VAGUE]
    impl = [p for p in (re.sub(r"^.*\bas\s+", "", p) for p in parts)
            if re.search(r"(Mapper|Adapter|Impl|Repository|Store|Controller)\b", p)]
    activ = sum(1 for m in msgs if m.group(3) == "+") + sum(1 for l in lines if l.startswith("activate "))
    checks = [
        ("참여자 그룹화", any(l.startswith("box ") for l in lines) or len(parts) <= 3, "영역(Frontend·Backend 등) box 가 없다"),
        ("메시지 명확성", not odd, "코드식·모호한 메시지 %d건: %s" % (len(odd), ", ".join(odd[:3]))),
        ("Note 사용", len(policy) <= 4, ("Note 가 %d개다 (권장 1~3)" if policy_texts is None
                                       else "정책 Note 가 %d개다 (권장 1~3, 엔진이 붙이는 Note 는 세지 않는다)") % len(policy)),
        ("alt/else 분기", (not has_errors) or bool(elses), "예외가 있는데 else 분기가 없다"),
        ("호출 활성화", activ > 0, "활성화(->>+)가 없다"),
        ("요청·응답 구분", any(m.group(2) in ("->>", "-)") for m in msgs) and any(m.group(2) == "-->>" for m in msgs),
         "실선 요청이나 점선 응답 한쪽이 없다"),
        ("기술 상세 최소화", not impl, "구현 클래스명 참여자: %s" % ", ".join(impl[:3])),
        ("순서 번호", "autonumber" in lines, "autonumber 가 없다"),
    ]
    # 참여자·메시지 수는 판정하지 않고 metrics 로만 싣는다 — 호출 체인 그대로라 사람이 줄일 수단이 없고, 읽을 수 있는지는 렌더 점검(겹침·잘림)이 본다
    out = [{"item": k, "ok": bool(ok), "detail": "" if ok else d} for k, ok, d in checks]
    return {"metrics": {"participants": len(parts), "messages": len(msgs), "notes": len(notes), "policyNotes": len(policy),
                        "branches": len(blocks) + len(elses), "activations": activ},
            "checks": out, "verdict": "PASS" if all(c["ok"] for c in out) else "WARN"}


# ── 후보 제안 ─────────────────────────────────────────────────────
def propose(screens, apis_by_id):
    """흐름 후보 — 화면이 부르는 쓰기 API 와 서비스 간·외부 호출이 있는 API. 전부 confirmed=false 다."""
    out, used = [], set()
    for s in screens:
        if s["kind"] != "screen":
            continue
        for c in s["apis"]:
            a = apis_by_id.get(c.get("apiId"))
            if not a:
                continue
            interesting = a["method"] != "GET" or a["feign"] or a["external"]
            if not interesting:
                continue
            fid = slug("%s-%s-%s" % (s["app"], s["url"], a["handler"]))
            if fid in used:
                continue
            used.add(fid)
            out.append({"id": fid, "name": "%s · %s" % (s["name"] or s["url"], a.get("title") or a["handler"]),
                        "description": "", "start": "", "notes": [], "confirmed": False, "steps": [s["id"], a["id"]],
                        "reason": "쓰기 API" if a["method"] != "GET" else "서비스 간·외부 호출",
                        "status": INFERRED})
    for a in apis_by_id.values():
        if (a["feign"] or a["external"]) and not a["internal"]:
            fid = slug("api-%s-%s" % (a["service"], a["handler"]))
            if fid in used or any(a["id"] in f["steps"] for f in out):
                continue
            used.add(fid)
            out.append({"id": fid, "name": a.get("title") or "%s %s" % (a["method"], a["path"]), "description": "",
                        "start": "", "notes": [], "confirmed": False, "steps": [a["id"]],
                        "reason": "화면 연결 없는 서비스 간·외부 호출", "status": INFERRED})
    return out


def build(flows, apis, screens, has_gateway, ctx=None):
    """확정 흐름만 렌더한다. 반환: [{id, name, mermaid, views, refs, errors, syntax, quality, ...}]"""
    ctx = ctx or Context(apis=apis)
    apis_by_id = {a["id"]: a for a in apis}
    screens_by_id = {s["id"]: s for s in screens}
    out = []
    for f in flows:
        if not f.get("confirmed"):
            continue
        segs, errors = _segments(f, apis_by_id, screens_by_id)
        notes, nerr = check_notes(f, ctx)
        errors += nerr
        refs = {"apis": [a["id"] for _, a in segs], "screens": [s for s in f.get("steps", []) if s in screens_by_id],
                "tables": sorted({t for _, a in segs for t in a["tables"]}), "evidence": [a["evidence"] for _, a in segs]}
        views, labels, info = {}, {}, {"participants": [], "errors": [], "results": [], "writes": []}
        if segs:
            tech, info = render_technical(f, segs, ctx, has_gateway, notes)
            if len(segs) > 1 and quality(tech, True)["metrics"]["messages"] > SPLIT_AT:
                # 한 그림에 담기에 길다 — API 단계마다 나눈다. 참여자·예외 정보는 흐름 전체 것을 쓴다
                for i, seg in enumerate(segs, 1):
                    k = "technical-%d" % i
                    views[k] = render_technical(f, [seg], ctx, has_gateway, notes, part=(i, len(segs)))[0]
                    labels[k] = "기술 %d/%d" % (i, len(segs))
            else:
                views["technical"], labels["technical"] = tech, VIEW_LABEL["technical"]
            want = f.get("views") or (["technical", "business"] if wants_business(segs) else ["technical"])
            if "business" in want:
                views["business"], labels["business"] = render_business(f, segs, ctx, notes), VIEW_LABEL["business"]
        has_err = bool(info["errors"])
        out.append({"id": f["id"], "name": f.get("name") or f["id"], "description": f.get("description") or "",
                    "start": f.get("start") or "", "steps": f.get("steps", []),
                    "mermaid": next(iter(views.values()), "sequenceDiagram\n"), "views": views, "viewLabels": labels,
                    "notes": notes,
                    "participants": [{k: v for k, v in p.items() if k != "key"} for p in info["participants"]],
                    "results": info["results"], "exceptions": info["errors"], "writes": info["writes"],
                    "storageAccess": info.get("storage") or [],
                    "refs": refs, "errors": errors,
                    "syntax": {"builtin": [e for v in views.values() for e in validate(v)], "mermaid": None},
                    "quality": {k: quality(v, has_err, {n["text"] for n in notes}) for k, v in views.items()},
                    "storage": storage_report(segs, ctx, views),
                    "status": CONFIRMED if not errors else INFERRED})
    return out
