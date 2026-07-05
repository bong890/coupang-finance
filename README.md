# 쿠팡 셀러 현금흐름 대시보드

쿠팡 윙 OpenAPI로 매출·정산·광고비를 수집해 **기간별 손익, 매출 대비 실입금, 비용 흐름**을 한눈에 보여주는 로컬 대시보드입니다.

## 1. 준비물

- Python 3.11 이상
- **쿠팡 API 키** (Access Key / Secret Key / 업체코드)

### API 키 발급 방법
1. 쿠팡 윙([wing.coupang.com](https://wing.coupang.com)) 로그인
2. **판매자정보 → 추가판매정보 → API Key 발급 받기**
3. **OPEN API** 선택 → 약관 동의 → 발급
4. 발급된 **Access Key / Secret Key / 업체코드(Vendor ID, A로 시작)** 확인
   - ⚠️ 사업자 인증된 판매자만 발급 가능합니다.

## 2. 설치

```powershell
cd "C:\Users\user\OneDrive\바탕 화면\AI\coupang-finance"
python -m pip install -r requirements.txt
```

## 3. 인증 정보 설정

`.env.example` 을 복사해 `.env` 로 만들고 발급받은 키를 채웁니다.

```powershell
Copy-Item .env.example .env
notepad .env
```

```
COUPANG_ACCESS_KEY=발급받은_액세스_키
COUPANG_SECRET_KEY=발급받은_시크릿_키
COUPANG_VENDOR_ID=A00000000
```

`.env` 는 `.gitignore` 로 제외되어 외부에 노출되지 않습니다.

## 4. 데이터 수집

```powershell
# 매출 + 정산 내역 수집 (기간 지정)
python run_fetch.py --from 2026-06-01 --to 2026-06-30

# 광고비 CSV 함께 적재
python run_fetch.py --from 2026-06-01 --to 2026-06-30 --ads data\광고비.csv

# 광고비 CSV 만 적재
python run_fetch.py --ads data\광고비.csv
```

수집한 데이터는 `coupang_finance.db` (SQLite)에 누적 저장됩니다. 반복 실행해도 중복 없이 갱신됩니다.

### 광고비 CSV 형식
쿠팡 광고비는 판매자 OpenAPI에 포함되지 않을 수 있어 CSV로 병합합니다.
`data\` 폴더에 아래 컬럼을 가진 CSV를 넣으세요(한글/영문 헤더 모두 인식):

| 날짜(date) | 캠페인(campaign) | 광고비(ad_cost) |
|-----------|-----------------|----------------|
| 2026-06-01 | 여름세일 | 15000 |

## 5. 대시보드 실행

```powershell
streamlit run dashboard.py
```

브라우저가 열리며 다음을 보여줍니다:
- 상단 KPI: 총매출 / 총수수료 / 총 실정산(순입금) / 실입금율
- ① 기간별 손익·추세
- ② 매출 대비 실입금
- ③ 광고비·비용 흐름

사이드바에서 **일 / 주 / 월** 집계 단위를 전환할 수 있습니다.

## 6. 서명 로직 테스트 (API 키 불필요)

```powershell
python test_client.py
```

## 파일 구성

| 파일 | 역할 |
|------|------|
| `config.py` | `.env` 로딩, 엔드포인트·DB 경로 상수 |
| `coupang_client.py` | HMAC-SHA256 서명 + API 요청 래퍼 |
| `db.py` | SQLite 스키마 및 upsert |
| `collectors.py` | 매출/정산/광고비 수집 → DB 적재 |
| `run_fetch.py` | 데이터 수집 CLI |
| `analytics.py` | pandas 집계 (손익·실입금·비용흐름) |
| `dashboard.py` | Streamlit 대시보드 |

## 홈택스 세금계산서 (수동 엑셀 업로드)

미수금·미지급의 원천은 홈택스 세금계산서입니다. 지금은 **무료 수동 업로드** 방식입니다.

1. 홈택스([hometax.go.kr](https://hometax.go.kr)) 로그인 → **전자세금계산서 → 목록조회** → 기간 선택 → **엑셀 내려받기** (매출/매입 각각)
2. 대시보드 사이드바 **📄 홈택스 세금계산서 업로드** → 종류 선택 → 파일 올리기
3. (선택) **"이 날짜 이전은 결제완료 처리"** — 그 이전 세금계산서는 이미 입금/지급됐다고 보고 미수/미지급에서 제외

- 처음 실데이터를 넣기 전엔 사이드바 **🗑️ 데이터 초기화**로 샘플을 비우세요.
- 형식이 궁금하면 `python make_hometax_template.py` 로 `samples/홈택스_*_샘플.xlsx` 생성.

## 나중에 자동화로 전환하기 (수동 → 자동)

**지금 구조는 자동화를 이미 염두에 두고 만들어졌습니다.** 수동 엑셀이든 자동 API든
`_map_invoice()` / `_map_balance()` 를 거쳐 **같은 DB 테이블**에 적재되므로, 계산(`cashflow.py`)·
해석(`agent.py`)·대시보드(`dashboard.py`)는 **하나도 바꿀 필요가 없습니다**. 자동화 시 채울 곳만:

| 자동화 대상 | 채울 함수 (이미 스켈레톤 존재) | 필요한 것 |
|-------------|------------------------------|-----------|
| 홈택스 세금계산서 | `hometax.collect_invoices_codef()` | CODEF(또는 팝빌) 가입 + API키 + 커넥티드ID |
| 은행 통장 잔액/거래 | `bank.collect_balances_codef()` | CODEF 가입 + API키 + 커넥티드ID |

전환 절차: (1) CODEF/팝빌 가입·키 발급 → `.env` 의 `CODEF_*` 채우기, (2) 위 두 함수에 API 호출
로직 작성(응답을 `_map_*`로 변환 후 `db.upsert_*` 호출), (3) `run_fetch.py` 에 자동수집 옵션 연결.
필드명이 다르면 최초 응답을 보고 매핑만 보정하면 되고, 원본은 `raw` 컬럼에 보존됩니다.

## 멀티유저 (SaaS 토대)

회원가입/로그인 후, **각 셀러가 자기 데이터만** 봅니다.
- 인증: `auth.py` (중앙 `app.db`의 users, 비번은 PBKDF2 해시)
- 데이터 격리: 유저마다 별도 `data/users/<id>/finance.db`
- API 키: 유저별로 **암호화(Fernet) 저장** (`app.db`의 user_secrets). 마스터키는 `.app_secret`(gitignore).
- 대시보드 사이드바 **🔑 내 API 키 설정**에서 각자 쿠팡/Gemini 키 입력.

## ☁️ 클라우드 배포 (무료: Streamlit Cloud + Neon Postgres)

로컬은 SQLite, 배포는 Postgres — **코드는 그대로**, `DATABASE_URL`만 바꾸면 됩니다(SQLAlchemy 추상화).

### 1) 무료 Postgres 만들기 (Neon)
1. [neon.tech](https://neon.tech) 가입 → 프로젝트 생성
2. 대시보드의 **Connection string**(`postgresql://user:pw@host/db`) 복사

### 2) 코드를 GitHub에 올리기
```powershell
cd "C:\Users\user\OneDrive\바탕 화면\AI\coupang-finance"
git init && git add . && git commit -m "쿠팡 재무 SaaS"
# github.com 에서 새 저장소 만든 뒤:
git remote add origin https://github.com/<본인>/coupang-finance.git
git branch -M main && git push -u origin main
```
> `.env`, `app.db`, `.app_secret` 은 `.gitignore`로 제외되어 올라가지 않습니다.

### 3) Streamlit Cloud 배포
1. [share.streamlit.io](https://share.streamlit.io) 가입 → **New app** → GitHub 저장소 선택 → `dashboard.py` 지정
2. **Advanced settings → Secrets** 에 아래를 붙여넣기 (`.streamlit/secrets.toml.example` 참고):
   ```toml
   DATABASE_URL = "postgresql://...(Neon 연결문자열)"
   APP_SECRET_KEY = "생성한_Fernet_키"
   ```
   Fernet 키 생성: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
3. **Deploy** → 몇 분 뒤 `https://<앱>.streamlit.app` 주소로 인터넷에서 접속 가능

배포 후엔 각 셀러가 그 주소로 들어와 **회원가입 → 내 키 입력 → 홈택스 업로드** 하면 됩니다.
데이터는 Neon Postgres에 유저별(user_id)로 영구 저장됩니다.

### ⚠️ 실서비스 확장 전 추가로 필요
- **DB**: ✅ Postgres 지원 완료(SQLAlchemy). 위 배포 가이드대로 `DATABASE_URL`만 설정하면 영속화됨.
- **시크릿**: ✅ `APP_SECRET_KEY`/`DATABASE_URL`을 Streamlit Secrets(또는 환경변수)로 주입. `.app_secret`은 로컬 전용.
- **법/규제(한국)** 🚨: 남의 통장 거래내역을 모아 제공하려면 마이데이터(본인신용정보관리업) 등
  규제 검토 필요. MVP는 통장 자동집계를 빼고 '사용자가 직접 입력'하는 범위로 운영 권장.
- **인증 강화**: 이메일 인증, 비밀번호 재설정, 세션 만료, 요금제(구독) 등은 다음 단계.
- **주의**: Streamlit Cloud 무료는 동시 사용자/리소스 한계가 있어, 사용자가 늘면 유료 호스팅(Render/Railway/클라우드 VM) 검토.

## 참고: 필드 매핑

쿠팡 응답의 실제 필드명은 계정/버전에 따라 다를 수 있습니다. `collectors.py` 의
`_map_sale()` / `_map_settlement()` 는 여러 후보 키를 유연하게 매핑하며, 원본 JSON은
`raw` 컬럼에 그대로 저장되므로 최초 실호출 응답을 확인해 매핑을 보정할 수 있습니다.
