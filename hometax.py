"""홈택스(전자세금계산서) 연동 계층.

미수금/미지급 계산의 원천 데이터인 매출·매입 세금계산서를 수집한다.
국세청은 개인 사업자용 공식 오픈 API 를 제공하지 않으므로, 실서비스에서는
CODEF '전자세금계산서 통합 조회' 또는 팝빌 '홈택스수집' API 를 통해 가져온다.

이 파일은 두 가지를 제공한다:
1. _map_invoice(): 외부 API 응답 1건 -> tax_invoices 행으로 변환(유연 매핑)
2. collect_invoices_codef(): CODEF 실연동 스켈레톤 (API 키/토큰 준비 시 활성화)

현재 단계에서는 seed_sample.py 가 _map_invoice() 를 그대로 사용해
동일한 경로로 샘플 데이터를 적재하므로, 나중에 실연동으로 갈아끼우기 쉽다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from collectors import _pick, _to_float


def _map_invoice(it: dict[str, Any], invoice_type: str = "") -> dict[str, Any]:
    """세금계산서 1건(raw dict) -> tax_invoices 행.

    CODEF/팝빌/홈택스 필드명이 제각각이라 여러 후보 키를 유연하게 매핑한다.
    invoice_type: '매출' 또는 '매입' (raw 에 구분 필드가 없을 때 사용).
    """
    issue = _pick(it, "issueDate", "writeDate", "작성일자", "issuanceDate", default="")
    itype = str(_pick(it, "invoiceType", "매입매출구분", default=invoice_type)) or invoice_type
    approval = _pick(it, "approvalNo", "issueId", "ntsConfirmNum", "승인번호", default="")
    partner = _pick(it, "partnerName", "supplierName", "상호", "corpName", default="")
    supply = _to_float(_pick(it, "supplyAmount", "supplyValue", "공급가액", "supplyCostTotal", default=0))
    tax = _to_float(_pick(it, "taxAmount", "tax", "세액", "taxTotal", default=0))
    total = _to_float(
        _pick(it, "totalAmount", "totalValue", "합계금액", "grandTotal", default=supply + tax)
    )
    paid_date = _pick(it, "paidDate", "paymentDate", "입금일", "지급일", default="") or ""
    settled = 1 if paid_date else int(_to_float(_pick(it, "settled", default=0)))

    natural_id = f"{approval or issue}:{itype}:{_pick(it, 'partnerBizNo', '사업자번호', default=partner)}"
    return {
        "id": str(natural_id),
        "issue_date": str(issue)[:10],
        "invoice_type": itype,
        "partner_name": str(partner),
        "partner_biz_no": str(_pick(it, "partnerBizNo", "사업자번호", "corpNum", default="")),
        "supply_amount": supply,
        "tax_amount": tax,
        "total_amount": total,
        "due_date": str(_pick(it, "dueDate", "기일", default="") or "")[:10],
        "paid_date": str(paid_date)[:10],
        "settled": settled,
        "raw": it,
    }


# --- 홈택스 엑셀/CSV 수동 업로드 (무료 경로) --------------------------------
def _find_col(cols: list[str], *keywords: str, exclude: tuple[str, ...] = ()) -> Optional[str]:
    """헤더 목록에서 keywords 를 모두 포함하고 exclude 는 없는 첫 컬럼명 반환."""
    for c in cols:
        name = str(c).replace("\n", "").replace(" ", "")
        if all(k in name for k in keywords) and not any(e in name for e in exclude):
            return c
    return None


def import_invoices_df(df, invoice_type: str, paid_before: Optional[str] = None) -> list[dict]:
    """홈택스 세금계산서 DataFrame -> tax_invoices 행 목록.

    invoice_type: '매출' 또는 '매입'. 홈택스 목록조회는 매출/매입을 따로 내려받으므로
    파일 단위로 종류를 지정한다.
    paid_before: 'YYYY-MM-DD' 이전 작성분은 입금/지급 완료로 간주(settled=1). 사장님이
    "이전 건은 다 결제됐다"고 아는 시점을 넣으면 미수/미지급이 정확해진다.

    홈택스 엑셀은 공급자/공급받는자 상호가 중복 컬럼이라, 종류에 따라 거래처를 고른다:
      매출 → 거래처 = 공급받는자 상호,  매입 → 거래처 = 공급자 상호
    """
    import pandas as pd

    cols = list(df.columns)
    c_date = _find_col(cols, "작성일자") or _find_col(cols, "발급일자")
    c_appr = _find_col(cols, "승인번호")
    c_supply = _find_col(cols, "공급가액")
    c_tax = _find_col(cols, "세액") or _find_col(cols, "부가세")
    c_total = _find_col(cols, "합계금액") or _find_col(cols, "합계")
    if invoice_type == "매출":
        c_partner = _find_col(cols, "공급받는자", "상호") or _find_col(cols, "상호", exclude=("공급자",))
        c_bizno = _find_col(cols, "공급받는자", "등록번호")
    else:
        c_partner = _find_col(cols, "공급자", "상호", exclude=("받는",)) or _find_col(cols, "상호")
        c_bizno = _find_col(cols, "공급자", "등록번호", exclude=("받는",))

    cutoff = pd.to_datetime(paid_before, errors="coerce") if paid_before else None
    rows = []
    for _, r in df.iterrows():
        issue = str(r.get(c_date, "") if c_date else "")[:10]
        if not issue or issue.lower() == "nan":
            continue
        raw = {
            "issueDate": issue,
            "invoiceType": invoice_type,
            "approvalNo": r.get(c_appr, "") if c_appr else "",
            "partnerName": r.get(c_partner, "") if c_partner else "",
            "partnerBizNo": r.get(c_bizno, "") if c_bizno else "",
            "supplyAmount": r.get(c_supply, 0) if c_supply else 0,
            "taxAmount": r.get(c_tax, 0) if c_tax else 0,
            # 합계 컬럼이 없으면 키를 넣지 않아 _map_invoice 가 공급가액+세액으로 계산
            "totalAmount": r.get(c_total) if c_total else None,
        }
        row = _map_invoice(raw)
        if cutoff is not None and pd.to_datetime(issue, errors="coerce") < cutoff:
            row["settled"] = 1  # 이전 건은 결제 완료로 간주
        rows.append(row)
    return rows


def import_invoices_file(
    path: Path | str,
    invoice_type: str,
    user_id: int,
    paid_before: Optional[str] = None,
) -> int:
    """홈택스 엑셀(.xlsx/.xls) 또는 CSV 를 읽어 tax_invoices 에 적재(user_id 격리). 건수 반환.

    홈택스 엑셀은 상단에 안내/합계 행이 섞여 있어, 헤더 행을 자동 탐색한다.
    """
    import db
    import pandas as pd

    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        raw = pd.read_excel(path, header=None, dtype=str)
    else:
        raw = pd.read_csv(path, header=None, dtype=str, encoding="utf-8-sig")

    # '작성일자' 등 핵심 헤더가 있는 행을 헤더로 사용
    header_idx = 0
    for i in range(min(10, len(raw))):
        joined = "".join(str(x) for x in raw.iloc[i].tolist())
        if "작성일자" in joined or "승인번호" in joined or "공급가액" in joined:
            header_idx = i
            break
    df = pd.read_excel(path, header=header_idx, dtype=str) if path.suffix.lower() in (
        ".xlsx", ".xls"
    ) else pd.read_csv(path, header=header_idx, dtype=str, encoding="utf-8-sig")

    rows = import_invoices_df(df, invoice_type, paid_before)
    db.init_db()
    return db.upsert_tax_invoices(rows, user_id)


# --- CODEF 실연동 스켈레톤 (준비되면 활성화) --------------------------------
def collect_invoices_codef(
    date_from: str,
    date_to: str,
    invoice_type: str,
    codef_client: Optional[Any] = None,
) -> int:
    """CODEF 전자세금계산서 통합 조회로 세금계산서를 수집해 적재.

    실사용을 위해 필요한 것:
      - CODEF 계정/클라이언트ID·시크릿 (OAuth2 토큰 발급)
      - 사용자 홈택스 계정 연결(커넥티드ID) 또는 인증서
    CODEF 응답을 _map_invoice() 로 변환 후 db.upsert_tax_invoices() 로 적재한다.
    아직 자격증명이 없으므로 여기서는 명확한 안내만 남긴다.
    """
    raise NotImplementedError(
        "CODEF 실연동은 API 키(클라이언트ID/시크릿)와 홈택스 커넥티드ID가 필요합니다. "
        "준비되면 이 함수에 CODEF 요청 로직을 채우고, 응답을 _map_invoice()로 변환해 "
        "db.upsert_tax_invoices()로 적재하세요. 그 전까지는 seed_sample.py 로 테스트하세요."
    )
