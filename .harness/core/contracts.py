"""제공 계약 소비자 가드 — contracts.md 제공 표를 변경분과 대조한다.

contracts.md 제공 표는 "누가 이 엔드포인트를 읽는가"를 기록하지만, 지금까지
그 표를 **읽는 기계가 없었다.** 백엔드가 응답 DTO·컨트롤러를 바꿔도 아무도
표를 들추지 않으면 등록의 값이 절반이다 — 등록만 있고 소비가 없는 자료구조는
이 저장소가 여러 번 잡아낸 fail-open 부류다. (표 자체가 생긴 계기도 같은 사고다:
createdAt → registerDtm 개명에 제공 측 테스트 17건이 전부 통과했다.)

판정 방식: 제공 표의 엔드포인트 경로 → 그 경로를 선언한 컨트롤러의
@RequestMapping → 컨트롤러가 속한 도메인 디렉토리. 변경 파일이 그 안이면
"소비자 영향 가능"으로 **표시**한다. 차단하지 않는다 — 파괴적인지 아닌지는
diff 를 읽어야 아는 판단 작업이라 사람/에이전트 몫이다 (ADR 0004 와 같은 선).

한계 (아는 척하지 않는다):
- 도메인 디렉토리 기준이라 resources 쪽(mapper XML 의 컬럼 alias 변경 등)은 못 본다
- 엔드포인트를 컨트롤러에 매핑하지 못하면 unmapped 로 **남긴다** — 못 본 것을
  "영향 없음"으로 침묵하면 이 가드가 지키려는 것과 같은 구멍이 된다
"""

import re
from pathlib import Path, PurePosixPath

from core import log

_log = log.get("contracts")

CONTRACTS_RELPATH = Path("claude_docs") / "contracts.md"
_PROVIDE_HEADER = "## 이 저장소가 제공하는 계약"
# 생성기·문서가 쓰는 경로 모양 그대로 — /v1/notices, /v1/notices/{id}
_PATH_RE = re.compile(r"/v\d+/[A-Za-z0-9/_{}.-]*[A-Za-z0-9}]")
# 빌드 산출물·의존성·하네스 자산은 대상 코드가 아니다. `.claude/`(생성기 템플릿)를
# 빼지 않으면 `@RequestMapping("/v1/@@API_PATH@@")` 같은 플레이스홀더 컨트롤러가
# 후보에 섞인다 — 지금은 안 맞지만 매핑 기준이 접두 비교라 남겨둘 이유가 없다.
_EXCLUDE_PARTS = {"build", ".gradle", "bin", "out", "node_modules", "_workspace",
                  ".git", ".claude", ".cursor"}


def provider_rows(root):
    """제공 표의 실제 행만 — 자리표시자((없음))·헤더·구분선은 행이 아니다."""
    ct = root / CONTRACTS_RELPATH
    if not ct.is_file():
        return []
    in_section = False
    rows = []
    for line in ct.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("## "):
            in_section = line.strip() == _PROVIDE_HEADER
            continue
        if not in_section or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0].startswith("---") or cells[0] == "엔드포인트":
            continue
        m = _PATH_RE.search(cells[0])
        # 자리표시자 행(`*(없음 — 첫 소비자가 생기면 등록한다)*`)에는 경로가 없어
        # 여기서 함께 걸러진다. 처음엔 "(없음" 문자열 필터를 따로 뒀는데, 변이
        # 확인에서 그 줄을 지워도 아무 케이스가 깨지지 않았다 — 죽은 방어라 걷었다.
        if not m:  # 경로가 없는 행은 계약으로 판정할 수 없다 — 조용히 버리지 않고 로그만
            _log.debug("제공 표 행에서 경로를 찾지 못했다: %s", cells[0])
            continue
        rows.append({"endpoint": m.group(0), "consumer": cells[1] or "미확인"})
    return rows


def is_controller(rel):
    """매핑 후보 컨트롤러 파일인가 — 루트 상대 posix 경로로 판정한다.

    작업 트리 밖(spec-check 가 merge-base 의 트리를 읽을 때)도 같은 기준을 쓰도록 떼어 냈다.
    기준이 두 벌이면 한쪽만 고쳐져 두 판정이 서로 다른 컨트롤러를 본다 (스펙 0176).
    """
    p = PurePosixPath(rel)
    return p.name.endswith("Controller.java") and not _EXCLUDE_PARTS.intersection(p.parts)


def bases_from(sources):
    """(루트 상대 posix 경로, 본문) 쌍들에서 {@RequestMapping 베이스 경로: 도메인 디렉토리}.

    도메인 디렉토리는 컨트롤러 파일의 부모다 — 관례상 `…/notice/controller/` 에
    있으므로 부모가 `controller` 면 한 단계 더 올라간다 (dto·service 형제 포함).
    """
    bases = {}
    for rel, text in sources:
        m = re.search(r'@RequestMapping\(\s*(?:value\s*=\s*)?"([^"]+)"', text)
        if not m:
            continue
        parent = PurePosixPath(rel).parent
        domain_dir = parent.parent if parent.name == "controller" else parent
        bases[m.group(1).rstrip("/")] = domain_dir.as_posix()
    return bases


def controller_bases(root):
    """작업 트리의 컨트롤러로 만든 {@RequestMapping 베이스 경로: 도메인 디렉토리(루트 상대 posix)}."""
    def sources():
        for f in root.rglob("*Controller.java"):
            rel = f.relative_to(root).as_posix()
            if not is_controller(rel):
                continue
            try:
                yield rel, f.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
    return bases_from(sources())


def _match(root, changed_paths, extra_bases=None):
    """제공 표 행 × 변경 파일 대조의 본체. 결과 행에 도메인 디렉토리(`domain_dir`)를 함께 둔다."""
    rows = provider_rows(Path(root))
    if not rows:
        return None
    bases = dict(extra_bases or {})
    bases.update(controller_bases(Path(root)))
    impacted, unmapped, seen = [], [], set()
    for row in rows:
        # `{id}` 앞까지가 매핑 기준 — 단건 행도 같은 컨트롤러로 간다
        stem = row["endpoint"].split("{")[0].rstrip("/")
        best = ""
        for base, ddir in bases.items():
            if (stem == base or stem.startswith(base + "/")) and len(base) > len(best):
                best, best_dir = base, ddir
        if not best:
            unmapped.append(row["endpoint"])
            continue
        for p in changed_paths:
            if p == best_dir or p.startswith(best_dir + "/"):
                key = (p, row["endpoint"])
                if key not in seen:  # 목록·단건 행이 같은 파일을 두 번 고발하지 않는다
                    seen.add(key)
                    impacted.append({"path": p, "endpoint": row["endpoint"],
                                     "consumer": row["consumer"], "domain_dir": best_dir})
    return {"rows": len(rows), "impacted": impacted, "unmapped": unmapped}


def evaluate(root, changed_paths, extra_bases=None):
    """제공 표 행 × 변경 파일 대조. 표가 비었으면 None — 판정할 계약이 없다.

    도메인 디렉토리 전체를 본다 — check 의 소비자 영향 표시는 service·mapper 변경도 응답을
    바꿀 수 있어 넓게 잡는다. spec-check 는 계약 계층만 보는 evaluate_contract_layer 를 쓴다.

    extra_bases: 작업 트리 밖에서 읽은 매핑(bases_from 의 결과)을 더한다. 작업 트리의 매핑이
    앞선다. 경로를 바꾼 변경(`/v1/orders` → `/v2/orders`)은 작업 트리에서 표의 경로를 잃으므로,
    spec-check 가 merge-base 의 컨트롤러로 그 자리를 메운다 (스펙 0176).
    """
    res = _match(root, changed_paths, extra_bases)
    if res is not None:
        for hit in res["impacted"]:
            del hit["domain_dir"]
    return res


def in_contract_layer(path, domain_dir):
    """도메인 디렉토리 안에서 API 계약 계층인가 — `controller/`·`dto/` 아래, 또는 `controller/`
    없이 도메인 디렉토리에 바로 놓인 컨트롤러 파일 (bases_from 의 부모 판정과 같은 자리).

    근거는 `conventions/persistence.md` 의 "dto 는 API 계약" 이다. service·repository·mapper 는
    계약 계층이 아니다. 이름 규칙(`*Response`)으로 고르지 않는다 (스펙 0176 · ADR h0148).
    """
    rest = PurePosixPath(path).relative_to(domain_dir).parts if path.startswith(domain_dir + "/") else ()
    if not rest:
        return False
    if rest[0] in ("controller", "dto"):
        return len(rest) > 1
    return len(rest) == 1 and is_controller(path)


def evaluate_contract_layer(root, changed_paths, extra_bases=None):
    """evaluate 와 같은 모양이되 impacted 를 계약 계층(in_contract_layer)으로 좁힌다 — spec-check 용."""
    res = _match(root, changed_paths, extra_bases)
    if res is not None:
        res["impacted"] = [dict((k, v) for k, v in h.items() if k != "domain_dir")
                           for h in res["impacted"] if in_contract_layer(h["path"], h["domain_dir"])]
    return res
