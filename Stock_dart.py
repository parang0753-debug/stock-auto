"""OpenDART financial cross-check of preliminary stock-screen candidates.

Fail closed: absent API data, missing accounts, or unverifiable filings are never
represented as clean financials or fully approved investment candidates.
"""
import csv
import io
import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path('scan_results')
BASE = 'https://opendart.fss.or.kr/api/'
REPORTS = [('11014','3분기'), ('11012','반기'), ('11013','1분기'), ('11011','사업보고서')]


def api(endpoint, params, binary=False):
    url = BASE + endpoint + '?' + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent':'StockScreen/1.0'}), timeout=35) as res:
                raw = res.read()
            if binary:
                return raw
            data = json.loads(raw.decode('utf-8-sig'))
            return data
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f'{endpoint}: {type(exc).__name__}') from exc
            time.sleep(1.5*(attempt+1))


def corp_map(key):
    raw = api('corpCode.xml', {'crtfc_key':key}, binary=True)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            xml = archive.read('CORPCODE.xml')
        root = ET.fromstring(xml)
        return {x.findtext('stock_code').strip():x.findtext('corp_code').strip()
                for x in root.findall('list') if (x.findtext('stock_code') or '').strip()}
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise RuntimeError('DART 기업코드 목록을 받지 못했습니다. 인증키 또는 API 상태를 확인하세요.') from exc


def num(v):
    if v is None: return None
    v = str(v).strip().replace(',', '').replace(' ', '')
    if v in ('', '-', '—'): return None
    if v.startswith('(') and v.endswith(')'): v = '-' + v[1:-1]
    try: return int(v)
    except ValueError: return None


def account(rows, names, sj):
    # Respect fs_div when supplied; never mix CFS and OFS within a statement.
    for fs in ('CFS', 'OFS'):
        matches = [r for r in rows if r.get('sj_div') in sj and r.get('fs_div', fs) == fs]
        for name in names:
            for r in matches:
                if r.get('account_nm','').strip().replace(' ','') == name:
                    v = num(r.get('thstrm_amount'))
                    if v is not None: return v, fs
    return None, ''


def financial(key, corp, asof):
    cutoff = datetime.fromisoformat(asof).date()
    periods = []
    for year in (cutoff.year, cutoff.year-1, cutoff.year-2):
        for report, label in REPORTS:
            # Don't select a report that is impossible to have been filed as of cutoff.
            month = {'11013':5,'11012':8,'11014':11,'11011':4}[report]
            eligible_year = year+1 if report == '11011' else year
            if cutoff < datetime(eligible_year, month, 1).date(): continue
            periods.append((year,report,label))
    for year, report, label in periods:
        data = api('fnlttSinglAcntAll.json', {'crtfc_key':key, 'corp_code':corp,
                    'bsns_year':str(year), 'reprt_code':report, 'fs_div':'CFS'})
        if data.get('status') == '013':
            data = api('fnlttSinglAcntAll.json', {'crtfc_key':key, 'corp_code':corp,
                        'bsns_year':str(year), 'reprt_code':report, 'fs_div':'OFS'})
        if data.get('status') == '013':
            # No data for this filing period.
            continue
        if data.get('status') != '000':
            return {'financial_status':'미검증', 'financial_reason':f"DART 조회 오류 {data.get('status','unknown')}", 'report_period':'', 'revenue':'', 'operating_profit':'', 'debt_ratio_pct':''}
        rows = data.get('list', [])
        assets, afs = account(rows, ['자산총계'], {'BS'})
        liabilities, lfs = account(rows, ['부채총계'], {'BS'})
        equity, efs = account(rows, ['자본총계'], {'BS'})
        revenue, rfs = account(rows, ['매출액','영업수익','수익(매출액)'], {'IS','CIS'})
        op, ofs = account(rows, ['영업이익(손실)','영업이익'], {'IS','CIS'})
        ratio = round(liabilities / equity * 100, 2) if liabilities is not None and equity is not None and equity > 0 else None
        reasons = []
        if assets is None or liabilities is None or equity is None: reasons.append('재무상태표 필수값 누락')
        if revenue is None: reasons.append('매출액 미확인')
        if op is None: reasons.append('영업이익 미확인')
        if equity is not None and equity <= 0: reasons.append('자본잠식/자본총계 0 이하 위험')
        if op is not None and op < 0: reasons.append('영업손실')
        if ratio is not None and ratio > 200: reasons.append('부채비율 200% 초과')
        if assets is not None and liabilities is not None and equity is not None and abs(assets-liabilities-equity)>max(abs(assets)*.01,1_000_000): reasons.append('재무상태표 합계 불일치')
        if afs and any(x and x != afs for x in (lfs,efs,rfs,ofs)): reasons.append('연결/별도 재무제표 혼합')
        return {'financial_status': '주의/미검증' if reasons else '기초 재무지표 확인',
                'financial_reason':'; '.join(reasons) if reasons else '기초 재무지표 확인(감사의견·관리종목·공시 별도)',
                'report_period':f'{year} {label}', 'revenue':revenue if revenue is not None else '',
                'operating_profit':op if op is not None else '', 'debt_ratio_pct':ratio if ratio is not None else ''}
    return {'financial_status':'미검증','financial_reason':'조회 가능한 재무제표 없음','report_period':'','revenue':'','operating_profit':'','debt_ratio_pct':''}



def disclosure_review(key, corp, asof):
    """Find recent DART audit-related disclosures; do NOT infer audit opinion."""
    cutoff = datetime.fromisoformat(asof).date()
    start = cutoff - timedelta(days=550)
    params = {'crtfc_key': key, 'corp_code': corp,
              'bgn_de': start.strftime('%Y%m%d'),
              'end_de': cutoff.strftime('%Y%m%d'),
              'page_count': '100', 'page_no': '1'}
    hits = []
    pages = 0
    try:
        while pages < 5:
            data = api('list.json', params)
            status = data.get('status')
            if status == '013':
                return ('공시 검색 결과 없음', '', '감사의견 미검증')
            if status != '000':
                return ('공시 조회 실패', f'DART 상태 {status}', '감사의견 미검증')
            for item in data.get('list', []):
                title = item.get('report_nm', '')
                if any(word in title for word in ('감사보고서', '감사의견', '사업보고서', '반기보고서', '검토보고서', '관리종목', '거래정지')):
                    hits.append((item.get('rcept_dt', ''), title, item.get('rcept_no', '')))
            pages += 1
            if int(data.get('total_page', 1)) <= pages:
                break
            params['page_no'] = str(pages + 1)
        hits.sort(reverse=True)
        sample = ' | '.join(f'{dt} {title} [{no}]' for dt, title, no in hits[:5])
        return ('관련 공시 발견' if hits else '관련 공시 미발견', sample, '감사의견 미검증')
    except Exception as exc:
        return ('공시 조회 실패', type(exc).__name__, '감사의견 미검증')



def audit_opinion_review(key, corp, asof):
    """Read auditor opinion from OpenDART; never equate no data with a clean opinion."""
    cutoff = datetime.fromisoformat(asof).date()
    for year in (cutoff.year - 1, cutoff.year - 2, cutoff.year - 3):
        # Annual reports normally become available in the following spring.
        if cutoff < datetime(year + 1, 4, 1).date():
            continue
        try:
            data = api('accnutAdtorNmNdAdtOpinion.json', {
                'crtfc_key': key, 'corp_code': corp,
                'bsns_year': str(year), 'reprt_code': '11011'})
        except Exception as exc:
            return ('미검증', f'감사의견 API 오류: {type(exc).__name__}', '')
        if data.get('status') == '013':
            continue
        if data.get('status') != '000':
            return ('미검증', f"감사의견 API 상태: {data.get('status', 'unknown')}", '')
        items = data.get('list') or []
        opinions = []
        for item in items:
            # OpenDART field: adt_opinion. Some responses use adt_opinion_nm.
            opinion = str(item.get('adt_opinion') or item.get('adt_opinion_nm') or '').strip()
            if opinion and opinion not in ('-', '해당사항 없음'):
                opinions.append(opinion)
        if not opinions:
            return ('미검증', f'{year}년 감사의견 값 없음', '')
        unique = list(dict.fromkeys(opinions))
        details = '; '.join(unique)
        if all('적정' in v and not any(x in v for x in ('부적정', '한정', '의견거절')) for v in unique):
            return ('적정 의견 확인', f'{year}년 사업보고서: {details}', str(year))
        return ('주의', f'{year}년 사업보고서: {details}', str(year))
    return ('미검증', '조회 가능한 최근 연간 감사의견 없음', '')

def main():
    key = os.environ.get('DART_API_KEY','').strip()
    if not key:
        raise RuntimeError('GitHub Secrets의 DART_API_KEY가 설정되지 않았습니다.')
    asof = (datetime.now(ZoneInfo('Asia/Seoul')).date()-timedelta(days=1)).isoformat()
    src = ROOT/f'candidates_{asof}.csv'
    if not src.exists(): raise RuntimeError(f'후보 파일 없음: {src}')
    with src.open(encoding='utf-8-sig',newline='') as f: rows = list(csv.DictReader(f))
    cmap = corp_map(key)
    fields = ['financial_status','financial_reason','report_period','revenue','operating_profit','debt_ratio_pct','audit_status','market_status','disclosure_status','disclosure_details','audit_details','audit_year','final_status']
    checked=0
    for row in rows:
        row.update({k:'' for k in fields})
        row['audit_status']='미검증'; row['market_status']='미검증'
        if row.get('screen_status') != '예비 통과':
            row['financial_status']='검사 대상 아님'; row['final_status']='기초 조건 미통과'
            continue
        checked+=1
        corp=cmap.get(row.get('code',''))
        if not corp:
            result={'financial_status':'미검증','financial_reason':'DART 기업코드 매칭 실패'}
        else:
            try: result=financial(key,corp,asof)
            except Exception as exc:
                result={'financial_status':'미검증','financial_reason':f'조회 실패: {type(exc).__name__}'}
        row.update(result)
        ds, details, audit = disclosure_review(key, corp, asof) if corp else ('기업코드 없음', '', '감사의견 미검증')
        row['disclosure_status'] = ds
        row['disclosure_details'] = details
        row['audit_status'], row['audit_details'], row['audit_year'] = audit_opinion_review(key, corp, asof) if corp else ('미검증', '기업코드 없음', '')
        row['final_status']='최종 검증 보류 (현재 관리종목·거래정지 미검증)' if row['audit_status']=='적정 의견 확인' else '최종 검증 보류 (감사의견 또는 시장 상태 미검증/주의)'
        print(row['code'],row['name'],row['financial_status'],row.get('financial_reason',''),flush=True)
        time.sleep(.15)
    ROOT.mkdir(exist_ok=True)
    cols=list(rows[0].keys()) if rows else fields
    dest=ROOT/f'dart_review_{asof}.csv'
    with dest.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    summary={'asof':asof,'preliminary_checked':checked,'financial_basic_confirmed':sum(r.get('financial_status')=='기초 재무지표 확인' for r in rows),'financial_caution_or_unverified':sum(r.get('financial_status') in ('주의/미검증','미검증') for r in rows),'final_approved':0,'audit_opinion_confirmed':sum(r.get('audit_status')=='적정 의견 확인' for r in rows),'audit_opinion_caution':sum(r.get('audit_status')=='주의' for r in rows),'disclosure_checked':sum(bool(r.get('disclosure_status')) for r in rows if r.get('screen_status')=='예비 통과'),'limitations':'감사의견 API의 보고된 의견을 확인하나 감사보고서 원문은 미검증. 현재 관리종목·거래정지 여부는 미검증. 최종 매수 신호 아님.'}
    (ROOT/f'dart_summary_{asof}.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__': main()
