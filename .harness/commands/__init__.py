"""커맨드 레지스트리 — 이 패키지의 모듈을 자동 발견한다.

커맨드 모듈 계약:
  NAME: str            서브커맨드 이름
  HELP: str            한 줄 설명
  register(sub, common) -> ArgumentParser   서브파서 등록 (common 은 공통 플래그 부모)
  run(args) -> int     종료 코드 (core/errors.py 규약)

새 커맨드는 파일 하나를 추가하면 등재된다 — 목록을 어디에도 복제하지 않는다
(목록으로 관리하면 새로 쓸 때 빠뜨린다 — 이 저장소가 install.sh 필터에서 겪은 부류).
"""

import importlib
import pkgutil


def load_all():
    mods = []
    for m in pkgutil.iter_modules(__path__):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        if all(hasattr(mod, a) for a in ("NAME", "HELP", "register", "run")):
            mods.append(mod)
    return sorted(mods, key=lambda mod: mod.NAME)
