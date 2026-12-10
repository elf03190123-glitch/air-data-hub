"""세 번째 인덱스 '방한 외국인 국적별 순위' 데이터 만들기 → data/inbound_rank.json

  python -I scripts/inbound_rank.py --check     # exit 0 = 바뀔 자료 있음 / 1 = 그대로 / 2 = 오류
  python -I scripts/inbound_rank.py --update    # 다시 계산해 저장 (바뀐 게 없으면 쓰지 않음)
  python -I scripts/inbound_rank.py --update --src <로컬 korea-inbound.json>

출처: 시장 통계 사이트(market-data)의 방한 외래객 데이터
      https://elf03190123-glitch.github.io/market-data/data/korea-inbound.json
      (한국관광공사 「전체국가통계」 입국, 법무부 출입국 자료 기준 국적별 입국자)

기준 (2026-12-11 사용자 요청: 한국인 목적지 순위 페이지처럼 간략히)
  - 국적별 입국자(원자료 '국가' 행). 국제연합(UN) 여권은 나라가 아니라 뺀다. 중국은 한국계 중국인을 포함한 국가 합계.
  - 기간: 자료 최신월까지 그해 1월부터 누적 (한국 입국 통계는 달마다 모든 나라가 함께 나와 시차를 두지 않는다).
  - 전년 대비는 전년 같은 달 범위의 합과 비교한다. 월 값의 빈칸은 0(시장 통계 보드와 같음).
  - 나라 이름은 원자료 표기를 쓰되, 허브 이름과 맞춰야 하는 것만 화면용으로 고친다(DISPLAY).
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "inbound_rank.json"
URL = "https://elf03190123-glitch.github.io/market-data/data/korea-inbound.json"
TOP = 20
SKIP = {"국제연합"}
DISPLAY = {"아랍에미리트연합": "아랍에미리트"}


def load(src: str | None) -> dict:
    if src:
        return json.loads(Path(src).read_text(encoding="utf-8"))
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (air-data-hub rank builder)"})
    return json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8"))


def compute(src: dict) -> dict:
    meta, d = src["meta"], src["data"]
    as_of = meta["as_of"]
    year, end_m = int(as_of[:4]), int(as_of[5:])
    idx = {m: i for i, m in enumerate(d["months"])}
    cur = [f"{year}-{m:02d}" for m in range(1, end_m + 1)]
    prev = [f"{year - 1}-{m:02d}" for m in range(1, end_m + 1)]
    if any(m not in idx for m in cur + prev):
        raise SystemExit(f"자료에 없는 달이 있습니다: {[m for m in cur + prev if m not in idx]}")

    def total(vals: list, months: list[str]) -> int:
        return sum(vals[idx[m]] or 0 for m in months)

    rows, foreign, foreign_prev = [], None, None
    for r in d["rows"]:
        if r["k"] == "합계" and r["n"].startswith("외래객"):
            foreign, foreign_prev = total(r["m"], cur), total(r["m"], prev)
        if r["k"] != "국가" or r["n"] in SKIP:
            continue
        v = total(r["m"], cur)
        if not v:
            continue
        p = total(r["m"], prev)
        rows.append({"country": DISPLAY.get(r["n"], r["n"]), "region": r["r"], "visitors": v, "prev": p or None})
    if foreign is None:
        raise SystemExit("외래객 합계 행을 찾지 못했습니다")
    rows.sort(key=lambda r: -r["visitors"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r["yoy"] = round((r["visitors"] / r["prev"] - 1) * 100, 1) if r["prev"] else None
    top = rows[:TOP]
    period = f"{year}년 1월" if end_m == 1 else f"{year}년 1~{end_m}월"
    return {
        "meta": {"source": "한국관광공사 「전체국가통계」(입국)", "source_url": meta.get("source_url", ""), "basis": meta.get("basis", ""),
                 "data_as_of": as_of, "period_start": cur[0], "period_end": as_of, "period_label": period,
                 "foreign_total": foreign, "foreign_yoy": round((foreign / foreign_prev - 1) * 100, 1) if foreign_prev else None,
                 "top_share": round(sum(r["visitors"] for r in top) / foreign * 100, 1),
                 "countries": len(rows), "data_url": URL},
        "top": top,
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
