"""데이터 수집 CLI.

사용 예:
  python run_fetch.py --from 2026-06-01 --to 2026-06-30
  python run_fetch.py --from 2026-06-01 --to 2026-06-30 --ads data/ads_202606.csv
  python run_fetch.py --ads data/ads_202606.csv        # 광고비 CSV 만 적재
"""
from __future__ import annotations

import argparse
import sys

import collectors


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="쿠팡 매출/정산/광고비 데이터 수집")
    p.add_argument("--from", dest="date_from", help="시작일 YYYY-MM-DD")
    p.add_argument("--to", dest="date_to", help="종료일 YYYY-MM-DD")
    p.add_argument("--ads", dest="ads_csv", help="광고비 CSV 경로 (선택)")
    p.add_argument("--user", type=int, default=1, help="대상 user_id (기본 1)")
    p.add_argument("--skip-sales", action="store_true", help="매출내역 수집 건너뛰기")
    p.add_argument("--skip-settlements", action="store_true", help="정산내역 수집 건너뛰기")
    args = p.parse_args(argv)
    uid = args.user

    # 광고비 CSV 만 적재하는 경우
    if args.ads_csv and not (args.date_from or args.date_to):
        n = collectors.import_ad_costs_csv(args.ads_csv, uid)
        print(f"광고비 {n}건 적재 완료")
        return 0

    if not (args.date_from and args.date_to):
        p.error("--from 과 --to 를 함께 지정하세요 (또는 --ads 단독 사용).")

    if not args.skip_sales:
        try:
            n = collectors.collect_sales(args.date_from, args.date_to, uid)
            print(f"매출내역 {n}건 적재 완료 ({args.date_from} ~ {args.date_to})")
        except Exception as e:  # noqa: BLE001
            print(f"[매출내역 수집 실패] {e}", file=sys.stderr)

    if not args.skip_settlements:
        try:
            n = collectors.collect_settlements(args.date_from, args.date_to, uid)
            print(f"정산내역 {n}건 적재 완료 ({args.date_from} ~ {args.date_to})")
        except Exception as e:  # noqa: BLE001
            print(f"[정산내역 수집 실패] {e}", file=sys.stderr)

    if args.ads_csv:
        n = collectors.import_ad_costs_csv(args.ads_csv, uid)
        print(f"광고비 {n}건 적재 완료")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
