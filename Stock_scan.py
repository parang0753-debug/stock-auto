import argparse
import csv
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import FinanceDataReader as fdr
import pandas as pd

ROOT = Path('scan_results')
ROOT.mkdir(exist_ok=True)
FIELDS = ['code','name','market','status','reason','date','close','ma50','ma150','ma200','ma200_prev','high_52w','low_52w','avg_value20','momentum_12_2','return_252','source']


def eligible(stocks):
    df = stocks.copy()
    df['Code'] = df['Code'].astype(str).str.zfill(6)
    df = df[df['Code'].str.fullmatch(r'\d{6}')]
    df = df[df['Market'].isin(['KOSPI','KOSDAQ'])]
    # Conservative name-based exclusions. Listing flags and trading halt need independent verification.
    name = df['Name'].fillna('').astype(str)
    df = df[~name.str.contains(r'스팩|SPAC|리츠|REIT|ETF|ETN', case=False, regex=True)]
    df = df[~name.str.contains(r'우$|우B$|우C$|우\d|우선주', regex=True)]
    return df.drop_duplicates('Code').sort_values('Code')


def load_existing(path):
    if not path.exists():
        return {}
    with path.open(encoding='utf-8-sig', newline='') as f:
        return {r['code']:r for r in csv.DictReader(f)}


def save_rows(path, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows.values())
    os.replace(tmp,path)


def scan(code, name, market, start, end):
    row = dict.fromkeys(FIELDS, '')
    row.update(code=code,name=name,market=market,source='FinanceDataReader')
    try:
        p = fdr.DataReader(code, start, end).sort_index()
        if 'Close' not in p or len(p.dropna(subset=['Close'])) < 273:
            row.update(status='미검증',reason='252거래일 수익률 및 200일선 비교용 데이터 부족')
            return row
        p = p.dropna(subset=['Close'])
        c = pd.to_numeric(p['Close'], errors='coerce').dropna()
        if len(c) < 273:
            row.update(status='미검증',reason='가격 데이터 부족')
            return row
        close=float(c.iloc[-1]); ma50=float(c.iloc[-50:].mean()); ma150=float(c.iloc[-150:].mean())
        ma200=float(c.iloc[-200:].mean()); ma200_prev=float(c.iloc[-220:-20].mean())
        high=float(c.iloc[-252:].max()); low=float(c.iloc[-252:].min())
        row.update(date=str(c.index[-1].date()),close=round(close,3),ma50=round(ma50,3),ma150=round(ma150,3),ma200=round(ma200,3),ma200_prev=round(ma200_prev,3),high_52w=round(high,3),low_52w=round(low,3),return_252=round(close/float(c.iloc[-253])-1,6),momentum_12_2=round(float(c.iloc[-43])/float(c.iloc[-253])-1,6))
        if {'Volume'}.issubset(p.columns):
            vol = pd.to_numeric(p['Volume'], errors='coerce')
            # Close*Volume is only an approximation, NOT verified exchange turnover.
            # Leave avg_value20 blank rather than mislabeling this as actual turnover.
        condition=(close>ma50>ma150>ma200 and ma200>ma200_prev and close>=high*.75 and close>=low*1.30)
        row.update(status='1차 통과' if condition else '1차 미통과',reason='이동평균선·52주 종가 범위만 검증; 수정주가·시장전체 RS·실제 거래대금·거래상태 미검증')
    except Exception as exc:
        row.update(status='미검증',reason=str(exc)[:400])
    return row


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--batch-size',type=int,default=120)
    ap.add_argument('--max-seconds',type=int,default=1200)
    args=ap.parse_args()
    now=datetime.now(ZoneInfo('Asia/Seoul'))
    # Fixed date for a given daily run; prior closed calendar day, with latest available trading date validated per row.
    asof=(now.date()-timedelta(days=1)).isoformat()
    start=(now.date()-timedelta(days=650)).isoformat()
    path=ROOT/f'{asof}.csv'
    print('조회 기준 상한:',asof,flush=True)
    try:
        listing=eligible(fdr.StockListing('KRX'))
    except Exception as exc:
        raise RuntimeError('KRX 종목 목록 조회 실패: '+str(exc)) from exc
    existing=load_existing(path)
    # Retry previously unverified entries only on a future run (not within this run).
    pending=[(str(r.Code),str(r.Name),str(r.Market)) for r in listing.itertuples(index=False) if str(r.Code) not in existing]
    print('목록 수(이름 기반 1차 제외 후):',len(listing),'기존 결과:',len(existing),'미처리:',len(pending),flush=True)
    start_clock=time.monotonic(); processed=0
    for code,name,market in pending:
        if processed>=args.batch_size or time.monotonic()-start_clock>=args.max_seconds:
            break
        existing[code]=scan(code,name,market,start,asof)
        processed+=1
        save_rows(path,existing)
        print(f'{len(existing)}/{len(listing)} {code} {existing[code]["status"]}',flush=True)
        time.sleep(.1)
    complete=len(existing)>=len(listing)
    meta={'date':asof,'listing_count':len(listing),'processed_count':len(existing),'remaining_count':max(0,len(listing)-len(existing)),'batch_processed':processed,'complete_first_pass':complete,'note':'전체 전략 A 검증 아님: 보통주 적격성/거래정지/수정주가/실제 거래대금/RS/공시 미검증'}
    (ROOT/f'{asof}.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(meta,ensure_ascii=False),flush=True)

if __name__=='__main__':
    main()
