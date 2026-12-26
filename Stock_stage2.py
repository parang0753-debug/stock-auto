
import csv
import json
import time
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import FinanceDataReader as fdr
import pandas as pd

ROOT = Path("scan_results")
ROOT.mkdir(exist_ok=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=120)
    args = parser.parse_args()

    now = datetime.now(ZoneInfo("Asia/Seoul"))
    asof = str(now.date() - timedelta(days=1))
    start = str(now.date() - timedelta(days=550))

    output = ROOT / f"stage2_{asof}.csv"
    stocks = fdr.StockListing("KRX")
    stocks = stocks[
        stocks["Market"].isin(["KOSPI", "KOSDAQ"])
    ].copy()

    stocks["Code"] = stocks["Code"].astype(str).str.zfill(6)
    stocks = stocks.drop_duplicates("Code")

    existing = {}
    if output.exists():
        with output.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                existing[row["code"]] = row

    fields = [
        "code", "name", "market", "date",
        "return_252d", "avg_value_20d",
        "value_status", "data_status"
    ]

    processed = 0

    for stock in stocks.itertuples(index=False):
        code = str(stock.Code)

        if code in existing and existing[code]["data_status"] == "확인":
            continue

        if processed >= args.batch_size:
            break

        row = dict.fromkeys(fields, "")
        row["code"] = code
        row["name"] = str(stock.Name)
        row["market"] = str(stock.Market)
        row["value_status"] = "미검증"
        row["data_status"] = "미검증"

        try:
            p = fdr.DataReader(code, start, asof)
            p = p.sort_index()

            if "Close" not in p:
                raise ValueError("종가 데이터 없음")

            close = pd.to_numeric(
                p["Close"], errors="coerce"
            ).dropna()

            if len(close) < 253:
                raise ValueError("253거래일 데이터 부족")

            row["date"] = str(close.index[-1].date())
            row["return_252d"] = round(
                float(close.iloc[-1] / close.iloc[-253] - 1),
                8
            )

            # 실제 거래대금 Amount가 있는 경우에만 사용
            if "Amount" in p.columns:
                amount = pd.to_numeric(
                    p["Amount"], errors="coerce"
                ).dropna()

                if len(amount) >= 20:
                    avg = float(amount.tail(20).mean())
                    row["avg_value_20d"] = round(avg)
                    row["value_status"] = (
                        "30억 이상" if avg >= 3_000_000_000
                        else "30억 미만"
                    )

            row["data_status"] = (
                "거래대금 확인" if 
            row.get("avg_value_20d") not in
            ("", None)
                else "거래대금 미검증"
            )

        except Exception as e:
            row["data_status"] = "미검증: " + str(e)[:100]

        existing[code] = row
        processed += 1
        print(
            f"{len(existing)}/{len(stocks)}",
            code, row["data_status"],
            flush=True
        )

        with output.open(
            "w", encoding="utf-8-sig", newline=""
        ) as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(existing.values())

        time.sleep(0.1)

    summary = {
        "date": asof,
        "listing_count": len(stocks),
        "saved_count": len(existing),
        "remaining_count": len(stocks) - len(existing),
        "batch_processed": processed,
        "rs_rank_status": "전수 데이터 확인 후 계산 필요",
        "note": (
            "수정주가 여부, 적격 종목 제외, "
            "실제 거래대금 및 전체 RS 순위 추가 검증 필요"
        )
    }

    (ROOT / f"stage2_{asof}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))

if __name__ == "__main__":
    main()
