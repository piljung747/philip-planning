// 개발 산출물 공통 동작 — 검색·필터·펼치기·복사·테마·인쇄. 서버 없이 file:// 로 열린다 (ADR 0081)
(function () {
  'use strict';
  var root = document.documentElement;
  try {
    var saved = localStorage.getItem('dd-theme');
    if (saved) root.setAttribute('data-theme', saved);
  } catch (e) { /* 저장소를 막은 브라우저에서도 렌더는 된다 */ }

  function $(sel, el) { return (el || document).querySelector(sel); }
  function $$(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }

  // 페이지 나누기 — [data-pager] 목록은 검색·필터를 통과한 행 중 한 페이지 분량만 보인다 (스펙 0055)
  var pageNo = 0;

  function applyFilter(keepPage) {
    var q = ($('#dd-q') || {}).value || '';
    q = q.trim().toLowerCase();
    var selects = $$('select[data-filter]');
    var shown = 0, total = 0, matched = [];
    $$('[data-row]').forEach(function (row) {
      total++;
      var ok = !q || (row.getAttribute('data-search') || row.textContent).toLowerCase().indexOf(q) >= 0;
      selects.forEach(function (s) {
        var v = s.value;
        if (ok && v) {
          var have = (row.getAttribute('data-' + s.getAttribute('data-filter')) || '').split(' ');
          ok = have.indexOf(v) >= 0;
        }
      });
      row.classList.toggle('hidden', !ok);
      if (ok) { shown++; matched.push(row); }
    });
    var list = $('[data-pager]');
    if (list) {
      if (keepPage !== true) pageNo = 0;
      paginate(list, matched);
    }
    var c = $('#dd-count');
    if (c) c.textContent = shown + ' / ' + total;
    try {
      var u = new URL(location.href);
      if (q) u.searchParams.set('q', q); else u.searchParams.delete('q');
      history.replaceState(null, '', u);
    } catch (e) { /* file:// 에서 막히면 주소 동기화만 건너뛴다 */ }
  }

  function paginate(list, matched) {
    var size = parseInt(list.getAttribute('data-pager'), 10) || 20;
    var pages = Math.max(1, Math.ceil(matched.length / size));
    if (pageNo >= pages) pageNo = pages - 1;
    var from = pageNo * size, to = from + size;
    matched.forEach(function (row, i) { row.classList.toggle('paged-out', i < from || i >= to); });
    var nav = $('#dd-pager');
    if (!nav) return;
    nav.innerHTML = '';
    if (pages <= 1) return;
    function btn(label, target, cur) {
      var b = document.createElement('button');
      b.type = 'button'; b.textContent = label;
      if (cur) b.setAttribute('aria-current', 'page');
      b.disabled = target < 0 || target >= pages;
      b.addEventListener('click', function () { pageNo = target; applyFilter(true); list.scrollIntoView(); });
      nav.appendChild(b);
    }
    btn('이전', pageNo - 1);
    for (var p = 0; p < pages; p++) {
      if (p === 0 || p === pages - 1 || Math.abs(p - pageNo) <= 2) btn(String(p + 1), p, p === pageNo);
      else if (Math.abs(p - pageNo) === 3) { var s = document.createElement('span'); s.textContent = '…'; nav.appendChild(s); }
    }
    btn('다음', pageNo + 1);
    var info = document.createElement('span');
    info.className = 'sub';
    info.textContent = matched.length + '건 중 ' + (from + 1) + '–' + Math.min(to, matched.length);
    nav.appendChild(info);
  }

  // 해시가 다른 페이지의 행을 가리키면 그 페이지로 넘긴다
  function showRow(target) {
    var list = $('[data-pager]');
    if (!list || !list.contains(target) || !target.classList.contains('paged-out')) return;
    var size = parseInt(list.getAttribute('data-pager'), 10) || 20;
    var matched = $$('[data-row]', list).filter(function (r) { return !r.classList.contains('hidden'); });
    var i = matched.indexOf(target);
    if (i < 0) { $$('select[data-filter]').forEach(function (s) { s.value = ''; }); var q = $('#dd-q'); if (q) q.value = ''; applyFilter(); matched = $$('[data-row]', list); i = matched.indexOf(target); }
    pageNo = Math.floor(i / size);
    applyFilter(true);
  }

  // 개발자 상세는 처음 펼칠 때 그린다 — 오류가 많아도 첫 화면이 가볍다
  document.addEventListener('toggle', function (e) {
    var d = e.target;
    if (!d.open || !d.hasAttribute || !d.hasAttribute('data-lazy')) return;
    var t = d.querySelector(':scope > template');
    if (t) { d.appendChild(t.content.cloneNode(true)); t.remove(); }
    d.removeAttribute('data-lazy');
  }, true);

  document.addEventListener('DOMContentLoaded', function () {
    var q = $('#dd-q');
    if (q) {
      try { var init = new URL(location.href).searchParams.get('q'); if (init) q.value = init; } catch (e) {}
      q.addEventListener('input', function () { applyFilter(); });
    }
    $$('select[data-filter]').forEach(function (s) { s.addEventListener('change', function () { applyFilter(); }); });
    if (q || $$('select[data-filter]').length) applyFilter();

    // 용어사전 정렬 — 행의 data-ko(표준 용어)·data-en(첫 식별자)로 표 본문을 다시 놓는다
    $$('[data-sort]').forEach(function (b) {
      b.addEventListener('click', function () {
        var key = b.getAttribute('data-sort');
        var body = $('[data-sortable]') || $('#terms tbody');
        if (!body) return;
        var rows = $$('[data-row]', body);
        rows.sort(function (x, y) {
          return (x.getAttribute('data-' + key) || '').localeCompare(y.getAttribute('data-' + key) || '', key === 'ko' ? 'ko' : 'en');
        });
        rows.forEach(function (r) { body.appendChild(r); });
        $$('[data-sort]').forEach(function (o) { o.setAttribute('aria-pressed', String(o === b)); });
        if ($('[data-pager]')) applyFilter();
      });
    });

    // 응답 예시 탭 — 같은 묶음(data-tabs)의 버튼과 바로 뒤 패널들만 바꾼다
    document.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('[data-tabs] [data-tab]');
      if (!b) return;
      var group = b.closest('[data-tabs]');
      var want = b.getAttribute('data-tab');
      group.querySelectorAll('[data-tab]').forEach(function (x) { x.setAttribute('aria-selected', String(x === b)); });
      for (var p = group.nextElementSibling; p && p.hasAttribute('data-panel'); p = p.nextElementSibling) {
        p.hidden = p.getAttribute('data-panel') !== want;
      }
    });

    var t = $('#dd-theme');
    if (t) t.addEventListener('click', function () {
      var dark = root.getAttribute('data-theme') === 'dark' ||
        (!root.getAttribute('data-theme') && matchMedia('(prefers-color-scheme: dark)').matches);
      var next = dark ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      try { localStorage.setItem('dd-theme', next); } catch (e) {}
      document.dispatchEvent(new CustomEvent('dd-theme'));
    });
    var ex = $('#dd-expand');
    if (ex) ex.addEventListener('click', function () {
      var open = ex.getAttribute('aria-pressed') !== 'true';
      $$('details.item').forEach(function (d) { if (!d.classList.contains('hidden')) d.open = open; });
      ex.setAttribute('aria-pressed', open ? 'true' : 'false');
      ex.textContent = open ? '모두 접기' : '모두 펼치기';
    });

    // 맨 위로 — 한 화면 넘게 내려가면 오른쪽 아래에 나타난다
    var top = $('#dd-top');
    if (top) {
      var syncTop = function () { top.hidden = window.scrollY < window.innerHeight; };
      window.addEventListener('scroll', syncTop, { passive: true });
      window.addEventListener('resize', syncTop);
      syncTop();
      top.addEventListener('click', function () {
        var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        window.scrollTo({ top: 0, behavior: calm ? 'auto' : 'smooth' });
        var brand = $('.dd-header .brand');
        if (brand) brand.focus({ preventScroll: true });
      });
    }

    document.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('button.copy');
      if (!b) return;
      var src = document.getElementById(b.getAttribute('data-copy'));
      if (!src) return;
      var text = src.textContent;
      var done = function () { var o = b.textContent; b.textContent = '복사됨'; setTimeout(function () { b.textContent = o; }, 1200); };
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, fallback);
      else fallback();
      function fallback() {
        var ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); done(); } catch (err) {} document.body.removeChild(ta);
      }
    });

    var hash = decodeURIComponent(location.hash.slice(1));
    if (hash) {
      var target = document.getElementById(hash);
      if (target) showRow(target);
      if (target && target.tagName === 'DETAILS') { target.open = true; target.scrollIntoView(); }
    }
  });
  window.addEventListener('hashchange', function () {
    var target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (target) showRow(target);
    if (target && target.tagName === 'DETAILS') { target.open = true; target.scrollIntoView(); }
  });
  // ── 전체 검색 — 머리 가운데 검색창에서 Enter 를 누르면 검색 전용 페이지(search.html?q=…)로 가고,
  // 그 페이지에서 결과를 메뉴(산출물)별 접이식 묶음으로 그린다. 색인(assets/search-index.js)은 dev-docs build 가
  // 렌더된 HTML 에서 만든다. file:// 에서도 읽히도록 fetch 대신 script 로 싣는다.
  var SELF = document.currentScript && document.currentScript.src;
  var BASE = SELF ? SELF.replace(/assets\/docs\.js(?:[?#].*)?$/, '') : '';
  var GS_FIRST = 5, GS_MORE = 20;

  function gsEsc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // 검색어 낱말을 <mark> 로 감싼다 — 이스케이프한 뒤 감싸므로 산출물 글이 HTML 로 해석되지 않는다
  function gsMark(text, terms) {
    var s = String(text || '');
    if (!terms.length || !s) return gsEsc(s);
    var low = s.toLowerCase(), hits = [];
    terms.forEach(function (t) {
      for (var i = low.indexOf(t); i >= 0; i = low.indexOf(t, i + t.length)) hits.push([i, i + t.length]);
    });
    if (!hits.length) return gsEsc(s);
    hits.sort(function (a, b) { return a[0] - b[0] || b[1] - a[1]; });
    var out = '', at = 0;
    hits.forEach(function (h) {
      if (h[0] < at) return;
      out += gsEsc(s.slice(at, h[0])) + '<mark>' + gsEsc(s.slice(h[0], h[1])) + '</mark>';
      at = h[1];
    });
    return out + gsEsc(s.slice(at));
  }

  var gsIndex = null, gsLoading = null;
  function gsLoad(done) {
    if (gsIndex) return done(gsIndex);
    if (window.DD_SEARCH_INDEX) { gsPrepare(window.DD_SEARCH_INDEX); return done(gsIndex); }
    if (!gsLoading) {
      gsLoading = [];
      var s = document.createElement('script');
      s.src = BASE + 'assets/search-index.js';
      s.onload = function () {
        if (window.DD_SEARCH_INDEX) gsPrepare(window.DD_SEARCH_INDEX);
        var q = gsLoading; gsLoading = null; q.forEach(function (f) { f(gsIndex); });
      };
      s.onerror = function () { var q = gsLoading; gsLoading = null; q.forEach(function (f) { f(null); }); };
      document.head.appendChild(s);
    }
    gsLoading.push(done);
  }

  function gsPrepare(raw) {
    gsIndex = {
      groups: raw.groups || [],
      items: (raw.items || []).map(function (r, i) {
        var badges = r[4] || [];
        return { g: r[0], href: r[1], title: r[2] || '', sub: r[3] || '', badges: badges, snippet: r[5] || '', i: i,
                 tl: (r[2] || '').toLowerCase(), sl: (r[3] || '').toLowerCase(),
                 all: [r[2], r[3], badges.join(' '), r[5], r[6]].join(' ').toLowerCase() };
      })
    };
  }

  // 낱말이 모두 들어 있어야 맞는다. 제목이 검색어와 같거나 검색어로 시작하면 위로, 제목·경로에 든 낱말이 많을수록 위로 둔다
  function gsSearch(index, q) {
    var ql = q.toLowerCase(), terms = ql.split(/\s+/).filter(Boolean);
    var hits = [];
    index.items.forEach(function (it) {
      for (var k = 0; k < terms.length; k++) if (it.all.indexOf(terms[k]) < 0) return;
      var score = 0;
      if (it.tl === ql || it.sl === ql) score += 100;
      else if (it.tl.indexOf(ql) === 0) score += 60;
      else if (it.tl.indexOf(ql) >= 0 || it.sl.indexOf(ql) >= 0) score += 40;
      terms.forEach(function (t) { if (it.tl.indexOf(t) >= 0) score += 10; else if (it.sl.indexOf(t) >= 0) score += 5; });
      hits.push({ it: it, score: score });
    });
    hits.sort(function (a, b) { return b.score - a.score || a.it.i - b.it.i; });
    return { terms: terms, hits: hits };
  }

  function gsCard(it, terms) {
    return '<a class="gs-item" href="' + gsEsc(BASE + it.href) + '">' +
      '<span class="gs-title">' + gsMark(it.title, terms) + '</span>' +
      (it.sub ? '<span class="gs-sub mono">' + gsMark(it.sub, terms) + '</span>' : '') +
      (it.badges.length ? '<span class="gs-badges">' + it.badges.map(function (b) { return '<span class="badge' + (/^(GET|POST|PUT|PATCH|DELETE)$/.test(b) ? ' m-' + b : '') + '">' + gsEsc(b) + '</span>'; }).join('') + '</span>' : '') +
      (it.snippet ? '<span class="gs-snippet">' + gsMark(it.snippet, terms) + '</span>' : '') +
      '</a>';
  }

  function gsRender(box, index, q) {
    var res = gsSearch(index, q);
    var byGroup = {};
    res.hits.forEach(function (h) { (byGroup[h.it.g] = byGroup[h.it.g] || []).push(h.it); });
    var groups = index.groups.filter(function (g) { return byGroup[g.key]; });
    var head = '<p class="gs-head">\'<b>' + gsEsc(q) + '</b>\' 검색 결과 ' + res.hits.length + '건' +
      (groups.length ? ' · 메뉴 ' + groups.length + '곳' : '') + '</p>';
    if (!res.hits.length) {
      box.innerHTML = head + '<p class="gs-empty">맞는 항목이 없다. 낱말을 줄이거나 다른 표기(한글·영문·코드)로 찾아 본다.</p>';
      return;
    }
    // 묶음 순서는 결과가 많은 쪽이 아니라 좌측 메뉴 순서다. 같은 검색어면 늘 같은 자리에 같은 메뉴가 있다
    box.innerHTML = head + groups.map(function (g) {
      var list = byGroup[g.key];
      return '<details class="gs-group" open data-g="' + gsEsc(g.key) + '"><summary><span class="gs-glabel">' + gsEsc(g.label) +
        '</span><span class="gs-count">' + list.length + '</span></summary><div class="gs-list">' +
        list.slice(0, GS_FIRST).map(function (it) { return gsCard(it, res.terms); }).join('') + '</div>' +
        (list.length > GS_FIRST ? '<button type="button" class="gs-more" data-shown="' + GS_FIRST + '">더 보기 (' + (list.length - GS_FIRST) + '건 남음)</button>' : '') +
        '</details>';
    }).join('');
    box._gs = { byGroup: byGroup, terms: res.terms };
  }

  // 검색창은 엔진이 dev-docs 페이지 머리에만 그린다(action 이 search.html). 셸을 함께 쓰는 기획 문서 화면에는 없다
  function gsMount() {
    var f = $('#dd-gs');
    if (f) f.addEventListener('submit', function (e) { if (!$('#dd-gq', f).value.trim()) e.preventDefault(); });

    var box = $('#dd-search');
    if (!box) return;
    var q = '';
    try { q = (new URLSearchParams(location.search).get('q') || '').trim(); } catch (e) {}
    var input = $('#dd-gq');
    if (input) { input.value = q; if (!q) input.focus(); }
    if (!q) return;
    document.title = q + ' · ' + document.title;
    box.innerHTML = '<p class="gs-empty">색인을 읽는 중…</p>';
    gsLoad(function (index) {
      if (!index) { box.innerHTML = '<p class="gs-empty">검색 색인(assets/search-index.js)이 없다. dev-docs build 를 다시 돌리면 생긴다.</p>'; return; }
      gsRender(box, index, q);
    });
    box.addEventListener('click', function (e) {
      var more = e.target.closest('.gs-more');
      if (!more || !box._gs) return;
      var key = more.closest('.gs-group').getAttribute('data-g');
      var list = box._gs.byGroup[key], shown = parseInt(more.getAttribute('data-shown'), 10);
      var next = Math.min(list.length, shown + GS_MORE);
      more.previousElementSibling.insertAdjacentHTML('beforeend',
        list.slice(shown, next).map(function (it) { return gsCard(it, box._gs.terms); }).join(''));
      if (next >= list.length) more.remove();
      else { more.setAttribute('data-shown', String(next)); more.textContent = '더 보기 (' + (list.length - next) + '건 남음)'; }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', gsMount);
  else gsMount();

  window.addEventListener('beforeprint', function () { $$('details').forEach(function (d) { d.setAttribute('data-was', d.open ? '1' : ''); d.open = true; }); });
  window.addEventListener('afterprint', function () { $$('details').forEach(function (d) { d.open = d.getAttribute('data-was') === '1'; }); });
})();
