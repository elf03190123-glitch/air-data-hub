"""두 번째 인덱스 '출발 국가별 항공 여객 순위' 데이터 만들기 → data/air_rank.json

  python -I scripts/air_rank.py --check     # exit 0 = 바뀔 자료 있음 / 1 = 그대로 / 2 = 오류
  python -I scripts/air_rank.py --update    # 다시 계산해 저장 (바뀐 게 없으면 쓰지 않음)
  python -I scripts/air_rank.py --update --src <로컬 region-country.json>

출처: 시장 통계 사이트(market-data)의 출발편 항공 통계(국가·도시별)
      https://elf03190123-glitch.github.io/market-data/data/region-country.json
      (국토교통부 항공정보포털, 한국 공항 출발 국제선, 국가별)

기준 (2026-12-09 사용자 결정)
  - 출발 기준, 유임여객+환승여객(dep_mix). 국적 구분 없음(외국인·환승객 포함).
  - 기간: 자료 최신월까지 그해 1월부터 누적 (항공정보포털은 달마다 모든 나라가 함께 나와 시차를 두지 않는다).
    예: 최신월 2026-11 → 2026년 1~11월.
  - 전년 대비는 전년 같은 달 범위의 합과 비교한다.
  - 나라 이름은 항공정보포털 표기를 쓰되, 맞춤법이 다른 몇 개만 화면용으로 고친다(DISPLAY).
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "air_rank.json"
URL = "https://elf03190123-glitch.github.io/market-data/data/region-country.json"
VARIANT = "dep_mix"  # 출발 · 유임+환승
TOP = 20
DISPLAY = {"아랍에미레이트": "아랍에미리트", "포르투칼": "포르투갈", "키르기즈스탄": "키르기스스탄", "투르크매니스탄": "투르크메니스탄"}


def load(src: str | None) -> dict:
    if src:
        return json.loads(Path(src).read_text(encoding="utf-8"))
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (air-data-hub rank builder)"})
    return json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8"))


def compute(src: dict) -> dict:
    meta = src["meta"]
    d = src["data"]["DATA"][VARIANT]
    months = d["months"]  # "YYYYMM"
    last = months[-1]
    if last != meta["as_of"].replace("-", ""):
        raise SystemExit(f"최신월이 맞지 않습니다: months {last} / as_of {meta['as_of']}")
    year, end_m = int(last[:4]), int(last[4:])
    cur = [f"{year}{m:02d}" for m in range(1, end_m + 1)]
    prev = [f"{year - 1}{m:02d}" for m in range(1, end_m + 1)]
    idx = {m: i for i, m in enumerate(months)}
    if any(m not in idx for m in cur + prev):
        raise SystemExit(f"자료에 없는 달이 있습니다: {[m for m in cur + prev if m not in idx]}")

    rows = []
    for name, v in d["natMonthly"].items():
        if name == "한국":
            continue
        c = sum(v[idx[m]] or 0 for m in cur)
        p = sum(v[idx[m]] or 0 for m in prev)
        if c <= 0:
            continue
        rows.append({"country": DISPLAY.get(name, name), "source_name": name, "visitors": c, "prev": p or None})
    rows.sort(key=lambda r: -r["visitors"])
    total = d["ytd"][str(year)]["pass"] if str(year) in d.get("ytd", {}) else None
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r["yoy"] = round((r["visitors"] / r["prev"] - 1) * 100, 1) if r["prev"] else None
        r["share"] = round(r["visitors"] / total * 100, 1) if total else None
    period = f"{year}년 1월" if end_m == 1 else f"{year}년 1~{end_m}월"
    return {
        "meta": {"source": meta.get("source", ""), "source_url": meta.get("source_url", ""), "basis": "출발 · 유임여객+환승여객 · 국가별",
                 "data_as_of": meta["as_of"], "period_start": f"{year}-01", "period_end": f"{year}-{end_m:02d}", "period_label": period,
                 "countries_in_source": len(rows), "total_passengers": total, "data_url": URL},
        "top": rows[:TOP],
        "all_ranks": {r["country"]: r["rank"] for r in rows},
        "excluded": [],
    }


def main() -> None:
    args = sys.argv[1:]
    src = args[args.index("--src") + 1] if "--src" in args else None
    try:
        new = compute(load(src))
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"오류: {e}")
        raise SystemExit(2)
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else None
    changed = old != new
    label = new["meta"]["period_label"]
    if "--update" in args:
        if changed:
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(f"저장: {label} 누적 (자료 {new['meta']['data_as_of']}까지) 상위 {len(new['top'])}개")
        else:
            print(f"그대로: {label} 누적")
        return
    print(f"{'바뀜' if changed else '그대로'}: {label} 누적 (자료 {new['meta']['data_as_of']}까지)")
    raise SystemExit(0 if changed else 1)


if __name__ == "__main__":
    main()
