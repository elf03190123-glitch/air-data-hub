"""항공 데이터 허브 — GitHub Pages 빌드.

  python -I scripts/build.py            # 모든 허브 빌드 + 검사
  python -I scripts/build.py --check    # 검사만 (쓰지 않음)

입력 (직접 고치는 파일):
  template/hub.html, hub.js, hub.css, tokens.css, dash-shim.js   공통 화면
  hubs/<slug>/hub.json        나라별 설정 (공항 목록·중점 공항·라벨·탭)
  hubs/<slug>/text/*.html     나라별 문구 조각 ({{> 이름}} 자리에 들어감)
  hubs/<slug>/datasets.json   데이터셋 제목·설명·갱신일
  hubs/<slug>/data/*.json     데이터셋 원본 (schedule_week·week_meta 는 collect_week.py 가 만든다)

출력 (빌드 결과 — 직접 고치지 않음):
  docs/index.html             허브 목록 (GitHub Pages 가 docs/ 를 배포)
  docs/assets/                공통 화면 파일 복사본
  docs/<slug>/index.html, docs/<slug>/data/*.json·csv
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "template"
HUBS = ROOT / "hubs"
SITE = ROOT / "docs"

DATASETS = ["flights", "glossary", "schedule_timeline", "schedule_week", "seat_configs", "week_meta", "winter_planned"]
D3_URL = "https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"
FONTS_URL = ("https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;600"
             "&family=Noto+Serif+KR:wght@400;600&display=swap")
ASSETS = ["fontsize.js", "tokens.css", "hub.css", "dash-shim.js", "hub.js"]


def asset(name: str, prefix: str) -> str:
    """공통 파일 주소 + 내용 해시(?v=). 파일이 바뀌면 주소가 바뀌어 브라우저가 예전 캐시를 쓰지 않는다 (2026-12-09)."""
    v = hashlib.sha1((TPL / name).read_bytes()).hexdigest()[:8]
    return f"{prefix}assets/{name}?v={v}"
# hub.json 에 없을 때 쓰는 자리표시 기본값
DEFAULTS = {"supply_tab_label": "항공 공급 (원문)", "supply_issues_title": "확인이 필요한 항목",
            "supply_moved_note": "항공편별 상세(기종·좌석·현지 도착 시각 포함)는 공항 공식 스케줄과 합쳐 '항공편 상세' 탭에 정리했습니다."}

# 공개 사이트에 나오면 안 되는 것
# - 메일 주소: 특정 주소를 여기 적으면 그 자체가 공개되므로, 메일 주소 형식이면 모두 막는다 (작성자는 "EJ"로만 표기, 회사 표기 없음)
# - claude.ai 아티팩트 전용 코드(트리거 호출), 개인 이니셜 표기
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
FORBIDDEN = ["trig_", "claude.use(", "fire_trigger", "Claude Code Remote", "EJ 제공", "EJ가 제공"]


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def head(title: str, desc: str, prefix: str) -> str:
    return f'''<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS_URL}">
<link rel="stylesheet" href="{asset("tokens.css", prefix)}">
<script>try{{var f=localStorage.getItem('adh-fs');if(f==='s'||f==='l')document.documentElement.dataset.fs=f;}}catch(e){{}}</script>
<script src="{asset("fontsize.js", prefix)}" defer></script>
'''


# 글자 크기 알약 단추 (허브 머리말·목록 페이지 공통). 동작은 template/fontsize.js
FS_PILL = ('<div class="fs-pill" role="group" aria-label="글자 크기">'
           '<button type="button" data-fs="s" aria-pressed="false" aria-label="글자 작게" title="글자 작게">가</button>'
           '<button type="button" data-fs="m" aria-pressed="true" aria-label="글자 보통" title="글자 보통">가</button>'
           '<button type="button" data-fs="l" aria-pressed="false" aria-label="글자 크게" title="글자 크게">가</button></div>')


def to_csv(rows: list[dict]) -> str:
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})
    return "﻿" + buf.getvalue()


def load_hub(d: Path) -> dict:
    cfg = json.loads((d / "hub.json").read_text(encoding="utf-8"))
    meta = json.loads((d / "datasets.json").read_text(encoding="utf-8")) if (d / "datasets.json").exists() else {}
    data = {}
    for ds in DATASETS:
        p = d / "data" / f"{ds}.json"
        data[ds] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    frags = {p.stem: p.read_text(encoding="utf-8").strip() for p in (d / "text").glob("*.html")} if (d / "text").exists() else {}
    return {"dir": d, "cfg": cfg, "meta": meta, "data": data, "frags": frags}


def week_basis(hub: dict) -> str:
    w = hub["data"]["week_meta"]
    if not w:
        return ""
    return f'주간 스케줄 {w[0].get("label", "")} · {w[0].get("queried", "")} 조회'


def render_hub(hub: dict) -> str:
    cfg, data, meta = hub["cfg"], hub["data"], hub["meta"]
    page = (TPL / "hub.html").read_text(encoding="utf-8")

    downloads = "\n".join(
        f'          <li><span title="{esc(meta.get(ds, {}).get("description", ""))}">{esc(meta.get(ds, {}).get("title", ds))}'
        f' <span class="ab-dl-m">· {len(data[ds])}행{(" · " + meta[ds]["updated"]) if meta.get(ds, {}).get("updated") else ""}</span></span>'
        f'<span><a href="data/{ds}.csv" download>CSV</a><a href="data/{ds}.json">JSON</a></span></li>'
        for ds in DATASETS if data[ds]
    )

    def frag(m: re.Match) -> str:
        return hub["frags"].get(m.group(1), "")

    def var(m: re.Match) -> str:
        k = m.group(1)
        if k == "downloads":
            return downloads
        if k == "fs_pill":
            return FS_PILL
        v = cfg.get(k, DEFAULTS.get(k, ""))
        return v if isinstance(v, str) else str(v)

    page = re.sub(r"\{\{>\s*(\w+)\s*\}\}", frag, page)
    page = re.sub(r"\{\{(\w+)\}\}", var, page)
    left = re.findall(r"\{\{[^}]*\}\}", page)
    if left:
        raise SystemExit(f"{cfg['slug']}: 채우지 못한 자리표시 {left}")

    hub_js_cfg = {k: cfg[k] for k in cfg if k not in ("lead", "card_desc", "winter_note", "how_note")}
    return (head(cfg["title"], cfg.get("card_desc", cfg["lead"]), "../")
            + f'<link rel="stylesheet" href="{asset("hub.css", "../")}">\n'
            + f'<script src="{D3_URL}"></script>\n'
            + f'<script>window.DASH_SOURCES = {json.dumps(DATASETS)};\nwindow.HUB = {json.dumps(hub_js_cfg, ensure_ascii=False)};</script>\n'
            + f'<script src="{asset("dash-shim.js", "../")}"></script>\n</head>\n<body>\n<div id="dash-root">\n'
            + page
            + f'<footer class="site-foot">\n  <span>Prepared by EJ</span>\n  <span>{esc(week_basis(hub))}</span>\n</footer>\n</div>\n'
            + f'<script src="{asset("hub.js", "../")}"></script>\n</body>\n</html>\n')


RANK_FILE = ROOT / "data" / "outbound_rank.json"


def hub_weekly(h: dict, country: str | None = None) -> int:
    """한국 출발 주간 직항. 여러 나라 허브에서 country를 주면 그 나라(dest.group) 공항만 센다."""
    c = h["cfg"]
    multi = len(c.get("rank_countries", [])) > 1
    codes = {d["code"] for d in c["dest"] if country is None or not multi or d.get("group") == country}
    return sum(int(r.get("weekly") or 0) for r in h["data"]["schedule_week"] if r.get("dir") == "OUT" and r.get("ph_code") in codes)


def render_index(hubs: list[dict]) -> str:
    """메인 페이지: 한국인 해외여행 목적지 순위(data/outbound_rank.json)가 곧 허브 목록 (2026-12-09 EJ)."""
    rank = json.loads(RANK_FILE.read_text(encoding="utf-8"))
    rm = rank["meta"]
    by_country = {cn: h for h in hubs for cn in h["cfg"].get("rank_countries", [])}
    top = rank["top"]
    mx = max(r["visitors"] for r in top)
    rows, linked = [], set()
    for r in top:
        h = by_country.get(r["country"])
        y = r.get("yoy")
        ytxt = "—" if y is None else f"{y:+.1f}%"
        ycls = "" if y is None else (" up" if y >= 0 else " dn")
        bar = f'<span class="rk-bar"><i style="width:{r["visitors"] / mx * 100:.1f}%"></i></span>'
        if h:
            c = h["cfg"]
            linked.add(c["slug"])
            href = esc(c["slug"]) + "/"
            name = f'<a href="{href}">{esc(r["country"])}</a>'
            hubc = (f'<a class="rk-chip" href="{href}">{esc(c.get("nav_name", c["R"]))} 허브 <span aria-hidden="true">›</span></a>'
                    f'<span class="rk-wk">한국 출발 주 {hub_weekly(h, r["country"]):,}회</span>')
        else:
            name = esc(r["country"])
            hubc = '<span class="rk-chip off">허브 없음</span>'
        rows.append(f'      <tr class="{"has" if h else "no"}"><td class="rk-n">{r["rank"]}</td><td class="rk-c">{name}</td>'
                    f'<td class="rk-v">{bar}<span class="rk-num">{r["visitors"]:,}</span><span class="rk-y2{ycls}">{ytxt}</span></td>'
                    f'<td class="rk-y{ycls}">{ytxt}</td><td class="rk-h">{hubc}</td></tr>')
    n_has = sum(1 for r in top if r["country"] in by_country)

    others = []
    for h in sorted(hubs, key=lambda x: -hub_weekly(x)):  # 시안대로 주간 운항이 많은 허브부터
        c = h["cfg"]
        if c["slug"] in linked:
            continue
        ranks = sorted(((cn, rank["all_ranks"][cn]) for cn in c.get("rank_countries", []) if cn in rank["all_ranks"]), key=lambda x: x[1])
        why = "·".join(f"{cn} {k}위" for cn, k in ranks) if ranks else "목적지 통계 없음"
        others.append(f'    <a class="rk-other" href="{esc(c["slug"])}/">{esc(c.get("nav_name", c["R"]))} 허브 <span aria-hidden="true">›</span>'
                      f'<small>{esc(why)} · 한국 출발 주 {hub_weekly(h):,}회</small></a>')

    period = rm["period_label"]
    months_only = period.split(" ")[-1]
    as_of = rm["data_as_of"]
    excl = rank.get("excluded", [])
    excl_txt = f" 기간 중 값이 빠진 나라({'·'.join(excl)})는 순위에서 뺐습니다." if excl else ""
    note = (f'출처: <a href="{esc(rm["source_url"])}">{esc(rm["source"])}</a>(목적지 국가 입국 통계 기준, {rm["countries_in_source"]}개국, '
            f'{as_of[:4]}년 {int(as_of[5:])}월 자료까지 공개). 대부분 나라의 통계가 두 달 늦게 채워져, 공개된 최신 달보다 두 달 앞까지만 셉니다. '
            f'중국·프랑스·이탈리아·영국 등은 이 통계에 없어 순위에 들지 않습니다.{esc(excl_txt)} '
            f'전년 대비는 전년 같은 기간과 비교합니다. 한국 출발 직항 횟수는 각 허브의 이번 주 공항 공식 시간표 값입니다.')
    script = ("<script>document.querySelectorAll('.rk-filter button').forEach(function(b){b.addEventListener('click',function(){"
              "document.querySelectorAll('.rk-filter button').forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false');});"
              "document.getElementById('rk-table').dataset.f=b.dataset.f;});});</script>")

    parts = [
        head("항공 데이터 허브", "한국인 해외여행 목적지 순위와 나라별 한국 직항 운항·기종·좌석 데이터", ""),
        "</head>",
        "<body>",
        '<div id="dash-root">',
        '<main class="hub-index">',
        f'  <div class="ab-topbar">{FS_PILL}</div>',
        '  <h1 class="ab-title">항공 데이터 허브</h1>',
        '  <p class="ab-lead">한국인이 많이 가는 나라부터, 한국과 오가는 직항의 주간 운항·항공편 상세·기종별 좌석·신규 노선을 같은 형식으로 정리합니다.</p>',
        '  <section class="rk-box" aria-labelledby="rk-title">',
        f'    <h2 id="rk-title">한국인 해외여행 목적지 순위 · {esc(period)} 누적</h2>',
        '    <p class="rk-sub">이 순위가 허브를 고르는 기준입니다. 나라 이름이나 허브 표시를 누르면 그 허브로 갑니다.</p>',
        '    <div class="rk-filter" role="group" aria-label="보기">'
        f'<button type="button" data-f="all" aria-pressed="true">전체 {len(top)}</button>'
        f'<button type="button" data-f="has" aria-pressed="false">허브 있음 {n_has}</button>'
        f'<button type="button" data-f="no" aria-pressed="false">허브 없음 {len(top) - n_has}</button></div>',
        '    <div class="rk-wrap"><table id="rk-table" data-f="all">',
        f'      <thead><tr><th class="rk-n"><span class="sr">순위</span></th><th>목적지</th><th>방문객({esc(months_only)})</th>'
        '<th class="rk-y">전년 대비</th><th>항공 데이터 허브</th></tr></thead>',
        "      <tbody>",
        *rows,
        "      </tbody>",
        "    </table></div>",
        f'    <p class="rk-note">{note}</p>',
        "  </section>",
    ]
    if others:
        parts += ['  <section class="rk-box"><h2>순위 밖 · 통계에 없는 나라의 허브</h2>', '  <div class="rk-others">', *others, "  </div></section>"]
    parts += [
        "</main>",
        '<footer class="site-foot">',
        "  <span>Prepared by EJ</span>",
        "  <span>공항 공식 시간표(인천국제공항공사·한국공항공사) 기준</span>",
        "</footer>",
        "</div>",
        script,
        "</body>",
        "</html>",
    ]
    return "\n".join(parts) + "\n"


def main() -> None:
    check_only = "--check" in sys.argv
    hubs = sorted((load_hub(d) for d in HUBS.iterdir() if (d / "hub.json").exists()), key=lambda h: (h["cfg"].get("order", 99), h["cfg"]["slug"]))
    files: dict[str, str] = {"index.html": render_index(hubs)}
    for a in ASSETS:
        files[f"assets/{a}"] = (TPL / a).read_text(encoding="utf-8")
    for h in hubs:
        slug = h["cfg"]["slug"]
        files[f"{slug}/index.html"] = render_hub(h)
        for ds in DATASETS:
            files[f"{slug}/data/{ds}.json"] = json.dumps(h["data"][ds], ensure_ascii=False, indent=1) + "\n"
            if h["data"][ds]:
                files[f"{slug}/data/{ds}.csv"] = to_csv(h["data"][ds])

    problems = [f"{name}: 금지 문자열 '{bad}'" for name, text in files.items() for bad in FORBIDDEN if bad in text]
    problems += [f"{name}: 메일 주소 형식 '{m}'" for name, text in files.items() for m in EMAIL_RE.findall(text)]
    if problems:
        print("검사 실패:\n - " + "\n - ".join(problems))
        raise SystemExit(1)
    if check_only:
        print(f"검사 통과 (허브 {len(hubs)}개, 파일 {len(files)}개) — 쓰지 않음")
        return

    for h in hubs:  # 허브별 data 폴더는 통째로 다시 만든다 (지운 데이터셋이 남지 않게)
        shutil.rmtree(SITE / h["cfg"]["slug"] / "data", ignore_errors=True)
    for rel, text in files.items():
        p = SITE / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    print(f"빌드 완료: 허브 {len(hubs)}개, 파일 {len(files)}개, 금지 문자열·메일 주소 0건")
    for h in hubs:
        print(f"  {h['cfg']['slug']:<14} " + " ".join(f"{ds}={len(h['data'][ds])}" for ds in DATASETS))


if __name__ == "__main__":
    main()
