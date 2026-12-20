"""기획서 한 권 — 기획 문서 전체를 장의 차례가 고정된 HTML 파일 하나로 싣는다 (스펙 0221 · 0222 · 0224 · 0225 · ADR h0183).
같은 장을 Figma 로 옮길 묶음으로도 만든다 (스펙 0227 · ADR h0184).

문서별 화면(render_planning)과 같은 화면용 dict 를 읽는다. 원본에 재료가 없는 장은 만들지 않는다. 요구의 수용 기준, 정책의
수치 기준 표, 근거 참조, 흐름 요약의 표는 싣지 않는다(ADR h0183 결정 3). 스타일과 스크립트를 파일 안에 담아 그 파일
하나로 열린다(결정 5).
"""
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import planning_layout as pl
from . import render_planning as rp

h = html.escape

# 앞 판과 견준 표시 (스펙 0225 · ADR h0183 결정 6). same 은 표시하지 않는다
ST_WORDS = {"same": "기존", "add": "추가", "mod": "수정", "del": "삭제"}
ST_COLORS = {"add": "#16a34a", "mod": "#d97706", "del": "#dc2626"}
FLOW_LABEL_RX = re.compile(r'data-n="[se]\d+">.*?<title>(.*?)</title>', re.S)
FLOW_NODE_RX = re.compile(r'<a class="(fl-n[^"]*)"((?:(?!</a>).)*?<title>(.*?)</title>)', re.S)
# 모바일 화면의 크기 — 처음은 360 × 780 이다 (스펙 0222)
SIZES = ((320, 568), (360, 780), (390, 844), (412, 915))
BASE_SIZE = (360, 780)
BASE_STATE = "기본"
# 디스크립션의 줄에 바로 보이는 설명 항목. 나머지 항목은 접어 둔다. 요소 줄은 모두 접는다
AREA_KEYS = ("동작", "표시 조건", "선택지", "형식", "이동", "제한")
ELEMENT_WORDS = {"버튼": "단추", "주버튼": "단추", "링크": "링크", "확인란": "체크"}
TEXT_FIELDS = ("입력", "여러 줄")
QUIET_CHANGES = ("문구", "조작")     # 그림 없이 문구나 조작만 바뀌는 상태 — 화면 상태 표의 화면 변화 값이다
SENTENCE_RX = re.compile(r"(?<=[다요음임])\. ")
SCOPE_WORDS = {"MVP": "1차"}
TODO_RX = re.compile(r"^정의 전:\s*(.+)$")
SCR_RX = re.compile(r"SCR-\d{3}")
MV_RX = re.compile(r"MV-\d{2,3}")
COMMON_GROUP = "공통 정의"
ENTRY_KIND = "진입"      # 화면 상태 표의 종류 — 그 화면에 들어왔을 때의 상태다
INPUT_RULES = "공통 입력 규칙"   # 화면 구조 문서의 절 이름이자 공통 정의의 장 이름 (스펙 0229)
COMMON_MIN = 2          # 이 수 이상의 화면에 같은 이름으로 있는 상태를 공통 상태로 싣는다
# UI 결정 번호(UI-03)와 결정 기록 번호(DR-02)도 문서를 맞춰 보는 번호라 뺀다 (스펙 0231)
REF_RX = re.compile(r"\s*\((?:답변 )?Q-\d{2,3}[^)]*\)|\s*\((?:FN|POL|REQ)-\d{3}[^)]*\)|\s*\((?:UI|DR)-\d{2,3}\)|\s*(?<![A-Za-z])(?:UI|DR)-\d{2,3}|`")
TBD_RX = re.compile(r"\[미결정(?::\s*([^\]]+))?\]")
POL_PAGE_WEIGHT = 22    # 한 장에 싣는 규칙 줄 수의 어림 — 넘으면 다음 정책은 새 장이다
FLOW_TOOLS = (("out", "−", "축소"), ("in", "+", "확대"), ("fit", "맞춤", ""), ("full", "전체 화면", ""))
# ── Figma 로 옮길 묶음 (스펙 0227) ──
FIGMA_PART = 20         # 변환 한 번이 받는 장 수의 한도 (2026-12-19 실측)
FIGMA_GAP = 120         # 캔버스에서 프레임 사이
FIGMA_H = 1080          # 프레임의 높이 — 장이 1920 × 1080 이다 (참고 기획서의 크기, 요청자 2026-12-19)
FLOW_GROUP = "사용자 흐름"     # 이 묶음의 장은 높이를 맞추지 않고 다른 페이지에 둔다 (요청자 2026-12-19)
FIGMA_SAFE = 10         # 재는 브라우저와 변환이 글을 줄 바꾸는 자리가 달라도 넘치지 않게 남기는 높이
# 재는 브라우저 — 환경 변수에 실행 파일을 적거나 off 로 끈다. 없으면 아래 이름과 자리에서 찾는다
BROWSER_ENV = "HARNESS_FIGMA_BROWSER"
BROWSER_NAMES = ("msedge", "chrome", "chromium", "google-chrome", "chromium-browser")
BROWSER_PATHS = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
# 브라우저가 없을 때 한 장에 싣는 설명 줄과 상태 카드의 높이 어림(px) — 글의 양으로 센다. 이때는 프레임 높이가 같지 않다
DESC_PAGE = 900
NOTE_TAG_RX = re.compile(r'<(?:div|section|nav|button|span|a|label|p|ul|li)\b[^>]*\bdata-lo-note="([^"]+)"[^>]*>')
# 화면의 한 권 위에 얹는 스타일 — 장을 제자리에 세우고, 조작 단추를 숨기고, 가짜 요소 번호 대신 요소 번호(.xn)를 보인다.
# 변환이 아래로 밀린 영역의 가짜 요소를 엉뚱한 자리에 찍고 테두리로 그린 세모를 네모로 찍으며 ▶ 는 그림 글자로 바꾼다 (2026-12-19 실측)
FIGMA_CSS = (
    "body{background:#fff}.slide{position:static;transform:none;margin:0 0 40px;min-height:1080px}.in{min-height:1080px}"
    # 모바일 화면의 보이는 높이 — 화면 설계 장이 한 장에 들어가게 화면에서 보는 한 권(780)보다 낮다
    ".phone:not(.part) .lo-screen{min-height:660px}"
    ".stage{position:relative}.vcap{margin:0;padding:8px 14px 0;font-size:13px;color:var(--sub)}"
    ".band{height:34px;margin:0 14px;border-radius:6px;background:var(--ink);color:#fff;font:600 14px/34px sans-serif;text-align:center}"
    ".band.up{margin-top:6px;margin-bottom:8px}.band.down{margin-top:8px}.win{overflow:hidden}"
    # 폰 안의 절취선 — 이 장에 보이지 않는 영역은 숨기고, 위아래로 이어지는 자리를 폰 화면 안에 알린다
    ".cut-off{display:none !important}.cut{flex:none;position:relative;height:26px;margin:0 !important;padding:0 !important;"
    "background:#f1f5f9;color:#475569;font:600 11px/26px sans-serif;text-align:center}.cut.down{margin-top:auto !important}"
    ".cut.down+*{margin-top:0 !important}.cut svg{position:absolute;left:0;width:100%;height:8px}.cut.up svg{bottom:-4px}"
    ".cut.down svg{top:-4px}"
    ".divider .in{background:#111827;color:#fff;padding:120px 120px 40px}.divider .in>footer{border-top-color:#374151;color:#9ca3af}"
    ".divider .in>footer b{color:#fff}.dv p.k{margin:0;font-size:26px;color:#9ca3af}.dv h1{margin:8px 0 14px;font-size:68px}"
    ".dv .bar{width:96px;height:5px;background:var(--accent);margin-bottom:44px}.dv dl{display:grid;grid-template-columns:repeat(3,1fr);"
    "gap:30px 60px;margin:0}.dv dt{font-size:14px;color:#9ca3af;margin-bottom:8px}.dv dd{margin:0;font-size:18px;line-height:1.7}"
    ".dv dd a{color:#93c5fd}"
    ".st0 td{background:#f8fafc}"
    ".commons{margin:0;padding-left:26px;display:grid;gap:14px;font-size:20px;line-height:1.6}"
    ".states .dl.cm{padding:12px 16px 14px;border-top:1px solid var(--line);background:#fff;font-size:15px}"
    ".measuring .slide,.measuring .in{min-height:0}.in{padding:28px 44px 20px}.stage{padding-bottom:12px}"
    ".fv{height:auto;overflow:visible;cursor:default}.ftools,.sizes{display:none}"
    ".phone [data-lo-note]::before,.pcframe [data-lo-note]::before{display:none}"
    ".xn{display:block;position:absolute;left:-32px;top:8px;width:22px;height:22px;border-radius:50%;background:var(--ink);color:#fff;"
    "font:700 12px/22px sans-serif;font-style:normal;text-align:center}"
    '.phone [data-area="상단"] .lo-btn>.xn{left:-26px;top:5px}'
    ".xo{display:block;position:absolute;left:-3px;top:-3px;right:-3px;bottom:-3px;border:1.5px dashed #475569;border-radius:8px}"
    ".phone [data-lo-note],.pcframe [data-lo-note]{outline:0}"
    '.tr-g li i::after{content:"►";border:0;top:-9px;right:-3px;font:400 12px/18px sans-serif;color:#64748b}'
    ".t.desc tbody tr{cursor:default}.t.desc .dl+.dl{margin-top:8px;font-size:15px}"
    # 장마다 그 장이 설명하는 영역과 요소만 강조하고 나머지는 흐리게 둔다 (요청자 2026-12-20). 테두리는 요소로 둔다(변환이 outline 을 옮기지 않는다)
    ".fx-dim{opacity:.28}.fx-dim>.xn{background:#94a3b8}.fx-on{background:#eff6ff}"
    ".fx-on>.xo{border:2.5px solid #2563eb;left:-5px;top:-5px;right:-5px;bottom:-5px}.fx-on.fx-part>.xo{border:2px dashed #2563eb}"
    ".fx-on>.xn{background:#2563eb;width:28px;height:28px;line-height:28px;font-size:15px;left:-40px;top:6px}"
    ".xs{display:block;position:absolute;left:-5px;top:-5px;right:-5px;bottom:-5px;border:2.5px solid #2563eb;border-radius:9px}"
    ".fx-off{opacity:.35}.t.desc tbody tr:not(.c-add):not(.c-mod):not(.c-del) .no,.t.desc tbody tr:not(.c-add):not(.c-mod):not(.c-del) .sno"
    "{background:#2563eb;color:#fff}"
    ".t.desc tr.ctx td{background:#eff6ff;color:#1e40af;font-size:14px;font-weight:600;padding:6px 10px}.t.desc tr.ctx .no{margin-right:8px}"
    ".cont-k{font-size:12px;font-weight:400;color:var(--sub)}"
    ".desc-note{margin-left:12px;font-size:13px;font-weight:400;color:var(--sub)}")


def _clean(text):
    """읽는 사람에게 필요 없는 근거 참조(확인 항목·문서 ID 괄호)와 코드 표시를 뺀다."""
    return REF_RX.sub("", text or "").strip()


def _tbd(page):
    """정하지 않은 값 — 꺾쇠 표기 대신 읽기 쉬운 표시로 보인다. 그림(svg) 안에서는 꼬리표 없이 글로만 적는다: 그림 안에 HTML
    꼬리표를 넣으면 브라우저가 그 자리에서 그림을 닫아 뒤의 글이 그림 밖으로 쏟아진다."""
    def word(m):
        return "정하지 않음%s" % ("·설계 때 정함" if m.group(1) == "설계" else "")

    parts = re.split(r"(<svg\b.*?</svg>)", page, flags=re.S)
    return "".join(TBD_RX.sub(word, x) if i % 2 else TBD_RX.sub(lambda m: '<em class="tbd">%s</em>' % word(m), x)
                   for i, x in enumerate(parts))


def _dot(st):
    """앞 판과 달라진 항목의 색 점. 같은 항목에는 붙이지 않는다."""
    return '<i class="chg c-%s" title="%s"></i>' % (st, ST_WORDS[st]) if st in ST_COLORS else ""


class Book:
    def __init__(self, view, prev=None, edition=None, export=False, split=True):
        self.view = view
        self.export = export    # Figma 로 옮길 장 — 세부를 펼치고 조작 단추를 빼고 긴 장을 나눈다 (스펙 0227)
        self.split = split      # 긴 장을 여기서 어림해 나눈다. 브라우저가 재서 나눌 때는 나누지 않고 넘긴다
        self.edition = edition or {}
        self.styles = []        # 화면 안 번호의 색 — 장의 자리표로 범위를 좁힌 규칙이다
        self._old = None
        self._prev_view = prev
        self.docs = view["docs"]
        self.slides = []        # (묶음, 자리표, HTML)
        self.sections = []      # (묶음, 첫 장의 자리표)
        rqds = self.by("RQD")
        self.rqd = rqds[0] if rqds else None
        self.reqs = [r for d in rqds for r in d.get("req_detail", [])]
        # 서비스 이름 — 요구사항 정의서의 이름에서 문서 종류를 뺀 것이다. 정의서가 없으면 저장소 이름이다
        self.name = re.sub(r"\s*요구사항 정의서$", "", (self.rqd or {}).get("name") or "") or view.get("project") or view["site"]
        self.scrs = {d["id"]: d for d in self.by("SCR") if d["id"]}
        self.fns = {d["id"]: d for d in self.by("FN") if d["id"]}
        # 요구 → 그 요구를 근거로 삼은 기능의 화면
        self.req_scr = {}
        for f in self.fns.values():
            for r in f.get("reqs", []):
                for s in f.get("screens", []):
                    if s not in self.req_scr.setdefault(r, []):
                        self.req_scr[r].append(s)
        # 화면 설계 장을 만드는 화면 — {화면 ID: (기기, 기본 배치, 그 기기의 나머지 배치, 배치 전체)}
        self.design = {}
        for sid, d in self.scrs.items():
            lay = rp.scr_layout(d)
            found = self._base(lay) if lay else None
            if found:
                self.design[sid] = found + (lay,)
        self.menu = []          # 화면 구조의 메뉴 구조 행 [{역할, 메뉴, 화면, 주요 작업}]
        self.moves = {}         # 화면 이동 ID → 도착 화면 ID 들 (화면 흐름 표의 다섯째 칸)
        for m in self.by("MAP"):
            rows = rp._table_rows(rp._sec(m, "메뉴 구조"))
            if rows:
                self.menu += [dict(zip(rows[0], r)) for r in rows[1:]]
            for r in rp._table_rows(rp._sec(m, "화면 흐름"))[1:]:
                if len(r) > 4 and MV_RX.fullmatch(r[0].strip()):
                    self.moves[r[0].strip()] = SCR_RX.findall(r[4])

    def by(self, kind):
        return [d for d in self.docs if d["kind"] == kind]

    # ── 앞 판과 견주기 (스펙 0225) ──
    def _rules(self, p):
        """정책의 규칙 [(항목, 규칙)] — 주요 제한이 있으면 그것이고, 없으면 규칙 본문의 줄이다."""
        limits = p.get("limits") or []
        if limits:
            return [(x["item"], x["text"]) for x in limits]
        return [("", rp._plain(l)) for l in rp._sec(p, "규칙 본문") if l.strip() and not rp._is_none([l])]

    def _flow(self, f):
        """기능의 업무 흐름도 (기본 흐름의 줄, [(SVG, 설명)]). 그리지 않는 기능은 그림이 없다."""
        if not f.get("flow_drawn"):
            return [], []
        basic = rp._sec(f, "기본 흐름")
        return basic, rp.flow_diagrams(basic, rp._sec(f, "예외 흐름"), f.get("flow_labels"), f.get("flow_detail"))["figs"]

    @staticmethod
    def _note_paths(lay):
        """설명 번호 → 견줄 열쇠. 요소 번호는 `영역 이름/요소 이름` 이라 같은 이름의 요소가 여러 영역에 있어도 섞이지 않는다."""
        notes = lay["notes"]
        return {n: ((notes.get(n.split("-")[0], {}).get("name", "") + "/") if "-" in n else "") + x["name"] for n, x in notes.items()}

    def index(self):
        """견줄 항목의 값 — {종류: {열쇠: 값}}."""
        out = {"req": {r["id"]: (r["name"], _clean(r["fields"].get("내용", ""))) for r in self.reqs},
               "rule": {(p["id"], a): _clean(b) for p in self.by("POL") for a, b in self._rules(p)},
               "scr": {sid: d["sections"] for sid, d in self.scrs.items()},
               "trans": {(p["id"], st, ev, to): True for p in self.by("POL")
                         for st, moves in rp.state_transitions(rp._sec(p, "상태 전이")) for ev, to in moves},
               "flow": {}, "note": {}, "variant": {}}
        for fid, f in self.fns.items():
            figs = self._flow(f)[1]
            if figs:
                out["flow"][fid] = [html.unescape(x) for x in FLOW_LABEL_RX.findall("".join(svg for svg, _ in figs))]
        for sid, (dev, base, others, lay) in self.design.items():
            paths = self._note_paths(lay)
            for n, x in lay["notes"].items():
                out["note"][(sid, paths[n])] = (x.get("text", ""), list(x["items"]))
            for v in [base] + others:
                out["variant"][(sid, v["state"])] = v["nodes"]
        return out

    @property
    def old(self):
        if self._old is None and self._prev_view is not None:
            self._old = Book(self._prev_view).index()
        return self._old

    def st(self, kind, key, val):
        """앞 판과 견준 상태 — same·add·mod. 견줄 앞 판이 없으면 빈 글이다."""
        if self.old is None:
            return ""
        was = self.old[kind]
        if key not in was:
            return "add"
        return "same" if was[key] == val else "mod"

    def gone(self, kind, keep, own=lambda k: True):
        """앞 판에 있었고 지금 없는 항목 [(열쇠, 값)]. own 은 이 자리에 속하는 열쇠만 고른다."""
        if self.old is None:
            return []
        return [(k, v) for k, v in self.old[kind].items() if own(k) and k not in keep]

    @staticmethod
    def _base(lay):
        """기본 화면으로 그릴 배치 — 모바일 배치가 있으면 모바일, 없으면 PC 다. (기기, 기본 배치, 그 기기의 나머지 배치)."""
        for dev in ("모바일", "PC"):
            own = [v for v in lay["variants"] if v["device"] == dev]
            whole = [v for v in own if not v.get("part")]
            base = next((v for v in whole if v["state"] == BASE_STATE), None) or (whole[0] if whole else None)
            if base:
                return dev, base, [v for v in own if v is not base]
        return None

    def scr_link(self, sid):
        """화면 ID — 화면 설계 장이 있으면 그 장으로 가는 링크다."""
        return '<a href="#%s">%s</a>' % (h(sid), h(sid)) if sid in self.design else h(sid)

    def slide(self, group, title, body, right="", cls="", anchor="", frame="", row=""):
        if group not in [g for g, _ in self.sections]:
            anchor = anchor or "sec-%d" % (len(self.sections) + 1)
            self.sections.append((group, anchor))
        # 프레임 이름의 뒤쪽 — 그 장의 문서 ID 나 몇 번째 장인지다. 앞쪽(장 번호와 묶음)은 묶음을 쌀 때 붙인다
        part = re.search(r"\(\d+/\d+\)", title or "")
        tail = frame or (anchor if anchor and not anchor.startswith("sec-") else (part.group(0) if part else ""))
        mark = ' data-frame="%s"' % h(tail) if self.export else ""
        if mark and row:        # 캔버스에서 같은 줄에 놓을 장의 묶음
            mark += ' data-row="%s"' % h(row)
        head = '<header><h1>%s</h1><span>%s</span></header>' % (h(title), right) if title else ""
        self.slides.append(
            '<section class="slide %s"%s data-group="%s"><div class="in">%s<div class="body">%s</div>'
            '<footer><span>%s 기획서</span><b>%d</b><span>%s</span></footer></div></section>'
            % (cls, (' id="%s"' % anchor if anchor else "") + mark, h(group), head, body, h(self.name), len(self.slides) + 1,
               h(self.edition.get("label", ""))))

    # ── 장 ──
    def cover(self):
        summary = (self.rqd or {}).get("summary", "")
        device = next((d.get("device") for d in self.by("MAP") if d.get("device")), "")
        date = (self.view.get("meta", {}).get("generatedAt") or "")[:10]
        facts = [("판", self.edition.get("label", "")), ("작성일", date), ("대상 기기", device)]
        self.slide("표지", "", '<div class="cover"><p class="tag">기획서</p><h1>%s</h1><p class="sub">%s</p><dl>%s</dl></div>' % (
            h(self.name), h(rp._first_sentence(summary)) if summary else "",
            "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (h(k), h(v)) for k, v in facts if v)), cls="is-cover")

    def history(self):
        """개정 이력 — 판마다 한 줄이다. 판은 승인 대장이나 판 기록을 바꾼 커밋 하나다 (스펙 0225 · 0232 · ADR h0183 결정 4)."""
        rows = self.edition.get("history") or []
        if not rows:
            return
        body = "".join("<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            h(r["label"]), h(r.get("date", "")), h(" · ".join(x for x in (", ".join(r.get("ids", [])), r.get("note", "")) if x) or "-"), h(", ".join(r.get("who", [])) or "-"))
            for r in rows)
        self.slide("개정 이력", "개정 이력",
                   '<table class="t hist"><thead><tr><th>판</th><th>날짜</th><th>승인한 문서나 사유</th><th>승인자</th></tr></thead>'
                   '<tbody>%s</tbody></table><p class="note">한 판은 승인 대장이나 판 기록을 바꾼 커밋 하나다.</p>' % body,
                   right="지금 보는 판 " + h(self.edition.get("label", "")))

    def overview(self):
        if not self.rqd:
            return
        users = rp._table_rows(rp._sec(self.rqd, "사용자"))
        first = [r for r in self.reqs if r["fields"].get("출시 범위") == "MVP" and r["kind"] == "기능"]
        later = [r for r in self.reqs if r["fields"].get("출시 범위") not in ("MVP", None)]
        left = '<h2>무엇을 만드나</h2><p class="lead">%s</p>' % h(self.rqd.get("summary", ""))
        if len(users) > 1:
            left += '<h2>누가 쓰나</h2><table class="t"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (
                "".join("<th>%s</th>" % h(c) for c in users[0][:2]),
                "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % h(_clean(c)) for c in r[:2]) for r in users[1:]))
        right = ""
        if first:
            right += '<h2>첫 출시 범위</h2><ul class="nums">%s</ul>' % "".join(
                "<li><b>%s</b><span>%s</span></li>" % (h(r["name"]), h(_clean(r["fields"].get("내용", "")))) for r in first)
        if later:
            right += '<h2>첫 출시에서 하지 않는 것</h2><ul class="plain">%s</ul>' % "".join(
                "<li>%s <em>%s</em></li>" % (h(r["name"]), h(r["fields"].get("출시 범위", ""))) for r in later)
        self.slide("개요", "개요", '<div class="cols2"><div>%s</div><div>%s</div></div>' % (left, right))

    def requirements(self):
        if not self.reqs:
            return
        rows = "".join(
            '<tr id="%s"><td class="id">%s</td><td>%s</td><td><b>%s</b></td><td>%s</td><td>%s</td><td class="id">%s</td></tr>' % (
                h(r["id"]), _dot(self.st("req", r["id"], (r["name"], _clean(r["fields"].get("내용", ""))))) + h(r["id"]),
                h(r["kind"]), h(r["name"]), h(_clean(r["fields"].get("내용", ""))),
                h(SCOPE_WORDS.get(r["fields"].get("출시 범위", ""), r["fields"].get("출시 범위", ""))),
                ", ".join(self.scr_link(x) for x in self.req_scr.get(r["id"], [])) or "-") for r in self.reqs)
        rows += "".join('<tr class="gone"><td class="id">%s%s</td><td></td><td><b>%s</b></td><td>%s</td><td></td><td></td></tr>' % (
            _dot("del"), h(k), h(v[0]), h(v[1])) for k, v in self.gone("req", {r["id"] for r in self.reqs}))
        self.slide("요구사항", "요구사항정의서",
                   '<table class="t dense"><thead><tr><th>요구사항 ID</th><th>구분</th><th>요구사항</th><th>설명</th><th>출시</th>'
                   '<th>관련 화면 ID</th></tr></thead><tbody>%s</tbody></table>' % rows, right="요구 %d개" % len(self.reqs),
                   anchor=(self.rqd or {}).get("id") or "")

    def _menu_screens(self, row):
        """메뉴 구조 한 행의 화면 칸 → [(화면 ID 또는 "", 이름, 정의됨)]."""
        out = []
        for one in [x.strip() for x in row.get("화면", "").split(",") if x.strip()]:
            todo = TODO_RX.match(one)
            if todo:
                out.append(("", todo.group(1).strip(), False))
            elif one in self.scrs:
                out.append((one, self.scrs[one]["name"] or one, True))
            else:
                out.append((one if SCR_RX.fullmatch(one) else "", one, False))
        return out

    def ia(self):
        groups = {}
        for row in self.menu:
            groups.setdefault(re.sub(r"\s*\(.*\)", "", row.get("메뉴", "")), []).extend(self._menu_screens(row))
        if not groups:
            return
        cols = ""
        for i, (g, items) in enumerate(groups.items(), 1):
            lis = "".join('<li%s><span>%s</span><i>%s</i></li>' % ("" if done else ' class="todo"', (_dot(self.st("scr", sid, self.scrs[sid]["sections"])) if done else "") + h(name),
                self.scr_link(sid) if done else "정의 전")
                          for sid, name, done in items)
            cols += '<div class="ia-col"><div class="ia-h"><b>%s</b><span>%02d</span></div><ul>%s</ul></div>' % (h(g), i, lis)
        self.slide("IA", "IA", '<div class="ia"><div class="ia-root">%s</div><div class="ia-cols">%s</div></div>'
                               '<p class="note">점선 상자는 화면 구조에는 있지만 아직 화면 정의서가 없는 화면이다.</p>' % (h(self.name), cols),
                   anchor=next((m["id"] for m in self.by("MAP") if m["id"]), ""))

    def flows(self):
        drawn = []
        for f in self.fns.values():
            basic, figs = self._flow(f)
            if figs:
                drawn.append((f, basic, figs))
        tools = "".join('<button type="button" data-z="%s"%s>%s</button>%s' % (
            k, ' aria-label="%s"' % a if a else "", t, '<span class="fpct">100%</span>' if k == "out" else "") for k, t, a in FLOW_TOOLS)
        for i, (f, basic, figs) in enumerate(drawn, 1):
            svgs = "".join(
                '<div class="flowfig"><div class="ftools" role="group" aria-label="그림 도구">%s</div><div class="fv">%s</div></div>' % (
                    tools, re.sub(r'(<svg class="fl"[^>]*?) width="[\d.]+" height="[\d.]+"', r"\1", re.sub(r' href="#flow-[be]-\d+"', "", svg)))
                for svg, _ in figs)
            stages = []
            for n, _ in rp._items(basic):
                st = ((f.get("flow_detail") or {}).get("기본 %d" % n) or {}).get("stage", "")
                if st and st not in stages:
                    stages.append(st)
            scr = ", ".join(self.scr_link(x) for x in f.get("screens", []))
            # 앞 판에 없던 단계는 테두리로, 없어진 단계는 그림 위에 줄을 그어 보인다. 단계의 글이 바뀐 것은 가르지 않는다
            change = ""
            if self.old is not None:
                labels = [html.unescape(x) for x in FLOW_LABEL_RX.findall(svgs)]
                was = self.old["flow"].get(f["id"])
                if was is None:
                    change = '<p class="chgline">%s<b>%s</b></p>' % (_dot("add"), ST_WORDS["add"])
                else:
                    new = {x for x in labels if x not in was}
                    lost = [x for x in was if x not in labels]
                    if new:
                        svgs = FLOW_NODE_RX.sub(lambda m: '<a class="%s%s"%s' % (
                            m.group(1), " chg-add" if html.unescape(m.group(3)) in new else "", m.group(2)), svgs)
                    if new or lost:
                        change = '<p class="chgline">%s<b>%s</b>%s%s</p>' % (
                            _dot("mod"), ST_WORDS["mod"], " · 초록 테두리가 앞 판에 없던 단계다" if new else "",
                            " · 없어진 단계: " + ", ".join("<s>%s</s>" % h(x) for x in lost) if lost else "")
            self.slide("사용자 흐름", "사용자 흐름 (%d/%d)" % (i, len(drawn)),
                       '<p class="task"><span>과업 %d</span><b>%s</b> %s</p>%s%s'
                       '<p class="note">가운데 세로축이 정상 흐름이고, 오른쪽으로 나가는 상자가 예외다. 선 글자가 예외의 종류다.</p>' % (
                           i, h(f["name"] or f["id"]), h(_clean(f.get("description", ""))),
                           '<ul class="stages">%s</ul>' % "".join("<li>%s</li>" % h(x) for x in stages) if len(stages) > 1 else "",
                           change + svgs),
                       right="관련 화면 " + (scr or "정의 전"), anchor=f["id"])

    def screen_list(self):
        rows, done_n = "", 0
        for row in self.menu:
            where = re.sub(r"\s*\(.*\)", "", row.get("메뉴", ""))
            for sid, name, done in self._menu_screens(row):
                done_n += done
                reqs = sorted({q for f in (self.scrs[sid].get("scr_features", []) if done else []) for q in self.fns.get(f, {}).get("reqs", [])})
                rows += '<tr><td class="id">%s</td><td><b>%s</b></td><td>%s</td><td>%s</td><td class="id">%s</td><td>%s</td></tr>' % (
                    (_dot(self.st("scr", sid, self.scrs[sid]["sections"])) + self.scr_link(sid)) if done else "-", h(name), h(where),
                    h(_clean(row.get("주요 작업", ""))),
                    ", ".join('<a href="#%s">%s</a>' % (h(q), h(q)) for q in reqs) or "-",
                    '<span class="ok">완료</span>' if done else '<span class="wait">정의 전</span>')
        if not rows:
            return
        self.slide("화면 목록", "화면 목록",
                   '<table class="t screens"><thead><tr><th>화면 ID</th><th>화면 이름</th><th>IA 위치</th><th>하는 일</th><th>관련 요구사항</th>'
                   '<th>상태</th></tr></thead><tbody>%s</tbody></table>' % rows,
                   right="화면 %d개 중 %d개 완료" % (rows.count("<tr>"), done_n))

    def policies(self):
        blocks = []     # (줄 수, HTML)
        pols = self.by("POL")
        for p in pols:
            rows = self._rules(p)
            if not rows:
                continue
            used = [s for s, d in self.scrs.items() if p["id"] in d.get("scr_policies", [])]
            table = '<table class="t rules"><thead><tr><th>항목</th><th>규칙</th></tr></thead><tbody>%s</tbody></table>' % "".join(
                "<tr><td>%s<b>%s</b></td><td>%s</td></tr>" % (_dot(self.st("rule", (p["id"], a), _clean(b))), h(a), h(_clean(b)))
                for a, b in rows) + "".join(
                '<tr class="gone"><td>%s<b>%s</b></td><td>%s</td></tr>' % (_dot("del"), h(k[1]), h(v))
                for k, v in self.gone("rule", {(p["id"], a) for a, _ in rows}, lambda k: k[0] == p["id"]))
            blocks.append((len(rows) + 3, '<section class="pol" id="%s"><h2>%s<span>%s</span></h2>%s</section>' % (
                h(p["id"]), h(p["name"] or p["id"]), "적용 화면 " + ", ".join(self.scr_link(x) for x in used) if used else "", table)))
        pages, cur, weight = [], [], 0
        for w, block in blocks:
            if cur and weight + w > POL_PAGE_WEIGHT:
                pages.append(cur)
                cur, weight = [], 0
            cur.append(block)
            weight += w
        if cur:
            pages.append(cur)
        for i, page in enumerate(pages, 1):
            self.slide("정책", "정책 정의" + (" (%d/%d)" % (i, len(pages)) if len(pages) > 1 else ""), "".join(page),
                       right="정책 %d개" % len(blocks))

    def states(self):
        blocks = ""
        for p in self.by("POL"):
            groups = rp.state_transitions(rp._sec(p, "상태 전이"))
            if not groups:
                continue
            sources = {g for g, _ in groups}
            body = "".join(
                '<div class="tr-g"><div class="tr-from"><span class="pill">%s</span></div><ul>%s</ul></div>' % (
                    h(state), "".join('<li class="tr-move"><span class="ev">%s%s</span><i></i><span class="pill%s">%s</span></li>' % (
                        _dot(self.st("trans", (p["id"], state, ev, to), True)), h(ev), "" if to in sources else " end", h(to))
                        for ev, to in moves))
                for state, moves in groups)
            lost = self.gone("trans", {(p["id"], st, ev, to) for st, moves in groups for ev, to in moves}, lambda k: k[0] == p["id"])
            if lost:
                body += '<p class="chgline">%s없어진 줄: %s</p>' % (
                    _dot("del"), ", ".join("<s>%s → %s → %s</s>" % (h(k[1]), h(k[2]), h(k[3])) for k, _ in lost))
            blocks += '<div class="tr-pol"><h2>%s</h2>%s</div>' % (h(p["name"] or p["id"]), body)
        if blocks:
            self.slide("상태", "상태 정의",
                       '<div class="tr-all">%s</div><p class="note">왼쪽이 지금 상태, 가운데가 일어난 일, 오른쪽이 바뀐 상태다. '
                       '테두리가 굵은 상태는 거기서 끝난다.</p>' % blocks)

    # ── 화면 설계 (스펙 0222) ──
    @staticmethod
    def _lines(items, keys=None):
        """설명 항목 → 줄. 항목마다 한 줄이고 한 항목 안에서도 문장마다 줄을 바꾼다."""
        out = []
        for k, v in items:
            if keys is not None and k not in keys:
                continue
            sents = [x.strip() for x in SENTENCE_RX.split(_clean(v)) if x.strip()]
            out.append('<li><i>%s</i><span>%s</span></li>' % (h(k), "<br>".join(h(x if x.endswith(".") else x + ".") for x in sents)))
        return out

    def _moved(self, items):
        """설명 항목 — 이동 항목에 도착 화면의 ID 를 붙인다. Figma 에서 그 ID 에 그 화면으로 가는 링크를 건다.
        이동 ID(MV-17)는 문서를 맞춰 보는 번호라 읽는 사람에게 뜻이 없다. 이동 항목에서는 빼고, 다른 항목에서는 도착 화면의 ID 로
        바꾼다. 화면에서 보는 한 권도 같다 (요청자 2026-12-20, 스펙 0231)."""
        out = []
        for k, v in items:
            if k == "이동":
                to = [x for mv in MV_RX.findall(v) for x in self.moves.get(mv, []) if x not in v]
                ids = ", ".join(dict.fromkeys(to))
                bare = re.sub(r"\s{2,}", " ", MV_RX.sub("", v)).strip(" ,").rstrip(". ")
                v = ("%s → %s" % (bare, ids) if bare and ids else bare or ids) or v
            else:
                v = MV_RX.sub(lambda m: ", ".join(self.moves.get(m.group(0), [])) or m.group(0), v)
            out.append((k, v))
        return out

    def _tags(self, node, items, ctx):
        """요소의 꼬리표 — 입력은 입력 항목 표의 방식·필수와 설명의 길이, 단추·링크·확인란은 종류다."""
        if not node:
            return ""
        kind = node["kind"]
        if kind in pl.FIELDS:
            label = node["text"].partition("=")[0].strip().rstrip("*").strip()
            row = (ctx.get("inputs") or {}).get(label) or {}
            tags = ['<em>%s</em>' % h(row["입력 방식"])] if row.get("입력 방식") else []
            if row.get("필수"):
                tags.append('<em%s>%s</em>' % (' class="req"' if row["필수"] == "필수" else "", h(row["필수"])))
            length = dict(items).get("길이")
            if length and not TBD_RX.search(length):
                tags.append('<em>%s</em>' % h(_clean(length)))
            elif kind in TEXT_FIELDS or "글자" in row.get("입력 방식", ""):
                tags.append('<em class="tbd">글자 수 정하지 않음</em>')
            return "".join(tags)
        return '<em>%s</em>' % ELEMENT_WORDS[kind] if kind in ELEMENT_WORDS else ""

    def _desc(self, lay, dev, ctx, sid=""):
        """디스크립션의 줄과 색마다의 개수 — 영역 번호는 한 줄, 요소 번호(1-1)는 그 영역 아래에 들여 쓴 줄이다. 근거는 싣지 않는다.
        앞 판과 달라진 번호는 줄의 번호와 화면 안의 번호에 같은 색을 붙인다 (스펙 0225)."""
        paths, count = self._note_paths(lay), {}
        nodes = {}
        for v in lay["variants"]:
            if v["device"] == dev:
                for n, node in pl.node_notes(v):
                    nodes.setdefault(str(n), node)
        rows = []
        for n in sorted(lay["notes"], key=pl.note_key):
            x = lay["notes"][n]
            node = nodes.get(n)
            name = x["name"] or (node["text"].partition("=")[0].strip().rstrip("*").strip() if node else "")
            sub = "-" in n
            tags = self._tags(node, x["items"], ctx)
            items = self._moved(x["items"])
            shown = [] if sub else self._lines(items, AREA_KEYS)
            folded = self._lines([(k, v) for k, v in items if sub or k not in AREA_KEYS])
            body = ('<span class="tags">%s</span>' % tags if tags else "") + (h(_clean(x["text"])) if x.get("text") else "")
            if shown:
                body += '<ul class="dl">%s</ul>' % "".join(shown)
            if folded and self.export:
                body += '<ul class="dl">%s</ul>' % "".join(folded)
            elif folded:
                body += '<details><summary>세부 %d개</summary><ul class="dl">%s</ul></details>' % (len(folded), "".join(folded))
            st = self.st("note", (sid, paths[n]), (x.get("text", ""), list(x["items"])))
            if st:
                count[st] = count.get(st, 0) + 1
            if st in ST_COLORS:
                self.styles.append('#%s [data-lo-%s="%s"]::%s,#%s-states [data-lo-%s="%s"]::%s{background:%s}' % (
                    sid, "sub" if sub else "note", n, "after" if sub else "before",
                    sid, "sub" if sub else "note", n, "after" if sub else "before", ST_COLORS[st]))
                if self.export and not sub:
                    self.styles.append('[data-scr="%s"] [data-lo-note="%s"]>.xn{background:%s}' % (sid, n, ST_COLORS[st]))
            mark = " c-%s" % st if st in ST_COLORS else ""
            rows.append(('<tr%s data-n="%s"%s tabindex="0" role="button"><td>%s</td><td>%s<b>%s</b></td><td>%s</td></tr>' % (
                ' class="sub"' if sub else "", h(n.split("-")[0]), ' data-s="%s"' % h(n) if sub else "",
                "" if sub else '<span class="no%s">%s</span>' % (mark, h(n)),
                '<span class="sno%s">%s</span>' % (mark, h(n)) if sub else "", h(name), body), sub))
        for k, v in self.gone("note", {(sid, p) for p in paths.values()}, lambda k: k[0] == sid):
            count["del"] = count.get("del", 0) + 1
            rows.append(('<tr class="gone"><td><span class="no c-del">−</span></td><td><b>%s</b></td><td>%s</td></tr>' % (
                h(k[1].split("/")[-1]), h(" ".join([_clean(v[0])] + [_clean(val) for _, val in self._moved(v[1])]).strip())), False))
        return rows, count

    def _frame(self, variant, ctx, dev, only=None):
        """배치 하나의 그림 — 모바일은 기기 틀, PC 는 넓은 틀이다. 틀의 제목은 장의 글이 대신한다. 옮길 장에서는 영역 번호를
        요소로 넣는다. only 를 주면 그 번호만 남기고 나머지 번호는 뺀다."""
        fig = re.sub(r"<figcaption>.*?</figcaption>", "", pl.render_variant(variant, ctx), count=1)
        if only is not None:
            fig = re.sub(r' data-lo-(?:note|sub)="([^"]*)"', lambda m: m.group(0) if m.group(1) in only else "", fig)
        if self.export:
            # 번호(.xn)와 그 번호가 가리키는 영역의 점선 테두리(.xo). 변환이 outline 을 옮기지 않아 테두리를 요소로 둔다
            fig = NOTE_TAG_RX.sub(lambda m: m.group(0) + '<i class="xo"></i><i class="xn">%s</i>' % m.group(1), fig)
        cls = ("phone" if dev == "모바일" else "pcframe") + (" part" if variant.get("part") else "")
        return '<div class="%s">%s</div>' % (cls, fig)

    @staticmethod
    def _desc_pages(rows):
        """설명의 줄을 한 장 높이마다 나눈다. 요소 번호의 줄을 거느린 영역 번호의 줄이 장의 마지막에 혼자 남지 않는다."""
        pages, used = [[]], 0
        for i, (row, sub) in enumerate(rows):
            plain = re.sub(r"<[^>]+>", "", row)
            weight = 22 + 25 * max(1, row.count("<li>") + row.count("<br>")) + 25 * (len(plain) // 90)
            if used + weight > DESC_PAGE and pages[-1]:
                tail = pages[-1][-1]
                moved = [pages[-1].pop()] if sub and not tail[1] and len(pages[-1]) > 1 else []
                pages.append(moved)
                used = moved[0][2] if moved else 0
            pages[-1].append((row, sub, weight))
            used += weight
        return [[r for r, _, _ in p] for p in pages]

    def _meta(self, sid, label="", note="", of=""):
        """화면 설계 장의 머리표 — 화면 ID, 이름, IA 위치, 관련 요구사항, 설명. label 은 ID 뒤에 붙는 상태 이름이고 of 는 몇 번째 장인지다."""
        scr = self.scrs[sid]
        where = [re.sub(r"\s*\(.*\)", "", row.get("메뉴", "")) for row in self.menu if sid in SCR_RX.findall(row.get("화면", ""))]
        reqs = sorted({q for f in scr.get("scr_features", []) for q in self.fns.get(f, {}).get("reqs", [])})
        purpose = note or " ".join(_clean(rp._plain(l)) for l in rp._sec(scr, "화면 목적") if l.strip())
        return ('<table class="meta"><tr><th>화면 ID</th><td><b>%s</b></td><th>화면 이름</th><td><b>%s</b></td><th>IA 위치</th><td>%s</td></tr>'
                '<tr><th>관련 요구사항</th><td colspan="5">%s</td></tr><tr><th>설명</th><td colspan="5">%s</td></tr></table>' % (
                    h(sid + (" · " + label if label else "") + of), h(scr["name"] or sid), h(", ".join(dict.fromkeys(where))) or "-",
                    ", ".join('<a href="#%s">%s</a>' % (h(q), h(q)) for q in reqs) or "-", h(purpose)))

    def screens(self):
        if self.export:
            return self._screens_export()
        self._common()      # 화면에서 보는 한 권에도 공통 정의를 싣는다 (스펙 0231)
        for sid, (dev, base, others, lay) in self.design.items():
            scr = self.scrs[sid]
            ctx = rp._layout_ctx(scr)
            sizes = ""
            if dev == "모바일":
                sizes = '<div class="sizes" role="group" aria-label="화면 크기"><span>화면 크기</span>%s</div>' % "".join(
                    '<button type="button" data-w="%d" data-h="%d"%s>%d × %d</button>' % (
                        w, ht, ' aria-pressed="true"' if (w, ht) == BASE_SIZE else ' aria-pressed="false"', w, ht) for w, ht in SIZES)
            rows, count = self._desc(lay, dev, ctx, sid)
            chips = "".join('<em class="c-%s">%s %d</em>' % (k, ST_WORDS[k], count[k]) for k in ("same", "add", "mod", "del") if count.get(k))
            self.slide("화면 설계", "", self._meta(sid) + '<div class="sb" data-scr="%s"><div><h2>화면</h2><div class="stage">%s%s</div></div>'
                       '<div><h2>디스크립션%s%s</h2>%s</div></div>' % (
                           h(sid), sizes, self._frame(base, ctx, dev), '<span class="cnt">%s</span>' % chips if chips else "", self._rules_note(),
                           '<table class="t desc"><thead><tr><th>No</th><th>항목</th><th>설명</th></tr></thead><tbody>%s</tbody></table>'
                           % "".join(r for r, _ in rows) if rows else '<p class="note">번호를 붙인 설명이 없다.</p>'),
                       cls="scr", anchor=sid)
            states = {r.get("상태", ""): r for r in rp._wf_table(scr, "화면 상태")}
            cards, drawn = "", {base["state"]}
            for v in others:
                drawn.add(v["state"])
                r = states.get(v["state"], {})
                cards += ('<article class="stcard" data-base="%s"><header>%s<b>%s</b>%s</header>%s%s%s</article>' % (
                    h(sid), _dot(self.st("variant", (sid, v["state"]), v["nodes"])), h(v["state"]),
                    '<em>%s</em>' % h(r["종류"]) if r.get("종류") else "",
                    '<p class="when">%s</p>' % h(_clean(r["언제"])) if r.get("언제") else "", self._frame(v, ctx, dev),
                    '<p class="can"><i>할 수 있는 일</i>%s</p>' % h(_clean(r["할 수 있는 동작"]))
                    if r.get("할 수 있는 동작") and r["할 수 있는 동작"] != "없음" else ""))
            quiet = self._quiet(states, drawn)
            if not cards and not quiet:
                continue
            self.slide("화면 설계", "%s · 상태별 화면" % (scr["name"] or sid),
                       ('<p class="note top">기본 화면에서 바뀌는 부분을 그렸다. 점선 틀은 화면의 일부라는 뜻이다. 번호를 누르면 그 항목의 설명이 '
                        '카드 안에 펼쳐진다.</p><div class="states">%s</div>' % cards if cards else "") + quiet,
                       right="기본 화면 " + self.scr_link(sid), cls="scr-states", anchor=sid + "-states")

    @staticmethod
    def _quiet(states, drawn):
        """그림 없이 문구나 조작만 바뀌는 상태의 표. 없으면 빈 글이다."""
        quiet = [r for name, r in states.items() if name not in drawn and r.get("화면 변화") in QUIET_CHANGES]
        if not quiet:
            return ""
        return ('<h2 class="sth">그림 없이 문구나 조작만 바뀌는 상태</h2><table class="t quiet"><thead><tr><th>상태</th><th>언제</th>'
                '<th>보이는 것</th></tr></thead><tbody>%s</tbody></table>' % "".join(
                    "<tr><td><b>%s</b></td><td>%s</td><td>%s</td></tr>" % (
                        h(r.get("상태", "")), h(_clean(r.get("언제", ""))), h(_clean(r.get("보이는 것", "")))) for r in quiet))

    def input_rules(self):
        """화면 구조 문서의 `## 공통 입력 규칙` 의 항목들 (스펙 0229). 없으면 빈 목록이다."""
        return [_clean(rp._plain(re.sub(r"^\s*[-*]\s+", "", l))) for m in self.by("MAP") for l in rp._sec(m, INPUT_RULES)
                if re.match(r"\s*[-*]\s+", l)]

    def _rules_note(self):
        """공통 입력 규칙이 있는 기획서에서 설명 표의 머리에 붙이는 글 — 설명에 없는 것이 빠진 것이 아니라 공통 규칙을 따르는 것임을 알린다."""
        return '<small class="desc-note">%s을 따른다. 다른 것만 적었다</small>' % INPUT_RULES if self.input_rules() else ""

    def _common(self):
        """옮길 장의 공통 정의 — 모든 화면에 걸친 공통 요소(화면 구조 문서)와 여러 화면에 같은 이름으로 있는 상태다. 화면마다
        되풀이되는 것을 한곳에서 읽게 한다 (참고 기획서의 공통 상태 장, ADR h0184)."""
        notes = [_clean(rp._plain(re.sub(r"^\s*[-*]\s+", "", l))) for m in self.by("MAP") for l in rp._sec(m, "공통 요소")
                 if re.match(r"\s*[-*]\s+", l)]
        if notes:
            self.slide(COMMON_GROUP, "공통 요소", '<p class="note top">모든 화면에 걸쳐 같은 것이다. 화면마다 되풀이해 적지 않는다.</p>'
                       '<ul class="commons">%s</ul>' % "".join("<li>%s</li>" % self._scr_text(x) for x in notes), frame="공통 요소")
        rules = self.input_rules()
        if rules:
            self.slide(COMMON_GROUP, INPUT_RULES, '<p class="note top">입력과 버튼에 두루 걸리는 규칙이다. 화면의 설명에는 이 규칙과 다른 것만 '
                       '적는다.</p><ul class="commons">%s</ul>' % "".join(
                           "<li>%s</li>" % re.sub(r"^([^:：]{1,8})[:：]\s*", r"<b>\1</b> · ", self._scr_text(x), count=1) for x in rules),
                       frame=INPUT_RULES)
        found = {}
        for sid, (dev, base, others, lay) in self.design.items():
            scr = self.scrs[sid]
            drawn = {v["state"]: v for v in others}
            for r in rp._wf_table(scr, "화면 상태"):
                name = r.get("상태", "")
                if name and name != base["state"] and r.get("종류") != ENTRY_KIND:      # 화면에 들어온 상태는 화면마다 뜻이 달라 공통이 아니다
                    found.setdefault(name, []).append((sid, r, drawn.get(name), dev, scr))
        cards = ""
        for name, uses in found.items():
            if len(uses) < COMMON_MIN:
                continue
            sid, r, v, dev, scr = next((u for u in uses if u[2]), uses[0])
            facts = [("언제", _clean(r.get("언제", ""))), ("보이는 것", _clean(r.get("보이는 것", ""))),
                     ("할 수 있는 일", _clean(r.get("할 수 있는 동작", "")))]
            cards += '<article class="stcard"><header><b>%s</b>%s</header>%s<ul class="dl cm">%s<li><i>쓰는 화면</i><span>%s</span></li></ul></article>' % (
                h(name), '<em>%s</em>' % h(r["종류"]) if r.get("종류") else "",
                self._frame(v, rp._layout_ctx(scr), dev, set()) if v else "",
                "".join("<li><i>%s</i><span>%s</span></li>" % (h(k), h(x)) for k, x in facts if x and x != "없음"),
                ", ".join(self.scr_link(u[0]) for u in uses))
        if cards:
            self.slide(COMMON_GROUP, "공통 상태", '<p class="note top">여러 화면에 같은 이름으로 있는 상태다. 그림과 글은 대표 화면의 것이고, '
                       '화면마다 다른 점은 그 화면의 상태 장에 있다.</p><div class="states">%s</div>' % cards, frame="공통 상태")

    def _scr_text(self, text):
        """글 안의 화면 ID 를 그 화면의 장으로 가는 링크로 바꾼다."""
        return SCR_RX.sub(lambda m: self.scr_link(m.group(0)), h(text))

    def _screens_export(self):
        """옮길 장의 화면 설계 — 메뉴마다 간지를 두고, 화면마다 기본 화면 한 장과 상태마다 한 장을 둔다. 상태의 장에는 그 상태의
        그림에 있는 번호의 설명만 싣는다. 장을 높이에 맞춰 나누는 일은 브라우저가 한다(PAGINATE_JS). 브라우저가 없으면 설명의
        줄을 글의 양으로 어림해 나눈다 (스펙 0227 · ADR h0184)."""
        groups = {}
        for row in self.menu:
            menu = re.sub(r"\s*\(.*\)", "", row.get("메뉴", "")).strip() or "메뉴 없음"
            for sid in SCR_RX.findall(row.get("화면", "")):
                if sid in self.design and not any(sid in v["sids"] for v in groups.values()):
                    groups.setdefault(menu, {"sids": [], "rows": []})["sids"].append(sid)
            if menu in groups:
                groups[menu]["rows"].append(row)
        rest = [sid for sid in self.design if not any(sid in v["sids"] for v in groups.values())]
        if rest:
            groups.setdefault("그 밖의 화면", {"sids": [], "rows": []})["sids"] += rest
        legend = ""
        if self.old is not None:
            legend = '<p class="lg">%s</p>' % "".join('<em class="c-%s">%s</em>' % (k, ST_WORDS[k]) for k in ("same", "add", "mod", "del"))

        def page(sid, label, frame, rows, note, cls, anchor, name, line):
            pages = self._desc_pages(rows) if self.split else [[r for r, _ in rows]]
            for no, part in enumerate(pages, 1):
                of = " (%d/%d)" % (no, len(pages)) if len(pages) > 1 else ""
                self.slide("화면 설계", "", legend + self._meta(sid, label, note, of)
                           + '<div class="sb" data-scr="%s"><div><h2>화면</h2><div class="stage"><p class="vcap">%s</p>%s</div></div>'
                           '<div><h2>디스크립션%s</h2>%s</div></div>' % (
                               h(sid), h(cap), frame, self._rules_note(),
                               '<table class="t desc"><thead><tr><th>No</th><th>항목</th><th>설명</th></tr></thead><tbody>%s</tbody></table>'
                               % "".join(part) if part else '<p class="note">번호를 붙인 설명이 없다.</p>'),
                           cls=cls, anchor=anchor if no == 1 else "%s-p%d" % (anchor, no), frame=name + of, row=line)

        self._common()
        for gi, (menu, g) in enumerate(groups.items(), 1):
            line = "scr-%d" % gi
            reqs = sorted({q for sid in g["sids"] for f in self.scrs[sid].get("scr_features", []) for q in self.fns.get(f, {}).get("reqs", [])})
            facts = [("화면", "<br>".join("%s %s" % (self.scr_link(x), h(self.scrs[x]["name"] or "")) for x in g["sids"])),
                     ("쓰는 사람", "<br>".join(dict.fromkeys(h(r.get("역할", "")) for r in g["rows"] if r.get("역할")))),
                     ("주요 작업", "<br>".join(dict.fromkeys(h(_clean(r.get("주요 작업", ""))) for r in g["rows"] if r.get("주요 작업")))),
                     ("관련 요구사항", ", ".join('<a href="#%s">%s</a>' % (h(q), h(q)) for q in reqs))]
            self.slide("화면 설계", "", '<div class="dv"><p class="k">화면 설계</p><h1>%s</h1><div class="bar"></div><dl>%s</dl></div>' % (
                h(menu), "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (h(k), v) for k, v in facts if v)),
                cls="divider is-cover", frame="간지 · %s" % menu, row=line)
            for sid in g["sids"]:
                dev, base, others, lay = self.design[sid]
                scr = self.scrs[sid]
                ctx = rp._layout_ctx(scr)
                cap = "모바일 %d 기준" % BASE_SIZE[0] if dev == "모바일" else "PC 기준"
                rows, _ = self._desc(lay, dev, ctx, sid)
                page(sid, "", self._frame(base, ctx, dev), rows, "", "scr", sid, sid, line)
                states = {r.get("상태", ""): r for r in rp._wf_table(scr, "화면 상태")}
                drawn = {base["state"]}
                known = {str(n) for n, _ in pl.node_notes(base)}
                for no, v in enumerate(others, 1):
                    drawn.add(v["state"])
                    r = states.get(v["state"], {})
                    # 상태의 장에는 기본 화면에 없던 번호만 번호와 설명을 싣는다 — 같은 설명을 상태마다 되풀이하지 않는다
                    seen = {str(n) for n, _ in pl.node_notes(v)} - known
                    own = [(row, is_sub) for row, is_sub in rows
                           if (re.search(r'data-s="([^"]+)"', row) or re.search(r'data-n="([^"]+)"', row) or [0, ""])[1] in seen]
                    info = [(k, r[c]) for k, c in (("종류", "종류"), ("언제", "언제"), ("할 수 있는 일", "할 수 있는 동작"))
                            if r.get(c) and r[c] != "없음"]
                    head = [('<tr class="st0"><td></td><td><b>이 상태</b></td><td><ul class="dl">%s</ul></td></tr>' % "".join(
                        "<li><i>%s</i><span>%s</span></li>" % (h(k), h(_clean(x))) for k, x in info), False)] if info else []
                    page(sid, v["state"], self._frame(v, ctx, dev, seen), head + own, _clean(r.get("언제", "")), "scr st",
                         "%s-st%d" % (sid, no), "%s · %s" % (sid, v["state"]), line)
                quiet = self._quiet(states, drawn)
                if quiet:
                    self.slide("화면 설계", "%s · 그 밖의 상태" % (scr["name"] or sid), quiet, right="기본 화면 " + self.scr_link(sid),
                               cls="scr-quiet", anchor=sid + "-quiet", frame="%s · 그 밖의 상태" % sid, row=line)

    def glossary(self):
        """용어 장 — 용어 정의서의 용어와 뜻이다. 상태 이름은 상태 장에 있어 여기 다시 싣지 않는다 (스펙 0224)."""
        terms = self.view.get("terms") or []
        if not terms:
            return
        state = dict(self.sections).get("상태")
        self.slide("용어", "부록 · 용어 정의",
                   '<table class="t gloss"><thead><tr><th>용어</th><th>뜻</th></tr></thead><tbody>%s</tbody></table>%s' % (
                       "".join('<tr id="term-%d"><td><b>%s</b></td><td>%s</td></tr>' % (i, h(x["term"]), h(_clean(x["meaning"])))
                               for i, x in enumerate(terms, 1)),
                       '<p class="note">상태 이름은 <a href="#%s">상태 정의</a> 장에 있다.</p>' % state if state else ""),
                   right="용어 %d개" % len(terms))

    def build(self):
        """장의 차례 — 바로 가기도 이 차례다 (ADR h0183 결정 1): 표지, 개정 이력, 개요, 요구사항, IA, 사용자 흐름, 화면 목록, 정책, 상태,
        화면 설계, 용어."""
        self.cover()
        self.history()
        self.overview()
        self.requirements()
        self.ia()
        self.flows()
        self.screen_list()
        self.policies()
        self.states()
        self.screens()
        self.glossary()
        return self


def _edition_nav(b):
    """바로 가기 오른쪽 — 색 안내(견줄 앞 판이 있을 때)와 판을 고르는 상자(판이 있을 때)."""
    out = ""
    if b.old is not None:
        out += '<p class="lg" aria-label="앞 판과 견준 표시">%s</p>' % "".join(
            '<em class="c-%s">%s</em>' % (k, ST_WORDS[k]) for k in ("same", "add", "mod", "del"))
    versions = b.edition.get("versions") or []
    if versions:
        opts = "".join('<option value="%s"%s%s>%s</option>' % (
            h(v.get("href", "")), " selected" if v.get("current") else "", "" if v.get("href") or v.get("current") else " disabled",
            h(v["label"])) for v in versions)
        if b.edition.get("index"):
            opts += '<option value="%s">전체 판 목록</option>' % h(b.edition["index"])
        out += '<label class="ver">판 <select onchange="if(this.value)location.href=this.value">%s</select></label>' % opts
    if b.edition.get("docs"):       # 작성자가 보는 문서 목록 — 작업 트리의 한 권에만 있다 (스펙 0226)
        out += '<a class="docs" href="%s">문서 목록</a>' % h(b.edition["docs"])
    return out


def archive_index(name, history, css):
    """보관 폴더의 판 목록 — 판마다 한 줄이고 그 판의 한 권으로 간다. 실행할 때마다 다시 만든다 (스펙 0225)."""
    rows = "".join('<tr><td><a href="%s.html"><b>%s</b></a></td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
        h(r["label"]), h(r["label"]), h(r.get("date", "")),
        h(" · ".join(x for x in (", ".join(r.get("ids", [])), r.get("note", "")) if x) or "-"), h(", ".join(r.get("who", [])) or "-"))
        for r in history)
    return ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>%s 기획서 — 판 목록</title><style>%s .list{max-width:1100px;margin:40px auto;padding:32px;background:#fff}</style></head>'
            '<body><div class="list"><h2>%s 기획서 — 판 목록</h2><table class="t hist"><thead><tr><th>판</th><th>날짜</th><th>승인한 문서나 사유</th>'
            '<th>승인자</th></tr></thead><tbody>%s</tbody></table></div></body></html>\n' % (h(name), css, h(name), rows))


def book_page(view, css, js, base_css="", prev=None, edition=None):
    """한 권의 HTML. css·js 는 파일 안에 담을 스타일과 스크립트의 글이다. base_css 는 화면 배치를 그리는 공통 스타일이고
    한 권의 스타일보다 먼저 담는다 — 같은 속성은 한 권의 스타일이 이긴다. prev 는 견줄 앞 판의 화면용 dict 이고, edition 은
    판의 이름·개정 이력·판 목록이다 (스펙 0225)."""
    b = Book(view, prev, edition).build()
    nav = "".join('<a href="#%s" data-g="%s">%s</a>' % (a, h(g), h(g)) for g, a in b.sections)
    return ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>%s 기획서</title><style>%s</style></head><body>'
            '<nav class="quick" aria-label="장 바로 가기"><b>%s</b><div>%s</div>%s<span>%d장</span></nav>'
            '<div class="deck">%s</div><script>%s</script></body></html>\n' % (
                h(b.name), base_css + css + "".join(b.styles), h(b.name), nav, _edition_nav(b), len(b.slides),
                _tbd("".join('<div class="wrap">%s</div>' % x for x in b.slides)), js))


# ── Figma 로 옮길 묶음 (스펙 0227 · ADR h0184) ──
def _svg_size(m):
    """흐름도는 화면에서 스크립트가 크기를 정한다. 옮길 장에서는 그림의 제 크기를 속성으로 적는다."""
    box = re.search(r'viewBox="[\d.]+ [\d.]+ ([\d.]+) ([\d.]+)"', m.group(0))
    return m.group(0).replace("<svg ", '<svg width="%s" height="%s" ' % box.groups(), 1) if box and " width=" not in m.group(0) else m.group(0)


def _page_name(edition, date):
    """Figma 페이지의 이름 — 판의 이름이다. 승인한 판이 아니면 날짜를 붙여 같은 날의 내보내기만 덮는다."""
    label = edition.get("label", "")
    return label if re.fullmatch(r"v\d+", label) else ("%s %s" % (label, date)).strip()


def _rows(frames):
    """캔버스의 줄 — 묶음마다 한 줄이고, 화면 설계는 메뉴마다 한 줄이다(간지가 줄의 처음이다). 값은 프레임의 차례 번호다."""
    rows, at = [], {}
    for i, (group, name, line) in enumerate(frames):
        key = (group, line)
        if group in ("표지", "개정 이력", "개요", "요구사항", "IA"):
            key = ("앞", False)
        elif group in ("화면 목록", "정책", "상태", COMMON_GROUP):
            key = ("규칙", False)
        if key not in at:
            at[key] = len(rows)
            rows.append([])
        rows[at[key]].append(i)
    return rows


# 브라우저 안에서 장을 프레임 높이에 맞춘다. 화면 설계 장은 설명의 줄을, 그 밖의 장은 표의 줄이나 묶음을 넘치기 전까지 싣고
# 다음 장으로 넘긴다. 한 장보다 긴 화면은 줄이지 않고 영역의 경계에서 잘라 이어지는 창으로 싣는다 — 변환이 zoom 을 글자 크기에
# 옮기지 못해 줄이면 그림이 깨진다(2026-12-19 실측). 끝나면 장의 높이를 같게 못 박고 장 번호를
# 다시 매긴다. 사용자 흐름 장은 높이를 못 박지 않는다: 흐름도는 잘라 읽기 어려워 통째로 싣고 Figma 의 다른 페이지에 둔다
PAGINATE_JS = r"""(function () {
  var H = __H__, LIMIT = H - __SAFE__, root = document.documentElement;
  root.classList.add('measuring');
  function all(el, q) { return [].slice.call(el.querySelectorAll(q)); }
  function tall(s) { return s.offsetHeight > LIMIT; }
  function over(s) { return Math.max(0, s.offsetHeight - LIMIT); }
  function empty(el) { while (el.firstChild) el.removeChild(el.firstChild); }
  function after(s) { var c = s.cloneNode(true); s.parentNode.insertBefore(c, s.nextSibling); return c; }
  function title(x) { return x.querySelector('.in > header h1'); }
  function clip(s, el) {
    if (!el || !tall(s)) return false;
    el.style.boxSizing = 'border-box';
    el.style.height = Math.max(120, el.offsetHeight - over(s) - 2) + 'px';   // 높이가 소수라 1px 가 남는다
    el.style.overflow = 'hidden';
    return true;
  }
  function label(pages, pick) {
    if (pages.length < 2) return;
    pages.forEach(function (s, i) {
      var of = ' (' + (i + 1) + '/' + pages.length + ')', t = pick(s);
      if (t && t.firstChild) t.firstChild.nodeValue = t.firstChild.nodeValue + of;
      s.setAttribute('data-frame', s.getAttribute('data-frame') + of);
      if (i && s.id) s.id = s.id + '-p' + (i + 1);
    });
  }
  // 상자 안의 것을 넘치기 전까지 싣고 다음 장으로 넘긴다
  function pack(s, sel, pick) {
    var box = s.querySelector(sel);
    if (!box || !tall(s) || box.children.length < 2) return;
    var items = [].slice.call(box.children), pages = [s], cur = s;
    empty(box);
    items.forEach(function (c) {
      box.appendChild(c);
      if (!tall(cur) || box.children.length < 2) return;
      box.removeChild(c);
      cur = after(cur); box = cur.querySelector(sel); empty(box); box.appendChild(c);
      pages.push(cur);
    });
    label(pages, pick);
  }
  // 화면 설계 장 — 화면이 한 장보다 길면 영역의 경계에서 잘라 이어지는 창으로 나누고, 창마다 그 창에 보이는 영역의 설명을 싣는다.
  // 설명이 넘치면 같은 창을 다시 싣고 설명을 잇는다. 요소 번호의 줄을 거느린 영역 번호의 줄은 장의 끝에 혼자 남기지 않는다
  all(document, '.slide.scr').forEach(function (s) {
    var tb = s.querySelector('.t.desc tbody'), rows = tb ? [].slice.call(tb.children) : [];
    var stage = s.querySelector('.stage'), frame = stage.querySelector('.phone, .pcframe'), BAND = 34;
    if (tb) empty(tb);
    var wins = [{ top: 0, ns: null }];
    // 모바일 화면 — 폰의 크기는 그대로 두고 안의 내용만 넘긴다. 상단과 아래 고정은 장마다 제자리에 있고, 그 사이의 영역을 통째로
    // 폰 한 화면에 들어가는 만큼씩 보이며, 폰 안의 절취선으로 위아래로 이어진다고 알린다 (요청자 2026-12-20)
    function units(x) { return all(x, '[data-u]').sort(function (p, q) { return p.getAttribute('data-u') - q.getAttribute('data-u'); }); }
    function show(x, a, b, up, down) {
      var us = units(x), scr = x.querySelector('.stage .lo-screen'), host = scr.querySelector('[data-u-host]') || scr;
      all(x, '.cut').forEach(function (e) { e.parentNode.removeChild(e); });
      us.forEach(function (u, k) { u.classList.toggle('cut-off', k < a || k >= b); });
      var body = [].slice.call(host.children).filter(function (e) { return e.hasAttribute('data-u-body'); });
      [['up', up, '↑ 위에서 이어짐', body[0]], ['down', down, '↓ 아래로 이어짐', body[body.length - 1].nextSibling]].forEach(function (c) {
        if (!c[1]) return;
        var el = document.createElement('div'); el.className = 'cut ' + c[0];
        el.innerHTML = '<svg viewBox="0 0 360 8" preserveAspectRatio="none"><polyline fill="none" stroke="#64748b" stroke-width="1.5" points="'
          + Array.apply(null, Array(31)).map(function (_, k) { return (k * 12) + ',' + (k % 2 ? 1 : 7); }).join(' ') + '"/></svg><span>' + c[2] + '</span>';
        host.insertBefore(el, c[3]);
      });
    }
    var fold = null, scr0 = tall(s) ? frame.querySelector('.lo-screen') : null;
    if (scr0) {
      function flow(e) { return [].slice.call(e.children).filter(function (c) { return getComputedStyle(c).position !== 'absolute'; }); }
      // 폰은 짧은 화면의 폰과 같은 높이다. PC 화면과 일부만 그린 화면은 정해진 높이가 없어 장에 들어가는 높이까지다 (스펙 0231)
      var fit = Math.max(240, scr0.offsetHeight - over(s) - 2), low = parseFloat(getComputedStyle(scr0).minHeight) || 0;
      var P = frame.matches('.phone:not(.part)') && low ? Math.min(low, fit) : fit;
      // 장의 머리가 길어 폰이 제 높이로도 넘치면 그 장의 폰만 들어가는 높이로 낮춘다. 틀째로 자르지 않는다
      if (P < low) scr0.style.minHeight = P + 'px';
      var host = scr0.children.length === 1 && scr0.firstElementChild.classList.contains('lo-area') ? scr0.firstElementChild : scr0, kids;
      for (;;) {
        kids = flow(host);
        while (kids.length && kids[0].getAttribute('data-area') === '상단') kids.shift();
        while (kids.length && kids[kids.length - 1].matches('.lo-a-sticky, .lo-menu')) kids.pop();
        // 옆으로 나란한 영역(옆 메뉴와 본문)은 넘기는 단위가 아니다. 가장 긴 것의 안을 넘기고 나머지는 장마다 그대로 둔다
        if (kids.length < 2 || kids[1].getBoundingClientRect().top >= kids[0].getBoundingClientRect().bottom - 1) break;
        host = kids.slice().sort(function (p, q) { return q.offsetHeight - p.offsetHeight; })[0];
      }
      function seenIn(q, k, seen) {
        var out = all(frame, q).filter(function (e) { return e.offsetParent !== null; }).map(function (e) { return e.getAttribute(k); })
          .filter(function (n) { return !seen[n]; });
        out.forEach(function (n) { seen[n] = 1; });
        return out;
      }
      if (kids.length) {
        var us = kids.slice();
        if (host !== scr0) host.setAttribute('data-u-host', '');
        kids.forEach(function (e) { e.setAttribute('data-u-body', ''); });
        us.forEach(function (e, k) { e.setAttribute('data-u', k); });
        fold = []; var a = 0, seenN = {}, seenS = {};
        while (a < us.length) {
          var b = us.length;
          show(s, a, b, a > 0, false);
          while (scr0.offsetHeight > P + 1) {
            if (b > a + 1) { b--; show(s, a, b, a > 0, true); continue; }
            // 영역 하나가 폰 한 화면보다 길면 그 안의 것을 단위로 삼는다
            var inner = flow(us[a]);
            if (inner.length < 2) break;
            us[a].removeAttribute('data-u'); us[a].classList.remove('cut-off');
            us.splice.apply(us, [a, 1].concat(inner));
            us.forEach(function (e, k) { e.setAttribute('data-u', k); });
            b = us.length; show(s, a, b, a > 0, false);
          }
          fold.push({ a: a, b: b, ns: seenIn('[data-lo-note]', 'data-lo-note', seenN), ss: seenIn('[data-lo-sub]', 'data-lo-sub', seenS) }); a = b;
        }
        if (fold.length > 1) wins = fold;
        else {
          all(s, '.cut').forEach(function (e) { e.parentNode.removeChild(e); });
          all(s, '[data-u]').forEach(function (e) { e.classList.remove('cut-off'); e.removeAttribute('data-u'); });
          fold = null;
        }
      }
    }
    if (!fold && clip(s, stage)) {
      var room = stage.clientHeight - frame.offsetTop - (BAND + 8) * 2 - 18, total = frame.offsetHeight, base = frame.getBoundingClientRect().top;
      var areas = all(frame, '[data-lo-note]').filter(function (e) { return !e.parentNode.closest('[data-lo-note]'); }).map(function (e) {
        var r = e.getBoundingClientRect(); return { n: e.getAttribute('data-lo-note'), top: r.top - base, bottom: r.bottom - base };
      }).sort(function (x, y) { return x.top - y.top; });
      wins = [{ top: 0, ns: [] }];
      areas.forEach(function (ar) {
        var w = wins[wins.length - 1];
        if (ar.bottom > w.top + room && ar.top > w.top + 40) { w = { top: Math.max(0, ar.top - 16), ns: [] }; wins.push(w); }
        w.ns.push(ar.n);
      });
      // 창의 높이는 다음 창이 시작하는 자리까지다. 잘린 영역이 띠 아래로 비치지 않게 창 밖은 보이지 않는다
      wins.forEach(function (w, i) { w.h = Math.min(room, (i < wins.length - 1 ? wins[i + 1].top : total) - w.top); });
    }
    function place(x, i) {
      if (fold) { show(x, wins[i].a, wins[i].b, i > 0, i < wins.length - 1); return; }
      if (wins.length < 2) return;
      var st = x.querySelector('.stage'), f = st.querySelector('.phone, .pcframe');
      // 띠는 화면을 덮지 않고 창의 위아래에 제 자리를 차지한다 (요청자 2026-12-20)
      var win = f.parentNode.classList.contains('win') ? f.parentNode : null;
      if (!win) { win = document.createElement('div'); win.className = 'win'; f.parentNode.insertBefore(win, f); win.appendChild(f); }
      win.style.height = Math.round(wins[i].h) + 'px';
      f.style.marginTop = Math.round(-wins[i].top) + 'px';
      [['up', i > 0, '이전 장에서 계속 ↑'], ['down', i < wins.length - 1, '다음 장에 계속 ↓']].forEach(function (b) {
        if (!b[1]) return;
        var el = document.createElement('div'); el.className = 'band ' + b[0]; el.textContent = b[2]; st.insertBefore(el, b[0] === 'up' ? win : win.nextSibling);
      });
    }
    var pages = [], cur = s, blank = null;
    function real(t) { return t.querySelectorAll('tr:not(.ctx)').length; }
    function nameOf(n) {
      var r = rows.filter(function (x) { return x.getAttribute('data-n') === n && !x.getAttribute('data-s'); })[0], b = r && r.querySelector('b');
      return b ? b.textContent : '';
    }
    // 장이 요소의 줄로 시작하면 어느 영역의 요소인지 한 줄로 알린다
    function put(t, r) {
      if (!t.children.length && r.getAttribute('data-s')) {
        var c = document.createElement('tr'), td = document.createElement('td'), no = document.createElement('span'), b = document.createElement('b');
        c.className = 'ctx'; td.colSpan = 3; no.className = 'no'; no.textContent = r.getAttribute('data-n'); b.textContent = nameOf(r.getAttribute('data-n'));
        td.appendChild(no); td.appendChild(b); td.appendChild(document.createTextNode(' 영역에서 이어짐'));
        c.appendChild(td); t.appendChild(c);
      }
      t.appendChild(r);
    }
    // 넘치는 줄을 항목에서 나눈다. 뒤의 항목을 넘치지 않을 때까지 떼어 이어지는 줄로 돌려준다. 나눌 수 없으면 null 이다
    function split(x, r) {
      var lis = all(r, '.dl > li'), taken = [];
      if (lis.length < 4) return null;
      while (tall(x) && lis.length - taken.length > 2) { var li = lis[lis.length - 1 - taken.length]; taken.push([li, li.parentNode]); li.parentNode.removeChild(li); }
      if (tall(x) || !taken.length) { taken.reverse().forEach(function (t) { t[1].appendChild(t[0]); }); return null; }
      var rest = r.cloneNode(true), src = all(r, '.dl'), dst = all(rest, '.dl');
      all(rest, '.dl > li, .tags').forEach(function (e) { e.parentNode.removeChild(e); });
      taken.reverse().forEach(function (t) { dst[src.indexOf(t[1])].appendChild(t[0]); });
      dst.concat(src).forEach(function (d) { if (!d.children.length) d.parentNode.removeChild(d); });
      rest.classList.add('cont');
      var k = document.createElement('span'); k.className = 'cont-k'; k.textContent = ' (이어짐)'; rest.children[1].appendChild(k);
      return rest;
    }
    wins.forEach(function (w, i) {
      var own = rows.filter(function (r) {
        var n = r.getAttribute('data-n');
        if (!w.ns) return true;
        var k = r.getAttribute('data-s');
        if (w.ss && k && wins.some(function (o) { return o.ss.indexOf(k) >= 0; })) return w.ss.indexOf(k) >= 0;   // 요소의 줄은 그 요소가 보이는 장에 싣는다
        if (w.ns.indexOf(n) >= 0) return true;
        return i === wins.length - 1 && !wins.some(function (o) { return o.ns.indexOf(n) >= 0; });   // 기본 화면에 없는 번호는 마지막 창에 싣는다
      });
      if (pages.length) { cur = after(cur); all(cur, '.band').forEach(function (e) { e.parentNode.removeChild(e); }); }
      tb = cur.querySelector('.t.desc tbody'); if (tb) empty(tb);
      place(cur, i); pages.push(cur);
      var queue = own.slice();
      while (queue.length) {
        var r = queue.shift();
        put(tb, r);
        if (!tall(cur)) continue;
        var rest = split(cur, r), moved = [];
        if (!rest) {
          if (real(tb) < 2) continue;
          tb.removeChild(r);
          var last = tb.lastElementChild;
          if (r.classList.contains('sub') && !last.classList.contains('sub') && !last.classList.contains('ctx') && real(tb) > 1) { tb.removeChild(last); moved.push(last); }
          moved.push(r);
        } else moved.push(rest);
        cur = after(cur); tb = cur.querySelector('.t.desc tbody'); empty(tb);
        queue = moved.concat(queue);
        pages.push(cur);
      }
    });
    label(pages, function (x) { return x.querySelector('.meta td b'); });
    // 장마다 그 장의 설명이 가리키는 영역과 요소만 강조한다. 설명의 줄이 없는 장은 그대로 둔다
    pages.forEach(function (x) {
      var f = x.querySelector('.stage .phone, .stage .pcframe'), t = x.querySelector('.t.desc tbody');
      if (!f || !t) return;
      var areas = {}, subs = {}, whole = {};
      [].slice.call(t.children).forEach(function (r) {
        var n = r.getAttribute('data-n'), k = r.getAttribute('data-s');
        if (!n || r.classList.contains('ctx')) return;
        areas[n] = 1; if (k) subs[k] = 1; else whole[n] = 1;
      });
      if (!Object.keys(areas).length) return;
      all(f, '[data-lo-note]').forEach(function (a) {
        var n = a.getAttribute('data-lo-note');
        if (!areas[n]) {
          if (!all(a, '[data-lo-note]').some(function (e) { return areas[e.getAttribute('data-lo-note')]; })) a.classList.add('fx-dim');
          return;
        }
        a.classList.add('fx-on'); if (!whole[n]) a.classList.add('fx-part');
        all(a, '[data-lo-sub]').forEach(function (e) {
          if (subs[e.getAttribute('data-lo-sub')]) { var m = document.createElement('i'); m.className = 'xs'; e.appendChild(m); }
          else if (!whole[n]) e.classList.add('fx-off');
        });
      });
    });
  });
  all(document, '.slide:not(.scr)').forEach(function (s) {
    pack(s, '.tr-all', title);
    pack(s, '.body > table.t > tbody', title);
    pack(s, '.body > table.quiet > tbody', title);
    pack(s, '.body > .states', title);
    if (s.querySelector('.body > .pol') && !s.querySelector('.body > :not(.pol)')) pack(s, '.body', title);
  });
  all(document, '.slide').forEach(function (s, i) {
    var no = s.querySelector('.in > footer b');
    if (no) no.textContent = i + 1;
    if (s.querySelector('svg.fl')) return;      // 흐름도 장은 높이를 못 박지 않는다 — 그림을 자르거나 줄이지 않고 통째로 싣는다
    s.style.height = H + 'px';
    s.style.overflow = 'hidden';
  });
  root.classList.remove('measuring');
  root.setAttribute('data-figma', 'fit');
  all(document, 'script').forEach(function (x) { x.parentNode.removeChild(x); });
})();""".replace("__H__", str(FIGMA_H)).replace("__SAFE__", str(FIGMA_SAFE))


def _browser():
    """장의 높이를 잴 브라우저의 실행 파일. 없거나 껐으면 None 이다."""
    want = os.environ.get(BROWSER_ENV, "")
    if want.lower() in ("off", "none", "0"):
        return None
    if want:
        return want if Path(want).is_file() else shutil.which(want)
    for n in BROWSER_NAMES:
        found = shutil.which(n)
        if found:
            return found
    return next((x for x in BROWSER_PATHS if Path(x).is_file()), None)


def _fit(page):
    """브라우저로 장을 프레임 높이에 맞춘 문서. 브라우저가 없거나 끝까지 돌지 못했으면 None 이다."""
    exe = _browser()
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "book.html"
        src.write_text(page.replace("</body>", "<script>%s</script></body>" % PAGINATE_JS), encoding="utf-8", newline="\n")
        try:
            done = subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--window-size=1920,1200",
                                   "--user-data-dir=%s" % (Path(tmp) / "profile"), "--virtual-time-budget=10000", "--dump-dom", src.as_uri()],
                                  capture_output=True, timeout=180)
        except (OSError, subprocess.SubprocessError):
            return None
    out = done.stdout.decode("utf-8", "replace")
    return out if 'data-figma="fit"' in out[:400] else None


def _slides(page):
    """문서의 장들. 장 안에 다른 section 이 있어 처음 닫는 태그로 자르지 않고 다음 장이 시작하는 자리로 자른다."""
    starts = [m.start() for m in re.finditer(r'<section class="slide', page)]
    cut = [page[a:b] for a, b in zip(starts, starts[1:] + [len(page)])]
    return [x[:x.rfind("</section>") + 10] for x in cut]


# 와이어프레임 키트 — 화면 배치의 요소와 틀의 본보기다. (묶음, 이름, 화면 배치의 줄들). Figma 에서 컴포넌트가 되고
# 이름은 `묶음/이름` 이다. 화면 배치 표기에 요소가 늘면 여기에도 본보기를 더한다 (참고 기획서의 와이어프레임 키트, ADR h0184)
KIT = (
    ("글", "제목", ("- 제목: 화면 제목",)),
    ("글", "소제목", ("- 소제목: 묶음 제목",)),
    ("글", "글", ("- 글: 본문 글이 들어가는 자리입니다",)),
    ("글", "보조글", ("- 보조글: 덧붙이는 설명입니다",)),
    ("버튼", "주버튼", ("- 주버튼: 저장",)),
    ("버튼", "주버튼 비활성", ("- 주버튼: 저장 (비활성)",)),
    ("버튼", "주버튼 처리 중", ("- 주버튼: 저장하는 중 (처리 중)",)),
    ("버튼", "버튼", ("- 버튼: 취소",)),
    ("버튼", "링크", ("- 링크: 자세히 보기",)),
    ("입력", "입력", ("- 입력: 이름 = 홍길동",)),
    ("입력", "입력 필수", ("- 입력: 이메일* = hong@example.com",)),
    ("입력", "여러 줄", ("- 여러 줄: 내용 = 여러 줄로 적는 글입니다",)),
    ("입력", "선택", ("- 선택: 지역 = 서울",)),
    ("입력", "날짜", ("- 날짜: 날짜 = 2026-12-19",)),
    ("입력", "시각", ("- 시각: 시각 = 08:00",)),
    ("입력", "확인란", ("- 확인란: 이용약관에 동의합니다",)),
    ("알림", "안내", ("- 안내: 알아 둘 내용입니다",)),
    ("알림", "오류", ("- 오류: 다시 확인해 주세요",)),
    ("알림", "성공", ("- 성공: 저장했어요",)),
    ("대화", "말풍선 나", ("- 말풍선: 나 | 내일 저녁 7시에 예약해 줘",)),
    ("대화", "말풍선 상대", ("- 말풍선: 비서 | 예약 내용을 정리했어요",)),
    ("목록", "항목", ("- 항목: 항목 제목 | 꼬리표 | 보조 글이 들어갑니다 [버튼]",)),
    ("목록", "항목 한 줄", ("- 항목: lee@example.com [삭제]",)),
    ("틀", "메뉴", ("- 메뉴: 홈* | 요청 | 알림 | 설정",)),
    ("틀", "탭", ("- 탭: 전체* | 진행 중 | 완료",)),
    ("틀", "카드", ("- 영역 카드 (카드)", "  - 소제목: 카드 제목", "  - 글: 카드의 내용입니다", "  - 버튼: 자세히 보기")),
    ("틀", "대화상자", ("- 영역 확인 (대화상자)", "  - 소제목: 진행할까요?", "  - 글: 확인하면 되돌릴 수 없어요", "  - 주버튼: 확인",
                    "  - 버튼: 취소")),
    ("틀", "아래 고정", ("- 영역 결정 (아래 고정)", "  - 주버튼: 다음",)),
)
KIT_PAGE = "와이어프레임 키트"
KIT_CSS = (".kit{display:inline-block;margin:0 24px 24px 0;padding:16px;background:#fff}.kit .phone{padding:0;margin:0}"
           ".kit .phone.part .lo-screen{width:360px;border:0;outline:0;box-shadow:none;border-radius:0}")
KIT_JS = """// 변환이 넣은 본보기 프레임을 컴포넌트로 바꾸고 묶음마다 한 줄로 편다. 고치지 않고 그대로 돌린다 (스펙 0227 · 0228)
const PAGE = %s;
const NAMES = %s;
const GAP = 48;
const page = figma.root.children.find(p => p.name === PAGE);
if (!page) throw new Error("페이지가 없다 — " + PAGE + " (같은 번호의 prepare 를 먼저 돌린다)");
await figma.setCurrentPageAsync(page);
const frames = page.children.slice();
if (frames.length !== NAMES.length) throw new Error("프레임 수가 다르다 — 있는 것 " + frames.length + ", 목록 " + NAMES.length);
const made = [];
let x = 0, y = 0, tall = 0, group = "";
frames.forEach((f, i) => {
  const head = NAMES[i].split("/")[0];
  if (group && head !== group) { x = 0; y += tall + GAP * 2; tall = 0; }
  group = head;
  const c = figma.createComponentFromNode(f);
  c.name = NAMES[i]; c.x = x; c.y = y;
  x += c.width + GAP; tall = Math.max(tall, c.height);
  made.push(c.id);
});
return { createdNodeIds: made, components: made.length };
"""


def kit_page(css, base_css=""):
    """와이어프레임 키트 — (본보기를 끼울 문서 틀, 본보기들의 HTML, 컴포넌트 이름들). 본보기마다 `.kit` 하나이고 Figma 에서
    프레임 하나가 된다. 문서 틀의 `%s` 자리에 본보기를 20개씩 끼워 묶음을 만든다."""
    lines = []
    for _, name, body in KIT:
        lines += ["### %s · 모바일 · 부분" % name, ""] + (list(body) if body[0].startswith("- 영역") else ["- 영역 본보기 (세로)"] + [
            "  " + x for x in body]) + [""]
    variants = {v["state"]: v for v in pl.parse_layout(lines)["variants"]}
    items, names = [], []
    for group, name, _ in KIT:
        v = variants.get(name)
        if v is None:
            continue
        fig = re.sub(r"<figcaption>.*?</figcaption>", "", pl.render_variant(v, {}), count=1)
        items.append('<div class="kit" data-frame="%s/%s"><div class="phone part">%s</div></div>' % (h(group), h(name), fig))
        names.append("%s/%s" % (group, name))
    style = (base_css + css + FIGMA_CSS + KIT_CSS).replace("%", "%%")
    return ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><title>' + KIT_PAGE + '</title><style>' + style
            + '</style></head><body>%s</body></html>\n'), items, names


PREPARE_JS = """// 기획서를 넣을 페이지를 찾거나 만들고 비운다. 돌려준 pageId 를 변환의 nodeId 로 쓴다 (스펙 0227)
const NAME = %s;
let page = figma.root.children.find(p => p.name === NAME);
const made = !page;
if (!page) { page = figma.createPage(); page.name = NAME; }
await figma.setCurrentPageAsync(page);
const removed = page.children.length;
for (const n of page.children.slice()) n.remove();
return { pageId: page.id, name: NAME, created: made, removed };
"""
ARRANGE_JS = """// 변환이 겹쳐 놓은 프레임에 이름을 붙이고 줄 배치대로 편다. 고치지 않고 그대로 돌린다 — 페이지는 이름으로 찾는다 (스펙 0227 · 0228)
const PAGE = %s;
const NAMES = %s;
const ROWS = %s;
const GAP = %d;
const page = figma.root.children.find(p => p.name === PAGE);
if (!page) throw new Error("페이지가 없다 — " + PAGE + " (같은 번호의 prepare 를 먼저 돌린다)");
await figma.setCurrentPageAsync(page);
const frames = page.children.slice();
if (frames.length !== NAMES.length) throw new Error("프레임 수가 다르다 — 있는 것 " + frames.length + ", 목록 " + NAMES.length);
let y = 0;
for (const row of ROWS) {
  let x = 0, tall = 0;
  for (const i of row) { const f = frames[i]; f.name = NAMES[i]; f.x = x; f.y = y; x += f.width + GAP; tall = Math.max(tall, f.height); }
  y += tall + GAP * 3;
}
// 화면 ID 글자에 그 화면의 첫 장으로 가는 링크를 건다. 그 화면의 장 안에 있는 제 ID 에는 걸지 않는다
const target = {};
for (const f of frames) { const m = f.name.match(/ (SCR-\\d{3})(?: \\(1\\/\\d+\\))?$/); if (m && !target[m[1]]) target[m[1]] = f.id; }
const texts = page.findAllWithCriteria({ types: ["TEXT"] }).filter(t => /SCR-\\d{3}/.test(t.characters));
const fonts = new Map();
for (const t of texts) for (const fn of t.getRangeAllFontNames(0, t.characters.length)) fonts.set(fn.family + "|" + fn.style, fn);
await Promise.all([...fonts.values()].map(fn => figma.loadFontAsync(fn)));
let links = 0;
for (const t of texts) {
  let top = t; while (top.parent && top.parent.type !== "PAGE") top = top.parent;
  const re = /SCR-\\d{3}/g; let m;
  while ((m = re.exec(t.characters))) {
    const id = target[m[0]];
    if (!id || id === top.id) continue;
    t.setRangeHyperlink(m.index, m.index + m[0].length, { type: "NODE", value: id });
    links++;
  }
}
// 화면 안의 번호를 같은 화면의 그 번호의 설명 줄로 잇는다. 번호는 흰 글자의 숫자이고, 장의 왼쪽 절반에 있으면 화면 안의 번호,
// 오른쪽 절반에 있으면 설명의 번호다. 나뉜 장(1/3)은 한 화면으로 보고, 상태의 장은 그 상태 안에서만 잇는다
const white = t => t.fills !== figma.mixed && t.fills.length > 0 && t.fills[0].type === "SOLID" && t.fills[0].color.r > 0.95 && t.fills[0].color.g > 0.95 && t.fills[0].color.b > 0.95;
const rowsOf = {}, marks = [];
for (const f of frames) {
  const key = f.name.replace(/^\\d+ \\S+ \\S+ /, "").replace(/ \\(\\d+\\/\\d+\\)$/, "");
  if (!key.startsWith("SCR-")) continue;
  for (const t of f.findAllWithCriteria({ types: ["TEXT"] })) {
    if (!/^\\d+(-\\d+)?$/.test(t.characters) || !white(t)) continue;
    if (t.absoluteTransform[0][2] - f.absoluteTransform[0][2] > f.width / 2) {
      let row = t;
      while (row.parent && row.parent !== f && row.width < 400) row = row.parent;
      rowsOf[key] = rowsOf[key] || {};
      if (!rowsOf[key][t.characters]) rowsOf[key][t.characters] = row.id;
    } else marks.push([key, t]);
  }
}
const more = new Map();
for (const [, t] of marks) for (const fn of t.getRangeAllFontNames(0, t.characters.length)) more.set(fn.family + "|" + fn.style, fn);
await Promise.all([...more.values()].map(fn => figma.loadFontAsync(fn)));
let markLinks = 0;
for (const [key, t] of marks) {
  const id = (rowsOf[key] || {})[t.characters];
  if (!id) continue;
  t.setRangeHyperlink(0, t.characters.length, { type: "NODE", value: id });
  markLinks++;
}
const heights = [...new Set(frames.map(f => Math.round(f.height)))];
return { mutatedNodeIds: frames.map(f => f.id), frames: frames.length, heights, links, markLinks };
"""


def figma_export(view, css, base_css="", prev=None, edition=None):
    """Figma 로 옮길 묶음 — {파일 이름: 글}. 페이지마다 장을 FIGMA_PART 개씩 담은 HTML 과 Figma 안에서 돌릴 스크립트 둘, 그리고
    배치 목록이다. 페이지는 기획서의 장과 사용자 흐름의 장 둘이다.
    엔진은 Figma 에 닿지 않는다(ADR h0184 결정 3). 브라우저가 있으면 장을 재서 프레임 높이에 맞추고, 없으면 글의 양으로 어림해
    나눈다. 어림했으면 배치 목록의 fit 이 거짓이고 프레임 높이가 같지 않다."""
    edition = edition or {}

    def page_of(split):
        b = Book(view, prev, edition, export=True, split=split).build()
        slides = [_tbd(re.sub(r'<svg class="fl"[^>]*>', _svg_size, x)) for x in b.slides]
        return b, ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><title>%s 기획서</title><style>%s</style></head>'
                   '<body>%s</body></html>\n' % (h(b.name), base_css + css + FIGMA_CSS + "".join(b.styles), "".join(slides)))

    b, page = page_of(False)
    fitted = _fit(page) if _browser() else None
    if fitted is None:
        b, page = page_of(True)
    else:
        page = fitted
    style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    slides = _slides(page)
    frames = []
    for i, x in enumerate(slides, 1):
        head = x[:x.index(">")]
        group, tail = (html.unescape(re.search(r' %s="([^"]*)"' % k, head).group(1)) for k in ("data-group", "data-frame"))
        line = re.search(r' data-row="([^"]*)"', head)
        frames.append((group, " ".join(("%02d %s %s" % (i, group, tail)).split()), line.group(1) if line else ""))
    base = _page_name(edition, (view.get("meta", {}).get("generatedAt") or "")[:10])
    # 페이지 — 기획서의 장과 사용자 흐름의 장을 따로 둔다. 흐름의 장은 높이가 제각각이라 같은 줄에 섞으면 줄이 벌어진다
    groups = [("main", base, [i for i, f in enumerate(frames) if f[0] != FLOW_GROUP]),
              ("flow", "%s · %s" % (base, FLOW_GROUP), [i for i, f in enumerate(frames) if f[0] == FLOW_GROUP])]
    files, pages = {}, []
    for no, (kind, name, picks) in enumerate([x for x in groups if x[2]], 1):
        own = [frames[i] for i in picks]
        names, parts = [f[1] for f in own], []
        for k in range(0, len(picks), FIGMA_PART):
            part = "p%d-part-%02d.html" % (no, k // FIGMA_PART + 1)
            files[part] = ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><title>%s 기획서</title><style>%s</style></head>'
                           '<body>%s</body></html>\n' % (h(b.name), style, "".join(slides[i] for i in picks[k:k + FIGMA_PART])))
            parts.append({"file": part, "frames": names[k:k + FIGMA_PART]})
        rows = _rows(own)
        files["prepare-%d.js" % no] = PREPARE_JS % json.dumps(name, ensure_ascii=False)
        files["arrange-%d.js" % no] = ARRANGE_JS % (json.dumps(name, ensure_ascii=False), json.dumps(names, ensure_ascii=False),
                                                    json.dumps(rows), FIGMA_GAP)
        pages.append({"page": name, "kind": kind, "prepare": "prepare-%d.js" % no, "arrange": "arrange-%d.js" % no, "parts": parts,
                      "rows": [[names[i] for i in r] for r in rows]})
    kit, kit_items, kit_names = kit_page(css, base_css)
    if kit_names:
        no = len(pages) + 1
        parts = []
        for k in range(0, len(kit_names), FIGMA_PART):
            part = "p%d-part-%02d.html" % (no, k // FIGMA_PART + 1)
            files[part] = kit % "".join(kit_items[k:k + FIGMA_PART])
            parts.append({"file": part, "frames": kit_names[k:k + FIGMA_PART]})
        files["prepare-%d.js" % no] = PREPARE_JS % json.dumps(KIT_PAGE, ensure_ascii=False)
        files["arrange-%d.js" % no] = KIT_JS % (json.dumps(KIT_PAGE, ensure_ascii=False), json.dumps(kit_names, ensure_ascii=False))
        pages.append({"page": KIT_PAGE, "kind": "kit", "selector": ".kit", "prepare": "prepare-%d.js" % no, "arrange": "arrange-%d.js" % no,
                      "parts": parts, "rows": []})
    files["frames.json"] = json.dumps({"edition": edition.get("label", ""), "selector": ".slide", "gap": FIGMA_GAP, "width": 1920,
                                       "height": FIGMA_H, "fit": fitted is not None, "pages": pages}, ensure_ascii=False, indent=2) + "\n"
    return files
