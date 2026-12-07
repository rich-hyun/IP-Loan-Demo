# TPS 측정 결과 (native)

측정 시각: 2026-12-07T05:10:27.990Z ~ 2026-12-07T05:11:37.463Z

| ID | API | 엔드포인트 | 측정 요청 | 목표 TPS | 실측 TPS(평균) | 판정 | 평균 응답(ms) | p95(ms) | 성공률(%) | 정상/전체 |
|---|---|---|---|---|---|---|---|---|---|---|
| E01 | LLM 가치평가 API | IP 평가요청 | `POST /applications` | 10 | 2.03 | 미달 | 4577.0 | 8828.5 | 100.00 | 61/61 |
| E07 | IP RWA화 API | IP 가치평가서 등록 | `POST /applications/{id}/evaluation-report` | 5 | 8.67 | 무효(pool 소진) | 867.3 | 1180.3 | 100.00 | 260/260 |

## 회차별

| ID | 회차 | 시작 | 정상/전체 | TPS | 평균(ms) | p95(ms) | 성공률(%) |
|---|---|---|---|---|---|---|---|
| E01 | 1 | 2026-12-07T05:10:27.990Z | 61/61 | 2.03 | 4577.0 | 8828.5 | 100.00 |
| E07 | 1 | 2026-12-07T05:11:07.463Z | 260/260 | 8.67 | 867.3 | 1180.3 | 100.00 |

## 측정 환경

```json
{
  "measuredBy": "tools/tps-measure/tps-measure.mjs",
  "network": "native",
  "chain": "HardhatNetwork/3.0.0/@nomicfoundation/edr/0.3.8 (local test chain 31337, automine)",
  "manager": "0x5fbdb2315678afecb367f032d93f642f64180aa3",
  "api": "http://127.0.0.1:5101/api, http://127.0.0.1:5102/api (server/app.py, 2 processes x 4 threads via waitress; IPFS·LLM 평가·등록원부 API 는 시험 대역)",
  "host": {
    "os": "Linux 6.8.0-101-generic x64",
    "cpu": "AMD Ryzen 9 5950X 16-Core Processor",
    "logicalCores": 32,
    "memoryGB": 125.7,
    "node": "v22.21.0"
  },
  "virtualUsers": 10,
  "durationSeconds": 30,
  "runs": 1
}
```
