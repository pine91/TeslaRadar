# TeslaRadar

Tesla(TSLA)의 6시간 가격, 세계 경제 이슈, Fed·ECB 정책과 Tesla 회계 공시를 분석하는 AI 리서치 에이전트입니다. 올거나이즈코리아 AI Native 백엔드 엔지니어 지원 포트폴리오로 만들었습니다.

## 실행

Python 3.11 이상이 필요합니다.

```bash
git clone https://github.com/pine91/TeslaRadar.git
cd TeslaRadar
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

- 대시보드 `http://127.0.0.1:3000`
- FastAPI OpenAPI 문서 `http://127.0.0.1:3000/docs`
- 샘플 모드는 시연용 합성 자료를 사용하며 외부 요청과 DB 연결 없이 실행됩니다.
- **라이브 조회**는 실제 시세와 RSS를 요청합니다. SEC 접속에는 `SEC_USER_AGENT`에 운영자 이름과 연락 가능한 이메일을 설정하세요. OpenAI를 사용하려면 실행 환경에 `OPENAI_API_KEY`를 설정하세요.

## 공식 문서 검색 및 분석 이력

PostgreSQL 연결 주소를 `DATABASE_URL`에 설정하면 앱 시작 시 스키마가 준비됩니다. 공식 문서를 색인한 뒤 앱을 시작하세요.

```bash
export DATABASE_URL='postgresql://radar:your-password@127.0.0.1:5432/radar'
export SEC_USER_AGENT='TeslaRadar your-email@example.com'
python ingest.py --official
python evaluate.py
python app.py
```

색인은 최신 Tesla 10-Q와 10-K 원문, Fed·ECB의 최근 HTML 발표문을 수집합니다. 본문과 회계 주석의 문단 텍스트를 색인하며, XBRL의 정량 데이터 추출은 별도 경로로 유지합니다. 문단에는 출처 URL, 문서 내 섹션과 앵커가 있으면 그 위치, 색인 문단 번호가 포함됩니다. 문서에 앵커가 없으면 원문 페이지로 연결합니다. 주기적인 자료 업데이트에는 `python ingest.py --official`을 다시 실행하세요.

### 접근 권한

고엔트로피 토큰을 발급하고 서버에는 토큰의 SHA-256 해시를 사용자별 JSON으로 넣습니다. 토큰은 화면의 **공시·정책 원문 검색** 또는 API의 `Authorization: Bearer` 헤더에 사용합니다.

```bash
export RADAR_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export RADAR_TOKEN_HASHES="$(python -c 'import hashlib,json,os; print(json.dumps({"analyst": hashlib.sha256(os.environ["RADAR_TOKEN"].encode()).hexdigest()}))')"
```

서버는 공개 문서와 호출자 소유 문서만 검색하며, 같은 호출자의 분석 이력만 반환합니다. `ingest.py --manifest /path/to/manifest.json`으로 관리자가 로컬 HTML을 추가할 수 있습니다. 형식은 `[{"owner":"analyst","title":"문서 제목","url":"https://example.org/report","file":"report.html"}]`이며 `file`은 매니페스트 기준 경로입니다. `owner`를 생략하면 공개 문서입니다.

클라우드 모델을 활성화하면 검색된 문단과 질문이 설정된 모델 서비스로 전송됩니다. 외부 전송이 제한된 문서는 로컬 모델 구성에서 처리하세요. 외부 사용자에게 서비스할 때는 TLS를 앞단에 두고 토큰 발급·회전과 호출량 제한을 관리하세요.

### 분석 API

| 요청 | 결과 |
| --- | --- |
| `GET /health` | 프로세스 상태 |
| `GET /api/v1/analysis?mode=demo\|live` | 시세·뉴스·회계 스냅샷, 출처별 수집 결과, 캐시 헤더 |
| `POST /api/v1/research` | 인증된 사용자의 원문 검색·브리핑, 문단 인용, 분석 실행 ID |
| `GET /api/v1/runs` | 인증된 사용자의 최근 분석 20건 |
| `GET /api/v1/runs/{id}` | 해당 사용자의 분석 결과 |

```bash
curl -fsS http://127.0.0.1:3000/api/v1/research \
  -H "Authorization: Bearer $RADAR_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"question":"Tesla의 최근 마진과 현금흐름은?","include_live":true}'
```

`include_live`를 생략하면 색인된 자료로만 답합니다. 검색 결과가 없으면 `no_evidence` 상태를 반환합니다. OpenAI 또는 로컬 모델이 없거나 실패하면 관련 원문 문단을 그대로 보여줍니다. 각 답변의 인용 ID는 제공된 근거와 대조합니다. 문단만 인용한 답변은 해당 문단에 없는 숫자를 포함하면 원문 발췌로 대체합니다. ID 검증으로 주장과 원문의 의미 일치까지 보장할 수는 없습니다.

## 분석 기준과 설계

| 항목 | 기준 |
| --- | --- |
| TSLA 6시간 수익률 | Yahoo Finance 최신 정규장 1시간 봉과 정확히 6시간 앞의 봉을 비교합니다. 장 마감 별도 스냅샷과 누락 값을 제외합니다. 기준값이 없으면 수익률을 비우고 관측치만 표시합니다. 시세는 공급자에 따라 지연될 수 있습니다. |
| 세계 경제·통화정책 | BBC Business RSS의 제목과 링크, Fed 통화정책 RSS와 ECB 보도자료 RSS를 읽습니다. 문서 검색은 별도로 색인된 Fed·ECB 원문을 사용합니다. |
| SEC 회계 지표 | 가장 최근 보고기간의 공시 XBRL에서 매출, 순이익, 현금, 총자산을 추출합니다. 10-Q의 분기 실적과 누적 실적을 구분합니다. |
| 문단 검색 | PostgreSQL GIN 전문 검색과 섹션 가중치로 상위 5개 문단을 선택합니다. 자주 쓰는 한국어 금융 용어를 영어 검색어로 확장합니다. |
| 출처 장애 | 수집을 병렬로 실행합니다. 일시적 연결 오류와 일부 게이트웨이 오류는 한 번 재시도하고, 부분 실패 시 수집한 출처를 반환합니다. 전체 출처 장애는 `503`을 반환합니다. |
| 성능·비용 | 공개 라이브 결과를 프로세스 내에서 180초 캐시합니다. 문서 검색과 모델 호출 시간을 기록하고 모델이 반환한 토큰 사용량을 이력에 저장합니다. 문단 수와 출력 토큰에는 상한이 있습니다. |

`providers.py`는 외부 수집, `agent.py`는 시세·공시 브리핑과 모델 연동, `ingest.py`는 문단 추출·색인, `store.py`는 권한이 적용된 저장·검색, `research.py`는 질문별 검색·합성을 담당합니다. SQL 전문 검색으로 검색, 권한 필터, 이력 저장을 한 DB에서 운영합니다.

### 검증과 운영

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
node --check static/app.js
python evaluate.py
```

- GitHub Actions는 PostgreSQL 서비스에서 검색·인용·권한·이력 통합 테스트를 실행합니다.
- 검색 평가는 `evaluation/questions.json`의 고정 질문마다 상위 5개 결과에 기대 출처와 주제어가 있는지 검사합니다. 실패 사례는 질문과 기대 근거를 함께 보완할 수 있습니다.
- 캐시 검증은 같은 라이브 요청을 두 번 호출해 `X-Radar-Cache`의 `miss`/ `hit`과 `Server-Timing`을 비교합니다. 분석 이력의 `telemetry`에는 검색 시간, 모델 처리 시간과 모델이 제공한 토큰 수가 저장됩니다. 토큰 비용은 배포 시점의 모델 단가에 따라 산정합니다.
- 운영 배포에서는 DB 볼륨 백업과 복원, TLS, 모니터링, 보존 기간을 환경에 맞게 적용해야 합니다. 이 프로젝트의 검증 범위는 단일 인스턴스와 PostgreSQL입니다.

## 컨테이너 배포

`POSTGRES_PASSWORD`에는 URL에 그대로 쓸 수 있는 영문·숫자 또는 URL-safe 난수를 사용합니다. 아래 명령은 기본적으로 로컬 인터페이스에만 웹 포트를 엽니다. 환경 변수는 실행 셸 또는 Git에서 제외된 `.env`로 전달할 수 있습니다.

```bash
export POSTGRES_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
docker compose up --build -d
docker compose exec api python ingest.py --official
```

위 구성은 외부 OpenAI API를 사용합니다. 키가 없으면 검색 원문을 반환합니다. 사내 로컬 추론 구성은 PostgreSQL과 Ollama를 실행합니다.

```bash
docker compose -f compose.yaml -f compose.local.yaml up --build -d
docker compose -f compose.yaml -f compose.local.yaml run --rm model-init
```

기본 모델은 `qwen2.5:3b`입니다. 외부 네트워크가 차단된 환경에서는 모델과 이미지, 검색 문서를 사전 반입해야 합니다. 로컬 모델 구성을 사용하면 질의는 서버 내부 모델로 전달됩니다. 색인된 문서만 사용하는 질문에는 외부 라이브 조회가 필요 없습니다. Ollama 대신 OpenAI 호환 로컬 서버를 사용하려면 `MODEL_BACKEND=local`, `LOCAL_MODEL_URL`, `LOCAL_MODEL`을 설정하세요.
