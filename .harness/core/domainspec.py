"""도메인 API 필드 명세의 검증·파생 규칙 — 단일 소유자 (ADR 0029 3단계, 스펙 0005).

예전엔 같은 규칙(예약어 테이블·타입 맵·lowerCamelCase·자동 생성 필드·Dtm/Dt 접미어)이
셸 add-api.sh 와 commands/new_api.py 두 벌이었다(중복 ②). 이제 여기 하나가 소유하고
`harness add-api`(결정적 템플릿 렌더)와 `harness new-api`(AI 파이프라인)가 함께 쓴다.

거부 규칙의 "왜" 는 셸판에서 그대로 가져왔다:
- SQL 예약어 테이블명 거부 — `FROM order` 는 컴파일이 아니라 첫 쿼리에서 터진다. 따옴표로
  감싸지 않는 이유: 규칙이 H2/MySQL 에서 갈리고 이후 모든 수기 쿼리가 같은 함정을 밟는다.
- 시각 필드 접미어는 강제다 (glossary.md 약어표: 일시 → dtm, 일 → dt). 자동으로 붙이지 않고
  거부한다 — 이름은 Entity·DTO 2종·XML·schema.sql·테스트에 동시에 박힌다.
- 컬럼마다 논리명이 있어야 한다 (`=논리명`, 없으면 glossary.md 의 물리명↔논리명 표에서 찾는다) —
  schema.sql 의 `COMMENT '논리명'` 이 되고, 없으면 거부한다 (ADR 0072). `--` 주석이 아닌 이유:
  DDL 을 적용하면 주석은 사라지고 DB 도구·ERD 는 REMARKS 만 읽는다. 설명(`#설명`)은 값의 의미가
  이름만으로 안 읽히는 컬럼에만 `COMMENT '논리명 (설명)'` 으로 덧붙는다 — 선택이다.
"""

import re
import unicodedata

from core.errors import UsageError

RESERVED_TABLES = frozenset("""
order group user table select from where index key desc asc primary references
check default column values insert update delete create drop alter join union having
case when then else end is null not and or like in between exists all any distinct
as on by into set add constraint level mode option rank system partition range
""".split())

TYPE_MAP = {  # 자바 타입 → SQL 타입
    "String": lambda size: f"VARCHAR({size or 255})",
    "Long": lambda size: "BIGINT",
    "Integer": lambda size: "INT",
    "Boolean": lambda size: "BOOLEAN",
    "BigDecimal": lambda size: "DECIMAL(18,2)",
    "LocalDate": lambda size: "DATE",
    "LocalDateTime": lambda size: "DATETIME",
}

NAME_RE = re.compile(r"^[a-z][a-zA-Z0-9]*$")
TABLE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
DOMAIN_RE = re.compile(r"^[a-z][a-z0-9]*$")
AUTO_FIELDS = ("id", "registerDtm", "updateDtm")


def split_logical(raw):
    """'명세=논리명#설명' → (명세, 논리명, 설명). 논리명·설명은 안쪽 공백을 지키고 양끝만 다듬는다."""
    spec, _, rest = raw.partition("=")
    logical, _, desc = rest.partition("#")
    return spec, logical.strip(), desc.strip()


def parse_fields(spec):
    """'이름:타입[!][:크기][=논리명[#설명]]' 콤마 목록 → [{name,jtype,stype,required,size,logical,desc}].
    거부는 UsageError. logical 은 비어 있을 수 있다 — resolve_logical 이 glossary 로 채우거나 거부한다."""
    fields = []
    for raw in (spec or "").split(","):
        has_eq = "=" in raw
        raw, logical, desc = split_logical(raw)
        item = raw.replace(" ", "")
        if not item:
            if has_eq:
                raise UsageError(f"필드 명세 형식 오류 — '={logical}' (이름:타입[!][:크기][=논리명[#설명]])")
            continue
        if has_eq and not logical:
            raise UsageError(f"'=' 뒤의 논리명이 비었다 — '{item}'")
        parts = item.split(":")
        if len(parts) < 2:
            raise UsageError(f"필드 명세 형식 오류 — '{raw}' (이름:타입[!][:크기])")
        name, ftype = parts[0], parts[1]
        size = parts[2] if len(parts) > 2 else ""
        required = ftype.endswith("!")
        if required:
            ftype = ftype[:-1]
        if not NAME_RE.match(name):
            raise UsageError(f"필드명은 lowerCamelCase 여야 한다 — '{name}'")
        if name in AUTO_FIELDS:
            raise UsageError(f"'{name}' 은 자동 생성된다. --fields 에 넣지 않는다")
        if ftype not in TYPE_MAP:
            raise UsageError(f"지원하지 않는 타입 — '{ftype}'",
                             hint=" / ".join(TYPE_MAP))
        if ftype == "LocalDateTime" and not name.endswith("Dtm"):
            fixed = re.sub(r"(At|Time|Datetime|DateTime)$", "", name) + "Dtm"
            raise UsageError(f"LocalDateTime 필드는 'Dtm' 으로 끝나야 한다 — '{name}'",
                             hint=f"glossary.md 약어표: 일시 → dtm (접미어). 컬럼명은 필드명을 그대로 snake 변환한 값이다 "
                                  f"(expireDtm → expire_dtm). → --fields 에서 '{name}' 을 '{fixed}' 으로 바꾼다")
        if ftype == "LocalDate" and not name.endswith("Dt"):
            fixed = re.sub(r"(At|Date|Day)$", "", name) + "Dt"
            raise UsageError(f"LocalDate 필드는 'Dt' 로 끝나야 한다 — '{name}'",
                             hint=f"glossary.md 약어표: 일/일자/날짜 → dt (접미어). 예: expireDt → expire_dt. "
                                  f"→ --fields 에서 '{name}' 을 '{fixed}' 로 바꾼다")
        fields.append({"name": name, "jtype": ftype,
                       "stype": TYPE_MAP[ftype](size), "required": required, "size": size,
                       "logical": logical, "desc": desc})
    if not fields:
        raise UsageError("--fields 가 비었다")
    return fields


_GLOSSARY_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*[^|]*\|\s*`?([^`|]+?)`?\s*\|\s*`?([^`|]*?)`?\s*\|")


def glossary_logical_map(path):
    """glossary.md 의 `| 논리명 | 동의어 | 물리명 | 약어 | …` 행 → {물리명·약어·snake(물리명): 논리명}.
    파일이 없으면 빈 dict — 생성기는 그때 `=논리명` 만 받는다."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _GLOSSARY_ROW.match(line)
                if not m:
                    continue
                logical, phys, abbr = m.group(1), m.group(2).strip(), m.group(3).strip()
                if logical in ("논리명", "") or set(logical) <= set("-: ") or phys in ("-", ""):
                    continue
                for k in (phys, snake(phys), abbr if abbr not in ("-", "") else None):
                    if k and k not in out:
                        out[k] = logical
    except OSError:
        return {}
    return out


def resolve_logical(fields, glossary):
    """logical 이 빈 필드를 glossary(물리명→논리명)로 채운다. 남으면 UsageError — 논리명 없는 컬럼은 만들지 않는다."""
    missing = []
    for f in fields:
        if f.get("logical"):
            continue
        f["logical"] = glossary.get(f["name"]) or glossary.get(snake(f["name"])) or ""
        if not f["logical"]:
            missing.append(f["name"])
    if missing:
        raise UsageError(f"논리명이 없는 필드 — {', '.join(missing)}",
                         hint="--fields 에 '이름:타입=논리명' 으로 적거나 glossary.md 에 물리명↔논리명을 먼저 등록한다. "
                              "schema.sql 의 모든 컬럼은 COMMENT '논리명' 을 가진다 (persistence.md `### DDL 주석`, ADR 0072). "
                              "값의 의미 설명이 꼭 필요한 컬럼만 '=논리명#설명' 으로 괄호 설명을 덧붙인다")
    return fields


def sql_str(text):
    """SQL 문자열 리터럴 — 작은따옴표만 두 개로 (COMMENT 본문)."""
    return text.replace("'", "''")


def comment_text(logical, desc=None):
    """COMMENT 본문 — 논리명, 설명이 있으면 `논리명 (설명)`. 설명은 값의 의미가 이름만으로 안 읽히는 컬럼에만 (ADR 0072)."""
    return f"{logical} ({desc})" if desc else logical


def ddl_rows(rows):
    """[(정의, 논리명, 설명|None, 뒤에 콤마?)] → `COMMENT '논리명[ (설명)]'` 을 같은 열에 맞춘 DDL 줄들.
    논리명은 모든 컬럼에 COMMENT 로 간다 — `--` 주석은 DDL 을 적용하면 사라지고 DB 도구·ERD 는 REMARKS 만
    읽는다. 설명은 괄호로 덧붙이되 필요한 컬럼에만 — 전 컬럼에 설명을 달면 꼭 필요한 컬럼이 묻힌다 (ADR 0072)."""
    width = max(display_width(d) for d, *_ in rows)
    return "".join(f"    {d}{' ' * (width - display_width(d))} COMMENT '{sql_str(comment_text(l, desc))}'{',' if c else ''}\n"
                   for d, l, desc, c in rows)


def display_width(text):
    """고정폭 글꼴 기준 표시 폭 — 한글·전각은 2칸. 정의부에 한글이 들 때도 COMMENT 열을 맞추는 데 쓴다."""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def validate_table(table, domain):
    table = table or domain
    if table in RESERVED_TABLES:
        raise UsageError(f"'{table}' 은 SQL 예약어라 테이블명으로 쓸 수 없다.",
                         hint=f"--table 로 다른 이름을 준다 (예: --table={domain}_info, --table={domain}s). "
                              f"도메인명·클래스명·API 경로는 '{domain}' 그대로 유지된다.")
    if not TABLE_RE.match(table):
        raise UsageError(f"테이블명은 소문자 [a-z0-9_] 만 허용 — '{table}'")
    return table


def validate_domain(domain):
    if not DOMAIN_RE.match(domain):
        raise UsageError(f"도메인명은 소문자 [a-z0-9] 만 허용 (단수형 권장) — '{domain}'")
    return domain


def snake(name):
    return re.sub(r"([A-Z])", r"_\1", name).lower()


def kebab(name):
    """k8s 리소스명 등 — snake() 와 같은 규칙, 구분자만 -(소문자/숫자/- 만 허용)."""
    return re.sub(r"([A-Z])", r"-\1", name).lower()


def pascal_first(name):
    """coupon → Coupon (첫 글자만)."""
    return name[:1].upper() + name[1:]
