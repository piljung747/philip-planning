"""`harness info` — 프로젝트 루트·스택·설정·문서 인벤토리 요약.

설정 로딩과 루트 탐색이 실제로 동작하는지 보여주는 가장 얇은 커맨드다.
--json 이면 기계 소비용 전체를, 아니면 사람용 몇 줄만 낸다 (토큰 절약 출력 계약).
"""

import json
import platform
import sys

import context
from core.errors import EXIT_OK
from core.workspace import Workspace

NAME = "info"
HELP = "프로젝트 루트·스택·설정·문서 인벤토리를 보여준다"


def register(sub, common):
    return sub.add_parser(NAME, help=HELP, parents=[common])


def run(args):
    ws = Workspace.create(args.project)
    docs = context.inventory(ws)
    # 배포본의 엔진 버전 스탬프 (install.sh 가 남긴다). 원본 저장소에는 없다 —
    # 배포가 시작됐으므로 "이 대상의 엔진이 낡았는가" 를 답할 수단이다.
    engine_version = None
    ver_file = ws.root / ".harness" / "ENGINE_VERSION"
    if ver_file.is_file():
        engine_version = ver_file.read_text(encoding="utf-8-sig").strip() or None
    payload = {
        "root": str(ws.root),
        "stack": ws.stack,
        "harness_repo": ws.harness_repo,
        "engine_version": engine_version,
        "config_file": str(ws.config.path) if ws.config.path else None,
        "config": ws.config.data,
        "docs": {"count": len(docs), "total_chars": sum(d.chars for d in docs)},
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return EXIT_OK
    print(f"루트     : {payload['root']}")
    print(f"스택     : {payload['stack']}" + ("  (하네스 원본 저장소)" if ws.harness_repo else ""))
    if engine_version:
        print(f"엔진     : {engine_version}  (배포 스탬프 — 하네스 저장소 커밋·설치일)")
    print(f"설정     : {payload['config_file'] or '(harness.yaml 없음 — 기본값)'}")
    print(f"문서     : claude_docs *.md {payload['docs']['count']}개, {payload['docs']['total_chars']:,}자")
    print(f"Python   : {payload['python']} / {payload['platform']}")
    return EXIT_OK
