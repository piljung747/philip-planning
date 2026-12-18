"""백엔드 분석 — API·DTO·권한·오류 코드·호출 체인·Mapper XML·Feign (스펙 0045·0047).

권한은 두 출처를 합친다. 게이트웨이 라우트(`JwtAuthorization` 필터·공개 경로)가 인증 경계이고,
`@AdminPermissionRequired` 가 관리자 메뉴 권한이다. 어느 쪽에서도 확인되지 않으면 UNKNOWN 이다.
"""

import re
from pathlib import Path

from core.devdocs import monitoring
from core.devdocs.java_index import Index, ann_strings, ann_value, find_ann
from core.devdocs.model import CONFIRMED, UNKNOWN, ev, line_of, match_close, scrub, split_top

def _argc(code, open_at):
    """호출 지점의 인자 수 — 오버로드를 고르는 데 쓴다. 못 세면 None."""
    close = match_close(code, open_at)
    if close < 0:
        return None
    inner = code[open_at + 1:close].strip()
    return len(split_top(inner, ",")) if inner else 0


# Redis 클라이언트 필드 타입 — 필드 경유 호출을 Redis 접근으로 본다 (스펙 0051)
REDIS_TYPES = re.compile(r"^(?:StringRedisTemplate|RedisTemplate|ReactiveRedisTemplate|ReactiveStringRedisTemplate|RedisOperations"
                         r"|ValueOperations|HashOperations|RedissonClient)\b")
MAPPINGS = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "PatchMapping": "PATCH",
            "DeleteMapping": "DELETE", "RequestMapping": None}
VALIDATIONS = {"NotNull", "NotBlank", "NotEmpty", "Size", "Pattern", "Min", "Max", "Email", "Positive",
               "PositiveOrZero", "Negative", "Past", "PastOrPresent", "Future", "FutureOrPresent",
               "DecimalMin", "DecimalMax", "Digits", "AssertTrue", "AssertFalse", "Valid", "Length", "Range"}
REQUIRED_ANN = {"NotNull", "NotBlank", "NotEmpty"}
WRAPPERS = {"Page", "List", "Set", "Collection", "Optional", "ResponseEntity", "ApiResponse", "Slice", "Mono", "Flux"}
LEAF = {"String", "Long", "long", "Integer", "int", "Boolean", "boolean", "Double", "double", "Float", "float",
        "BigDecimal", "BigInteger", "LocalDate", "LocalDateTime", "LocalTime", "OffsetDateTime", "ZonedDateTime",
        "Instant", "Short", "short", "Byte", "byte", "byte[]", "Character", "char", "Object", "Void", "void",
        "UUID", "Map", "JsonNode", "MultipartFile", "Resource", "Duration", "YearMonth"}
# 이름 바로 뒤에 . 이 오면 테이블이 아니라 별칭.컬럼이다 — EXTRACT(HOUR FROM sr.submit_dtm) 같은 함수 인자의 FROM
SQL_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+`?([a-z_][a-z0-9_]*)(?![a-z0-9_])(?!`?\s*\.)`?", re.I)
SQL_KW = {"select", "set", "where", "dual", "values", "on", "lateral", "unnest", "json_table"}


def _paths(args):
    vals = ann_strings(ann_value(args, "value") or ann_value(args, "path") or args) if args.strip() else []
    if args.strip() and not vals and not re.search(r"\b(value|path)\s*=", args) and "method" in args:
        vals = []
    return vals or [""]


def _join(a, b):
    p = "/" + "/".join(s for s in (a.strip("/"), b.strip("/")) if s)
    return p if p != "" else "/"


def enum_constants(t):
    """enum 상수 — 본문 첫 최상위 `;` 앞을 쉼표로 가른다 (`READY, DONE;` 한 줄 선언도 읽는다)."""
    body = t.code[t.body[0] + 1:t.body[1]]
    depth, end = 0, len(body)
    for k, ch in enumerate(body):
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
        elif ch == ";" and depth == 0:
            end = k
            break
    names = []
    for part in split_top(body[:end]):
        m = re.match(r"^(?:@\w+(?:\([^)]*\))?\s*)*([A-Z][A-Z0-9_]*)\b", part.strip())
        if m:
            names.append(m.group(1))
    return names


def _norm_path(p):
    """경로 변수 이름을 지운 비교용 모양 — `/a/{x}` 와 `/a/{y:[0-9]+}` 는 같다."""
    return re.sub(r"\{[^}]+\}", "{}", p.rstrip("/") or "/")


def _inner(tp):
    """`Page<ApiResponse<X>>` → (X, 컬렉션 여부)."""
    tp = (tp or "").replace(" ", "")
    many = False
    while True:
        m = re.match(r"^([\w.]+)<(.*)>$", tp)
        if not m or m.group(1).split(".")[-1] not in WRAPPERS:
            break
        if m.group(1).split(".")[-1] in ("Page", "List", "Set", "Collection", "Slice", "Flux"):
            many = True
        tp = m.group(2)
    if tp.endswith("[]") and tp != "byte[]":
        many, tp = True, tp[:-2]
    return tp, many


class Backend:
    def __init__(self, root):
        self.root = Path(root)
        self.ix = Index(self.root)
        self.mapper_sql = self._mapper_xml()
        self.error_codes = self._error_codes()
        self.library_error_codes = self._library_error_codes()
        self.gateway = self._gateway()

    # ── Mapper XML ──────────────────────────────────────────────────
    def _mapper_xml(self):
        out = {}
        for p in sorted(self.root.glob("apps/*/src/main/resources/mapper/**/*.xml")):
            rel = p.relative_to(self.root).as_posix()
            text = p.read_text(encoding="utf-8", errors="replace")
            ns = re.search(r'<mapper\s+namespace="([\w.]+)"', text)
            if not ns:
                continue
            mapper = ns.group(1).split(".")[-1]
            frags = {f.group(1): f.group(2) for f in re.finditer(r'<sql\s+id="(\w+)"[^>]*>(.*?)</sql>', text, re.S)}

            def expand(s, depth=0):
                # <include refid> 를 같은 파일의 <sql> 조각으로 펼친다 — FROM 절이 조각에 있는 문장이 흔하다
                if depth > 4:
                    return s
                return re.sub(r'<include\s+refid="(\w+)"\s*/?>(?:\s*</include>)?',
                              lambda im: expand(frags.get(im.group(1), ""), depth + 1), s)
            for m in re.finditer(r"<(select|insert|update|delete)\s+[^>]*\bid=\"(\w+)\"[^>]*>(.*?)</\1>", text, re.S):
                body = re.sub(r"<!--.*?-->", " ", expand(m.group(3)), flags=re.S)
                # ON DUPLICATE KEY UPDATE 뒤는 컬럼 목록이다 — 테이블로 읽지 않는다
                body = re.sub(r"ON\s+DUPLICATE\s+KEY\s+UPDATE", " ", body, flags=re.I)
                tables = sorted({t.lower() for t in SQL_TABLE.findall(body) if t.lower() not in SQL_KW})
                # body 는 ERD 의 JOIN 쌍 찾기가 쓴다 (스펙 0079) — 메타데이터 파일에는 쓰지 않는다
                out[(mapper, m.group(2))] = {"op": m.group(1).upper(), "tables": tables, "body": body,
                                             "evidence": ev(rel, line_of(text, m.start()), "%s.%s" % (mapper, m.group(2)))}
        return out

    def mapper_tables(self):
        """테이블 → [(Mapper.메서드, 근거)]"""
        out = {}
        for (mapper, mid), v in self.mapper_sql.items():
            for t in v["tables"]:
                out.setdefault(t, []).append({"mapper": "%s.%s" % (mapper, mid), "op": v["op"],
                                              "evidence": v["evidence"]})
        return out

    # ── 오류 코드 ───────────────────────────────────────────────────
    def _error_codes(self):
        out = {}
        for t in self.ix.types:
            text = t.raw
            if "ErrorCode" not in text:
                continue
            fmt = re.search(r'String\.format\("(%0\dd%0\dd)"', text)
            ints = {k: int(re.sub(r"\D", "", v["value_raw"]) or 0) for k, v in t.constants.items()
                    if v["type"] == "int" and re.match(r"^\s*\d+\s*;?\s*$", v["value_raw"])}
            for name, c in t.constants.items():
                # 타입이 ErrorCode(또는 그 구현) 하나인 상수만 — Map<String, ErrorCode>·List<ErrorCode>·ErrorCode[] 는
                # 에러 코드를 모아 둔 것이라 코드가 아니다 (이슈 #371)
                if not re.fullmatch(r"(?:\w+\.)*\w*ErrorCode", c["type"]):
                    continue
                v = c["value_raw"]
                code = None
                m = re.search(r"code\(\s*(\w+)\s*,\s*(\d+)\s*\)", v)
                if m and fmt and m.group(1) in ints:
                    code = fmt.group(1) % (ints[m.group(1)], int(m.group(2)))
                lit = re.search(r'new\s+\w+\(\s*"(\w+)"', v)
                if lit:
                    code = lit.group(1)
                msg = re.search(r',\s*"((?:[^"\\]|\\.)*)"', v)
                st = re.search(r",\s*(\d{3})\s*\)\s*;?\s*$", v)
                out[name] = {"name": name, "code": code, "message": msg.group(1) if msg else None,
                             "httpStatus": int(st.group(1)) if st else None, "class": t.name,
                             "status": CONFIRMED if code else UNKNOWN, "evidence": ev(t.file, c["line"], name)}
        return out

    def _library_error_codes(self):
        """공통 lib 의 표준 오류(StandardErrorType 이름) → 응답에 실리는 값. 프로젝트 재정의(`StandardErrorType.X, 프로젝트 상수`
        쌍 — ErrorCodeCatalogs.withOverrides 에 넘기는 Map)가 이기고, 없으면 libs/ jar 의 기본값이다 (이슈 #371).
        기본 카탈로그가 StandardErrorType 을 같은 이름의 공통 코드로 잇는다는 것을 전제한다."""
        out = {n: dict(e) for n, e in monitoring.library_error_codes(self.root).items()}
        pair = re.compile(r"StandardErrorType\.([A-Z][A-Z0-9_]+)\s*,\s*(?:\w+\.)?([A-Z][A-Z0-9_]+)")
        for t in self.ix.types:
            if "/src/main/" not in t.file or "StandardErrorType" not in t.code:
                continue
            for m in pair.finditer(t.code):
                pe = self.error_codes.get(m.group(2))
                if pe:
                    out[m.group(1)] = dict(pe, name=m.group(1), overriddenBy=pe["name"])
        for e in out.values():
            e["library"] = True
        return out

    # ── 게이트웨이 ──────────────────────────────────────────────────
    def _gateway(self):
        ymls = sorted(self.root.glob("apps/*gateway*/src/main/resources/application.yml"))
        if not ymls:
            return None
        p = ymls[0]
        rel = p.relative_to(self.root).as_posix()
        routes, public, cur, ctx, in_public = [], [], None, None, False
        for n, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
            s = line.split("#", 1)[0].rstrip() if not line.strip().startswith("#") else ""
            if not s.strip():
                continue
            st = s.strip()
            ind = len(s) - len(s.lstrip())
            m = re.match(r"-\s*id:\s*(\S+)", st)
            if m:
                cur = {"id": m.group(1), "order": 0, "paths": [], "methods": [], "roles": None,
                       "evidence": ev(rel, n, m.group(1)), "index": len(routes)}
                routes.append(cur)
                in_public, route_ind = False, ind
                continue
            if st.startswith("public-paths:"):
                in_public, cur, pub_ind = True, None, ind
                continue
            if in_public:
                pm = re.match(r"-\s*(\S+)", st)
                if pm and ind >= pub_ind:
                    public.append({"pattern": pm.group(1).strip("'\""), "evidence": ev(rel, n)})
                    continue
                in_public = False
            if cur is None:
                continue
            if st in ("predicates:", "filters:"):
                ctx = st[:-1]
                continue
            if ind <= route_ind:
                cur = None   # 라우트 목록이 끝났다 (default-filters: 등)
                continue
            um = re.match(r"uri:\s*(\S+)", st)
            if um:
                cur["uri"] = um.group(1).strip("'\"")
            om = re.match(r"order:\s*(-?\d+)", st)
            if om:
                cur["order"] = int(om.group(1))
            pm = re.match(r"-\s*Path=(.+)", st)
            if pm:
                cur["paths"] += [x.strip() for x in pm.group(1).split(",") if x.strip()]
            mm = re.match(r"-\s*Method=(.+)", st)
            if mm:
                cur["methods"] += [x.strip().upper() for x in mm.group(1).split(",")]
            jm = re.match(r"-\s*JwtAuthorization=(.*)", st)
            if jm:
                cur["roles"] = [x.strip() for x in jm.group(1).split(",") if x.strip()]
            rm = re.match(r"-\s*RewritePath=(.+?),\s*(.+)$", st)
            if rm:
                cur["rewrite"] = (rm.group(1).strip(), rm.group(2).strip())
        routes.sort(key=lambda r: (r["order"], r["index"]))
        return {"file": rel, "routes": routes, "public": public}

    @staticmethod
    def _seg_match(pattern, path):
        ps = [s for s in pattern.split("/") if s != ""]
        xs = [s for s in path.split("/") if s != ""]

        def rec(i, j):
            if i == len(ps):
                return j == len(xs)
            p = ps[i]
            if p == "**":
                return any(rec(i + 1, k) for k in range(j, len(xs) + 1))
            if j >= len(xs):
                return False
            x = xs[j]
            if p == "*" or (p.startswith("{") and p.endswith("}")):
                if x.startswith("{") or p == "*":
                    return rec(i + 1, j + 1)
                rx = p[1:-1].split(":", 1)
                if len(rx) == 2 and not re.fullmatch(rx[1], x):
                    return False
                return rec(i + 1, j + 1)
            if "*" in p and not x.startswith("{"):
                return re.fullmatch(re.escape(p).replace("\\*", "[^/]*"), x) is not None and rec(i + 1, j + 1)
            return p == x and rec(i + 1, j + 1)
        return rec(0, 0)

    def route_of(self, method, path):
        if not self.gateway:
            return None
        return next((r for r in self.gateway["routes"] if any(self._seg_match(p, path) for p in r["paths"])
                     and (not r["methods"] or method in r["methods"])), None)

    def rewrite(self, method, path):
        """게이트웨이 RewritePath 를 적용한 하위 서비스 경로. 규칙이 없으면 그대로."""
        r = self.route_of(method, path)
        if not r or not r.get("rewrite"):
            return path
        pat, rep = r["rewrite"]
        pat = re.sub(r"\(\?<(\w+)>", r"(?P<\1>", pat)
        rep = re.sub(r"\$\{(\w+)\}", r"\\g<\1>", rep)
        try:
            return re.sub(pat, rep, path, count=1)
        except re.error:
            return path

    def _rewrite_target(self, path):
        """RewritePath 결과로 이 경로가 나올 수 있는 라우트가 있는가 — 치환 문자열의 ${이름} 을 아무 문자열로 본다."""
        for r in (self.gateway or {}).get("routes") or []:
            if not r.get("rewrite"):
                continue
            parts = re.split(r"\$\{\w+\}", r["rewrite"][1].strip())
            rx = "(?:.*)".join(re.escape(p) for p in parts)
            norm = re.sub(r"\{[^/}]+\}", "x", path)
            if re.fullmatch(rx, norm):
                return r
        return None

    def auth_of(self, method, path, handler_anns, class_anns):
        """(auth dict, status)."""
        out = {"authenticated": None, "roles": [], "route": None, "adminMenu": None, "adminActions": [],
               "exempt": False, "internal": path.startswith("/internal/"), "evidence": []}
        src = False
        perm = find_ann(handler_anns, "AdminPermissionRequired") or find_ann(class_anns, "AdminPermissionRequired")
        if perm:
            out["adminMenu"] = (ann_value(perm["args"], "menuCode") or "").split(".")[-1] or None
            acts = ann_value(perm["args"], "actionList") or ann_value(perm["args"], "action") or ""
            out["adminActions"] = [a.split(".")[-1] for a in re.findall(r"[\w.]+", acts)]
            src = True
        if find_ann(handler_anns, "AdminPermissionExempt") or find_ann(class_anns, "AdminPermissionExempt"):
            out["exempt"] = True
            src = True
        if out["internal"]:
            out["authenticated"] = False
            out["note"] = "서비스 간 내부 호출 — 게이트웨이를 거치지 않는다"
            return out, CONFIRMED
        gw = self.gateway
        ann_src = src
        if gw:
            route = self.route_of(method, path)
            public = next((p for p in gw["public"] if self._seg_match(p["pattern"], path)), None)
            out["authenticated"] = public is None
            if public:
                out["evidence"].append(public["evidence"])
            if route:
                out["route"] = route["id"]
                out["roles"] = route["roles"] or []
                out["evidence"].append(route["evidence"])
            src = src or bool(route) or bool(public)
            if not route and not public and not ann_src and not self._rewrite_target(path):
                # 게이트웨이 라우트에 없는 경로는 밖에서 닿지 않는다(헬스 체크·probe 용 엔드포인트 등) — 인증 판정 대상이 아니다.
                # RewritePath 가 바꿔 넣는 경로는 라우트 경로와 모양이 달라도 밖에서 닿으므로 여기서 빼고 확인 불가로 남긴다
                out["authenticated"] = False
                out["note"] = "게이트웨이 라우트에 없다 — 외부에서 닿지 않는다 (헬스 체크·probe 등 클러스터 안에서만 부른다)"
                return out, CONFIRMED
        return out, (CONFIRMED if src else UNKNOWN)

    # ── DTO ────────────────────────────────────────────────────────
    def fields_of(self, type_name, near, depth=0, seen=None, prefix=""):
        """DTO 필드 펼치기 — 상속 필드 포함, 중첩 DTO 는 3단계까지."""
        seen = set(seen or ())
        inner, many = _inner(type_name)
        base = inner.split("<")[0].split(".")[-1]
        if base in LEAF or depth > 3:
            return []
        t = self.ix.get(inner.split("<")[0], near)
        if t is None or (t.file, t.name) in seen or t.kind == "enum":
            return []
        seen.add((t.file, t.name))
        chain, cur = [], t
        guard = 0
        out = []
        while cur is not None and guard < 6:
            chain.append(cur)
            nxt = self.ix.get(cur.extends[0], cur) if cur.extends else None
            if cur.extends and nxt is None:
                # 부모가 저장소 밖(라이브러리 jar)이다 — 필드를 지어내지 않고 확인 불가로 남긴다
                out.append({"name": prefix + "(%s 상속 필드)" % cur.extends[0], "type": cur.extends[0],
                            "required": None, "validations": [], "enum": None, "declaredIn": cur.extends[0],
                            "status": UNKNOWN, "evidence": ev(cur.file, cur.line, cur.name)})
            cur = nxt
            guard += 1
        for cls in reversed(chain):
            for f in cls.field_list:
                if "static" in f.get("type", ""):
                    continue
                anns = [a for a in f["annotations"] if a["name"] in VALIDATIONS]
                ftype, fmany = _inner(f["type"])
                enum = self.ix.get(ftype.split("<")[0], cls)
                row = {"name": prefix + f["name"], "type": f["type"],
                       "required": any(a["name"] in REQUIRED_ANN for a in anns),
                       "validations": ["@%s%s" % (a["name"], "(%s)" % scrub(a["args"].strip()) if a["args"].strip() else "")
                                       for a in anns],
                       "enum": enum_constants(enum) if enum is not None and enum.kind == "enum" else None,
                       "declaredIn": cls.name, "evidence": ev(cls.file, f["line"], "%s.%s" % (cls.name, f["name"]))}
                out.append(row)
                sub = self.fields_of(f["type"], cls, depth + 1, seen,
                                     prefix + f["name"] + ("[]." if fmany else "."))
                out.extend(sub)
        return out

    # ── 호출 체인 ───────────────────────────────────────────────────
    def kind_of(self, t):
        if t is None:
            return "unknown"
        if self.ix.has(t, "FeignClient"):
            return "feign"
        if self.ix.has(t, "Mapper") or (t.kind == "interface" and t.name.endswith("Mapper")):
            return "mapper"
        if self.ix.has(t, "RestController", "Controller"):
            return "controller"
        if t.module == "external-client":
            return "external"
        return "component"

    def resolve_impl(self, t):
        if t is not None and t.kind == "interface" and self.kind_of(t) == "component":
            impls = self.ix.implementations(t)
            if len(impls) == 1:
                return impls[0]
        return t

    def _redis_op(self, code, raw, open_at, meth, t):
        """`redisTemplate.opsForValue().set(키, 값, TTL)` → ('set', '3분'). ops* 다음의 실제 연산과 TTL 인자를 읽는다."""
        close = match_close(code, open_at)
        op, args = meth, raw[open_at + 1:close] if close > 0 else ""
        if meth.startswith(("opsFor", "bound")) and close > 0:
            nm = re.match(r"\s*\.\s*(\w+)\s*\(", code[close + 1:close + 200])
            if nm:
                op = nm.group(1)
                o2 = close + 1 + nm.end() - 1
                c2 = match_close(code, o2)
                args = raw[o2 + 1:c2] if c2 > 0 else ""
        return op, self._ttl(args, t)

    def _ttl(self, args, t):
        """TTL 인자 — Duration.ofX(n) 리터럴이나 그것으로 정의된 상수만 푼다. 못 풀면 None (지어내지 않는다)."""
        unit = {"Seconds": "초", "Minutes": "분", "Hours": "시간", "Days": "일", "Millis": "밀리초"}
        m = re.search(r"Duration\.of(\w+)\(\s*(\d+)[lL]?\s*\)", args)
        if m:
            return "%s%s" % (m.group(2), unit.get(m.group(1), m.group(1)))
        for cm in re.finditer(r"\b(?:(\w+)\.)?([A-Z][A-Z0-9_]{2,})\b", args):
            owner = self.ix.get(cm.group(1), t) if cm.group(1) else t
            if owner is None:
                continue
            dm = re.search(r"\b%s\s*=\s*Duration\.of(\w+)\(\s*(\d+)[lL]?\s*\)" % re.escape(cm.group(2)), owner.raw)
            if dm:
                return "%s%s" % (dm.group(2), unit.get(dm.group(1), dm.group(1)))
            # CHALLENGE_LOCK_TTL = CHALLENGE_TTL 처럼 다른 상수를 가리키는 별칭은 한 번 더 따라간다
            am = re.search(r"\b%s\s*=\s*((?:\w+\.)?[A-Z][A-Z0-9_]{2,})\s*;" % re.escape(cm.group(2)), owner.raw)
            if am and am.group(1) != cm.group(2) and args is not am.group(1):
                v = self._ttl(am.group(1) if "." in am.group(1) else "%s.%s" % (owner.name, am.group(1)), t)
                if v:
                    return v
        return None

    def calls(self, t, m):
        """메서드 본문의 필드 경유 호출·같은 클래스 private 호출·예외. 순서는 본문 순서다."""
        if not m or not m.get("body"):
            return []
        a, b = m["body"]
        code, raw = t.code, t.raw
        body = code[a:b]
        out = []
        loops = [(lm.start(), self._loop_end(body, lm.end() - 1)) for lm in
                 re.finditer(r"\b(?:for|while)\s*\(|\.forEach\s*\(", body)]
        after_commit = [(am.start(), self._block_end(body, am.end()))
                        for am in re.finditer(r"\bafterCommit\s*\(\s*\)\s*\{", body)]
        # 필드와 메서드 사이 줄바꿈(체인 호출을 다음 줄 .method( 로 이어 쓴 것)도 같은 호출로 본다
        for cm in re.finditer(r"\b(?:this\.)?(\w+)\s*\.\s*(\w+)\s*\(", body):
            fname, meth = cm.group(1), cm.group(2)
            ftype = t.fields.get(fname)
            if not ftype:
                continue
            if REDIS_TYPES.match(ftype):
                # 라이브러리 타입이라 색인에 없다 — 버리지 말고 Redis 접근으로 남긴다 (스펙 0051)
                pos = cm.start()
                op, ttl = self._redis_op(code, raw, a + cm.end() - 1, meth, t)
                out.append({"type": t.name, "method": op, "kind": "redis", "store": ftype.split("<")[0],
                            "ownerMethod": m["name"], "ttl": ttl, "line": line_of(raw, a + pos),
                            "loop": any(s <= pos < e for s, e in loops),
                            "async": any(s <= pos < e for s, e in after_commit), "file": t.file})
                continue
            target = self.resolve_impl(self.ix.get(ftype, t))
            if target is None:
                continue
            kind = self.kind_of(target)
            pos = cm.start()
            out.append({"type": target.name, "method": meth, "kind": kind, "argc": _argc(code, a + cm.end() - 1),
                        "line": line_of(raw, a + pos),
                        "loop": any(s <= pos < e for s, e in loops),
                        "async": any(s <= pos < e for s, e in after_commit),
                        "file": t.file})
        for em in re.finditer(r"new\s+(\w*Exception)\s*\(", code[a:b]):
            # 인자 전체에서 오류 코드 상수를 찾는다 — `new BizException(조건 ? A : B)` 는 둘 다 던질 수 있다
            open_at = a + em.end() - 1
            close_at = match_close(code, open_at)
            args = raw[open_at + 1:close_at] if close_at > 0 else ""
            names = [n for n in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", args) if n in self.error_codes]
            if not names:
                # `new BizException(reason.getErrorCode())` — 코드를 enum 값이 정한다. 이 클래스가 참조하는 enum 가운데
                # 그 게터의 필드를 가지고 오류 상수로 값을 만든 것의 상수를 모두 후보로 싣는다
                names = self._enum_error_codes(t, args)
            if not names and "Biz" in em.group(1):
                names = [n for n in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", args) if n not in ("TRUE", "FALSE")][:1]
            for n in dict.fromkeys(names):
                out.append({"kind": "throw", "exception": em.group(1), "error": n,
                            "library": bool(re.search(r"\bStandardErrorType\s*\.\s*%s\b" % n, args)),
                            "line": line_of(raw, a + em.start()), "file": t.file})
        for pm in re.finditer(r"(?<![.\w])(\w+)\s*\(", body):
            own = t.method(pm.group(1), _argc(code, a + pm.end() - 1))
            # 같은 클래스의 다른 메서드는 공개 여부와 상관없이 따라간다 — Store.issue() → save() 처럼 public 끼리 부르는
            # 경로에서 Redis·DB 접근이 빠지면 안 된다 (스펙 0051)
            if own and own is not m and own.get("body"):
                out.append({"kind": "private", "type": t.name, "method": own["name"], "argc": len(own.get("params") or []),
                            "line": line_of(raw, a + pm.start()), "file": t.file})
        # `orElseThrow(Cls::notFound)`·`this::notFound` — 예외를 만들어 돌려주는 같은 클래스 메서드를 참조로 넘긴다
        for rm in re.finditer(r"\b(\w+)\s*::\s*(\w+)\b", body):
            if rm.group(1) not in ("this", t.name):
                continue
            own = t.method(rm.group(2))
            if own and own is not m and own.get("body"):
                out.append({"kind": "private", "type": t.name, "method": own["name"], "argc": len(own.get("params") or []),
                            "line": line_of(raw, a + rm.start()), "file": t.file})
        out.sort(key=lambda c: c["line"])
        return out

    def _enum_error_codes(self, t, args):
        gm = re.fullmatch(r"\s*\w+\s*\.\s*get(\w+)\s*\(\s*\)\s*", args)
        if not gm:
            return []
        field = gm.group(1)[0].lower() + gm.group(1)[1:]
        out = []
        for e in self.ix.types:
            if e.kind != "enum" or e is t or not re.search(r"\b%s\b" % re.escape(e.name), t.code):
                continue
            body = e.code[e.body[0]:e.body[1]]
            if not re.search(r"\b%s\b" % re.escape(field), body):
                continue
            out += [n for n in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", body) if n in self.error_codes]
        return list(dict.fromkeys(out))

    @staticmethod
    def _loop_end(body, paren):
        """반복의 끝 — 헤더 괄호 뒤에 본문 블록 `{…}` 이 오면 그 블록 끝, 아니면 괄호 끝(forEach 람다 포함)."""
        close = match_close(body, paren)
        if close < 0:
            return len(body)
        k = close + 1
        while k < len(body) and body[k] in " \t\r\n":
            k += 1
        if k < len(body) and body[k] == "{":
            end = match_close(body, k, "{", "}")
            return end if end > 0 else len(body)
        semi = body.find(";", close)
        return semi if semi > 0 else close

    @staticmethod
    def _block_end(body, start):
        depth = 0
        for k in range(start, len(body)):
            if body[k] in "({":
                depth += 1
            elif body[k] in ")}":
                depth -= 1
                if depth < 0:
                    return k
        return len(body)

    def transactional(self, t, m):
        return bool(find_ann(m["annotations"], "Transactional") or find_ann(t.annotations, "Transactional"))

    def chain(self, t, m, depth=0, seen=None):
        """API 한 건의 호출 트리 — Mapper(테이블)·Feign·외부·다른 컴포넌트·예외. 3단계까지."""
        seen = set(seen or ())
        key = (t.name, m["name"], len(m.get("params") or []))   # 오버로드는 다른 메서드다
        if key in seen or depth > 7:
            return []
        seen.add(key)
        out = []
        for c in self.calls(t, m):
            node = dict(c)
            if c["kind"] == "mapper":
                sql = self.mapper_sql.get((c["type"], c["method"]))
                node["tables"] = sql["tables"] if sql else []
                node["op"] = sql["op"] if sql else None
                node["sqlEvidence"] = sql["evidence"] if sql else None
            elif c["kind"] == "feign":
                node["target"] = self.feign_target(c["type"], c["method"])
            elif c["kind"] in ("component", "private"):
                tt = self.ix.get(c["type"], t) if c["kind"] == "component" else t
                tt = self.resolve_impl(tt)
                mm = tt.method(c["method"], c.get("argc")) if tt else None
                if mm:
                    node["transactional"] = self.transactional(tt, mm)
                    node["children"] = self.chain(tt, mm, depth + 1, seen)
                    node["file"] = tt.file
                    node["defLine"] = mm["line"]
            elif c["kind"] == "throw":
                # StandardErrorType.X 는 공통 lib 의 표준 오류다 — 같은 이름의 프로젝트 상수가 아니라 재정의·jar 값을 본다.
                # 값을 읽지 못해도 라이브러리 공통 코드로 표시한다 (이슈 #371)
                if c.get("library"):
                    node["errorCode"] = self.library_error_codes.get(c["error"]) or {
                        "name": c["error"], "code": None, "message": None, "httpStatus": None, "library": True}
                else:
                    node["errorCode"] = self.error_codes.get(c["error"]) or self.library_error_codes.get(c["error"])
            out.append(node)
        return out

    def feign_target(self, client, method):
        t = self.ix.get(client)
        if t is None:
            return None
        fc = find_ann(t.annotations, "FeignClient")
        svc = ann_strings(ann_value(fc["args"], "name") or ann_value(fc["args"], "value") or "") if fc else []
        apps = {d.name for d in self.root.glob("apps/*") if d.is_dir()}
        if svc and svc[0] not in apps:
            # Feign 이름이 앱 이름과 다르다 (auth-service-audit) — 이름 앞부분이나 url 설정 키의 앱 이름으로 맞춘다
            url = ann_value(fc["args"], "url") or ""
            hit = sorted((a for a in apps if svc[0].startswith(a + "-") or (".%s." % a) in url), key=len, reverse=True)
            if hit:
                svc = [hit[0]]
        base = find_ann(t.annotations, "RequestMapping")
        basep = _paths(base["args"])[0] if base else ""
        m = t.method(method)
        if not m:
            return {"service": svc[0] if svc else None, "method": None, "path": None}
        if not any(a["name"] in MAPPINGS for a in m["annotations"]) and m.get("body"):
            # default 메서드가 매핑된 메서드에 위임한다 (getMemberByPhoneNum → lookupMemberByPhoneNum)
            for cm in re.finditer(r"(?<![.\w])(\w+)\s*\(", t.code[m["body"][0]:m["body"][1]]):
                own = t.method(cm.group(1))
                if own and own is not m and any(a["name"] in MAPPINGS for a in own["annotations"]):
                    m = own
                    break
        for a in m["annotations"]:
            if a["name"] in MAPPINGS:
                verb = MAPPINGS[a["name"]] or (re.search(r"RequestMethod\.(\w+)", a["args"]) or [None, "GET"])[1]
                return {"service": svc[0] if svc else None, "method": verb, "path": _join(basep, _paths(a["args"])[0]),
                        "evidence": ev(t.file, m["line"], "%s.%s" % (t.name, method))}
        return {"service": svc[0] if svc else None, "method": None, "path": None}

    # ── API ────────────────────────────────────────────────────────
    def apis(self):
        out = []
        for t in self.ix.types:
            if not self.ix.has(t, "RestController", "Controller") or not t.file.startswith("apps/"):
                continue
            base_ann = find_ann(t.annotations, "RequestMapping")
            bases = _paths(base_ann["args"]) if base_ann else [""]
            cond = find_ann(t.annotations, "ConditionalOnProperty", "Profile")
            for m in t.methods:
                mapping = next((a for a in m["annotations"] if a["name"] in MAPPINGS), None)
                if not mapping:
                    continue
                verbs = [MAPPINGS[mapping["name"]]] if MAPPINGS[mapping["name"]] else \
                    re.findall(r"RequestMethod\.(\w+)", mapping["args"]) or ["GET"]
                for base in bases:
                    for sub in _paths(mapping["args"]):
                        for verb in verbs:
                            out.append(self._api(t, m, verb, _join(base, sub), cond))
        out.sort(key=lambda a: (a["service"], a["path"], a["method"]))
        seen = {}
        for a in out:
            seen[a["id"]] = seen.get(a["id"], 0) + 1
            if seen[a["id"]] > 1:
                a["id"] = "%s#%d" % (a["id"], seen[a["id"]])
        return out

    def _api(self, t, m, verb, path, cond):
        params = {"path": [], "query": [], "header": [], "body": None}
        for p in m["params"]:
            names = {a["name"] for a in p["annotations"]}
            ann = p["annotations"][0] if p["annotations"] else None
            # 집합이 아니라 원문 순서로 — 집합 순서는 프로세스마다 해시 시드로 바뀌어 같은 소스에서 다이제스트가 갈린다
            entry = {"name": p["name"], "type": p["type"],
                     "required": True, "validations": ["@%s" % a["name"] for a in p["annotations"] if a["name"] in VALIDATIONS]}
            if ann and ann["args"]:
                req = ann_value(ann["args"], "required")
                if req and req.strip() == "false":
                    entry["required"] = False
                if ann_value(ann["args"], "defaultValue") is not None:
                    entry["required"] = False
                    entry["default"] = scrub((ann_strings(ann_value(ann["args"], "defaultValue")) or [""])[0])
                # 이름은 value·name 이나 키 없는 첫 인자에서만 읽는다 — defaultValue = "false" 의 문자열을 이름으로 읽으면 안 된다
                first = split_top(ann["args"])[0] if ann["args"].strip() else ""
                vals = ann_strings(ann_value(ann["args"], "value") or ann_value(ann["args"], "name")
                                   or ("" if "=" in first else first))
                if vals:
                    entry["wireName"] = vals[0]
                else:
                    const = (ann_value(ann["args"], "value") or "").strip()
                    if re.fullmatch(r"[A-Z_][A-Z0-9_]*", const) and const in t.constants:
                        entry["wireName"] = (ann_strings(t.constants[const]["value_raw"]) or [None])[0]
            if "PathVariable" in names:
                params["path"].append(entry)
            elif "RequestParam" in names:
                params["query"].append(entry)
            elif "RequestHeader" in names:
                params["header"].append(entry)
            elif "RequestBody" in names:
                entry["fields"] = self.fields_of(p["type"], t)
                params["body"] = entry
            elif "RequestPart" in names:
                entry["multipart"] = True
                params["query"].append(entry)
            elif p["type"].split("<")[0] in ("HttpServletRequest", "HttpServletResponse", "Authentication",
                                             "Principal", "Locale", "Model", "BindingResult", "Pageable"):
                continue
            elif p["type"] in LEAF:
                params["query"].append(entry)
            else:
                # 어노테이션 없는 DTO — 질의 문자열 바인딩(@ModelAttribute 기본)
                for f in self.fields_of(p["type"], t):
                    params["query"].append({"name": f["name"], "type": f["type"], "required": f["required"],
                                            "validations": f["validations"], "enum": f.get("enum"),
                                            **({"status": f["status"]} if f.get("status") else {}),
                                            "from": p["type"]})
        resp_type = m["returnType"]
        inner, many = _inner(resp_type)
        enveloped = bool(find_ann(t.annotations, "DatauApiResponse") or find_ann(m["annotations"], "DatauApiResponse"))
        auth, auth_status = self.auth_of(verb, path, m["annotations"], t.annotations)
        chain = self.chain(t, m)
        tables, errors, feigns, externals = set(), {}, [], []

        def walk(nodes):
            for n in nodes:
                if n["kind"] == "mapper":
                    tables.update(n.get("tables") or [])
                elif n["kind"] == "throw":
                    ec = n.get("errorCode")
                    errors[n["error"]] = {"name": n["error"], "code": ec["code"] if ec else None,
                                          "message": ec["message"] if ec else None,
                                          "httpStatus": ec["httpStatus"] if ec else None,
                                          "status": CONFIRMED if ec and (ec["code"] or not ec.get("library")) else UNKNOWN,
                                          "library": bool(ec and ec.get("library")),
                                          "evidence": ev(n["file"], n["line"])}
                elif n["kind"] == "feign":
                    feigns.append({"client": n["type"], "method": n["method"], "target": n.get("target")})
                elif n["kind"] == "external":
                    externals.append({"client": n["type"], "method": n["method"]})
                walk(n.get("children") or [])
        walk(chain)
        service_call = next((c for c in chain if c["kind"] in ("component",)), None)
        return {"id": "%s.%s.%s" % (t.module, t.name, m["name"]), "service": t.module, "method": verb, "path": path,
                "normPath": _norm_path(path), "name": m["name"], "controller": t.name, "handler": m["name"],
                "internal": path.startswith("/internal/"),
                "condition": (cond["name"] + "(" + cond["args"] + ")") if cond else None,
                "params": params,
                "response": {"type": resp_type, "item": inner, "many": many, "enveloped": enveloped,
                             "fields": self.fields_of(inner, t)},
                "auth": auth, "authStatus": auth_status,
                "errors": sorted(errors.values(), key=lambda e: e["name"]),
                "tables": sorted(tables), "feign": feigns, "external": externals,
                "service_entry": ("%s.%s" % (service_call["type"], service_call["method"])) if service_call else None,
                "transactional": self.transactional(t, m),
                "chain": chain, "screens": [],
                "evidence": ev(t.file, m["line"], "%s.%s" % (t.name, m["name"])), "status": CONFIRMED}

    def feign_clients(self):
        out = []
        for t in self.ix.types:
            if not self.ix.has(t, "FeignClient"):
                continue
            for m in t.methods:
                tgt = self.feign_target(t.name, m["name"])
                if tgt and tgt.get("path"):
                    out.append({"client": t.name, "method": m["name"], **tgt})
        return out

    def entities(self):
        """`entity` 패키지 클래스 → 같은 이름의 snake 테이블."""
        out = []
        for t in self.ix.types:
            if ".entity" not in t.package or t.kind not in ("class", "record"):
                continue
            snake = re.sub(r"(?<!^)(?=[A-Z])", "_", t.name).lower()
            out.append({"name": t.name, "table": snake, "file": t.file, "line": t.line, "service": t.module})
        return out
