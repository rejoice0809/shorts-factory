# 🎬 shorts-factory

> **✅ 지금 상태(2026-12-06):** `.github/workflows/render-shorts.yml` 이 정상 등록되어 클라우드 자동 렌더링이 동작합니다.
> 첫 실행([Actions #47665300345](https://github.com/rejoice0809/shorts-factory/actions/runs/47665300345))이 1분 28초 만에 성공해 `sample-hometown-tax.mp4`(1080×1920 · 39.7초 · 1.8 MB)와 `-meta.txt` 아티팩트가 생성되었습니다.
> `scripts/` 에 JSON 을 커밋하면 자동으로 렌더링되고, 결과는 해당 실행의 **Artifacts** 에서 내려받습니다.

대본 JSON 하나만 올리면 **9:16 세로 쇼츠(1080×1920 MP4)** 를 GitHub Actions 클라우드에서 무료로 자동 렌더링하는 파이프라인입니다.
휴대폰·PC 어디서든 GitHub 앱이나 웹에서 JSON 파일을 고치면 영상이 만들어집니다. 설치할 것도, 켜 둘 PC도 필요 없습니다.

- 음성: **edge-tts** (한국어 남성 `ko-KR-InJoonNeural` 기본)
- 화면: **Pillow** 로 다크네이비·에메랄드 그라데이션 카드 + 상단 진행 바 + 배지 + 큰 제목 + 보조 문구 + 하단 자막
- 배경(V2, 선택): **Pixabay(1순위)·Pexels(2순위) 무료 실사 영상** 또는 천천히 움직이는 **실사 이미지(켄번즈)** — 0원
- 영상: **ffmpeg** 로 장면별 클립을 이어 붙여 H.264 / AAC / 30fps / `+faststart`

---

## 1. 대본 JSON 만들기

`scripts/` 폴더에 새 파일을 하나 추가합니다. 이름은 영어 소문자·하이픈으로 (예: `scripts/yeonmal-jeongchan.json`).

```json
{
  "slug": "yeonmal-jeongchan",
  "title": "영상 제목 (업로드용)",
  "description": "영상 설명 (업로드용)",
  "pinned_comment": "고정댓글에 넣을 문구와 링크",
  "hashtags": ["#연말정산", "#절세"],
  "voice": "ko-KR-InJoonNeural",
  "footer": "화면 맨 아래 작은 문구 (선택)",
  "scenes": [
    {
      "badge": "짧은 배지 문구",
      "headline": "큰 제목\n줄바꿈은 \\n 으로",
      "subtext": "제목 아래 보조 문구",
      "narration": "이 장면에서 읽어 줄 대본. 이 문장이 그대로 자막으로도 깔립니다."
    }
  ]
}
```

| 항목 | 설명 |
| --- | --- |
| `slug` | 파일 이름이 됩니다. `dist/{slug}.mp4` |
| `title` / `description` / `pinned_comment` / `hashtags` | 업로드할 때 쓰는 메타데이터. `dist/{slug}-meta.txt` 로 저장 |
| `voice` | edge-tts 음성. 기본 `ko-KR-InJoonNeural`, 여성은 `ko-KR-SunHiNeural` |
| `rate` / `pitch` | (선택) `"+10%"`, `"-5Hz"` 처럼 속도·음높이 조절 |
| `footer` | (선택) 화면 맨 아래 34px 문구 |
| `scenes[]` | 장면 목록. 각 장면 길이는 `narration` 음성 길이 + 0.35초로 자동 결정 (V2 대본은 아래 1-1 참고) |
| `scenes[].badge` | 상단 작은 알약 배지 (예: `2026 개정`) |
| `scenes[].headline` | 큰 굵은 제목 |
| `scenes[].subtext` | 제목 아래 보조 문구 |
| `scenes[].narration` | 음성 대본 = 하단 자막 |

> 팁
> - 숫자는 TTS가 읽는 대로 풀어 쓰세요. `14.4만` → `14만 4천`, `44%` → `44퍼센트`.
> - 제목은 3줄, 보조 문구는 2줄, 자막은 4줄을 넘으면 글씨가 자동으로 작아집니다. 너무 길면 미리 줄여 주세요.
> - 장면 4~6개면 30~50초 정도의 쇼츠가 됩니다.

---

## 1-1. 실사 배경·전환·BGM (V2, 전부 선택)

장면에 `bg_type` / `bg_query` / `bg_image` / `bg_video_url` / `bg_image_query` / `bg_pixabay_id` 중 **하나라도** 넣으면 그 대본은 V2로 렌더됩니다.
하나도 없으면 지금까지와 **완전히 같은** 단색 카드 영상이 나옵니다(기존 대본은 고칠 필요 없음).

```json
{
  "slug": "2026-mama-dooly-v2",
  "title": "빅뱅 무대에 둘리가 나오자…전 세계 검색량 5,000% 폭발",
  "voice": "ko-KR-InJoonNeural",
  "transition": "fade",
  "bgm": "assets/bgm/upbeat-news.mp3",
  "scenes": [
    {
      "badge": "2026 MAMA · 오사카",
      "headline": "검색량\n5,000% 폭발",
      "narration": "2026 마마 어워즈가 끝나자, 전 세계 구글 검색량이 5,000퍼센트 넘게 폭발했습니다.",
      "bg_query": "stadium crowd night lights"
    },
    {
      "badge": "투표 신기록",
      "headline": "235개 지역\n1억 6천만 표",
      "narration": "이틀간 9만 명이 오사카 교세라돔을 채웠고, 235개 지역에서 1억 6천만 표가 쏟아졌습니다.",
      "bg_image": "assets/images/stadium.jpg",
      "bg_zoom": "in"
    },
    {
      "badge": "무대 인트로",
      "headline": "그 무대에\n둘리가 있었다",
      "narration": "그런데 가장 뜻밖의 검색어는, 1983년 만화 속 캐릭터 아기공룡 둘리였습니다.",
      "bg_type": "solid"
    }
  ]
}
```

**장면 키**

| 키 | 설명 |
| --- | --- |
| `bg_type` | `stock_video`(실사 영상) · `ken_burns`(이미지 모션) · `solid`(기존 카드). 생략하면 `bg_query`/`bg_video_url` → stock, `bg_image`/`bg_image_query` → ken_burns, 없으면 solid |
| `bg_query` | 실사 영상 검색어(Pixabay·Pexels 공용). **영문**으로 구체적으로 (`tax form calculator desk`) |
| `bg_image` | 저장소 안 이미지 경로(`assets/images/x.jpg`) 또는 `https://` 주소. ken_burns 배경이자 실사 실패 시 폴백 |
| `bg_image_query` | `bg_image` 가 없을 때 켄번즈 이미지를 **Pixabay 이미지 검색**으로 찾는 영문 검색어. 없으면 `bg_query` 를 재사용 |
| `bg_video_url` | Pixabay/Pexels 클립 파일 주소 고정(같은 영상을 다시 뽑고 싶을 때). 있으면 검색 생략 |
| `bg_pixabay_id` | Pixabay 검색 결과 중 이 id 를 우선 사용 |
| `bg_pexels_id` | Pexels 검색 결과 중 이 id 를 우선 사용 |
| `bg_provider` | 이 장면만 `pixabay` / `pexels` 로 고정(최상위 값보다 우선) |
| `bg_start` / `bg_speed` | 클립 시작 지점(초) / 배속 0.5~2.0 |
| `bg_zoom` | ken_burns 움직임: `in`(기본) · `out` · `pan_left` · `pan_right` |
| `bg_fit` | 9:16 이 아닌 소스 채우기: `crop`(기본) · `blur`(흐린 배경 위에 원본 전체) |
| `bg_overlay` | 이 장면만 글자 뒤 어둡게 깔리는 정도(0~0.8) |

**대본(최상위) 키** — V2 대본에서만 적용

| 키 | 기본값 | 설명 |
| --- | --- | --- |
| `transition` | `"fade"` | 장면 전환. `"none"` 이면 컷 전환 |
| `transition_sec` | `0.3` | 전환 길이(초) |
| `trim_silence` | `true` | 음성 앞뒤 무음을 잘라 장면 사이 공백 제거 |
| `pad_sec` | `0.25` | 무음 컷 후 장면 끝 여백(초) |
| `bgm` | 없음 | 저장소 안 BGM 파일 경로. 영상 전체에 한 번 깔림 |
| `bgm_volume_db` | `-22` | 음성 대비 BGM 볼륨 |
| `bg_overlay` | `0.45` | 실사 배경 위 어둡게 깔리는 정도(0~0.8) |
| `bg_fallback` | `"ken_burns"` | 실사 배경 실패 시 `ken_burns`(`bg_image` 또는 Pixabay 이미지 검색) 또는 `solid` |
| `bg_provider` | 없음(자동) | `pixabay` / `pexels` 로 고정. 없으면 `PIXABAY_API_KEY` → `PEXELS_API_KEY` 순. 고정한 키가 없으면 다른 쪽으로 가지 않고 폴백 |

> - 실사 배경은 **장식**입니다. API 키가 없거나, 검색 결과가 없거나, 다운로드가 실패해도 렌더는 멈추지 않고
>   `bg_image`(또는 Pixabay 이미지 검색)가 있으면 켄번즈, 없으면 단색 카드로 자동 대체됩니다.
> - **출처 표기**: 실사 배경을 쓰면 `dist/{slug}-meta.txt` 끝에 `[배경 출처]`가 자동으로 붙습니다.
>   업로드할 때 설명란 끝에 **`영상: Pixabay`**(또는 **`영상: Pexels`**) 한 줄을 넣어 주세요(meta.txt 에 안내가 나옵니다).
> - 저장소에 넣는 BGM·이미지는 **CC0/퍼블릭도메인 또는 직접 만든 것**만 쓰고, `assets/bgm/README.md` 에 출처를 적어 주세요.

### API 키 (무료, 실사 배경을 켜는 스위치)

| Secret 이름 | 순위 | 쓰임 |
| --- | --- | --- |
| `PIXABAY_API_KEY` | 1순위(권장) | 실사 영상 + 켄번즈 이미지 검색. https://pixabay.com/api/docs/ 에 로그인하면 키가 보입니다 |
| `PEXELS_API_KEY` | 2순위 | 이미 키가 있는 경우만(신규 발급 중단). 영상만 |

등록 방법은 같습니다(아래는 Pexels 예시 — 이름만 `PIXABAY_API_KEY` 로 바꾸면 됩니다). 워크플로 `env:` 에도
`PIXABAY_API_KEY: ${{ secrets.PIXABAY_API_KEY }}` 한 줄이 있어야 합니다(`UPGRADE_SPEC.md` 부록 B.3).

1. https://www.pexels.com/api/ 에서 무료 계정으로 로그인 → **Your API Key** 확인
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `PEXELS_API_KEY` / Secret: 발급받은 키
3. 워크플로의 렌더 단계 `env:` 에 `PEXELS_API_KEY: ${{ secrets.PEXELS_API_KEY }}` 한 줄 추가
   (워크플로 파일은 GitHub 웹에서 직접 수정 — `UPGRADE_SPEC.md` 부록 B)

---

## 2. 올리면 자동으로 렌더링

1. GitHub 앱이나 github.com 에서 `scripts/새파일.json` 을 **main 브랜치에 커밋**합니다.
2. `.github/workflows/render-shorts.yml` 이 `scripts/*.json` 변경을 감지해 자동 실행됩니다.
3. Actions 탭 → **Render shorts** → 최근 실행 → 아래쪽 **Artifacts** 에서 `shorts-{번호}.zip` 을 받습니다.
4. 압축을 풀면 `sample-hometown-tax.mp4` 와 `-meta.txt` 가 들어 있습니다.

### 직접 실행하기 (수동)

Actions 탭 → **Render shorts** → **Run workflow** → `script_path` 에 대본 경로(예: `scripts/sample-hometown-tax.json`)를 넣고 실행하세요.

### 결과물

| 파일 | 내용 |
| --- | --- |
| `dist/{slug}.mp4` | 1080×1920 · 30fps · H.264(yuv420p) · AAC 48kHz · faststart |
| `dist/{slug}-meta.txt` | 제목 · 설명 · 고정댓글 · 해시태그 · 길이 |

Artifact 는 30일 뒤 자동 삭제됩니다. 남겨야 할 영상은 내려받아 두세요.

---

## 3. 피클에게 맡기기

앱에서 이렇게 말하면 됩니다.

> "shorts-factory에 새 대본 올려서 영상 만들어 줘. 주제는 ○○이고 4장면이야."

피클이 `scripts/` 에 JSON을 만들어 커밋하고, Actions 실행이 끝날 때까지 지켜본 뒤 mp4 를 내려받아 드립니다.

---

## 4. 내 컴퓨터에서 직접 돌리기 (선택)

```bash
sudo apt-get install -y ffmpeg fonts-noto-cjk   # macOS: brew install ffmpeg / 폰트는 알아서
pip install -r requirements.txt
python3 render.py scripts/sample-hometown-tax.json
```

결과는 `dist/sample-hometown-tax.mp4` 에 생깁니다.

- 폰트를 직접 지정하려면: `SHORTS_FONT=/경로/NotoSansKR-Bold.ttf python3 render.py ...` 또는 `--font`
- `build/{slug}/` 에 장면별 프레임(png)·음성(mp3)·클립(mp4)이 남아 확인용으로 쓸 수 있습니다.
- 실사 배경: `PIXABAY_API_KEY=키 python3 render.py ...`(또는 `PEXELS_API_KEY`). 네트워크 없이 폴백만 보려면 `--no-stock` 또는 `SHORTS_NO_STOCK=1`
- 테스트 명령은 `tests/README.md` 에 있습니다.

---

## 5. 문제가 생기면

| 증상 | 원인 / 해결 |
| --- | --- |
| Actions 실패, `edge-tts` 오류 | MS 음성 서버 일시 오류. Actions 에서 **Re-run jobs** |
| 한글이 네모(□)로 나옴 | `fonts-noto-cjk` 설치 단계가 빠졌는지 확인 |
| 자막이 화면 밖으로 잘림 | `narration` 이 너무 김. 문장을 나누거나 장면을 추가 |
| 워크플로가 안 돌아감 | 커밋 경로가 `scripts/*.json` 인지, `main` 브랜치인지 확인 |
| 실사 배경 대신 단색/켄번즈가 나옴 | 로그의 `[bg]` 줄 확인. `API 키 없음`·`PIXABAY_API_KEY 없음`이면 Secret 등록·워크플로 env 추가, `Pixabay 429`면 잠시 후 다시, `결과 0`이면 `bg_query` 를 바꿔 보세요 |
| `scripts/새파일.json` 을 올렸는데 샘플이 렌더됨 | push 트리거에는 입력값이 없어 항상 샘플을 렌더합니다. **Run workflow** 로 경로를 지정하거나 `UPGRADE_SPEC.md` 부록 B 적용 |

---

## 구조

```
render.py                          # 렌더링 본체 (V1 카드 + V2 실사 배경)
scripts/*.json                     # 대본
assets/bgm/README.md               # BGM 넣을 때 출처·라이선스 기록
tests/fixtures/                    # V1 회귀·V2 폴백 테스트 대본과 테스트 이미지
UPGRADE_SPEC.md                    # V2 설계서
.github/workflows/render-shorts.yml
requirements.txt
dist/                              # 결과물 (git 제외)
build/                             # 중간 산출물 (git 제외)
```
