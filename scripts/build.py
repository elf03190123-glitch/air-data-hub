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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "template"
HUBS = ROOT / "hubs"
SITE = ROOT / "docs"

DATASETS = ["flights", "glossary", "schedule_timeline", "schedule_week", "seat_configs", "week_meta", "winter_planned"]
D3_URL = "https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"
TOPOJSON_URL = "https://cdnjs.cloudflare.com/ajax/libs/topojson/3.0.2/topojson.min.js"  # 취항지 지도(route_map)에서만
FONTS_URL = ("https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;600"
             "&family=Noto+Serif+KR:wght@400;600&display=swap")
# 원 데이터 내려받기(CSV·JSON 링크와 CSV 파일) 공개 여부 (2026-12-24 EJ: "지금은 주고 싶지 않고, 나중에 원할 때 제공").
# False 이면 허브 '활용 방법'의 내려받기 안내·목록, 공항 페이지의 CSV·JSON 링크를 빼고 CSV 파일도 만들지 않는다.
# 화면이 읽는 허브 data/*.json 은 그대로 둔다(빼면 화면이 안 나옴). 다시 공개하려면 True 로 바꾸고 빌드.
OFFER_DOWNLOADS = False
ASSETS = ["fontsize.js", "lang.js", "tokens.css", "hub.css", "dash-shim.js", "hub.js", "land-110m.json", "airport.css", "airport.js"]
AIRPORTS = ROOT / "airports"  # 허브공항 모니터링 (2026-12-11 EJ): airports/<slug>/airport.json + data/ → docs/airports/<slug>/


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
<script src="{asset("lang.js", prefix)}"></script>
'''


# 언어 알약 단추 「EN · 한 · 繁 · 简」 (2026-12-11 EJ — 기본 영어, 두 번째 한국어, 시장 통계 사이트와 같은 Google 자동 번역). 동작은 template/lang.js
LANG_PILL = ('<div class="lang-pill" role="group" aria-label="언어 Language">'
             + "".join(f'<button type="button" data-lang="{k}" aria-pressed="{str(k == "en").lower()}" lang="{k}" title="{n}" aria-label="{n}">{t}</button>'
                       for k, t, n in [("en", "EN", "English"), ("ko", "한", "한국어"), ("zh-TW", "繁", "繁體中文"), ("zh-CN", "简", "简体中文")])
             + '</div>')
# 글자 크기 알약 단추 (허브 머리말·목록 페이지 공통). 동작은 template/fontsize.js. 언어 단추와 한 묶음(번역하지 않음)
FS_PILL = ('<div class="ab-tools notranslate" translate="no">' + LANG_PILL + '<div class="fs-pill" role="group" aria-label="글자 크기">'
           '<button type="button" data-fs="s" aria-pressed="false" aria-label="글자 작게" title="글자 작게">가</button>'
           '<button type="button" data-fs="m" aria-pressed="true" aria-label="글자 보통" title="글자 보통">가</button>'
           '<button type="button" data-fs="l" aria-pressed="false" aria-label="글자 크게" title="글자 크게">가</button></div></div>')
# 작성자 표기: 바닥글이 아니라 제목·소개 글 아래, 인덱스 알약 단추(목록 페이지)·탭(허브)·핵심 지표(공항) 바로 위 (2026-12-24 EJ)
BYLINE = '<p class="ab-by notranslate" translate="no">Prepared by EJ</p>'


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


def route_map(hub: dict) -> dict:
    """취항지 지도 데이터(hub.json `route_map: true`일 때만, 2026-12-09 EJ). 한국 출발편을 (한국 공항, 현지 공항)으로 묶는다."""
    cfg = hub["cfg"]
    coords = json.loads((ROOT / "data" / "airport_coords.json").read_text(encoding="utf-8"))["coords"]
    routes: dict = {}
    for r in hub["data"]["schedule_week"]:
        if r.get("dir") != "OUT":
            continue
        a = routes.setdefault((r["kr_code"], r["ph_code"]), {"kr": r["kr_code"], "dest": r["ph_code"], "weekly": 0, "airlines": {}})
        n = int(r.get("weekly") or 0)
        a["weekly"] += n
        code = r["flight"][:2]  # 운항 항공사 2글자 코드 (편명 앞 두 글자)
        al = a["airlines"].setdefault(code, {"code": code, "name": r["airline"], "weekly": 0})
        al["weekly"] += n
    rs = [{**v, "airlines": sorted(v["airlines"].values(), key=lambda x: (-x["weekly"], x["code"]))} for v in routes.values()]
    codes = [k["code"] for k in cfg["kr"]] + [d["code"] for d in cfg["dest"]]
    missing = [c for c in codes if c not in coords]
    if missing:
        raise SystemExit(f"{cfg['slug']}: 공항 좌표 없음 {missing} — data/airport_coords.json에 추가")
    meta = hub["data"]["week_meta"][0] if hub["data"]["week_meta"] else {}
    return {
        "label": meta.get("label", ""),
        "land_url": asset("land-110m.json", "../"),
        "kr": [{"code": k["code"], "name": k["name"], "xy": coords[k["code"]]} for k in cfg["kr"]],
        "dest": [{"code": d["code"], "name": d["name"], "group": d.get("group", ""), "xy": coords[d["code"]], "focus": d["code"] in cfg.get("focus", []),
                  "weekly": sum(r["weekly"] for r in rs if r["dest"] == d["code"])} for d in cfg["dest"]],
        "routes": rs,
    }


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
            return downloads if OFFER_DOWNLOADS else ""
        if k == "fs_pill":
            return FS_PILL
        if k == "byline":
            return BYLINE
        v = cfg.get(k, DEFAULTS.get(k, ""))
        return v if isinstance(v, str) else str(v)

    if not OFFER_DOWNLOADS:  # 내려받기 안내 줄과 빈 목록을 같이 뺀다
        page = re.sub(r'\s*<li><span class="ab-strong">내려받기</span>.*?</li>', "", page)
        page = re.sub(r'\s*<ul class="ab-dl">\s*\{\{downloads\}\}\s*</ul>', "", page)
    page = re.sub(r"\{\{>\s*(\w+)\s*\}\}", frag, page)
    page = re.sub(r"\{\{(\w+)\}\}", var, page)
    left = re.findall(r"\{\{[^}]*\}\}", page)
    if left:
        raise SystemExit(f"{cfg['slug']}: 채우지 못한 자리표시 {left}")

    hub_js_cfg = {k: cfg[k] for k in cfg if k not in ("lead", "card_desc", "winter_note", "how_note")}
    if cfg.get("route_map"):
        hub_js_cfg["map"] = route_map(hub)
    return (head(cfg["title"], cfg.get("card_desc", cfg["lead"]), "../")
            + f'<link rel="stylesheet" href="{asset("hub.css", "../")}">\n'
            + f'<script src="{D3_URL}"></script>\n'
            + (f'<script src="{TOPOJSON_URL}"></script>\n' if cfg.get("route_map") else '')
            + f'<script>window.DASH_SOURCES = {json.dumps(DATASETS)};\nwindow.HUB = {json.dumps(hub_js_cfg, ensure_ascii=False)};</script>\n'
            + f'<script src="{asset("dash-shim.js", "../")}"></script>\n</head>\n<body>\n<div id="dash-root">\n'
            + page
            + f'<footer class="site-foot">\n  <span>{esc(week_basis(hub))}</span>\n</footer>\n</div>\n'
            + f'<script src="{asset("hub.js", "../")}"></script>\n</body>\n</html>\n')


RANK_FILE = ROOT / "data" / "outbound_rank.json"
AIR_RANK_FILE = ROOT / "data" / "air_rank.json"
KTO_PAGE = "outbound"  # 두 번째 인덱스(한국인 해외여행 목적지 순위) 폴더. 메인(/)은 출발 항공 여객 순위 (2026-12-09 EJ)
INB_RANK_FILE = ROOT / "data" / "inbound_rank.json"
INB_PAGE = "inbound"  # 세 번째 인덱스(방한 외국인 국적별 순위) 폴더 (2026-12-11 EJ)
OLD_AIR_PAGE = "air-traffic"  # 처음 만든 주소 — 메인으로 넘겨주는 페이지만 둔다
REG_PAGE = "regions"  # 네 번째 인덱스(지역별 허브 표) 폴더 (2026-12-23 EJ)
REGIONS = [  # 지역별 허브 묶음과 순서 (2026-12-23 EJ 확인). 여기 없는 새 허브는 '기타'로 나온다
    ("동북아시아", ["japan", "china", "taiwan", "hong-kong", "macau", "mongolia"]),
    ("동남아시아", ["vietnam", "thailand", "philippines", "singapore", "indonesia", "malaysia", "cambodia", "myanmar"]),
    ("유럽·중동", ["europe"]),
    ("미주", ["americas"]),
    ("대양주", ["oceania"]),
    ("중앙·서남아시아", ["south-asia", "central-asia"]),
]
STALE_DAYS = 21  # 기준 주간 시작일이 이보다 오래되면 주황으로 표시
OLD_HUB_PAGES = {"middle-east-south-asia": "south-asia"}  # 옛 허브 주소 → 새 허브 (2026-12-23 EJ: 중동 3곳은 유럽·중동 허브로, 남은 허브는 서남아시아)


def hub_weekly(h: dict, sel=None, *, all_dest: bool = False) -> int:
    """한국 출발 주간 직항. sel: None=허브 전체, 문자열=dest.group 이름, 목록=공항 코드."""
    c = h["cfg"]
    if all_dest or sel is None:
        codes = {d["code"] for d in c["dest"]}
    elif isinstance(sel, str):
        codes = {d["code"] for d in c["dest"] if d.get("group") == sel}
    else:
        codes = set(sel)
    return sum(int(r.get("weekly") or 0) for r in h["data"]["schedule_week"] if r.get("dir") == "OUT" and r.get("ph_code") in codes)


def kto_selectors(c: dict) -> dict:
    """관광공사 순위용 나라 → 공항 선택. 여러 나라 허브는 dest.group이 나라 이름."""
    cs = c.get("rank_countries", [])
    return {cn: (cn if len(cs) > 1 else None) for cn in cs}


RANK_KINDS = {
    "kto": {
        "file": RANK_FILE, "prefix": "../", "selectors": kto_selectors,
        "html_title": "항공 데이터 허브 — 한국인 해외여행 목적지 순위", "desc": "한국인 해외여행 목적지 순위와 나라별 한국 직항 운항·기종·좌석 데이터",
        "lead": "한국인이 많이 가는 나라부터, 한국과 오가는 직항의 주간 운항·항공편 상세·기종별 좌석·신규 노선을 같은 형식으로 정리합니다.",
        "h2": "한국인 해외여행 목적지 순위",
        "sub": "이 순위가 허브를 고르는 기준입니다. 나라 이름이나 허브 표시를 누르면 그 허브로 갑니다.",
        "col": "방문객",
        "others_title": "순위 밖 · 통계에 없는 나라의 허브",
    },
    "inb": {
        "file": INB_RANK_FILE, "prefix": "../", "selectors": kto_selectors,
        "html_title": "항공 데이터 허브 — 방한 외국인 국적별 순위", "desc": "방한 외국인 국적별 입국자 순위와 나라별 한국 직항 운항·기종·좌석 데이터",
        "lead": "한국을 많이 찾는 나라부터, 한국과 오가는 직항의 주간 운항·항공편 상세·기종별 좌석·신규 노선을 같은 형식으로 정리합니다.",
        "h2": "방한 외국인 국적별 순위",
        "sub": "한국에 입국한 외국인(교포 제외)을 국적별로 센 순위입니다. 나라 이름이나 허브 표시를 누르면 그 나라와 한국을 잇는 직항 허브로 갑니다.",
        "col": "입국자",
        "others_title": "순위 밖 나라의 허브",
        "country_col": "국적",
    },
    "air": {
        "file": AIR_RANK_FILE, "prefix": "", "selectors": lambda c: c.get("air_countries", {}),
        "html_title": "항공 데이터 허브", "desc": "한국 공항 출발 국가별 국제선 여객 순위와 나라별 한국 직항 운항·기종·좌석 데이터",
        "lead": "한국 공항에서 많이 떠나는 나라부터, 한국과 오가는 직항의 주간 운항·항공편 상세·기종별 좌석·신규 노선을 같은 형식으로 정리합니다.",
        "h2": "출발 국가별 항공 여객 순위",
        "sub": "한국 공항에서 각 나라로 떠난 국제선 여객(유임+환승) 순위입니다. 중국을 포함해 취항하는 모든 나라가 들어갑니다. 나라 이름이나 허브 표시를 누르면 그 허브로 갑니다.",
        "col": "출발 여객",
        "others_title": "순위 밖 나라의 허브",
    },
}


def redirect_page(to: str) -> str:
    """옛 주소에서 새 주소로 넘겨주는 빈 페이지."""
    return (f'<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><title>항공 데이터 허브</title>'
            f'<meta http-equiv="refresh" content="0; url={to}"><link rel="canonical" href="{to}">'
            f'<script>location.replace("{to}" + location.hash)</script></head>'
            f'<body><p><a href="{to}">항공 데이터 허브로 이동</a></p></body></html>\n')


def rank_switch(kind: str, prefix: str) -> str:
    items = [("air", prefix or "./", "출발 항공 여객 순위", "항공정보포털"), ("kto", f"{prefix}{KTO_PAGE}/", "한국인 목적지 순위", "관광공사"),
             ("inb", f"{prefix}{INB_PAGE}/", "방한 외국인 순위", "관광공사"), ("reg", f"{prefix}{REG_PAGE}/", "지역별 허브", "")]
    links = "".join(f'<a href="{href}"{" aria-current=\"page\"" if k == kind else ""}>{label}{f" <small>{src}</small>" if src else ""}</a>' for k, href, label, src in items)
    return f'  {BYLINE}\n  <nav class="rk-switch" aria-label="보기 기준">{links}</nav>'


def rank_note(kind: str, rank: dict) -> str:
    rm = rank["meta"]
    as_of = rm["data_as_of"]
    src = f'<a href="{esc(rm["source_url"])}">{esc(rm["source"])}</a>'
    if kind == "kto":
        excl = rank.get("excluded", [])
        excl_txt = f" 기간 중 값이 빠진 나라({'·'.join(excl)})는 순위에서 뺐습니다." if excl else ""
        return (f'출처: {src}(목적지 국가 입국 통계 기준, {rm["countries_in_source"]}개국, {as_of[:4]}년 {int(as_of[5:])}월 자료까지 공개). '
                '대부분 나라의 통계가 두 달 늦게 채워져, 공개된 최신 달보다 두 달 앞까지만 셉니다. '
                f'중국·프랑스·이탈리아·영국 등은 이 통계에 없어 순위에 들지 않습니다.{esc(excl_txt)} '
                '전년 대비는 전년 같은 기간과 비교합니다. 한국 출발 직항 횟수는 각 허브의 이번 주 공항 공식 시간표 값입니다.')
    if kind == "inb":
        yoy = rm.get("foreign_yoy")
        yoy_txt = f", 전년 같은 기간 대비 {yoy:+.1f}%" if yoy is not None else ""
        return (f'출처: {src}(법무부 출입국 자료 기준 국적별 입국자, {as_of[:4]}년 {int(as_of[5:])}월 자료까지). '
                f'같은 기간 외래객(교포 제외) 전체 {rm["foreign_total"]:,}명{yoy_txt}, 상위 20개국이 {rm["top_share"]}%입니다. '
                '관광·업무 등 방문 목적을 가리지 않고, 거주지가 아니라 국적 기준입니다. 중국은 한국계 중국인을 포함합니다. '
                '전년 대비는 전년 같은 기간과 비교합니다. 한국 출발 직항 횟수는 각 허브의 이번 주 공항 공식 시간표 값입니다.')
    total = rm.get("total_passengers")
    tot_txt = f" 같은 기간 전체 {total:,}명." if total else ""
    return (f'출처: {src} 「출발편 항공 통계(국가·도시별)」, {as_of[:4]}년 {int(as_of[5:])}월 자료까지. '
            f'한국 공항 출발 국제선, 유임여객+환승여객 기준이며 국적을 가리지 않아 외국인·환승객도 들어갑니다.{tot_txt} '
            '하와이·괌·사이판은 항공정보포털 분류대로 미국과 따로 셉니다. '
            '전년 대비는 전년 같은 기간과 비교합니다. 한국 출발 직항 횟수는 각 허브의 이번 주 공항 공식 시간표 값입니다.')


def airport_box(airports: list[dict], pre: str) -> list[str]:
    """목록 페이지의 '주요 허브공항 모니터링' 상자 — '순위 밖 나라의 허브' 상자와 같은 모양 (2026-12-11 EJ)."""
    if not airports:
        return []
    links = []
    for a in airports:
        c, m = a["cfg"], a["meta"]
        sub = c["index_sub"].format(cities=m["connection_cities"], flights=m["connection_flights"], home=m["home_cities"],
                                    weekly=a.get("weekly", 0))
        links.append(f'    <a class="rk-other" href="{pre}airports/{esc(c["slug"])}/">{esc(c["short"])} <span aria-hidden="true">›</span>'
                     f'<small>{esc(sub)}</small></a>')
    return ['  <section class="rk-box"><h2>주요 허브공항 모니터링</h2>',
            '    <p class="rk-sub">주요 도시 공항에서 한 항공사의 노선으로 이어지는 도시와 인천 직항을 정리합니다.</p>',
            '  <div class="rk-others">', *links, "  </div></section>"]


def load_airport(d: Path) -> dict:
    cfg = json.loads((d / "airport.json").read_text(encoding="utf-8"))
    conn = json.loads((d / "data" / "connections.json").read_text(encoding="utf-8"))
    meta = json.loads((d / "data" / "meta.json").read_text(encoding="utf-8"))
    return {"cfg": cfg, "conn": conn, "meta": meta}


def intl_flights(a: dict, hubs: list[dict]) -> list[dict]:
    """인천 직항 목록. 한국 쪽 시각·요일·주간 횟수는 해당 허브의 공항 공식 시간표(schedule_week)에서, 현지 쪽 시각은 airport.json 값.
    airport.json 의 intl 은 "flights"(여러 편, 2026-12-28~) 또는 옛 "out"/"in"(한 편, SLC) 형식."""
    it = a["cfg"]["intl"]
    if "flights" in it:
        fl = [dict(f) for f in it["flights"]]
    else:
        fl = [{"out": it["out"]["flight"], "in": it["in"]["flight"], "airline": a["cfg"]["airline"],
               "local_arr": it["out"]["local_time"], "local_dep": it["in"]["local_time"],
               "kr_dep": it["out"]["kr_time"], "kr_arr": it["in"]["kr_time"], "days": it["out"].get("days", "")}]
    hub = next((h for h in hubs if h["cfg"]["slug"] == it.get("hub")), None)
    for f in fl:
        f.setdefault("weekly", 7)
        if not hub:
            continue
        sw = hub["data"]["schedule_week"]
        r = next((r for r in sw if r.get("dir") == "OUT" and r.get("flight") == f["out"]), None)
        if r:
            f["kr_dep"], f["days"], f["weekly"] = r["kr_time"], r.get("days", ""), r.get("weekly") or 0
        r = next((r for r in sw if r.get("dir") == "IN" and r.get("flight") == f["in"]), None)
        if r:
            f["kr_arr"], f["in_days"] = r["kr_time"], r.get("days", "")
    return fl


def hhmm_bold(times: list[str], after: str) -> str:
    return " ".join(f"<b>{t}</b>" if t >= after else t for t in times)


LAND_50M_URL = "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/land-50m.json"  # 섬이 작은 공항(호놀룰루·타히티) 지도용


def render_airport_page(a: dict, hubs: list[dict]) -> str:
    """허브공항 모니터링 페이지: 핵심 지표 → 연계노선 지도 → 인천 직항(여러 편일 때) → 도시 표(같은 주/다른 주) → 목록 밖 노선 → 기준·출처.
    문구는 airport.json "labels"로 바꿀 수 있고, 없으면 SLC(미국 주 단위·델타) 문구를 쓴다."""
    c, conn, m = a["cfg"], a["conn"], a["meta"]
    pre = "../../"
    fl = intl_flights(a, hubs)
    after = c["intl"]["connect_after"]
    st = c["state_ko"]
    lab = c["connection_label"]
    L = c.get("labels", {})
    home_lab, away_lab = L.get("home", f"{st}주 안"), L.get("away", f"{st}주 밖")
    home_short = L.get("home_short", home_lab)
    region_col, unit = L.get("region_col", "주"), L.get("region_unit", "개 주")
    scope = L.get("scope", "국내선")
    extra_col = L.get("extra_col", "델타 본사 편")
    ko = L.get("brand_ko", {})
    home = [r for r in conn if r["in_home"]]
    away = [r for r in conn if not r["in_home"]]
    states: dict = {}
    for r in away:
        states[r["state_ko"]] = states.get(r["state_ko"], 0) + 1
    state_txt = " · ".join(f"{k} {v}" for k, v in sorted(states.items(), key=lambda x: (-x[1], x[0])))
    day = f'{int(m["date"][5:7])}/{int(m["date"][8:])}({m["weekday"]})'

    def row(r: dict) -> str:
        cls = "home" if r["in_home"] else "out"
        ml = f'{r["mainline_flights"]}편' if r["mainline_flights"] else '<span class="ap-muted">없음</span>'
        return (f'      <tr class="{cls}"><td class="ap-city">{esc(r["city_ko"])}<small>{esc(r["airport_en"])}</small></td>'
                f'<td class="ap-st">{esc(r["state_ko"])}</td><td>{esc(r["code"])}</td><td class="ap-n">{r["flights"]}</td>'
                f'<td class="ap-times">{hhmm_bold(r["times"], after)}</td><td class="ap-ac ap-hide-sm">{esc(r["aircraft"]).replace("/", "/<wbr>")}</td>'
                f'<td class="ap-n ap-hide-sm">{ml}</td></tr>')

    def grp(rows: list[dict], cls: str, title: str) -> list[str]:
        n = sum(r["flights"] for r in rows)
        return [f'      <tr class="grp {cls}"><td colspan="7">{esc(title)} · {len(rows)}곳<small>하루 {n}편</small></td></tr>'] + [row(r) for r in rows]

    def badge(s: str) -> str:
        k = "new" if s.startswith("신규") else ("pause" if "운휴" in s or "계절" in s else "")
        return f'<span class="ap-badge {k}">{esc(s)}</span>'

    def brand(s: str) -> str:
        name, _, n = s.rpartition(" ")
        return f"{ko.get(name, name)} {n}편"

    auto = [f'      <tr><td class="ap-city">{esc(w["city_ko"])}<small>{esc(w["code"])}</small></td><td class="ap-st">{esc(w["state_ko"])}</td>'
            f'<td>{badge("다른 항공사만")}</td><td>하루 {w["flights"]}편 · {esc(", ".join(brand(x) for x in w["airlines"]))}</td>'
            f'<td class="ap-hide-sm">운항 편명 기록 {esc(day)}</td></tr>' for w in m.get("home_others", [])]
    watch = auto + [f'      <tr><td class="ap-city">{esc(w["city_ko"])}<small>{esc(w["code"])}</small></td><td class="ap-st">{esc(w["state_ko"])}</td>'
             f'<td>{badge(w["status"])}</td><td>{esc(w["detail"])}</td>'
             f'<td class="ap-hide-sm">{f"<a href=\"{esc(w["url"])}\">{esc(w["source"])}</a>" if w["url"] else esc(w["source"])}</td></tr>' for w in c["watch"]]
    src = "".join(f'<li><span>{esc(s["name"])} <span class="ab-dl-m">· {esc(s["what"])}</span></span>'
                  f'<span>{f"<a href=\"{esc(s["url"])}\">열기</a>" if s["url"] else ""}</span></li>' for s in c["sources"])
    hub_short = c["short"].split()[0]
    ap_data = {"hub": {"code": c["code"], "name": c["name"], "short": hub_short, "xy": c["xy"]}, "label": lab,
               "land_url": asset("land-110m.json", pre), "land_hi": LAND_50M_URL if c.get("land") == "50m" else "",
               "proj": c.get("map", "us"), "fit_exclude": c.get("map_fit_exclude", []), "extra_label": extra_col, "extra_none": L.get("extra_none", f"{lab}만 운항"),
               "rows": [{k: r[k] for k in ("code", "city_ko", "state_ko", "in_home", "lat", "lon", "flights", "times", "aircraft", "mainline_flights")} for r in conn]}
    code = c["code"]
    weekly = sum(f["weekly"] for f in fl)
    if len(fl) == 1:
        o = fl[0]
        kpi_intl = (f'    <div class="ap-kpi"><span>인천 직항</span><b>{esc(o["out"])}<small>{esc(o.get("days") or "매일")}</small></b>'
                    f'<i>인천 {esc(o["kr_dep"])} → {esc(code)} {esc(o["local_arr"])}<br>귀국 {esc(o["in"])} {esc(code)} {esc(o["local_dep"])} → 인천 {esc(o["kr_arr"])}({esc(o.get("kr_arr_note", "다음 날"))})</i></div>')
    elif fl:
        names = []
        for f in fl:
            if f["airline"] not in names:
                names.append(f["airline"])
        kpi_intl = (f'    <div class="ap-kpi"><span>인천 직항</span><b>주 {weekly}<small>회 · {len(fl)}편</small></b>'
                    f'<i>{esc(" · ".join(names))}<br>{esc(code)} 도착 {esc(" · ".join(f["local_arr"] for f in fl))}(현지)</i></div>')
    else:
        kpi_intl = (f'    <div class="ap-kpi"><span>인천 직항</span><b>없음</b><i>{esc(c["intl"].get("none_note", ""))}</i></div>')
    intl_sec = []
    if len(fl) > 1:
        trs = [f'      <tr><td class="ap-city">{esc(f["out"])} · {esc(f["in"])}<small>{esc(f["airline"])}</small></td>'
               f'<td>{esc(f.get("days") or "매일")}</td><td class="ap-n ap-hide-sm">{f["weekly"]}</td>'
               f'<td class="ap-tt">인천 {esc(f.get("kr_dep", ""))} → <b>{esc(f["local_arr"])}</b></td>'
               f'<td class="ap-tt">{esc(f["local_dep"])} → 인천 {esc(f.get("kr_arr", ""))}<span class="ap-muted">({esc(f.get("kr_arr_note", "다음 날"))})</span></td></tr>' for f in fl]
        intl_sec = ['  <section class="rk-box">', f'    <h2>인천 직항 {len(fl)}편 · 주 {weekly}회</h2>',
                    f'    <p class="rk-sub">인천 쪽 시각·요일은 인천국제공항공사 시간표, {esc(code)} 쪽 시각은 운항 편명 기록의 예정 시각(현지)입니다. '
                    f'귀국편 요일은 가는 편과 다를 수 있습니다.</p>',
                    '    <div class="rk-wrap"><table class="ap-table">',
                    f'      <thead><tr><th>편명(가는 편 · 오는 편)</th><th>요일(가는 편)</th><th class="ap-n ap-hide-sm">주</th><th>가는 편 · {esc(code)} 도착</th><th>오는 편 · {esc(code)} 출발</th></tr></thead>',
                    "      <tbody>", *trs, "      </tbody>", "    </table></div>", "  </section>"]
    via = c["intl"].get("via") or []
    if not fl and via:  # 인천 직항이 없는 공항(타히티): 인천에서 갈 수 있는 경유 노선 (2026-12-28)
        trs = [f'      <tr><td class="ap-city">{esc(v["via"])}<small>{esc(v["kr"])}</small></td>'
               f'<td>{esc(v["flight"])}<small class="ap-muted" style="display:block">{esc(v["airline"])}</small></td><td>{esc(v["days"])}</td>'
               f'<td class="ap-tt">{esc(v["dep"])} → <b>{esc(v["arr"])}</b></td><td class="ap-tt ap-hide-sm">{esc(v["back"])}</td></tr>' for v in via]
        intl_sec = ['  <section class="rk-box">', f'    <h2>인천에서 가는 길 · 경유 노선 {len(via)}곳</h2>',
                    f'    <p class="rk-sub">인천 직항이 없어, 인천에서 직항이 있는 공항을 거쳐 {esc(code)}로 갑니다. 시각은 현지 예정 시각(운항 편명 기록)입니다.</p>',
                    '    <div class="rk-wrap"><table class="ap-table">',
                    f'      <thead><tr><th>경유지(인천에서)</th><th>편명</th><th>요일</th><th>가는 편 · {esc(code)} 도착</th><th class="ap-hide-sm">오는 편</th></tr></thead>',
                    "      <tbody>", *trs, "      </tbody>", "    </table></div>", "  </section>"]
    if "table_note" in L:
        tnote = L["table_note"].format(**m)
    else:
        tnote = (f'같은 날 델타 편명으로 가는 미국 국내 도시는 모두 {m["domestic_cities_all"]}곳으로, '
                 f'{lab} {m["connection_cities"]}곳(그중 {m["both_cities"]}곳은 델타 본사 편도 운항)과 델타 본사 편만 가는 {m["mainline_only_cities"]}곳입니다.')
    basis = L.get("basis") or (f'편명이 {c["collect"]["airline_prefix"]}로 시작하고 {lab}로 운항하는 미국 국내선만 셉니다. '
                               '공항이 공개하는 항공사별 표는 지역 항공사가 여러 항공사 이름으로 운항하는 편을 합쳐 보여 줘, 노선 목록은 편명 기록으로 정했습니다. '
                               f'인천 쪽 시각은 인천국제공항공사 시간표, {code} 쪽 시각은 편명 기록의 예정 시각입니다.')
    parts = [
        head(f'{c["short"]} 허브공항 모니터링 — 항공 데이터 허브', f'{c["name"]} {c["airline"]} {lab} {scope} 연계 도시', pre),
        f'<link rel="stylesheet" href="{asset("airport.css", pre)}">',
        f'<script src="{D3_URL}"></script>',
        f'<script src="{TOPOJSON_URL}"></script>',
        "</head>", "<body>", '<div id="dash-root">', '<main class="hub-index ap-page">',
        f'  <div class="ab-topbar"><p class="ab-crumb"><a href="{pre}">‹ 항공 데이터 허브</a></p>{FS_PILL}</div>',
        f'  <h1 class="ab-title">{esc(c["short"])} 허브공항 모니터링</h1>',
        f'  <p class="ab-lead">{esc(c["lead"])}</p>',
        f'  {BYLINE}',
        '  <div class="ap-kpis">',
        f'    <div class="ap-kpi"><span>{esc(L.get("kpi_cities", f"{lab} 국내 도시"))}</span><b>{m["connection_cities"]}<small>곳</small></b><i>{esc(day)} 하루 운항 기준</i></div>',
        f'    <div class="ap-kpi"><span>{esc(L.get("kpi_split", f"{st}주 안 · 밖"))}</span><b>{len(home)} · {len(away)}</b><i>{esc(away_lab)}은 {len(states)}{esc(unit)}</i></div>',
        f'    <div class="ap-kpi"><span>하루 출발</span><b>{m["connection_flights"]}<small>편</small></b><i>{esc(L.get("kpi_flights_note", f"{lab}만, 본사 편 제외"))}</i></div>',
        kpi_intl,
        "  </div>",
        '  <section class="rk-box">',
        f'    <h2>{esc(lab)} 연계노선 지도</h2>',
        f'    <p class="rk-sub">{esc(code)}에서 출발하는 {esc(lab)} {esc(scope)}입니다. 선이 굵을수록 하루 편수가 많습니다. 점이나 선에 마우스를 올리면 편수·출발 시각·기종이 나옵니다.'
        f'{" 아래 표의 보기 단추를 누르면 지도도 그 범위로 맞춰집니다." if c.get("map") == "world" else ""}{esc(L.get("map_note", ""))}</p>',
        '    <div id="ap-map" class="ap-map"></div>',
        f'    <div class="ap-legend"><span><i class="ap-sw-hub"></i>{esc(c["short"])}</span><span><i class="ap-sw-home"></i>{esc(home_lab)}</span>'
        f'<span><i class="ap-sw-out"></i>{esc(away_lab)}</span></div>',
        "  </section>",
        *intl_sec,
        '  <section class="rk-box">',
        f'    <h2>{esc(lab)} {esc(scope)} {m["connection_cities"]}개 도시</h2>',
        f'    <p class="rk-sub">{esc(c["connection_desc"])}입니다. 출발 시각은 {esc(code)} 현지 시각, 편수는 {esc(day)} 하루 기준입니다. '
        f'<b>굵은 시각</b>은 인천편 당일 연결 후보입니다.</p>',
        '    <div class="ap-filter" role="group" aria-label="보기">'
        f'<button type="button" data-f="all" aria-pressed="true">전체 {len(conn)}</button>'
        f'<button type="button" data-f="home" aria-pressed="false">{esc(home_lab)} {len(home)}</button>'
        f'<button type="button" data-f="out" aria-pressed="false">{esc(away_lab)} {len(away)}</button></div>',
        f'    <p class="ap-states">{esc(away_lab)} {len(states)}{esc(unit)}: {esc(state_txt)}</p>',
        '    <div class="rk-wrap"><table id="ap-table" class="ap-table" data-f="all">',
        f'      <thead><tr><th>도시</th><th>{esc(region_col)}</th><th>공항</th><th class="ap-n">하루</th><th>출발 시각(현지)</th>'
        f'<th class="ap-hide-sm">기종</th><th class="ap-n ap-hide-sm">{esc(extra_col)}</th></tr></thead>',
        "      <tbody>",
        *grp(home, "home", home_lab), *grp(away, "out", away_lab),
        "      </tbody>", "    </table></div>",
        f'    <p class="rk-note">{esc(c["intl"]["connect_note"])} {esc(tnote)}</p>',
        "  </section>",
        *(['  <section class="rk-box">',
           f'    <h2>{esc(L.get("watch_title", f"목록 밖 {st}주 공항 · 신규·계절 노선"))}</h2>',
           f'    <p class="rk-sub">{esc(day)} 하루 {esc(lab)} 운항에 없어 위 {m["connection_cities"]}곳에 들지 않은 곳입니다.</p>',
           '    <div class="rk-wrap"><table class="ap-table">',
           f'      <thead><tr><th>도시</th><th>{esc(region_col)}</th><th>상태</th><th>내용</th><th class="ap-hide-sm">출처</th></tr></thead>',
           "      <tbody>", *watch, "      </tbody>", "    </table></div>",
           "  </section>"] if watch else []),  # 목록 밖 공항이 없으면 상자째 뺀다
        '  <section class="rk-box">',
        f'    <h2>기준 · 출처{" · 내려받기" if OFFER_DOWNLOADS else ""}</h2>',
        f'    <p class="rk-sub">{esc(basis)} {esc(m["collected_at"][:10])} 조회.</p>',
        f'    <ul class="ab-dl">{src}'
        + (f'<li><span>{esc(lab)} 도시 목록 <span class="ab-dl-m">· {len(conn)}행 · {esc(m["date"])}</span></span>'
           '<span><a href="data/connections.csv" download>CSV</a><a href="data/connections.json">JSON</a></span></li>' if OFFER_DOWNLOADS else "")
        + '</ul>',
        "  </section>",
        "</main>",
        '<footer class="site-foot">', f'  <span>{esc(lab)} 운항 기준 {esc(m["date"])}</span>', "</footer>",
        "</div>",
        f"<script>window.AP={json.dumps(ap_data, ensure_ascii=False)};</script>",
        f'<script src="{asset("airport.js", pre)}"></script>',
        "</body>", "</html>",
    ]
    return "\n".join(parts) + "\n"


def render_rank_page(hubs: list[dict], kind: str, airports: list[dict] | None = None) -> str:
    """인덱스 페이지: 순위표가 곧 허브 목록. kind = kto(한국인 목적지, 메인) | air(출발 국가별 항공 여객) — 2026-12-09 EJ."""
    K = RANK_KINDS[kind]
    pre = K["prefix"]
    rank = json.loads(K["file"].read_text(encoding="utf-8"))
    rm = rank["meta"]
    by_country = {}
    for h in hubs:
        for cn, sel in K["selectors"](h["cfg"]).items():
            by_country[cn] = (h, sel)
    top = rank["top"]
    mx = max(r["visitors"] for r in top)
    rows, linked = [], set()
    for r in top:
        hs = by_country.get(r["country"])
        y = r.get("yoy")
        ytxt = "—" if y is None else f"{y:+.1f}%"
        ycls = "" if y is None else (" up" if y >= 0 else " dn")
        bar = f'<span class="rk-bar"><i style="width:{r["visitors"] / mx * 100:.1f}%"></i></span>'
        if hs:
            h, sel = hs
            c = h["cfg"]
            linked.add(c["slug"])
            href = pre + esc(c["slug"]) + "/"
            name = f'<a href="{href}">{esc(r["country"])}</a>'
            hubc = (f'<a class="rk-chip" href="{href}">{esc(c.get("nav_name", c["R"]))} 허브 <span aria-hidden="true">›</span></a>'
                    f'<span class="rk-wk">한국 출발 주 {hub_weekly(h, sel):,}회</span>')
        else:
            name = esc(r["country"])
            hubc = '<span class="rk-chip off">허브 없음</span>'
        rows.append(f'      <tr class="{"has" if hs else "no"}"><td class="rk-n">{r["rank"]}</td><td class="rk-c">{name}</td>'
                    f'<td class="rk-v">{bar}<span class="rk-num">{r["visitors"]:,}</span><span class="rk-y2{ycls}">{ytxt}</span></td>'
                    f'<td class="rk-y{ycls}">{ytxt}</td><td class="rk-h">{hubc}</td></tr>')
    n_has = sum(1 for r in top if r["country"] in by_country)

    others = []
    for h in sorted(hubs, key=lambda x: -hub_weekly(x, all_dest=True)):  # 시안대로 주간 운항이 많은 허브부터
        c = h["cfg"]
        if c["slug"] in linked:
            continue
        ranks = sorted(((cn, rank["all_ranks"][cn]) for cn in K["selectors"](c) if cn in rank["all_ranks"]), key=lambda x: x[1])
        why = "·".join(f"{cn} {k}위" for cn, k in ranks) if ranks else "목적지 통계 없음"
        others.append(f'    <a class="rk-other" href="{pre}{esc(c["slug"])}/">{esc(c.get("nav_name", c["R"]))} 허브 <span aria-hidden="true">›</span>'
                      f'<small>{esc(why)} · 한국 출발 주 {hub_weekly(h, all_dest=True):,}회</small></a>')

    period = rm["period_label"]
    months_only = period.split(" ")[-1]
    script = ("<script>document.querySelectorAll('.rk-filter button').forEach(function(b){b.addEventListener('click',function(){"
              "document.querySelectorAll('.rk-filter button').forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false');});"
              "document.getElementById('rk-table').dataset.f=b.dataset.f;});});</script>")

    parts = [
        head(K["html_title"], K["desc"], pre),
        "</head>",
        "<body>",
        '<div id="dash-root">',
        '<main class="hub-index">',
        f'  <div class="ab-topbar">{FS_PILL}</div>',
        '  <h1 class="ab-title">항공 데이터 허브</h1>',
        f'  <p class="ab-lead">{esc(K["lead"])}</p>',
        rank_switch(kind, pre),
        '  <section class="rk-box" aria-labelledby="rk-title">',
        f'    <h2 id="rk-title">{esc(K["h2"])} · {esc(period)} 누적</h2>',
        f'    <p class="rk-sub">{esc(K["sub"])}</p>',
        '    <div class="rk-filter" role="group" aria-label="보기">'
        f'<button type="button" data-f="all" aria-pressed="true">전체 {len(top)}</button>'
        f'<button type="button" data-f="has" aria-pressed="false">허브 있음 {n_has}</button>'
        f'<button type="button" data-f="no" aria-pressed="false">허브 없음 {len(top) - n_has}</button></div>',
        '    <div class="rk-wrap"><table id="rk-table" data-f="all">',
        f'      <thead><tr><th class="rk-n"><span class="sr">순위</span></th><th>{K.get("country_col") or ("목적지" if kind == "kto" else "도착 국가")}</th><th>{esc(K["col"])}({esc(months_only)})</th>'
        '<th class="rk-y">전년 대비</th><th>항공 데이터 허브</th></tr></thead>',
        "      <tbody>",
        *rows,
        "      </tbody>",
        "    </table></div>",
        f'    <p class="rk-note">{rank_note(kind, rank)}</p>',
        "  </section>",
    ]
    if others:
        parts += [f'  <section class="rk-box"><h2>{esc(K["others_title"])}</h2>', '  <div class="rk-others">', *others, "  </div></section>"]
    parts += airport_box(airports or [], pre)
    parts += [
        "</main>",
        '<footer class="site-foot">',
        "  <span>공항 공식 시간표(인천국제공항공사·한국공항공사) 기준</span>",
        "</footer>",
        "</div>",
        script,
        "</body>",
        "</html>",
    ]
    return "\n".join(parts) + "\n"


def render_region_page(hubs: list[dict], airports: list[dict] | None = None) -> str:
    """네 번째 인덱스: 지역별로 묶은 허브 표 (2026-12-23 EJ가 시안 ①을 고름)."""
    pre = "../"
    today = datetime.now(timezone(timedelta(hours=9))).date()
    by_slug = {h["cfg"]["slug"]: h for h in hubs}
    groups = [(name, [by_slug[s] for s in slugs if s in by_slug]) for name, slugs in REGIONS]
    placed = {s for _, slugs in REGIONS for s in slugs}
    rest = [h for h in hubs if h["cfg"]["slug"] not in placed]
    if rest:
        groups.append(("기타", rest))
    stat = {}
    for h in hubs:
        out = [r for r in h["data"]["schedule_week"] if r.get("dir") == "OUT"]
        wm = (h["data"]["week_meta"] or [{}])[0]
        start = wm.get("start", "")
        stale = bool(start) and (today - date.fromisoformat(start)).days > STALE_DAYS
        stat[h["cfg"]["slug"]] = {"w": hub_weekly(h, all_dest=True), "ap": len({r["ph_code"] for r in out}),
                                  "al": len({r["airline"] for r in out}), "week": wm.get("label", ""), "stale": stale}
    mx = max(s["w"] for s in stat.values()) or 1
    rows = []
    for name, hs in groups:
        if not hs:
            continue
        hs = sorted(hs, key=lambda h: -stat[h["cfg"]["slug"]]["w"])
        tot = sum(stat[h["cfg"]["slug"]]["w"] for h in hs)
        rows.append(f'      <tr class="rg-row"><td colspan="6">{esc(name)}<span>허브 {len(hs)} · 한국 출발 주 {tot:,}회</span></td></tr>')
        for h in hs:
            c, s = h["cfg"], stat[h["cfg"]["slug"]]
            cs = c.get("rank_countries", [])
            ctry = "·".join(cs) if len(cs) > 1 else ""
            rows.append(f'      <tr class="has"><td class="rk-h"><a class="rk-chip" href="{pre}{esc(c["slug"])}/">{esc(c.get("nav_name", c["R"]))} 허브 <span aria-hidden="true">›</span></a>'
                        f'{f"<small class=\"rg-ct2\">{esc(ctry)}</small>" if ctry else ""}</td>'
                        f'<td class="rg-ct rg-hs">{esc(ctry)}</td>'
                        f'<td class="rg-w"><span class="rk-bar"><i style="width:{s["w"] / mx * 100:.1f}%"></i></span><span class="rk-num">{s["w"]:,}</span></td>'
                        f'<td class="rg-n rg-hs">{s["ap"]}</td><td class="rg-n rg-hs">{s["al"]}</td>'
                        f'<td class="rg-wk rg-hs{" stale" if s["stale"] else ""}">{esc(s["week"])}</td></tr>')
    n_hubs = sum(len(hs) for _, hs in groups)
    parts = [
        head("항공 데이터 허브 — 지역별 허브", "지역별로 묶은 나라별 한국 직항 운항·기종·좌석 데이터 허브", pre),
        "</head>", "<body>", '<div id="dash-root">', '<main class="hub-index">',
        f'  <div class="ab-topbar">{FS_PILL}</div>',
        '  <h1 class="ab-title">항공 데이터 허브</h1>',
        '  <p class="ab-lead">지역을 골라 나라별 허브로 바로 들어갑니다. 각 허브는 한국과 오가는 직항의 주간 운항·항공편 상세·기종별 좌석·신규 노선을 같은 형식으로 정리합니다.</p>',
        rank_switch("reg", pre),
        '  <section class="rk-box" aria-labelledby="rk-title">',
        f'    <h2 id="rk-title">지역별 항공 데이터 허브 · 허브 {n_hubs}곳</h2>',
        '    <p class="rk-sub">허브 이름을 누르면 그 허브로 갑니다. 숫자는 각 허브의 기준 주간(공항 공식 시간표) 한국 출발 직항 횟수입니다.</p>',
        '    <div class="rk-wrap"><table id="rk-table" class="rg-table" data-f="all">',
        '      <thead><tr><th>허브</th><th class="rg-hs">나라·지역</th><th>한국 출발 직항(주)</th><th class="rg-n rg-hs">취항 공항</th><th class="rg-n rg-hs">항공사</th><th class="rg-hs">기준 주간</th></tr></thead>',
        "      <tbody>", *rows, "      </tbody>", "    </table></div>",
        f'    <p class="rk-note">취항 공항·항공사는 한국 출발편 기준입니다. 공동운항은 실제 운항 항공사로만 셉니다. '
        f'<span class="rg-stale-key">주황</span> 기준 주간은 스케줄을 받은 지 {STALE_DAYS}일이 넘은 허브입니다.</p>',
        "  </section>",
    ]
    parts += airport_box(airports or [], pre)
    parts += ["</main>", '<footer class="site-foot">',
              "  <span>공항 공식 시간표(인천국제공항공사·한국공항공사) 기준</span>", "</footer>", "</div>", "</body>", "</html>"]
    return "\n".join(parts) + "\n"


def main() -> None:
    check_only = "--check" in sys.argv
    hubs = sorted((load_hub(d) for d in HUBS.iterdir() if (d / "hub.json").exists()), key=lambda h: (h["cfg"].get("order", 99), h["cfg"]["slug"]))
    airports = sorted((load_airport(d) for d in AIRPORTS.iterdir() if (d / "airport.json").exists()), key=lambda a: (a["cfg"].get("order", 99), a["cfg"]["slug"])) if AIRPORTS.exists() else []
    for a in airports:  # 목록 상자 부제의 '인천 직항 주 n회'
        a["weekly"] = sum(f["weekly"] for f in intl_flights(a, hubs))
    files: dict[str, str] = {"index.html": render_rank_page(hubs, "air", airports), f"{KTO_PAGE}/index.html": render_rank_page(hubs, "kto", airports),
                             f"{INB_PAGE}/index.html": render_rank_page(hubs, "inb", airports),
                             f"{OLD_AIR_PAGE}/index.html": redirect_page("../")}
    files[f"{REG_PAGE}/index.html"] = render_region_page(hubs, airports)
    files.update({f"{old}/index.html": redirect_page(f"../{new}/") for old, new in OLD_HUB_PAGES.items()})
    for a in airports:
        slug = a["cfg"]["slug"]
        files[f"airports/{slug}/index.html"] = render_airport_page(a, hubs)
        if OFFER_DOWNLOADS:  # 공항 페이지 화면은 데이터를 페이지 안에 담으므로 파일은 내려받기용
            files[f"airports/{slug}/data/connections.json"] = json.dumps(a["conn"], ensure_ascii=False, indent=1) + "\n"
            files[f"airports/{slug}/data/connections.csv"] = to_csv([{**r, "times": " ".join(r["times"])} for r in a["conn"]])
    for a in ASSETS:
        files[f"assets/{a}"] = (TPL / a).read_text(encoding="utf-8")
    for h in hubs:
        slug = h["cfg"]["slug"]
        files[f"{slug}/index.html"] = render_hub(h)
        for ds in DATASETS:
            files[f"{slug}/data/{ds}.json"] = json.dumps(h["data"][ds], ensure_ascii=False, indent=1) + "\n"
            if OFFER_DOWNLOADS and h["data"][ds]:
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
    for a in airports:  # 공항 페이지 data 폴더도 (내려받기를 끄면 통째로 없어짐)
        shutil.rmtree(SITE / "airports" / a["cfg"]["slug"] / "data", ignore_errors=True)
    for old in OLD_HUB_PAGES:  # 옛 허브 주소에는 넘겨주는 페이지만 남긴다
        shutil.rmtree(SITE / old / "data", ignore_errors=True)
    for rel, text in files.items():
        p = SITE / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    print(f"빌드 완료: 허브 {len(hubs)}개, 파일 {len(files)}개, 금지 문자열·메일 주소 0건")
    for h in hubs:
        print(f"  {h['cfg']['slug']:<14} " + " ".join(f"{ds}={len(h['data'][ds])}" for ds in DATASETS))


if __name__ == "__main__":
    main()
