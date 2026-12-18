"""포털 프로젝트 문서 등록 (스펙 0121 · ADR h0110).

산출물 루트의 portal-guides.json 에 사람이 적은 extraDocs 를 좌측 메뉴·개요 카드·운영 매뉴얼 문서 지도에 싣는다.
엔진은 이 파일을 만들거나 고치지 않는다. 문서 본문은 프로젝트가 만들고, 엔진은 등록·배치·링크 검사만 한다.
형식 검사는 가이드 확장 공통 로더(guides.py, ADR h0109)를 쓴다 — 모양이 틀린 항목은 싣지 않고 판정기가 guideShape 로 알린다."""

import posixpath
import re
from pathlib import Path

from core.devdocs import guides

FILE = "portal-guides.json"
PLACES = ("nav", "operations")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _check(it):
    """항목 하나의 모양 — 틀리면 이유 문구."""
    if it.get("place") not in PLACES:
        return "place 는 %s 중 하나다 (%r)" % (" · ".join(PLACES), it.get("place"))
    href = it["href"].strip()
    if _SCHEME.match(href) or href.startswith(("/", "\\")):
        return "href 는 산출물 폴더 안의 상대 경로다 — 외부 주소는 operations/links.json 에 적는다 (%s)" % href
    if "#" in href or "\\" in href:
        return "href 에 # 이나 역슬래시를 넣지 않는다 — 절은 sections 에 적는다 (%s)" % href
    norm = posixpath.normpath(href)
    if norm == "." or norm.startswith(".."):
        return "href 가 산출물 폴더를 벗어난다 (%s)" % href
    if "card" in it and not isinstance(it["card"], bool):
        return "card 는 true·false 다"
    for k in ("when", "what"):
        if k in it and not isinstance(it[k], str):
            return "%s 는 문자열이다" % k
    secs = it.get("sections")
    if secs is not None and not (isinstance(secs, list) and all(
            isinstance(s, list) and len(s) == 2 and all(isinstance(x, str) and x.strip() for x in s) for s in secs)):
        return "sections 는 [[절 id, 이름], …] 이다"
    return None


def load(out):
    """산출물 루트 out 의 portal-guides.json → {"present", "docs", "issues"}. 파일이 없으면 present=False 로 아무것도 싣지 않는다."""
    path = Path(out) / FILE
    if not path.is_file():
        return {"present": False, "docs": [], "issues": []}
    raw, err = guides.read(path)
    if err:
        return {"present": True, "docs": [], "issues": [{"target": FILE, "detail": err}]}
    ok, errors = guides.items(raw.get("extraDocs"), "extraDocs", required=("title", "href", "place"), check=_check)
    docs = [{"id": d["id"].strip(), "title": d["title"].strip(), "href": posixpath.normpath(d["href"].strip()), "place": d["place"],
             "card": bool(d.get("card")), "when": (d.get("when") or "").strip(), "what": (d.get("what") or "").strip(),
             "sections": [[a.strip(), b.strip()] for a, b in d.get("sections") or []]} for d in ok]
    return {"present": True, "docs": docs, "issues": errors}


def empty():
    return {"present": False, "docs": [], "issues": []}


def of(md, place=None, card=None):
    docs = ((md or {}).get("portal") or {}).get("docs") or []
    return [d for d in docs if (place is None or d["place"] == place) and (card is None or d["card"] == card)]


def broken_links(out, docs):
    """등록 문서의 href 파일·sections 절 id 실존을 본다 → (검사한 링크 수, 깨진 링크 ["href" 또는 "href#id"])."""
    out = Path(out)
    n, broken = 0, []
    for d in docs:
        n += 1
        target = out / d["href"]
        try:
            ids = set(re.findall(r'\sid="([^"]+)"', target.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            broken.append(d["href"])
            n += len(d["sections"])
            broken += ["%s#%s" % (d["href"], a) for a, _ in d["sections"]]
            continue
        for a, _ in d["sections"]:
            n += 1
            if a not in ids:
                broken.append("%s#%s" % (d["href"], a))
    return n, broken
