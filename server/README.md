# Flask API — 시범 MVP

신규 대출·특허평가는 단일 신청으로 연결됩니다. 신규 실행과 서명 API, 자동 산출 금액 어댑터, 재시도/복구, 로컬 QA 및 검증 방법은 [통합 흐름 가이드](LOAN_WORKFLOW.md)를 우선 참고하세요. 아래의 이전 공개 보고서 준비 API 설명은 기존 신청의 회귀 호환성에 해당합니다. 신규 신청은 서명된 업로드와 담당 평가사 검토를 요구합니다.

신규 신청은 Mustsem(7601, MST)의 HTTPS 이미지 Manager 0x65C40E399b145A9f9021652192C3e781dadbD2FA에 연결한다.
`contractVersion() == 2`, `tokenMediaVersion() == 2`이며 새 DB server/iploan-mustsem-https.db를 사용한다. 기존 계약 0x6D1004CB292e3ec45A4c4A0834C0eedAAbe16E38과 server/iploan-mustsem-v2.db는 보존하며 새 계약으로 이관하지 않는다.
IPLOAN_ZERO_GAS_PRICE=0으로 정상 수수료를 사용한다.

```bash
cd IP-Loan-Demo  # 저장소 루트
bash blockchain/scripts/start-mustsem-api.sh
```

이미 5001에서 실행 중이면 위 명령을 중복 실행하지 않는다.

설치·서버 시작·MetaMask 배포·단계별 확인은 [WSL 통합 테스트 가이드](../blockchain/README.md)를 따른다.
정적 프론트만이 아니라 계약 artifact와 web3 의존성도 필요하므로 server 폴더만 복사해 배포하지 않는다.

## 설정 (WSL Bash)

```bash
cd IP-Loan-Demo  # 저장소 루트
export IPLOAN_RPC_URL=https://block.mustree.kr
export IPLOAN_CHAIN_ID=7601
export IPLOAN_MANAGER_ADDRESS=0x65C40E399b145A9f9021652192C3e781dadbD2FA
export IPLOAN_DB_PATH="$PWD/server/iploan-mustsem-https.db"
export IPLOAN_ZERO_GAS_PRICE=0
export PORT=5001
server/.venv/bin/python server/app.py
```

.env.example은 참고용이며 자동 로드하지 않는다.
계약 미설정이면 기존 암호화 업로드 API는 사용 가능하지만 새 MVP 화면의 지갑 신청은 진행하지 않는다.

| 환경변수 | 기본값/의미 |
|---|---|
| PORT | 5001 |
| IPLOAN_DB_PATH | 이 worktree의 server/iploan.db |
| IPLOAN_RPC_URL | https://block.mustree.kr |
| IPLOAN_CHAIN_ID | 7601 |
| IPLOAN_MANAGER_ADDRESS | 기본 없음. 배포한 v2 Manager 필요 |
| IPLOAN_ASSIGNMENT_EVALUATOR | 담당 배정의 기본 평가사로 옮겨진다(아래 "담당 배정"). 비우면 등록된 평가사 중 임의 배정 |
| IPLOAN_ASSIGNMENT_BANK | 담당 배정의 기본 은행으로 옮겨진다. 비우면 등록된 은행 중 임의 배정 |
| IPLOAN_ASSIGNMENT_BY_BORROWER | `차주=평가사/은행,...` 차주별 배정으로 옮겨진다 |
| IPLOAN_IPFS_UPLOAD_URL | https://api.mustree.kr/upload |
| IPLOAN_IPFS_GATEWAY | https://rwa-gw.mustree.kr/ipfs/ |
| IPLOAN_MAX_DOCUMENT_BYTES | 20971520 |

## 시험 모드 (MetaMask 없이)

지갑이 없는 사용자가 전 과정을 눌러 볼 수 있게, 로그인과 컨트랙트 거래의 서명만 서버가 대신한다.
화면이 부르는 API와 체인에 남는 거래(보내는 지갑·메서드·인자)는 지갑 모드와 같다.

server/.env에 아래를 넣고 API를 다시 시작하면 켜진다. IPLOAN_AUTH_MODE 줄을 지우거나 wallet으로 바꾸면 꺼진다.

```bash
IPLOAN_AUTH_MODE=demo
IPLOAN_DEMO_KEY_BORROWER=0x...
IPLOAN_DEMO_KEY_EVALUATOR=0x...
IPLOAN_DEMO_KEY_BANK=0x...
```

- 각 키의 지갑은 계약에 그 역할로 등록돼 있고 가스 잔액이 있어야 한다. 평가사·은행 지갑은
  IPLOAN_ASSIGNMENT_* 로 그 차주에게 배정되는 주소와 같아야 다음 단계로 넘어간다.
- 켜진 동안 로그인 버튼은 서명 없이 차주 지갑으로 들어가고, 우측 상단 역할 메뉴에서 평가사·은행 지갑으로 바꾼다.
- 켜진 동안에는 화면을 여는 누구나 세 역할의 거래를 낼 수 있다. 시험 기간에만 켜고, 관리자 지갑의 키는 넣지 않는다.
- 키는 .env에만 둔다(.gitignore 대상). API 응답에는 주소만 실린다(/api/chain/config의 demoWallets).

## 관리자 비밀번호로 역할 주소 관리

admin.html의 주소 추가·권한 회수를 관리자 MetaMask 지갑 없이 비밀번호로 한다. 거래는 서버가 관리자 지갑의 키로 서명해 보낸다.
server/.env에 아래 두 줄을 넣고 API를 다시 시작하면 켜진다. 한 줄이라도 없으면 꺼져 있고, admin.html은 지금처럼 관리자 지갑으로 동작한다.

```bash
IPLOAN_ADMIN_PASSWORD=...        # 12자 이상. 더 짧으면 켜지지 않는다
IPLOAN_ADMIN_SIGNER_KEY=0x...    # 계약의 관리자 권한(DEFAULT_ADMIN_ROLE)을 가진 지갑의 개인키
```

- 켜진 동안에는 비밀번호를 아는 누구나 차주·평가사·은행 주소를 추가·회수할 수 있다(POST /api/admin/roles).
  자기 지갑을 은행·평가사로 등록할 수도 있으므로 비밀번호는 관리자 권한과 같게 다룬다.
- 비밀번호로는 세 역할만 바꾼다. 관리자 권한 변경과 계약 배포는 관리자 지갑으로만 한다.
- 비밀번호를 5번 틀리면 5분간 거절한다(작업 프로세스별로 센다). 서명 지갑에는 가스 잔액이 있어야 한다.
- 주소를 추가하면(이미 그 역할이 있어도) 그 주소의 MST가 0.00005보다 적을 때 서명 지갑에서 0.0001 MST를 함께 보낸다.
  담당 배정을 저장할 때도 지정한 평가사·은행에 같은 조건으로 보낸다. 가스 가격 107 wei 기준으로 거래 수십만 번 분량이다.
  보내지 못해도(서명 지갑 잔액 부족 등) 주소 추가·배정 저장은 그대로 되고, 화면 결과 칸에 이유가 나온다.
  MetaMask 모드에서는 역할 추가 뒤 관리자 지갑이 0.0001 MST 전송을 한 번 더 승인받는다. 금액은 server/admin_roles.py의 GAS_TOP_UP_WEI.
- 비밀번호와 키는 .env에만 둔다(.gitignore 대상). API 응답에는 켜짐 여부만 실린다(/api/chain/config의 adminPassword).

## 담당 배정 (관리자 화면)

어느 차주의 신청을 어느 평가사·은행이 맡을지는 admin.html의 **담당 배정**에서 관리자 비밀번호로 정한다(server/assignments.py, DB 표 `assignment_rules`).
저장하면 바로 적용되고 API를 다시 시작할 필요가 없다.

- 차주별 줄이 있으면 그 줄, 칸이 비었거나 줄이 없으면 **기본** 줄을 따른다. 기본도 비었으면 등록된 주소 중 임의로 고른다.
- 저장할 때 평가사·은행 주소가 지금 그 역할을 가졌는지, 차주 본인이나 평가사=은행이 아닌지 확인한다. 나중에 역할이 회수되면 그 배정은 다른 주소로 바꾸지 않고 접수·평가를 거절한다.
- 평가사는 신청 접수 때, 은행은 평가가 70% 기준을 통과할 때 정해지고 그 뒤에는 바뀌지 않는다. 배정을 바꿔도 이미 담당이 정해진 신청은 그대로다.
- .env의 `IPLOAN_ASSIGNMENT_*` 세 줄은 API가 시작할 때 이 표로 옮겨진다. 단 지난번에 옮긴 값과 같으면 건너뛰므로, 같은 .env로 재시작해도 화면에서 저장한 배정이 유지된다. .env를 고쳐 재시작하면 표 전체가 .env 내용으로 바뀐다.
- 조회(GET /api/admin/assignments)는 공개 주소만 돌려준다. 변경(POST)은 관리자 비밀번호가 켜져 있을 때만 된다.

## 연결과 보안 범위

- server/chain.py는 RPC·계약·역할·신청 내용·소유권을 읽고 확인한다. 서명 키·자동 tx 없음.
  서버가 거래에 서명하는 것은 위 시험 모드(server/demo_mode.py)나 관리자 비밀번호(server/admin_roles.py)를 켰을 때뿐이다.
- /sync는 실제 체인 상태만 반영한다. 클라이언트 tokenId·status·상환금액을 증거로 받아들이지 않는다.
- 담당자 배정: 평가사는 신청 접수 시, 은행·여신심사역은 70% 기준을 통과하는 평가보고서 준비 시 체인의 역할 보유자 중에서 고른다.
  클라이언트가 보낸 담당자 주소는 쓰지 않으며, 차주 본인과 해당 신청의 평가사는 후보에서 제외한다.
  한 번 정한 배정은 설정을 바꿔도 유지된다. 준비된 은행이 평가 확정 전에 역할을 잃은 경우에만 다시 고른다.
- 계약은 담당자의 역할과 신청별 고정만 검증한다. 차주·평가사가 계약을 직접 호출해 다른 등록 주소를 넣으면
  /sync가 서버 배정과 다르다는 오류로 거절하고 원본 열람도 막는다. 체인에서 서버 배정을 강제하지는 않는다.
- 온체인 신청에 대한 기존 PATCH와 계약 연결 중 DB reset은 409로 거절한다.
- AES 키·salt는 SQLite에 저장한다. 신청 공개 API에는 포함하지 않는다.
- 원본은 일회성 5분 nonce·MetaMask personal_sign·현재 SBT/NFT 소유권·현재 역할 보유 확인 후 복호화해서 반환한다.
- 기업 프로필은 제출 저장 성공 시 자동 생성/갱신한다. 별도 저장 버튼 없음.
- 회사 선택·역할 UI는 인증이 아니다. 일반 목록·프로필·보고서 준비 API는 데모 공개 API다.
- 보고서 JSON은 공개 가상 내용이다. 원부 진위 대조·LLM은 mock. 실제 개인정보·영업비밀을 쓰지 않는다.
- Flask 개발 서버·메모리 nonce는 로컬/내부 시연용이다. 실제 서비스 공개 전 별도 인가·키 보호·운영 설계 필요.
- DB와 암호문을 잃으면 원본 복구가 불가능할 수 있다. SQLite 키 포함 백업도 비밀 데이터로 취급한다.
- 로컬 체인 초기화와 DB 초기화는 같은 작업이 아니다. DB 파일을 다른 네트워크에 재사용하지 않는다.

API 전체와 상태는 [설계 문서](../docs/대출신청-암호화-토큰-설계.md)에 정리했다.

## 자동 테스트

```bash
cd IP-Loan-Demo  # 저장소 루트
IPLOAN_MANAGER_ADDRESS= server/.venv/bin/python -m unittest server.test_app server.test_patent_integration server.test_participant_assignment server.test_demo_mode server.test_admin_roles server.test_assignments -v
node --test js/app.test.cjs js/chain.test.cjs js/chain.demo.test.cjs js/admin.test.cjs
cd blockchain
npm test
```

실제 EVM 통합 테스트는 임시 DB·임시 Flask 서버·mock IPFS를 사용한다.
수동 프론트 테스트는 실제 회사 IPFS를 호출하므로 반드시 가상 PDF만 사용한다.

## 특허 공고전문 평가 API

`patent_app.py`의 `/api/patent` 경로와 기존 `patent-iploan.db`, `patent-uploads/`는 이력 조회용으로 보존합니다. 통합 서버에서 이전 쓰기 경로는 410입니다. 새 보고서 작업은 대출 DB의 `loan_evaluations`에 연결하며 기존 `patent_api.py` 클라이언트로 실제 서비스를 호출합니다. 서버 전용 `.env`에서 `IPLOAN_PATENT_API_URL`, `IPLOAN_PATENT_API_TOKEN`을 읽습니다. [통합 흐름 가이드](LOAN_WORKFLOW.md)와 이전 공급자 API 설명인 [PATENT_API.md](PATENT_API.md)를 구분해 참고하세요.

현재 운영 서버의 `gunicorn.conf.py`는 4개 스레드와 120초 timeout을 설정합니다. 기존 unit의 작업 디렉터리가 이 폴더이면 Gunicorn HUP으로 코드와 이 설정을 함께 읽습니다. Nginx에는 저장소의 `nginx-iploan-api.conf`에 있는 `client_max_body_size 51m`과 120초 프록시 timeout을 적용해야 50MiB PDF를 접수할 수 있습니다.
