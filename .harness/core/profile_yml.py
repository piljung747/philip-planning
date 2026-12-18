"""앱 모듈의 프로파일 yml(application-{local,dev,stage,prod}.yml)에 값을 넣고 빼는 공통 처리.

환경마다 다른 값은 환경 무관 application.yml 이 아니라 프로파일 파일이 갖는다
(claude_docs/conventions/config.md `서비스별 프로파일 yml`). local 은 값 자체, dev·stage·prod 는
기본값 없는 환경변수 참조다.

옛 구조(application.yml 하나에 `---` local 문서)로 생성된 프로젝트는 소급하지 않는다 — 호출자는
is_split() 이 거짓이면 종전 경로로 간다.
"""
import re
from pathlib import Path

PROFILES = ("local", "dev", "stage", "prod")
REMOTE = ("dev", "stage", "prod")


def resources(dst, module):
    return Path(dst) / "apps" / module / "src" / "main" / "resources"


def is_split(res):
    return (Path(res) / "application-local.yml").is_file()


def env_base(service):
    """`order-service` → `ORDER` — 환경변수 이름의 앞부분."""
    return re.sub(r"-service$", "", service).upper().replace("-", "_")


def merge_yml(sy_text, config_prefix, section, block_lines):
    """`{CONFIG_PREFIX}:` 첫 문서 블록에 병합한다 — 최상위 키를 또 붙이면 SnakeYAML 이 기동을 막는다.
    section: 'external' 또는 'internal'. block_lines 는 section 아래에 들어갈 줄들.
    (작업, 새 본문) — 작업은 '병합'|'추가'."""
    lines = sy_text.split("\n")
    if any(l.startswith(config_prefix + ":") for l in lines):
        if any(re.match(rf"^  {section}:\s*$", l) for l in lines):
            out, d = [], False
            for l in lines:
                out.append(l)
                if not d and re.match(rf"^  {section}:\s*$", l):
                    out.extend(block_lines)
                    d = True
            return "병합", "\n".join(out)
        out, d = [], False
        for l in lines:
            out.append(l)
            if not d and l.startswith(config_prefix + ":"):
                out.append(f"  {section}:")
                out.extend(block_lines)
                d = True
        return "병합", "\n".join(out)
    head = ["", f"{config_prefix}:", f"  {section}:"] + block_lines
    if any(re.match(r"^---\s*$", l) for l in lines):
        out, d = [], False
        for l in lines:
            if not d and re.match(r"^---\s*$", l):
                out.extend(head)
                d = True
            out.append(l)
        return "추가", "\n".join(out)
    text = sy_text
    if not text.endswith("\n"):
        text += "\n"
    return "추가", text + "\n".join(head) + "\n"


def has_entry(text, name):
    return bool(re.search(rf"^    {re.escape(name)}:\s*$", text, re.M))


def remove_entry(text, name):
    """`    {name}:` 항목과 그보다 깊은 줄을 지운다. (지웠는가, 새 본문)"""
    out, skip, hit = [], False, False
    for l in text.split("\n"):
        if re.match(rf"^    {re.escape(name)}:\s*$", l):
            skip, hit = True, True
            continue
        if skip and (l.startswith("     ") or not l.strip()):
            if not l.strip():
                skip = False
                out.append(l)
            continue
        skip = False
        out.append(l)
    return hit, "\n".join(out)


def put_entry(res, rel_dir, config_prefix, section, name, values):
    """프로파일 파일마다 `{prefix}.{section}.{name}` 항목을 넣는다.

    values: {프로파일: [name 아래 들어갈 줄들]} — 줄은 6칸 들여쓰기로 준다.
    이미 그 항목이 있는 파일은 건너뛴다. 출력할 줄 목록을 돌려준다.
    """
    msgs = []
    for p in PROFILES:
        f = Path(res) / f"application-{p}.yml"
        rel = f"{rel_dir}/application-{p}.yml"
        text = f.read_text(encoding="utf-8") if f.is_file() else ""
        if has_entry(text, name):
            msgs.append(f"  건너뜀 {rel} — {name} 이 이미 있다")
            continue
        act, new = merge_yml(text, config_prefix, section, [f"    {name}:"] + values[p])
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new)
        msgs.append(f"  {act}  {rel}: {config_prefix}.{section}.{name}")
    return msgs


def drop_entry(res, rel_dir, name):
    """프로파일 파일마다 `{name}` 항목을 지운다. 지운 파일의 출력 줄 목록을 돌려준다."""
    msgs = []
    for p in PROFILES:
        f = Path(res) / f"application-{p}.yml"
        if not f.is_file():
            continue
        hit, new = remove_entry(f.read_text(encoding="utf-8"), name)
        if hit:
            with open(f, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(new)
            msgs.append(f"  제거  {rel_dir}/application-{p}.yml: {name}")
    return msgs


def local_text(res):
    """application.yml 과 application-local.yml 을 이어 붙인 본문 — local 로 띄울 때 읽히는 값 전체."""
    out = []
    for n in ("application.yml", "application-local.yml"):
        f = Path(res) / n
        if f.is_file():
            out.append(f.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(out)


# ── 서비스 CORS (ADR 0078) ─────────────────────────────────────────
# 게이트웨이가 없으면 공통 프로파일 yml 의 `{CONFIG_PREFIX}.cors.allowed-origins` 가 서비스 CORS 를 켠다.
# 게이트웨이가 있으면 CORS 는 게이트웨이만 갖는다 — 둘 다 응답 헤더를 붙이면 값이 둘이 되어 브라우저가 거부한다.
# 바로 위의 들여쓴 주석 줄도 함께 걷는다(생성기가 블록 머리에 둔 설명이다).
_SERVICE_CORS = re.compile(r"(?m)^(?:  #[^\n]*\n)*  cors:[ \t]*\n    allowed-origins:[^\n]*(?:\n|\Z)")


def service_cors_files(dst):
    """서비스 CORS 를 켤 수 있는 yml — common 의 공통 프로파일 파일과 게이트웨이 밖 앱 모듈의 yml."""
    dst = Path(dst)
    files = sorted((dst / "common" / "src" / "main" / "resources").glob("application-common*.yml"))
    apps = dst / "apps"
    if apps.is_dir():
        for d in sorted(p for p in apps.iterdir() if p.is_dir() and p.name != "api-gateway"):
            files += sorted((d / "src" / "main" / "resources").glob("application*.yml"))
    return [f for f in files if f.is_file()]


def has_service_cors(text):
    return bool(_SERVICE_CORS.search(text))


def strip_service_cors(text):
    """서비스 CORS 블록을 걷은 본문. 없으면 그대로 돌려준다."""
    return _SERVICE_CORS.sub("", text)
