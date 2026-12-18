"""Java 소스 색인 — 타입·어노테이션·필드·메서드·본문 범위 (스펙 0045).

정규식 한 줄로 메서드를 잡으면 파라미터 어노테이션의 괄호(`@RequestHeader(value = X, required = false)`)와
어노테이션 인자 안의 중괄호(`actionList = {A, B}`)에서 깨진다. 그래서 주석·문자열을 지운 사본에서
괄호 깊이를 따라 멤버를 자르고, 값(경로 문자열 등)은 같은 오프셋의 원문에서 읽는다.
"""

import re
from pathlib import Path

from core.devdocs.model import line_of, match_close, split_top, strip_java

SOURCE_GLOBS = ("apps/*/src/main/java/**/*.java", "common/src/main/java/**/*.java",
                "internal-client/src/main/java/**/*.java", "external-client/src/main/java/**/*.java")
MODIFIERS = {"public", "protected", "private", "static", "final", "abstract", "synchronized", "default",
             "native", "transient", "volatile", "sealed", "non-sealed", "strictfp"}
TYPE_KW = re.compile(r"\b(class|interface|record|enum)\s+(\w+)")


def annotations_in(code, raw, a, b):
    """code[a:b] 의 `@이름(인자)` 를 순서대로. 인자는 원문 그대로다."""
    out, i = [], a
    while True:
        m = re.compile(r"@([\w.]+)").search(code, i, b)
        if not m:
            return out
        name = m.group(1).split(".")[-1]
        j = m.end()
        while j < b and code[j] in " \t\r\n":
            j += 1
        args = ""
        if j < b and code[j] == "(":
            k = match_close(code, j)
            if k < 0:
                k = b - 1
            args = raw[j + 1:k]
            i = k + 1
        else:
            i = m.end()
        if name != "interface":
            out.append({"name": name, "args": args, "offset": m.start()})


def strip_annotations(code, a, b):
    """code[a:b] 에서 어노테이션을 지운 문자열."""
    out, i = [], a
    while i < b:
        if code[i] == "@" and not code.startswith("@interface", i):
            m = re.compile(r"@[\w.]+").match(code, i)
            j = m.end() if m else i + 1
            k = j
            while k < b and code[k] in " \t\r\n":
                k += 1
            if k < b and code[k] == "(":
                c = match_close(code, k)
                j = (c + 1) if c >= 0 else b
            out.append(" ")
            i = j
        else:
            out.append(code[i])
            i += 1
    return "".join(out)


def ann_strings(args):
    """어노테이션 인자 원문의 문자열 리터럴 목록."""
    return [s.replace('\\"', '"') for s in re.findall(r'"((?:[^"\\]|\\.)*)"', args)]


def ann_value(args, key):
    """`key = 값` 의 원문 값. 없으면 None."""
    m = re.search(r"\b%s\s*=\s*" % re.escape(key), args)
    if not m:
        return None
    rest = args[m.end():]
    if rest.startswith("{"):
        end = match_close(rest, 0, "{", "}")
        return rest[:end + 1] if end >= 0 else rest
    parts = split_top(rest)
    return parts[0] if parts else rest.strip()


def find_ann(anns, *names):
    for a in anns:
        if a["name"] in names:
            return a
    return None


def _param(code_p, raw_p):
    anns = annotations_in(code_p, raw_p, 0, len(code_p))
    rest = strip_annotations(code_p, 0, len(code_p)).split()
    rest = [w for w in rest if w != "final"]
    if len(rest) < 2:
        return None
    return {"name": rest[-1], "type": " ".join(rest[:-1]).replace(" ", ""), "annotations": anns}


def _params(code, raw, a, b):
    out, pos = [], a
    for part in split_top(code[a:b]):
        idx = code.find(part, pos)
        p = _param(part, raw[idx:idx + len(part)])
        pos = idx + len(part)
        if p:
            out.append(p)
    return out


class JavaType:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def method(self, name, argc=None):
        """이름이 같은 오버로드가 있으면 인자 수가 맞는 것을 고른다 — save(ctx) 가 save(ctx, ttl) 에 위임하는 모양."""
        same = [m for m in self.methods if m["name"] == name]
        if argc is not None:
            for m in same:
                if len(m.get("params") or []) == argc:
                    return m
        return same[0] if same else None


def parse_file(raw, rel):
    """파일 하나의 최상위 타입 목록 (중첩 타입은 같은 목록에 이름만 다르게 들어간다)."""
    code = strip_java(raw)
    pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", code, re.M)
    imports = {m.group(1).split(".")[-1]: m.group(1)
               for m in re.finditer(r"^\s*import\s+(?:static\s+)?([\w.]+)\s*;", code, re.M)}
    static_imports = {m.group(1).split(".")[-1]: m.group(1)
                      for m in re.finditer(r"^\s*import\s+static\s+([\w.]+)\s*;", code, re.M)}
    types = []
    _scan_types(code, raw, rel, 0, len(code), pkg.group(1) if pkg else "", imports, static_imports, types, None)
    return types


def _scan_types(code, raw, rel, a, b, pkg, imports, static_imports, out, outer):
    i = a
    while True:
        m = TYPE_KW.search(code, i, b)
        if not m:
            return
        # 타입 선언 앞 경계: 직전의 ; } { 또는 구간 시작
        prev = max(code.rfind(";", a, m.start()), code.rfind("}", a, m.start()), code.rfind("{", a, m.start()))
        head_start = prev + 1 if prev >= a else a
        brace = code.find("{", m.end(), b)
        if brace < 0:
            return
        close = match_close(code, brace, "{", "}")
        if close < 0:
            return
        header = code[m.end():brace]
        anns = annotations_in(code, raw, head_start, m.start())
        kind, name = m.group(1), m.group(2)
        ext = re.search(r"\bextends\s+([\w.<>, ]+?)(?:\bimplements\b|$)", header)
        impl = re.search(r"\bimplements\s+([\w.<>, ]+)$", header.strip())
        t = JavaType(name=name, kind=kind, package=pkg, file=rel, line=line_of(raw, m.start()),
                     annotations=anns, imports=imports, static_imports=static_imports, outer=outer,
                     extends=[x.split("<")[0].strip() for x in split_top(ext.group(1))] if ext else [],
                     implements=[x.split("<")[0].strip() for x in split_top(impl.group(1))] if impl else [],
                     fields={}, field_list=[], methods=[], raw=raw, code=code, body=(brace, close),
                     constants={})
        if kind == "record":
            po = code.find("(", m.end(), brace)
            pc = match_close(code, po) if po >= 0 else -1
            if po >= 0 and pc > 0:
                for p in _params(code, raw, po + 1, pc):
                    f = {"name": p["name"], "type": p["type"], "annotations": p["annotations"],
                         "line": line_of(raw, po)}
                    t.fields[f["name"]] = f["type"]
                    t.field_list.append(f)
        out.append(t)
        _members(t, code, raw, brace + 1, close, pkg, imports, static_imports, out)
        i = close + 1


def _members(t, code, raw, a, b, pkg, imports, static_imports, out):
    if t.kind == "enum":
        semi = _top_semicolon(code, a, b)
        if semi < 0:
            return
        a = semi + 1
    seg, i, paren = a, a, 0
    while i < b:
        ch = code[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
        elif ch == ";" and paren == 0:
            _member(t, code, raw, seg, i, None)
            seg = i + 1
        elif ch == "{" and paren == 0:
            header = code[seg:i]
            if TYPE_KW.search(strip_annotations(code, seg, i)):
                close = match_close(code, i, "{", "}")
                _scan_types(code, raw, t.file, seg, close + 1, pkg, imports, static_imports, out, t.name)
                i = close + 1
                seg = i
                continue
            if "=" in _outside_parens(header):
                # 필드 초기화의 배열·람다 블록 — 문장 끝 `;` 까지 간다
                close = match_close(code, i, "{", "}")
                semi = code.find(";", close, b)
                _member(t, code, raw, seg, semi if semi > 0 else close, None)
                i = (semi if semi > 0 else close) + 1
                seg = i
                continue
            close = match_close(code, i, "{", "}")
            _member(t, code, raw, seg, i, (i, close))
            i = close + 1
            seg = i
            continue
        i += 1


def _outside_parens(s):
    out, depth = [], 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _top_semicolon(code, a, b):
    depth = 0
    for k in range(a, b):
        ch = code[k]
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
        elif ch == ";" and depth == 0:
            return k
    return -1


def _member(t, code, raw, a, b, body):
    text = code[a:b]
    if not text.strip():
        return
    anns = annotations_in(code, raw, a, b)
    # 선두 어노테이션만 떼어내고 나머지(파라미터 어노테이션 포함)는 그대로 둔다
    lead_end = a
    for an in anns:
        if code[lead_end:an["offset"]].strip():
            break
        k = an["offset"] + 1 + len(re.match(r"[\w.]+", code[an["offset"] + 1:]).group(0))
        while k < b and code[k] in " \t\r\n":
            k += 1
        if k < b and code[k] == "(":
            k = match_close(code, k) + 1
        lead_end = k
    lead = [an for an in anns if an["offset"] < lead_end]
    rest_code = code[lead_end:b]
    po = _first_top_paren(rest_code)
    start_line = line_of(raw, lead_end + (len(rest_code) - len(rest_code.lstrip())))
    if po >= 0 and "=" not in _outside_parens(rest_code[:po]):
        head = rest_code[:po].split()
        head = [w for w in head if w not in MODIFIERS]
        if head and head[0].startswith("<"):
            head = head[1:]
        if len(head) < 2:
            return  # 생성자·초기화 블록
        pc = match_close(rest_code, po)
        params = _params(code, raw, lead_end + po + 1, lead_end + pc) if pc > 0 else []
        t.methods.append({"name": head[-1], "returnType": "".join(head[:-1]), "annotations": lead,
                          "params": params, "line": start_line, "body": body,
                          "static": " static " in " %s " % rest_code[:po]})
        return
    words = _outside_parens(rest_code.split("=")[0]).split()
    if " static " in " %s " % " ".join(words):
        cm = re.match(r"\s*(?:\w+\s+)*?(\w[\w<>\[\],.? ]*?)\s+(\w+)\s*=\s*(.+)$", rest_code, re.S)
        if cm:
            t.constants[cm.group(2)] = {"type": cm.group(1).split()[-1], "line": start_line,
                                        "value_raw": raw[lead_end:b].split("=", 1)[1].strip()}
        return
    words = [w for w in words if w not in MODIFIERS]
    if len(words) >= 2:
        f = {"name": words[-1], "type": "".join(words[:-1]), "annotations": lead, "line": start_line}
        t.fields[f["name"]] = f["type"]
        t.field_list.append(f)


def _first_top_paren(s):
    depth = 0
    for k, ch in enumerate(s):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "(" and depth <= 0:
            return k
    return -1


class Index:
    """저장소 전체 Java 타입 색인. 같은 단순 이름이 여럿이면 Java 스코프 순서로 고른다."""

    def __init__(self, root):
        self.root = Path(root)
        self.types = []
        for g in SOURCE_GLOBS:
            for p in sorted(self.root.glob(g)):
                rel = p.relative_to(self.root).as_posix()
                if "/build/" in rel or "/bin/" in rel:
                    continue
                try:
                    raw = p.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for t in parse_file(raw, rel):
                    t.module = rel.split("/")[1] if rel.startswith("apps/") else rel.split("/")[0]
                    t.service = t.module
                    self.types.append(t)
        self.by_name = {}
        for t in self.types:
            self.by_name.setdefault(t.name, []).append(t)

    def get(self, name, near=None):
        parts = re.sub(r"<.*$", "", (name or "").strip()).replace("[]", "").replace("...", "").split(".")
        name, qual = parts[-1], (parts[-2] if len(parts) > 1 else None)
        cands = self.by_name.get(name, [])
        if len(cands) <= 1:
            return cands[0] if cands else None
        if qual and qual[:1].isupper():
            # Outer.Item — 바깥 타입 이름이 적혀 있으면 그 바깥의 중첩 타입만 본다
            cands = [c for c in cands if c.outer == qual] or cands
        if near is not None:
            # Java 스코프 순서: 같은 파일(중첩 타입) → import → 같은 패키지 → 같은 모듈 → 공통 모듈.
            # 흔한 중첩 이름(Item 등)이 다른 서비스 파일의 같은 이름으로 풀리면 응답 필드가 엉뚱한 DTO 로 채워진다
            for c in cands:
                if c.file == near.file:
                    return c
            imp = near.imports.get(qual if qual and qual[:1].isupper() else name)
            if imp:
                for c in cands:
                    owner = "%s.%s" % (c.package, c.outer) if c.outer else c.package
                    if "%s.%s" % (owner, c.name) == imp or (qual and owner == imp):
                        return c
            for c in cands:
                if c.package == near.package and not c.outer:
                    return c
            for c in cands:
                if c.module == near.module:
                    return c
            for c in cands:
                if c.module in ("common", "internal-client", "external-client"):
                    return c
        return cands[0]

    def implementations(self, iface):
        return [t for t in self.types if iface.name in t.implements]

    def has(self, t, *ann):
        return any(a["name"] in ann for a in t.annotations)
