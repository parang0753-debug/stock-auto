"""Strategy A: rank 12-2 momentum and screen with verified exchange turnover.

Inputs are the completed first-pass CSV. Missing market data never counts as a pass.
"""
import csv
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from pykrx import stock

ROOT = Path('scan_results')
MIN_AVG_TURNOVER = 3_000_000_000  # KRW; configurable
RS_CUTOFF = 80.0


def load_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def save_csv(path, rows, columns):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def turnover_for_20_sessions(last_date):
    """Bulk KRX daily ticker turnover, one request per session, not per stock."""
    amounts = defaultdict(list)
    successful_dates = []
    day = datetime.strptime(last_date, '%Y-%m-%d').date()
    for i in range(50):
        if len(successful_dates) >= 20:
            break
        date = day - timedelta(days=i)
        if date.weekday() >= 5:
            continue
        date_str = date.strftime('%Y%m%d')
        try:
            frame = stock.get_market_ohlcv_by_ticker(date_str, market='ALL')
            if frame is None or frame.empty or '거래대금' not in frame.columns:
                continue
            value = pd.to_numeric(frame['거래대금'], errors='coerce')
            # A holiday can return stale or empty data; skip all-zero days.
            if value.notna().sum() < 100 or value.fillna(0).sum() <= 0:
                continue
            daily = {}
            for ticker, amount in value.items():
                if pd.notna(amount) and float(amount) >= 0:
                    daily[str(ticker).zfill(6)] = float(amount)
            if len(daily) < 100:
                continue
            for ticker, amount in daily.items():
                amounts[ticker].append(amount)
            successful_dates.append(date_str)
            print('KRX 거래대금 조회:', date_str, '종목:', len(daily), flush=True)
            time.sleep(0.15)
        except Exception as exc:
            print('KRX 조회 실패:', date_str, str(exc)[:160], flush=True)
    return amounts, successful_dates


def main():
    asof = (datetime.now(ZoneInfo('Asia/Seoul')).date() - timedelta(days=1)).isoformat()
    source = ROOT / f'{asof}.csv'
    meta_file = ROOT / f'{asof}.json'
    if not source.exists() or not meta_file.exists():
        raise RuntimeError('오늘 실행에 해당하는 1차 검사 결과가 없습니다. 과거 캐시 결과를 섞지 않습니다.')
    meta = json.loads(meta_file.read_text(encoding='utf-8'))
    if not meta.get('complete_first_pass'):
        raise RuntimeError('1차 전수 검사 미완료: RS 계산을 중단합니다.')
    rows = load_csv(source)
    valid = []
    for row in rows:
        try:
            m = float(row.get('momentum_12_2', ''))
            if math.isfinite(m) and row.get('date'):
                valid.append((row, m))
        except (ValueError, TypeError):
            pass
    if not valid:
        raise RuntimeError('12-2개월 모멘텀 유효 데이터가 없습니다.')
    # Rank only stocks with prices observed on the same latest market session.
    # Mixing older observations would produce misleading cross-sectional RS ranks.
    latest_price_date = max(row['date'] for row, _ in valid)
    stale_price_count = sum(row['date'] != latest_price_date for row, _ in valid)
    valid = [(row, m) for row, m in valid if row['date'] == latest_price_date]
    valid.sort(key=lambda item: item[1], reverse=True)
    n = len(valid)
    rank_by_code = {}
    ranking = []
    for rank, (row, momentum) in enumerate(valid, 1):
        percentile = round(100 * (n-rank)/(n-1), 2) if n > 1 else 100.0
        entry = dict(rank=rank, code=row['code'], name=row['name'], market=row['market'],
                     date=row['date'], momentum_12_2=momentum, rs_percentile=percentile)
        ranking.append(entry)
        rank_by_code[row['code']] = entry
    save_csv(ROOT / f'rs_rank_{asof}.csv', ranking,
             ['rank', 'code', 'name', 'market', 'date', 'momentum_12_2', 'rs_percentile'])

    # Date is based on actual last available first-pass price observation.
    amounts, sessions = turnover_for_20_sessions(latest_price_date)
    complete_turnover = len(sessions) == 20
    candidates = []
    for row in rows:
        if row.get('status') != '1차 통과' or row.get('code') not in rank_by_code:
            continue
        r = rank_by_code[row['code']]
        if r['rs_percentile'] < RS_CUTOFF:
            continue
        values = amounts.get(row['code'], [])
        # Require 20 independently retrieved sessions and a fresh price row.
        verified = complete_turnover and len(values) == 20 and row.get('date') == latest_price_date
        if not complete_turnover:
            turnover_reason = f'거래대금 조회일 부족: {len(sessions)}/20'
        elif len(values) != 20:
            turnover_reason = f'종목별 거래대금 데이터 부족: {len(values)}/20'
        elif row.get('date') != latest_price_date:
            turnover_reason = '최신 거래일 종가 미확인'
        else:
            turnover_reason = '20거래일 거래대금 확인'
        avg = round(sum(values)/20) if verified else ''
        status = ('30억 이상' if avg >= MIN_AVG_TURNOVER else '30억 미만') if verified else '미검증'
        candidates.append({**r, 'close':row.get('close',''), 'ma50':row.get('ma50',''),
                           'ma150':row.get('ma150',''), 'ma200':row.get('ma200',''),
                           'avg_value_20d':avg, 'value_status':status,
                           'turnover_reason':turnover_reason,
                           'screen_status':'예비 통과' if status=='30억 이상' else '추가 검증/제외',
                           'caution':'재무·관리/정지·수정주가·공시 별도 검증 필요'})
    candidates.sort(key=lambda r: (r['screen_status'] != '예비 통과', r['rank']))
    columns = ['rank','code','name','market','date','momentum_12_2','rs_percentile',
               'close','ma50','ma150','ma200','avg_value_20d','value_status','turnover_reason','screen_status','caution']
    save_csv(ROOT / f'candidates_{asof}.csv', candidates, columns)
    top10 = [r for r in candidates if r['screen_status']=='예비 통과'][:10]
    save_csv(ROOT / f'top10_{asof}.csv', top10, columns)
    summary = dict(asof=asof, latest_price_date=latest_price_date, first_pass_count=len(rows),
                   stale_price_excluded_from_rs=stale_price_count,
                   rs_valid_count=n, rs_top20_first_pass_count=len(candidates),
                   krx_turnover_sessions=len(sessions), turnover_dates=sessions,
                   turnover_verified_count=sum(r['value_status']!='미검증' for r in candidates),
                   turnover_unverified_count=sum(r['value_status']=='미검증' for r in candidates),
                   preliminary_pass_count=sum(r['screen_status']=='예비 통과' for r in candidates),
                   top10_count=len(top10),
                   limitations='재무·관리종목·거래정지·수정주가·공시 미검증. 최종 매수 신호 아님.')
    (ROOT / f'final_summary_{asof}.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print('예비 상위 10종목:', [(r['name'],r['code']) for r in top10], flush=True)


if __name__ == '__main__':
    main()
