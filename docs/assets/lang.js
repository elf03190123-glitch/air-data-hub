/* 언어 알약 단추 「EN · 한 · 繁 · 简」 (2026-12-11 EJ: 시장 통계 사이트와 같은 방식. 같은 날 EJ: 기본 보기는 영어, 두 번째가 한국어).
   한국어가 원문이고 영어·번체 중국어(zh-TW)·간체 중국어(zh-CN)는 Google 웹사이트 번역기로 자동 번역한다.
   고른 값은 localStorage mdLang — 시장 통계 사이트와 같은 키라(같은 github.io 주소) 두 사이트에 함께 적용된다.
   번역은 googtrans 쿠키(/ko/en 등)로 페이지를 열 때 적용된다. 한국어일 때는 Google 스크립트를 불러오지 않는다.
   중국어일 때만 html에 adh-zh-tw / adh-zh-cn 클래스를 붙이고 Noto Sans TC·SC를 본문 전체(SVG 제외)에 쓴다(시장 통계와 같은 글꼴). */
(function () {
  var KEY = 'mdLang';
  var LANGS = ['ko', 'en', 'zh-TW', 'zh-CN'];
  var ZH = { 'zh-TW': { c: 'adh-zh-tw', q: 'Noto+Sans+TC' }, 'zh-CN': { c: 'adh-zh-cn', q: 'Noto+Sans+SC' } };
  /* 기본 = 영어. 알약을 눌러 고른 값만 남는다. 기본이 한국어이던 때 저장된 'ko'는 한 번 무시한다 —
     mdLangV '2'가 있으면 새 기준에서 고른 값(시장 통계 nav.js와 같은 규칙·같은 키). */
  var DEF = 'en';
  var lang = DEF;
  try {
    var sv = localStorage.getItem(KEY);
    if (sv && (sv !== 'ko' || localStorage.getItem('mdLangV') === '2')) lang = sv;
  } catch (e) {}
  if (LANGS.indexOf(lang) < 0) lang = DEF;

  function setGt(v) {
    var paths = ['/', location.pathname.replace(/[^\/]*$/, '')];
    var m = location.pathname.match(/^\/[^\/]+\//);  // 저장소 주소(/air-data-hub/)
    if (m) paths.push(m[0]);
    paths.forEach(function (p) {
      if (v) document.cookie = 'googtrans=' + v + '; path=' + p + '; max-age=31536000; SameSite=Lax';
      else document.cookie = 'googtrans=; path=' + p + '; expires=Thu, 01 Jan 1970 00:00:00 GMT';
    });
  }
  function loadGt() {
    if (window.__adhGtLoaded) return;
    window.__adhGtLoaded = true;
    var box = document.createElement('div');
    box.id = 'adh-gt';
    box.style.cssText = 'position:absolute;left:-9999px;top:0;width:1px;height:1px;overflow:hidden';
    document.body.appendChild(box);
    window.adhGtInit = function () {
      try { new google.translate.TranslateElement({ pageLanguage: 'ko', includedLanguages: 'en,zh-TW,zh-CN', autoDisplay: false }, 'adh-gt'); } catch (e) {}
      /* 가끔 첫 번역 요청이 실패해 한국어가 그대로 남는다 → 제목에 한글이 남아 있으면 몇 번 다시 요청한다 */
      var tries = 0;
      (function retry() {
        setTimeout(function () {
          if (lang === 'ko') return;
          var h = document.querySelector('h1') || document.body;
          var combo = document.querySelector('#adh-gt select.goog-te-combo');
          if (!/[가-힣]/.test(h.textContent || '')) return;
          tries++;
          if (combo) { combo.value = lang; combo.dispatchEvent(new Event('change')); }
          if (tries < 4) retry();
        }, 3000);
      })();
    };
    var sc = document.createElement('script');
    sc.src = 'https://translate.google.com/translate_a/element.js?cb=adhGtInit';
    sc.async = true;
    document.head.appendChild(sc);
  }
  function zhFont(k) {
    var de = document.documentElement;
    de.classList.remove('adh-zh-tw', 'adh-zh-cn');
    var z = ZH[k];
    if (!z) return;
    de.classList.add(z.c);
    if (!document.getElementById('adh-font-' + z.c)) {
      var ln = document.createElement('link');
      ln.id = 'adh-font-' + z.c;
      ln.rel = 'stylesheet';
      ln.href = 'https://fonts.googleapis.com/css2?family=' + z.q + ':wght@400;500;600;700&display=swap';
      document.head.appendChild(ln);
    }
  }
  function mark() {
    document.querySelectorAll('.lang-pill button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-lang') === lang));
    });
  }
  function apply(k) {
    if (k === lang) return;
    try { localStorage.setItem(KEY, k); localStorage.setItem('mdLangV', '2'); } catch (e) {}
    if (k === 'ko') { setGt(''); location.reload(); return; }
    setGt('/ko/' + k);
    var combo = document.querySelector('#adh-gt select.goog-te-combo');
    if (combo) {  // 이미 번역 중이면 다시 불러오지 않고 바로 바꾼다
      lang = k; mark(); zhFont(k);
      combo.value = k; combo.dispatchEvent(new Event('change'));
    } else location.reload();
  }
  if (lang !== 'ko') zhFont(lang);  // <head>에서 바로 — 글꼴이 늦게 바뀌어 깜빡이지 않게
  function init() {
    if (lang === 'ko') { if (/(^|;\s*)googtrans=/.test(document.cookie)) setGt(''); }
    else { setGt('/ko/' + lang); loadGt(); }
    mark();
    document.querySelectorAll('.lang-pill button').forEach(function (b) {
      b.addEventListener('click', function () { apply(b.getAttribute('data-lang')); });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
