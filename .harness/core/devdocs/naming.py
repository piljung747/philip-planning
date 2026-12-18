"""API 명칭 — 사람이 적은 명칭 파일이 먼저고, 없으면 핸들러 이름을 용어사전으로 풀어 추정한다 (스펙 0045 A8).

코드에는 API 의 한국어 이름이 없다(설명 어노테이션 없음, 주석은 WHY 만). 그래서 명칭마다 출처를 단다:
  CONFIRMED  `api/api-names.json` 에 사람이 적은 명칭
  INFERRED   핸들러 이름의 낱말을 `claude_docs/glossary.md` 물리명으로 풀고 동사를 끝에 둔 추정,
             또는 `api-names.json` 에 `{"name": …, "status": "추정"}` 으로 적힌 분석자 초안 (스펙 0082)
"""

import json
import re
from pathlib import Path

from commands.naming_candidates import read_glossary, tokens
from core.devdocs.model import CONFIRMED, INFERRED

NAMES = "api/api-names.json"
GUESS = "추정"   # 분석자가 저장소 근거로 적은 초안 — 사람이 status 를 지우거나 "확정" 으로 바꾸기 전까지 추정이다

# 용어사전에 동사 행이 없을 때만 쓰는 기본 낱말 — 용어사전이 먼저다
VERBS = {"get": "조회", "find": "조회", "lookup": "조회", "search": "검색", "register": "등록", "add": "추가",
         "update": "수정", "modify": "수정", "change": "변경", "delete": "삭제", "remove": "삭제", "confirm": "확인",
         "check": "확인", "cancel": "취소", "download": "다운로드", "upload": "업로드", "send": "발송", "request": "요청",
         "approve": "승인", "reject": "반려", "submit": "제출", "stop": "중단", "withdraw": "탈퇴", "clear": "초기화",
         "resend": "재발송", "acknowledge": "확인", "review": "검토", "login": "로그인", "logout": "로그아웃",
         "refresh": "갱신", "relink": "재연동", "issue": "발급", "create": "생성", "save": "저장", "list": "목록",
         "detail": "상세", "count": "건수", "summary": "요약", "history": "이력", "file": "파일", "me": "내 정보"}


class Namer:
    def __init__(self, be_root, out_dir, tables=()):
        # 복합어는 테이블 논리명(schema.sql COMMENT)이 가장 정확하다. 용어사전의 복합 물리명 행은 특정 문맥의
        # 용례라(`phoneNum` → '마스킹 발송 번호') 쓰지 않고 단일 낱말 행만 쓴다 (M&ALIST 실측)
        self.words = {}
        for t in tables:
            if t.get("logical"):
                self.words.setdefault(tuple(t["name"].split("_")), re.sub(r"\s*\(.*\)$", "", t["logical"]))
        g = Path(be_root) / "claude_docs" / "glossary.md"
        if g.is_file():
            rows, _, _ = read_glossary(g.read_text(encoding="utf-8"))
            multi = {}
            for r in rows:
                for phys in re.findall(r"`([A-Za-z][A-Za-z0-9_]*)`", r["phys"]):
                    key = tuple(tokens(phys))
                    if not key or not r["logical"]:
                        continue
                    if len(key) == 1:
                        self.words.setdefault(key, r["logical"])
                    elif "(" not in r["logical"]:
                        multi.setdefault(key, set()).add(r["logical"])
            # 복합 행은 뜻이 하나뿐일 때만 — `dueDiligence` 는 '실사' 하나, `phoneNum` 은 행마다 다르다
            for key, logicals in multi.items():
                if len(logicals) == 1:
                    self.words.setdefault(key, next(iter(logicals)))
        self.longest = max((len(k) for k in self.words), default=1)
        self.manual = {}
        p = Path(out_dir) / "api" / "api-names.json"
        if p.is_file():
            try:
                self.manual = json.loads(p.read_text(encoding="utf-8")).get("names", {})
            except ValueError:
                self.manual = {}

    def _word(self, toks):
        """앞에서부터 가장 긴 용어사전 물리명으로 묶는다."""
        out, i = [], 0
        while i < len(toks):
            for n in range(min(self.longest, len(toks) - i), 0, -1):
                key = tuple(toks[i:i + n])
                if key in self.words:
                    out.append(self.words[key])
                    i += n
                    break
            else:
                # 용어사전에 없는 낱말은 기본 낱말 표(목록·상세 등)로, 그것도 없으면 원어로 남긴다
                out.append(VERBS.get(toks[i], toks[i]))
                i += 1
        return out

    def _manual(self, api_id):
        """api-names.json 의 값 — 문자열이면 확정, `{name, status}` 면 status 가 "추정" 일 때만 추정이다."""
        v = self.manual.get(api_id)
        if isinstance(v, dict):
            name = (v.get("name") or "").strip()
            if not name:
                return None
            if v.get("status") == GUESS:
                return name, INFERRED, "%s (%s)" % (NAMES, GUESS)
            return name, CONFIRMED, NAMES
        if isinstance(v, str) and v.strip():
            return v.strip(), CONFIRMED, NAMES
        return None

    def name(self, api):
        """(명칭, 상태, 출처)."""
        got = self._manual(api["id"])
        if got:
            return got
        toks = tokens(api["handler"])
        if not toks:
            return "", INFERRED, "핸들러 이름"
        toks = [t for t in toks if t not in ("by", "of", "for")]
        verb, rest = toks[0], toks[1:]
        verb_ko = self.words.get((verb,)) if verb not in ("get", "find", "lookup") else None
        verb_ko = verb_ko or VERBS.get(verb)
        if verb_ko is None:
            words, verb_ko = self._word(toks), ""
        else:
            words = self._word(rest)
        text = " ".join(w for w in words + ([verb_ko] if verb_ko else []) if w)
        return re.sub(r"\s+", " ", text).strip(), INFERRED, "핸들러 이름 + 용어사전"
