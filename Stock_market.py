"""Conservative KRX KIND market-risk cross-check.

Run AFTER Stock_dart.py. Positive matches on accessible KIND public pages are
reported as warnings. Absence of a match is NEVER treated as proof of no risk:
KIND pages may paginate, cache, block automation or be unavailable.
No trading signals are approved by this script.
"""
import csv
import json
import re
import urllib.request
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path('scan_results')
SOURCES = {
    'management': 'https://kind.krx.co.kr/investwarn/adminissue.do?method=searchAdminIssueMain',
    'halt': 'https://kind.krx.co.kr/investwarn/tradinghaltissue.do?method=searchTradingHaltIssueMain',
}

class Rows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=None; self.cell=None; self.depth=0
    def handle_starttag(self, tag, attrs):
        if tag=='tr': self.row=[]
        elif tag in ('td','th') and self.row is not None: self.cell=[]
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None and self.row is not None:
            self.row.append(' '.join(''.join(self.cell).split())); self.cell=None
        elif tag=='tr' and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row=None; self.cell=None

def fetch_rows(url):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; StockMarketRiskCheck/1.0)','Accept-Language':'ko-KR,ko;q=0.9'})
    with urllib.request.urlopen(req,timeout=25) as resp:
        raw=resp.read(4_000_000)
        encoding=resp.headers.get_content_charset() or 'utf-8'
    html=raw.decode(encoding,errors='replace')
    parser=Rows(); parser.feed(html)
    if not parser.rows: raise ValueError('표 데이터를 확인할 수 없음')
    return parser.rows

def normalize(text):
    return re.sub(r'\s+', '', str(text)).replace('㈜','').replace('(주)','')

def match_row(table, name, code):
    n=normalize(name)
    for cells in table:
        # Only exact company-name cells, not a substring in an unrelated name.
        if any(normalize(c)==n or (code and re.fullmatch(r'0*'+re.escape(code),normalize(c))) for c in cells):
            return ' | '.join(cells)[:450]
    return ''

def main():
    asof=(datetime.now(ZoneInfo('Asia/Seoul')).date()-timedelta(days=1)).isoformat()
    src=ROOT/f'dart_review_{asof}.csv'
    if not src.exists(): raise FileNotFoundError(f'DART 분석 결과가 없습니다: {src}')
    with src.open(encoding='utf-8-sig',newline='') as f: data=list(csv.DictReader(f))
    pages={}; errors={}
    for kind,url in SOURCES.items():
        try: pages[kind]=fetch_rows(url)
        except Exception as exc: errors[kind]=type(exc).__name__
    fields=['market_management_check','market_halt_check','market_risk_details','market_risk_checked_at','market_final_status']
    now=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds')
    warnings=0
    for r in data:
        if r.get('screen_status')!='예비 통과':
            r.update({k:'검사 대상 아님' for k in fields});continue
        matches={kind:match_row(table,r.get('name',''),r.get('code','')) for kind,table in pages.items()}
        management='관리종목 목록에서 발견 (확인 필요)' if matches.get('management') else '미검증 (목록 일부/누락 가능)'
        halt='거래정지 목록에서 발견 (확인 필요)' if matches.get('halt') else '미검증 (목록 일부/누락 가능)'
        if matches.get('management') or matches.get('halt'): warnings+=1
        details='; '.join(f'{k}: {v}' for k,v in matches.items() if v)
        if errors: details += ('; ' if details else '')+'조회 오류: '+str(errors)
        r.update({'market_management_check':management,'market_halt_check':halt,
                  'market_risk_details':details,'market_risk_checked_at':now,
                  'market_final_status':'최종 승인 보류 (시장 상태 완전 검증 불가)'})
        # Preserve the previous DART status. No automatic approval.
    ROOT.mkdir(exist_ok=True)
    dest=ROOT/f'market_review_{asof}.csv'
    columns=list(data[0]) if data else fields
    with dest.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns,extrasaction='ignore');w.writeheader();w.writerows(data)
    summary={'asof':asof,'preliminary_checked':sum(r.get('screen_status')=='예비 통과' for r in data),
             'kind_pages_loaded':list(pages),'source_errors':errors,'possible_risk_matches':warnings,
             'final_approved':0,'limitations':'공식 KIND 화면 일부만 확인. 페이지네이션/시차/동명이인 위험으로 미발견=안전 아님. 현재 상태 자동 확정 불가.'}
    (ROOT/f'market_summary_{asof}.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print('Saved:',dest)

if __name__=='__main__': main()
