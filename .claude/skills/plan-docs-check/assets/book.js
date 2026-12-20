/* 기획서 한 권의 동작 — 장을 창 폭에 맞추고, 바로 가기에 지금 보는 묶음을 표시하고, 흐름도를 확대·축소한다 (스펙 0221) */
(function () {
  var W = 1920;
  var wraps = [].slice.call(document.querySelectorAll('.wrap'));

  // 장은 1920px 폭으로 그리고 창 폭에 맞춰 줄인다. 높이는 내용만큼 늘어나고 자르지 않는다
  function fit() {
    wraps.forEach(function (w) {
      var s = w.firstElementChild, k = w.clientWidth / W;
      s.style.transform = 'scale(' + k + ')';
      w.style.height = (s.offsetHeight * k) + 'px';
    });
  }
  addEventListener('resize', fit);
  addEventListener('load', fit);
  fit();

  // 바로 가기 — 지금 보고 있는 장의 묶음을 표시한다
  var links = [].slice.call(document.querySelectorAll('.quick a'));
  function current() {
    var g = '';
    wraps.forEach(function (w) {
      if (w.getBoundingClientRect().top <= 140) g = w.firstElementChild.getAttribute('data-group');
    });
    links.forEach(function (a) { a.classList.toggle('cur', a.getAttribute('data-g') === g); });
  }
  addEventListener('scroll', current, { passive: true });
  current();

  // 흐름도 — 처음 배율은 100%(그린 크기 그대로)다. 맞춤은 그림 전체를 자리 안에 넣는다. 끌어서 옮긴다
  [].slice.call(document.querySelectorAll('.flowfig')).forEach(function (f) {
    var svg = f.querySelector('svg'), box = f.querySelector('.fv'), pct = f.querySelector('.fpct');
    if (!svg || !box) return;
    var vb = svg.viewBox.baseVal, k = 1;
    function fitK() { return Math.min((box.clientWidth - 28) / vb.width, (box.clientHeight - 28) / vb.height); }
    function draw() {
      svg.style.width = (vb.width * k) + 'px';
      svg.style.height = (vb.height * k) + 'px';
      if (pct) pct.textContent = Math.round(k * 100) + '%';
      box.style.justifyItems = vb.width * k > box.clientWidth - 28 ? 'start' : 'center';
    }
    f.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-z]');
      if (!b) return;
      var a = b.getAttribute('data-z');
      if (a === 'in') k = Math.min(k * 1.25, 4);
      if (a === 'out') k = Math.max(k / 1.25, 0.2);
      if (a === 'fit') k = fitK();
      if (a === 'full') {
        if (document.fullscreenElement) document.exitFullscreen();
        else if (f.requestFullscreen) f.requestFullscreen();
        return;
      }
      draw();
    });
    document.addEventListener('fullscreenchange', function () {
      setTimeout(draw, 60);
      var b = f.querySelector('[data-z="full"]');
      if (b) b.textContent = document.fullscreenElement === f ? '전체 화면 닫기' : '전체 화면';
    });
    var d = null;
    box.addEventListener('pointerdown', function (e) {
      d = { x: e.clientX, y: e.clientY, l: box.scrollLeft, t: box.scrollTop };
      box.classList.add('drag');
      box.setPointerCapture(e.pointerId);
    });
    box.addEventListener('pointermove', function (e) {
      if (!d) return;
      var r = box.getBoundingClientRect().width / box.offsetWidth || 1;
      box.scrollLeft = d.l - (e.clientX - d.x) / r;
      box.scrollTop = d.t - (e.clientY - d.y) / r;
    });
    ['pointerup', 'pointercancel'].forEach(function (n) {
      box.addEventListener(n, function () { d = null; box.classList.remove('drag'); });
    });
    addEventListener('resize', draw);
    draw();
  });

  // ── 화면 설계 (스펙 0222) ──
  function all(root, q) { return [].slice.call(root.querySelectorAll(q)); }
  // 누른 자리의 번호 — 요소 번호가 있으면 그것(3-1)과 그 영역 번호(3), 없으면 영역 번호다
  function picked(target, frame) {
    var sub = target.closest('[data-lo-sub]'), note = target.closest('[data-lo-note]');
    if (sub && frame.contains(sub)) { var s = sub.getAttribute('data-lo-sub'); return { n: s.split('-')[0], s: s }; }
    if (note && frame.contains(note)) return { n: note.getAttribute('data-lo-note'), s: '' };
    return null;
  }
  function light(frame, n, s) {
    all(frame, '[data-lo-note]').forEach(function (e) { e.classList.toggle('on', !s && e.getAttribute('data-lo-note') === n); });
    all(frame, '[data-lo-sub]').forEach(function (e) { e.classList.toggle('on-sub', !!s && e.getAttribute('data-lo-sub') === s); });
  }
  function rowOf(slide, n, s) {
    return slide.querySelector(s ? '.t.desc tr[data-s="' + s + '"]' : '.t.desc tr[data-n="' + n + '"]:not(.sub)');
  }

  // 기본 화면 장 — 화면의 번호와 디스크립션의 줄이 서로 강조된다. 화면에서 요소 번호를 누르면 그 줄의 접힌 설명이 펼쳐진다
  all(document, '.slide.scr').forEach(function (sl) {
    var frame = sl.querySelector('.phone, .pcframe');
    if (!frame) return;
    var rows = all(sl, '.t.desc tbody tr');
    function mark(n, s, open) {
      var row = rowOf(sl, n, s);
      rows.forEach(function (r) { r.classList.toggle('on', r === row); });
      light(frame, n, s);
      var d = row && row.querySelector('details');
      if (d && open) d.open = true;
      fit();
    }
    frame.addEventListener('click', function (e) {
      var p = picked(e.target, frame);
      if (p) mark(p.n, p.s, true);
    });
    rows.forEach(function (r) {
      function go() { mark(r.getAttribute('data-n'), r.getAttribute('data-s') || '', false); }
      r.addEventListener('click', go);
      r.addEventListener('keydown', function (e) {
        if (e.target === r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); go(); }
      });
      var d = r.querySelector('details');
      if (d) d.addEventListener('toggle', fit);
    });
    // 화면 크기 — 고른 폭과 최소 높이로 다시 그린다
    var screen = frame.querySelector('.lo-screen'), sizes = all(sl, '.sizes button');
    sizes.forEach(function (b) {
      b.addEventListener('click', function () {
        sizes.forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
        screen.style.width = b.getAttribute('data-w') + 'px';
        screen.style.minHeight = b.getAttribute('data-h') + 'px';
        fit();
      });
    });
  });

  // 상태별 화면 카드 — 번호를 누르면 그 번호의 설명이 카드 안에 펼쳐지고, 같은 번호를 다시 누르면 접힌다
  all(document, '.stcard').forEach(function (card) {
    var frame = card.querySelector('.phone, .pcframe'), base = document.getElementById(card.getAttribute('data-base'));
    if (!frame || !base) return;
    frame.addEventListener('click', function (e) {
      var p = picked(e.target, frame);
      if (!p) return;
      var key = p.s || p.n, box = card.querySelector('.exp');
      if (box && box.getAttribute('data-k') === key) { box.remove(); light(frame, '', ''); fit(); return; }
      if (!box) { box = document.createElement('div'); box.className = 'exp'; frame.insertAdjacentElement('afterend', box); }
      box.setAttribute('data-k', key);
      var row = rowOf(base, p.n, p.s);
      box.innerHTML = row ? '<p>' + row.cells[0].innerHTML + row.cells[1].innerHTML + '</p>' +
        all(row.cells[2], '.tags, .dl').map(function (x) { return x.outerHTML; }).join('') : '<p>이 번호의 설명이 없다</p>';
      light(frame, p.n, p.s);
      fit();
    });
  });
})();
