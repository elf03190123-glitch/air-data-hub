"""메인 페이지 '한국인 해외여행 목적지 순위' 데이터 만들기 → data/outbound_rank.json

  python -I scripts/outbound_rank.py --check     # exit 0 = 새 기간으로 바꿀 자료 있음 / 1 = 그대로 / 2 = 오류
  python -I scripts/outbound_rank.py --update    # 다시 계산해 저장 (바뀐 게 없으면 쓰지 않음)
  python -I scripts/outbound_rank.py --update --src <로컬 korea-outbound.json>

출처: 시장 통계 사이트(market-data)의 한국인 아웃바운드 데이터
      https://elf03190123-glitch.github.io/market-data/data/korea-outbound.json
      (한국관광공사 데이터랩 「국민 해외관광객 주요 목적지별 통계」, 목적지 국가 입국 통계 기준)

기간 규칙 (2026-12-09 사용자 결정)
  - 자료의 최신월(as_of)에서 두 달 전까지를 그해 1월부터 누적한다. 대부분 나라의 통계가 두 달 늦게 채워지기 때문.
    예: as_of 2026-10 → 2026년 1~8월, as_of 2026-11 → 1~9월. 매달 한 달씩 늘고, 화면은 제목의 기간만 바뀐다.
  - 기간 안에 값이 하나라도 빠진 나라는 순위에서 빼고 'excluded'에 적는다.
  - 전년 대비는 전년 같은 달 범위의 합과 비교한다.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "outbound_rank.json"
URL = "https://elf03190123-glitch.github.io/market-data/data/korea-outbound.json"
TOP = 20
LAG = 2  # 최신월에서 몇 달 전까지 셀지


def load(src: str | None) -> dict:
    if src:
        return json.loads(Path(src).read_text(encoding="utf-8"))
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (air-data-hub rank builder)"})
    return json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8"))


def shift(ym: str, months: int) -> str:
    y, m = map(int, ym.split("-"))
    t = y * 12 + (m - 1) + months
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def compute(src: dict) -> dict:
    meta, d = src["meta"], src["data"]
    as_of = meta["as_of"]
    end = shift(as_of, -LAG)
    year, end_m = int(end[:4]), int(end[5:])
    months = d["months"]
    cur = [f"{year}-{m:02d}" for m in range(1, end_m + 1)]
    prev = [f"{year - 1}-{m:02d}" for m in range(1, end_m + 1)]
    idx = {m: i for i, m in enumerate(months)}
    if any(m not in idx for m in cur + prev):
        raise SystemExit(f"자료에 없는 달이 있습니다: {[m for m in cur + prev if m not in idx]}")

    rows, excluded = [], []
    for name, c in d["c"].items():
        v = c["v"]
        vals = [v[idx[m]] for m in cur]
        if any(x is None for x in vals):
            if any(x for x in vals) or any(v[idx[m]] for m in prev):
                excluded.append(name)
            continue
        p = [v[idx[m]] for m in prev]
        ps = sum(x for x in p if x is not None) if all(x is not None for x in p) else None
        rows.append({"country": name, "region": c.get("g", ""), "visitors": sum(vals), "prev": ps})
    rows.sort(key=lambda r: -r["visitors"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r["yoy"] = round((r["visitors"] / r["prev"] - 1) * 100, 1) if r["prev"] else None
    period = f"{year}년 1월" if end_m == 1 else f"{year}년 1~{end_m}월"
    return {
        "meta": {"source": meta.get("source", ""), "source_url": meta.get("source_url", ""), "basis": meta.get("basis", ""),
                 "data_as_of": as_of, "period_start": cur[0], "period_end": end, "period_label": period,
                 "countries_in_source": len(d["c"]), "data_url": URL},
        "top": rows[:TOP],
        "all_ranks": {r["country"]: r["rank"] for r in rows},
        "excluded": sorted(excluded),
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
