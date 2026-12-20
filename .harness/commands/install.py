"""`harness install` — 하네스 파일을 대상 프로젝트로 복사한다 (설치/갱신).

셸 install.sh 의 Python 이관분 (ADR 0029 2단계, 스펙 0004). 셸은 이걸 exec 하는 런처다.
복사 집합·PRESERVE·스택 필터·마커 절단·CLAUDE.md 이력 리셋·jar 동기화·.gitignore/
.gitattributes·manifest(sha1)·고아 정리·FLEET·마무리 안내가 셸판과 같다 — selftest 의
install 케이스 약 40건(설치본 모양)이 그 계약을 판정한다. 배포 목록은 core/deploy.py 가
소유한다 — 이 파일에 목록을 적지 않는다.

사용법: harness install <하네스-저장소> <대상-프로젝트> [--stack=backend|frontend|mobile|planning [--switch-stack]]
       harness install --print-lists      # 배포 목록을 셸 대입문 모양으로 (selftest ① 이 읽는다)
종료: 0 완료 / 1 인자·경로 오류 또는 하네스 ADR 번호 충돌(스펙 0122 — 충돌한 ADR 만 빼고 나머지는 설치한다) /
      2 미실행(명시한 --stack 이 직전 설치의 스택과 다르다)

스택 판정 순서 (이슈 #149 — resolve_stack):
  명시 --stack > (갱신) 직전 .harness-manifest 헤더의 stack= > 대상 .harness/harness.yaml 의
  project.stack (auto·파일 없음이면 코드베이스 판정 — settings.gradle → backend, package.json → frontend)
  > backend (하위 호환 기본값). 어떤 근거로 정했는지 출력 첫머리에 적는다.
  planning 은 코드베이스 단서가 없어 명시·직전 manifest·harness.yaml 로만 정해진다 (ADR 0086 결정 2).
각 단계의 "왜" 주석은 셸판에서 그대로 가져왔다 — 규칙과 함께 이유도 이사한다.
"""

import copy
import datetime as _dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from core import deploy
from core import project as core_project
from core.errors import EXIT_ENVIRONMENT, EXIT_FAILURE, EXIT_OK

NAME = "install"
HELP = "하네스 파일을 대상 프로젝트로 복사한다 — 설치/갱신 (저장소 전용 설치 도구)"

MANIFEST = ".harness-manifest"
VERSION_MARKER = ".harness-version"
# 스택 → 행 마커 글자. 블록 마커 이름은 `<스택대문자>_ONLY_BEGIN/END` 로 규칙에서 나온다 (ADR h0115).
# 표시의 뜻은 "그 스택에만 남는다" 이고, 표시 없는 내용은 그 파일을 받는 모든 스택에 남는다 (ADR 0086 결정 3).
STACK_MARK = {"backend": "BE", "frontend": "FE", "mobile": "MO", "planning": "PL"}
_LINE_MARK_RX = re.compile(r"\s*<!-- (%s) -->" % "|".join(STACK_MARK.values()))
_BLK_MARK_RX = re.compile(r"^\s*<!-- (%s)_ONLY_(BEGIN|END) -->\s*$"
                          % "|".join(st.upper() for st in STACK_MARK))
# 마커를 하나라도 쓰는 파일인가 — 쓰지 않으면 잘라낼 것이 없어 원본을 그대로 보낸다.
_MARKER_RX = re.compile(r"<!-- (%s|REPO) -->|<!-- (%s|HARNESS)_ONLY_(BEGIN|END) -->"
                        % ("|".join(STACK_MARK.values()),
                           "|".join(st.upper() for st in STACK_MARK)))


def register(sub, common):
    p = sub.add_parser(NAME, help=HELP, parents=[copy.deepcopy(common)], conflict_handler="resolve")
    p.add_argument("src", nargs="?", help="하네스 저장소")
    p.add_argument("dst", nargs="?", help="대상 프로젝트")
    p.add_argument("--stack", default="",
                   help=" | ".join(deploy.STACKS) + " (기본: 직전 manifest → harness.yaml → 코드베이스 판정 → backend)")
    p.add_argument("--switch-stack", action="store_true", dest="switch_stack",
                   help="직전 설치와 다른 --stack 으로 의도적으로 바꾼다 (없으면 미실행으로 멈춘다)")
    p.add_argument("--print-lists", action="store_true", dest="print_lists",
                   help="배포 목록(core/deploy.py)을 셸 대입문 모양으로 출력하고 끝낸다")
    return p


# ── 순수 변환 (테스트가 이걸 본다) ──────────────────────────────────────

def strip_harness_only(text):
    """AGENTS.md 의 저장소 전용 블록 제거 — BEGIN 줄부터 END 줄까지(포함)."""
    out, skip = [], False
    for line in text.split("\n"):
        if "<!-- HARNESS_ONLY_BEGIN -->" in line:
            skip = True
            continue
        if skip:
            if "<!-- HARNESS_ONLY_END -->" in line:
                skip = False
            continue
        out.append(line)
    return "\n".join(out)


def prune_stack_markers(text, stack):
    """스택 전용 문단·행 마커를 잘라낸다 (셸 awk 와 같은 판정).

    - frontmatter(--- 사이)는 건드리지 않는다. `description` 은 스킬의 유일한 트리거 수단이라
      한 줄만 지워도 그 스킬이 영영 안 붙는다.
    - 남의 스택 블록(BEGIN~END)·HARNESS_ONLY 블록·`<!-- REPO -->` 행·남의 스택 행 마커 행은 지운다.
      스택이 넷이라 "반대 하나" 가 아니라 **내 것이 아닌 전부**다 (ADR h0115·ADR 0086) — 2분기로 두면
      모바일 설치본에 BE·FE 양쪽 행이 다 남는다.
    - 살아남는 쪽의 블록 마커 줄도 지운다(내용은 남긴다). 살아남은 행 마커는 흔적을 지운다.
    """
    drops = [f"<!-- {m} -->" for st, m in STACK_MARK.items() if st != stack]
    blks = [f"{st.upper()}_ONLY" for st in STACK_MARK if st != stack]
    lines = text.split("\n")
    out = []
    fm = s = h = False
    for i, line in enumerate(lines):
        if i == 0 and line == "---":
            fm = True
            out.append(line)
            continue
        if fm:
            if line == "---":
                fm = False
            out.append(line)
            continue
        if any(f"<!-- {b}_BEGIN -->" in line for b in blks):
            s = True
            continue
        if any(f"<!-- {b}_END -->" in line for b in blks):
            s = False
            continue
        if s:
            continue
        if "<!-- HARNESS_ONLY_BEGIN -->" in line:
            h = True
            continue
        if "<!-- HARNESS_ONLY_END -->" in line:
            h = False
            continue
        if h:
            continue
        if "<!-- REPO -->" in line or any(d in line for d in drops):
            continue
        if _BLK_MARK_RX.match(line):
            continue
        out.append(_LINE_MARK_RX.sub("", line))
    return "\n".join(out)


def reset_history(text, row):
    """CLAUDE.md 변경 이력 표를 설치 1행으로 리셋한다 (셸 reset_history 와 같은 판정).

    표 본문의 종료 판정은 **빈 줄**이다. `^\\|` 로 판정하면 셀 안에 리터럴 개행이 든 행의
    둘째 줄에서 표가 끝났다고 오인해, 그 뒤 이력이 전부 대상에 남는다.
    """
    out = []
    hist = sep = False
    for line in text.split("\n"):
        if sep:
            if line.strip() != "":
                continue
            sep = False
        out.append(line)
        if not hist and re.match(r"^\|[-: |]+\|\s*$", line):
            out.append(row)
            hist = sep = True
    return "\n".join(out)


SOURCE_COMMENT = [
    "# 하네스 갱신(`harness update`)이 원본을 어디서 받아오는가.",
    "# path 가 있으면 그 클론을 쓰고(그 저장소의 git 상태는 건드리지 않는다), 없으면 url 을",
    "# 공용 캐시에 클론해 최신 릴리스 태그를 체크아웃한다. cache 를 비우면 ~/.cache/du-nbiz-harness/.",
]


def bind_harness_yaml(text, name, origin, stack=None):
    """신규 설치에서 `.harness/harness.yaml` 을 대상 값으로 확정한다 (ADR 0046).

    project.name → 대상 저장소 이름 · source.url → 원본 하네스의 origin.
    stack 이 planning 이면 project.stack 을 planning 으로 적는다 — 기획 저장소에는 코드베이스 단서가
    없어서, manifest 가 사라진 뒤의 갱신이 이 값으로 스택을 되찾는다 (ADR 0086 결정 2).
    백엔드·프론트는 지금처럼 auto 로 둔다.
    origin 이 비어 있으면 url 은 건드리지 않는다 — 미등록으로 남기고 설치가 알린다.
    source 절 자체가 없으면(절 신설 이전 설정 파일) project 블록 뒤에 만들어 넣는다.
    path 는 채우지 않는다 — 경로 모드가 이기고, 그것은 원본의 작업 트리를 그대로
    복사하므로 릴리스 태그 기준(ADR 0041·0045)과 어긋난다.
    """
    lines = text.split("\n")
    out, section, done_name, done_url, seen_source = [], "", False, False, False
    for line in lines:
        stripped = line.strip()
        if stripped and not line.startswith((" ", "\t")) and not stripped.startswith("#"):
            section = stripped.split(":", 1)[0].strip()
            if section == "source":
                seen_source = True
        if section == "project" and not done_name and re.match(r"^\s+name\s*:", line):
            out.append('  name: "%s"' % name)
            done_name = True
            continue
        if section == "project" and stack == "planning" and re.match(r"^\s+stack\s*:", line):
            out.append("  stack: planning")
            continue
        if section == "source" and origin and not done_url and re.match(r"^\s+url\s*:", line):
            out.append('  url: "%s"' % origin)
            done_url = True
            continue
        out.append(line)

    if not seen_source:
        block = list(SOURCE_COMMENT) + ["source:", '  path: ""',
                                        ('  url: "%s"' % origin) if origin else '  url: ""',
                                        '  cache: ""']
        out = _insert_after_section(out, "project", block)
    return "\n".join(out)


def set_yaml_stack(text, stack):
    """`project.stack` 을 그 스택으로 고쳐 쓴다 — `--switch-stack` 전환에서만 부른다.

    harness.yaml 은 PRESERVE 라 옛 스택(planning 이나 명시값)이 남으면, manifest 가 사라진 뒤의
    갱신과 doctor 가 옛 스택으로 판정한다. 전환은 사람이 스택을 명시한 경우라 그 값을 그대로 적는다.
    """
    out, section = [], ""
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and not line.startswith((" ", "\t")) and not stripped.startswith("#"):
            section = stripped.split(":", 1)[0].strip()
        if section == "project" and re.match(r"^\s+stack\s*:", line):
            out.append("  stack: %s" % stack)
            continue
        out.append(line)
    return "\n".join(out)


# 하네스 본체의 glossary.md·context.md 는 하네스 저장소 자신의 기록이다 — glossary 에는 원본 바인딩 대상의
# 업무 용어가, context 에는 하네스 저장소의 작업 포커스가 들어 있다. 신규 설치는 이 둘 대신 공용 초기본을 깐다
# (이슈 #318). 도메인 무관 공통 용어의 SSOT 도 이 초기본의 `## 공통 용어` 표다 (이슈 #216). 백엔드 전용 행은
# `<!-- BE -->` 로 표시하고 다른 문서처럼 prune_stack_markers 가 거른다. 백엔드 스캐폴딩도 이 파일을 본체로 쓴다.
INIT_TPL_DIR = ".claude/skills/harness-install/templates"
GLOSSARY_COMMON_TPL = f"{INIT_TPL_DIR}/glossary.md"


# 기획 설치본의 진입 문서·project.md 는 하네스 원본 대신 기획판 원본을 깐다 (ADR 0086 결정 1·3).
# 하네스 원본의 AGENTS.md·CLAUDE.md 는 개발 하네스의 지시문이고, project.md 는 바인딩된 개발 인벤토리다.
PLANNING_TPL = {"AGENTS.md": f"{INIT_TPL_DIR}/AGENTS-planning.md",
                "CLAUDE.md": f"{INIT_TPL_DIR}/CLAUDE-planning.md",
                "claude_docs/project.md": f"{INIT_TPL_DIR}/project-planning.md"}
# 기획 문서 디렉토리 — 설치는 디렉토리만 만들고 그 안은 읽지도 쓰지도 않는다 (ADR 0086 결정 4)
PLANNING_DOC_DIRS = ("docs/planning/requirements", "docs/planning/features", "docs/planning/policies",
                     "docs/planning/nonfunctional", "docs/planning/reviews")


def init_template(rel, stack):
    """신규 설치에서 rel 대신 깔 초기본의 원본 상대 경로. 해당 없으면 None."""
    if stack == "planning" and rel in PLANNING_TPL:
        return PLANNING_TPL[rel]
    if rel == "claude_docs/glossary.md":
        return GLOSSARY_COMMON_TPL
    if rel == "claude_docs/context.md":
        return f"{INIT_TPL_DIR}/context-{stack}.md"
    return None


_GLOSSARY_PHYSICAL_COL = 2


def _table_cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def glossary_common_rows(tpl_text):
    """템플릿 `## 공통 용어` 표의 (물리명, 원문 행).

    옵트인 마커 블록(감사 로그 등) 안의 행과 스캐폴딩 샘플 행은 뺀다 — 켜지 않았거나
    지운 대상에 매 갱신마다 '빠졌다' 고 알리게 된다.
    """
    rows, in_section, in_marker = [], False, False
    for line in tpl_text.split("\n"):
        if line.startswith("## "):
            in_section = line.strip() == "## 공통 용어"
            continue
        if not in_section:
            continue
        if re.match(r"^\s*<!-- @@\w+_BEGIN@@ -->", line):
            in_marker = True
            continue
        if re.match(r"^\s*<!-- @@\w+_END@@ -->", line):
            in_marker = False
            continue
        if in_marker or not line.startswith("|") or re.match(r"^\|[-|\s]+\|$", line.strip()):
            continue
        cells = _table_cells(line)
        if len(cells) <= _GLOSSARY_PHYSICAL_COL or cells[0] == "논리명" or "스캐폴딩 샘플" in line:
            continue
        rows.append((cells[_GLOSSARY_PHYSICAL_COL].strip("`"), line))
    return rows


def glossary_missing_rows(tpl_text, dst_text):
    """공통 용어 중 대상 glossary 의 어느 표에도 물리명이 없는 행. 대상 파일은 고치지 않는다."""
    present = set()
    for line in dst_text.split("\n"):
        if line.startswith("|"):
            cells = _table_cells(re.sub(r"<!--.*?-->", "", line))
            if len(cells) > _GLOSSARY_PHYSICAL_COL:
                present.add(cells[_GLOSSARY_PHYSICAL_COL].strip("`"))
    return [row for physical, row in glossary_common_rows(tpl_text) if physical not in present]


def _glossary_rows(text):
    """표 본문 행 — (물리명, 정규화한 칸 튜플, 원문). 머리·구분선은 뺀다. 칸은 앞뒤 공백·HTML 주석을 걷어 비교한다."""
    out = []
    for line in text.split("\n"):
        if not line.startswith("|") or re.match(r"^\|[-|\s]+\|$", line.strip()):
            continue
        cells = _table_cells(re.sub(r"<!--.*?-->", "", line))
        if len(cells) <= _GLOSSARY_PHYSICAL_COL or cells[0] == "논리명":
            continue
        out.append((cells[_GLOSSARY_PHYSICAL_COL].strip("`"), tuple(cells), line))
    return out


_LEFTOVER_SHOWN = 20   # 잔재 행 출력 상한 — 원본을 통째로 받은 대상은 160행이 넘는다


def glossary_leftover_rows(src_text, tpl_text, dst_text):
    """하네스 원본 glossary 에만 있고(물리명이 공용 초기본에 없다) 대상에 **같은 행 그대로** 남은 행 (이슈 #318).

    물리명만으로 대조하지 않는다 — 대상이 스스로 등록한 `notice` 같은 행까지 원본 잔재로 몰게 된다.
    신규 설치가 깐 원본 행은 칸 내용이 그대로라 행 단위 일치로 잡힌다. 세 본문 모두 같은 스택으로 마커를 거른 것이어야 한다.
    """
    common = {phys for phys, _, _ in _glossary_rows(tpl_text)}
    have = {key for _, key, _ in _glossary_rows(dst_text)}
    out, seen = [], set()
    for phys, key, line in _glossary_rows(src_text):
        if phys in common or key not in have or key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out


def _bind(pm_text, tok):
    """project.md 식별자 표 `| `{TOK}` | `값` |` 의 값 — 없거나 `미확인` 이면 빈 문자열."""
    for line in pm_text.split("\n"):
        if line.startswith(f"| `{tok}`"):
            cells = _table_cells(line)
            v = cells[1].strip("`").strip() if len(cells) > 1 else ""
            return "" if v in ("", "미확인") else v
    return ""


def glossary_owner_basis(src_pm, dst_pm):
    """대상이 하네스 원본 바인딩 대상과 같은 프로젝트인가 — 그 업무 용어의 실제 주인이면 잔재 보고에서 뺀다.

    두 project.md 의 실물로 판정한다: 대상의 `{PROJECT}`·`{REPO}` 가 원본의 `{PROJECT}` 와 같거나
    `{PROJECT}-` 로 시작하면 같은 프로젝트다 (원본 mnalist → 대상 mnalist-server·mnalist-web). 일치 근거 문자열, 아니면 "".
    """
    sp = _bind(src_pm, "{PROJECT}")
    if not sp:
        return ""
    for tok in ("{PROJECT}", "{REPO}"):
        v = _bind(dst_pm, tok)
        if v and (v == sp or v.startswith(sp + "-")):
            return f"{tok}={v}"
    return ""


def _insert_after_section(lines, name, block):
    """최상위 절 `name:` 블록 바로 뒤에 block 을 끼운다. 절이 없으면 끝에 붙인다."""
    start = None
    for i, line in enumerate(lines):
        if line.strip() == "%s:" % name and not line.startswith((" ", "\t")):
            start = i
            break
    if start is None:
        return lines + [""] + block
    end = len(lines)
    for i in range(start + 1, len(lines)):
        s = lines[i].strip()
        if s and not lines[i].startswith((" ", "\t")):
            end = i
            break
    # 절 사이의 빈 줄과 주석은 **다음** 절의 것이므로 그 앞에 끼운다
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    while end > start + 1 and lines[end - 1].lstrip().startswith("#"):
        end -= 1
    return lines[:end] + [""] + block + lines[end:]


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_manifest(text):
    """[(해시, 경로)] — 주석·빈 줄 제외."""
    out = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            out.append((parts[0], parts[1].strip()))
    return out


def _read(p):
    return Path(p).read_text(encoding="utf-8", errors="replace")


def _write(p, text):
    Path(p).write_text(text, encoding="utf-8", newline="\n")


def _rewrite_text(p, fn, *a):
    """awk … > f.t && mv f.t f 와 같은 자리 — 줄 단위 변환 결과를 되쓴다(마지막 줄 개행 보장)."""
    text = _read(p)
    new = fn(text.rstrip("\n") if text.endswith("\n") else text, *a)
    _write(p, new + "\n")


def _display_abs(path):
    """FLEET 행·요약의 절대 경로 — 표기의 소유자는 core/tplrender.display_abs 다."""
    from core.tplrender import display_abs
    return display_abs(path)


def _fleet_key(path):
    """FLEET 행을 찾는 대조 키 — 표기가 아니라 **대상 그 자체**다.

    표기(`_display_abs`)는 `cygpath` 가 PATH 에 있는지에 따라 `/c/x` 와 `C:\\x` 로 갈린다.
    표기로 행을 찾으면 같은 대상이 환경마다 다른 행으로 쌓이고, upsert 가 사실상 append 가
    된다 — 표가 "어디에 몇 시점 판이 깔렸나" 에 거짓으로 답하게 된다 (2026-09-18 windows
    러너 실측 — 이슈 #115). 그래서 **찾는 키만 정규화**하고 사람이 읽는 표기는 건드리지
    않는다: 이미 적힌 행의 모양을 바꾸지 않고도 같은 대상을 같은 행으로 본다.
    """
    s = str(path).strip()
    m = re.match(r"^/([A-Za-z])/(.*)$", s)   # Git Bash 형태 → 드라이브 문자
    if m:
        s = m.group(1) + ":/" + m.group(2)
    s = s.replace("\\", "/").rstrip("/")
    # 대소문자를 접는 것은 그 파일 시스템이 구분하지 않을 때뿐이다 — Linux 에서 접으면
    # 서로 다른 두 대상이 한 행으로 합쳐진다.
    if os.name == "nt":
        return s.lower()
    # 드라이브 문자만은 어느 OS 에서 읽든 접는다. 대소문자를 가리지 않는 것이 그 표기의
    # 성질이고, `/c/x`(Git Bash)와 `C:\x`(Windows) 는 같은 대상의 두 표기다. 이 표를
    # Linux 에서 읽는 경우에도 그 둘이 갈리면 안 된다 (2026-09-18 ubuntu 러너 실측).
    return re.sub(r"^([A-Za-z]):", lambda mm: mm.group(1).lower() + ":", s)


def _walk_rel(base, root):
    """base 아래 모든 파일의 root 기준 상대 경로 (posix, 정렬)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for f in filenames:
            out.append(Path(dirpath, f).relative_to(root).as_posix())
    return sorted(out)


_ADR_REL_RX = re.compile(r"^claude_docs/decisions/(h?[0-9]{4})-[^/]*\.md$")
_PROJECT_ADR_RX = re.compile(r"^([0-9]{4})-[^/]*\.md$")


def _adr_conflicts(src, dst, stack, old_rels):
    """설치하지 않을 하네스 ADR — {rel: 사유} (스펙 0122 · 이슈 #423).

    하네스 ADR 이 숫자 대역 0100 이상이면 대상의 프로젝트 대역에 놓여, 대상이나 페어 저장소의
    프로젝트 ADR 과 번호가 겹친다(페어 둘은 01NN 을 한 번호열로 나눠 쓴다 — decisions/README).
    그래서 두 경우를 막는다: ① 원본의 하네스 ADR 이 접두 없는 0100 이상 ② 하네스 ADR 의 번호가
    대상 또는 등록된 페어 저장소의 프로젝트 ADR 과 같다. `h` 접두(하네스 ADR 접두 대역)는 숫자
    대역과 다른 번호열이라 ②에 걸리지 않는다.

    프로젝트 ADR 은 하네스가 준 것을 뺀 나머지다: 원본에 같은 이름이 있거나, 원본에 `h` + 같은
    이름이 있거나(접두 도입 전 옛 이름 — 고아 정리가 지운다), 직전 manifest 에 있던 파일은 뺀다.
    """
    from commands import spec_check
    dec = src / "claude_docs" / "decisions"
    src_rels = [r for r in _walk_rel(dec, src) if _ADR_REL_RX.match(r)] if dec.is_dir() else []
    src_names = {r.rsplit("/", 1)[-1] for r in src_rels}

    def project_adrs(root, label, skip_rels=()):
        out = {}
        d = Path(root) / "claude_docs" / "decisions"
        if not d.is_dir():
            return out
        for f in sorted(d.glob("*.md")):
            m = _PROJECT_ADR_RX.match(f.name)
            if not m or f.name in src_names or "h" + f.name in src_names:
                continue
            if f"claude_docs/decisions/{f.name}" in skip_rels:
                continue
            out.setdefault(m.group(1), []).append(f"{label} {f.name}")
        return out

    proj = project_adrs(dst, "대상", old_rels)
    raw = spec_check._pair_from_project(str(dst))
    if raw not in ("", "-"):
        pair = raw if spec_check._is_abs(raw) else spec_check._resolve_pair(str(dst), raw)[0]
        if Path(pair).is_dir():
            for k, v in project_adrs(pair, "페어").items():
                proj.setdefault(k, []).extend(v)
        else:
            print(f"  경고  페어 저장소 경로가 없다 — {raw}. 페어의 프로젝트 ADR 과 번호 충돌을 대조하지 못했다")
    out = {}
    for rel in src_rels:
        if deploy.skip_doc(rel, stack):
            continue
        key = _ADR_REL_RX.match(rel).group(1)
        if not key.startswith("h") and int(key) >= 100:
            out[rel] = (f"하네스 ADR 이 숫자 대역 0100 이상에 있다 — 대상의 프로젝트 대역이다. "
                        f"원본을 하네스 ADR 접두 대역(h{key})으로 옮긴다")
        elif key in proj:
            out[rel] = f"프로젝트 ADR 과 번호 {key} 가 겹친다 — {', '.join(proj[key])}"
    return out


STACKS = deploy.STACKS   # 스택 이름의 SSOT 는 core/deploy.py 다 (ADR h0115)


def resolve_stack(dst, explicit, prev):
    """(스택, 근거 문구). explicit 은 --stack 값(빈 문자열 = 미지정), prev 는 직전 manifest 의 스택.

    기본값을 backend 로 박아 두고 대상을 보지 않으면, 프론트 설치본을 --stack 없이 갱신하는
    순간 백엔드 자산이 깔리고 프론트 자산이 고아로 지워진다 (이슈 #149 — mnalist-web 실측).
    근거의 순서는 "지난번에 실제로 깐 것 > 대상이 적어 둔 설정 > 실물에서 추측" 이다.
    """
    if explicit:
        return explicit, "--stack 명시"
    if prev in STACKS:
        return prev, f"직전 .harness-manifest 헤더 (stack={prev})"
    declared = "auto"
    if (dst / ".harness" / "harness.yaml").is_file():
        try:
            from core import config as core_config
            declared = str(core_config.load(dst).get("project.stack") or "auto").lower()
        except Exception:   # 설정을 못 읽는 것은 판정 근거가 없는 것이다 — 설치를 막을 일은 아니다
            declared = "auto"
        if declared in STACKS:
            return declared, f"대상 .harness/harness.yaml (project.stack={declared})"
    detected = core_project.detect_stack(dst)
    if detected in STACKS:
        clue = {"backend": "settings.gradle", "frontend": "package.json",
                "mobile": "react-native.config.* 또는 package.json 의 react-native 의존성"}[detected]
        return detected, f"코드베이스 판정 ({clue} — harness.yaml project.stack={declared})"
    return "backend", "판정 근거 없음 — 기본값 backend (하위 호환)"


# ── 본 절차 ─────────────────────────────────────────────────────────────

def run(args):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(newline="\n")
        except (AttributeError, ValueError):
            pass
    if args.print_lists:
        sys.stdout.write(deploy.as_shell_lists())
        return EXIT_OK
    if not args.src or not args.dst:
        print("사용법: install.sh <하네스-저장소> <대상-프로젝트> "
              f"[--stack={'|'.join(STACKS)} [--switch-stack]]",
              file=sys.stderr)
        return EXIT_FAILURE
    explicit = (args.stack or "").strip().lower()
    if explicit and explicit not in STACKS:
        print(f"오류: --stack 은 {' 또는 '.join(STACKS)} — '{args.stack}'", file=sys.stderr)
        return EXIT_FAILURE
    switch = bool(getattr(args, "switch_stack", False))   # 엔진 안 직접 호출(scaffold)은 이 속성을 넘기지 않는다
    if switch and not explicit:
        print("오류: --switch-stack 은 바꿀 스택을 --stack 으로 함께 준다", file=sys.stderr)
        return EXIT_FAILURE
    src, dst = Path(args.src), Path(args.dst)
    if not (src / "claude_docs").is_dir():
        print(f"오류: 하네스 저장소가 아니다 — {args.src}")
        return EXIT_FAILURE
    if not dst.is_dir():
        print(f"오류: 대상 디렉토리 없음 — {args.dst}")
        return EXIT_FAILURE
    src, dst = src.resolve(), dst.resolve()
    mode = "update" if (dst / "claude_docs" / "project.md").is_file() else "install"
    today = _dt.date.today().strftime("%Y-%m-%d")

    # 스택 — **무엇을 쓰기 전에** 정한다. 어긋난 명시는 여기서 멈춰야 대상이 무변경으로 남는다.
    prev_stack = core_project.manifest_stack(dst) if mode == "update" else None
    stack, stack_basis = resolve_stack(dst, explicit, prev_stack)
    if explicit and prev_stack and explicit != prev_stack and not switch:
        print(f"미실행: --stack={explicit} 이 직전 설치의 스택과 다르다 (.harness-manifest 헤더 stack={prev_stack}).",
              file=sys.stderr)
        print(f"  이대로 갱신하면 {explicit} 자산이 깔리고 {prev_stack} 전용 자산이 고아로 지워진다 (이슈 #149).",
              file=sys.stderr)
        print(f"  스택을 의도적으로 바꾸는 것이면 --switch-stack 을 함께 준다. 아니면 --stack 을 빼고 다시 실행한다"
              f" — 직전 스택({prev_stack})을 따른다.", file=sys.stderr)
        print("  대상은 바꾸지 않았다.", file=sys.stderr)
        return EXIT_ENVIRONMENT
    if prev_stack and prev_stack != stack:
        stack_basis += f" — 스택 전환 {prev_stack} → {stack} (--switch-stack)"

    # 원본 하네스의 시점 표식 — ENGINE_VERSION(백엔드)·manifest 헤더·FLEET.md 행이 공유한다.
    src_rev = "unknown"
    if shutil.which("git"):
        r = subprocess.run(["git", "-C", str(src), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0 and r.stdout.strip():
            src_rev = r.stdout.strip()

    # 원본 하네스의 origin — 신규 설치가 대상 harness.yaml 의 source.url 에 적는다 (ADR 0046).
    # 없으면 빈 문자열로 두고 알린다. 지어낸 URL 은 갱신 시점에야 접근 실패로 드러난다.
    src_origin = ""
    if shutil.which("git"):
        r = subprocess.run(["git", "-C", str(src), "remote", "get-url", "origin"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0 and r.stdout.strip():
            src_origin = r.stdout.strip()

    # 원본 하네스의 릴리스 버전 — FLEET.md 가 rev 옆에 함께 적는다 (ADR 0040).
    # version.txt 는 릴리스 PR 이 올리므로 이 값은 **마지막 릴리스 버전**이다.
    # 그 뒤 커밋은 rev 가 구분한다 — 버전과 rev 는 별개 축이다 (ADR 0040 결정 5).
    src_ver = "-"
    vf = src / "version.txt"
    if vf.is_file():
        v = vf.read_text(encoding="utf-8").strip()
        if v:
            src_ver = v

    # 릴리스 태그에서 설치했는가 — .harness-version 의 version 과 rev 가 같은 커밋을
    # 가리켜야 무결성 판정기가 기준판 태그 v{version} 을 집을 수 있다 (ADR 0041 결정 2·5).
    # 릴리스 뒤 master 에 커밋이 쌓인 상태로 설치하면 표식은 겉보기에 멀쩡하고, 어긋남은
    # 그 대상이 게이트를 켠 뒤에야 실패로 드러난다. 그래서 설치 시점에 알린다.
    # **거부하지 않고 경고만 낸다** — 하네스 자신을 개발하며 시험 대상에 설치하는 흐름을
    # 막으면 우회 플래그가 생기고, 그 플래그가 곧 기본이 된다 (요청자 확정 2026-09-11).
    # None 은 판정 불가다 (git 없음·비 git 원본·version.txt 없음) — 침묵한다.
    tag_ok = None
    if src_rev != "unknown" and src_ver != "-":
        r = subprocess.run(["git", "-C", str(src), "tag", "--points-at", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            tag_ok = f"v{src_ver}" in r.stdout.split()

    # ── 배포 manifest — 하네스 소유 파일의 드리프트 감지 ──────────────
    # 갱신은 하네스 소유 파일을 덮는 것이 설계인데, 대상에서 그 파일을 고친 팀은 수정을
    # **흔적 없이** 잃는다. 설치 시점의 해시를 남겨두면 "덮기 전에 수정돼 있었다"를 알 수 있다.
    # 감지는 **복사 전에** 한다 — 복사 후에는 수정본이 이미 사라져 있다. 수정본은
    # _workspace/(커밋 안 되는 위치) 아래 백업하고 덮는 것은 그대로 진행한다.
    modified = []
    old_manifest = []
    backup_dir = dst / "_workspace" / "harness-local-backup"
    if mode == "update" and (dst / MANIFEST).is_file():
        old_text = _read(dst / MANIFEST)
        old_manifest = parse_manifest(old_text)
        for h, rel in old_manifest:
            f = dst / rel
            if f.is_file() and sha1_of(f) != h:
                modified.append(rel)
        for rel in modified:
            (backup_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst / rel, backup_dir / rel)

    print(f"== 하네스 {mode} ==")
    print(f"   스택: {stack} — 근거: {stack_basis}")
    print(f"   원본: {args.src}")
    print(f"   대상: {args.dst}")
    print()

    clobbered = []   # install 모드에서 보존한 고유 자산 (마무리 안내에 쓴다)
    preserved = []   # 모드와 무관하게 보존한 고유 자산 — 공통 용어 누락 보고가 쓴다
    deployed = []    # 이번 실행이 실제로 복사한 파일 — manifest 의 등재 대상

    def copy_one(rel):
        # 프로젝트 고유 자산은 **이미 있으면 덮지 않는다. 모드와 무관하다.**
        # 하네스를 처음 까는 실제 저장소도 자기 CLAUDE.md·claude_docs/ 를 이미 갖고 있다
        # (mnalist-web 에서 209행짜리 팀 규칙이 20행으로 날아간 실측).
        if rel in deploy.PRESERVE and (dst / rel).exists():
            print(f"  보존  {rel}  (대상에 이미 있다)")
            preserved.append(rel)
            if mode == "install":
                clobbered.append(rel)
            return
        if not (src / rel).is_file():
            # 셸판은 여기서 cp 실패로 죽었다(set -e) — 반쪽 설치본을 남기고 끝나는 것이 가장 나쁘다.
            # 원본에 없는 파일은 알리고 건너뛴다 (예: 엔진은 있는데 루트 런처가 없는 축소 원본)
            print(f"  경고  원본에 {rel} 이 없다 — 건너뛴다")
            return
        origin, note = src / rel, ""
        init = init_template(rel, stack)
        if init:
            if (src / init).is_file():
                origin, note = src / init, f"  (초기본 — {init})"
            else:
                print(f"  경고  원본에 초기본 {init} 이 없다 — 하네스 원본 {rel} 을 그대로 깐다")
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, dst / rel)   # copy2: 스킬 번들 스크립트의 실행 권한·시각 보존 (cp -p)
        deployed.append(rel)
        print(f"  복사  {rel}{note}")

    # 규칙 문서 — 번호가 겹치는 하네스 ADR 은 깔지 않는다 (스펙 0122). 나머지는 그대로 설치하고
    # 끝에 실패(1)로 알린다: 조용히 깔면 대상의 spec-check 가 그때서야 잡거나(같은 저장소) 아예
    # 못 잡는다(페어 저장소와의 충돌 — 이슈 #423).
    adr_blocked = _adr_conflicts(src, dst, stack, {rel for _, rel in old_manifest})
    for rel in _walk_rel(src / "claude_docs", src):
        if rel.endswith(".md") and not deploy.skip_doc(rel, stack):
            if rel in adr_blocked:
                print(f"  막음  {rel} — {adr_blocked[rel]}")
                continue
            copy_one(rel)

    # 하네스 — 확장자로 거르지 않는다 (스킬 번들의 scripts/·references/·assets/ 를 놓치지 않기 위해서다)
    roots = [d for d in (".claude/agents", ".claude/skills", ".claude/commands", ".claude/rules", ".cursor") if (src / d).is_dir()]
    if roots:
        for d in roots:
            for rel in _walk_rel(src / d, src):
                if not deploy.pruned(rel, stack):
                    copy_one(rel)
    else:
        print("  경고  원본에 .claude/agents·skills·commands 와 .cursor 가 하나도 없다 — 에이전트·스킬을 복사하지 않았다")

    # Python 엔진 — **양 스택** 배포 (ADR 0033 이 0003 의 프론트 무배포를 개정). tests/ 는 저장소
    # 회귀 전용, __pycache__·*.pyc 는 산출물. 커맨드는 3계층으로 prune 한다 — 안 보낸 모듈은
    # pkgutil 이 발견하지 못해 등재도 광고도 되지 않는다 (ADR 0033 결정 1 · 스펙 0011).
    # .harness/harness.yaml 은 프로젝트 설정이라 PRESERVE — update 가 덮지 않는다.
    if stack in deploy.ENGINE_STACKS and (src / ".harness").is_dir():
        for rel in _walk_rel(src / ".harness", src):
            if "/__pycache__/" in rel or rel.endswith(".pyc") or rel.startswith(".harness/tests/"):
                continue
            if deploy.prune_engine(rel, stack):
                continue
            copy_one(rel)
        copy_one("harness")
        copy_one("harness.cmd")
        # 엔진 버전 스탬프 — 대상의 엔진이 낡았는지 알 수단 (ADR 0003 미확정 항목). PRESERVE 대상이 아니라 update 마다 갱신된다.
        _write(dst / ".harness" / "ENGINE_VERSION", f"{src_rev} {today}\n")
        print(f"  스탬프 .harness/ENGINE_VERSION ({src_rev})")

    # 진입점
    copy_one("AGENTS.md")
    copy_one("CLAUDE.md")

    # 대상이 자기 CLAUDE.md 를 갖고 있으면 하네스 판은 참고용 사본으로 남긴다.
    # **정화(스택 절단·이력 초기화) 전에 만든다** — 뒤에 만들면 원문 그대로 배달된다.
    kept_claude = "CLAUDE.md" in clobbered
    if kept_claude:
        claude_origin = src / (init_template("CLAUDE.md", stack) or "CLAUDE.md")
        shutil.copy2(claude_origin if claude_origin.is_file() else src / "CLAUDE.md", dst / "CLAUDE.harness.md")
        print("  추가  CLAUDE.harness.md — 기존 CLAUDE.md 를 덮지 않았다. 필요한 절만 직접 합친다")

    # AGENTS.md 의 하네스 저장소 전용 블록 — harness-install 은 REPO_ONLY 라 그 블록의 지시를 대상은 따를 수 없다
    ta = dst / "AGENTS.md"
    if ta.is_file() and "HARNESS_ONLY_BEGIN" in _read(ta):
        _rewrite_text(ta, strip_harness_only)
        print("  정리  AGENTS.md: 하네스 저장소 전용 블록 제거 (harness-install 은 대상에 없다)")

    # 스택 전용 문단 — 안 보내는 문서를 가리키는 참조만 남기면 "없는 파일을 읽으라는 문서"가 된다
    n = 0
    targets = []
    for base in (dst / "claude_docs", dst / ".claude", dst / ".cursor"):
        if base.is_dir():
            targets += [Path(dst, r) for r in _walk_rel(base, dst) if r.endswith(".md")]
    targets += [dst / "AGENTS.md", dst / "CLAUDE.md", dst / "CLAUDE.harness.md"]
    for f in targets:
        if not f.is_file() or not _MARKER_RX.search(_read(f)):
            continue
        _rewrite_text(f, prune_stack_markers, stack)
        n += 1
    if n > 0:
        print(f"  정리  타 스택 전용 문단 제거 — {n} 개 문서 (--stack={stack})")

    # 기획 문서 디렉토리 — 없을 때만 만든다. 안에 README·.gitkeep 도 쓰지 않는다 (ADR 0086 결정 4).
    # 빈 디렉토리는 git 이 추적하지 않으므로 첫 기획 문서가 생길 때 저장소에 나타난다.
    if stack == "planning":
        for d in PLANNING_DOC_DIRS:
            if not (dst / d).is_dir():
                (dst / d).mkdir(parents=True, exist_ok=True)
                print(f"  생성  {d}/ (기획 문서 디렉토리 — 대상 소유)")

    # du-nbiz-java-common jar — 하네스 libs/ 가 SSOT. 대상 libs/ 로 동기화 (다른 jar 는 건드리지 않음).
    jar_n = jar_kept = 0
    if stack != "backend":
        print(f"  건너뜀 libs/du-nbiz-java-common-*.jar (Spring 전용 — --stack={stack})")
    elif (src / "libs").is_dir():
        (dst / "libs").mkdir(exist_ok=True)
        for f in sorted((src / "libs").glob("du-nbiz-java-common-*.jar")):
            shutil.copy2(f, dst / "libs" / f.name)
            print(f"  복사  libs/{f.name}")
            jar_n += 1
        if jar_n > 0:   # 원본에 번들이 있을 때만 대상 정리. 빈 번들로 대상을 비우지 않는다
            for f in sorted((dst / "libs").glob("du-nbiz-java-common-*.jar")):
                if (src / "libs" / f.name).is_file():
                    continue
                # **빌드가 그 파일명을 참조하면 지우지 않는다** — files('libs/…-1.0.0.jar') 는 파일명을
                # 그대로 쓰므로 지우는 순간 컴파일이 깨진다 (mnalist-server 실측 4곳)
                refs = []
                for rel in _walk_rel(dst, dst):
                    if not rel.endswith((".gradle", ".gradle.kts", ".properties")):
                        continue
                    if "/.claude/" in "/" + rel or "/build/" in "/" + rel:
                        continue
                    if f.name in _read(dst / rel):
                        refs.append(rel)
                        if len(refs) >= 3:
                            break
                if refs:
                    print(f"  유지  libs/{f.name} (구버전이지만 빌드가 참조한다)")
                    print(f"        {' '.join(refs)}")
                    print("        새 버전으로 올리려면 위 파일의 좌표를 먼저 고친다 — conventions/build.md")
                    jar_kept = 1
                    continue
                f.unlink()
                print(f"  제거  libs/{f.name} (구버전, 참조 없음)")
    if jar_n == 0 and stack == "backend":
        print(f"  경고  {args.src}/libs 에 du-nbiz-java-common-*.jar 가 없다 — jar 동기화를 건너뛴다.")
        print("        하네스 저장소에 번들이 커밋되어 있는지 확인한다 (verify.sh ⑧ 실패 예정).")

    # .harness/harness.yaml 을 대상 값으로 확정 — **신규 설치에서만** 한다 (ADR 0046).
    # 갱신은 PRESERVE 라 이 파일을 읽지도 쓰지도 않는다: 대상이 이미 고른 값이 이긴다.
    hy = dst / ".harness" / "harness.yaml"
    if mode == "update" and prev_stack and prev_stack != stack and hy.is_file():
        _rewrite_text(hy, set_yaml_stack, stack)
        print(f"  확정  .harness/harness.yaml (project.stack={stack} — 스택 전환)")
    if mode == "install" and hy.is_file():
        target_name = core_project.repo_name(dst, stack)
        _rewrite_text(hy, bind_harness_yaml, target_name, src_origin, stack)
        if src_origin:
            print(f"  확정  .harness/harness.yaml (project.name={target_name}, source.url={src_origin})")
        else:
            print(f"  확정  .harness/harness.yaml (project.name={target_name})")
            print("  경고  원본 하네스에 origin remote 가 없어 source.url 을 비워 두었다 —")
            print("        이 대상에서 `harness update` 는 소스 미등록으로 미실행(exit 2)이다.")

    # CLAUDE.md 변경 이력 초기화 — 이력 표는 하네스 저장소의 구축 기록이다. 표는 남기고 설치 한 줄로 리셋한다.
    # 보존된 CLAUDE.md 는 그 팀 것이라 건드리지 않는다.
    row = (f"| {today} | 하네스 설치 — {src.name} 기준 | `claude_docs/`, `.claude/`, `.cursor/`, `AGENTS.md`, "
           f"`libs/du-nbiz-java-common-*.jar` | 공통 하네스 이관 |")
    if stack == "planning":   # 기획판 CLAUDE.md 의 이력 표는 두 칸이다 (harness-install/templates/CLAUDE-planning.md)
        row = f"| {today} | 하네스 설치 — {src.name} 기준 (planning 스택) |"
    if mode == "install" and not kept_claude and (dst / "CLAUDE.md").is_file():
        _rewrite_text(dst / "CLAUDE.md", reset_history, row)
        print("  초기화 CLAUDE.md 변경 이력 → 설치 1행")
    if kept_claude and (dst / "CLAUDE.harness.md").is_file():
        _rewrite_text(dst / "CLAUDE.harness.md", reset_history, row)
        print("  초기화 CLAUDE.harness.md 변경 이력 → 설치 1행")

    # .gitignore — 개행 미종료 파일에 붙이면 마지막 줄과 합쳐진다
    gi = dst / ".gitignore"
    _ensure_trailing_newline(gi)
    ignores = list(deploy.IGNORES) + (list(deploy.IGNORES_BACKEND) if stack in deploy.ENGINE_STACKS else [])
    for line in ignores:
        if not _has_line(gi, line):
            _append_line(gi, line)
            print(f"  추가  .gitignore: {line}")

    # .gitattributes — 줄끝 규칙을 대상에도 배포한다 (재클론 시 .sh CRLF 오염 방지)
    ga = dst / ".gitattributes"
    if not ga.is_file():
        if (src / ".gitattributes").is_file():
            shutil.copy2(src / ".gitattributes", ga)
        else:
            _write(ga, "".join(l + "\n" for l in deploy.GITATTRIBUTES_LINES))
        print("  복사  .gitattributes (줄끝 규칙 — 재클론 시 .sh CRLF 오염 방지)")
    else:
        _ensure_trailing_newline(ga)
        for line in deploy.GITATTRIBUTES_LINES:
            if not _has_line(ga, line):
                _append_line(ga, line)
                print(f"  추가  .gitattributes: {line}")

    # manifest — 모든 변환이 끝난 뒤에 찍는다 (해시는 변환 **후**의 대상 파일 기준). PRESERVE 자산은 뺀다.
    lines = [f"# harness-manifest v1 — install.sh 가 기록·판독한다. 손으로 고치지 않는다.",
             f"# rev={src_rev} stack={stack} date={today}"]
    for rel in sorted(set(deployed)):
        if rel in deploy.PRESERVE or not (dst / rel).is_file():
            continue
        lines.append(f"{sha1_of(dst / rel)}  {rel}")
    _write(dst / MANIFEST, "\n".join(lines) + "\n")
    print(f"  기록  {MANIFEST} (하네스 소유 파일 해시 — 다음 갱신이 로컬 수정을 감지한다)")

    # 버전 표식 — 무결성 판정기(integrity-check)가 기준판 태그 v{version} 을 집는 재료다
    # (스펙 0014 A10 · ADR 0041 결정 5 — ADR 0040 이 미룬 "설치본 안 버전 파일"의 재개).
    # version 은 원본 version.txt(마지막 릴리스), rev 는 원본 HEAD — 릴리스 태그 체크아웃에서
    # 설치해야 둘이 같은 커밋을 가리키고, 아니면 판정기가 그 어긋남을 결함으로 잡는다.
    _write(dst / VERSION_MARKER,
           f"# harness-version — install.sh 가 기록한다. 손으로 고치지 않는다 (integrity-check 가 판독).\n"
           f"version={src_ver}\nrev={src_rev}\ndate={today}\n")
    print(f"  기록  {VERSION_MARKER} (version={src_ver} rev={src_rev} — 무결성 대조의 기준판 지칭)")
    if tag_ok is False:
        print(f"  경고  릴리스 태그가 아닌 커밋에서 설치한다 — 원본 HEAD({src_rev})에 v{src_ver} 태그가 없다.")
        print(f"        표식의 version={src_ver} 과 rev={src_rev} 이 다른 커밋을 가리키므로, 이 대상이")
        print(f"        무결성 게이트(integrity-check)를 켜면 기준판 태그를 집지 못해 실패한다 (ADR 0041).")
        print(f"        운영 대상이라면 원본에서 `git checkout v{src_ver}` 후 다시 설치한다.")

    # 고아 파일 정리 — 직전 manifest 에 있었는데 이번 배포에 없는 파일. 해시가 직전 기록과 일치할 때만
    # 지운다(하네스 판 그대로 = 출처가 하네스) — 대상이 고쳐 쓰고 있으면 남기고 알린다.
    # **다른 스택 전용 자산은 "원본에서 삭제된" 게 아니다.** 직전과 이번의 스택이 다를 때 그것이
    # 고아로 잡히면 원인은 스택 불일치다 — 그 이름으로 알리고, 전환을 명시하지 않았으면 지우지 않는다.
    # 직전 스택이 헤더에 있으면 명시 불일치는 위에서 이미 멈추므로, 여기서 남기는 경로는 헤더에
    # stack= 이 없는 manifest 뿐이다(방어). 같은 스택 안에서 목록이 옮겨진 파일(공용 → 타 스택 전용)은
    # prev_stack == stack 이라 종전대로 지운다 (이슈 #149).
    removed, kept_stale, kept_cross = [], [], []
    if old_manifest:
        now = {rel for _, rel in parse_manifest(_read(dst / MANIFEST))}
        for h, rel in old_manifest:
            if rel in now or not (dst / rel).is_file():
                continue
            cross = prev_stack != stack and deploy.other_stack_only(rel, stack)
            if cross and not switch:
                kept_cross.append(rel)
                continue
            if sha1_of(dst / rel) == h:
                (dst / rel).unlink()
                _rmdir_p(dst, (dst / rel).parent)
                if cross:
                    print(f"  제거  {rel} (스택 전환 {prev_stack} → {stack} — 이번 스택이 배포하지 않는 자산)")
                else:
                    print(f"  제거  {rel} (원본에서 삭제된 하네스 소유 파일)")
                removed.append(rel)
            else:
                kept_stale.append(rel)

    # FLEET.md — 설치 대상 등록 (하네스 저장소 쪽). 대상 경로 기준 upsert. selftest 는 HARNESS_NO_FLEET=1 로 끈다.
    if not os.environ.get("HARNESS_NO_FLEET"):
        fleet = src / "FLEET.md"
        dst_abs = _display_abs(dst)
        if not fleet.is_file():
            _write(fleet, _FLEET_HEADER)
        # 같은 대상을 가리키는 키 둘을 모두 본다. 표기(display_abs)는 `cygpath` 가 있으면
        # MSYS 마운트까지 반영한 경로(`/tmp/...`)를 내는데, 그 마운트는 문자열로 되돌릴 수
        # 없다 — 드라이브 문자만 맞춰서는 `/tmp/x` 와 `C:\Users\...\Temp\x` 가 갈린다.
        # 그래서 표기 쪽 키와 OS 경로 쪽 키를 함께 들고, 둘 중 하나만 맞아도 같은 행이다.
        keys = {_fleet_key(dst_abs), _fleet_key(Path(dst).resolve())}
        kept = []
        for l in _read(fleet).split("\n"):
            cells = l.split("|")
            if len(cells) > 2 and _fleet_key(cells[1]) in keys:
                continue            # 같은 대상의 옛 행 — 표기가 달라도 같은 행이다
            kept.append(l)
        while kept and kept[-1] == "":
            kept.pop()
        kept.append(f"| {dst_abs} | {stack} | {mode} | {src_ver} | {src_rev} | {today} |")
        _write(fleet, "\n".join(kept) + "\n")
        print(f"  등록  FLEET.md ← {dst_abs} ({mode}, v{src_ver}, {src_rev})")

    print()
    if modified:
        print("⚠ 하네스 소유 파일이 대상에서 수정돼 있었다 — 하네스 판으로 덮었다:")
        for rel in modified:
            print(f"    {rel}")
        print("  수정본 백업: _workspace/harness-local-backup/ (커밋되지 않는 위치다 — 필요하면 지금 회수한다)")
        print("  공통 규칙 변경은 하네스 저장소에 반영하고 update 로 배포한다 — 대상 로컬 수정은 갱신 때마다 이렇게 덮인다.")
        print()
    if kept_cross:
        print(f"⚠ 다른 스택 전용 자산이라 고아로 지우지 않고 **남겨둔** 파일 {len(kept_cross)}건 — 스택 불일치 가능성:")
        for rel in kept_cross[:10]:
            print(f"    {rel}")
        if len(kept_cross) > 10:
            print(f"    … 외 {len(kept_cross) - 10} 건")
        print(f"  이번 스택은 {stack}({stack_basis}), 직전 설치의 스택은 "
              f"{prev_stack or '알 수 없다 (.harness-manifest 헤더에 stack= 이 없다)'} 이다.")
        print(f"  스택이 맞으면 --stack={stack} --switch-stack 으로 다시 실행해 정리한다. 틀렸으면 --stack 을 고쳐 다시 실행한다.")
        print()
    if kept_stale:
        print(f"⚠ 원본에서 삭제됐으나 대상에서 수정돼 있어 **남겨둔** 파일: {' '.join(kept_stale)}")
        print("  하네스는 더 이상 이 파일을 배포하지 않는다 — 계속 쓸 것인지 대상 팀이 판단한다.")
        print()
    if clobbered:
        print(f"⚠ 대상에 이미 있어 **보존한** 고유 자산: {' '.join(clobbered)}")
        print("  하네스 판을 덮어쓰지 않았다. 필요한 내용은 직접 합친다 (CLAUDE.md 는 CLAUDE.harness.md 참고).")
        print()
    glossary_rel = "claude_docs/glossary.md"
    tpl_view = prune_stack_markers(_read(src / GLOSSARY_COMMON_TPL), stack) if (src / GLOSSARY_COMMON_TPL).is_file() else ""
    if glossary_rel in preserved and tpl_view and (src / glossary_rel).is_file():
        # 신규 설치가 하네스 원본 glossary 를 그대로 깔던 시절(이슈 #318)의 잔재 — 대상 소유라 보고만 한다
        src_pm = _read(src / "claude_docs/project.md") if (src / "claude_docs/project.md").is_file() else ""
        dst_pm = _read(dst / "claude_docs/project.md") if (dst / "claude_docs/project.md").is_file() else ""
        owner = glossary_owner_basis(src_pm, dst_pm)
        if not owner:
            left = glossary_leftover_rows(prune_stack_markers(_read(src / glossary_rel), stack), tpl_view,
                                          _read(dst / glossary_rel))
            if left:
                print(f"⚠ {glossary_rel} 에 하네스 원본에만 있는 업무 용어 {len(left)}건이 그대로 남아 있다 — 대상 소유 문서라 고치지 않았다.")
                print("  예전 신규 설치가 하네스 원본 용어사전을 그대로 깔아 생긴 행일 수 있다 (이슈 #318). 이 프로젝트의 용어가")
                print("  아니면 지운다 — naming-check 가 남의 업무 용어를 '등록된 용어'로 통과시킨다:")
                for row in left[:_LEFTOVER_SHOWN]:
                    print(f"    {row}")
                if len(left) > _LEFTOVER_SHOWN:
                    print(f"    … 외 {len(left) - _LEFTOVER_SHOWN}건 (하네스 원본 claude_docs/glossary.md 와 대조한다)")
                print()
    if stack == "backend" and glossary_rel in preserved and tpl_view:
        missing = glossary_missing_rows(tpl_view, _read(dst / glossary_rel))
        if missing:
            print(f"⚠ {glossary_rel} 에 하네스 공통 용어 {len(missing)}건이 없다 — 대상 소유 문서라 덮지 않았다.")
            print("  규약이 이 이름을 쓰므로 아래 행을 직접 추가한다 (기준: 공용 초기본 harness-install/templates/glossary.md 의 `## 공통 용어`):")
            for row in missing:
                print(f"    {row}")
            print()
    # `!= "backend"` 가 아니라 `== "frontend"` 다: next.config 는 웹 전제라 모바일에는
    # 검사할 대상이 없고, 모바일 설치본에는 fe_check 가 없어 import 가 실패한다 (스펙 0142).
    if stack == "frontend":
        # 하네스가 생성하는 next.config 에는 헤더가 있지만 기존 대상의 next.config 는 대상 소유라
        # 갱신이 고치지 않는다. 그대로 두면 갱신 직후 fe-check 가 FAIL 한다 (이슈 #244).
        # fe_check 는 프론트 전용 배포분이다 — 다른 스택 설치본에는 없으므로 여기서만 import 한다.
        from commands import fe_check
        conf, state = fe_check.frame_header_state(dst, "src")
        if state == "missing":
            print(f"⚠ {conf.relative_to(dst).as_posix()} 에 클릭재킹 방어 헤더가 없다 — fe-check 가 FAIL 한다. 대상 소유 파일이라 고치지 않았다.")
            print("  headers() 에 Content-Security-Policy: frame-ancestors 'none' 과 X-Frame-Options: DENY 를 넣는다")
            print("  (기준: new-frontend-project 가 생성하는 next.config.ts). 인그레스·프록시가 붙이는 배포면")
            print("  next.config 에 'SECURITY-OK: 사유' 를 남긴다 (conventions/security.md 화면 쪽).")
            print()
    print("파일 복사 완료. 남은 작업:")
    if stack == "planning":
        for l in _PLANNING_NEXT.split("\n"):
            print(l)
    elif mode == "install":
        print("  1) claude_docs/project.md — 하네스 원본 값이 그대로 들어있다. scan.sh 로 대상 코드베이스에서 도출한다:")
        print(f"       bash <스킬경로>/scripts/scan.sh {args.dst} --write")
        if "claude_docs/glossary.md" in clobbered:
            print("  2) claude_docs/glossary.md — 대상 것을 보존했다. 위 공통 용어·원본 잔재 경고가 있으면 그대로 정리한다")
        else:
            print("  2) claude_docs/glossary.md — 공용 초기본을 깔았다. 업무 도메인 용어가 비어 있다 — 첫 도메인 전에 채운다")
        if "claude_docs/context.md" not in clobbered:
            print("     (context.md 도 공용 초기본으로 깔았다 — Active focus 가 비어 있다)")
        if kept_claude:
            print("     (CLAUDE.md 는 대상 것을 보존했다 — 이력도 건드리지 않았다)")
        else:
            print("     (CLAUDE.md 변경 이력은 설치 1행으로 비웠다)")
        if stack == "backend":
            print("  3) libs/du-nbiz-java-common-*.jar 는 복사됐다. Gradle file 의존/좌표는 conventions/build.md · playbooks/bootstrap-common-lib.md")
        else:
            # 스택마다 안내가 다르다. 2분기로 두면 모바일에 프론트 문구가 나가는데,
            # 거기 적힌 자산(frontend-implementer·fe-check·front-dev-team)은 모바일
            # 설치본에 **하나도 없다.** 안내문 끝줄이 "없는 것을 있는 것처럼 지어내지
            # 않는다" 인데 안내 자체가 그것을 어기고 있었다 (스펙 0142).
            tpl = _MOBILE_NEXT if stack == "mobile" else _FRONTEND_NEXT
            for l in tpl.format(stack=stack).split("\n"):
                print(l)
    else:
        print("  project.md / glossary.md / context.md / CLAUDE.md 는 보존했다.")
        if stack == "backend":
            if jar_kept:
                print("  libs/ 에 **구버전 jar 를 남겼다** — 빌드가 그 파일명을 참조한다.")
                print("  새 버전으로 올리려면 Gradle 좌표를 먼저 고치고 다시 실행한다 (conventions/build.md).")
            else:
                print("  libs/du-nbiz-java-common-*.jar 는 하네스 버전으로 동기화했다.")
        print("  진입점 규칙이 바뀌었으면 AGENTS.md 변경분을 CLAUDE.md에 반영할지 검토한다.")
    print("  → verify.sh 로 검증한다.")
    if adr_blocked:
        print()
        print(f"실패: 하네스 ADR {len(adr_blocked)}건을 번호 충돌로 설치하지 않았다 (스펙 0122). 나머지는 설치했다.")
        for rel, why in adr_blocked.items():
            print(f"  {rel} — {why}")
        print("  하네스 원본이 숫자 대역 0100 이상을 주면 하네스 결함이다 — /harness-report 로 제보한다.")
        print("  프로젝트 ADR 이 하네스 00NN 과 겹치면 프로젝트 쪽을 01NN 으로 옮긴다 (decisions/README `번호 대역`).")
        return EXIT_FAILURE
    return EXIT_OK


def _ensure_trailing_newline(p):
    if p.is_file():
        b = p.read_bytes()
        if b and not b.endswith(b"\n"):
            with open(p, "ab") as fh:
                fh.write(b"\n")


def _has_line(p, line):
    return p.is_file() and any(l == line for l in _read(p).split("\n"))


def _append_line(p, line):
    with open(p, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(line + "\n")


def _rmdir_p(stop, d):
    """빈 부모만 정리 (rmdir -p) — stop 까지 올라가되 stop 자체는 지우지 않는다."""
    while d != stop and d.is_dir():
        try:
            d.rmdir()
        except OSError:
            break
        d = d.parent


_FLEET_HEADER = """# 설치 대상 목록 (fleet)

`install.sh` 가 설치·갱신 때마다 자동 기록한다 (대상 경로 기준 upsert — 손으로
고쳐도 되지만 같은 대상의 다음 설치가 그 행을 갈아끼운다). 어느 대상이 어느
시점 판인지 여기서 본다 — 버전이 낡은 대상은 `harness-install` 로 갱신한다.
회귀 테스트는 `HARNESS_NO_FLEET=1` 로 기록을 끈다 (픽스처 오염 방지).

버전은 마지막 릴리스(`version.txt`)이고 rev 는 설치 시점의 커밋이다 — 같은 버전
안에서도 rev 는 갈린다 (ADR 0040). `-` 는 버전 도입 전에 설치된 대상이다.

| 대상 | 스택 | 마지막 작업 | 하네스 버전 | 하네스 rev | 날짜 |
|---|---|---|---|---|---|
"""

_MOBILE_NEXT = """  3) 스택 = {stack} — 공통 자산 + 이 스택 전용 자산을 설치했다.
     문서   claude_docs/conventions/mobile.md · contracts.md
     구현   rn-implementer
     기기   rn-device-verifier (스펙의 기기 기준 확인 — 앱이 앞에 있을 때만 입력)
     추출   rn-design-extractor (Figma 디자인·기획 추출본 — 읽기 전용, 앱 코드를 쓰지 않는다)
     검증   bash .claude/skills/mobile-verify/scripts/rn-check.sh .
     팀     mobile-dev-team (오케스트레이터 — 추출·명세·구현·검수·rn-check·기기 확인·문서 반영. 소소한 수정은 rn-implementer 단독)
     규약   계층·네이티브 경계·플랫폼 분기는 conventions/mobile.md 가 SSOT 다.
            라이브러리는 규약이 정하지 않는다 — project.md §7 을 가리킨다.
     없는 것 project.md 도출기(scan)·스캐폴드.
            project.md 는 손으로 쓴다. §7 기술 스택은 규약이 참조하므로 반드시 채운다.
     사람이 보는 것 ios/·android/ 설정의 한쪽 누락, 플랫폼별 동작 차이, 권한 요청 흐름,
            Figma 좌표 이식. 그 기기에서 써 봐야 드러나서 기계 판정이 없다.
     없는 것을 있는 것처럼 지어내지 않는다."""

_FRONTEND_NEXT = """  3) 스택 = {stack} — 공통 자산 + 이 스택 전용 자산을 설치했다.
     문서   claude_docs/conventions/frontend.md · contracts.md
     구현   frontend-implementer
     대조   design-comparer  (Figma 참조↔렌더 최종 대조 — 코드를 고치지 않는다)
     생성   /new-fe-domain  (도메인 한 벌 + 교차 등록 2곳)
     연결   /link-backend <백엔드-경로>  (페어 백엔드 등록 — 계약 확인 출발점·프록시 포트)
     디자인 /link-design <피그마-URL>   (디자인 소스 등록 — 화면 규격 확인 출발점, ADR 0021)
     검증   bash .claude/skills/frontend-verify/scripts/fe-check.sh .
     실측   /contract-check  (선언 ↔ 실서버 응답 — 백엔드가 떠 있어야 한다. fe-check 통과가 이걸 대신하지 못한다)
     절차   claude_docs/playbooks/fe-*.md  (playbook-runner 가 실행·추적)
     팀     front-dev-team (오케스트레이터 — ADR 0008. 소소한 수정은 frontend-implementer 단독)
     풀스택 /fullstack  (fullstack-dev-team — 스펙→계약 확정→BE∥FE 병렬→재수렴→머지 계획. 페어 등록이 전제 — ADR 0014)
     실기동 스모크는 없다 — runtime-verify 는 Spring 전용이다. fe-check 가 그 자리다 (ADR 0008).
     없는 것을 있는 것처럼 지어내지 않는다."""

_PLANNING_NEXT = """  스택 = planning — 기획 스택 허용 목록의 자산만 설치했다 (ADR 0086).
     문서   claude_docs/conventions/planning-docs.md (작성 규칙·용어·승인 대장 형식)
     문서   claude_docs/conventions/planning-screens.md (화면 정의서의 절·UI 결정·UX 공통 기준)
     문서   claude_docs/conventions/planning-flow.md (기능 정의서 업무 흐름도의 데이터·그림·화면 기준)
     문서   claude_docs/conventions/planning-decisions.md (화면 UI 결정·결정 기록·대체와 이력)
     문서   claude_docs/conventions/planning-screen-map.md (화면 구조 문서의 작업별·조건별 이동 작성 기준)
     문서   claude_docs/conventions/planning-html.md (기획 HTML 에 싣는 결과와 빼는 과정, 기획서 한 권과 화면별 차례)
     기획   service-planner  (기능 정의서·정책서를 쓴다 — 승인 대장은 쓰지 않는다)
     양식   .claude/skills/plan-docs-check/templates/  (docs/planning/ 아래로 복사해 쓴다)
     검증   ./harness plan-docs-check  (문서 검증) · ./harness plan-docs-check --handoff  (인계 검증)
     기획 문서 docs/planning/ 은 대상 소유다 — 설치·갱신·무결성 대조가 그 안을 건드리지 않는다.
     승인은 사람이 docs/planning/approvals.md 에 적고 커밋한다 — 커밋되기 전에는 승인이 아니다."""
