"""홈택스 세금계산서 '목록조회 → 엑셀 내려받기' 형식을 모방한 샘플 양식 생성기.

실행: python make_hometax_template.py
→ samples/홈택스_매출_샘플.xlsx, samples/홈택스_매입_샘플.xlsx 생성

실제 홈택스 엑셀과 동일하게: 상단 안내행 + 헤더행 + 데이터행 구조.
사용자는 이 양식이 어떻게 생겼는지 확인하고, 대시보드 업로드를 연습할 수 있다.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

SAMPLES = Path(__file__).resolve().parent / "samples"
SAMPLES.mkdir(exist_ok=True)

# 홈택스 목록조회 엑셀의 대표 컬럼 (매출/매입 공통 구조)
HEADER = [
    "작성일자", "승인번호", "발급일자", "전송일자",
    "공급자등록번호", "공급자상호", "공급자대표자명",
    "공급받는자등록번호", "공급받는자상호", "공급받는자대표자명",
    "합계금액", "공급가액", "세액", "비고",
]

# 내 사업자 정보(예시) — 실제로는 사장님 사업자번호/상호
ME_NO, ME_NAME = "111-11-11111", "우리스토어"


def _row(date, appr, other_no, other_name, supply, is_sales):
    tax = round(supply * 0.1)
    total = supply + tax
    if is_sales:  # 매출: 공급자=나, 공급받는자=거래처
        sup_no, sup_nm, buy_no, buy_nm = ME_NO, ME_NAME, other_no, other_name
    else:         # 매입: 공급자=거래처, 공급받는자=나
        sup_no, sup_nm, buy_no, buy_nm = other_no, other_name, ME_NO, ME_NAME
    return [date, appr, date, date, sup_no, sup_nm, "홍길동",
            buy_no, buy_nm, "김대표", total, supply, tax, ""]


def _write(path: Path, notice: str, rows: list[list]):
    # 실제 홈택스처럼 1행 안내문 + 2행 헤더 + 데이터
    data = [[notice] + [None] * (len(HEADER) - 1), HEADER, *rows]
    pd.DataFrame(data).to_excel(path, header=False, index=False)
    print(f"생성: {path}")


def main():
    sales = [
        _row("2026-06-05", "20260605-3100-1", "220-88-11111", "(주)마켓드림", 1_000_000, True),
        _row("2026-06-18", "20260618-3100-2", "130-77-22222", "온라인유통", 2_500_000, True),
        _row("2026-06-30", "20260630-3100-3", "615-66-33333", "리셀러상사", 1_800_000, True),
    ]
    buys = [
        _row("2026-06-03", "20260603-4200-1", "504-55-44444", "OEM제조", 800_000, False),
        _row("2026-06-15", "20260615-4200-2", "128-44-55555", "포장자재", 350_000, False),
    ]
    _write(SAMPLES / "홈택스_매출_샘플.xlsx",
           "전자세금계산서 합계(매출) · 조회기간 2026-06-01 ~ 2026-06-30", sales)
    _write(SAMPLES / "홈택스_매입_샘플.xlsx",
           "전자세금계산서 합계(매입) · 조회기간 2026-06-01 ~ 2026-06-30", buys)
    print("\n대시보드 사이드바 '홈택스 세금계산서 업로드'에서 종류를 고르고 올려보세요.")


if __name__ == "__main__":
    main()
