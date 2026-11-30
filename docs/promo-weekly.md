# 요일별 홍보 자동 실행

하나의 Windows 작업 스케줄러가 매일 같은 명령을 실행한다. 프로그램은 오늘 요일에 맞는
`Mon.yaml` ... `Sun.yaml`을 자동 선택한다.

## 준비

`config\promo-weekly.example`의 `Mon_Sample.yaml` ... `Sun_Sample.yaml`은 참고용이다.
프로그램은 이 샘플을 직접 실행하지 않는다. 필요한 샘플을 복사하면서 `_Sample`을 뺀
실제 요일 파일명으로 바꾼다.

```powershell
New-Item -ItemType Directory -Force data\promo\weekly
New-Item -ItemType Directory -Force data\promo\weekly\images
Copy-Item config\promo-weekly.example\Mon_Sample.yaml data\promo\weekly\Mon.yaml
Copy-Item config\promo-weekly.example\Tue_Sample.yaml data\promo\weekly\Tue.yaml
```

홍보할 요일은 같은 방식으로 준비한다. 실제 실행 파일명은 반드시 `Mon.yaml` ...
`Sun.yaml` 중 하나여야 한다.

요일 파일 대응은 다음과 같다.

| 요일 | 실제 파일 | 참고 샘플 |
|---|---|---|
| 월요일 | `Mon.yaml` | `Mon_Sample.yaml` |
| 화요일 | `Tue.yaml` | `Tue_Sample.yaml` |
| 수요일 | `Wed.yaml` | `Wed_Sample.yaml` |
| 목요일 | `Thu.yaml` | `Thu_Sample.yaml` |
| 금요일 | `Fri.yaml` | `Fri_Sample.yaml` |
| 토요일 | `Sat.yaml` | `Sat_Sample.yaml` |
| 일요일 | `Sun.yaml` | `Sun_Sample.yaml` |

<!-- [변경사유]: 휴무 요일을 오류 없이 표현하도록 동작 변경 — 파일 없음/최상위 enabled -->
쉬는 요일은 두 가지 방법으로 표현한다. 둘 다 오류가 아니라 정상 종료이며 아무것도 전송하지 않는다.

- 그 요일 파일을 두지 않는다 → 결과 `no_campaign` (로그에 경고 한 줄)
- 파일 최상위에 `enabled: false`를 적는다 → 결과 `disabled` (명시적 휴무, 권장)

파일 이름을 잘못 지은 경우(예: `mon.yaml`, `Mon.yml`)도 "파일 없음"으로 읽혀 조용히 건너뛴다.
요일별 파일 유무와 설정을 한 번에 확인하려면 `promo-weekly --check`를 쓴다(아래 "확인").
활성 방이 모두 `enabled: false`이면 설정 오류로 끝나며 전송하지 않는다.

## YAML 전체 항목

| 위치 | 항목 | 필수 | 설명 |
|---|---|---:|---|
| 최상위 | `id` | 아니오 | 캠페인 식별자. 생략하면 파일명 사용 |
| 최상위 | `enabled` | 아니오 | `false`면 그 요일 전체 휴무. 생략하면 `true`. `true`/`false`만 허용(문자열·오타는 오류) |
| 최상위 | `send_time` | 아니오 | 매주 반복할 현지 시각. 예: `"10:00"`. 생략하면 실행 즉시 발송 대상(마감 시각 없음). **수집 시간대를 피해 정한다(아래 "발송 시간 정하는 법")** |
| 최상위 | `image` | 아니오 | 모든 활성 방에 보낼 공통 이미지 |
| 최상위 | `body` | 아니오 | 모든 활성 방에 보낼 공통 문구 |
| 최상위 | `rooms` | 예 | 방 설정 목록. 비어 있으면 오류 |
| 방 | `id` | 예 | `config\rooms.yaml`에 등록된 방 id. 중복 불가 |
| 방 | `enabled` | 아니오 | `true`면 전송, `false`면 건너뜀. 생략하면 `true` |
| 방 | `url` | 아니오 | 공통 홍보 뒤 해당 방에 보낼 기본 URL |
| 방 | `image2` | 아니오 | 해당 방에만 추가로 보낼 이미지 |
| 방 | `body2` | 아니오 | 해당 방에만 추가로 보낼 문구 |
| 방 | `url2` | 아니오 | 해당 방에만 추가로 보낼 URL |

`enabled`는 YAML 불리언 `true` 또는 `false`만 허용한다. `yes`, 문자열 `"false"`,
`faluse` 같은 값은 오발송 방지를 위해 오류 처리한다. 최상위가 아니라 각 `rooms` 항목에
적어야 한다.

요일 YAML의 방별 `enabled`가 홍보 여부를 결정한다. `config\rooms.yaml`의 `enabled`는
수집 대상 설정이므로 홍보 여부와는 별개다. 다만 홍보 방 `id`는 `config\rooms.yaml`에
반드시 존재해야 하며, 프로그램은 그 파일의 `search` 문자열로 카카오톡 방을 찾는다.

주간 캠페인에서는 고정 날짜인 `send_at`을 사용할 수 없다. `send_at`이 있으면 오류로
중단하므로 반드시 반복 시각인 `send_time`으로 바꾼다.

요일별 YAML에서 다음 항목을 수정한다.

- `send_time`: 그 요일의 발송 시각. `"10:00"` 형식
- `image`: 요일별 이미지. 이미지 없이 보낼 때는 이 줄을 삭제
- `body`: 요일별 공통 문구
- `rooms`: 그 요일에 홍보가 허용된 방만 입력

기존 날짜별 캠페인과 마찬가지로 각 방에 추가 홍보 세트를 넣을 수 있다.

```yaml
rooms:
  - id: gangnam_latin
    enabled: true
    url: "https://danceinfo.net?utm_content=gangnam_latin"
    image2: images/Mon-gangnam-latin.png
    body2: |
      이 방에만 보낼 추가 안내 문구입니다.
    url2: "https://danceinfo.net/places/2"

  - id: info_latin_korea
    enabled: true
    url: "https://danceinfo.net?utm_content=info_latin_korea"
    # image2를 생략하면 추가 문구와 추가 URL만 전송한다.
    body2: |
      행사·강습 사전등록 안내입니다.
    url2: "https://open.kakao.com/"

  - id: musica_bachata
    enabled: false
    url: "https://danceinfo.net?utm_content=musica_bachata"
```

방 하나의 전송 순서는 값이 있는 항목만 골라 다음과 같다.

1. `image`: 요일 공통 이미지
2. `body`: 요일 공통 문구
3. `url`: 해당 방 기본 URL
4. `image2`: 해당 방만의 추가 이미지
5. `body2`: 해당 방만의 추가 문구
6. `url2`: 해당 방만의 추가 URL

`enabled: true`인 방만 그 요일에 전송한다. `enabled: false`인 방은 건너뛴다. 특정
요일에 홍보가 허용된 방만 그 요일 YAML에 넣거나, 미리 적어 두고 방별 `enabled`로
켜고 끌 수 있다. 활성 방이 하나도 없으면 설정 실수로 보고 오류 처리한다.

이미지는 사용자가 준비한다(자동 생성은 아직 없다). 예를 들어 월요일 이미지를
`data\promo\weekly\images\Mon.jpg`에 저장한다. 다음 주에 이미지만 바꿀 때 같은 이름으로
덮어쓰면 YAML이나 스케줄러는 수정하지 않아도 된다.

<!-- [변경사유]: 샘플이 가리키는 이미지가 저장소에 없어 처음 점검이 missing_image 로 막히는 점을 안내 -->
샘플 YAML이 가리키는 `images\Mon.jpg` 같은 파일은 저장소에 들어 있지 않다. 처음에는 이미지를
먼저 저장한 뒤 `--check`와 `--dry-run`을 실행한다. 이미지가 없으면 어느 방에도 보내지 않고
`missing_image`로 끝나며, 관리자 방에 하루 한 번 알림이 간다. **발송 시각 전에 이미지를 저장해
두면 되고, 시각 이후에 저장해도 다음 실행(10분 안)에 자동 발송된다(마감 시각 전까지).**

## 문구 작성 주의

<!-- [변경사유]: 문구는 모두 고정값으로 운영하기로 함 — 날짜·숫자는 사람이 직접 갱신 -->
문구(`body`, `body2`)와 URL은 입력한 그대로 발송한다. 오늘 날짜나 인원 수 같은 값을 자동으로
채우지 않는다. "3,700명", "이번 주", 행사 날짜처럼 시간이 지나면 달라지는 내용은 발송 전에
직접 고친다. 주 1회 아래를 확인하는 것을 권장한다.

- 인원·건수 같은 숫자가 지금 사실과 맞는가
- 문구에 적힌 날짜·요일이 발송 요일과 맞는가
- 이미지가 이번 주 것으로 교체되었는가
- 방별 `enabled`가 이번 주 홍보 허용 방과 맞는가

기존 `data\promo` 폴더에 있는 이미지를 그대로 사용할 경우, `weekly\Mon.yaml`에서는
상위 폴더 상대 경로인 `../파일이름.png`로 지정할 수도 있다. 관리를 단순하게 하려면 공통
이미지와 방별 `image2`를 모두 `weekly\images` 안에 두는 방식을 권장한다.

이미지는 JPG 또는 PNG를 사용할 수 있다. 전송 전에 모든 `image`와 `image2`의 존재 여부를
먼저 확인하며, 하나라도 없으면 어느 방에도 전송을 시작하지 않는다. 큰 이미지는 카카오톡
클립보드 전송 시 자동으로 축소하지만 원본 파일은 변경하지 않는다.

`body`와 `body2`는 `|` 아래에 여러 줄로 작성한다. URL은 설명 문구를 붙이지 않고
`https://` 주소만 적어야 카카오톡 링크 미리보기가 안정적으로 생성된다. 공통 항목은
생략할 수 있지만, 활성 방마다 최종적으로 보낼 항목이 하나 이상 있어야 한다.

## 확인

<!-- [변경사유]: 방 목록이 요일 파일 7개에 복사돼 있어, 한 번에 훑어보는 --check 추가 -->
먼저 요일 파일 7개를 한 번에 점검한다. 카카오톡은 열지 않고 아무것도 보내지 않는다.

```powershell
.\.venv\Scripts\kakao-pc-collect.exe promo-weekly --campaign-dir data\promo\weekly --check
```

출력 예:

```text
Mon  Mon.yaml  OK  발송 10:00  방 2: gangnam_latin,info_latin_korea / 끔: musica_bachata
Tue  Tue.yaml  오류  발송 10:00  방 1: gangnam_latin
      ! 이미지 없음: ...\images\Tue.jpg
Wed  Wed.yaml  -- enabled: false (휴무)
Thu  Thu.yaml  -- 파일 없음 (이 요일은 홍보 안 함)
```

요일마다 켜진 방이 의도와 같은지, YAML 문법 오류·없는 방 id·없는 이미지가 없는지 본다.
**방을 추가하거나 URL·방 설정을 바꿀 때는 요일 파일 7개에 같은 수정을 해야 하므로, 수정 뒤
반드시 `--check`로 요일별 방 목록을 확인한다.**

오늘 계획만 자세히 보려면:

```powershell
.\.venv\Scripts\kakao-pc-collect.exe promo-weekly --campaign-dir data\promo\weekly --dry-run
```

`dry-run` 결과에서 오늘 선택된 파일, 방, 문구, 이미지 경로를 확인한다.

명령에서 지원하는 옵션은 다음과 같다.

| 옵션 | 설명 |
|---|---|
| `--campaign-dir PATH` | 필수. 요일별 실제 YAML이 있는 폴더 |
| `--check` | Mon~Sun 요일 파일 전체를 검사(카톡·전송 없음). 오류가 있으면 종료 코드 1 |
| `--dry-run` | 카카오톡을 열지 않고 오늘 선택된 방과 전송 순서만 출력 |
| `--room ID` | 오늘 YAML의 특정 방만 실행. 여러 방이면 옵션을 반복 |
| `--force` | 오늘 기록을 무시하고 해당 방을 처음부터 다시 전송. 수동 재발송에만 사용 |

특정 방만 점검하는 예:

```powershell
.\.venv\Scripts\kakao-pc-collect.exe promo-weekly `
  --campaign-dir data\promo\weekly `
  --room gangnam_latin `
  --dry-run
```

여러 방을 지정하려면 `--room gangnam_latin --room hongdae_bonita`처럼 반복한다.
`--room`에 오늘 YAML에 없는 id를 지정하면 오류로 끝난다.

## 작업 스케줄러 하나 만들기

| 항목 | 값 |
|---|---|
| 트리거 | 매일, 첫 요일의 발송 시각 전부터 10분마다 반복 |
| 프로그램 | `D:\site_kdance\kakao-pc-collect\.venv\Scripts\kakao-pc-collect.exe` |
| 인수 | `promo-weekly --campaign-dir D:\site_kdance\kakao-pc-collect\data\promo\weekly` |
| 시작 위치 | `D:\site_kdance\kakao-pc-collect` |

요일마다 발송 시간이 다르면 작업은 그중 가장 이른 시각부터 시작하고 10분마다 하루 동안
반복한다. `send_time` 전에는 `not_due`, 성공 뒤에는 `already_sent`가 되어 중복 발송하지 않는다.

성공 기록은 `data\promo\weekly\.sent\YYYYMMDD_Day.sent.json`에 날짜별로 저장된다. 같은 날에는
성공한 방을 건너뛰고, 다음 주 같은 요일에는 날짜가 달라 자동으로 다시 발송한다.

작업 스케줄러 인수에는 `--force`를 넣지 않는다. 반복 실행 때 중복 발송될 수 있다.

<!-- [변경사유]: 홍보가 10분을 넘겨도 자기 자신과 겹치지 않게 스케줄러 설정을 안내 -->
작업 스케줄러 **설정 탭의 "작업이 이미 실행 중이면" 항목은 "새 인스턴스를 시작하지 않음"** 으로 둔다.
홍보가 10분 넘게 걸려도 같은 작업이 겹쳐 실행되지 않게 하기 위해서다. (프로그램 안의 공유 잠금은
수집·알림과의 충돌을 막고, 이 설정은 홍보끼리의 겹침을 막는다. 둘 다 필요하다.)

## 발송 시간 정하는 법 (수집 스케줄러와 겹치지 않게)

<!-- [변경사유]: 홍보와 수집이 같은 카카오톡 창·클립보드를 쓰므로 발송 시각 기준을 문서화 -->

홍보와 수집은 같은 카카오톡 PC 창과 클립보드를 쓴다. 둘이 동시에 돌면 글이 엉뚱한 방이나
입력칸에 들어갈 수 있으므로, `send_time`은 수집이 돌지 않는 시간대로 잡는다.

수집 작업(`KakaoCollectAll`)은 매일 아래 시각에 시작한다. 2026-11-30 기준 실행 로그에서
확인한 값이며, 실제 작업 스케줄러 트리거가 다르면 그 값을 기준으로 한다.

| 수집 시작 | 카카오톡 사용 구간(최대, 시작 + 40분) |
|---|---|
| 01:00 | 01:00 ~ 01:40 |
| 07:00 | 07:00 ~ 07:40 |
| 09:00 | 09:00 ~ 09:40 |
| 13:00 | 13:00 ~ 13:40 |
| 17:00 | 17:00 ~ 17:40 |
| 19:00 | 19:00 ~ 19:40 |
| 22:00 | 22:00 ~ 22:40 |

수집 한 번은 10~27분 걸렸다(여유를 두어 40분으로 잡음). 이 구간에는 홍보를 보내지 않는다.

- 권장 발송 시각: **10:00 ~ 12:30** 또는 **14:00 ~ 16:30**. 방이 많으면 발송에 10분 안팎 걸린다.
- 발송이 실패하면 10분마다 다시 시도하므로, 재시도가 수집 시간대에 걸리지 않게 너무 늦은 시각은 피한다.
- **수집 스케줄러의 시각을 바꾸면 이 표와 `config\promo-weekly.example\*_Sample.yaml`의 `send_time` 주석, 그리고 실제 요일 파일의 `send_time`을 함께 고친다.**
- 안전장치: 수집·관리자 알림·홍보는 `data\kakao-ui.lock` 공유 잠금으로 카톡 화면을 한 번에 하나만 쓴다.
  홍보가 돌 때 수집이 시작되면 수집이 홍보가 끝나길 기다리고(최대 45분), 수집이 도는 중에 홍보가
  시작되면 홍보는 `busy`로 끝나고 10분 뒤 다시 시도한다. 그래도 시간대를 나누는 것이 기본이며,
  잠금은 겹쳤을 때의 보험이다.
- 발송 시각에서 **2시간이 지나도 못 보낸 방은 그날 새로 보내지 않는다**(`expired`). 수집 시간대에
  늦은 홍보가 나가는 것을 막기 위해서다. 그래서 `send_time`을 하루 중 너무 늦게 두지 않는다.

## 중복 방지와 실패 재시도

<!-- [변경사유]: 방 단위 기록이 중복 발송을 만들 수 있어 말풍선(단계) 단위 기록으로 변경 -->
- 기록 파일은 `data\promo\weekly\.sent\YYYYMMDD_Day.sent.json`이다.
- 방 안의 말풍선(`image`, `body`, `url`, ...)을 **하나 보낼 때마다** 기록한다.
- 같은 날짜에 다시 실행하면 이미 나간 말풍선은 건너뛰고, **실패한 말풍선부터 이어서** 보낸다.
- 다음 주 같은 요일은 날짜가 달라 새 기록을 사용하므로 다시 발송한다.
- YAML 문구나 이미지를 같은 날 수정해도 이미 나간 말풍선은 자동 재발송하지 않는다.
- 한 방은 하루에 **최대 3번**까지만 시도한다. 3번 모두 실패하면 `재시도 횟수 초과`로 멈춘다.
- 보내기 전에 카톡 입력칸을 비우고(Ctrl+A, Delete) 붙여넣는다. 입력칸에 남은 글이 함께 나가는
  것을 막기 위해서다.

기록 예:

```json
{
  "rooms": {
    "gangnam_latin": {
      "ok": false,
      "state": "retry",
      "attempts": 1,
      "steps": {"image": "done", "body": "done", "url": "failed"},
      "error": "enter_failed"
    }
  },
  "meta": {"notified": false}
}
```

단계 값의 의미:

| 값 | 의미 | 다음 실행 |
|---|---|---|
| `done` | 나감 | 건너뜀 |
| `failed` | Enter 전에 실패해서 **안 나감이 확실** | 이 단계부터 다시 보냄 |
| `in_progress` | 보내는 중 프로그램이 끊김 | **확인 필요** — 자동 재시도 안 함 |
| `unknown` | Enter 이후 오류라 나갔는지 모름 | **확인 필요** — 자동 재시도 안 함 |

중복 발송보다 누락이 낫다는 원칙이라, `in_progress`/`unknown` 단계가 있는 방은 자동으로 다시
보내지 않고 관리자 방에 알린다. 확인 후 처리:

1. 카톡 방에서 그 말풍선이 실제로 올라갔는지 본다.
2. 올라가 있으면 기록 파일에서 해당 단계를 `"done"`으로, 없으면 `"failed"`로 고치고 저장한다.
   (`ok`가 `false`이고 `attempts`가 3 미만이면 다음 실행(10분 안)에 이어서 보낸다.)
3. 방 전체를 처음부터 다시 보내려면 `--force`를 쓴다(수동 재발송 전용).

## 결과 알림과 기록 확인

<!-- [변경사유]: 홍보 결과를 아무도 모르던 문제 — 관리자 방 요약 + last_run.json -->
`.env`의 `KAKAO_ADMIN_NOTIFY_SEARCH`가 설정돼 있으면(수집 알림과 같은 설정) 결과를 같은 관리자 방에
보낸다. 10분마다 도는 구조라 **알림은 하루에 한 번씩만** 간다.

| 알림 | 시점 |
|---|---|
| 발송 결과 요약 | 오늘 대상 방이 모두 최종 상태(완료·확인 필요·횟수 초과)가 되었을 때 한 번. 재시도 중에는 조용함 |
| 발송 기한 초과 | 발송 시각 + 2시간이 지나도 못 보낸 방이 있을 때 한 번 |
| 이미지 없음 | 이미지 파일이 없어 시작하지 못했을 때 한 번 |
| 설정 오류 | YAML 문법 오류 등으로 시작하지 못했을 때 한 번 |

`not_due`, `already_sent`, `busy`, `no_campaign`, `disabled`는 알리지 않는다. 알림 전송이 실패하면
3번까지만 다시 시도한다. 알림 설정이 비어 있으면 알림은 건너뛰고 아래 파일로만 확인한다.

- `data\promo\weekly\.sent\last_run.json`: 마지막으로 실제 시도한 결과(방별 상태 포함)
- `data\promo\weekly\.sent\YYYYMMDD_Day.sent.json`: 그날 방별·단계별 기록

## 실행 결과 상태

| `status` | 의미 |
|---|---|
| `not_due` | 오늘 파일은 찾았지만 아직 `send_time` 전 |
| `dry_run` | 실제 전송 없이 계획 확인 완료 |
| `sent` | 이번 대상 방 모두 성공 |
| `partial` | 일부 방 실패. 시도 횟수가 남았으면 다음 실행에서 실패한 말풍선부터 재시도 |
| `already_sent` | 오늘 대상 방이 모두 성공 기록에 있음 |
| `blocked` | 남은 방이 모두 "확인 필요" 또는 "재시도 횟수 초과"라 더 보내지 않음 |
| `busy` | 수집 등 다른 작업이 카톡을 쓰는 중. 건드리지 않고 다음 실행에 다시 시도 |
| `expired` | 발송 시각 + 2시간이 지나 그날은 새로 보내지 않음 |
| `no_campaign` | 오늘 요일 파일이 없음(휴무로 취급, 오류 아님) |
| `disabled` | 오늘 요일 파일에 최상위 `enabled: false` |
| `missing_image` | `image` 또는 `image2` 파일이 없어 전송 시작 전 중단 |

다음 설정 오류도 전송 전에 중단한다(관리자 알림은 하루 한 번).

- YAML 문법 오류(들여쓰기 등) — 파일명과 줄 위치를 담아 알린다
- 최상위 `enabled`가 `true`/`false`가 아님
- `send_at` 사용 또는 잘못된 `send_time`
- `rooms`가 비었거나 방 id가 중복됨
- `enabled`가 `true`/`false`가 아니거나 활성 방이 없음
- `config\rooms.yaml`에 없는 방 id
- 활성 방에 `image`, `body`, `url`, `image2`, `body2`, `url2`가 하나도 없음
- 지정한 이미지 파일이 없음

## 카카오톡 실행 조건

- 카카오톡 PC가 로그인되어 있어야 한다.
- 작업 스케줄러는 **사용자가 로그온할 때만 실행**해야 카카오톡 창을 제어할 수 있다.
- PC가 잠금·절전·화면 보호기 상태이거나 원격 데스크톱이 끊기면 카톡 창을 제어할 수 없다.
  발송 시간대에는 이런 상태가 되지 않게 전원·잠금 설정을 확인한다.
- 수집 작업과 홍보 작업이 동시에 카카오톡을 조작하지 않도록 시간을 겹치지 않는다
  (겹쳐도 공유 잠금이 막지만, 시간대 분리가 기본이다).
- 자동 실행 전에 각 요일을 `--dry-run`으로 확인하고, 처음에는 `--room`으로 한 방만 시험한다.
