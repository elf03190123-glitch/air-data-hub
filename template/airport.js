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
      // 섬이 작은 공항은 50m 해안선(CDN), 못 받으면 저장소의 110m
      const get = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
      if (!landP) landP = (AP.land_hi ? get(AP.land_hi).catch(() => get(AP.land_url)) : get(AP.land_url))
        .then((t) => { land = topojson.feature(t, t.objects.land); draw(); }).catch(() => { landP = null; });
      return;
    }
    const W = box.clientWidth; if (!W) return;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    const H = Math.round(Math.max(17 * rem, Math.min(W * 0.62, 30 * rem)));
    const pad = 1.6 * rem;
    const rows = AP.rows;
    const live = (r) => mapFilter === 'all' || (mapFilter === 'home') === r.in_home;
    // 미국 본토(SLC)는 원추 도법, 그 밖(world)은 메르카토르. world는 보기 단추로 고른 범위에 맞춰 다시 맞춘다
    let fitRows = AP.proj === 'world' && rows.some(live) ? rows.filter(live) : rows;
    // 멀리 떨어진 한두 곳(뉴욕 기준 호놀룰루)은 지도 맞춤에서 빼고 선만 지도 밖으로 이어지게
    if (AP.fit_exclude && fitRows.some((r) => !AP.fit_exclude.includes(r.code))) fitRows = fitRows.filter((r) => !AP.fit_exclude.includes(r.code));
    const pts = [AP.hub.xy].concat(fitRows.map((r) => [r.lon, r.lat]));
    const lon0 = AP.hub.xy[0];
    const proj = (AP.proj === 'world' ? d3.geoMercator().rotate([-lon0, 0]) : d3.geoConicEqualArea().parallels([29.5, 45.5]).rotate([105, 0]))
      .fitExtent([[pad, pad], [W - pad, H - pad]], { type: 'MultiPoint', coordinates: pts });
    if (AP.proj === 'world' && proj.scale() > 20000) {  // 점이 한두 개일 때 너무 확대되지 않게(가운데는 그대로)
      const c0 = proj.invert([W / 2, H / 2]); proj.scale(20000);
      const p0 = proj(c0), t0 = proj.translate(); proj.translate([t0[0] + W / 2 - p0[0], t0[1] + H / 2 - p0[1]]);
    }
    const path = d3.geoPath(proj);
    const svg = d3.create('svg').attr('class', 'ap-svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`)
      .attr('role', 'img').attr('aria-label', `${AP.hub.name} ${AP.label} 연계노선 지도`);
    svg.append('path').datum(land).attr('class', 'ap-land').attr('d', path);
    const H0 = proj(AP.hub.xy);
    const wS = d3.scaleLinear().domain([1, d3.max(rows, (r) => r.flights)]).range([0.07 * rem, 0.3 * rem]);
    const rS = d3.scaleSqrt().domain([0, d3.max(rows, (r) => r.flights)]).range([0.15 * rem, 0.55 * rem]);
    const info = (r) => [`${r.state_ko} · 하루 ${r.flights}편 (${r.times.join(' ')})`, r.aircraft, r.mainline_flights ? `${AP.extra_label || '델타 본사 편'} 하루 ${r.mainline_flights}편` : (AP.extra_none || '델타 커넥션만 운항')];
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
      .on('mousemove', (ev) => showTip(ev, `${AP.hub.name} ${AP.hub.code}`, [`${AP.label} ${rows.length}곳 · 하루 ${d3.sum(rows, (r) => r.flights)}편`])).on('mouseleave', off);
    const fs = 0.66 * rem;
    const lab = svg.append('g').style('font-size', `${fs}px`);
    // 지도 이름은 괄호 앞만 쓰되, 같은 이름이 둘 이상이면(빅아일랜드 코나·힐로) 괄호 안 이름을 쓴다
    const base = (r) => r.city_ko.replace(/\(.*\)/, '');
    const dup = d3.rollup(rows, (v) => v.length, base);
    const nm = (r) => (dup.get(base(r)) > 1 && /\((.*)\)/.test(r.city_ko) ? r.city_ko.match(/\((.*)\)/)[1] : base(r));
    const L = [{ name: AP.hub.short, xy: H0, pri: 1e9, hub: true }].concat(rows.filter(live).map((r) => ({ name: nm(r), xy: proj([r.lon, r.lat]), pri: r.flights + (r.in_home ? 100 : 0) })));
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
