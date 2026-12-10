/* 허브공항 모니터링 페이지 — 연계노선 지도와 표 걸러 보기. 값은 window.AP 에서만 읽는다 (build.py 가 넣음). */
(function () {
  const AP = window.AP;
  if (!AP) return;

  // 표: 전체 / 같은 주 / 다른 주
  document.querySelectorAll('.ap-filter button').forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll('.ap-filter button').forEach((x) => x.setAttribute('aria-pressed', x === b ? 'true' : 'false'));
    document.getElementById('ap-table').dataset.f = b.dataset.f;
    mapFilter = b.dataset.f;
    draw();
  }));

  let land = null, landP = null, mapFilter = 'all';
  const box = document.getElementById('ap-map');
  const tip = document.createElement('div');
  tip.className = 'ap-tip'; tip.hidden = true;

  function showTip(ev, title, lines) {
    tip.replaceChildren();
    const t = document.createElement('b'); t.textContent = title; tip.append(t);
    lines.forEach((s) => { const d = document.createElement('div'); d.textContent = s; tip.append(d); });
    tip.hidden = false;
    const r = box.getBoundingClientRect();
    let x = ev.clientX - r.left + 12, y = ev.clientY - r.top + 12;
    if (x + tip.offsetWidth > r.width) x = ev.clientX - r.left - tip.offsetWidth - 12;
    if (y + tip.offsetHeight > r.height) y = ev.clientY - r.top - tip.offsetHeight - 12;
    tip.style.left = Math.max(0, x) + 'px'; tip.style.top = Math.max(0, y) + 'px';
  }
  const off = () => { tip.hidden = true; };

  function draw() {
    if (!box || typeof d3 === 'undefined' || typeof topojson === 'undefined') return;
    if (!land) {
      if (!landP) landP = fetch(AP.land_url).then((r) => r.json()).then((t) => { land = topojson.feature(t, t.objects.land); draw(); }).catch(() => { landP = null; });
      return;
    }
    const W = box.clientWidth; if (!W) return;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    const H = Math.round(Math.max(17 * rem, Math.min(W * 0.62, 30 * rem)));
    const pad = 1.6 * rem;
    const rows = AP.rows;
    const pts = [AP.hub.xy].concat(rows.map((r) => [r.lon, r.lat]));
    const proj = d3.geoConicEqualArea().parallels([29.5, 45.5]).rotate([105, 0])
      .fitExtent([[pad, pad], [W - pad, H - pad]], { type: 'MultiPoint', coordinates: pts });
    const path = d3.geoPath(proj);
    const svg = d3.create('svg').attr('class', 'ap-svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`)
      .attr('role', 'img').attr('aria-label', `${AP.hub.name} ${AP.label} 연계노선 지도`);
    svg.append('path').datum(land).attr('class', 'ap-land').attr('d', path);
    const live = (r) => mapFilter === 'all' || (mapFilter === 'home') === r.in_home;
    const H0 = proj(AP.hub.xy);
    const wS = d3.scaleLinear().domain([1, d3.max(rows, (r) => r.flights)]).range([0.07 * rem, 0.3 * rem]);
    const rS = d3.scaleSqrt().domain([0, d3.max(rows, (r) => r.flights)]).range([0.15 * rem, 0.55 * rem]);
    const info = (r) => [`${r.state_ko} · 하루 ${r.flights}편 (${r.times.join(' ')})`, r.aircraft, r.mainline_flights ? `델타 본사 편도 하루 ${r.mainline_flights}편` : '델타 커넥션만 운항'];
    const sorted = rows.slice().sort((a, b) => a.flights - b.flights);
    svg.append('g').selectAll('line').data(sorted).join('line')
      .attr('class', (r) => 'ap-route' + (r.in_home ? ' home' : '') + (live(r) ? '' : ' dim'))
      .attr('x1', H0[0]).attr('y1', H0[1]).attr('x2', (r) => proj([r.lon, r.lat])[0]).attr('y2', (r) => proj([r.lon, r.lat])[1])
      .attr('stroke-width', (r) => wS(r.flights))
      .on('mousemove', (ev, r) => showTip(ev, `${AP.hub.code} → ${r.city_ko} ${r.code}`, info(r))).on('mouseleave', off);
    svg.append('g').selectAll('circle').data(sorted).join('circle')
      .attr('class', (r) => 'ap-dst' + (r.in_home ? ' home' : '') + (live(r) ? '' : ' dim'))
      .attr('cx', (r) => proj([r.lon, r.lat])[0]).attr('cy', (r) => proj([r.lon, r.lat])[1]).attr('r', (r) => rS(r.flights))
      .on('mousemove', (ev, r) => showTip(ev, `${r.city_ko} ${r.code}`, info(r))).on('mouseleave', off);
    const hs = 0.6 * rem;
    svg.append('rect').attr('class', 'ap-hub').attr('x', H0[0] - hs / 2).attr('y', H0[1] - hs / 2).attr('width', hs).attr('height', hs)
      .on('mousemove', (ev) => showTip(ev, `${AP.hub.name} ${AP.hub.code}`, [`${AP.label} 국내 ${rows.length}곳 · 하루 ${d3.sum(rows, (r) => r.flights)}편`])).on('mouseleave', off);
    const fs = 0.66 * rem;
    const lab = svg.append('g').style('font-size', `${fs}px`);
    const L = [{ name: AP.hub.short, xy: H0, pri: 1e9, hub: true }].concat(rows.filter(live).map((r) => ({ name: r.city_ko.replace(/\(.*\)/, ''), xy: proj([r.lon, r.lat]), pri: r.flights + (r.in_home ? 100 : 0) })));
    L.forEach((d) => {
      lab.append('text').attr('class', 'ap-lbl' + (d.hub ? ' hub' : '')).attr('x', d.xy[0] + 0.5 * rem).attr('y', d.xy[1] + fs * 0.35).text(d.name).datum(d);
    });
    box.replaceChildren(svg.node(), tip);
    // 이름이 겹치면 허브 → 같은 주 → 편수 많은 순으로 남기고 나머지는 숨김
    const placed = []; const hit = (a, b) => !(a.x + a.width < b.x || b.x + b.width < a.x || a.y + a.height < b.y || b.y + b.height < a.y);
    lab.selectAll('text').nodes().sort((a, b) => d3.select(b).datum().pri - d3.select(a).datum().pri).forEach((n) => {
      let bb = n.getBBox();
      if (bb.x + bb.width > W) { n.setAttribute('x', +n.getAttribute('x') - bb.width - rem); n.setAttribute('text-anchor', 'start'); bb = n.getBBox(); }
      if (placed.some((p) => hit(p, bb))) n.style.display = 'none'; else placed.push(bb);
    });
  }
  window.addEventListener('resize', draw);
  window.addEventListener('hub:fontsize', draw);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', draw); else draw();
})();
