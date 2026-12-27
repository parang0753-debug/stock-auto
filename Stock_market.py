"""Conservative KIND market-risk review; never approves securities automatically.

Reads scan_results/dart_review_<asof>.csv and writes market_review/summary.
KIND HTML may be only a landing page, not a complete authoritative dataset.
An absent match therefore always remains UNVERIFIED.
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

class TableRows(HTMLParser):
    """Read cells in HTML tables, including nested inline tags."""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.in_table = 0
        self.in_row = False
        self.in_cell = False
        self.cells = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.in_table += 1
        elif tag == 'tr' and self.in_table:
            self.in_row = True
            self.cells = []
        elif tag in ('td', 'th') and self.in_row:
            self.in_cell = True
            self.parts = []

    def handle_data(self, data):
        if self.in_cell:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.in_cell:
            self.cells.append(' '.join(''.join(self.parts).split()))
            self.in_cell = False
        elif tag == 'tr' and self.in_row:
            if self.cells:
                self.rows.append(self.cells)
            self.in_row = False
        elif tag == 'table' and self.in_table:
            self.in_table -= 1


def fetch_rows(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; StockMarketRiskCheck/2.0)',
        'Accept-Language': 'ko-KR,ko;q=0.9',
    })
    with urllib.request.urlopen(req, timeout=25) as response:
        raw = response.read(4_000_001)
        charset = response.headers.get_content_charset() or 'utf-8'
        status = response.status
    if len(raw) > 4_000_000:
        raise ValueError('응답 크기 초과: 데이터 일부만 다운로드됨')
    html = raw.decode(charset, errors='replace')
    parser = TableRows()
    parser.feed(html)
    if not parser.rows:
        raise ValueError('KIND 페이지에 표 행이 없음')
    return parser.rows, {'http_status': status, 'table_rows': len(parser.rows),
                         'page_bytes': len(raw), 'page_complete': False}


def norm(value):
    return re.sub(r'\s+', '', str(value)).replace('㈜', '').replace('(주)', '').replace('주식회사', '')


def match_row(table, name, code):
    name = norm(name)
    code = str(code).strip().zfill(6)
    for cells in table:
        normalized = [norm(cell) for cell in cells]
        # Exact standalone six-digit code is stronger than company-name matching.
        code_hit = any(re.fullmatch(r'\d{6}', cell) and cell == code for cell in normalized)
        name_hit = bool(name) and name in normalized
        if code_hit or name_hit:
            return {'evidence': ' | '.join(cells)[:500],
                    'match_type': '종목코드' if code_hit else '종목명'}
    return None


def main():
    asof = (datetime.now(ZoneInfo('Asia/Seoul')).date() - timedelta(days=1)).isoformat()
    source = ROOT / f'dart_review_{asof}.csv'
    if not source.exists():
        raise FileNotFoundError(f'DART 분석 결과 없음: {source}')
    with source.open(encoding='utf-8-sig', newline='') as handle:
        data = list(csv.DictReader(handle))

    pages, errors, diagnostics = {}, {}, {}
    for kind, url in SOURCES.items():
        try:
            pages[kind], diagnostics[kind] = fetch_rows(url)
        except Exception as exc:
            errors[kind] = f'{type(exc).__name__}: {str(exc)[:150]}'

    fields = ['market_management_check', 'market_halt_check', 'market_risk_details',
              'market_risk_checked_at', 'market_final_status',
              'market_management_evidence', 'market_halt_evidence', 'market_source_coverage']
    now = datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds')
    matches_count = 0
    for row in data:
        if row.get('screen_status') != '예비 통과':
            row.update({key: '검사 대상 아님' for key in fields})
            continue
        matches = {kind: match_row(table, row.get('name', ''), row.get('code', ''))
                   for kind, table in pages.items()}
        matched = [kind for kind, value in matches.items() if value]
        if matched:
            matches_count += 1
        row.update({
            'market_management_check': ('KIND 화면 일치 항목 발견 (현재 지정 여부 확인 필요)'
                                        if matches.get('management') else '미검증 (전체 목록 아님)'),
            'market_halt_check': ('KIND 화면 일치 항목 발견 (현재 거래정지 여부 확인 필요)'
                                  if matches.get('halt') else '미검증 (전체 목록 아님)'),
            'market_management_evidence': (matches.get('management') or {}).get('evidence', ''),
            'market_halt_evidence': (matches.get('halt') or {}).get('evidence', ''),
            'market_risk_details': '; '.join(
                f'{kind}: {(value or {}).get("match_type", "")}: {(value or {}).get("evidence", "")}'
                for kind, value in matches.items() if value),
            'market_risk_checked_at': now,
            'market_source_coverage': '부분 HTML 화면만 확인; 전체/현재 상태 검증 불가',
            'market_final_status': '최종 승인 보류 (시장 상태 미검증)',
        })
        if errors:
            row['market_risk_details'] += ('; ' if row['market_risk_details'] else '') + '조회 오류: ' + str(errors)

    ROOT.mkdir(exist_ok=True)
    output = ROOT / f'market_review_{asof}.csv'
    columns = list(data[0]) if data else fields
    with output.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(data)
    summary = {
        'asof': asof,
        'preliminary_checked': sum(r.get('screen_status') == '예비 통과' for r in data),
        'kind_pages_loaded': list(pages),
        'source_diagnostics': diagnostics,
        'source_errors': errors,
        'possible_risk_matches': matches_count,
        'management_verified_clear': 0,
        'halt_verified_clear': 0,
        'final_approved': 0,
        'limitations': 'KIND 공개 HTML 화면 일부만 검사. 전체 목록·현재 지정/거래정지 상태 확인 불가. 미발견=안전 아님.',
    }
    (ROOT / f'market_summary_{asof}.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print('Saved:', output, flush=True)

if __name__ == '__main__':
    main()
