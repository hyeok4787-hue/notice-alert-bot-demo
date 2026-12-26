# 🔔 notice-alert-bot-demo — 공고 알림 초미니 텔레그램 봇

공개된 공고·지원사업 페이지를 **3시간마다 자동으로 확인**해서, 새 공고가 올라오면 **텔레그램으로 알려주는** 초경량 알림 봇입니다.
**서버 없이 GitHub Actions 무료 실행**, **표준 라이브러리만 사용(설치할 패키지 0개)**, **비밀값 하드코딩 0건**으로 동작합니다.

기본 소스 2곳은 실제로 응답·파싱을 확인한 공개 목록 페이지입니다.

| 소스 | 페이지 | 방식 | 수집 |
|---|---|---|---|
| K-Startup 사업공고(모집중) | `k-startup.go.kr/web/contents/bizpbanc-ongoing.do` | 공개 HTML 목록 | 15건 (제목·기관·등록일·**마감일**) |
| 중소벤처기업부 사업공고 | `mss.go.kr/site/smba/ex/bbs/List.do?cbIdx=310` | 공개 HTML 목록 | 10건 (제목·등록일) |

---

## 왜 이 봇인가 — 차별점 3줄

1. **PC 상시 가동 0 · 서버비 0원** — GitHub Actions 무료 한도 안에서 3시간마다 자동 실행. 집 PC를 켜 둘 필요도, 월 호스팅비도 없습니다.
2. **멈추면 먼저 알려주는 장애 감지 내장** — 사이트가 막히거나 구조가 바뀌어 파싱이 0건이면, **2회 연속 실패 시 텔레그램으로 `[점검 필요]` 알림**이 먼저 옵니다. 복구되면 `[복구 완료]`까지.
3. **합법 공개 페이지 전용** — 로그인·캡차·유료 API 없이 누구나 볼 수 있는 공개 페이지만, 3시간에 1회씩 조용히 요청합니다. 티켓팅·매크로·봇 차단 우회는 다루지 않습니다.

---

## 동작 구조

```
┌──────────────────────────────┐
│  GitHub Actions (3시간마다)   │  ← schedule: "0 */3 * * *"  +  수동 Run workflow
└──────────────┬───────────────┘
               ▼
   check_notices.py  (표준 라이브러리만)
        │
        ├─ ① 공개 소스 2곳 수집 ──▶ K-Startup 사업공고(HTML)  /  중소벤처기업부 사업공고(HTML)
        │        │  (타임아웃 15초 · 실패 시 1회 재시도)
        │        ▼
        │   ② 파싱 (제목·기관·링크·등록일·마감일)
        │        ├─ 파싱 0건 / HTTP 오류 → 실패 카운트 +1
        │        │       └─ 연속 2회 → 🛠 [점검 필요] 알림 (복구 시 ✅ [복구 완료])
        │        ▼
        ├─ ③ 키워드 필터 (include_keywords / exclude_keywords)
        ├─ ④ 중복 제거 (seen.json · 최근 200건 유지 · 결정론적 정렬)
        ├─ ⑤ [긴급/마감임박] 판정 (마감 D-day ≤ 3일 또는 긴급 키워드)
        ▼
   ⑥ 텔레그램 발송 (TELEGRAM_BOT_TOKEN·CHAT_ID 가 없으면 DRY_RUN 콘솔 출력, exit 0)
        │   · DRY_RUN(--dry-run·DRY_RUN·토큰 미설정)에서는 seen.json 을 저장/변경하지 않음
        │   · [점검 필요]·[복구 완료] 상태 확정도 텔레그램 발송 성공 후에만
        ▼
   seen.json 변경 시(LIVE 실행만) GitHub Actions 봇이 자동 커밋 ([skip ci])
```

---

## 알림 문구 예시

**① 일반 신규 공고**

```
🔔 [창업진흥원] 2027년 「모두의 창업 프로젝트」 멘토기관 모집 수정공고
🏷 키워드: 창업, 모집, 공고
📅 등록 2026-12-24 · 마감 D-18 (2027-01-14)
🔗 바로가기: https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do?schM=view&id=180030
📌 출처: K-Startup 사업공고(모집중)
```

**② 긴급 / 마감임박** (마감 3일 이내이거나 제목에 `긴급·선착순·조기마감` 등이 있으면 자동 표시)

```
🔔 [긴급/마감임박] [서울시립대학교 창업지원단] [서울시립대학교 캠퍼스타운] 2027년「서울 임팩트 트랙 시스템」창업경진대회 및 캠퍼스타운 입주기업 모집
🏷 키워드: 창업, 모집
📅 등록 2026-12-22 · 오늘 마감 (2026-12-27)
🔗 바로가기: https://www.k-startup.go.kr/web/contents/bizpbanc-ongoing.do?schM=view&id=180017
📌 출처: K-Startup 사업공고(모집중)
```

**③ 장애 감지 (Self-Health Alert)** — 같은 소스가 2회 연속 실패하면 공고 알림보다 먼저 옵니다

```
🛠 [점검 필요] K-Startup 사업공고(모집중) 응답/구조 변경 감지 (연속 2회)
사이트가 응답하지 않거나 공고 목록 구조가 바뀐 것으로 보입니다.
잠시 후 자동으로 다시 시도하며, 복구되면 알려드립니다.
마지막 오류: HTTP 503
```

**④ 복구 알림**

```
✅ [복구 완료] K-Startup 사업공고(모집중) 정상 응답 확인 (연속 2회 실패 후 복구)
```

---

## ⏱ 5분 세팅 가이드 (비개발자도 따라 하기)

> 준비물: 텔레그램 앱, GitHub 계정. 코드는 직접 만질 필요 없습니다.

### 1단계 — 텔레그램 봇 만들기 (약 2분)

1. 텔레그램에서 **@BotFather** 를 검색해 대화를 엽니다.
2. `/newbot` 전송 → 봇 이름(예: `내 공고 알림`) → 사용자명(예: `my_notice_alert_bot`, 반드시 `bot`으로 끝)을 입력합니다.
3. BotFather가 주는 **토큰**을 복사해 둡니다. (`123456789:AAE...` 형태 — 이 값은 절대 공개하지 마세요.)
4. 방금 만든 봇과의 대화방에서 **`/start`** 를 한 번 눌러 줍니다. (봇이 먼저 메시지를 보내려면 대화 시작이 필요합니다.)

### 2단계 — 내 chat_id 확인 (약 1분)

1. 브라우저에서 아래 주소를 엽니다. `<토큰>` 자리에 1단계 토큰을 넣습니다.
   `https://api.telegram.org/bot<토큰>/getUpdates`
2. 결과에서 `"chat":{"id":123456789,` 의 **숫자**를 복사합니다. (그룹/채널이면 음수일 수 있습니다.)
3. 화면에 아무것도 없으면 봇에게 `/start` 를 한 번 더 보내고 새로고침합니다.

> ⚠️ **토큰이 들어간 URL 주의** — 위 주소는 토큰이 URL에 그대로 들어가서 **브라우저 방문 기록·복사한 링크·공유 기록에 남습니다.**
> 확인이 끝나면 해당 주소의 **브라우저 방문 기록(캐시 포함)과 복사한 링크를 삭제**하세요.
> 토큰이 노출됐다고 판단되면 텔레그램 **@BotFather → `/revoke`** 로 토큰을 즉시 재발급받고,
> GitHub Secrets의 `TELEGRAM_BOT_TOKEN` 도 새 값으로 바꾸세요. (재발급하면 기존 토큰은 바로 무효화됩니다.)

### 3단계 — GitHub 저장소에 Secret 2개 입력 (약 1분)

1. 이 저장소를 **Fork** 합니다. (또는 **Use this template → Create a new repository**, 꼭 Public 권장 — Actions 무료)
   > ⚠️ **Public 저장소 주의**: 저장소가 공개이므로 `config.json` 의 **키워드·소스 URL** 과 `seen.json` 의 **수집 기록(어떤 공고를 언제 봤는지)** 이 누구에게나 보입니다. 토큰·chat_id 는 GitHub Secrets 에만 넣고 파일에 적지 마세요. 키워드·소스를 비공개로 두고 싶으면 Private 저장소(월 무료 Actions 분수 제한 있음)를 쓰세요.
2. 저장소의 **Settings → Secrets and variables → Actions → New repository secret** 로 갑니다.
   - Name: `TELEGRAM_BOT_TOKEN` / Secret: 1단계 토큰 → **Add secret**
   - Name: `TELEGRAM_CHAT_ID` / Secret: 2단계 숫자 → **Add secret**
3. (Fork한 경우) **Actions** 탭을 열고 `I understand my workflows, go ahead and enable them` 을 눌러 활성화합니다.

### 4단계 — 바로 실행해 보기 (약 30초)

1. 저장소의 **Actions** 탭 → 왼쪽 `watch-notices` → **Run workflow**.
2. 먼저 연습할 땐 **`dry_run` 체크** 후 실행 → 텔레그램에 보내지 않고 로그에만 출력됩니다. (`dry_run` 은 **`seen.json` 을 변경하지 않습니다** — 연습 알림이 기록되거나 기존 기록을 덮어쓰지 않습니다.)
3. 실행이 끝나면(초록색 ✓) 로그의 `공고 15건 수집 · 신규 알림 …` 줄과 `[DRY_RUN] 텔레그램으로 보낼 메시지` 를 확인합니다.
4. 체크를 풀고 한 번 더 **Run workflow** → 텔레그램에 알림이 도착합니다.

### 5단계 — (선택) 키워드 바꾸기

`config.json` 의 `filters` 만 고치면 됩니다. 저장소에서 파일을 열고 연필(Edit) 아이콘 → 수정 → **Commit changes**.

```json
"filters": {
  "include_keywords": ["청년", "보조금", "창업", "지원"],
  "exclude_keywords": ["채용", "인사"]
}
```

- `include_keywords`: **하나라도** 제목에 들어 있으면 알림 (빈 배열 `[]` = 전부 알림)
- `exclude_keywords`: 하나라도 들어 있으면 알림 제외
- 바꾼 뒤 **Actions → watch-notices → Run workflow** 로 바로 확인할 수 있습니다.

> 💡 첫 실행에는 지금 올라와 있는 최신 공고가 한 번에 옵니다(한 번에 최대 `max_notifications_per_run` 건, 기본 6건 — 나머지는 다음 실행에서). 그다음부터는 **진짜 새 공고만** 옵니다.
> 💡 Secrets 를 아직 넣지 않았어도 Actions 는 정상 종료(초록색)하며, **DRY_RUN** 으로 콘솔에만 출력합니다.

---

## ⚙️ 설정 파일 (`config.json`) 한눈에 보기

| 항목 | 기본값 | 설명 |
|---|---|---|
| `settings.max_notifications_per_run` | `6` | 한 실행에서 보낼 최대 알림 수 (초과분은 다음 실행으로) |
| `settings.seen_limit` | `200` | 기억할 최근 공고 수 (오래된 것부터 자동 정리) |
| `settings.urgent_days` | `3` | 마감이 이 일수 이내면 `[긴급/마감임박]` 표시 |
| `settings.urgent_keywords` | 긴급·선착순·조기마감… | 제목에 이 단어가 있으면 `[긴급/마감임박]` 표시 |
| `settings.health_alert_threshold` | `2` | 같은 소스가 연속 몇 회 실패하면 `[점검 필요]` 알림을 보낼지 |
| `settings.timeout_seconds` / `retries` | `15` / `1` | 요청 타임아웃 · 실패 시 재시도 횟수 |
| `filters.include_keywords` | 창업·지원·모집·공고 | 포함 키워드 (OR, 빈 배열이면 전체) |
| `filters.exclude_keywords` | 채용 | 제외 키워드 |
| `sources[]` | 2곳 | 아래 "소스 추가하기" 참고 |

### 소스 추가하기 — ① 공개 RSS (가장 쉬움)

`config.example.json` 의 마지막 항목처럼 `"type": "rss"` 로 추가하면 끝입니다.

```json
{
  "id": "kstartup_rss",
  "name": "K-Startup 공고 RSS",
  "type": "rss",
  "url": "https://www.k-startup.go.kr/web/contents/rss/bizpbanc-ongoing.do",
  "org": "K-Startup"
}
```

- 대부분의 공공기관·언론사 사이트는 `…/rss/…` 같은 **공식 RSS** 를 제공합니다. 주소를 브라우저로 열었을 때 `<?xml …><rss …>` 가 보이면 바로 쓸 수 있습니다.
- RSS 항목의 `title`, `link`, `pubDate`, `guid` 를 자동으로 읽어 표준 형식으로 통일합니다.

### 소스 추가하기 — ② 공개 HTML 목록 페이지

RSS 가 없는 사이트는 페이지에서 "행(row)"과 "제목"을 지정합니다. (기본 설정이 그 예시입니다.)

```json
{
  "id": "mss",
  "name": "중소벤처기업부 사업공고",
  "type": "html",
  "url": "https://www.mss.go.kr/site/smba/ex/bbs/List.do?cbIdx=310",
  "row_selector": "div.board_list tbody tr",
  "title_selector": "td.subject a.pc-detail",
  "link_regex": "doBbsFView\\('310','(\\d+)'",
  "link_template": "https://www.mss.go.kr/site/smba/ex/bbs/View.do?cbIdx=310&bcIdx=\\1",
  "date_regex": "(\\d{4}\\.\\d{2}\\.\\d{2})",
  "date_format": "%Y.%m.%d",
  "org": "중소벤처기업부"
}
```

| 키 | 의미 |
|---|---|
| `row_selector` | 공고 한 건에 해당하는 행 (지원: `tag`, `.class`, `#id`, 자손 공백, 자식 `>`) |
| `title_selector` | 행 안에서 제목 글자가 있는 요소 |
| `link_regex` / `link_template` | 행 안의 링크(href·onclick 등)에서 ID를 뽑는 정규식 → 상세 URL 조립 (`\1`, `\2` 로 치환) |
| `date_regex` / `date_format` | 행 글자에서 등록일 추출 |
| `deadline_regex` | 있으면 마감일 추출 → `[긴급/마감임박]`·D-day 표시에 사용 (예: `등록일자\s*(… )` 옆의 `마감일자`) |
| `org_selector` / `org_index` | 행 안에서 기관명 뽑기 (없으면 `org` 고정값 사용) |

> 사이트에 **공식 RSS** 가 있는데도 HTML 을 쓰는 이유는, K-Startup 의 경우 RSS 에 **마감일**이 없고 목록 페이지에는 있어서 마감 임박 표시를 할 수 있기 때문입니다. 둘 다 쓸 수 있으니 원하는 쪽을 고르세요.

### 새 소스 추가 전 체크리스트 (필수)

1. **robots.txt 확인** — `https://<사이트 도메인>/robots.txt` 를 열어 `User-agent: *` 규칙에서 내가 읽으려는 **정확한 경로**가 `Disallow` 에 걸리지 않았는지 봅니다. (경로는 앞부분 일치 기준 — 예: `Disallow: /bizpbanc-ongoing.do` 는 `/bizpbanc-ongoing.do` 로 시작하는 경로만 해당)
2. **이용약관·수집 정책 확인** — 사이트 이용약관·저작권 안내에 자동 수집(크롤링)·봇 접근을 금지하거나 제한하는 조항이 있는지 봅니다. 금지 조항이 있으면 그 소스는 넣지 않습니다.
3. **공개 페이지인지 확인** — 로그인·회원 전용·캡차·유료 API 없이 누구나 볼 수 있는 페이지만 대상으로 합니다.
4. **요청 간격 유지** — 3시간에 1회 스케줄은 그대로 두고, `timeout_seconds`·`retries` 를 과하게 늘려 같은 사이트를 자주 요청하지 않습니다.
5. **확인 결과 메모** — 확인한 날짜와 robots.txt·약관에서 본 내용을 기록해 둡니다. 둘 다 언제든 바뀔 수 있어 정기적으로 다시 확인합니다.

---

## ✅ 지원 범위 / ❌ 미지원 범위

| 구분 | 내용 |
|---|---|
| ✅ 지원 | 공개 **RSS**, 공개 **HTML 목록** 페이지 |
| ✅ 지원 | 키워드 필터 (`include_keywords` / `exclude_keywords`) |
| ✅ 지원 | `[긴급/마감임박]` 표시 · 마감 D-day (마감일을 뽑을 수 있는 소스) |
| ✅ 지원 | 중복 제거(`seen.json`, 최근 200건) · 자동 커밋 |
| ✅ 지원 | 텔레그램 발송 + **장애 감지(`[점검 필요]`)·복구 알림** |
| ✅ 지원 | DRY_RUN (Secrets 없이 안전 실행), 3시간 스케줄 + 수동 실행 |
| ❌ 미지원 | **로그인이 필요한 페이지** (마이페이지·회원 전용 공고 등) |
| ❌ 미지원 | **캡차·봇 차단 우회**, 차단 우회용 프록시/IP 우회 |
| ❌ 미지원 | **티켓팅·선착순 자동 구매/예약** (매크로·비공식 수집 불가) |
| ❌ 미지원 | 유료 API 키가 필요한 사이트 (데이터 포털 OpenAPI 등 — 필요 시 별도 추가 개발) |
| ❌ 미지원 | 카카오톡 알림톡·SMS 발송 (텔레그램 전용) |
| ❌ 미지원 | 비공개 정보·개인정보 수집 |

> 이 봇은 공공기관·민간 사이트가 **누구에게나 공개한 페이지만** 3시간에 1회 정중하게 읽습니다.
> 기본 소스 2곳의 `robots.txt` 확인 결과(2026-12-27 확인 시점):
> - `www.k-startup.go.kr` — `User-agent: * / Allow: /` 아래 일부 경로를 `Disallow` 로 막아 두었고(`/bizpbanc-ongoing.do` 등), 봇이 읽는 `/web/contents/bizpbanc-ongoing.do` 는 그 접두 규칙에 걸리지 않아 허용 범위였습니다.
> - `www.mss.go.kr` — `User-agent: * / Allow: /`.
>
> 이는 **robots.txt 를 확인한 시점 기준일 뿐 보장이 아니며, 각 사이트 이용약관은 별도로 확인해 주세요.** `robots.txt` 와 이용약관은 언제든 바뀔 수 있으므로, 새 소스를 추가할 때는 위 **새 소스 추가 전 체크리스트**로 직접 확인하고, 바뀐 경우 해당 소스 사용을 중단하세요.

---

## 🛠 사이트 구조 변경 시 대응 (1장)

사이트가 개편되어 HTML 구조가 바뀌면 파싱 결과가 **0건**이 됩니다. 그때 이 봇은 조용히 멈추지 않고 **2회 연속 실패(약 6시간) 시 텔레그램으로 먼저 알려줍니다.**

```
🛠 [점검 필요] K-Startup 사업공고(모집중) 응답/구조 변경 감지 (연속 2회)
```

**대응 순서**

1. **원 사이트 확인** — 브라우저에서 `config.json` 의 `url` 을 열어 사이트가 정상인지 봅니다.
   - 점검 페이지·일시 오류라면 **아무것도 안 해도 됩니다.** 다음 실행에서 복구되면 `✅ [복구 완료]` 가 옵니다.
2. **구조가 바뀌었다면** — `config.json` 의 해당 소스에서 아래 2~3개 값만 새 페이지에 맞게 고칩니다.
   - `row_selector`(행), `title_selector`(제목), `link_regex` + `link_template`(링크), `date_regex`(날짜)
   - 방법: 브라우저에서 `F12` → 공고 제목을 우클릭 → **검사(Inspect)** → 행·제목을 감싼 태그의 `class`/`id`를 그대로 적습니다.
3. **바로 검증** — **Actions → watch-notices → Run workflow** 에서 `dry_run` 체크 후 실행.
   로그에 `[성공] … 공고 15건 수집` 이 보이면 해결된 것입니다.
4. **의뢰** — 직접 하기 어려우면 알림 화면을 캡처해 보내주세요. 사이트별 재분석 후 `config.json` 만 교체해 드립니다. (맞춤 제작의 경우 **단순 CSS·마크업 변경에 한해 30일간 무상 수정** 포함 — 전면 개편·도메인 이전·로그인/캡차 도입·IP/WAF 차단·API 유료화는 제외)

**알림이 안 올 때 체크리스트**

- Actions 탭 → `watch-notices` 가 **Enabled** 인가요? (Fork 직후엔 비활성)
- **Settings → Secrets and variables → Actions** 에 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` 가 정확한가요?
- 봇과의 대화에서 `/start` 를 눌렀나요? (안 누르면 봇이 메시지를 못 보냄)
- 정말 새 공고가 없었는지: 로그의 `신규 알림 0건` 확인. 같은 공고는 다시 알리지 않습니다.

---

## 💰 공고 알림 세팅 옵션 예시 (참고용)

> 이 저장소의 데모 코드는 **무료(MIT)** 입니다. 아래는 "내 사이트·키워드로 공고 알림을 대신 세팅해 드리기" 같은 **공고 알림 세팅 옵션 예시**입니다. (단순 크롤링 납품이 아니라 **공고 알림 세팅** 중심입니다.)

| 옵션 | 구성 | 가격(예시) |
|---|---|---|
| **기본** | 공개 소스 1곳 연동 · 키워드 필터 · 텔레그램 알림 · 장애 감지 · 5분 세팅 안내 | 9.9만 원 |
| **표준** | 공개 소스 2~3곳 · `[긴급/마감임박]` D-day · 키워드 정교화 · **30일간 단순 CSS·마크업 변경 무상 수정** | 24.9만 원 |
| **프리미엄** | 소스 5곳+ · 다중 수신자/채널 · 일일 요약(다이제스트) · 우선 대응 | 49만 원 |

**선택 옵션 — 월 운영(월 1.9만 원)**: 모니터링 · 키워드 조정 · 단순 CSS·마크업 변경 대응 · 월 1회 점검 리포트.

- 30일 무상 수정 기간이 지난 뒤의 구조 변경 대응은 월 운영에 포함하거나 **건별 고정가**(작업 범위 확인 후 견적 안내)로 진행합니다.
- 무상 수정 제외: 전면 개편 · 도메인 이전 · 로그인/캡차 도입 · IP/WAF 차단 · API 유료화.

*(가격·구성은 예시이며 상담으로 조정됩니다.)*

---

## 📂 파일 구조

```
notice-alert-bot-demo/
├─ check_notices.py            # 봇 본체 (표준 라이브러리만 사용, 의존성 0개)
├─ config.json                 # 내 설정 (소스 2곳 · 키워드 · 장애 감지)
├─ config.example.json         # 설정 예시 (RSS 소스 추가 예제 포함)
├─ seen.json                   # 중복 제거 기억 + 소스별 실패 카운트 (Actions가 자동 커밋)
├─ tests/test_check_notices.py # 회귀 테스트 (unittest, 표준 라이브러리만)
├─ .github/workflows/watch.yml # 3시간 스케줄 + 수동 실행 + seen.json 자동 커밋
├─ LICENSE                     # MIT
└─ README.md
```

### 로컬에서 실행해 보기

```bash
# 1) DRY_RUN — 텔레그램 없이 파싱 결과와 보낼 메시지만 출력
python3 check_notices.py --dry-run

# 2) 장애 감지 문구 자가 테스트 (연속 2회 실패 → [점검 필요] 출력, seen.json 무변경)
python3 check_notices.py --test-health-alert

# 2-1) 회귀 테스트 (DRY_RUN seen.json 무변경 · 발송 성공 후에만 alerted · 기관명 중복 제거)
python3 -m unittest discover -s tests -v

# 3) 실제 발송 (환경변수로만 토큰 전달 — 파일에 적지 마세요)
TELEGRAM_BOT_TOKEN="123456:AA..." TELEGRAM_CHAT_ID="123456789" python3 check_notices.py

# 4) 처음부터 다시 시작하고 싶으면 seen.json 을 비우기
printf '{\n  "version": 1,\n  "updated_at": null,\n  "seen": {},\n  "sources": {}\n}\n' > seen.json
```

### `check_notices.py` 핵심 구조

| 함수 | 역할 |
|---|---|
| `http_get()` | 타임아웃 15초 · User-Agent 지정 · 실패 시 1회 재시도 |
| `parse_rss()` / `parse_html_list()` | RSS·HTML 목록 파서 (아주 작은 자체 DOM + 선택자) |
| `apply_filters()` | `include_keywords`(OR) · `exclude_keywords` 필터 |
| `is_urgent()` / `days_until()` | 마감 D-day ≤ 3일 또는 긴급 키워드 → `[긴급/마감임박]` |
| `format_notice()` | `[기관명] 제목` / `키워드:` / `📅 등록·마감` / `🔗 바로가기` 문구 |
| `run_once()` | 수집 → 실패 카운트 → 필터 → 중복 제거 → 발송 → `seen.json` 갱신(발송 성공분만 · DRY_RUN 은 저장 안 함) |
| `strip_leading_org()` | 제목 앞에 이미 붙은 `[기관명]` 반복 접두 제거 → 기관명은 한 번만 표시 |
| `format_health_alert()` / `format_recovery()` | 연속 실패 ≥ 2 → `[점검 필요]`, 복구 시 `[복구 완료]` (상태 확정은 발송 성공 후에만) |
| `send_message()` | Telegram Bot API (`sendMessage`). 토큰 없으면 DRY_RUN 출력 |

---

## ❓ FAQ

**Q. 정말 0원인가요?**
A. Public 저장소의 GitHub Actions 는 무료입니다. 이 워크플로는 3시간마다 1회, 실행 시간 약 10~20초라 한도에 아주 여유가 있습니다. (Private 저장소는 월 무료 분수가 있으니 Public 을 권장합니다.)

**Q. 스케줄이 정각에 안 돌아요.**
A. GitHub Actions 의 `schedule` 은 무료 러너 사정에 따라 몇 분~수십 분 늦게 실행될 수 있습니다. 정확한 시각이 필요하면 **Run workflow** 로 수동 실행하세요.

**Q. Fork 해서 썼는데 한동안 안 돌면 멈추나요?**
A. GitHub 은 저장소에 60일간 활동(커밋 등)이 없으면 스케줄 워크플로를 자동 비활성화합니다. 이 봇은 새 공고가 생기면 `seen.json` 을 자동 커밋하므로 보통 유지되지만, Actions 탭에서 `Enable workflow` 로 다시 켤 수 있습니다.

**Q. 여러 명에게 보내려면?**
A. 텔레그램 그룹·채널에 봇을 넣고 그 그룹의 `chat_id`(음수)를 `TELEGRAM_CHAT_ID` 에 넣으면 됩니다.

**Q. 알림이 너무 많아요.**
A. `include_keywords` 를 좁히거나 `exclude_keywords` 를 늘리세요. `max_notifications_per_run` 으로 한 실행당 개수도 제한됩니다.

**Q. 마감 임박 표시가 어떤 공고에는 없어요.**
A. 그 소스가 마감일을 제공하지 않으면 표시할 수 없습니다. K-Startup(HTML 목록)은 마감일이 있어 D-day 가 표시되고, 중소벤처기업부 목록은 등록일만 있어 마감 표시가 없습니다.

**Q. 개인정보가 들어가나요?**
A. 이 저장소에는 어떤 개인정보·토큰도 없습니다. 토큰은 GitHub Secrets 에만 저장되고 로그에도 남지 않습니다. 다만 Public 저장소에서는 `config.json` 의 키워드·소스 URL 과 `seen.json` 의 수집 기록이 공개됩니다(위 3단계 Public 저장소 주의 참고).

---

## 면책

- 이 봇은 각 기관이 **공개한 페이지를 읽어 알림을 전달하는 보조 도구**입니다. **공고 누락·지연·오표기 등으로 인한 응모 기회 상실·손해에 대해 책임지지 않으니**, 공고의 정확한 내용·마감·자격은 반드시 **원문 링크의 공고문**을 확인하세요.
- 사이트 점검·개편·차단 정책 변경으로 수집이 일시 중단될 수 있으며, 이 경우 `[점검 필요]` 알림으로 알려줍니다.
- 로그인·캡차·유료 API·비공개 정보·티켓팅 자동화에는 사용할 수 없습니다.
- **대상 사이트의 이용약관·robots.txt 준수 책임은 의뢰인(사용자)에게 있습니다.** 소스 추가 전 이용약관과 robots.txt 를 확인하고, 금지·제한 조항이 있는 사이트는 사용하지 마세요.
- **토큰·시크릿은 의뢰인 본인 계정에서 직접 입력하는 것이 원칙입니다.** 제작·운영 대행 시에도 토큰·비밀번호를 대신 보관하지 않으며, GitHub Secrets 와 텔레그램 BotFather 설정은 본인 계정에서 직접 입력해 주세요.
