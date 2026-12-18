// 기획 HTML 동작 — 모바일 메뉴, 인쇄 때 접힌 절 펼치기, 흐름·상태 전이 그림과 그 확대·전체보기·내보내기. 서버 없이 file:// 로 열린다 (스펙 0100·0101·0105·0130)
// 그림을 그리지 못하면 아무것도 바꾸지 않는다. 원문 표·목록이 화면에 그대로 있다.
(function () {
  'use strict';
  function dark() {
    var t = document.documentElement.getAttribute('data-theme');
    return t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  }
  var seq = 0;
  function draw() {
    // 업무 흐름도는 이미 SVG 로 실려 있다 — 확대 도구만 단다 (스펙 0130)
    [].slice.call(document.querySelectorAll('.pl-diagram[data-done] svg[data-flow]')).forEach(function (svg) {
      zoomable(svg.closest('.pl-diagram'));
    });
    if (!window.mermaid) return;
    window.mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: dark() ? 'dark' : 'default',
      flowchart: { htmlLabels: true, useMaxWidth: true } });
    [].slice.call(document.querySelectorAll('.pl-diagram')).forEach(function (fig) {
      var box = fig.querySelector('.diagram');
      var src = fig.querySelector('pre.mmd');
      if (!box || !src) return;
      window.mermaid.render('pl-m-' + (++seq), src.textContent).then(function (r) {
        box.innerHTML = r.svg;
        fig.setAttribute('data-done', '1');
        zoomable(fig);
      }, function (err) {
        fig.setAttribute('data-failed', '1');
        box.textContent = '그림을 그리지 못했다 — 아래 원문을 본다 (' + (err && err.message ? err.message : err) + ')';
      });
    });
  }
  // 그림 확대·전체보기 — 그림을 그린 뒤에만 도구 줄을 단다. 전체보기는 그림 자리를 화면 전체로 넓힌다 (스펙 0105)
  var STEPS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4];
  var MIN_READ = 0.75;
  function zoomable(fig) {
    var box = fig.querySelector('.diagram');
    var svg = box.querySelector('svg');
    var vb = svg && svg.viewBox && svg.viewBox.baseVal;
    if (!vb || !vb.width || !vb.height) return;
    var keep = svg.style.maxWidth;
    var scale = 0;                         // 0 이면 맞춤: 본문 폭에 맞추고 원래 크기보다 키우지 않는다
    var bar = document.createElement('div');
    bar.className = 'pl-zoom';
    bar.innerHTML = '<button type="button" data-z="out">축소</button><span class="pl-zoom-v" aria-live="polite"></span>' +
      '<button type="button" data-z="in">확대</button><button type="button" data-z="fit">맞춤</button>' +
      '<button type="button" data-z="one">원래 크기</button>' +
      '<button type="button" data-z="full" aria-pressed="false">전체보기</button>' +
      '<button type="button" data-z="svg">SVG 저장</button>';
    fig.insertBefore(bar, box);
    var label = bar.querySelector('.pl-zoom-v');
    var full = bar.querySelector('[data-z="full"]');
    function shown() { return scale || Math.min(1, box.clientWidth / vb.width); }
    function apply() {
      // 확대·축소해도 보고 있던 자리의 가운데를 지킨다
      var cx = (box.scrollLeft + box.clientWidth / 2) / (box.scrollWidth || 1);
      var cy = (box.scrollTop + box.clientHeight / 2) / (box.scrollHeight || 1);
      svg.style.maxWidth = scale ? 'none' : keep;
      // 맞춤에서도 원래 크기보다 키우지 않는다 — 작은 그림이 본문 폭만큼 커져 글자가 들쭉날쭉해지지 않게 (스펙 0112)
      svg.style.width = Math.round(scale ? vb.width * scale : Math.min(vb.width, box.clientWidth || vb.width)) + 'px';
      fig.classList.toggle('pl-zoomed', !!scale);
      box.scrollLeft = cx * box.scrollWidth - box.clientWidth / 2;
      box.scrollTop = cy * box.scrollHeight - box.clientHeight / 2;
      label.textContent = Math.round(shown() * 100) + '%';
    }
    function fit() {
      // 전체보기에서는 그림 전체가 화면에 들어오게 키우거나 줄인다
      var cs = getComputedStyle(box);
      var w = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - 2;
      var h = box.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - 2;
      scale = fig.classList.contains('pl-full') ? Math.max(0.05, Math.min(STEPS[STEPS.length - 1], w / vb.width, h / vb.height)) : 0;
      apply();
    }
    function step(dir) {
      var cur = shown();
      var next = dir > 0 ? STEPS.filter(function (s) { return s > cur + 0.001; })[0]
        : STEPS.filter(function (s) { return s < cur - 0.001; }).pop();
      if (next) { scale = next; apply(); }
    }
    function save() {
      // 그린 그대로 내보낸다 — 업무 흐름도는 글꼴·색이 SVG 안의 style 에 있다
      var copy = svg.cloneNode(true);
      copy.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
      copy.setAttribute('width', vb.width);
      copy.setAttribute('height', vb.height);
      copy.removeAttribute('style');
      var url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml' }));
      var a = document.createElement('a');
      var title = (document.querySelector('h1') || {}).textContent || 'diagram';
      a.href = url;
      a.download = title.trim().replace(/[\/:*?"<>|\s]+/g, '_') + '-' + (figs().indexOf(fig) + 1) + '.svg';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    }
    function setFull(on) {
      fig.classList.toggle('pl-full', on);
      document.documentElement.classList.toggle('pl-noscroll', on);
      full.setAttribute('aria-pressed', String(on));
      full.textContent = on ? '닫기' : '전체보기';
      fit();
      full.focus();
    }
    bar.addEventListener('click', function (e) {
      var b = e.target.closest('[data-z]');
      if (!b) return;
      var z = b.getAttribute('data-z');
      if (z === 'in') step(1);
      else if (z === 'out') step(-1);
      else if (z === 'fit') fit();
      else if (z === 'one') { scale = 1; apply(); }
      else if (z === 'svg') save();
      else setFull(!fig.classList.contains('pl-full'));
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && fig.classList.contains('pl-full')) setFull(false);
    });
    // Ctrl+휠로 확대·축소하고, 그림이 자리보다 크면 끌어서 옮긴다
    box.addEventListener('wheel', function (e) {
      if (!e.ctrlKey) return;
      e.preventDefault();
      step(e.deltaY < 0 ? 1 : -1);
    }, { passive: false });
    var drag = null, moved = false;
    box.addEventListener('pointerdown', function (e) {
      moved = false;
      if (box.scrollWidth <= box.clientWidth && box.scrollHeight <= box.clientHeight) return;
      drag = { x: e.clientX, y: e.clientY, l: box.scrollLeft, t: box.scrollTop };
      box.classList.add('pl-grab');
    });
    window.addEventListener('pointermove', function (e) {
      if (!drag) return;
      if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4) moved = true;
      box.scrollLeft = drag.l - (e.clientX - drag.x);
      box.scrollTop = drag.t - (e.clientY - drag.y);
    });
    window.addEventListener('pointerup', function () { drag = null; box.classList.remove('pl-grab'); });
    // 끌어서 옮긴 뒤에는 노드의 링크로 가지 않는다
    box.addEventListener('click', function (e) { if (moved) { e.preventDefault(); moved = false; } }, true);
    window.addEventListener('resize', function () { if (!scale || fig.classList.contains('pl-full')) fit(); });
    apply();
    // 큰 그림을 글자가 안 읽힐 만큼 줄여 한 화면에 넣지 않는다 — 맞춤 배율이 이보다 작으면 이 배율로 열고 스크롤한다 (스펙 0108)
    if (shown() < MIN_READ) { scale = MIN_READ; apply(); }
  }
  function figs() { return [].slice.call(document.querySelectorAll('.pl-diagram')); }
  function menu() {
    var b = document.querySelector('.pl-menu');
    var nav = document.querySelector('.dd-nav');
    if (!b || !nav) return;
    b.addEventListener('click', function () {
      var open = nav.classList.toggle('pl-open');
      b.setAttribute('aria-expanded', String(open));
    });
  }
  // 가리킨 자리가 접힌 절 안에 있으면 그 절을 펼치고 보인다 — 업무 흐름도의 노드가 상세 기능 명세의 줄을 가리킨다 (스펙 0215)
  function reveal() {
    var id = decodeURIComponent(location.hash.slice(1));
    var tgt = id && document.getElementById(id);
    if (!tgt) return;
    var closed = false;
    for (var p = tgt.parentElement; p; p = p.parentElement) {
      if (p.tagName === 'DETAILS' && !p.open) { p.open = true; closed = true; }
    }
    if (closed) tgt.scrollIntoView({ block: 'center', inline: 'nearest' });
  }
  window.addEventListener('hashchange', reveal);
  reveal();
  // 인쇄하면 접힌 절을 모두 펼치고, 끝나면 사람이 열어 둔 상태로 되돌린다
  var reopened = [];
  window.addEventListener('beforeprint', function () {
    reopened = [].slice.call(document.querySelectorAll('details:not([open])'));
    reopened.forEach(function (d) { d.open = true; });
  });
  window.addEventListener('afterprint', function () {
    reopened.forEach(function (d) { d.open = false; });
    reopened = [];
  });
  // 화면설계서 시뮬레이션 — 화면 정의서 표의 글자 대응만 쓴다. 서버를 부르지 않는다 (스펙 0103)
  function wireframe(wf) {
    var data = {};
    try { data = JSON.parse(wf.querySelector('.pl-wf-data').textContent); } catch (e) { return; }
    var banner = wf.querySelector('.pl-wf-banner');
    var info = wf.querySelector('.pl-wf-info');
    function say(title, text) {
      banner.hidden = false;
      banner.textContent = '';
      var b = document.createElement('b'); b.textContent = title; banner.appendChild(b);
      if (text) banner.appendChild(document.createTextNode(' — ' + text));
    }
    function state(j) {
      var s = (data.states || [])[j];
      [].slice.call(wf.querySelectorAll('[data-wf-state]')).forEach(function (b) {
        b.setAttribute('aria-pressed', String(Number(b.getAttribute('data-wf-state')) === j));
      });
      [].slice.call(wf.querySelectorAll('.pl-wf-hit')).forEach(function (x) { x.classList.remove('pl-wf-hit'); });
      if (!s) return;
      say('상태: ' + s.name, (s.when ? '언제 ' + s.when + '. ' : '') + (s.show ? '보이는 것 ' + s.show : ''));
      (s.els || []).forEach(function (i) {
        var el = wf.querySelector('[data-wf-el="' + i + '"]'); if (el) el.classList.add('pl-wf-hit');
      });
      (s.statuses || []).forEach(function (st) {
        [].slice.call(wf.querySelectorAll('.pl-wf-bar[data-wf-status]')).forEach(function (bar) {
          if (bar.getAttribute('data-wf-status') === st) bar.classList.add('pl-wf-hit');
        });
      });
    }
    wf.addEventListener('click', function (e) {
      var sb = e.target.closest('[data-wf-state]');
      if (sb) { state(Number(sb.getAttribute('data-wf-state'))); return; }
      var el = e.target.closest('[data-wf-el]');
      if (!el) return;
      var i = Number(el.getAttribute('data-wf-el'));
      var src = wf.querySelector('[data-wf-info="' + i + '"]');
      if (src) info.innerHTML = src.innerHTML;
      if (e.target.closest('input')) return;     // 입력 칸은 값만 바꾼다 — 동작은 바뀐 값(change)에서 보인다
      var act = (data.actions || []).filter(function (a) { return (a.els || []).indexOf(i) >= 0; })[0];
      if (act) {
        if (act.state >= 0) state(act.state);
        say('동작: ' + act.what, act.result);
      }
    });
    [].slice.call(wf.querySelectorAll('.pl-wf-date')).forEach(function (d) {
      d.addEventListener('change', function () {
        say('날짜를 바꿨다', (d.value || '') + ' — 예시 데이터는 날짜와 상관없이 같다. 실제 값은 서버가 정한다');
      });
    });
  }
  document.addEventListener('DOMContentLoaded', function () {
    menu();
    draw();
    [].slice.call(document.querySelectorAll('.pl-wf')).forEach(wireframe);
  });
})();

// 와이어프레임을 작은 화면 폭으로 본다 — 좁은 폭에서 요소가 어떤 순서로 쌓이는지 보는 모의 보기다 (스펙 0114)
document.querySelectorAll('[data-wf-narrow]').forEach(function (b) {
  b.addEventListener('click', function () {
    var wf = b.closest('.pl-wf');
    var on = !wf.classList.contains('pl-wf--narrow');
    wf.classList.toggle('pl-wf--narrow', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
});

// 검토 번호 오버레이와 설명 패널 (스펙 0124·0125) — 번호는 와이어프레임 위의 별도 층이고 서비스 요소의 배치를 바꾸지 않는다.
// 번호는 data-lo-note·data-lo-sub 가 달린 대상의 테두리·모서리나 이름 글자 바로 옆에 붙는다(스펙 0128). 대상에서 떨어진
// 여백으로 옮기거나 선으로 잇지 않는다. 대상 자신의 테두리와 빈 모서리는 덮어도 되고, 글자·제안 이름표·다른 요소·다른 번호는
// 피한다. 붙일 자리가 모두 막히면 고른 번호를 앞세우고, 고르지 않은 하위 번호는 숨긴다(설명에서 고르면 다시 붙는다)
(function () {
  var SIZE = 22, BITE = 5;   // BITE: 번호가 대상 테두리 안으로 들어가는 깊이 — 붙어 보이되 안쪽 글자에 닿지 않는 만큼
  var CTRL = '.lo-btn,.lo-box,.lo-link,.lo-check,.lo-item,.lo-tt-block,.lo-menu span,.lo-tabs span';
  function rel(r, sr) { return { l: r.left - sr.left, t: r.top - sr.top, r: r.right - sr.left, b: r.bottom - sr.top }; }
  function area(a, b) {
    return Math.max(0, Math.min(a.r, b.r) - Math.max(a.l, b.l)) * Math.max(0, Math.min(a.b, b.b) - Math.max(a.t, b.t));
  }
  function at(x, y, w, h) { return { x: x, y: y, l: x - w / 2, t: y - h / 2, r: x + w / 2, b: y + h / 2 }; }
  // 대상에 붙는 자리 — 같은 종류의 요소는 같은 순서로 본다. 입력은 이름 글자 옆, 영역은 제목 옆이 먼저고, 그다음은
  // 오른쪽 위부터 네 모서리(모서리 위, 위 테두리, 옆 테두리), 마지막이 옆 테두리 가운데다
  // 글자의 끝 — 블록 폭이 넓어도 마지막 줄 글자가 끝나는 곳
  function textEnd(node, sr) {
    var rg = document.createRange(); rg.selectNodeContents(node);
    var rs = [].slice.call(rg.getClientRects()).filter(function (r) { return r.width > 0; });
    return rs.length ? rel(rs[rs.length - 1], sr) : rel(node.getBoundingClientRect(), sr);
  }
  function spots(el, R, w, h, sr) {
    // 테두리 안으로 들어가는 깊이는 낮은 요소(작은 버튼)일수록 줄인다
    var out = [], k = Math.min(BITE, Math.max(2, (R.b - R.t) / 8)), mid = (R.t + R.b) / 2;
    // 테두리가 없는 글자 요소와 글자만 든 표 칸은 글자 끝 바로 옆, 입력은 이름 글자 옆, 영역은 제목 옆이 먼저다
    var text = el.matches('.lo-title,.lo-subtitle,.lo-text,.lo-msg,.lo-label') || (el.matches('td,th') && !el.querySelector(CTRL));
    var head = text ? el : el.querySelector(':scope > .lo-label, :scope > .lo-title, :scope > .lo-subtitle');
    if (head) {
      var H = textEnd(head, sr);
      out.push(at(H.r + w / 2 + 2, (H.t + H.b) / 2, w, h));
    }
    [[R.r, R.t, -1, -1], [R.l, R.t, 1, -1], [R.r, R.b, -1, 1], [R.l, R.b, 1, 1]].forEach(function (c) {
      var x = c[0], y = c[1], ix = c[2], iy = c[3];   // ix·iy: 대상 안쪽 방향
      out.push(at(x, y, w, h));
      out.push(at(x + ix * w / 2, y - iy * (h / 2 - k), w, h));
      out.push(at(x - ix * (w / 2 - k), y + iy * h / 2, w, h));
    });
    out.push(at(R.r + w / 2 - k, mid, w, h), at(R.l - w / 2 + k, mid, w, h));
    return out;
  }
  // 가리면 안 되는 것: 글자 줄, 제안 이름표(가상 요소라 따로 잰다)
  function inks(screen, layer, sr) {
    var out = [], walk = document.createTreeWalker(screen, NodeFilter.SHOW_TEXT);
    for (var t = walk.nextNode(); t; t = walk.nextNode()) {
      if (!t.textContent.trim() || t.parentElement.closest('.lo-overlay')) continue;
      var rg = document.createRange(); rg.selectNodeContents(t);
      [].slice.call(rg.getClientRects()).forEach(function (r) {
        if (r.width <= 0) return;
        var q = rel(r, sr), pad = (q.b - q.t) * 0.15;   // 줄 상자의 위아래 여유는 글자가 아니다
        out.push({ l: q.l, r: q.r, t: q.t + pad, b: q.b - pad });
      });
    }
    screen.querySelectorAll('[data-lo-proposal]').forEach(function (el) {
      var s = document.createElement('span'), R = rel(el.getBoundingClientRect(), sr);
      s.className = 'lo-ptag'; s.style.position = 'absolute'; s.style.visibility = 'hidden';
      s.textContent = '제안 ' + el.getAttribute('data-lo-proposal'); layer.appendChild(s);
      out.push({ l: R.l + 6, t: R.t - 16, r: R.l + 6 + s.offsetWidth, b: R.t - 16 + s.offsetHeight });
      s.remove();
    });
    return out;
  }
  // 대상이 스크롤 영역 안이면 번호도 그 보이는 범위 안에만 둔다
  function clip(el, screen, sr) {
    var c = null;
    for (var p = el.parentElement; p && p !== screen; p = p.parentElement) {
      var cs = getComputedStyle(p);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      var q = rel(p.getBoundingClientRect(), sr);
      c = c ? { l: Math.max(c.l, q.l), t: Math.max(c.t, q.t), r: Math.min(c.r, q.r), b: Math.min(c.b, q.b) } : q;
    }
    return c;
  }
  // 대상이 보이지 않으면(크기 0, 접힘, 안쪽 스크롤 밖) 번호를 숨긴다
  function hidden(el, screen) {
    var r = el.getBoundingClientRect();
    if (!el.getClientRects().length || r.width <= 0 || r.height <= 0) return true;
    for (var p = el.parentElement; p && p !== screen; p = p.parentElement) {
      var cs = getComputedStyle(p);
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        var q = p.getBoundingClientRect();
        if (r.right <= q.left + 2 || r.left >= q.right - 2 || r.bottom <= q.top + 2 || r.top >= q.bottom - 2) return true;
      }
    }
    return false;
  }
  function beside(review) {
    var c = review.querySelector('.lo-canvas'), p = review.querySelector('.lo-panel');
    return c && p && p.getBoundingClientRect().left >= c.getBoundingClientRect().right - 1;
  }
  function place(review) {
    var screen = review.querySelector('.lo-screen'), layer = review.querySelector('.lo-overlay');
    if (!screen || !layer) return;
    // 좌표의 원점은 번호 층이다. 틀의 테두리 안쪽이라 틀 바깥 상자에서 재면 테두리만큼 어긋난다
    var sr = layer.getBoundingClientRect(), W = sr.width, H = sr.height;
    var ink = inks(screen, layer, sr), ctrls = [];
    screen.querySelectorAll(CTRL).forEach(function (el) {
      if (!el.closest('.lo-overlay') && !hidden(el, screen)) ctrls.push({ el: el, box: rel(el.getBoundingClientRect(), sr) });
    });
    var marks = review._marks || (review._marks = {}), placed = [], seen = {};
    // 그룹 번호는 늘 보이고, 하위 번호(3-1)는 그 그룹을 골랐을 때만 보인다 — 화면에 번호가 지나치게 늘지 않게.
    // 자리는 고른 번호, 그룹 번호, 하위 번호 차례로 잡는다
    var open = review.dataset.group || '', sel = review.dataset.sel || '', todo = [];
    screen.querySelectorAll('[data-lo-note], [data-lo-sub]').forEach(function (el) {
      var sub = el.hasAttribute('data-lo-sub'), n = el.getAttribute(sub ? 'data-lo-sub' : 'data-lo-note');
      if (sub && n.split('-')[0] !== open) return;
      todo.push({ el: el, sub: sub, n: n, rank: n === sel ? 0 : sub ? 2 : 1 });
    });
    todo.sort(function (a, b) { return a.rank - b.rank; });
    todo.forEach(function (it) {
      var el = it.el, sub = it.sub, n = it.n;
      if (seen[n]) return;
      var b = marks[n];
      seen[n] = true;
      if (!b) {
        b = marks[n] = document.createElement('button');
        b.type = 'button'; b.className = sub ? 'lo-mark lo-mark--sub' : 'lo-mark'; b.textContent = n; b.dataset.n = n;
        b.setAttribute('aria-label', '검토 번호 ' + n + ' 설명 보기');
        b.addEventListener('click', function () { select(review, review.dataset.sel === n ? '' : n, b); });
        layer.appendChild(b);
      }
      b.setAttribute('aria-pressed', review.dataset.sel === n ? 'true' : 'false');
      if (hidden(el, screen)) { b.hidden = true; return; }
      b.hidden = false;
      // 번호의 실제 크기로 잰다 — 하위 번호는 그룹 번호보다 넓다
      var w = b.offsetWidth || SIZE, h = b.offsetHeight || SIZE, R = rel(el.getBoundingClientRect(), sr), C = clip(el, screen, sr);
      // 영역의 안쪽 조작 요소는 다른 요소다. 버튼·입력처럼 대상이 곧 요소면 그 안쪽은 대상의 일부다
      var whole = el.matches(CTRL + ',.lo-field');
      var best = null, bestCost = Infinity, bestMarks = 0;
      spots(el, R, w, h, sr).forEach(function (c, i) {
        if (c.l < -w / 2 || c.r > W + w / 2 || c.t < -h / 2 || c.b > H + h / 2) return;
        // 스크롤 영역 가장자리의 대상은 번호가 경계에 걸칠 수 있다. 번호 반 개보다 밖으로는 나가지 않는다
        if (C && (c.x < C.l - w / 2 || c.x > C.r + w / 2 || c.y < C.t - h / 2 || c.y > C.b + h / 2)) return;
        var onMarks = 0, cost = i * 0.5;
        placed.forEach(function (p) { onMarks += area(p, c); });
        ink.forEach(function (q) { cost += 6 * area(q, c); });
        ctrls.forEach(function (s) {
          if (s.el === el || s.el.contains(el) || (whole && el.contains(s.el))) return;
          cost += 2 * area(s.box, c);
        });
        cost += 1000 * onMarks;
        if (cost < bestCost) { best = c; bestCost = cost; bestMarks = onMarks; }
      });
      // 고르지 않은 하위 번호가 다른 번호·글자를 덮을 수밖에 없으면 숨긴다. 그 하위 설명을 고르면 맨 먼저 자리를 잡는다
      if (!best || (sub && n !== sel && (bestMarks > 0 || bestCost > w * h * 0.6))) { b.hidden = true; return; }
      placed.push(best);
      b.style.left = best.x + 'px'; b.style.top = best.y + 'px';
    });
    Object.keys(marks).forEach(function (n) { if (!seen[n]) { marks[n].remove(); delete marks[n]; } });
    outline(review);
  }
  function outline(review) {
    var screen = review.querySelector('.lo-screen'), layer = review.querySelector('.lo-overlay');
    if (!screen || !layer) return;
    layer.querySelectorAll('.lo-target').forEach(function (e) { e.remove(); });
    var n = review.dataset.sel;
    if (!n) return;
    var sr = layer.getBoundingClientRect();
    screen.querySelectorAll('[data-lo-note="' + n + '"], [data-lo-sub="' + n + '"]').forEach(function (el) {
      if (hidden(el, screen)) return;
      var r = el.getBoundingClientRect(), box = document.createElement('div');
      box.className = 'lo-target';
      box.style.left = (r.left - sr.left - 3) + 'px'; box.style.top = (r.top - sr.top - 3) + 'px';
      box.style.width = (r.width + 6) + 'px'; box.style.height = (r.height + 6) + 'px';
      layer.insertBefore(box, layer.firstChild);
    });
  }
  function closePop(review) { var p = review.querySelector('.lo-pop'); if (p) p.remove(); }
  function pop(review, n, mark) {
    closePop(review);
    var li = review.querySelector('.lo-pi[data-n="' + n + '"]'), layer = review.querySelector('.lo-overlay');
    if (!li || !mark) return;
    var head = li.querySelector('.lo-ph'), body = li.querySelector('.lo-pt');
    var p = document.createElement('div'), W = review.querySelector('.lo-screen').getBoundingClientRect().width;
    p.className = 'lo-pop'; p.setAttribute('role', 'note');
    p.innerHTML = '<button type="button" class="lo-pop-close">닫기</button><b>' + n + '</b> ' +
      (head ? head.innerHTML : '') + (body ? body.innerHTML : '');
    p.querySelector('.lo-pop-close').addEventListener('click', function () { closePop(review); mark.focus(); });
    p.style.left = Math.max(0, Math.min(parseFloat(mark.style.left) - 20, W - 260)) + 'px';
    p.style.top = (parseFloat(mark.style.top) + SIZE / 2 + 4) + 'px';
    layer.appendChild(p);
  }
  // 패널 위 한 줄 — 지금 고른 요소를 이름으로 알리고 선택을 풀 단추를 둔다 (스펙 0133)
  function say(review, n) {
    var now = review.querySelector('.lo-pnow');
    if (!now) return;
    var li = n && review.querySelector('.lo-pi[data-n="' + n + '"]');
    if (!li) { now.textContent = '번호나 항목을 고르면 그 요소의 자세한 설명이 열린다.'; return; }
    var name = li.querySelector('.lo-pname');
    now.innerHTML = '';
    var b = document.createElement('b');
    b.textContent = '고른 요소: ' + n + (name ? ' ' + name.textContent : '');
    var x = document.createElement('button');
    x.type = 'button'; x.className = 'lo-punsel'; x.textContent = '선택 풀기';
    x.addEventListener('click', function () { select(review, '', null); });
    now.appendChild(b); now.appendChild(x);
  }
  function select(review, n, mark) {
    review.dataset.sel = n || '';
    var g = n ? n.split('-')[0] : '';
    // 고른 번호가 먼저 자리를 잡으므로 고를 때마다 다시 놓는다
    review.dataset.group = g; place(review);
    review.querySelectorAll('.lo-pi').forEach(function (li) { li.classList.toggle('lo-open', !!g && li.dataset.n === g); });
    review.querySelectorAll('.lo-mark').forEach(function (e) {
      e.setAttribute('aria-pressed', e.dataset.n === n ? 'true' : 'false');
    });
    review.querySelectorAll('.lo-pi').forEach(function (li) {
      var on = li.dataset.n === n, b = li.querySelector('.lo-psel');
      li.classList.toggle('lo-on', on);
      if (b) b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    outline(review);
    closePop(review);
    say(review, n);
    if (!n) return;
    var item = review.querySelector('.lo-pi[data-n="' + n + '"]'), panel = review.querySelector('.lo-panel');
    if (mark) {
      // 번호를 눌렀다 — 패널이 옆이면 패널 안에서 그 설명으로 옮기고, 아래로 내려갔으면 번호 옆에 설명을 띄운다
      if (beside(review)) {
        if (item && panel.scrollHeight > panel.clientHeight) {
          var top = item.offsetTop - panel.offsetTop;
          if (top < panel.scrollTop || top + item.offsetHeight > panel.scrollTop + panel.clientHeight) panel.scrollTop = top - 8;
        }
      } else {
        pop(review, n, mark);
      }
    } else {
      // 설명을 눌렀다 — 대상이 화면 밖이면 보이는 곳으로 옮긴다. 포커스는 설명에 남는다
      var tgt = review.querySelector('.lo-screen [data-lo-note="' + n + '"], .lo-screen [data-lo-sub="' + n + '"]');
      if (tgt) {
        var r = tgt.getBoundingClientRect();
        if (r.bottom < 0 || r.top > window.innerHeight) tgt.scrollIntoView({ block: 'center', inline: 'nearest' });
        var sc = tgt.closest('.lo-tt-scroll, .lo-a-scroll, .lo-canvas');
        if (sc) {
          var q = sc.getBoundingClientRect();
          if (r.left < q.left || r.right > q.right) sc.scrollLeft += r.left - q.left - 16;
        }
      }
    }
  }
  function init(review) {
    // 설명은 단추로 고른다. Enter·Space 는 단추의 기본 동작이라 따로 막지 않는다. 근거 펼치기(details)는 단추 밖이라
    // 키 입력이 서로 간섭하지 않는다. 항목의 빈 곳을 마우스로 눌러도 고르되, 안쪽의 조작 요소를 누른 것은 그 요소에 맡긴다
    review.querySelectorAll('.lo-pi').forEach(function (item) {
      var n = item.dataset.n, b = item.querySelector('.lo-psel');
      function toggle() { select(review, review.dataset.sel === n ? '' : n, null); }
      if (b) b.addEventListener('click', toggle);
      item.addEventListener('click', function (e) {
        // 하위 설명 안을 누른 것은 하위 설명이 처리한다
        if (e.target.closest('.lo-pi') !== item) return;
        if (e.target.closest('button, a, summary, details, input, select, textarea')) return;
        toggle();
      });
    });
    review.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && review.querySelector('.lo-pop')) {
        var m = review._marks && review._marks[review.dataset.sel]; closePop(review); if (m) m.focus();
      }
    });
    review.classList.add('lo-js');
    // 사용 흐름의 번호 단추에서 고른다 — 패널이 옆에 있으면 패널 안에서 그 설명으로 옮긴다
    review.addEventListener('lo-select', function (e) {
      select(review, e.detail, null);
      var item = review.querySelector('.lo-pi[data-n="' + e.detail + '"]'), panel = review.querySelector('.lo-panel');
      if (item && panel && beside(review)) panel.scrollTop += item.getBoundingClientRect().top - panel.getBoundingClientRect().top - 48;
    });
    var all = review.querySelector('.lo-all');
    if (all) all.addEventListener('change', function () { review.classList.toggle('lo-pall', all.checked); place(review); });
    var t = review.querySelector('.lo-toggle');
    if (t) t.addEventListener('change', function () {
      review.classList.toggle('lo-marks-off', !t.checked); closePop(review);
    });
    review.querySelectorAll('.lo-widths button').forEach(function (b) {
      b.addEventListener('click', function () {
        review.querySelector('.lo-screen').style.width = b.dataset.w + 'px';
        review.querySelectorAll('.lo-widths button').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      });
    });
    review.querySelectorAll('.lo-tt[data-lo-scroll-x]').forEach(function (tt) {
      var sc = tt.querySelector('.lo-tt-scroll'); if (sc) sc.scrollLeft = +tt.dataset.loScrollX;
    });
    place(review);
    if (window.ResizeObserver) new ResizeObserver(function () { place(review); }).observe(review.querySelector('.lo-screen'));
  }
  var reviews = document.querySelectorAll('.lo-review');
  if (!reviews.length) return;
  var pending = null;
  function all() {
    if (pending) return;
    pending = requestAnimationFrame(function () { pending = null; reviews.forEach(place); });
  }
  reviews.forEach(init);
  window.addEventListener('resize', all);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(all);
  document.addEventListener('toggle', all, true);
  // 안쪽 스크롤(시간표·긴 목록·틀)을 넘기면 그 와이어프레임의 번호를 다시 놓는다
  document.addEventListener('scroll', function (e) {
    var rv = e.target && e.target.closest && e.target.closest('.lo-review');
    if (rv) place(rv);
  }, true);

  // 검토 모드 — 목차를 접어 와이어프레임과 설명을 나란히 둔다. 고른 값은 이 브라우저에만 남는다
  var doc = document.querySelector('.pl-doc');
  if (!doc || !document.querySelector('.dd-nav')) return;
  var bar = document.createElement('div'), btn = document.createElement('button'), root = document.documentElement;
  bar.className = 'lo-reviewbar'; btn.type = 'button';
  function label() {
    var wide = root.classList.contains('lo-wide');
    btn.textContent = wide ? '목차 펼치기' : '목차 접기';
    btn.setAttribute('aria-pressed', wide ? 'true' : 'false');
  }
  function setWide(on, save) {
    root.classList.toggle('lo-wide', on); label(); all();
    if (save) { try { localStorage.setItem('lo-wide', on ? '1' : '0'); } catch (e) { /* 저장할 수 없으면 이번 화면에만 적용한다 */ } }
  }
  btn.addEventListener('click', function () { setWide(!root.classList.contains('lo-wide'), true); });
  bar.appendChild(btn);
  doc.insertBefore(bar, doc.firstChild);
  var pref = null;
  try { pref = localStorage.getItem('lo-wide'); } catch (e) { pref = null; }
  if (pref === '1') setWide(true, false);
  else if (pref === null && window.innerWidth > 900) {
    // 정하지 않았으면, 목차 때문에 설명이 아래로 밀린 경우에만 접는다
    var first = document.querySelector('.lo-review--pc') || reviews[0];
    if (!beside(first)) { setWide(true, false); if (!beside(first)) setWide(false, false); }
  }
  label();
})();

// 기본 화면 — 기기 단추로 기본 와이어프레임 하나와 그 설명을 고른다 (스펙 0132 · 0133)
// 스크립트가 없으면 두 기기가 차례로 보인다. 고른 기기는 aria-pressed 로 알린다. 사용 흐름의 번호 단추(.pl-cref)를 누르면
// 보이는 기본 화면에서 그 요소를 고르고 화면을 그리로 옮긴다
(function () {
  'use strict';
  [].slice.call(document.querySelectorAll('[data-lo-viewer]')).forEach(function (v) {
    var devs = [].slice.call(v.querySelectorAll('.lo-vdev button'));
    var panes = [].slice.call(v.querySelectorAll('.lo-vpane'));
    if (!panes.length) return;
    var cur = panes[0].getAttribute('data-device');
    function show() {
      panes.forEach(function (p) { p.hidden = p.getAttribute('data-device') !== cur; });
      devs.forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-device') === cur ? 'true' : 'false'); });
      v.setAttribute('data-shown', '기본:' + cur);
      window.dispatchEvent(new Event('resize'));
    }
    devs.forEach(function (b) { b.addEventListener('click', function () { cur = b.getAttribute('data-device'); show(); }); });
    v.classList.add('lo-viewer--js');
    show();
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.pl-cref');
    if (!b) return;
    var pane = [].slice.call(document.querySelectorAll('[data-lo-viewer] .lo-vpane')).filter(function (p) { return !p.hidden; })[0];
    var review = pane && pane.querySelector('.lo-review');
    if (!review) return;
    review.dispatchEvent(new CustomEvent('lo-select', { detail: b.getAttribute('data-n') }));
    review.scrollIntoView({ block: 'start', behavior: 'smooth' });
  });
})();
