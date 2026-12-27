
import csv
from pathlib import Path

ROOT = Path("scan_results")


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def number(value):
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def main():
    dates = sorted(
        p.stem.replace("dart_review_", "")
        for p in ROOT.glob("dart_review_*.csv")
        if (ROOT / p.name.replace("dart_review_", "candidates_")).exists()
    )
    if not dates:
        raise SystemExit("Matching candidate/DART files not found")

    date = dates[-1]
    candidates = read_csv(ROOT / f"candidates_{date}.csv")
    dart = read_csv(ROOT / f"dart_review_{date}.csv")
    dart_map = {r["code"].zfill(6): r for r in dart}

    passed = []
    pending = []
    rejected = []

    for r in candidates:
        if r.get("screen_status") != "예비 통과":
            continue

        code = r.get("code", "").zfill(6)
        d = dart_map.get(code, {})
        reasons = []

        if number(r.get("rs_percentile")) is None:
            reasons.append("상대강도 미검증")
        elif number(r["rs_percentile"]) < 80:
            reasons.append("상대강도 기준 미달")

        turnover = number(r.get("avg_value_20d"))
        if turnover is None:
            reasons.append("거래대금 미검증")
        elif turnover < 3_000_000_000:
            reasons.append("거래대금 기준 미달")

        if r.get("turnover_status") not in ("30억 이상",):
            reasons.append("거래대금 검증 상태 확인 필요")

        if d.get("financial_status") != "기초 재무지표 확인":
            reasons.append("재무 검증 미통과")

        if d.get("audit_status") != "적정 의견 확인":
            reasons.append("감사의견 검증 미통과")

        item = {
            "code": code,
            "name": r.get("name", ""),
            "rank": number(r.get("rank")),
            "rs": r.get("rs_percentile", ""),
            "turnover": turnover,
            "financial": d.get("financial_status", "미검증"),
            "audit": d.get("audit_status", "미검증"),
            "reasons": reasons,
        }

        if not reasons:
            passed.append(item)
        elif any("미검증" in x or "확인 필요" in x for x in reasons):
            pending.append(item)
        else:
            rejected.append(item)

    passed.sort(key=lambda x: (
        x["rank"] if x["rank"] is not None else 999999,
        x["code"],
    ))

    lines = [
        "# 국내주식 추세추종 자동 보고서",
        "",
        f"기준일: {date}",
        "",
        "관리종목·거래정지 검증 제외.",
        "최종 매수 승인 신호가 아닌 투자 검토용 자료.",
        "",
        f"- 모든 적용 조건 통과: {len(passed)}종목",
        f"- 추가 확인 필요: {len(pending)}종목",
        f"- 기준 미달: {len(rejected)}종목",
        "",
        "## 상위 10종목",
        "",
        "| 순위 | 코드 | 종목명 | 상대강도 | 20일 평균 거래대금(억원) | 재무 | 감사 |",
        "|---:|---|---|---:|---:|---|---|",
    ]

    for i, r in enumerate(passed[:10], 1):
        amount = f"{r['turnover']/100_000_000:,.1f}"
        lines.append(
            f"| {i} | {r['code']} | {r['name']} | "
            f"{r['rs']} | {amount} | "
            f"{r['financial']} | {r['audit']} |"
        )

    if not passed:
        lines.append(
            "| - | - | 적용 조건 전체 통과 종목 없음 | - | - | - | - |"
        )

    lines += [
        "",
        "## 추가 확인 필요 종목",
        "",
        "| 종목명 | 확인 사항 |",
        "|---|---|",
    ]

    for r in pending:
        lines.append(
            f"| {r['name']} | {', '.join(r['reasons'])} |"
        )

    Path("latest_report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(f"Report saved: {date}, passed={len(passed)}")


if __name__ == "__main__":
    main()
