"""환경설정 명세서 HTML (스펙 0077). 다른 산출물과 같은 HTML 한 장이다.
값은 코드(yml·매니페스트)에서 읽은 그대로 싣고, 설명만 주석과 config-guides.json 에서 받는다. 비밀은 이름까지만 싣는다."""

import re

from core.devdocs import envconfig as cfg_mod

ISSUE_LABEL = {"unresolved": "해석되지 않는 자리", "unusedVault": "읽지 않는 Vault 키", "unusedEnv": "읽지 않는 환경 변수",
               "literalSecret": "평문으로 적힌 비밀 키", "noDescription": "설명 없는 키", "staleGuide": "없는 대상을 가리키는 가이드",
               "noLocalGuide": "준비 방법 없는 로컬 항목", "noConfigPrefix": "CONFIG_PREFIX 미등록"}
LAYER_LABEL = {"app": "앱 yml", "import": "import", "profileFile": "프로파일 파일", "missing": "파일 없음", "manifest": "배포 매니페스트"}
SRC_LABEL = {"env": "매니페스트", "vault": "Vault", "default": "기본값", "prop": "속성", "system": "시스템 속성", "requiredEnv": "셸 환경 변수"}


def _h(s):
    from core.devdocs.render import h
    return h(s)


def _evs(e):
    from core.devdocs.render import evs
    return evs(e)


def _table(header, rows, cls="grid"):
    head = "".join("<th>%s</th>" % _h(c) for c in header)
    body = "".join("<tr%s>%s</tr>" % ((' class="%s"' % r[0]) if isinstance(r, tuple) else "",
                                      "".join("<td>%s</td>" % c for c in (r[1] if isinstance(r, tuple) else r))) for r in rows)
    return '<div class="scroll"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, head, body)


def _badge(text, cls="s-UNKNOWN", title=""):
    return '<span class="badge %s"%s>%s</span>' % (cls, (' title="%s"' % _h(title)) if title else "", _h(text))


def _src_tags(c):
    tags = []
    for x in c.get("sources") or []:
        if x["kind"] in ("prop", "vault"):
            continue
        label = SRC_LABEL.get(x["kind"], x["kind"])
        text = label if x["kind"] == "default" else "%s %s" % (label, x["name"])
        tags.append('<span class="cfg-src cfg-%s">%s</span>' % (x["kind"], _h(text)))
    if c.get("bound"):
        tags.append('<span class="cfg-src cfg-env" title="완화 바인딩 — 환경 변수가 키를 직접 덮는다">바인딩%s</span>' %
                    ((" " + _h(c["class"])) if c.get("class") else ""))
    return " ".join(tags)


def _title(c):
    """근거·원문은 툴팁으로 — 칸마다 반복하면 값이 묻힌다."""
    parts = []
    ev = c.get("evidence")
    if ev and ev.get("file"):
        parts.append("%s:%s" % (ev["file"], ev.get("line")))
    if c.get("raw") and not c.get("masked") and c.get("raw") != c.get("value"):
        parts.append("원문 %s" % c["raw"])
    return " · ".join(parts)


def _cell(c):
    if c is None:
        return '<span class="sub">-</span>'
    vault = [x for x in c.get("sources") or [] if x["kind"] == "vault"]
    if c.get("masked") and not vault:
        val = _badge("값 가림", title="비밀 이름 키이거나 비밀 모양의 값")
    elif vault:
        val = " ".join(_badge("Vault " + x["name"], "sec", "KV 이름만 싣는다 — 값은 읽지 않는다") for x in vault)
    else:
        v = c.get("value")
        val = "<code>%s</code>" % _h(v if v != "" else '""')
    tags = _src_tags(c)
    return '<span title="%s">%s</span>%s' % (_h(_title(c)), val, (" " + tags) if tags else "")


def _guide_text(text, status):
    """가이드 설명. 출처 배지를 설명 뒤에 붙인다 — 수기는 사람이 적은 것, 추정은 이름·코드로 짐작한 것(틀리면 config-guides.json 에서 고친다)."""
    if status == cfg_mod.GUESS:
        return '%s %s' % (_h(text), _badge("추정", "s-INFERRED", "이름·코드로 짐작했다 — 틀리면 config/config-guides.json 에서 고친다"))
    return '%s %s' % (_h(text), _badge("수기", "http", "config/config-guides.json 에 사람이 적었다"))


def _step(text):
    """준비 단계 한 줄. 백틱으로 감싼 부분은 명령이라 그대로 복사할 수 있게 code 로 싣는다."""
    return re.sub(r"`([^`]+)`", lambda m: "<code>%s</code>" % m.group(1), _h(text))


def _desc(d):
    if not d:
        return '<span class="sub">-</span>'
    if d["source"] == "guide":
        return _guide_text(d["text"], d.get("status"))
    if d["source"] == "shared":
        return '%s %s' % (_h(d["text"]), _badge("묶음", "band", "위 키 %s 의 주석을 자격증명 묶음으로 함께 받았다" % d["of"]))
    if d["source"] == "parent":
        return '%s %s' % (_h(d["text"]), _badge("상위", "band", "상위 키 %s 의 주석" % d["of"]))
    return _h(d["text"])


def _diagram(src, label):
    return ('<figure class="cfg-diagram" aria-label="%s"><div class="diagram" role="img" aria-label="%s"></div>'
            '<details><summary class="sub">Mermaid 원문</summary><pre class="mmd">%s</pre></details></figure>') % (_h(label), _h(label), _h(src))


def _app_anchor(app):
    from core.devdocs.render import anchor
    return anchor("app", app)


# ── 절 ─────────────────────────────────────────────────────────
def _sec_profiles(cf):
    out = ['<h2 id="profiles">2. 환경과 프로파일</h2>',
           "<p>배포 환경은 배포 매니페스트(<code>deploy/</code>)가 있는 환경이고, 그 환경이 켜는 프로파일은 매니페스트의 "
           "<code>SPRING_PROFILES_ACTIVE</code> 다. 매니페스트가 없는 환경은 앱의 기본 프로파일로 개발자 PC 에서 뜬다.</p>"]
    rows = []
    for a in cf["apps"]:
        cells = []
        for env in cf["envs"]:
            col = next((c for c in a["columns"] if c["env"] == env), None)
            if not col:
                cells.append('<span class="sub">-</span>')
                continue
            man = next((ly for ly in col["layers"] if ly["kind"] == "manifest"), None)
            txt = "<code>%s</code>" % _h(col["profile"])
            if man:
                txt += '<div class="sub">%s</div>' % "<br>".join(_h(f) for f in man["file"][:3]) + \
                       ('<div class="sub">외 %d개</div>' % (len(man["file"]) - 3) if len(man["file"]) > 3 else "")
            else:
                txt += ' <span class="sub">(매니페스트 없음)</span>'
            cells.append(txt)
        rows.append(['<a href="#%s">%s</a>' % (_app_anchor(a["name"]), _h(a["name"]))] + cells)
    out.append(_table(["앱"] + cf["envs"], rows))
    out.append("<p class='sub'>yml 이 말하는 프로파일: %s</p>" % ", ".join("<code>%s</code>" % _h(p) for p in cf["profiles"]))
    return "\n".join(out)


def _sec_order(cf):
    out = ['<h2 id="order">3. 적용 순서</h2>',
           "<p>위에서 아래로 겹치고 아래가 이긴다. 문서가 import 한 파일은 그 문서 바로 뒤에 끼고(겹선 상자), "
           "<code>{profile}</code> 은 켜진 프로파일 이름으로 풀린다. 배포 환경에서는 매니페스트 환경 변수가 마지막에 덮는다.</p>"]
    for a in cf["apps"]:
        out.append('<details class="cfg-app"><summary><b>%s</b> <span class="sub">층 %d개</span></summary>' % (_h(a["name"]), len(a["structure"])))
        out.append(_diagram(cfg_mod.mermaid_chain(a), "%s 적용 순서" % a["name"]))
        rows = []
        for col in a["columns"]:
            seq = []
            for ly in col["layers"]:
                if ly["kind"] == "manifest":
                    seq.append(_badge("매니페스트 %d개 변수" % ly["count"], "s-CONFIRMED"))
                    continue
                name = ly["file"].split("/")[-1]
                cond = (" <span class='sub'>[%s]</span>" % _h(ly["onProfile"])) if ly.get("onProfile") else ""
                cls = "cfg-missing" if ly["kind"] == "missing" else ""
                seq.append('<span class="%s" title="%s">%s%s</span>' % (cls, _h(ly["file"]), _h(name), cond) +
                           (" " + _badge("파일 없음") if ly["kind"] == "missing" else ""))
            vault = ", ".join(sorted({"%s/…" % v["prefix"] for v in col["vault"]}))
            rows.append(["<b>%s</b><div class='sub'>%s</div>" % (_h(col["env"]), _h(col["profile"])), " → ".join(seq),
                         ("%d개 <span class='sub'>%s</span>" % (len(col["vault"]), _h(vault))) if col["vault"] else "-"])
        out.append(_table(("환경", "층 (앞 → 뒤, 뒤가 이긴다)", "Vault import"), rows))
        out.append("</details>")
    return "\n".join(out)


def _value_cells(k, envs):
    """환경마다 값이 같으면 한 칸으로 합친다 — 다른 칸만 눈에 띄게."""
    cells = [k["cells"].get(e) for e in envs]
    if not k["differs"] and all(cells) and len(envs) > 1:
        return '<td colspan="%d">%s <span class="sub">모든 환경 같음</span></td>' % (len(envs), _cell(cells[0]))
    return "".join("<td>%s</td>" % _cell(c) for c in cells)


def _key_table(keys, envs, extra=None):
    """키 표 — extra 는 키별 앞 칸(앱 목록 등)."""
    head = ["키", "설명"] + (["앱"] if extra else []) + envs
    rows, group = [], None
    for k in keys:
        if k["group"] != group:
            group = k["group"]
            rows.append('<tr class="cfg-group"><td colspan="%d"><b>%s</b></td></tr>' % (len(head), _h(group)))
        rest = k["key"][len(group) + 1:] if k["key"].startswith(group + ".") else k["key"]
        pre = ("<td>%s</td>" % extra(k)) if extra else ""
        rows.append('<tr%s><td class="cfg-key" title="%s"><code>%s</code></td><td class="cfg-desc">%s</td>%s%s</tr>' %
                    (' class="cfg-diff"' if k["differs"] else "", _h(k["key"]), _h(rest), _desc(k["description"]), pre, _value_cells(k, envs)))
    return ('<div class="scroll"><table class="grid cfg-table"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' %
            ("".join("<th>%s</th>" % _h(c) for c in head), "".join(rows)))


def _sec_settings(cf):
    out = ['<h2 id="settings">4. 서비스 × 환경 설정</h2>',
           "<p>칸마다 그 환경의 실효값과 출처를 싣는다. 환경마다 값이 다른 행은 왼쪽 띠로 표시한다. "
           "%s 은 KV 이름만 싣고, 비밀 이름 키(<code>…secret</code>·<code>…password</code>·<code>…api-key</code> 등)는 값을 가린다. "
           "설명은 yml 에서 키 바로 위 주석이다. 비밀 자리가 이어진 자격증명 묶음은 첫 키 위 주석을 함께 받고(%s), "
           "주석이 없으면 가까운 상위 키의 주석(%s)을 싣는다. "
           "<code>config/config-guides.json</code> 에 적힌 설명(%s)이 있으면 그것이 이긴다. "
           "%s 이 붙은 설명이 틀리면 그 파일에서 고친다.</p>"
           % (_badge("Vault", "sec"), _badge("묶음", "band"), _badge("상위", "band"), _badge("수기", "http"), _badge("추정", "s-INFERRED"))]
    if cf.get("configPrefix"):
        out.append("<p class='sub'>프로젝트 고유 설정인 <code>%s.*</code> 아래 키만 싣는다. spring·kms·jdbc·management 같은 "
                   "라이브러리·프레임워크 키는 표와 판정에서 뺐다. 로그 레벨은 로그 및 모니터링 명세서, 게이트웨이 라우트는 "
                   "소프트웨어 구성도에 있다.</p>" % _h(cf["configPrefix"]))
    else:
        out.append("<p class='sub'><code>project.md</code> 에 <code>{CONFIG_PREFIX}</code> 가 없어 모든 키를 싣는다. "
                   "등록하면 그 접두 아래 키만 남는다.</p>")
    # 공통 — 모든 칸이 common 모듈 yml 에서 온 키. 대표 앱 하나의 값으로 싣는다 (게이트웨이는 data-common 을 읽지 않는다)
    common = {}
    for a in cf["apps"]:
        for k in a["keys"]:
            if k["common"]:
                common.setdefault(k["key"], (k, []))[1].append(a["name"])
    if common:
        envs = cf["envs"]
        out.append('<h3 id="settings-common">공통 yml 에서 오는 키 <span class="sub">%d개</span></h3>' % len(common))
        out.append("<p class='sub'>common 모듈의 <code>application-common*.yml</code>·<code>application-data-common-*.yml</code> 에서만 오는 키다. "
                   "쓰는 앱이 전부가 아니면 앱 칸에 적는다.</p>")
        allapps = [a["name"] for a in cf["apps"]]
        ks = [common[key][0] for key in sorted(common)]
        who = {key: ("전 앱" if len(apps) == len(allapps) else ", ".join(apps)) for key, (_, apps) in common.items()}
        out.append(_key_table(ks, envs, extra=lambda k: _h(who[k["key"]])))
    for a in cf["apps"]:
        envs = [c["env"] for c in a["columns"]]
        own = [k for k in a["keys"] if not k["common"]]
        out.append('<h3 id="%s">%s <span class="sub">키 %d개 · 공통 %d개 상속</span></h3>' %
                   (_app_anchor(a["name"]), _h(a["name"]), len(own), len(a["keys"]) - len(own)))
        out.append('<details><summary class="sub">표 펼치기·접기</summary>')
        out.append(_key_table(own, envs))
        out.append("</details>")
    return "\n".join(out)


def _sec_env(cf):
    out = ['<h2 id="env">5. 환경 변수</h2>',
           "<p>배포 매니페스트 <code>env</code> 의 변수와 yml 이 <code>${대문자}</code> 자리로 읽는 변수다. "
           "읽는 키가 없는 변수의 용도는 <code>config-guides.json</code> 의 <code>envVars</code> 에 적는다. "
           "매니페스트가 없는 환경(local)에서 기본값 없이 읽는 변수는 개발자가 셸에 넣어야 한다.</p>"]
    envs = list(cf["envs"])
    rows = []

    def env_cell(e, app, env):
        c = (e["cells"].get(app) or {}).get(env)
        if c is None:
            d = (e["defaults"] or {}).get(app)
            if env == "local" and app in e["readers"]:
                return ('<span class="sub">기본</span> <code>%s</code>' % _h(d if d != "" else '""')) if d is not None else _badge("셸에서 넣는다", "s-UNKNOWN")
            return '<span class="sub">-</span>'
        if c.get("masked"):
            return _badge("값 가림")
        if c.get("valueFrom"):
            return '<span class="sub">%s</span>' % _h(c["valueFrom"])
        return "<code>%s</code>" % _h(c.get("value"))

    for e in cf["envVars"]:
        # 값이 같은 앱은 한 행으로 묶는다 — 서비스 주소처럼 여러 앱이 같은 값을 받는 변수가 많다
        groups = {}
        for app in sorted(set(e["cells"]) | set(e["readers"])):
            sig = tuple(env_cell(e, app, env) for env in envs)
            groups.setdefault(sig, []).append(app)
        for i, (sig, apps) in enumerate(groups.items()):
            keys = {}
            for app in apps:
                for r in e["readers"].get(app) or []:
                    keys.setdefault(r, []).append(app)
            if keys:
                rd = "<br>".join("<code>%s</code>%s" % (_h(k), (" <span class='sub'>%s</span>" % _h(", ".join(a))) if len(keys) > 1 else "")
                                 for k, a in keys.items())
            else:
                rd = _guide_text(e["description"], e.get("descriptionStatus")) if e["description"] else _badge("읽는 키 없음", "v-WARN")
            name = "<code><b>%s</b></code>" % _h(e["name"]) if i == 0 else ""
            rows.append([name, _h(", ".join(apps))] + list(sig) + [rd])
    out.append(_table(["변수", "앱"] + envs + ["읽는 키 / 용도"], rows, "grid cfg-table"))
    return "\n".join(out)


LOCAL_KIND = {"env": "셸 환경 변수", "configtree": "파일 디렉토리 (configtree)", "vault": "Vault 접근"}


def _sec_local(cf):
    out = ['<h2 id="local">1. 로컬 실행 준비</h2>',
           "<p>local 프로파일에는 배포 매니페스트가 없어서, 아래 항목은 개발자가 직접 준비해야 앱이 뜬다. "
           "항목은 local 설정에서 자동으로 찾았다: 기본값 없이 읽는 <code>${대문자}</code> 변수, "
           "<code>configtree:</code> 로 읽는 디렉토리, local 이 import 하는 Vault 경로다. "
           "<b>준비 방법(값을 받는 곳·파일 위치·갱신 주기 등)은 엔진이 짓지 않는다.</b> "
           "<code>config/config-guides.json</code> 의 <code>local</code> 에 항목 이름을 키로 사람이 적는다. "
           "적지 않은 항목은 %s 로 보이고 판정 항목에 경고로 남는다.</p>" % _badge("미기재")]
    items = cf.get("local") or []
    if not items:
        out.append("<p>없음 — local 에서 손으로 준비할 항목을 찾지 못했다.</p>")
        return "\n".join(out)
    rows = []
    for it in items:
        if it["kind"] == "vault":
            rd = "KV %d개: %s" % (len(it["readers"]), ", ".join("<code>%s</code>" % _h(r) for r in it["readers"]))
        else:
            rd = "<br>".join("<code>%s</code>" % _h(r) for r in it["readers"]) or '<span class="sub">-</span>'
        how = _guide_text(it["description"], it.get("descriptionStatus")) if it["description"] else ""
        if it.get("steps"):
            how += "<ol class='steps'>%s</ol>" % "".join("<li>%s</li>" % _step(x) for x in it["steps"])
        how = how or _badge("미기재")
        rows.append([_h(LOCAL_KIND.get(it["kind"], it["kind"])), "<code><b>%s</b></code>" % _h(it["name"]),
                     _h(", ".join(it["apps"])), rd, how, _evs(it.get("evidence"))])
    out.append(_table(["종류", "항목 (가이드 키)", "앱", "읽는 키 / KV", "준비 방법 (수기)", "근거"], rows, "grid cfg-table"))
    return "\n".join(out)


def _sec_issues(cf):
    out = ['<h2 id="issues">6. 판정 항목</h2>']
    if not cf["issues"]:
        out.append("<p>없음</p>")
        return "\n".join(out)
    rows = [['<span class="badge v-WARN">경고</span>', _h(ISSUE_LABEL.get(i["kind"], i["kind"])), "<code>%s</code>" % _h(i["target"]),
             _h(i["detail"]), _evs(i.get("evidence"))] for i in cf["issues"]]
    out.append(_table(("판정", "항목", "대상", "내용", "근거"), rows))
    return "\n".join(out)


def config_page(meta, md):
    from core.devdocs.render import page
    cf = md.get("config") or {}
    # 로컬 실행 준비를 맨 앞에 둔다 — 새로 온 개발자가 이 페이지에서 가장 먼저 찾는 내용이다
    toc = [("local", "1. 로컬 실행 준비"), ("profiles", "2. 환경과 프로파일"), ("order", "3. 적용 순서"),
           ("settings", "4. 서비스 × 환경 설정"), ("env", "5. 환경 변수"), ("issues", "6. 판정 항목")]
    if not cf.get("present"):
        body = "<h1>환경설정 명세서</h1><p>앱 yml(<code>apps/*/src/main/resources/application*.yml</code>)을 찾지 못했다.</p>"
        return page(meta, "config", "환경설정 명세서", body, manifest={"kind": "config", "digest": md["digests"]["config"], "items": {}})
    gm = cf.get("guideMeta") or {}
    head = ['<h1>환경설정 명세서</h1>',
            '<p class="lead">앱 %d개 · 환경 %s · 환경 변수 %d개 · 로컬 준비 %d개. 값은 yml·배포 매니페스트에서 자동으로 읽었고, '
            '비밀은 이름까지만 싣는다. 설명은 yml 주석과 <code>config/config-guides.json</code> 에서 온다.</p>' %
            (len(cf["apps"]), " · ".join(cf["envs"]), len(cf["envVars"]), len(cf.get("local") or [])),
            "<p class='sub'>가이드 상태: %s · 검토 %s · 갱신 %s</p>" % (_h(gm.get("status") or "미기재"), _h(gm.get("reviewedBy") or "미검토"),
                                                                    _h(gm.get("updatedAt") or "-"))]
    body = "\n".join(head + [_sec_local(cf), _sec_profiles(cf), _sec_order(cf), _sec_settings(cf), _sec_env(cf), _sec_issues(cf)])
    manifest = {"kind": "config", "digest": md["digests"]["config"], "items": cfg_mod.signature(cf)}
    return page(meta, "config", "환경설정 명세서", body, manifest=manifest, scripts=("mermaid.min.js", "config.js"), toc=toc)
