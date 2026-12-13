
import FinanceDataReader as fdr
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

today = datetime.now(ZoneInfo("Asia/Seoul")).date()
end = today - timedelta(days=1)
start = end - timedelta(days=550)

stocks = fdr.StockListing("KRX")
stocks = stocks[stocks["Market"].isin(["KOSPI", "KOSDAQ"])]

print("전체 수집 대상:", len(stocks))

p = fdr.DataReader("005930", str(start), str(end))
p = p.sort_index().dropna(subset=["Close"])

assert len(p) >= 253, "데이터 부족"

c = p["Close"]

print("기준일:", p.index[-1])
print("삼성전자 종가:", c.iloc[-1])
print("50일선:", c.tail(50).mean())
print("150일선:", c.tail(150).mean())
print("200일선:", c.tail(200).mean())
print("데이터 수집 시험 성공")


print("자동 주식 분석 프로그램 준비 완료")
print("주식 자동 분석 2단계 시작")
  
