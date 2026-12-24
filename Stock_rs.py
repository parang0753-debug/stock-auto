
import csv
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = Path("scan_results")

def main():
    asof = (
        datetime.now(ZoneInfo("Asia/Seoul"))
        - timedelta(days=1)
    ).date().isoformat()

    source = ROOT / f"stage2_{asof}.csv"

    if not source.exists():
        files = sorted(ROOT.glob("stage2_*.csv"))
        if not files:
            raise FileNotFoundError("2단계 CSV 파일이 없습니다.")
        source = files[-1]

    with source.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    valid = []
    for row in rows:
        try:
            value = float(row.get("return_252d", ""))
            if value == value and abs(value) != float("inf"):
                valid.append((row, value))
        except (ValueError, TypeError):
            continue

    valid.sort(key=lambda item: item[1], reverse=True)
    total = len(valid)

    output = ROOT / f"rs_rank_{source.stem[7:]}.csv"

    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "rank", "code", "name", "market",
            "return_252d", "rs_percentile"
        ])

        for rank, (row, value) in enumerate(valid, 1):
            percentile = (
                round(100 * (total - rank) / (total - 1), 2)
                if total > 1 else 100.0
            )
            writer.writerow([
                rank,
                row.get("code", ""),
                row.get("name", ""),
                row.get("market", ""),
                value,
                percentile
            ])

    print("원본 파일:", source)
    print("순위 계산 대상:", total)
    print("RS 순위 파일:", output)
    print("상위 10종목:")
    for rank, (row, value) in enumerate(valid[:10], 1):
        print(rank, row.get("name"), row.get("code"), value)

if __name__ == "__main__":
    main()
