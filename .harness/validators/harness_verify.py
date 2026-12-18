"""하네스 정합성 검증 — verify 정합성 항목(①~⑬)의 단일 소유자 (P1-4·P2-3 이관).

이관 전에는 같은 규칙이 셸(verify.sh)과 여기(축소판) 두 벌이라 한쪽만 고치면
어긋났다. 이제 규칙은 이 파일 하나가 소유하고, verify.sh 는 이걸 부르는 얇은
래퍼다. **출력 텍스트는 셸 판과 문자 단위로 같게 유지한다** — selftest 의
기존 케이스 수십 개가 그 출력을 판정하므로, 출력 계약이 곧 이관의 회귀망이다.

각 절의 "왜" 주석은 셸 원문에서 그대로 가져왔다 — 규칙과 함께 이유도 이사한다.
"""

import re
from pathlib import Path

from validators import Finding, register

_NAME = "harness-verify"

# 의도된 예외 — Cursor 판이 **실행 환경 차이** 때문에 문구를 달리 쓴다.
#   backend-dev-team / front-dev-team : 팀 구성이 아니라 순차 파이프라인이다
#                                       (서브에이전트 간 통신 불가 — ADR 0008)
#   docs-navigator   : 같은 이유로 "팀에 배포" 가 아니다
_EXPECTED_DIFF_AGENT = {"docs-navigator.md"}

_FORBIDDEN_PASSTHROUGH = ["docs-router", "playbook-runner", "naming-check",
                          "convention-audit", "runtime-verify", "docs-sync"]


def _read(p):
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _first_line(p, prefix):
    for line in _read(p).splitlines():
        if line.startswith(prefix):
            return line
    return None


# 스킬·에이전트 description 한 개의 글자 수 상한 (스펙 0177). 따옴표를 뺀 값의 문자 수로 센다.
DESCRIPTION_MAX = 400


def description_length(p):
    line = _first_line(p, "description:")
    if line is None:
        return None
    v = line[len("description:"):].strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return len(v)


# 하네스가 정의하는 토큰 어휘 — 원본 `claude_docs/project.md` 의 토큰 표 첫 칸과 같다
# (test_verify_cmd 가 둘을 대조한다). 설치본의 ① 은 이 어휘와 대상 project.md 첫 칸의 토큰만
# 판정한다 (ADR 0085). 그 밖의 중괄호 표기({EDIT}·{UUID}·{X}Response)는 코드 리터럴이나
# 이름 규칙 자리 표시이지 바인딩할 토큰이 아니다 (이슈 #367).
HARNESS_TOKENS = ("{REPO}", "{ORG}", "{PROJECT}", "{Project}", "{BASE_PACKAGE}", "{CONFIG_PREFIX}",
                  "{ERROR_CODES}", "{MASKING_POLICIES}", "{EXTERNAL_ENABLE}", "{JAVA_PLUGIN}",
                  "{APP_PLUGIN}")

# project.md 의 예외 절 — 토큰처럼 보이지만 토큰이 아닌 표기를 백틱으로 적는다 (ADR 0085).
# 번호(`## 8.`)와 뒤 꼬리(`(임시 예외)`)는 가리지 않는다.
_EXEMPT_HEAD = re.compile(r"^(#{2,6})\s*(?:\d+\.\s*)?토큰이 아닌 중괄호 표기")
_TOKEN_CELL = re.compile(r"^\|\s*`(\{[A-Za-z_]+\})`\s*\|")
_TOKEN_TEXT = re.compile(r"\{[A-Z_]+\}|\{Project\}")


def _first_col_tokens(pm_text):
    """토큰 표 첫 칸에 적힌 토큰 — 바인딩은 표의 행이다. 본문 백틱 언급은 바인딩이 아니다."""
    return {m.group(1) for m in map(_TOKEN_CELL.match, pm_text.splitlines()) if m}


def _exempt_tokens(pm_text):
    """`## 토큰이 아닌 중괄호 표기` 절의 백틱 표기. 같은 수준 이상의 다음 절 머리에서 끝난다."""
    out, level = set(), 0
    for line in pm_text.splitlines():
        h = re.match(r"^(#{1,6})\s", line)
        if level and h and len(h.group(1)) <= level:
            level = 0
        m = _EXEMPT_HEAD.match(line)
        if m:
            level = len(m.group(1))
            continue
        if level:
            for code in re.findall(r"`([^`]+)`", line):
                out.update(_TOKEN_TEXT.findall(code))
    return out


def _bind_of(tok, project_md):
    """project.md 표에서 토큰 바인딩 값 (`| \\`{TOK}\\` | \\`값\\` | 설명 |` 의 3번째 칸)."""
    needle = f"`{tok}`"
    for line in _read(project_md).splitlines():
        if needle in line:
            parts = line.split("|")
            if len(parts) > 3:
                return parts[2].replace("`", "").replace(" ", "")
            return ""
    return ""


def _repo_name_matches(root, want):
    """scan.sh 의 도출 순서와 같은 기준 — 빌드 파일이 선언한 이름 우선, 없으면 디렉토리명."""
    if want == root.name:
        return True
    for f in ("settings.gradle", "settings.gradle.kts"):
        for line in _read(root / f).splitlines():
            if "rootProject.name" in line:
                n = re.sub(r"[\"' ]", "", line.split("=", 1)[-1])
                if n and want == n:
                    return True
                break
    for line in _read(root / "package.json").splitlines():
        if '"name"' in line:
            n = re.sub(r'.*: *"', "", line)
            n = re.sub(r'".*', "", n)
            if n and want == n:
                return True
            break
    return False


class _Report:
    """출력 줄과, 같은 내용의 구조화 판정(checks — ADR 0011 모양). 텍스트가 계약이고
    checks 는 `harness verify --json` 이 읽는 부산물이다 — 둘은 같은 호출에서 함께 쌓인다."""

    def __init__(self):
        self.lines = []
        self.fail = 0
        self.checks = []   # {section, status: pass|fail|note, name, detail}
        self._section = ""

    def echo(self, s=""):
        self.lines.append(s)
        if not s or s.startswith("==") or s.startswith("결과:"):
            return
        if s.startswith("  "):
            # 들여쓴 정보 줄(건너뜀·참고·DIFF(예외)) — 실패가 아니다
            self.checks.append({"section": self._section, "status": "note",
                                "name": s.strip(), "detail": ""})
        else:
            # 절 머리 — 절 하나가 판정 단위다. 뒤에 note() 가 붙으면 fail 로 바뀐다
            self._section = s
            self.checks.append({"section": s, "status": "pass", "name": s, "detail": ""})

    def note(self, msg):  # 셸 note() — 실패로 세고 두 칸 들여 찍는다
        self.lines.append(f"  {msg}")
        self.fail = 1
        self.checks.append({"section": self._section, "status": "fail",
                            "name": msg, "detail": ""})
        for c in self.checks:
            if c["name"] == self._section and c["status"] == "pass":
                c["status"] = "fail"


def report(root, src_repo=None):
    """verify.sh 와 동일한 판정·동일한 출력. (lines, fail여부) 를 준다."""
    r = run_report(root, src_repo)
    return r.lines, bool(r.fail)


def run_report(root, src_repo=None):
    """판정을 돌리고 _Report(lines·fail·checks) 를 준다 — `harness verify` 가 쓴다."""
    r = _Report()
    docs = root / "claude_docs"
    project_md = docs / "project.md"
    is_harness_repo = (root / ".claude/skills/harness-install").is_dir()

    r.echo(f"== 하네스 검증: {root} ==")
    r.echo()

    # ① `${VAR}` 는 환경변수 참조지 하네스 토큰이 아니다 — 앞의 `$` 까지 보고 걸러낸다.
    # 안 거르면 yml·문서의 ${JWT_SECRET}, ${DB_URL} 이 전부 미바인딩으로 잡힌다.
    r.echo("① 미바인딩 토큰")
    tokens = set()
    if docs.is_dir():
        pat = re.compile(r"\$?\{[A-Z_]+\}|\{Project\}")
        for f in docs.rglob("*"):
            if not f.is_file():
                continue
            for m in pat.findall(_read(f)):
                if not m.startswith("$"):
                    tokens.add(m)
    # 바인딩은 토큰 표 첫 칸이다. 예외 절의 표기는 판정하지 않는다 (ADR 0085).
    # 설치본은 하네스 어휘와 자기 표 첫 칸의 토큰만 판정한다: 대상 문서의 코드 리터럴·
    # 이름 규칙 자리 표시({EDIT}·{X}Response)가 미바인딩으로 잡혔다 (이슈 #367). 원본 저장소는
    # 새 토큰을 표에 더하는 것을 잊는 쪽이 위험하므로 모든 중괄호 표기를 그대로 판정한다.
    pm_text = _read(project_md)
    bound = _first_col_tokens(pm_text)
    exempt = _exempt_tokens(pm_text)
    vocab = None if is_harness_repo else set(HARNESS_TOKENS) | bound
    for t in sorted(tokens):
        if t == "{TOKEN}" or t in exempt or (vocab is not None and t not in vocab):
            continue
        if t not in bound:
            r.note(f"UNBOUND: {t}")

    # ② 깨진 문서 참조 — 스택 필터로 문서를 빼면서 참조만 남기면
    # "없는 파일을 읽으라는 문서" 가 된다.
    r.echo("② 깨진 문서 참조")
    # 페어 저장소 참조(`../moviepedia-api/claude_docs/specs/0009-….md` — FE 가 BE 스펙을
    # 페어 경로로 잇는 것이 ADR 0014 의 설계다)는 `claude_docs/` 앞의 경로를 함께 읽어
    # 그 실물로 판정한다 — 앞을 잘라 대상 루트에서 찾으면 있는 파일이 MISSING 으로
    # 잘못 찍힌다 (moviepedia2 0015 실측).
    refs = set()
    ref_pat = re.compile(r"((?:[A-Za-z]:/|\.\.?/|~/|/)[A-Za-z0-9_./~-]*/)?claude_docs/[A-Za-z0-9_./-]+\.md")
    _foreign_repo_prefix = re.compile(r"(?:^|(?<=[^\w$./{}~-]))[A-Za-z0-9_][A-Za-z0-9_.-]*/\Z")
    scan_roots = [docs, root / ".claude"]
    files = []
    for base in scan_roots:
        if base.is_dir():
            files.extend(f for f in base.rglob("*") if f.is_file())
    agents_md = root / "AGENTS.md"
    if agents_md.is_file():
        files.append(agents_md)
    # 저장소명으로 시작하는 참조(`mnalist-web/claude_docs/…`)는 다른 저장소의 문서다. 위 접두
    # 갈래에 안 걸려 앞을 버리고 이 저장소에서 찾으면, 같은 이름 파일이 있을 때 우연히 통과하고
    # 없으면 MISSING 이 된다 (이슈 #367). 그 저장소가 여기 없을 수 있으므로(워크트리·CI) 판정하지
    # 않고 건수만 알린다. `$SRC/`·`{REPO}/` 처럼 변수로 시작하는 경로는 이 저장소 안이라 그대로 본다.
    foreign = set()
    for f in files:
        text = _read(f)
        for m in ref_pat.finditer(text):
            if not m.group(1) and _foreign_repo_prefix.search(text, max(0, m.start() - 200), m.start()):
                foreign.add(m.group(0))
                continue
            refs.add((m.group(1) or "", m.group(0)[len(m.group(1) or ""):]))
    # 기획 설치본은 허용 목록이라 공용 규약(compliance.md·prose.md)이 개발 문서를 가리키는 줄을
    # 그대로 받는다 — 그 참조는 결함이 아니라 감수한 결과다 (ADR 0086 결정 1 `compliance.md` 행).
    from core import project as core_project
    planning = not is_harness_repo and core_project.installed_stack(root) == "planning"
    for prefix, p in sorted(refs):
        if not prefix:
            target, label = root / p, p
        else:
            target, label = Path(prefix + p) if Path(prefix).is_absolute() else root / (prefix + p), prefix + p
        if not target.is_file():
            if planning and not prefix:
                from core import deploy
                if deploy.skip_doc(p, "planning"):
                    r.echo(f"  참고: {label} — 기획 설치본에 배포되지 않는 개발 문서를 공용 규약이 가리킨다 (ADR 0086)")
                    continue
            r.note(f"MISSING: {label}" + (" (페어 경로 — 그 저장소에 없다)" if prefix else ""))
    if foreign:
        r.echo(f"  건너뜀 — 다른 저장소 참조 {len(foreign)} 건 (저장소명/claude_docs/… 는 이 저장소에서 판정하지 않는다)")

    # ③ description 은 스킬·에이전트가 붙는 **유일한 트리거 수단**이다 —
    # 한쪽만 바뀌면 그 경로가 조용히 안 붙으므로 예외 목록 밖의 DIFF 는 FAIL 이다.
    r.echo("③ 이중 배치 description 대조")
    # 오케스트레이터는 스택마다 하나다 (ADR 0008) — 설치본에는 한쪽만 있으므로
    # 존재하는 것만 본다. 문구 차이는 의도된 예외(Cursor 순차 파이프라인)다.
    for orch in ("backend-dev-team", "front-dev-team"):
        cur_skill = root / f".cursor/skills/{orch}/SKILL.md"
        if cur_skill.is_file():
            a = _first_line(root / f".claude/skills/{orch}/SKILL.md", "description:")
            b = _first_line(cur_skill, "description:")
            if a != b:
                r.echo(f"  DIFF(예외): skill/{orch} — Cursor 는 순차 파이프라인")
    # ③-2 존재 대칭 — description 대조는 양쪽에 다 있는 것만 본다. 한쪽에만 있으면
    # 그 도구 경로가 그 에이전트를 조용히 모른다 (9/9 동기는 사람 규율이 지킨 우연이었다).
    cl_agents = root / ".claude/agents"
    cu_agents = root / ".cursor/agents"
    # 기획 스택 에이전트는 .cursor 를 받지 않는 설치본에서만 돈다 — Cursor 오버라이드가 없는 것이 정상이다 (ADR 0086 결정 1)
    try:
        from core import deploy as _deploy
        no_cursor = {f"{a}.md" for a in _deploy.PLANNING_AGENT}
    except ImportError:
        no_cursor = set()
    if cl_agents.is_dir() and cu_agents.is_dir():
        for f in sorted(cl_agents.glob("*.md")):
            if f.name in no_cursor:
                continue
            if not (cu_agents / f.name).is_file():
                r.note(f"MISSING: .cursor/agents/{f.name} — .claude 에만 있다 (Cursor 경로가 이 에이전트를 모른다)")
        for f in sorted(cu_agents.glob("*.md")):
            if not (cl_agents / f.name).is_file():
                r.note(f"MISSING: .claude/agents/{f.name} — .cursor 에만 있다 (Claude 경로가 이 에이전트를 모른다)")
    if cl_agents.is_dir():
        for f in sorted(cl_agents.glob("*.md")):
            mirror = cu_agents / f.name
            if not mirror.is_file():
                continue
            if _first_line(f, "description:") == _first_line(mirror, "description:"):
                continue
            if f.name in _EXPECTED_DIFF_AGENT:
                r.echo(f"  DIFF(예외): agent/{f.name} — Cursor 실행 환경 차이")
            else:
                r.note(f"DIFF: agent/{f.name} — 한쪽만 고쳤다 (예외 목록에 없다)")

    # ③-3 description 길이 — 스킬·에이전트 목록은 세션마다 통째로 실린다. 길어지면
    # 매 세션의 기본 비용이 늘고, 도구의 목록 한도를 넘으면 설명이 잘려 호출되지 않는다 (스펙 0177).
    r.echo(f"③-3 description 길이 (≤{DESCRIPTION_MAX}자)")
    for base in (".claude", ".cursor"):
        for f in sorted((root / base).glob("skills/*/SKILL.md")) + sorted((root / base).glob("agents/*.md")):
            n = description_length(f)
            if n is not None and n > DESCRIPTION_MAX:
                r.note(f"TOO-LONG: {f.relative_to(root).as_posix()} — description {n}자 (상한 {DESCRIPTION_MAX}자)")

    # ④ 동일 이름 이중 배치 금지 (C안) — 절차 스킬은 .claude 만, Cursor 는 호환 로드
    r.echo("④ 금지된 패스스루 스킬")
    for n in _FORBIDDEN_PASSTHROUGH:
        if (root / ".cursor/skills" / n).exists():
            r.note(f"FORBIDDEN: .cursor/skills/{n}")

    # ⑤ 산출물 작성에 Write 가 필요하다 — 빠지면 그 에이전트는 보고서를 못 남긴다
    r.echo("⑤ 에이전트 쓰기 권한")
    if cl_agents.is_dir():
        for f in sorted(cl_agents.glob("*.md")):
            tools = _first_line(f, "tools:") or ""
            if "Write" not in tools:
                r.note(f"NO-WRITE: {f.name}")

    # ⑥ {REPO} 바인딩이 이 저장소를 가리키는가 — 하네스가 추출돼 나온 원본에
    # 되설치하면 {PROJECT} 가 같은 게 정상이다. 오탐은 진짜 경고를 묻는다.
    r.echo("⑥ project.md 미치환 잔여 (하네스 원본 값이 남아 있는가)")
    src_pm = (src_repo / "claude_docs/project.md") if src_repo else None
    if is_harness_repo:
        r.echo("  건너뜀 — 하네스 원본 저장소다 (원본 바인딩이 정상)")
    elif src_pm is not None and src_pm.is_file():
        if _read(project_md) == _read(src_pm) and project_md.is_file():
            r.note("project.md가 원본과 완전히 동일하다 — 재바인딩되지 않았다 (rebind.sh 실행 필요)")
        else:
            src_p = _bind_of("{PROJECT}", src_pm)
            dst_p = _bind_of("{PROJECT}", project_md)
            repo_bind = _bind_of("{REPO}", project_md)
            if repo_bind and _repo_name_matches(root, repo_bind):
                if src_p and src_p == dst_p:
                    r.echo(f"  참고: {{PROJECT}}가 원본과 같다 ('{src_p}') — 다만 {{REPO}}가 이 저장소의 이름과 일치하므로 여기서 도출한 표로 본다")
            else:
                if src_p and src_p == dst_p:
                    r.note(f"{{PROJECT}}가 원본과 같다 ('{src_p}') — 재바인딩 확인 필요")
    else:
        repo_bind = _bind_of("{REPO}", project_md)
        if repo_bind and not _repo_name_matches(root, repo_bind):
            r.echo(f"  참고: {{REPO}}='{repo_bind}' 이나 이 저장소는 '{root.name}' — 의도된 차이인지 확인")
            r.echo("        정확한 판정은 원본 경로를 인자로 준다: verify.sh <대상> <원본>")

    # ⑥-2 `harness-install` 은 REPO_ONLY 라 대상에 설치되지 않는다 — 그 스크립트
    # 실행을 지시하는 문서는 따라가면 없는 파일을 찾게 만든다.
    r.echo("⑥-2 대상이 배포되지 않는 스크립트를 지시하는가")
    if is_harness_repo:
        r.echo("  건너뜀 — 하네스 원본 저장소다 (여기서는 그 스크립트가 실제로 있다)")
    else:
        pat = re.compile(r"skills/harness-install/scripts/[a-z-]+\.sh")
        for doc in ("AGENTS.md", "CLAUDE.md", "README.md"):
            f = root / doc
            if f.is_file() and pat.search(_read(f)):
                r.note(f"{doc} 가 harness-install 스크립트 실행을 지시한다 — 대상에는 설치되지 않는다")

    # ⑥-3 예시로 쓰인 실제 프로젝트명이 그대로 복사되면, 토큰 규약을 가르치는 문서가
    # 틀린 바인딩을 '현재 기준'이라고 단언하게 된다.
    r.echo("⑥-3 스킬 본문에 남의 프로젝트 고유명이 남았는가")
    if src_pm is not None and src_pm.is_file():
        src_p = _bind_of("{PROJECT}", src_pm)
        dst_p = _bind_of("{PROJECT}", project_md)
        if src_p and src_p != dst_p:
            hits = []
            low = src_p.lower()
            for base in (root / ".claude/skills", root / ".claude/agents"):
                if not base.is_dir():
                    continue
                for f in sorted(base.rglob("*")):
                    if f.is_file() and low in _read(f).lower():
                        hits.append(f.relative_to(root).as_posix())
                        if len(hits) >= 3:
                            break
                if len(hits) >= 3:
                    break
            if hits:
                r.note(f"스킬·에이전트 본문에 원본 프로젝트명 '{src_p}' 잔재: {' '.join(hits)} ")

    # ⑦ 행 단위 대조가 확실하다 — 개수만 세면 대상이 스스로 쌓은 이력과 구분되지 않아
    # 초기화가 통째로 실패해도 통과로 나온다 (실제로 그랬다).
    r.echo("⑦ CLAUDE.md 이력 잔여 (하네스 저장소의 구축 로그가 남아 있는가)")
    tgt_claude = root / "CLAUDE.md"
    src_claude = (src_repo / "CLAUDE.md") if src_repo else None
    if is_harness_repo:
        r.echo("  건너뜀 — 하네스 원본 저장소다")
    elif src_claude is not None and src_claude.is_file() and tgt_claude.is_file() \
            and _read(tgt_claude) == _read(src_claude):
        r.note("CLAUDE.md가 원본과 완전히 동일하다 — 변경 이력이 초기화되지 않았다")
    else:
        if src_claude is not None and src_claude.is_file():
            row_pat = re.compile(r"^\|\s*20[0-9][0-9]-")
            src_rows = {l for l in _read(src_claude).splitlines() if row_pat.match(l)}
            leaked = sum(1 for l in _read(tgt_claude).splitlines() if l in src_rows)
            if leaked > 0:
                r.note(f"CLAUDE.md 에 하네스 원본 이력 행이 {leaked} 개 남아 있다 — install 의 이력 초기화가 끝까지 돌지 않았다")
        rows = sum(1 for l in _read(tgt_claude).splitlines() if l.startswith("|"))
        if rows > 8:
            r.echo(f"  참고: 이력 표 행이 {rows} 개다 — 원본 구축 로그가 섞여 있는지 확인")

    # ⑧ 프론트 설치는 jar 를 의도적으로 건너뛴다 — 없다고 지적하면 오탐이다.
    r.echo("⑧ du-nbiz-java-common libs jar")
    is_backend = (docs / "conventions/persistence.md").is_file() \
        or (root / ".claude/skills/new-backend-api").is_dir()
    if not is_backend:
        r.echo("  건너뜀 — 백엔드 스택이 아니다 (Spring 전용 jar)")
    elif is_harness_repo:
        n = len(list(root.glob("libs/du-nbiz-java-common-*.jar")))
        if n < 3:
            r.note(f"MISSING: 하네스 libs/du-nbiz-java-common-*.jar (기대 ≥3, 실제 {n})")
    elif src_repo is not None and (src_repo / "libs").is_dir():
        for f in sorted(src_repo.glob("libs/du-nbiz-java-common-*.jar")):
            if not (root / "libs" / f.name).is_file():
                r.note(f"MISSING: libs/{f.name}")
    else:
        n = len(list(root.glob("libs/du-nbiz-java-common-*.jar")))
        if n < 3:
            r.note(f"MISSING: libs/du-nbiz-java-common-*.jar (기대 ≥3, 실제 {n})")

    # ⑨ 반쪽 배포(엔진만 있고 런처 없음)는 안내가 끊긴 상태다. __pycache__ 는
    # 대상에서 엔진이 돌면 생기는 정상 산출물이라 존재가 아니라 **추적 여부**를 본다.
    r.echo("⑨ Python 엔진 배포 정합 (.harness — ADR 0003)")
    _is_be = (docs / "conventions/persistence.md").is_file()
    _is_fe = (docs / "conventions/frontend.md").is_file()
    if not (root / ".harness").is_dir():
        # ADR 0033 이후 엔진은 **양 스택**에 간다 — 프론트에 없는 것도 이제 정상이 아니다.
        if (_is_be or _is_fe) and not is_harness_repo:
            r.echo("  참고: .harness 가 없다 — 구버전 install 로 깔린 대상이면 업데이트로 채워진다 (ADR 0033: 엔진은 양 스택 배포)")
        else:
            r.echo("  건너뜀 — 하네스 설치 대상이 아니다")
    else:
        if not (root / ".harness/main.py").is_file():
            r.note("MISSING: .harness/main.py (엔진이 반쪽만 배포됐다)")
        if not (root / "harness").is_file():
            r.note("MISSING: 루트 런처 harness")
        if not (root / "harness.cmd").is_file():
            r.note("MISSING: 루트 런처 harness.cmd")
        if not is_harness_repo:  # 원본 저장소는 tests 를 갖는 것이 정상
            if (root / ".harness/tests").is_dir():
                r.note("EXTRA: .harness/tests 가 배포됐다 (저장소 회귀 전용 — 제외 대상)")
            gi = _read(root / ".gitignore").splitlines()
            if "__pycache__/" not in gi:
                r.note("MISSING: .gitignore 에 __pycache__/ 가 없다 (엔진 산출물이 추적된다)")
            # 커맨드 3계층 prune 이 실제로 걸렸는가 (ADR 0033 결정 1 · 스펙 0011 A2·A9).
            # 안 걸리면 프론트 저장소에서 Gradle 전제 커맨드가 광고된다 — ADR 0003 의 기각 사유 그대로다.
            try:
                from core import deploy as _dep
            except ImportError:
                _dep = None
            if _dep is not None:
                cmd_dir = root / ".harness/commands"
                have = {f.stem for f in cmd_dir.glob("*.py")} if cmd_dir.is_dir() else set()
                for m in sorted(have & set(_dep.REPO_ONLY_ENGINE_CMD)):
                    r.note(f"EXTRA: .harness/commands/{m}.py — 저장소 전용 커맨드가 대상에 배포됐다 (tests/ 가 없어 반쪽으로 돈다)")
                if _is_fe and not _is_be:
                    for m in sorted(have & set(_dep.BACKEND_ENGINE_CMD)):
                        r.note(f"EXTRA: .harness/commands/{m}.py — 프론트 설치본에 백엔드 전용 커맨드가 있다 (Gradle 전제라 죽은 채 광고된다)")


    # ⑩ 하네스 구성 안내(harness-guide.md)의 번들 표는 "어떤 스킬이 리소스를 번들해 대상에 가는가"를
    # 사람과 새 세션이 읽는 장부다. 실제 배포는 install.sh 목록이 정하므로 표가
    # 낡아도 기능은 돌지만, 낡은 표를 근거로 내린 다음 판단(REPO_ONLY 조정·새 검사기
    # 설계)이 어긋난다 — 실제로 ci-setup 행 누락이 갱신 두 번(0020·0021)을 조용히
    # 통과했다. 설치본은 스택 필터로 표 행이 줄어 있어 원본에서만 판정한다.
    r.echo("⑩ harness-guide.md 번들 표 ↔ 번들 실물")
    if not is_harness_repo:
        r.echo("  건너뜀 — 대상 설치본은 표가 스택 필터로 줄어 있다 (원본에서만 판정)")
    else:
        skills_dir = root / ".claude/skills"
        actual = set()
        if skills_dir.is_dir():
            for d in skills_dir.iterdir():
                if d.is_dir() and any((d / sub).is_dir() for sub in ("scripts", "templates", "lib", "assets")):
                    actual.add(d.name)
        agents_text = _read(root / "claude_docs/harness-guide.md")
        m = re.search(r"아래 (\d+)종만 예외적으로 리소스를 번들한다", agents_text)
        if not m:
            r.note("claude_docs/harness-guide.md 에서 번들 표 머리글(아래 N종만 …)을 찾지 못했다 — 문구를 바꿨으면 이 검사도 같이 고친다")
        else:
            declared = []
            in_table = False
            for line in agents_text[m.end():].splitlines():
                row = re.match(r"\| `([^`]+)` \|", line)
                if row:
                    in_table = True
                    declared.append(row.group(1))
                elif in_table and not line.startswith("|"):
                    break
            for s in sorted(actual - set(declared)):
                r.note(f"MISSING(표): {s} — scripts/templates 를 번들하는데 harness-guide.md 번들 표에 행이 없다")
            for s in sorted(set(declared) - actual):
                r.note(f"EXTRA(표): {s} — 표에는 있는데 실물에 번들 디렉토리가 없다")
            if int(m.group(1)) != len(actual):
                r.note(f"COUNT: 표 머리글은 {int(m.group(1))}종인데 실물 번들 스킬은 {len(actual)}종이다")

    # ⑪ conventions/*.md 의 배포처는 install.sh 의 네 목록(BACKEND_DOC·FRONTEND_DOC·
    # COMMON_DOC·PLANNING_ONLY_DOC)이 정하는데, **목록에 없는 새 문서는 기본값으로 양쪽에 간다.**
    # batch.md 가 BACKEND_DOC 에 누락돼 FE 설치본에 BE 전용 토큰({APP_PLUGIN} 등)이
    # 미바인딩으로 샌 실사례(2026-08-27) — 대조하는 기계가 없어 머지를 조용히 통과했다.
    # 그래서 공용도 선언으로 강제한다: 세 목록이 실물을 정확히 분할하는지 대조한다.
    # 설치본에는 install.sh 가 없으므로 원본에서만 판정한다 (⑩과 같은 선).
    # 목록의 SSOT 는 core/deploy.py 다 (ADR 0029 2단계) — 예전엔 install.sh 의 셸 변수를 정규식으로
    # 읽었다(중복 ⑦). 판정 함수도 그쪽(check_doc_lists)이 소유하고 여기는 실물만 모아 넘긴다.
    r.echo("⑪ conventions 스택 등재 ↔ 실물 (배포 목록 core/deploy.py)")
    if not is_harness_repo:
        r.echo("  건너뜀 — 대상 설치본은 배포 목록의 소비자가 아니다 (원본에서만 판정)")
    elif not (root / ".harness/core/deploy.py").is_file():
        # 목록은 엔진 데이터다 — 엔진이 없는 원본형 픽스처(⑩ 의 origin-bundle 등)에 실물 대조를
        # 들이대면 실제 목록의 문서 전부가 MISSING 으로 찍힌다 (셸 시절 "install.sh 가 없다" 건너뜀과 같은 선)
        r.echo("  건너뜀 — 배포 목록(.harness/core/deploy.py)이 없다 (원본형 픽스처 등)")
    else:
        from core import deploy
        conv_dir = docs / "conventions"
        actual_conv = {f"claude_docs/conventions/{f.name}"
                       for f in conv_dir.glob("*.md")} if conv_dir.is_dir() else set()
        for msg in deploy.check_doc_lists(deploy.doc_lists(), actual_conv, lambda p: (root / p).is_file()):
            r.note(msg)

    # ⑫ 프로젝트 ADR 이 하네스 대역(00NN)에 있으면 다음 갱신이 덮어쓰거나 페어 저장소와 번호가
    # 충돌한다 (decisions/README — 프로젝트 결정은 01NN). moviepedia2 실측: BE 0025 가 하네스
    # 0025-kubernetes 와 충돌, 페어 둘이 0026 을 서로 다른 결정에 썼다. 원본 목록과 대조해야
    # "하네스가 준 00NN" 과 "프로젝트가 만든 00NN" 을 가를 수 있으므로 원본 경로가 있을 때만 판정한다.
    #    반대 방향도 본다 (스펙 0122 · 이슈 #423): 하네스 ADR 이 숫자 대역 0100 이상(프로젝트 대역)에
    #    있으면 페어 저장소의 프로젝트 ADR 과 번호가 겹친다. 원본이 아직 접두 없는 01NN 을 주는 경우와,
    #    접두 도입 전 갱신이 남긴 옛 이름(원본에는 h + 같은 이름이 있다) 둘 다 잡는다.
    r.echo("⑫ ADR 번호 대역 — 프로젝트 결정이 하네스 대역(00NN)에, 하네스 ADR 이 프로젝트 대역(01NN 이상)에 있는가")
    dec_dir = docs / "decisions"
    if is_harness_repo:
        r.echo("  건너뜀 — 하네스 원본 저장소다 (00NN 이 원본 대역)")
    elif src_repo is None or not (Path(src_repo) / "claude_docs/decisions").is_dir():
        r.echo("  건너뜀 — 원본 경로가 없다 (verify.sh <대상> <원본> 으로 주면 판정한다)")
    elif not dec_dir.is_dir():
        r.echo("  건너뜀 — decisions/ 가 없다")
    else:
        harness_adrs = {f.name for f in (Path(src_repo) / "claude_docs/decisions").glob("*.md")
                        if re.match(r"h?[0-9]{4}-", f.name)}
        harness_nums = {n[:4] for n in harness_adrs}
        for f in sorted(dec_dir.glob("00[0-9][0-9]-*.md")):
            if f.name in harness_adrs:
                continue
            clash = " — 하네스 " + f.name[:4] + " 와 번호 충돌" if f.name[:4] in harness_nums else ""
            r.note(f"BAND: claude_docs/decisions/{f.name} — 프로젝트 결정이 00NN 대역에 있다{clash}. 01NN 으로 옮긴다 (참조도 함께 — decisions/README)")
        for f in sorted(dec_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
            if int(f.name[:4]) < 100:
                continue
            if f.name in harness_adrs:
                r.note(f"BAND: claude_docs/decisions/{f.name} — 하네스 ADR 이 프로젝트 대역(0100 이상)에 있다. "
                       f"페어 저장소의 프로젝트 ADR 과 번호가 겹친다 — 원본을 하네스 ADR 접두 대역(h{f.name[:4]})으로 옮긴다 (스펙 0122)")
            elif "h" + f.name in harness_adrs:
                r.note(f"BAND: claude_docs/decisions/{f.name} — 접두 도입 전 하네스 ADR 이 옛 이름으로 남았다(원본은 h{f.name}). "
                       f"하네스 update 가 하네스 판 그대로인 옛 파일을 지운다. 고쳐 쓴 파일이면 내용을 옮기고 지운다 (스펙 0122)")

    # ⑬ 대체 사슬 — `대체됨 → NNNN` 이 실재하는 ADR 을 가리키고, 그쪽이 되돌아 참조하는가.
    #    ADR 은 지우지 않고 상태만 바꾸는 것이 규율이라(decisions/README), 사슬이 끊기면
    #    **서로 모순되는 두 결정이 나란히 '수용'으로 남는다** — 읽는 쪽이 어느 것이 산
    #    결정인지 알 방법이 없다. 대역(⑫)과 달리 대상·원본 양쪽에서 판정한다.
    r.echo("⑬ ADR 대체 사슬 — 대체됨 → NNNN 이 실재하고 되돌아 참조하는가")
    dec_dir2 = docs / "decisions"
    if not dec_dir2.is_dir():
        r.echo("  건너뜀 — decisions/ 가 없다")
    else:
        adrs = sorted(f for f in dec_dir2.glob("*.md") if re.match(r"h?[0-9]{4}-", f.name))
        by_num = {f.name.split("-", 1)[0]: f for f in adrs}
        for f in adrs:
            body = _read(f)
            # 상태는 머리표의 `| 상태 | … |` 행이 SSOT 다. 본문 전체를 보면 반영 목록·
            # 인용문에 적힌 같은 문구를 상태로 오인한다 (첫 실행 실측 — 0033 이 자기
            # `## 결과` 의 "상태 → 대체됨 → 0033" 에 걸려 자기참조로 잡혔다).
            st = ""
            for line in body.splitlines():
                if re.match(r"\s*\|\s*상태\s*\|", line):
                    st = line
                    break
            m = re.search(r"대체됨\s*(?:→|->)\s*(h?\d{4})", st)
            if not m:
                continue
            tgt = m.group(1)
            own = f.name.split("-", 1)[0]
            if tgt == own:
                r.note(f"SUPERSEDE: {f.name} — 자기 자신을 가리킨다")
                continue
            dst = by_num.get(tgt)
            if dst is None:
                r.note(f"SUPERSEDE: {f.name} → {tgt} — 그 번호의 ADR 이 없다 (끊긴 사슬)")
                continue
            if own not in _read(dst):
                r.note(f"SUPERSEDE: {f.name} → {dst.name} — 대체한 쪽이 {own} 를 참조하지 않는다 (한 방향만 이어졌다)")

    r.echo()
    if r.fail == 0:
        r.echo("결과: 통과 (③에 DIFF(예외)로 표시된 것만 남았다)")
    else:
        r.echo("결과: 확인 필요 항목 있음")
    return r


@register(_NAME)
def check(ws):
    """하네스 정합성 ①~⑬ (verify.sh 이관분 — --report=verify 가 원문 출력)"""
    src = getattr(ws, "verify_source", None)
    lines, failed = report(ws.root, src)
    level = "fail" if failed else "info"
    summary = lines[-1] if lines else "판정 없음"
    return [Finding(_NAME, level, summary)]
