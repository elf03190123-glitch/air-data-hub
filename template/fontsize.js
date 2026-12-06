/* 글자 크기 3단계(작게·보통·크게) 알약 단추. 고른 값은 이 브라우저에만 저장되고 모든 허브에 같이 적용된다.
   처음 그릴 때 깜빡이지 않도록 저장값은 <head> 의 짧은 스크립트가 먼저 html[data-fs] 에 넣는다. */
(function () {
  var KEY = 'adh-fs';
  function apply(fs) {
    if (fs === 's' || fs === 'l') document.documentElement.dataset.fs = fs;
    else delete document.documentElement.dataset.fs;
    document.querySelectorAll('.fs-pill button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.fs === (fs || 'm')));
    });
  }
  function init() {
    apply(document.documentElement.dataset.fs || 'm');
    document.querySelectorAll('.fs-pill button').forEach(function (b) {
      b.addEventListener('click', function () {
        var fs = b.dataset.fs;
        apply(fs);
        try { if (fs === 'm') localStorage.removeItem(KEY); else localStorage.setItem(KEY, fs); } catch (e) { /* 저장 못 해도 화면은 바뀜 */ }
        window.dispatchEvent(new Event('hub:fontsize')); // 차트 다시 그리기 (dash-shim.js)
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
