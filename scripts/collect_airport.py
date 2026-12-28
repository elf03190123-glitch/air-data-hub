"""허브공항 모니터링 — 한 항공사의 국내선 연계노선 하루치 수집.

  python -I scripts/collect_airport.py slc                       # 오늘(현지) 하루. 아직 끝나지 않은 날이면 어제
  python -I scripts/collect_airport.py slc --date 2026-12-10     # 현지 날짜 지정(조회 가능 범위: 대략 어제~내일)
  python -I scripts/collect_airport.py slc --src <json 폴더>      # 저장해 둔 출발 시간표 JSON으로 다시 만들기

입력: airports/<slug>/airport.json 의 "collect"
  code             공항 코드(SLC)
  airline_prefix   편명 앞 두 글자(DL). 운항사 표기가 맞아도 편명이 다르면 뺀다(지역 항공사 브랜드 표기에 다른 항공사 편명이 섞일 때)
  connection_name  지역 항공사 브랜드 이름(Delta Connection) — 이 이름으로 운항하는 국내선이 연계노선 목록
  home_state       같은 주로 묶을 주 코드(UT) — 주 이름·도시 한글 이름은 airports/<slug>/places.json
  utc_offset       공항 현지 표준시(시간). 날짜를 이 기준으로 자른다
  exclude_flights  하루 집계에서 뺄 편명(전세기 등)
  (선택, 2026-12-28 호놀룰루부터 — 없으면 SLC 방식)
  brands           연계노선으로 셀 운항 브랜드 이름 목록(["Hawaiian Airlines", "Alaska Airlines"]). 있으면 connection_name 대신 쓴다
  extra_brands     표의 오른쪽 열에 따로 셀 브랜드 목록(SLC는 ["Delta Air Lines"] = 델타 본사 편), 또는 "others" = 다른 여객 항공사 모두
  countries        목적지 나라 코드 목록(기본 ["US"]). 빈 목록이면 나라를 가리지 않는다
  airline_prefix   목록도 된다(["AS"])
  max_km           이 거리(km, 대권)보다 먼 목적지는 뺀다(스페인: 유럽·북아프리카만 보려고 대서양 횡단편 제외)
출력: airports/<slug>/data/connections.json, data/meta.json, collect_last.txt(요약, git 제외)

출처: Flightradar24 공항 출발 시간표(편명·운항 항공사·기종·예정 출발 시각). 공항 공식 「항공사별 국내선」 표는
지역 항공사 열(SkyWest 등)이 여러 항공사 브랜드를 합쳐 보여 줘 노선 확정에 쓰지 못한다 (2026-12-10).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
API = ("https://api.flightradar24.com/common/v1/airport.json?code={code}&plugin[]=schedule"
       "&plugin-setting[schedule][mode]=departures&plugin-setting[schedule][timestamp]={ts}&page={page}&limit=100")
AC_NAMES = {"E75L": "E175", "E75S": "E175", "CRJ7": "CRJ-550/700", "CRJ9": "CRJ-900", "CRJ2": "CRJ-200",
            "A319": "A319", "A320": "A320", "A321": "A321", "A21N": "A321neo", "B738": "B737-800", "B739": "B737-900ER",
            "BCS1": "A220-100", "BCS3": "A220-300", "B752": "B757-200", "B763": "B767-300ER", "B764": "B767-400ER", "A332": "A330-200",
            "A333": "A330-300", "A339": "A330-900neo", "A359": "A350-900", "B712": "B717-200", "B737": "B737-700",
            "B38M": "B737 MAX 8", "B39M": "B737 MAX 9", "A20N": "A320neo", "B788": "B787-8", "B789": "B787-9", "B78X": "B787-10",
            "B772": "B777-200", "B77W": "B777-300ER", "A35K": "A350-1000", "C208": "세스나 208", "AT76": "ATR 72-600",
            "AT75": "ATR 72-500", "AT72": "ATR 72", "AT46": "ATR 42-600", "AT45": "ATR 42-500", "DH8D": "Q400", "DHC6": "트윈 오터",
            "CRJX": "CRJ-1000", "E190": "E190", "E195": "E195", "E290": "E190-E2", "E295": "E195-E2", "A388": "A380-800"}
CARGO_BRANDS = ("Cargo", "FedEx", "UPS", "Atlas Air", "Kalitta", "DHL", "Jet Linx", "NetJets", "Amazon", "Western Global",
                "Cargolux", "ABX", "Wiggins", "Ameriflight", "ASL", "Swiftair", "West Atlantic", "Charter", "Corporate Air", "Kamaka")
# ↑ extra_brands "others"일 때 빼는 화물·전세·비즈니스기 브랜드(이름에 이 글자가 들어가면 뺌)


def ac_name(fl: dict) -> str:
    code = ((fl.get("aircraft") or {}).get("model") or {}).get("code", "")
    return AC_NAMES.get(code, code or "?")


def km(a, b) -> float:
    """두 점(경도, 위도) 사이 대권 거리(km)."""
    (x1, y1), (x2, y2) = [(math.radians(p[0]), math.radians(p[1])) for p in (a, b)]
    h = math.sin((y2 - y1) / 2) ** 2 + math.cos(y1) * math.cos(y2) * math.sin((x2 - x1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def fetch_page(code: str, ts: int, page: int) -> list[dict]:
    req = urllib.request.Request(API.format(code=code.lower(), ts=ts, page=page), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return d["result"]["response"]["airport"]["pluginData"]["schedule"]["departures"]["data"] or []


def load_items(code: str, src: Path | None, start: int, end: int) -> list[dict]:
    raw: list[dict] = []
    if src:
        for f in sorted(src.glob("*.json")):
            try:
                raw += json.loads(f.read_text(encoding="utf-8"))["result"]["response"]["airport"]["pluginData"]["schedule"]["departures"]["data"] or []
            except (KeyError, TypeError, json.JSONDecodeError):
                pass
    else:
        now = int(time.time())
        for step in (-1, 1):  # 과거 쪽(-1, -2 …)으로 날짜 시작까지, 미래 쪽(1, 2 …)으로 날짜 끝까지
            page = step
            while abs(page) <= 12:
                items = fetch_page(code, now, page)
                raw += items
                ts = [x["flight"]["time"]["scheduled"]["departure"] for x in items]
                if not items or (step < 0 and min(ts) < start) or (step > 0 and max(ts) > end):
                    break
                page += step
                time.sleep(1)
    uniq = {}
    for x in raw:
        fl = x["flight"]
        uniq[(fl["identification"]["number"]["default"], fl["identification"]["callsign"], fl["time"]["scheduled"]["departure"])] = fl
    return list(uniq.values())


def main() -> None:
    args = sys.argv[1:]
    slug = args[0]
    opt = lambda k: args[args.index(k) + 1] if k in args else None
    base = ROOT / "airports" / slug
    cfg = json.loads((base / "airport.json").read_text(encoding="utf-8"))
    C = cfg["collect"]
    places = json.loads((base / "places.json").read_text(encoding="utf-8"))
    tz = dt.timezone(dt.timedelta(hours=C["utc_offset"]))
    if opt("--date"):
        day = dt.date.fromisoformat(opt("--date"))
    else:
        day = dt.datetime.now(tz).date()
        if not opt("--src"):
            day -= dt.timedelta(days=1)  # 오늘 하루는 아직 끝나지 않아 어제를 기본으로 (FR24 과거 쪽은 하루 남짓 조회됨)
    start = int(dt.datetime.combine(day, dt.time(0, 0), tz).timestamp())
    end = start + 86400
    src = Path(opt("--src")) if opt("--src") else None
    items = load_items(C["code"], src, start, end)
    ts_all = [fl["time"]["scheduled"]["departure"] for fl in items]
    if not ts_all or min(ts_all) > start or max(ts_all) < end - 1800:
        raise SystemExit(f"{day} 하루가 다 들어 있지 않습니다(조회 범위 {dt.datetime.fromtimestamp(min(ts_all or [0]), tz)} ~ "
                         f"{dt.datetime.fromtimestamp(max(ts_all or [0]), tz)}). --date 를 바꿔 다시 실행하세요.")

    pre, conn_name = C["airline_prefix"], C["connection_name"]
    pres = tuple(pre) if isinstance(pre, list) else (pre,)
    brands = C.get("brands")
    extra = C.get("extra_brands")
    countries = C.get("countries", ["US"])
    excl = set(C.get("exclude_flights", []))
    rows: dict[str, dict] = {}
    skipped = []
    for fl in items:
        t = fl["time"]["scheduled"]["departure"]
        if not (start <= t < end):
            continue
        num = fl["identification"]["number"]["default"] or ""
        brand = (fl.get("airline") or {}).get("name") or ""
        d = fl["airport"]["destination"]
        if not d or d["code"]["iata"] == C["code"] or (countries and d["position"]["country"]["code"] not in countries):
            continue
        if C.get("max_km") and km(cfg["xy"], (d["position"]["longitude"], d["position"]["latitude"])) > C["max_km"]:
            continue
        if brands is None:  # SLC 방식: 브랜드 이름 앞 단어가 같은 편(Delta …)만, 연계 브랜드면 연계·아니면 본사
            if not brand.startswith(conn_name.split()[0]):
                continue
            kind = "conn" if brand == conn_name else "extra"
        elif brand in brands:
            kind = "conn"
        elif extra == "others":
            if not brand or any(k in brand for k in CARGO_BRANDS) or not num:
                continue
            kind = "other"
        elif extra and brand in extra:
            kind = "extra"
        else:
            continue
        if kind != "other" and (not num.startswith(pres) or num in excl):
            skipped.append(f"{num or fl['identification']['callsign']} {d['code']['iata']} ({brand})")
            continue
        c = d["code"]["iata"]
        r = rows.setdefault(c, {"code": c, "airport_en": d["name"], "lat": round(d["position"]["latitude"], 4),
                                "lon": round(d["position"]["longitude"], 4), "times": [], "aircraft": Counter(), "mainline": 0,
                                "operators": Counter(), "others": Counter()})
        hhmm = dt.datetime.fromtimestamp(t, tz).strftime("%H:%M")
        if kind == "conn":
            r["times"].append(hhmm)
            r["aircraft"][ac_name(fl)] += 1
            r["operators"][((fl.get("owner") or {}).get("name")) or brand or "?"] += 1
        else:
            r["mainline"] += 1
            r["others"][brand] += 1

    conn = [r for r in rows.values() if r["times"]]
    missing = [r["code"] for r in conn if r["code"] not in places]
    if missing:
        raise SystemExit(f"places.json 에 없는 공항: {', '.join(missing)} — 주·도시 한글 이름을 넣고 다시 실행하세요.")
    out = []
    for r in conn:
        p = places[r["code"]]
        out.append({"code": r["code"], "city_ko": p["city_ko"], "state_ko": p["state_ko"], "state": p["state"],
                    "in_home": p["state"] == C["home_state"], "airport_en": r["airport_en"], "lat": r["lat"], "lon": r["lon"],
                    "flights": len(r["times"]), "times": sorted(r["times"]),
                    "aircraft": "/".join(a for a, _ in r["aircraft"].most_common()),
                    "operator": "/".join(o for o, _ in r["operators"].most_common()), "mainline_flights": r["mainline"],
                    "other_airlines": [f"{b} {n}" for b, n in r["others"].most_common()]})
    out.sort(key=lambda r: (not r["in_home"], r["state_ko"], -r["flights"], r["city_ko"]))
    # 같은 주(지역) 안인데 연계 항공사는 안 가고 다른 항공사만 가는 공항 — 페이지 '목록 밖' 표에 자동으로 붙는다
    home_others, unknown = [], []
    for r in rows.values():
        if r["times"]:
            continue
        p = places.get(r["code"])
        if p is None:
            unknown.append(f"{r['code']}({r['airport_en']})")
        elif p["state"] == C["home_state"]:
            home_others.append({"code": r["code"], "city_ko": p["city_ko"], "state_ko": p["state_ko"], "flights": r["mainline"],
                                "airlines": [f"{b} {n}" for b, n in r["others"].most_common()]})
    home_others.sort(key=lambda x: -x["flights"])
    meta = {"date": day.isoformat(), "weekday": "월화수목금토일"[day.weekday()], "collected_at": dt.datetime.now(tz).strftime("%Y-%m-%d %H:%M"),
            "connection_cities": len(out), "home_cities": sum(r["in_home"] for r in out), "connection_flights": sum(r["flights"] for r in out),
            "domestic_cities_all": len(rows), "mainline_only_cities": sum(1 for r in rows.values() if not r["times"]),
            "both_cities": sum(1 for r in rows.values() if r["times"] and r["mainline"]), "skipped_count": len(skipped),
            "source": "Flightradar24 공항 출발 시간표", "home_others": home_others}
    (base / "data").mkdir(exist_ok=True)
    (base / "data" / "connections.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (base / "data" / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines = [f"{C['code']} {day} ({meta['weekday']}) {conn_name}: 국내 {meta['connection_cities']}곳 "
             f"(같은 주 {meta['home_cities']}·다른 주 {meta['connection_cities'] - meta['home_cities']}), 하루 {meta['connection_flights']}편",
             f"{pre} 편명 국내 목적지 전체 {meta['domestic_cities_all']}곳 = 연계 {meta['connection_cities']} + 본사 편만 {meta['mainline_only_cities']} "
             f"(연계 중 본사 편도 있는 곳 {meta['both_cities']})", f"뺀 편: {', '.join(skipped) or '없음'}",
             f"같은 지역, 다른 항공사만: {', '.join(x['code'] + ' ' + str(x['flights']) for x in home_others) or '없음'}",
             f"places.json 에 없는 다른 항공사 목적지(무시함): {', '.join(unknown) or '없음'}", ""]
    lines += [f"  {r['code']} {r['state']} {r['city_ko']:<12} {r['flights']}편 {' '.join(r['times'])}  {r['aircraft']}  본사 {r['mainline_flights']}" for r in out]
    (base / "collect_last.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"완료: {meta['connection_cities']}곳 · {meta['connection_flights']}편, 요약은 airports/{slug}/collect_last.txt")


if __name__ == "__main__":
    main()
