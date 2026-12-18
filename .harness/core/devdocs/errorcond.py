"""오류 발생 조건 추적 (스펙 0054).

던지는 지점(또는 오류코드를 고르는 지점)에서 바깥 블록으로 올라가며 코드에 적힌 조건만 모은다.
대상은 `if`·`else`·`switch/case`·`catch`·반복·`orElseThrow`·삼항이다. 조건마다 코드 원문과, 정해진 규칙으로
옮긴 한국어 문장을 함께 남긴다. 규칙에 없는 모양은 원문을 그대로 보이고 뜻을 지어내지 않는다.
"""

import re

from core.devdocs.model import line_of, match_close, split_top

JDK = {"Boolean", "Integer", "Long", "String", "Math", "Optional", "Objects", "TimeUnit", "ChronoUnit", "HttpStatus", "StandardCharsets"}
KW = re.compile(r"^(?:if|for|while|switch|catch|synchronized|return|throw|new|else|try|do|case|default)$")
CMP = (("==", "%s 값이 %s 와 같을 때", "%s 값이 %s 와 다를 때"), ("!=", "%s 값이 %s 와 다를 때", "%s 값이 %s 와 같을 때"),
       (">=", "%s 값이 %s 이상일 때", "%s 값이 %s 보다 작을 때"), ("<=", "%s 값이 %s 이하일 때", "%s 값이 %s 보다 클 때"),
       (">", "%s 값이 %s 보다 클 때", "%s 값이 %s 이하일 때"), ("<", "%s 값이 %s 보다 작을 때", "%s 값이 %s 이상일 때"))


def q(s):
    s = re.sub(r"\s+", " ", s).strip()
    return "`%s`" % (s if len(s) <= 80 else s[:77] + "…")


def _unparen(s):
    s = s.strip()
    while s.startswith("(") and match_close(s, 0) == len(s) - 1:
        s = s[1:-1].strip()
    return s


def _split_bool(s, op):
    """괄호 밖의 && 또는 || 로 나눈다."""
    parts, depth, cur, i = [], 0, [], 0
    while i < len(s):
        ch = s[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth == 0 and s.startswith(op, i):
            parts.append("".join(cur))
            cur, i = [], i + len(op)
            continue
        cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def translate(cond, neg=False):
    """조건식 → 한국어. 아는 모양만 옮기고, 모르는 모양은 원문을 참·거짓으로만 말한다."""
    c = _unparen(cond)
    for op, word in (("||", " 또는 "), ("&&", " 그리고 ")):
        parts = _split_bool(c, op)
        if len(parts) > 1:
            if neg:   # 드모르간
                word = " 그리고 " if op == "||" else " 또는 "
            return word.join(translate(p, neg) for p in parts)
    if c.startswith("!") and not c.startswith("!="):
        return translate(c[1:], not neg)
    m = re.fullmatch(r"Boolean\.(TRUE|FALSE)\.equals\((.*)\)", c, re.S)
    if m:
        truth = (m.group(1) == "TRUE") != neg
        return "%s 가 %s일 때" % (q(m.group(2)), "참" if truth else "참이 아닐")
    m = re.fullmatch(r"(?:Objects\.equals\((.*),(.*)\)|(.+?)\.equals(?:IgnoreCase)?\((.*)\))", c, re.S)
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) is not None else (m.group(3), m.group(4))
        return "%s 와 %s 가 %s 때" % (q(a), q(b), "다를" if neg else "같을")
    m = re.fullmatch(r"(.+?)\.(isEmpty|isBlank)\(\)", c, re.S)
    if m:
        return "%s 가 %s 때" % (q(m.group(1)), "비어 있지 않을" if neg else "비어 있을")
    m = re.fullmatch(r"(.+?)\s+instanceof\s+([\w.]+)(?:\s+\w+)?", c, re.S)
    if m:
        return "%s 가 %s %s 때" % (q(m.group(1)), q(m.group(2)), "타입이 아닐" if neg else "타입일")
    for op, yes, no in CMP:
        parts = _split_cmp(c, op)
        if parts:
            a, b = parts
            if b == "null":
                return "%s 값이 %s 때" % (q(a), "있을" if (op == "!=") != neg else "없을")
            return (no if neg else yes) % (q(a), q(b))
    return "%s 가 %s 때" % (q(c), "거짓일" if neg else "참일")


def _split_cmp(c, op):
    depth = 0
    for i in range(len(c)):
        ch = c[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and c.startswith(op, i):
            if op in (">", "<") and (c[i + 1:i + 2] in ("=", ">", "<") or c[i - 1:i] in ("=", "!", "<", ">", "-")):
                continue
            if op == "==" and c[i - 1:i] in ("!", "=", "<", ">"):
                continue
            a, b = c[:i].strip(), c[i + len(op):].strip()
            if a and b:
                return a, b
    return None


def enclosing_open(code, pos, lo):
    """pos 를 감싸는 가장 안쪽 { 의 위치."""
    depth = 0
    for k in range(pos - 1, lo, -1):
        if code[k] == "}":
            depth += 1
        elif code[k] == "{":
            if depth == 0:
                return k
            depth -= 1
    return lo


def _boundary_back(code, i, lo):
    """i 앞쪽으로 같은 깊이의 문장 경계(;·{·})를 찾는다. 괄호가 열리면 거기서 멈춘다."""
    depth = 0
    k = i - 1
    while k > lo:
        ch = code[k]
        if ch in ")]":
            depth += 1
        elif ch in "([":
            if depth == 0:
                return k
            depth -= 1
        elif depth == 0 and ch in ";{}":
            return k
        k -= 1
    return lo


def _open_of(code, close_at, lo):
    depth = 0
    for k in range(close_at, lo, -1):
        if code[k] == "}":
            depth += 1
        elif code[k] == "{":
            depth -= 1
            if depth == 0:
                return k
    return -1


def _open_paren(code, close_at, lo):
    depth = 0
    for k in range(close_at, lo, -1):
        if code[k] == ")":
            depth += 1
        elif code[k] == "(":
            depth -= 1
            if depth == 0:
                return k
    return -1


def _header(code, brace_at, lo):
    s = _boundary_back(code, brace_at, lo)
    return code[s + 1:brace_at].strip(), s


def _ternary(raw_args, name):
    """`cond ? A : B` 안에서 name 이 어느 갈래인지."""
    top = raw_args
    depth, qpos = 0, -1
    for i, ch in enumerate(top):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "?" and depth == 0:
            qpos = i
            break
    if qpos < 0:
        return None
    depth, cpos = 0, -1
    for i in range(qpos + 1, len(top)):
        ch = top[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == ":" and depth == 0:
            cpos = i
            break
    if cpos < 0:
        return None
    cond = re.sub(r"^(?:return|yield)\s+|^[\w<>?,\[\]\s]*?\b\w+\s*=(?!=)\s*", "", top[:qpos].strip())
    yes, no = top[qpos + 1:cpos], top[cpos + 1:]
    if re.search(r"\b%s\b" % name, yes):
        return {"kind": "ternary", "code": cond + " ?", "text": translate(cond)}
    if re.search(r"\b%s\b" % name, no):
        inner = _ternary(no, name)   # 이어진 삼항
        here = {"kind": "ternary", "code": cond + " : (거짓)", "text": translate(cond, neg=True)}
        return [here] + ([inner] if isinstance(inner, dict) else (inner or []))
    return None


def trace(t, m, pos, name, args_span=None):
    """t.code 의 pos(던지는 식 또는 상수 참조 위치)에서 바깥으로 올라가며 조건을 모은다. 바깥 → 안 순서로 돌려준다."""
    code, raw = t.code, t.raw
    lo = m["body"][0] - 1
    parts = []
    if args_span:
        tern = _ternary(raw[args_span[0]:args_span[1]], name)
        if tern:
            parts.extend(tern if isinstance(tern, list) else [tern])
    # 지점이 든 문장의 머리 — 중괄호 없는 if·case 화살표·else
    s = _boundary_back(code, pos, lo)
    if code[s] == "(":
        # 호출 인자 안 — orElseThrow(() -> new …) 같은 경우
        callee = re.search(r"\.\s*(\w+)\s*$", code[:s])
        if callee and callee.group(1) in ("orElseThrow", "orElseGet", "orElse"):
            st = _boundary_back(code, callee.start(), lo)
            recv = code[st + 1:callee.start()].strip()   # 주석·문자열을 지운 사본 — 원문에는 앞 줄 주석이 섞인다
            recv = re.sub(r"^(?:[\w<>,\s?\[\]]+\s+\w+\s*=\s*|return\s+)", "", recv)
            parts.append({"kind": "optional", "code": recv + ".orElseThrow", "text": "%s 결과가 비어 있을 때" % q(recv)})
            s = st
        elif callee:
            parts.append({"kind": "call", "code": callee.group(1) + "(…)", "text": "%s 호출의 인자로 쓸 때" % q(callee.group(1))})
            s = _boundary_back(code, callee.start(), lo)
    p = s + 1
    while p < pos and code[p].isspace():
        p += 1
    prefix = code[p:pos]
    n0 = len(parts)
    mm = re.match(r"(?:\}\s*)?(?:else\s+)?if\s*\(", prefix)
    if mm:
        o = p + mm.end() - 1
        close = match_close(code, o)
        if close > 0:
            cond = raw[o + 1:close]
            parts.append({"kind": "if", "code": "if (%s)" % _flat(cond), "text": translate(cond)})
    else:
        cm = re.match(r"case\s+(.+?)\s*->", prefix, re.S)
        if cm:
            parts.append(_case(raw[p + cm.start(1):p + cm.end(1)]))
        elif re.match(r"default\s*->", prefix):
            parts.append({"kind": "default", "code": "default ->", "labels": []})
        elif re.match(r"(?:\}\s*)?else\b", prefix) and code[s] == "}":
            parts.append(_else(code, raw, s, lo))
    for x in parts[n0:]:
        x["line"] = line_of(raw, p)
    # 바깥 블록들 — 형제 문장의 (…)·{…} 짝은 건너뛴다
    k = s
    while k > lo:
        ch = code[k]
        if ch == "{":
            head, hs = _header(code, k, lo)
            n1 = len(parts)
            if _classify(head, raw[hs + 1:k].strip(), code, raw, hs, k, pos, lo, parts):
                break
            hl = hs + 1
            while hl < k and code[hl].isspace():
                hl += 1
            for x in parts[n1:]:
                x.setdefault("line", line_of(raw, hl))
            k = hs
            continue
        if ch == "}":
            o = _open_of(code, k, lo)
            k = (o if o > 0 else k) - 1
            continue
        if ch == ")":
            o = _open_paren(code, k, lo)
            k = (o if o > 0 else k) - 1
            continue
        if ch == "(":
            callee = re.search(r"\.\s*(\w+)\s*$", code[:k])
            if callee and callee.group(1) in ("ifPresent", "ifPresentOrElse", "forEach", "filter", "map", "computeIfAbsent"):
                parts.append({"kind": "call", "code": callee.group(1) + "(…)", "text": "%s 콜백 안에서" % q(callee.group(1))})
        k -= 1
    _resolve_switch(parts)
    return list(reversed(parts))


def _flat(s):
    return re.sub(r"\s+", " ", s).strip()


def _case(labels_raw):
    labels = [x.strip() for x in split_top(labels_raw, ",") if x.strip()]
    return {"kind": "case", "code": "case %s ->" % ", ".join(labels), "labels": labels}


def _else(code, raw, k, lo):
    # else 바로 앞의 } 짝 { 의 머리가 if (…) 다
    o = _open_of(code, k, lo)
    if o > 0:
        head, hs = _header(code, o, lo)
        hm = re.match(r"^(?:\}\s*)?(?:else\s+)?if\s*\(", head)
        if hm:
            p0 = code.index("(", hs + 1)
            close = match_close(code, p0)
            cond = raw[p0 + 1:close]
            return {"kind": "else", "code": "else (if (%s) 가 아님)" % _flat(cond), "text": translate(cond, neg=True)}
    return {"kind": "else", "code": "else", "text": "앞의 if 조건이 거짓일 때"}


def _classify(head, head_raw, code, raw, hs, brace, pos, lo, parts):
    """블록 머리 하나를 조건으로 옮긴다. 메서드 머리에 닿으면 True."""
    if re.match(r"^(?:\}\s*)?else\s+if\s*\(", head) or re.match(r"^if\s*\(", head):
        p0 = code.index("(", hs + 1)
        cond = raw[p0 + 1:match_close(code, p0)]
        parts.append({"kind": "if", "code": "if (%s)" % _flat(cond), "text": translate(cond)})
    elif re.match(r"^(?:\}\s*)?else$", head):
        parts.append(_else(code, raw, hs, lo) if code[hs] == "}" else {"kind": "else", "code": "else", "text": "앞의 if 조건이 거짓일 때"})
    elif re.match(r"^case\s+.+->$", head, re.S):
        # 라벨 위치는 주석을 지운 사본에서 찾고, 값은 같은 위치의 원문에서 읽는다 (문자열 라벨이 공백이 되지 않게)
        lead = hs + 1 + len(code[hs + 1:brace]) - len(code[hs + 1:brace].lstrip())
        cm = re.match(r"case\s+(.+?)\s*->", code[lead:brace], re.S)
        parts.append(_case(raw[lead + cm.start(1):lead + cm.end(1)]))
    elif re.match(r"^default\s*->$", head):
        parts.append({"kind": "default", "code": "default ->", "labels": []})
    elif re.match(r"^(?:\w+\s*=\s*|return\s+|yield\s+)?switch\s*\(", head):
        p0 = code.index("(", hs + 1)
        expr = raw[p0 + 1:match_close(code, p0)]
        # 옛 문법 case X: — 지점 앞의 마지막 case 라벨
        if not parts or parts[-1]["kind"] not in ("case", "default"):
            last = None
            for cm in re.finditer(r"\b(case\s+([^:;{}]+?)|default)\s*:", code[brace:pos]):
                last = cm
            if last:
                parts.append(_case(raw[brace + last.start(2):brace + last.end(2)]) if last.group(2)
                             else {"kind": "default", "code": "default:", "labels": []})
        parts.append({"kind": "switch", "expr": _flat(expr)})
    elif re.match(r"^(?:\}\s*)?catch\s*\(", head):
        types = re.match(r"^(?:\}\s*)?catch\s*\(\s*(?:final\s+)?([\w.|\s]+?)\s+\w+\s*\)$", head_raw, re.S)
        tt = _flat(types.group(1)) if types else "예외"
        parts.append({"kind": "catch", "code": "catch (%s)" % tt, "text": "%s 예외가 났을 때" % q(tt)})
    elif re.match(r"^(?:for|while)\s*\(", head):
        p0 = code.index("(", hs + 1)
        hdr = raw[p0 + 1:match_close(code, p0)]
        parts.append({"kind": "loop", "code": "%s (%s)" % (head.split("(")[0].strip(), _flat(hdr)),
                      "text": "%s 를 도는 반복 안에서" % q(hdr)})
    elif re.match(r"^(?:\}\s*)?(?:try|finally|do|static|synchronized\b.*)$", head) or head.endswith("->"):
        pass
    elif brace <= lo + 1 or re.search(r"\)\s*(?:throws\s+[\w.,\s]+)?$", head):
        return True   # 메서드 머리(또는 생성자·익명 클래스) — 여기서 멈춘다
    return False


def _resolve_switch(parts):
    """case 를 바로 바깥 switch 식과 합쳐 문장으로 만든다. parts 는 안 → 바깥 순서다."""
    for i, p in enumerate(parts):
        if p["kind"] not in ("case", "default") or "text" in p:
            continue
        sw = next((x for x in parts[i + 1:] if x["kind"] == "switch"), None)
        expr = sw["expr"] if sw else "switch 식"
        if sw and sw.get("line"):
            p["switchLine"] = sw["line"]
        if p["kind"] == "case":
            short = ["`%s`" % l.split(".")[-1] for l in p["labels"]]
            p["text"] = "%s 결과가 %s 일 때" % (q(expr), "·".join(short))
            p["code"] = "switch (%s) %s" % (expr, p["code"])
        else:
            p["text"] = "%s 결과가 위의 case 에 해당하지 않을 때 (default)" % q(expr)
            p["code"] = "switch (%s) default" % expr
    parts[:] = [p for p in parts if p["kind"] != "switch"]


def sentence(parts):
    if not parts:
        return None
    return ", 그리고 ".join(p["text"] for p in parts)


def constants_in(parts):
    """조건에 나온 `Type.CONST` — 관련 Enum·상수 근거를 찾을 재료."""
    out = []
    for p in parts:
        for lab in p.get("labels") or []:
            out.append(lab)
        for mm in re.finditer(r"\b([A-Z]\w+)\.([A-Z][A-Z0-9_]{2,})\b", p.get("code") or ""):
            if mm.group(1) not in JDK:
                out.append(mm.group(0))
    return list(dict.fromkeys(out))


def comments_above(raw_lines, line, limit=4):
    """줄 바로 위에 붙은 `//` 주석 — 빈 줄에서 멈춘다. (줄 번호, 본문)."""
    out = []
    k = line - 2
    while k >= 0 and len(out) < limit:
        s = raw_lines[k].strip()
        if s.startswith("//"):
            out.append((k + 1, s.lstrip("/").strip()))
            k -= 1
            continue
        break
    return list(reversed(out))


def stmt_line(t, m, pos):
    """지점이 든 문장(또는 case·if 머리)이 시작하는 줄."""
    code = t.code
    s = _boundary_back(code, pos, m["body"][0] - 1)
    k = s + 1
    while k < pos and code[k] in " \t\r\n":
        k += 1
    return line_of(t.raw, k)
