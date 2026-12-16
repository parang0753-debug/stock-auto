import FinanceDataReader as fdr
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

today = datetime.now(ZoneInfo("Asia/Seoul"))
end = today - timedelta(days=1)
start = end - timedelta(days=550)

stocks = fdr.StockListing("KRX")

stocks = stocks[
    stocks["Market"].isin(["KOSPI", "KOSDAQ"])
]

codes = stocks["Code"].astype(str).str.zfill(6).tolist()
codes = codes[:20]
print("전체 조회 대상:", len(codes))

print("코스피·코스닥 전체 종목 이동평균선 검사 시작")
print("조회 종료일:", end.date())

passed = []
failed = []
errors = []

for code in codes:
    try:
        p = fdr.DataReader(code, str(start.date()), str(end.date()))
        p = p.sort_index().dropna(subset=["Close"])

        if len(p) < 220:
            errors.append((code, "200거래일 데이터 부족"))
            continue

        c = p["Close"]
        high_52w = c.tail(252).max()
        low_52w = c.tail(252).min()
        close = c.iloc[-1]
        ma50 = c.tail(50).mean()
        ma150 = c.tail(150).mean()
        ma200 = c.tail(200).mean()
        ma200_prev = c.iloc[-220:-20].mean()

        
        ok = (
            (close > ma50 > ma150 > ma200)
            and (ma200 > ma200_prev)
            and (close >= high_52w * 0.75)
            and (close >= low_52w * 1.30)
        )
        result = "1차 통과" if ok else "미통과"


        print(
            code, "기준일:", p.index[-1].date(),
            "종가:", round(close, 2),
            "50일:", round(ma50, 2),
            "150일:", round(ma150, 2),
            "200일:", round(ma200, 2),
            "결과:", result
        )

        if ok:
            passed.append(code)
        else:
            failed.append(code)

    except Exception as e:
        errors.append((code, str(e)))
        print(code, "조회 오류:", str(e))

print("검사 완료:", len(passed) + len(failed))
print("1차 통과:", passed)
print("미통과:", failed)
print("미검증:", errors)
print("주의: 10종목 이동평균선 1차 검사이며 전략 A 전체 검증은 아닙니다.")
