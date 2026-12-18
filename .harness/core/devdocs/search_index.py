"""전체 검색 색인 — 헤더 검색창이 읽는 `assets/search-index.js` 를 렌더된 HTML 에서 만든다.

색인은 렌더러의 데이터 모델이 아니라 디스크에 쓰인 페이지에서 읽는다. 그래야 `--only` 부분 빌드 뒤에도
모든 페이지가 색인에 남고, 엔진 밖에서 덧붙인 페이지(프로젝트 전용 운영 매뉴얼 장 등)도 같은 방법으로 들어온다.
산출물이 file:// 로 열리므로 fetch 대신 전역 변수에 싣는 JS 파일로 쓴다.

항목 단위:
- 접이식 항목(`[data-row][id]`) — API·테이블·용어·에러 코드·시퀀스·배치 Job·외부 벤더 하나. 검색어는 그 행의 `data-search`.
- 그 밖의 절 — `h2`·`h3` 와 그 절의 본문 앞부분. 링크는 제목 또는 가장 가까운 조상의 id.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

INDEX_REL = "assets/search-index.js"
# 개요는 다른 문서를 요약한 대시보드라 결과가 겹친다. ERD 캔버스는 그림이라 글이 없다. 검색 페이지는 결과 화면이다
SKIP = {"index.html", "erd/canvas.html", "search.html"}
SKIP_DIRS = {"assets", "metadata", "history", "by-service"}
SNIPPET = 180
# 본문 첫 문단이 항목 설명이 아닌 산출물 — API 는 예시 근거, 시퀀스는 그림 안내가 먼저 나온다. 요약 없이 제목·경로·배지만 보인다
NO_SNIPPET = {"api", "sequences"}
SECTION_TEXT = 1500
# 확인 상태·판정 배지는 결과마다 붙어 있어 구분에 도움이 되지 않는다
_NOISY_BADGE = re.compile(r"\b(s|v|x)-[A-Z_]+\b")
# pre 는 Mermaid 원문·코드 블록이라 검색 결과 요약을 흐린다
_SKIP_TAGS = {"script", "style", "svg", "template", "nav", "noscript", "button", "select", "pre"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _clip(s, n):
    s = _clean(s)
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []          # (tag, attrs dict)
        self.skip = 0
        self.items = []
        self.title = ""
        self.nav = []            # 머리 메뉴 (href, 이름) — 묶음 이름·순서의 출처
        self._title_buf = None
        self._nav_a = None
        self.row = None          # 진행 중인 접이식 항목
        self.sec = None          # 진행 중인 절
        self._h1 = None
        self.h1 = ""

    # ── 보조 ──
    def _ancestor_id(self):
        for _, a in reversed(self.stack):
            if a.get("id"):
                return a["id"]
        return ""

    def _close_sec(self):
        if self.sec:
            s = self.sec
            self.items.append({"kind": "sec", "id": s["id"], "title": _clean(s["title"]),
                               "snippet": _clip(s["p"], SNIPPET), "text": _clip(s["text"], SECTION_TEXT)})
            self.sec = None

    # ── 파서 ──
    def handle_starttag(self, tag, attrs):
        a = dict((k, v or "") for k, v in attrs)
        if tag == "title":
            self._title_buf = []
        in_nav = any(t == "nav" for t, _ in self.stack)
        if in_nav and tag == "a" and a.get("href"):
            self._nav_a = [a["href"], []]
        if tag in _VOID:
            if tag == "br":
                self.handle_data(" ")   # 줄바꿈으로 나뉜 문장이 붙어 버리지 않게 한다
            return
        self.stack.append((tag, a))
        if self.skip or tag in _SKIP_TAGS:
            self.skip += 1
            return
        if tag == "h1" and self.row is None:
            self._h1 = []
        if self.row is None and "data-row" in a and a.get("id"):
            self._close_sec()
            self.row = {"depth": len(self.stack), "id": a["id"], "search": a.get("data-search", ""),
                        "parts": [], "part": None, "inSummary": 0, "p": None, "pDone": False}
            return
        r = self.row
        if r is not None:
            if tag == "summary" and not r["inSummary"] and len(self.stack) == r["depth"] + 1:
                r["inSummary"] = len(self.stack)
            elif r["inSummary"]:
                cls = a.get("class", "")
                if "badge" in cls.split() or len(self.stack) == r["inSummary"] + 1:
                    r["parts"].append([cls, []])
                    r["part"] = len(self.stack)
            elif tag == "p" and not r["pDone"] and len(self.stack) == r["depth"] + 2:
                # 본문 첫 문단만 — 그림 안의 안내 문구("펼치면 렌더한다")는 더 깊이 있다
                r["p"] = []
            return
        if tag in ("h2", "h3"):
            self._close_sec()
            self.sec = {"id": a.get("id") or self._ancestor_id(), "title": "", "inTitle": len(self.stack),
                        "p": "", "inP": 0, "text": "", "badge": 0}
        elif self.sec and self.sec["inTitle"] and "badge" in a.get("class", "").split() and not self.sec["badge"]:
            # 제목 옆 상태 배지(자동·수기)는 제목이 아니다
            self.sec["badge"] = len(self.stack)
        elif tag == "p" and self.sec and not self.sec["p"] and not self.sec["inTitle"]:
            self.sec["inP"] = len(self.stack)

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if tag == "title" and self._title_buf is not None:
            self.title = _clean("".join(self._title_buf))
            self._title_buf = None
        if tag == "a" and self._nav_a is not None:
            self.nav.append((self._nav_a[0], _clean("".join(self._nav_a[1]))))
            self._nav_a = None
        if not self.stack:
            return
        # 닫는 태그가 빠진 HTML 도 견딘다 — 같은 이름의 가장 가까운 여는 태그까지 걷는다
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if idx is None:
            return
        while len(self.stack) > idx:
            depth = len(self.stack)
            t, _ = self.stack.pop()
            if self.skip:
                self.skip -= 1
                continue
            if t == "h1" and self._h1 is not None:
                self.h1 = _clean("".join(self._h1))
                self._h1 = None
            r = self.row
            if r is not None:
                if r["part"] == depth:
                    r["part"] = None
                if r["inSummary"] == depth:
                    r["inSummary"] = 0
                if t == "p" and r["p"] is not None and not r["pDone"]:
                    r["pDone"] = len(_clean("".join(r["p"]))) >= 15
                    if not r["pDone"]:
                        r["p"] = None
                if depth == r["depth"]:
                    self._close_row()
                continue
            s = self.sec
            if s:
                if s["badge"] == depth:
                    s["badge"] = 0
                if s["inTitle"] == depth:
                    s["inTitle"] = 0
                if s["inP"] == depth:
                    s["inP"] = 0

    def handle_data(self, data):
        if self._title_buf is not None:
            self._title_buf.append(data)
        if self._nav_a is not None:
            self._nav_a[1].append(data)
        if self.skip:
            return
        if self._h1 is not None:
            self._h1.append(data)
        r = self.row
        if r is not None:
            if r["part"] is not None and r["parts"]:
                r["parts"][-1][1].append(data)
            elif r["p"] is not None and not r["pDone"]:
                r["p"].append(data)
            return
        s = self.sec
        if s:
            if s["inTitle"]:
                if not s["badge"]:
                    s["title"] += data
            else:
                if s["inP"]:
                    s["p"] += data
                if len(s["text"]) < SECTION_TEXT * 2:
                    s["text"] += " " + data

    def _close_row(self):
        r, self.row = self.row, None
        title, sub, badges, desc = [], [], [], ""
        for cls, buf in r["parts"]:
            text = _clean("".join(buf))
            classes = cls.split()
            if not text:
                continue
            if "badge" in classes:
                if not any(_NOISY_BADGE.fullmatch(c) for c in classes):
                    badges.append(text)
            elif "desc" in classes:
                desc = text
            elif "sub" in classes or "en" in classes:
                if not sub:
                    sub.append(text)
            elif "tags" not in classes:
                title.append(text)
        snippet = desc or _clean("".join(r["p"] or []))
        text = _clean(r["search"])
        if snippet and len(snippet) <= SNIPPET:
            # 요약에 이미 실린 글은 검색어에서 뺀다 — 검색창은 요약도 함께 찾으므로 결과는 같고 색인이 가벼워진다
            text = _clean(text.replace(snippet, " "))
        self.items.append({"kind": "row", "id": r["id"], "title": " ".join(title), "sub": " ".join(sub),
                           "badges": badges, "snippet": _clip(snippet, SNIPPET), "text": text})

    def close(self):
        super().close()
        self._close_sec()


def _pages(out):
    for p in sorted(out.rglob("*.html")):
        rel = p.relative_to(out).as_posix()
        if rel in SKIP or rel.split("/", 1)[0] in SKIP_DIRS:
            continue
        yield rel, p


def _groups(out):
    """묶음 이름과 순서 — 개요 페이지의 머리 메뉴를 따른다. 메뉴에 없는 폴더는 뒤에 붙는다."""
    home = out / "index.html"
    order = {}
    if home.is_file():
        pp = _Page()
        pp.feed(home.read_text(encoding="utf-8"))
        pp.close()
        for href, label in pp.nav:
            href = href.split("#", 1)[0]
            if "/" not in href or href.startswith(("http:", "https:", "../")):
                continue
            order.setdefault(href.split("/", 1)[0], (len(order), label))
    return order


def build(out):
    out = Path(out)
    order = _groups(out)
    groups, items = {}, []
    for rel, path in _pages(out):
        pp = _Page()
        pp.feed(path.read_text(encoding="utf-8"))
        pp.close()
        top = rel.split("/", 1)[0]
        if top not in groups:
            pos, label = order.get(top, (len(order) + len(groups), pp.h1 or pp.title.split(" · ", 1)[0] or top))
            groups[top] = {"key": top, "label": label, "order": pos}
        page_title = pp.h1 or pp.title.split(" · ", 1)[0]
        for it in pp.items:
            if not it["title"] and not it.get("snippet"):
                continue
            href = rel + ("#" + it["id"] if it["id"] else "")
            text = it["text"]
            if it["kind"] == "sec":
                # 절 결과는 어느 문서의 절인지 함께 보인다 — 같은 묶음에 여러 페이지가 있으면 구분이 된다
                items.append([top, href, it["title"] or page_title, page_title, [], it["snippet"], text])
            else:
                snippet = "" if top in NO_SNIPPET else it["snippet"]
                items.append([top, href, it["title"] or it["id"], it["sub"], it["badges"], snippet, text])
    gl = sorted(groups.values(), key=lambda g: g["order"])
    return {"v": 1, "groups": [{"key": g["key"], "label": g["label"]} for g in gl], "items": items}


def render_js(data):
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return ("// 개발 산출물 전체 검색 색인 — dev-docs build 가 렌더된 HTML 에서 만든다. 손으로 고치지 않는다\n"
            "window.DD_SEARCH_INDEX=%s;\n" % body)


def write(out, writer=None):
    """색인을 쓰고 바뀌었는지 돌려준다. writer 는 (경로, 텍스트) → bool 이다(엔진의 _write)."""
    out = Path(out)
    text = render_js(build(out))
    p = out / INDEX_REL
    if writer is not None:
        return writer(p, text)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    if p.is_file() and p.read_bytes() == data:
        return False
    p.write_bytes(data)
    return True
