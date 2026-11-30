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

요일별 YAML에서 다음 항목을 수정한다.

- `send_time`: 그 요일의 발송 시각. `"10:00"` 형식
- `image`: 요일별 이미지. 이미지 없이 보낼 때는 이 줄을 삭제
- `body`: 요일별 공통 문구
- `rooms`: 그 요일에 홍보가 허용된 방만 입력

기존 날짜별 캠페인과 마찬가지로 각 방에 추가 홍보 세트를 넣을 수 있다.

```yaml
rooms:
  - id: gangnam_latin
    url: "https://danceinfo.net?utm_content=gangnam_latin"
    image2: images/Mon-gangnam-latin.png
    body2: |
      이 방에만 보낼 추가 안내 문구입니다.
    url2: "https://danceinfo.net/places/2"

  - id: info_latin_korea
    url: "https://danceinfo.net?utm_content=info_latin_korea"
    # image2를 생략하면 추가 문구와 추가 URL만 전송한다.
    body2: |
      행사·강습 사전등록 안내입니다.
    url2: "https://open.kakao.com/"
```

방 하나의 전송 순서는 값이 있는 항목만 골라 다음과 같다.

1. `image`: 요일 공통 이미지
2. `body`: 요일 공통 문구
3. `url`: 해당 방 기본 URL
4. `image2`: 해당 방만의 추가 이미지
5. `body2`: 해당 방만의 추가 문구
6. `url2`: 해당 방만의 추가 URL

`enabled: false`인 방은 그 요일에 건너뛴다. 특정 요일에 홍보가 허용된 방만
그 요일 YAML에 넣거나, 미리 적어 두고 `enabled`로 켜고 끌 수 있다.

이미지는 사용자가 준비한다. 예를 들어 월요일 이미지를
`data\promo\weekly\images\Mon.jpg`에 저장한다. 다음 주에 이미지만 바꿀 때 같은 이름으로
덮어쓰면 YAML이나 스케줄러는 수정하지 않아도 된다.

기존 `data\promo` 폴더에 있는 이미지를 그대로 사용할 경우, `weekly\Mon.yaml`에서는
상위 폴더 상대 경로인 `../파일이름.png`로 지정할 수도 있다. 관리를 단순하게 하려면 공통
이미지와 방별 `image2`를 모두 `weekly\images` 안에 두는 방식을 권장한다.

주간 캠페인에서는 고정 날짜인 `send_at`을 사용하지 않고 반복 시각인 `send_time`을 사용한다.

## 확인

```powershell
.\.venv\Scripts\kakao-pc-collect.exe promo-weekly --campaign-dir data\promo\weekly --dry-run
```

`dry-run` 결과에서 오늘 선택된 파일, 방, 문구, 이미지 경로를 확인한다.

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
