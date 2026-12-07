# shorts-factory V2 업그레이드 스펙

**무료 실사 영상·이미지 모션 배경으로 45초 쇼츠를 0원에 자동 생성**

| 항목 | 값 |
| --- | --- |
| 문서 버전 | v1.2 (2026-12-07, Pixabay 프로바이더 추가 — 변경점은 부록 F) |
| 대상 저장소 | `rejoice0809/shorts-factory` (public) |
| 기준 커밋 | `fa6a09e` — `docs: CLAUDE.md 현재 상태를 V2 구현 기준으로 갱신` |
| 기준 파일 | `render.py`(1,234줄, V2 구현 완료), `requirements.txt`, `README.md`, `CLAUDE.md`, `tests/fixtures/*`, `.github/workflows/render-shorts.yml` |
| 작성 목적 | 클로드 코드가 이 문서만 읽고 바로 구현할 수 있는 실행 설계서 |
| 선행 문서 | `CLAUDE.md` (저장소 규칙), `README.md` (사용자용 사용법) |

---

## 0. 한눈에 보기

### 0.1 목표

지금 쇼츠는 **단색(다크네이비→에메랄드 그라데이션) 카드** 위에 글자만 올라간다.
V2는 그 배경을 **무료 실사 영상 클립** 또는 **천천히 움직이는 실사 이미지**로 바꾼다.
렌더링은 여전히 GitHub Actions 러너에서 돌고, **유료 API·피클 크레딧·영상 생성 AI를 쓰지 않는다(0원)**.
산출물 규격(1080×1920 · 30fps · H.264/AAC · `+faststart`)과 대본 JSON 구조는 그대로 둔다.

### 0.2 반드시 지켜야 할 4가지 (P0)

| # | 기능 | 판정 기준 |
| --- | --- | --- |
| 1 | **장면별 배경 소스** — `bg_type` / `bg_query` / `bg_image` | **Pixabay(1순위)·Pexels(2순위)** 실사 클립이 장면 배경으로 깔리고, 한글 자막이 읽힌다. 키가 없거나 결과가 없으면 **렌더가 실패하지 않고** 폴백한다 |
| 2 | **무음 컷 + 자연스러운 전환** | `edge-tts` 음성 앞뒤 무음이 잘려 장면 사이 죽은 공백이 사라지고, `xfade` 0.3초 전환이 옵션으로 동작한다 |
| 3 | **100% 하위 호환** | 기존 `scripts/*.json` 3개가 **파일 수정 없이** 지금과 같은 결과로 렌더된다 |
| 4 | **선택적 BGM 믹싱** | `bgm` 지정 시 음성 대비 낮은 볼륨(기본 −22dB)으로 전 구간에 한 번만 믹싱된다 |

### 0.3 비목표 (이번에 하지 않는다)

- 영상 생성 AI(제미나이·Sora 등) 사용 — 크레딧·비용 발생, 0원 원칙 위반
- 유료 스톡(Pixabay·Pexels 외), 유료 TTS, 유료 BGM 구독
- 자동 유튜브 업로드 — 인증·정책 문제로 계속 범위 밖
- `.github/workflows/render-shorts.yml` **수정** — 필요한 변경은 부록 B에 "사용자가 직접 적용할 diff"로만 적는다
- `scripts/*.json` 대본 내용 수정 — 대본은 사람이 쓴 콘텐츠다

### 0.4 성공 기준 (Acceptance)

```
① python3 render.py scripts/sample-hometown-tax.json
   → 기존 렌더와 길이·프레임 수 동일(±0.1s), SSIM ≥ 0.999  (V1 회귀 0)
② SHORTS_NO_STOCK=1 python3 render.py tests/fixtures/v2-mixed.json
   → 네트워크 없이 완주, 실사 장면은 ken_burns/솔리드로 폴백
③ PEXELS_API_KEY=... python3 render.py tests/fixtures/v2-stock.json
   → 실사 클립 배경, 1080×1920·30fps·총 길이 = sum(장면초), 자막 가독 확보
④ python3 render.py tests/fixtures/v2-none.json (구 V1 스키마 사본)
   → ①과 동일 결과
⑤ PIXABAY_API_KEY=... python3 render.py tests/fixtures/v2-pixabay.json
   → Pixabay 클립 배경, 1080×1920, meta.txt 에 'Pixabay' 출처
```

---

## 1. 현재 구현 분석 (as-is)

### 1.1 파이프라인

```
scripts/{slug}.json
   │  validate()                        # slug, scenes[] 필수 / narration 비면 종료
   ▼
for scene in scenes:
   synth()        edge-tts → build/{slug}/audio/scene_NN.mp3
   duration()     ffprobe  → sec = mp3길이 + PAD_SEC(0.35)
   draw_frame()   Pillow   → build/{slug}/frames/scene_NN.png   (배경+진행바+배지+제목+자막+푸터, RGB)
   build_clip()   ffmpeg   → build/{slug}/clips/scene_NN.mp4    (정지 PNG 1장 + 음성)
   ▼
concat()          ffmpeg concat demuxer(-c copy) → dist/{slug}.mp4 (+ 길이 불일치 시 재인코딩)
write_meta()      dist/{slug}-meta.txt
```

### 1.2 입력 스키마 (현재)

최상위: `slug`(필수) · `title` · `description` · `pinned_comment` · `hashtags[]` · `voice`(기본 `ko-KR-InJoonNeural`) · `rate` · `pitch` · `footer` · `scenes[]`(필수)
장면: `badge` · `headline` · `subtext` · `narration`(필수) — **네 키뿐이다.** 3개 대본 모두 이 구조.

### 1.3 코드에서 반드시 기억할 제약

| 제약 | 근거 (현재 코드) |
| --- | --- |
| 배경 이미지 `bg`는 **한 번만** 만들어 장면 전체가 공유 (`make_background()`) | `main()` 안 `bg = make_background()` |
| 장면 길이는 음성 길이 + `PAD_SEC`로만 결정 | `sec = round(duration(mp3) + PAD_SEC, 3)` |
| 클립은 `-loop 1` 정지 PNG + 음성 → 항상 **영상 길이 = 음성 트랙 길이** | `build_clip()`의 `apad,atrim=0:{sec}` |
| 이어붙이기는 `-c copy` concat → **모든 클립의 코덱·해상도·fps·픽셀포맷이 동일해야** 함 | `concat()` |
| 음성이 비면 즉시 종료, 폰트 없으면 즉시 종료 | `validate()`, `find_font()` |
| 렌더 결과 JSON 1줄을 stdout에 출력(자동화가 파싱) | `main()` 마지막 `json.dump(...)` |
| `rate`/`pitch`는 빈 문자열을 넘기면 edge-tts가 거부 → 값이 있을 때만 kwargs | `_tts()` |
| `build/`, `dist/`는 `.gitignore` 대상 | `.gitignore` |

### 1.4 확인된 저장소 사실

- `requirements.txt` = `edge-tts>=7.0.0`, `pillow>=10.0.0`, `requests>=2.31.0` (v1.1 구현에서 `requests` 추가 완료)
- **v1.1 구현 완료 상태**(커밋 `76274e3`~`fa6a09e`): `render.py` 1,234줄, `resolve_bg()`·`download()`·`make_bg_clip()`·`compose_scene()`·`join_scenes()`·`mix_bgm()`·`draw_overlay()` 모두 들어 있다. 실사 배경 프로바이더는 **Pexels 하나뿐**(`fetch_pexels()`, `PEXELS_SEARCH`)
- 워크플로는 `scripts/*.json` push 트리거 + `workflow_dispatch(script_path)`
- **워크플로 `env:` 에 API 키가 하나도 없다** (2026-12-07 로그 `47741599119` 확인). 따라서 Secret 을 등록해도 이 한 줄을 넣기 전에는 `render.py` 가 키를 보지 못한다(부록 B)
- push 트리거에는 `inputs`가 없어 `ENV SCRIPT_PATH=${{ inputs.script_path || 'scripts/sample-hometown-tax.json' }}` → **항상 샘플이 렌더된다** (부록 B에서만 다룸)
- Pickle GitHub App에는 `workflows` 권한이 없어 워크플로 파일은 **사용자가 직접** 올려야 한다 (V2에서도 동일)
- Pickle GitHub App은 **Actions 시크릿 API 에도 403** 이다(`Resource not accessible by integration`). `gh secret set` 이 실패하면 실패로 끝내지 말고, 부록 B 의 링크로 사용자에게 넘긴다

---

## 2. V2 목표 동작

한 장면이 이렇게 렌더된다.

```
[배경 레이어]  실사 영상(루프·배속) 또는 켄번즈 이미지  ── 1080×1920, 30fps, 무음
      +
[스크림]       rgba(0,0,0,0.45) 전면 + 하단 자막 뒤 0.75 그라데이션   ← 가독성
      +
[텍스트]       진행바·배지·제목·구분선·보조문구·자막상자·푸터  (지금과 동일한 배치)
      +
[음성]         무음 컷된 narration (+ 장면 길이만큼 무음 패딩)
      ▼
[전환]         0.3초 xfade / none
      ▼
[오디오 후처리]  장면별 음성을 acrossfade로 이어 붙임 → BGM −22dB 믹싱(옵션)
      ▼
dist/{slug}.mp4  (1080×1920 · 30fps · H.264 yuv420p · AAC 48k · faststart)
```

목표 길이 **40~55초**(장면 5~6개). 길이는 대본이 정하고 코드는 강제하지 않는다.

---

## 3. 스키마 설계

### 3.1 최상위(스크립트) 신규 키 — 전부 선택

| 키 | 타입 | 기본값 | 의미 |
| --- | --- | --- | --- |
| `transition` | `"fade"` \| `"none"` | `"fade"` (V2 대본) / `"none"` (V1 대본) | 장면 전환. V1 기본이 `none`인 이유는 §6.1 |
| `transition_sec` | float | `0.3` | xfade 길이(초). 0.15~0.6 권장 |
| `trim_silence` | bool | `true` (V2 대본) / `false` (V1 대본) | 음성 앞뒤 무음 컷 |
| `pad_sec` | float | `0.25` (V2) / `0.35` (V1 = `PAD_SEC`) | 컷 이후 장면 끝 여백 |
| `bgm` | str | 없음 | 저장소 내 BGM 파일 경로(`assets/bgm/xxx.mp3`) |
| `bgm_volume_db` | float | `-22` | 음성 대비 BGM 볼륨 |
| `bg_overlay` | float | `0.45` | 전면 스크림 알파(0~0.8) |
| `bg_fallback` | `"ken_burns"` \| `"solid"` | `"ken_burns"` | 실사 배경 실패 시 폴백(이미지가 있을 때만 ken_burns) |
| `bg_provider` | `"pixabay"` \| `"pexels"` | 없음(자동) | 실사 배경 프로바이더 고정. 없으면 환경변수 키 유무로 자동 선택(§4.10.2) |

> **"V2 대본"의 정의**: `scenes[]` 중 **한 장면이라도** `bg_type` / `bg_query` / `bg_image` / `bg_video_url` / `bg_image_query` / `bg_pixabay_id` 중 하나를 가진 대본.
> 아무 장면도 안 가지고 `bg_provider`만 있으면 **완전한 V1**로 취급하고 §6.1의 레거시 경로만 탄다(코드 경로 자체가 다르다).
> 구현 시 `BG_SCENE_KEYS` 상수에 `bg_image_query`, `bg_pixabay_id` 를 추가한다.

### 3.2 장면(scene) 신규 키 — 전부 선택

| 키 | 타입 | 의미 |
| --- | --- | --- |
| `bg_type` | `"stock_video"` \| `"ken_burns"` \| `"solid"` | 배경 방식. **생략 시 규칙**: `bg_video_url`/`bg_query` 있으면 `stock_video`, `bg_image`/`bg_image_query` 있으면 `ken_burns`, 둘 다 없으면 `solid` |
| `bg_query` | str | Pexels 검색어. **영문** 권장(`tax form calculator`, `city night traffic`) |
| `bg_image` | str | 저장소 상대 경로 또는 `https://` URL. ken_burns·stock 폴백 공용 |
| `bg_video_url` | str | Pexels 클립 파일 URL 직접 고정(재현용). 있으면 API 검색 생략 |
| `bg_pexels_id` | int | 검색 결과 중 이 id 우선(best-effort, 없으면 무시) |
| `bg_pixabay_id` | int | Pixabay 검색 결과 중 이 id 우선(best-effort, 없으면 무시) |
| `bg_image_query` | str | 켄번즈 이미지를 **검색**으로 찾을 때의 Pixabay 검색어(영문). `bg_image` 가 없을 때만 쓰인다(§4.10.5) |
| `bg_start` | float | 클립 in-point(초). 기본 0 |
| `bg_speed` | float | 재생 배속 0.5~2.0. 기본 1.0 |
| `bg_zoom` | `"in"` \| `"out"` \| `"pan_left"` \| `"pan_right"` | ken_burns 모션. 기본 `"in"` |
| `bg_fit` | `"crop"` \| `"blur"` | 9:16이 아닌 소스를 어떻게 채울지. 기본 `"crop"` |
| `bg_overlay` | float | 장면별 스크림 알파 오버라이드 |

### 3.3 예시 대본 (V2)

```json
{
  "slug": "2026-mama-dooly-v2",
  "title": "빅뱅 무대에 둘리가 나오자…전 세계 검색량 5,000% 폭발 | 2026 MAMA",
  "voice": "ko-KR-InJoonNeural",
  "rate": "+5%",
  "footer": "2026 MAMA AWARDS · 구글 트렌드로 본 글로벌 검색",
  "transition": "fade",
  "transition_sec": 0.3,
  "bgm": "assets/bgm/upbeat-news.mp3",
  "scenes": [
    {
      "badge": "2026 MAMA · 오사카",
      "headline": "검색량\n5,000% 폭발",
      "subtext": "빅뱅 무대가 끝난 직후",
      "narration": "2026 마마 어워즈가 끝나자, 전 세계 구글 검색량이 5,000퍼센트 넘게 폭발했습니다.",
      "bg_type": "stock_video",
      "bg_query": "stadium crowd night lights"
    },
    {
      "badge": "투표 신기록",
      "headline": "235개 지역\n1억 6천만 표",
      "narration": "이틀간 9만 명이 오사카 교세라돔을 채웠고, 235개 지역에서 1억 6천만 표가 쏟아졌습니다.",
      "bg_type": "ken_burns",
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

### 3.4 기본값 해석표 (구현 시 이 표를 그대로 코드로 옮긴다)

| 조건 | 결과 |
| --- | --- |
| 대본에 bg 관련 키가 하나도 없음 | **V1 레거시 경로 전체** (`trim_silence=false`, `transition=none`, `pad_sec=0.35`) |
| `bg_type` 없음 + `bg_query` 있음 | `stock_video` |
| `bg_type` 없음 + `bg_image`만 있음 | `ken_burns` |
| `bg_type` 없음 + `bg_image_query`만 있음 | `ken_burns`(이미지 검색, §4.10.5) — v1.2 구현 시 추가 |
| `bg_type` 없음 + 둘 다 없음 | `solid` |
| `bg_type: stock_video` + `PIXABAY_API_KEY` 있음 | **Pixabay 검색(1순위)**. 실패 시 아래 폴백 |
| `bg_type: stock_video` + Pixabay 키 없음 + `PEXELS_API_KEY` 있음 | Pexels 검색(2순위). 실패 시 아래 폴백 |
| `bg_type: stock_video` + 두 키 모두 없음 | `bg_image` 있으면 `ken_burns` → 없으면 `solid` |
| `bg_provider` 명시(`pixabay`/`pexels`) | 그 프로바이더만 시도. 그 키가 없으면 폴백(다른 프로바이더로 대신 가지 않는다 — 재현성) |
| `bg_type: ken_burns` + `bg_image` 없음 + `bg_image_query` 또는 `bg_query` 있음 | Pixabay Images 검색(§4.10.5) → 실패 시 `solid` |
| `bg_type: stock_video` + 검색 결과 0건 | 위와 동일 폴백 |
| `bg_type: stock_video` + 다운로드 실패/429 | 위와 동일 폴백 (경고 1줄) |
| `bg_type: ken_burns` + `bg_image` 없음 + 검색어도 없음 | `solid` |
| `bg_type: ken_burns` + 이미지 로드 실패 | `solid` |
| `bg_type: solid` | 지금과 **완전히 같은** 카드 (레거시 `draw_frame`) |

---

## 4. 렌더 파이프라인 설계

### 4.1 처리 순서

```
main()
 ├─ load & validate
 ├─ is_v2 = any(bg 키가 있는 장면 존재)
 ├─ for scene:
 │    ├─ synth() → trim_silence_if() → duration() → sec
 │    ├─ resolve_bg(scene) → plan(solid|ken_burns|stock_video)     # 네트워크는 여기서만
 │    ├─ solid      → draw_frame(bg, ...) → PNG(RGB)               # 레거시 그대로
 │    ├─ ken_burns  → image → zoompan 클립 → overlay PNG 합성
 │    └─ stock      → 클립 다운로드/캐시 → 1080×1920 루프 → overlay PNG 합성
 │    └─ compose_scene(bg_clip, overlay, audio, sec+T) → 클립 길이 sec(+T)
 ├─ join(scene_clips, transition)   # concat copy 또는 xfade/acrossfade
 └─ finalize(bgm)                  # BGM 믹싱 + faststart → dist/
```

**중요**: 전환을 쓸 때는 장면 클립을 `sec + T`초로 만들고, 최종 출력에서 `-t sum(sec)`로 잘라낸다(§4.7).
T는 `transition_sec`(전환 없으면 0).

### 4.2 배경 소스 추상화

```python
@dataclass
class BgPlan:
    kind: str                 # "solid" | "ken_burns" | "stock_video"
    image: Path | None = None # ken_burns / 폴백 이미지
    video: Path | None = None # stock_video (다운로드 완료된 로컬 파일)
    zoom: str = "in"
    speed: float = 1.0
    start: float = 0.0
    fit: str = "crop"
    credit: str = ""          # meta.txt에 남길 출처 문구

def resolve_bg(scene: dict, work: Path, idx: int) -> BgPlan: ...
```

`resolve_bg()`는 **예외를 던지지 않는다.** 모든 실패는 로그 1줄 + 폴백 plan 반환.
렌더 전체를 죽이는 것은 지금과 같이 "대본·폰트·TTS" 문제뿐이다.

### 4.3 `stock_video` — Pexels Videos API (2순위)

> **주의(v1.2)**: `PIXABAY_API_KEY` 가 있으면 Pixabay가 1순위로 먼저 쓰이고, 이 절은 **2순위 경로**다.
> 프로바이더 선택은 §4.10.2, Pixabay 계약은 §4.10.1 을 본다. 이 절의 규칙(다운로드·캐시·in-point·폴백)은
> Pixabay 에도 **그대로 적용**되며, 렌디션·후보 선택 방식만 달라진다(§4.10.3).

#### 4.3.1 API 계약 (2026-12 확인)

```
GET https://api.pexels.com/v1/videos/search
Headers: Authorization: {PEXELS_API_KEY}
Query:
  query       = bg_query                      (필수, 영문 권장)
  orientation = portrait                      (1차 시도)
  size        = medium                        (FullHD 이상; 다운로드량 절감)
  per_page    = 15
  page        = 1
```

- **주의**: 예전 경로 `https://api.pexels.com/videos/...`는 폐기 예정, `/v1/videos/search`를 쓴다.
- 응답: `{ page, per_page, total_results, videos: [Video] }`
- `Video` = `id, width, height, url, image, duration(초), user{name,url}, video_files[], video_pictures[]`
- `video_files[]` = `{id, quality("hd"|"sd"|"hls"), file_type("video/mp4"|…), width, height, fps, link}`
  → **`quality == "hls"`이거나 `width`/`height`가 `null`인 항목은 반드시 제외**(문서 예시에 실제로 존재)
- 이 저장소는 퍼블릭이다. Pexels 키는 `PEXELS_API_KEY` 환경변수로만 읽고 로그에 남기지 않는다.
- 쿼터: **시간당 200회 / 월 20,000회**. 응답 헤더 `X-Ratelimit-Remaining`을 로그에 남긴다.
  대본 1편 = 요청 5~6회이므로 하루 20편을 돌려도 여유롭다.

#### 4.3.2 선택 알고리즘 (결정적)

```python
def pick_video_file(video: dict, min_height: int = 1280) -> dict | None:
    if video.get("duration", 0) < 3:                      # 3초 미만 컷은 루프가 티가 난다
        return None
    files = [f for f in video["video_files"]
             if f.get("file_type") == "video/mp4"
             and f.get("quality") in ("hd", "sd")
             and f.get("width") and f.get("height")
             and f["height"] >= min_height]                # 세로 검색 1280(세로 720p) · 가로 재검색 1080
    if not files:
        return None
    # 9:16(0.5625)에 가까운 순 → 해상도 낮은 순(다운로드량) → id 순  (결정적 정렬)
    files.sort(key=lambda f: (abs(f["width"] / f["height"] - 9 / 16),
                              f["height"], f["id"]))
    return files[0]
```

검색 결과 처리:
1. `bg_video_url`이 있으면 검색 생략 → 그 URL 사용(재현성 최우선).
2. `bg_pexels_id`가 있으면 결과 중 `id` 일치 항목 우선, 없으면 무시하고 계속.
3. 후보를 앞에서부터 훑어 `pick_video_file()`이 성공하는 첫 영상 채택.
   같은 쿼리로 여러 장면이 겹치면 **이미 쓴 id는 건너뛴다**(같은 클립 반복 방지).
4. `total_results == 0` 또는 후보 없음 → **orientation 없이 1회 재검색**(`bg_fit=crop` 유지, 로그에 "가로 소스 크롭" 기록).
   가로 소스는 높이 1280을 넘는 파일이 드물어(대부분 1920×1080) 재검색에서는 `min_height=1080`을 쓴다.
5. 그래도 없으면 폴백(§3.4).

#### 4.3.3 다운로드·캐시

```python
CACHE = BUILD / "_stock"      # build/ 는 .gitignore 대상 → 저장소 오염 없음

def download(url: str, dest: Path, max_mb: int = 40) -> bool:
    # ① 캐시 히트: CACHE/{sha1(url)[:16]}.mp4 가 있고 크기>0 이면 그대로 복사
    # ② requests.get(url, stream=True, timeout=(10, 60))
    #    Content-Length > max_mb*1MB → 중단하고 False (폴백)
    #    1MB 청크로 쓰면서 누적 40MB 초과 시 중단
    # ③ 실패 시 부분 파일 삭제 후 False
```

- `urllib` 대신 `requests`를 쓴다(이미 로컬에 있고, 타임아웃·스트리밍이 단순). `requirements.txt`에 `requests>=2.31.0` 추가.
- 다운로드 로그: `[bg] s1 stock 4.2MB / 12.3s / pexels:2499611 (Joey Farina)`.
- 클립 1편 3~15MB 수준. 5장면 기준 최대 75MB → Actions 러너 시간에 큰 영향 없음.

#### 4.3.4 클립 → 장면 배경 (ffmpeg)

```bash
# 입력: 로컬 mp4 (무음 처리 불필요 — 배경 영상의 원음은 버린다)
ffmpeg -y -loglevel error \
  -stream_loop -1 -i {seed} \
  -filter_complex "
    [0:v]scale=1080:1920:force_original_aspect_ratio=increase,
         crop=1080:1920,setsar=1,
         setpts=PTS/{bg_speed},fps=30
    [bg]" \
  -map "[bg]" -an -t {sec_plus_T} \
  -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p {clip_bg}
```

- `{seed}`는 **in-point를 미리 잘라 둔 로컬 파일**이다(아래 in-point 규칙). `-stream_loop -1`은 입력 앞에 둔다.
- `-an`으로 원음을 반드시 제거한다(음성은 edge-tts만).
- `bg_speed != 1.0`이면 `setpts`로 배속. 배속하면 길이가 `1/speed`배가 되므로 `-stream_loop`가 계속 채운다.
  **`setpts` 다음에 `fps=30`** 을 둔다(반대 순서면 배속 후 타임스탬프가 30fps 격자를 벗어나 가변 프레임레이트가 된다).
- `bg_fit: "blur"`면 위 `[0:v]`를 다음으로 교체(가로 소스가 세로 화면을 못 채울 때):

```
[0:v]split=2[a][b];
[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=28[bgf];
[b]scale=1080:-2[fg];
[bgf][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[bg]
```

- `tpad`로 시작을 채우지 않는다. `tpad=start_mode=clone`은 0.1초 정지 프레임을 만들고 그만큼 내용을 뒤로 밀어
  전환과 겹칠 때 미세한 멈칩이 보인다. 첫 프레임이 없는 파일은 어차피 디코드 오류로 끝나므로 폴백이 처리한다.
  (필터 문자열은 여러 줄로 써도 된다 — 개행은 공백으로 해석된다. 로컬 확인: 4.000초 정상)

**in-point(`bg_start`) 규칙 — 측정으로 확인한 함정**: `-ss {bg_start} -stream_loop -1 -i clip`을 함께 쓰면
**첫 회차만** `bg_start`에서 시작하고 **이후 루프는 파일 0초부터** 돈다.
측정 예: 빨강(0~1s)·초록(1~2s)·파랑(2~3s) 3초 클립에서 `-ss 1`로 4초 루프를 걸면,
일관된 루프라면 3.2초 지점이 **파랑**이어야 하는데 실제로는 **초록**이 나온다(2회차가 파일 0초부터 시작).
따라서 `bg_start > 0`이면 **먼저 구간을 잘라 seed 파일을 만든 뒤** 그것을 루프한다.

```bash
# seed 생성: bg_start부터 최소 4초(짧으면 파일 끝까지)
ffmpeg -y -loglevel error -ss {bg_start} -i {video} -t 4 -an \
  -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p {seed}
# 검증: seed 2초를 4초로 루프 → 0.2s/2.2s 프레임 동일, 1.2s/3.2s 프레임 동일
```

`bg_start == 0`이면 `{seed}`는 `{video}` 자신이다(불필요한 재인코딩 생략).

### 4.4 `ken_burns` — 이미지 모션

**검증된 식** (로컬 ffmpeg n9.0.2에서 6초·180프레임·1080×1920 정확히 생성 확인):

```bash
ffmpeg -y -loglevel error -i {image} \
  -filter_complex "
    [0:v]scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,setsar=1,
         zoompan=z='1+0.15*on/{frames-1}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':
                 d={frames}:s=1080x1920:fps=30
    [v]" \
  -map "[v]" -t {sec_plus_T} -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p {clip_bg}
```

- `frames = round(sec_plus_T * 30)`.
- **선확대 필수**: `2160×3840`으로 키운 뒤 `zoompan` → 정수 반올림으로 인한 미세 떨림(jitter)이 줄어든다.
- **함정(중요)**: `-loop 1 -i image`와 `d>1`을 함께 쓰면 입력 프레임마다 `d`프레임이 생겨 출력이 무한정 늘어난다
  (로컬 확인: 200프레임 상한에서 6.67초로 폭주). **정지 이미지는 `-loop` 없이 1프레임 입력 + `d={frames}`**가 정답.
- 모션 방향:

| `bg_zoom` | z | x | y |
| --- | --- | --- | --- |
| `in` (기본) | `1+0.15*on/(N-1)` | 중앙 | 중앙 |
| `out` | `1.15-0.15*on/(N-1)` | 중앙 | 중앙 |
| `pan_left` | `1.12` 고정 | `(iw-iw/zoom)*(1-on/(N-1))` | 중앙 |
| `pan_right` | `1.12` 고정 | `(iw-iw/zoom)*(on/(N-1))` | 중앙 |

- `bg_image`가 `http(s)://`면 `build/{slug}/bg/img_NN.{ext}`로 1회 다운로드(§4.3.3의 `download()` 재사용, `max_mb=12`). 실패 시 폴백.
- 9:16이 아닌 이미지는 zoompan 전에 `place_cover(img, 1440, 2560, bg_fit)`로 채운다(`bg_fit: blur`면 흐린 배경 위에 원본 전체).
- 로컬 `bg_image`·`bgm`은 **저장소 상대 경로만** 허용한다(절대경로·`..` 거부).

### 4.5 텍스트 레이어 분리 (가독성의 핵심)

배경이 실사가 되면 지금의 `draw_frame(bg=그라데이션)` 방식은 쓸 수 없다.
**스크림 + 텍스트를 투명 PNG 한 장으로** 만들어 배경 위에 `overlay`로 얹는다. PNG 1장이므로 필터도 1개, 속도도 그대로다.

```python
def draw_overlay(scene, idx, total, footer, overlay_alpha=0.45) -> Image:  # 프리멀티플라이드 RGBA
    # ① 스크림 알파: scrim_layer(alpha) — 전면 alpha + 상단 0~420px 0.15→0 + 하단 1350~1920px 0→0.30
    # ② draw_text_layers()를 검정 불투명 캔버스와 흰 불투명 캔버스에 한 번씩 그린다
    #    검정 결과 = 글자색×글자알파, (흰 결과 − 검정 결과) = 255×(1−글자알파)
    # ③ 최종 알파 = 1 − (1−글자알파)(1−스크림알파), 색 = 검정 결과(프리멀티플라이드)
    return img
```

- **왜 프리멀티플라이드인가(구현 중 확인)**: Pillow `ImageDraw(img, "RGBA")`로 투명 캔버스에 반투명 색(제목 그림자 110,
  자막상자 180, 푸터 110 등)을 바로 그리면 투명 픽셀의 검정과 섞인 색이 그대로 남아 실사 위에서 더 어둡게 보인다.
  검정/흰 두 번 그리기로 글자 알파를 정확히 복원하고, `compose_scene()`은 `overlay=...:alpha=premultiplied`로 합성한다.
  검증: 같은 그라데이션 배경에서 `draw_frame()` 결과와 오버레이 합성 결과의 SSIM 0.998(yuv420 인코딩 오차 수준).

- 기존 `draw_frame()`은 **삭제하지 않는다.** `solid` 장면과 V1 경로가 계속 쓴다.
- 공통 그리기 코드는 `draw_text_layers(img, scene, idx, total, footer)`로 추출해
  `draw_frame()`(불투명 배경)과 `draw_overlay()`(투명)가 **같은 함수**를 호출하게 한다.
  → 두 경로의 글자 위치·크기가 어긋날 수 없다. (리팩터링 후 §10의 V1 회귀 테스트로 확인)
- 스크림 값은 상수로 둔다: `SCRIM_BASE=0.45`, `SCRIM_TOP=0.15`, `SCRIM_BOTTOM=0.30`.
- 실사 배경에서 흰 제목이 묻히지 않도록 제목 그림자(현재 `(0,0,0,110)`)를 유지한다.

### 4.6 무음 컷 (silence trim)

`edge-tts` 출력은 앞 0.3~0.7초, 뒤 0.8~1.5초가 무음이다. 장면 5개면 **죽은 공백이 5~8초** 쌓인다.

**검증된 2-pass 방식** (앞뒤만 자르고 문장 사이 호흡은 보존):

```bash
ffmpeg -y -loglevel error -i {in.mp3} -af "
  silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:detection=peak,
  areverse,
  silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:detection=peak,
  areverse
" -c:a libmp3lame -q:a 4 {out.mp3}
```

- 로컬 검증: 6.000초(앞 1.5 + 음 3.0 + 뒤 1.5) → **2.960초**로 정확히 앞뒤만 제거.
- **`stop_periods=-1`을 쓰지 말 것**: 파일 전체의 0.25초 이상 침묵을 모두 지워 문장 사이 호흡까지 사라진다.
- `areverse`는 짧은 오디오에서 안전(수 초 단위). 자른 결과가 0.3초 미만이면 **원본 사용**(TTS 이상 방어).
- 컷 후 `sec = duration(trimmed) + pad_sec`. `pad_sec` 기본 0.25초면 장면 전환이 자연스럽다.
- `trim_silence=false`면 지금처럼 `sec = duration(raw) + pad_sec`(V1은 0.35 고정).

### 4.7 장면 전환 (xfade / acrossfade)

전환은 **영상·오디오 길이를 똑같이 T초씩 줄여** 맞춘다.

```python
T = 0.3 if transition == "fade" else 0.0
clip_len[i] = sec[i] + T          # 각 클립을 T만큼 여유 있게 만든다 (마지막 클립은 sec — 어차피 잘린다)
offset[i]   = sum(sec[0..i])      # i번째 xfade 시작 시각 (i=0부터)
total       = sum(sec)
```

**검증된 결과**: 3+4+5초, T=0.3, 클립 3.3/4.3/5.3초, offset 3.0 / 7.0 → `-t 12`에서 **정확히 12.000초**, acrossfade도 12.000초.

영상:
```bash
ffmpeg -y -loglevel error -i c1.mp4 -i c2.mp4 -i c3.mp4 -filter_complex "
 [0:v]settb=AVTB[v0];[1:v]settb=AVTB[v1];[2:v]settb=AVTB[v2];
 [v0][v1]xfade=transition=fade:duration=0.3:offset=3.0[x1];
 [x1][v2]xfade=transition=fade:duration=0.3:offset=7.0[v]
" -map "[v]" -an -t 12 -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p out.mp4
```

- **`settb=AVTB`를 각 입력에 반드시 넣는다.** 없으면 `First input link main timebase do not match`로 실패하는 경우가 있다.
- 클립이 1개면 xfade를 타지 않는다(그냥 복사).

오디오 (v1.1 변경 — acrossfade 대신 잘라 이어붙이기):
```bash
... -filter_complex "
 [0:a]atrim=0:3.0,asetpts=PTS-STARTPTS[a0];
 [1:a]atrim=0:4.0,asetpts=PTS-STARTPTS[a1];
 [2:a]atrim=0:5.0,asetpts=PTS-STARTPTS[a2];
 [a0][a1][a2]concat=n=3:v=0:a=1[a]
" -map "[a]" -t 12 ...
```

- 각 클립의 음성은 `apad`로 `sec+T`까지 무음 패딩한다(현재 `build_clip()`의 `apad,atrim`을 길이만 바꿔 재사용).
- **acrossfade를 쓰지 않는 이유**: 무음 컷 후 다음 장면 음성은 0초부터 바로 시작한다. acrossfade는 그 첫 0.3초를
  tri 곡선으로 페이드인시켜 **첫 음절이 깎인다.** 클립 i의 `sec[i]` 이후 T초는 `pad_sec` 무음 구간이라
  `atrim=0:sec[i]`로 잘라 이어 붙이면 말소리 손실 없이 영상 xfade 타이밍(장면 i+1 시작 = offset[i])과 정확히 맞는다.
  검증: 17.22초 대본 → 영상 17.233초 / 오디오 17.224초.
- `transition="none"`이면 **지금의 `concat()`을 그대로** 쓴다(`-c copy`, 길이 검증 로직 포함).

**전환을 쓰면 concat copy를 못 쓰므로 반드시 재인코딩된다.** 30분 타임아웃 대비 45초 영상 1회 재인코딩은 40~80초 수준으로 문제 없다. 단, `concat()`의 길이 검증(±0.6초)은 전환 경로에도 동일하게 적용한다.

### 4.8 BGM 믹싱 (선택)

**장면마다가 아니라 최종 단계에서 한 번** 믹싱한다(음악이 장면마다 끊기지 않게).

```bash
ffmpeg -y -loglevel error -i joined.mp4 -i bgm.mp3 -filter_complex "
  [1:a]aloop=loop=-1:size=2e9,volume=-22dB,afade=t=in:d=1[bg];
  [0:a][bg]amix=inputs=2:duration=first:normalize=0[a]
" -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k -ar 48000 -ac 2 \
  -movflags +faststart final.mp4
```

- `-c:v copy` → 화질 재손실 없음. 오디오만 다시 인코딩. (로컬 검증: 12.000초 유지, h264+aac)
- 음성은 `joined.mp4`의 오디오 트랙(`[0:a]`)을 그대로 쓴다(별도 voice 파일을 만들지 않는다).
- `amix`의 `normalize=0`은 ffmpeg 5.1+ 필요. ubuntu-latest(6.x) OK.
  하위 버전이면 `[1:a]volume=2[v0];[v0][bg]amix=inputs=2:duration=first[a]`로 대체(음성 −6dB 보정).
- 끝에 `afade=t=out:st={total-1.5}:d=1.5`를 BGM 쪽에 추가한다.
- `bgm` 미지정이면 이 단계 자체를 생략한다(현재와 동일한 출력).
- `bgm` 경로는 **저장소 상대 경로만 허용**(절대경로·`..` 거부). 파일이 없으면 경고 후 음성만.

### 4.9 최종 인코딩

| 단계 | 설정 |
| --- | --- |
| 오디오 AAC | `-c:a aac -b:a 192k -ar 48000 -ac 2` (현재와 동일) |
| 영상 | `-c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -r 30` |
| 컨테이너 | `-movflags +faststart` |
| 검증 | `duration(out)` ± 0.6초 이내, `ffprobe` 해상도 1080×1920 확인 |

### 4.10 Pixabay 프로바이더 (v1.2 신규 — 실사 배경 1순위)

Pexels는 **신규 API 키 발급이 중단**된 상태(2026-12 사용자 확인)라, 새로 시작하는 저장소는 실사 배경을 켤 수 없다.
Pixabay 무료 API는 **키 하나로 영상·이미지 검색이 모두** 되고, **세로(9:16) 원본 클립도 있다**(측정: 부록 C).
그래서 `stock_video` 의 **1순위 프로바이더를 Pixabay**로 두고, Pexels는 이미 키가 있는 경우를 위해 2순위로 남긴다.

설계 원칙(기존과 동일):

- 새 코드는 **`resolve_bg()` 안쪽에서만** 분기한다. Pixabay 클립도 결국 "로컬 mp4 파일"이라서
  `BgPlan(kind="stock_video", video=<로컬경로>)` 하나로 기존 경로에 합류한다.
  → **`make_bg_clip()`·`compose_scene()`·`join_scenes()`·`concat()` 은 한 줄도 바꾸지 않는다.**
- 키가 없거나 실패하면 기존 폴백 체인(`ken_burns` → `solid`) 그대로.
- 키는 절대 로그·커밋·아티팩트·meta.txt 에 남기지 않는다(**공개 저장소 → Actions 로그도 공개다**).

#### 4.10.1 API 계약 (2026-12-07 실제 호출로 확인)

**영상 검색**

```
GET https://pixabay.com/api/videos/
쿼리: key(필수) · q · per_page=10 · safesearch=true · min_height=1080 · lang=en · order=popular · page=1
헤더: 없음  ← Pexels와 달리 Authorization 헤더가 아니라 **쿼리 파라미터 key** 다
```

- **`orientation` 파라미터가 없다**(공식 문서 파라미터 목록에 없음). 세로 선택은 **응답을 클라이언트에서 정렬**해서만 한다(§4.10.3).
- 응답: `{total, totalHits, hits: [...]}`
  `hits[]` = `{id, pageURL, type, tags, duration(초), videos{large,medium,small,tiny}, views, downloads, user, user_id}`
- `videos.<렌디션>` = `{url, width, height, size(바이트), thumbnail}`
  → `url` 이 비었거나 `size` 가 0 인 렌디션이 있다고 문서에 명시되어 있으므로 **반드시 검사**한다.
- `totalHits` 는 **최대 500** 으로 잘린다(더 깊은 페이징은 의미 없음).
- 쿼터: **키당 60초에 100회**. 헤더 `X-RateLimit-Limit` / `X-RateLimit-Remaining` / `X-RateLimit-Reset`(측정: `Limit: 100`).
- 문서 요구사항: **검색 결과를 24시간 캐시**할 것 · **대량 자동 다운로드 금지** · 결과를 보여줄 때 **출처(Pixabay)를 표시**할 것.

**이미지 검색**

```
GET https://pixabay.com/api/
쿼리: key(필수) · q · image_type=photo · orientation=vertical · per_page=10 · safesearch=true · min_width=1080 · lang=en
```

- 이미지 API에는 **`orientation` 이 있다**(`all|horizontal|vertical`). 영상과 달리 세로를 서버에서 고를 수 있다.
- 응답 `hits[]` = `{id, pageURL, largeImageURL(긴 변 1280), webformatURL(긴 변 640), fullHDURL?, imageURL?, imageWidth, imageHeight, user}`
- `fullHDURL`·`imageURL` 은 **API 전체 권한이 승인된 계정에만** 온다(측정: 이 계정은 두 필드 모두 `null`).
  → 기대 해상도는 **긴 변 1280** 이다(§4.10.5 의 한계 참고).

#### 4.10.2 프로바이더 선택 (결정적)

```python
def stock_provider(scene: dict, script: dict) -> str | None:
    # 1) 대본이 명시하면 그것(장면 > 최상위)
    for src in (scene, script):
        p = str(src.get("bg_provider") or "").strip().lower()
        if p in ("pixabay", "pexels"):
            return p
    # 2) PIXABAY_API_KEY 가 있으면 Pixabay (계획 규칙)
    if os.environ.get("PIXABAY_API_KEY", "").strip():
        return "pixabay"
    # 3) PEXELS_API_KEY 만 있으면 Pexels (기존과 동일)
    if os.environ.get("PEXELS_API_KEY", "").strip():
        return "pexels"
    return None                     # 폴백 체인
```

- 선택 결과를 로그 1줄 남긴다: `[bg] s1 프로바이더 pixabay (PIXABAY_API_KEY)`.
- `bg_provider` 를 명시했는데 그 키가 없으면 **다른 프로바이더로 대신 가지 않는다**(같은 파일로 같은 영상이 나와야 재현성이 있다). 로그 `[bg] s1 bg_provider=pexels 인데 PEXELS_API_KEY 없음 → 폴백`.
- `_stock_plan()` 은 프로바이더 이름만 받아 `fetch_pixabay_videos()` / `fetch_pexels()` 로 넘긴다. Pexels 쪽 코드는 그대로 둔다.
- **전달 경로**: 최상위 `bg_provider` 는 `render_v2()` 가 한 번 계산해 `resolve_bg(..., provider=…)` 로 넘긴다. 장면 키는 `resolve_bg()` 안에서 다시 한 번 우선 적용한다(`stock_provider(scene, {})`). `resolve_bg()` 시그니처는 `provider: str | None = None` **키워드 인자만** 늘린다(기존 호출부 호환).

#### 4.10.3 후보·렌디션 선택 (결정적, 측정 근거 있음)

```python
def pick_rendition(hit: dict, max_mb: int = STOCK_MAX_MB, need=(W, H)) -> tuple[str, dict] | None:
    """hit 하나에서 받을 렌디션을 고른다. 40MB 넘는 것만 있으면 None(이 hit 은 버린다)."""
    rends = [(n, r) for n, r in (hit.get("videos") or {}).items()
             if r.get("url") and r.get("width") and r.get("height")
             and 0 < (r.get("size") or 0) <= max_mb * 1048576]
    if not rends:
        return None
    native = [(n, r) for n, r in rends
              if r["width"] >= need[0] and r["height"] >= need[1]]     # 크롭·확대 없이 1080x1920 이 나오는 것
    if native:
        return min(native, key=lambda x: ((x[1].get("size") or 0), x[1]["height"], x[0]))
    return max(rends, key=lambda x: (x[1]["height"], (x[1].get("size") or 0)))
```

- **`need` 판정 이유(구현 중 확인)**: 세로 소스는 스케일만 하면 되지만, 가로 소스는 9:16 크롭 후 남는 영역이 `0.5625×h × h` 이다.
  따라서 가로 소스는 **h ≥ 1920** 이어야 네이티브다.
  - 가로 4K(`3840×2160`) → 크롭 영역 `1215×2160` → 1080×1920 으로 **축소** = 선명
  - 가로 FHD(`1920×1080`) → 크롭 영역 `607×1080` → **1.78배 확대** = 흐림
  - 세로(`1080×1920`) → 그대로 = 완벽
- 그래서 렌디션을 "medium 또는 small"로 고정하지 않고 **`large`(4K)도 후보**로 둔다.
  측정: 같은 클립에서 `large` 4K 13.2MB vs `medium` 2560×1440 7.1MB 로 차이가 작고, 4K `large` 가 40MB 이하인 경우가 흔하다(부록 C).
  ※ `large` 가 모두 40MB 를 넘는 장편(60초·150MB급)은 자동으로 다음 렌디션/hit 으로 넘어간다.
- **hit 정렬**(앞에서부터 첫 성공 채택, 결정적):
  `(네이티브 가능 여부, 세로 여부, 렌디션 size, id)` 오름차순. 네이티브·세로가 앞이다.
  - 세로 우선 이유: 가로 소스는 크롭으로 화면 폭의 31.6% 만 쓰지만, 세로 소스는 전부 쓴다.
- `bg_pixabay_id` 가 있으면 해당 id hit 을 맨 앞으로(안정 정렬), 없으면 무시.
- `used_ids`(이미 쓴 id)는 **Pexels와 공유**한다 — 같은 클립이 두 장면에 반복되지 않게.
- 결과 0건이면 `min_height` **없이 1회 재검색**하고 `[bg] s2 결과 0 → min_height 없이 재검색` 로그를 남긴다.
- **측정된 현실**: 일반 주제 쿼리(`seoul city night`, `korean food`, `office desk`, `stadium crowd`, `money calculator`)의 `per_page=10` 중 세로는 **0~1건**이었다.
  `vertical` 을 검색어에 붙여도 늘지 않았다. 즉 **가로 소스 크롭이 정상 경로**다(계획 규칙과 동일). 그래서 4K 렌디션 선호가 실제 화질을 좌우한다.

#### 4.10.4 클립 → 장면 배경 (ffmpeg)

`make_bg_clip()` 을 **그대로 재사용**한다. Pixabay mp4 도 로컬 파일이고, 현재 필터가 이미 계획 규칙 그대로다:

```
[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,setpts=PTS/{bg_speed},fps=30
```

- Pixabay 클립에는 **aac 원음이 들어 있다**(측정). `-an` 으로 반드시 버린다(이미 그렇게 되어 있음).
- `bg_start`(in-point)는 기존 `seed` 자르기 경로가 그대로 처리한다(§4.3.4 의 `-ss`+`-stream_loop` 함정 포함).
- `bg_fit: "blur"` 도 기존 분기를 그대로 쓴다.
- 검증(로컬 ffmpeg 9.0.2): 세로 `1080×1920` 클립 → **4.000초·120프레임·1080×1920**, 가로 `1920×1080` 클립 → 같은 필터로 **4.000초·1080×1920**, `blur` 경로도 4.000초·1080×1920.

#### 4.10.5 Pixabay Images API — ken_burns 이미지 소스

`bg_type: ken_burns` 인데 `bg_image` 가 없을 때, **검색어로 이미지를 찾아 켄번즈**로 쓴다.
(Pexels 이미지 API 는 쓰지 않는다 — 이 저장소는 영상만 Pexels를 썼다.)

```
이미지 우선순위: bg_image(직접 지정) > bg_image_query(신규) > bg_query(이미 있으면 재사용)
```

- 요청: `image_type=photo`, `orientation=vertical`, `per_page=10`, `safesearch=true`, `min_width=1080`, `lang=en`.
- URL 선택: `fullHDURL` 있으면 그것, 없으면 `largeImageURL`. **`webformatURL`(640)은 쓰지 않는다**(확대가 너무 심하다).
- 다운로드: 기존 `download(ref, work/"bg"/f"img_{idx:02d}.jpg", max_mb=12, idx=idx)` 재사용 → `BgPlan("ken_burns", image=..., credit=...)`.
- 폴백 체인에도 연결: `stock_video` 실패 → `bg_fallback="ken_burns"` → `bg_image` 는 없지만 `bg_image_query`/`bg_query` 가 있으면 **이미지 검색 1회** → 그것도 실패하면 `solid`.
- 한계(측정): 승인 전 계정은 긴 변 **1280px** 이 최대다. 1080×1920 출력에 켄번즈(2160×3840 선확대)를 걸면 2~3배 확대가 들어간다.
  → **영상보다 화질이 낮다.** 영상을 못 구했을 때의 대안으로만 쓴다.
- `SHORTS_NO_STOCK=1` / `--no-stock` 이면 **이미지 검색도 하지 않는다**(오프라인 재현 보장).
- 이미지 URL 은 서명된 `pixabay.com/get/…_1280.jpg` 이고 24시간 유효하다 → 받아서 쓰고 **저장소에 영구 보관하지 않는다**(`build/` 는 휘발성).

#### 4.10.6 캐시·쿼터·키 보호

- **검색 응답 캐시**: `build/_pixabay/{sha1(endpoint|params without key)[:16]}.json`.
  같은 job 안에서 같은 쿼리가 두 번 나오면 재요청하지 않는다(문서의 24시간 캐시 요구를 job 단위로 만족; `build/` 는 커밋되지 않는다).
- **다운로드 캐시**: 기존 `download()` 의 `build/_stock` sha1 캐시를 그대로 쓴다(Pixabay CDN URL 도 동일 로직).
- 쿼터: 대본 1편 = 검색 ≤ 장면수 + 재검색 ≤ 장면수 → **최대 10~12회**. 키당 100회/60초 안에 여유롭다.
  응답 헤더 `X-RateLimit-Remaining` 을 `[bg]` 로그에 남긴다(Pexels 와 같은 형식).
- **키 보호(공개 저장소 필수)**:
  1. 키는 `params={"key": key, ...}` 로만 넘긴다 — **URL 문자열을 직접 조립하지 않는다**.
  2. 예외 로그에 **`str(exc)` 를 쓰지 않는다**. `requests` 예외 메시지에는 **키가 든 전체 URL** 이 들어간다. `type(exc).__name__` 만 남긴다(기존 Pexels 경로와 같은 방식).
  3. `params`·URL 을 `log()`·아티팩트·`meta.txt` 에 절대 넣지 않는다.
  4. 상태 로그는 `[bg] s2 Pixabay 429 → 폴백` 처럼 **숫자만**.

#### 4.10.7 폴백 요약

| 상황 | 동작 | 로그 |
| --- | --- | --- |
| 두 키 모두 없음 | 장면별 폴백(ken_burns → solid) | `[bg] s1 API 키 없음 → 폴백` |
| 429 / 401 / 400(키 오류) | 즉시 폴백, **재시도 없음**. 같은 job 의 이후 Pixabay 검색(영상·이미지)도 호출하지 않는다 | `[bg] s2 Pixabay 429 → 폴백` · 이후 `[bg] s3 앞서 Pixabay 429 → 검색 생략` |
| 결과 0건 | `min_height` 없이 1회 재검색 → 폴백 | `[bg] s2 '…' 결과 0 → 폴백` |
| 렌디션 전부 40MB 초과 | 이 hit 을 버리고 다음 hit | `[bg] s2 40MB 초과 → 다음 후보` |
| 다운로드·디코드 실패 | 폴백 | 기존 `download()` 로그 그대로 |
| `bg_image_query` 결과 0 | `solid` | `[bg] s3 이미지 검색 결과 0 → solid` |

원칙은 §7 과 같다: **배경은 장식, 음성·자막은 본체.** Pixabay 때문에 렌더가 실패해서는 안 된다.

---

## 5. 코드 구조

`render.py` **단일 파일 유지**(현재 방침, 사용자가 파일 하나만 열어 고칠 수 있어야 함). 아래 순서로 섹션을 추가한다.

```
# ---------------------------------------------------------------- 기본 설정   (기존)
W,H,FPS,PAD_SEC ...  +  SCRIM_* 상수, BGM 기본값
+ PIXABAY_VIDEOS, PIXABAY_IMAGES (검색 URL)   # v1.2

# ---------------------------------------------------------------- 유틸        (기존)
run(), log(), find_font(), font(), wrap(), fit_block(), line_h()

# ---------------------------------------------------------------- 배경        (기존 + 추가)
_vgrad(), make_background()                      (기존, V1·solid 전용)
+ scrim_layer(alpha) -> Image                    # RGBA
+ place_cover(img, w, h, fit) -> Image           # 9:16 크롭/블러 채우기(Pillow, 폴백 이미지용)
+ resolve_bg(scene, work, idx, used_ids) -> BgPlan
+ fetch_pexels(query, used_ids) -> dict|None     # requests, 429/타임아웃 방어
+ download(url, dest, max_mb) -> bool
# --- v1.2 Pixabay (§4.10) — 함수만 추가하고 기존 함수는 바꾸지 않는다
+ stock_provider(scene, script) -> str|None              # "pixabay"|"pexels"|None
+ fetch_pixabay_videos(query, used_ids, idx, prefer_id) -> (hit, name, rend)|None
+ pick_rendition(hit, max_mb, need) -> (name, rend)|None
+ fetch_pixabay_image(query, work, idx) -> (Path, credit)|None   # ken_burns 이미지 검색(출처 문구 함께)
+ _pixabay_json(endpoint, params, idx) -> dict|None       # 응답 캐시 + 키 로그 금지

# ---------------------------------------------------------------- 프레임      (기존 + 분리)
+ draw_text_layers(img, scene, idx, total, footer)   # 기존 draw_frame의 3)~5)
  draw_frame(bg, scene, idx, total, footer)         # bg.copy() + text_layers + RGB  (동작 불변)
+ draw_overlay(scene, idx, total, footer, alpha)    # 스크림 + text_layers → RGBA

# ---------------------------------------------------------------- 음성        (기존 + 추가)
_tts(), synth(), duration()
+ trim_silence(mp3) -> Path                      # 실패 시 원본 경로 반환

# ---------------------------------------------------------------- 영상        (기존 + 추가)
build_clip()                                     # V1 그대로 유지
+ make_bg_clip(plan, sec_plus_T, work, idx) -> Path        # ken_burns/stock → 무음 1080x1920
+ compose_scene(bg_clip, overlay_png, mp3, out, sec_plus_T) # overlay + 음성 합성
+ join_scenes(clips, secs, trans, out) -> Path             # concat 또는 xfade+acrossfade
+ mix_bgm(video, audio, bgm, out, total) -> Path
concat(), write_meta()

# ---------------------------------------------------------------- main        (기존 + 분기)
is_v2 = any(...)
if not is_v2:  ← 지금 코드 경로 그대로 (한 줄도 바꾸지 않는 것이 목표)
```

### 5.1 `compose_scene()` 필터 (검증됨)

```bash
ffmpeg -y -loglevel error \
  -i {bg_clip} -i {overlay.png} -i {mp3} \
  -filter_complex "
    [0:v]scale=1080:1920,setsar=1,fps=30[bg];
    [bg][1:v]overlay=0:0:format=auto:alpha=premultiplied,format=yuv420p[v];
    [2:a]aresample=48000,apad,atrim=0:{len}[a]
  " -map "[v]" -map "[a]" -t {len} \
  -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p \
  -c:a aac -b:a 192k -ar 48000 -ac 2 {out}
```

- 정지 PNG 1프레임 + `overlay`는 **`eof_action` 기본값(repeat)** 덕분에 `-loop` 없이 전 구간 유지된다(검증: 3.300초 유지).
- `bg_clip`이 이미 1080×1920·30fps이므로 `scale`은 안전장치다.

### 5.2 `write_meta()` 확장

V2에서 배경을 쓴 경우 `[배경 출처]` 블록을 추가한다(§9).

```
[배경 출처]
1. Pexels · Joey Farina · https://www.pexels.com/video/2499611/
2. Pixabay · Eartvideos · https://pixabay.com/videos/id-150957/
3. assets/images/stadium.jpg (사용자 제공)
4. 단색 카드
```

- 출처 문구는 `BgPlan.credit` 에서 온다. `bg_video_url` 을 직접 줬을 때는 URL 에 `pixabay.com` 이 있으면 `Pixabay · <url>`, `pexels.com` 이면 `Pexels · <url>`, 둘 다 아니면 URL 그대로.
- `write_meta()` 의 안내 문구를 확장한다: 지금은 `Pexels` 로 시작하는 credit 이 있을 때만 `※ … '영상: Pexels'` 를 붙이는데, **`Pixabay` 로 시작하는 credit 에도 같은 줄(`'영상: Pixabay'`)** 을 붙인다(§4.10.1 의 출처 표시 요구).

---

## 6. 하위 호환성

### 6.1 3중 보장

1. **코드 경로 분기**: 대본에 bg 키가 하나도 없으면 `main()`은 지금과 **같은 함수 호출 순서**를 탄다
   (`make_background → synth → draw_frame → build_clip → concat`). 새 코드는 호출되지 않는다.
2. **기본값 분기**: `transition=none`, `trim_silence=false`, `pad_sec=0.35`가 V1 기본.
   전환·무음컷이 기본으로 켜지면 기존 영상의 길이가 달라지므로 **V1에서는 절대 켜지 않는다**.
3. **함수 시그니처 불변**: `draw_frame(bg, scene, idx, total, footer)`, `build_clip(png, mp3, out, sec, first, last)`는
   인자와 동작을 바꾸지 않는다. 리팩터링은 "내부에서 `draw_text_layers()`를 호출"하는 수준까지만.

### 6.2 리팩터링 위험 지점

| 위험 | 대응 |
| --- | --- |
| `draw_frame()` 분해 중 글자 좌표가 1px이라도 바뀜 | 추출만 하고 **계산식은 한 줄도 바꾸지 않는다**. §10.3 SSIM 회귀로 확인 |
| `PAD_SEC` 상수를 V2용으로 바꿈 | **상수는 그대로 두고** `pad_sec`은 인자/대본 값으로만 전달 |
| `concat()`을 전환 경로와 공유하려다 copy 조건이 깨짐 | `join_scenes()`를 새로 만들고 `concat()`은 손대지 않는다 |
| `requirements.txt`에 라이브러리 추가로 Actions 설치 실패 | `requests`만 추가(순수 파이썬, 휠 제공). 버전 상한 없이 `>=2.31.0` |

---

## 7. 실패·예외 처리 표

| 상황 | 동작 | 로그 |
| --- | --- | --- |
| `PEXELS_API_KEY` 없음 | 장면별 폴백(bg_image 있으면 ken_burns, 없으면 solid) | `[bg] s1 PEXELS_API_KEY 없음 → 폴백(ken_burns)` |
| 검색 0건 | orientation 없이 1회 재검색 → 폴백 | `[bg] s2 'xxx' 결과 0 → 폴백` |
| 429 / 401 | 즉시 폴백, **재시도 없음**(쿼터 보호) | `[bg] s2 Pexels 429 → 폴백` |
| 타임아웃 / DNS 실패 | 1회만 시도, 폴백 | `[bg] s2 다운로드 실패(...) → 폴백` |
| 파일 40MB 초과 | 중단, 폴백 | `[bg] s2 40MB 초과 → 폴백` |
| 클립 디코드 실패 | 폴백 | `[bg] s2 디코드 실패 → 폴백` |
| `bg_image` 없음/깨짐 | solid | `[bg] s3 이미지 없음 → solid` |
| **Pixabay** 키 없음 | 폴백(ken_burns → solid) | `[bg] s1 API 키 없음 → 폴백` |
| **Pixabay** 검색 0건 | `min_height` 없이 1회 재검색 → 폴백 | `[bg] s2 'xxx' 결과 0 → 폴백` |
| **Pixabay** 429 / 401 / 400(키 오류) | 즉시 폴백, **재시도 없음** | `[bg] s2 Pixabay 429 → 폴백` |
| **Pixabay** 렌디션 전부 40MB 초과 | 이 hit 버리고 다음 후보 | `[bg] s2 40MB 초과 → 다음 후보` |
| **Pixabay** 이미지 검색 0건 | solid | `[bg] s3 이미지 검색 결과 0 → solid` |
| `bg_provider` 명시했는데 그 키 없음 | 다른 프로바이더로 안 가고 폴백 | `[bg] s1 bg_provider=pexels 인데 키 없음 → 폴백` |
| `trim_silence` 결과 < 0.3초 | 원본 사용 | `[tts] s2 무음컷 결과 이상 → 원본` |
| `bgm` 파일 없음 | 음성만 | `[bgm] 파일 없음: ...` |
| BGM 믹싱 실패 | BGM 없이 재시도 | `[bgm] 믹싱 실패 → BGM 없이` |
| 대본·폰트·TTS 실패 | **지금과 동일하게 종료** | 기존 메시지 유지 |

원칙: **배경은 장식, 음성·자막은 본체.** 배경 때문에 렌더가 실패해서는 안 된다.

---

## 8. 비용·시간·쿼터

| 항목 | 값 |
| --- | --- |
| 금액 | **0원** (Pixabay 무료 API · Pexels 무료 API · edge-tts 무료 · GitHub Actions 퍼블릭 저장소 무료) |
| Pexels 쿼터 | 200회/시간 · 20,000회/월. 1편당 5~6회 → 월 3,000편 상당 |
| Pixabay 쿼터 | **키당 100회/60초**(IP 아님). `totalHits` 상한 500. 1편당 10~12회 → 같은 순간에 8~10편까지 안전 |
| 러너 시간 | 45초 영상 기준 약 2~4분(다운로드 20~40초 + 인코딩 60~120초). 4K 클립을 고르면 다운로드가 10~30초 더 늘어난다 |
| 아티팩트 | 10~25MB (기존 1.8MB → 배경 때문에 증가) |
| 다운로드량 | 클립 1개 3~40MB(4K `large` 포함). 5장면 상한 200MB. Actions 퍼블릭 러너에서 문제 없는 수준 |
| 디스크 | `build/_stock` 다운로드 캐시 + `build/_pixabay` 검색 캐시, job 종료 시 소멸 |

---

## 9. 라이선스·출처

Pexels 가이드라인(2026-12 확인): 콘텐츠는 무료 사용 가능하나 **API 사용 시 Pexels 링크를 눈에 띄게 표시**하고
가능하면 촬영자를 크레딧한다. Pixabay 도 API 문서에서 **"검색 결과를 보여줄 때 출처를 표시"** 를 요구한다(콘텐츠 라이선스 자체는 출처 표시를 강제하지 않지만, API 사용 조건이 그렇다). 따라서:

1. `dist/{slug}-meta.txt`에 `[배경 출처]` 블록을 **자동 생성**(§5.2). 각 항목에 `Pixabay · 촬영자 · 영상 URL` / `Pexels · 촬영자 · 영상 URL`.
2. `README.md`의 대본 작성 절에 "실사 배경을 쓰면 설명란 끝에 `영상: Pixabay`(또는 `영상: Pexels`) 한 줄을 넣으세요" 안내 추가.
3. 업로드용 `description`을 자동 수정하지는 않는다(사람이 쓴 문장 보존). 대신 meta.txt를 보고 붙이도록 안내.
4. 저장소에 넣는 BGM·이미지는 **CC0/퍼블릭도메인 또는 직접 촬영**만. `assets/bgm/README.md`에 파일명·출처·라이선스를 적는다.
5. Pexels 콘텐츠를 그대로 재판매하거나 Pexels 기능을 복제하는 앱을 만들지 않는다(현 용도는 영상 배경 → 문제 없음).
6. **Pixabay 추가 조건**(API 문서·Content License 확인):
   - 검색 응답을 **24시간 캐시**할 것 → §4.10.6 의 job 단위 캐시로 충족(같은 쿼리를 반복 호출하지 않는다).
   - **시스템적 대량 다운로드 금지** → 1편당 클립 5~6개만 받는다. 대본을 수백 편 돌리는 배치는 서버 부담이 되므로 먼저 사용자와 의논한다.
   - 이미지 URL 의 **영구 핫링크 금지** → 받아서 `build/` 에만 두고 결과 영상으로만 쓴다(저장소에 남기지 않는다).
   - Content License: 무료 사용·수정 가능, **"독립 배포(standalone)" 판매 금지**, 상표·로고가 걸린 상업적 상품 사용 금지. 현 용도(변형된 영상 배경)는 허용 범위다.

---

## 10. 테스트 계획

### 10.1 픽스처 (`tests/fixtures/`)

| 파일 | 내용 |
| --- | --- |
| `v1-copy.json` | `scripts/sample-hometown-tax.json` 사본 (bg 키 없음) |
| `v2-none.json` | V2 최상위 키만 있고 bg 없음 → V1과 동일해야 함 |
| `v2-kenburns.json` | 2장면, `bg_image` 로컬 PNG 2개 |
| `v2-stock.json` | 2장면, `bg_query` (네트워크 필요) |
| `v2-pixabay.json` | 2장면, `bg_query` 만 (Pixabay 1순위 확인용, 네트워크 필요) |
| `v2-pixabay-image.json` | 1장면 `bg_type: ken_burns` + `bg_image_query` (이미지 검색 폴백 확인용) |
| `v2-mixed.json` | solid / ken_burns / stock / 폴백유도(엉터리 query) 4장면 |
| `assets/*.png` | 테스트 이미지 2장: 1440×2560 세로 1장 + 2560×1440 가로 1장(`bg_fit: blur` 확인용). Pillow로 생성, 100KB 이하 |
| `assets/bgm-tone.mp3` | 8초 사인파 테스트 BGM(직접 생성, 저작권 없음) |
| `v2-bgm.json` | `v2-kenburns` + `bgm` (BGM 볼륨 확인용) |

> 픽스처를 `scripts/` 아래에 두지 않는 이유: 워크플로 push 트리거(`scripts/*.json`)가 테스트 커밋마다
> 렌더를 돌려 Actions 시간을 낭비한다. `scripts/_fixtures/`도 `scripts/*.json` 글롭에 걸리지 않지만,
> 대본과 테스트를 섞지 않도록 `tests/fixtures/`를 쓴다.

### 10.2 명령

```bash
# 0) 문법
python3 -m py_compile render.py

# 1) V1 회귀 (기준 영상 먼저 만들어 둘 것)
python3 render.py scripts/sample-hometown-tax.json            # 변경 전
mv dist/sample-hometown-tax.mp4 /tmp/base.mp4
python3 render.py scripts/sample-hometown-tax.json            # 변경 후
ffmpeg -i /tmp/base.mp4 -i dist/sample-hometown-tax.mp4 -lavfi ssim -f null -   # All:0.999 이상

# 2) V2, 네트워크 없이 (폴백 경로)
SHORTS_NO_STOCK=1 python3 render.py tests/fixtures/v2-mixed.json

# 3) V2, 실사 배경
PEXELS_API_KEY=xxxx python3 render.py tests/fixtures/v2-stock.json

# 3-1) Pixabay 실사 배경 (1순위)
PIXABAY_API_KEY=xxxx python3 render.py tests/fixtures/v2-pixabay.json

# 3-2) Pixabay 이미지 검색 → ken_burns
PIXABAY_API_KEY=xxxx python3 render.py tests/fixtures/v2-pixabay-image.json

# 3-3) 키가 있을 때 오프라인 재현 (Pixabay 검색도 건너뛰는지)
SHORTS_NO_STOCK=1 PIXABAY_API_KEY=xxxx python3 render.py tests/fixtures/v2-pixabay.json

# 4) 산출물 규격
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,codec_name \
  -show_entries format=duration -of default=noprint_wrappers=1 dist/v2-stock.mp4
```

### 10.3 판정 기준

| 테스트 | 합격 조건 |
| --- | --- |
| V1 회귀 | SSIM ≥ 0.999, 길이 차 ≤ 0.1초, 프레임 수 동일 |
| `v2-none` | V1과 완전 동일(위와 같은 기준) |
| `v2-mixed` (no stock) | 종료코드 0, 4장면 모두 렌더, solid 장면은 V1과 동일 화면 |
| `v2-stock` | 배경이 단색이 아님(프레임 평균 분산 > 임계), 자막 영역 명암비 확보 |
| `v2-pixabay` | `[bg] sN stock … pixabay:<id>` 로그, 배경이 단색이 아님, 1080×1920·30fps, `meta.txt` 에 `Pixabay · … ` 출처와 `'영상: Pixabay'` 안내 |
| `v2-pixabay` (no-stock) | 종료코드 0, 전 장면 폴백, 네트워크 요청 0회 |
| `v2-pixabay-image` | `[bg] s1 폴백 → ken_burns` 또는 이미지 검색 로그, "이미지 없음 → solid" 가 아니어야 함 |
| 키 노출 | `gh run view <id> --log` 에 Pixabay 키 문자열이 **없어야** 함(`grep -c` 로 0) |
| 전환 | 총 길이 = `sum(sec)`, 오차 ±0.1초 |
| 무음컷 | 컷 전후 길이 차 > 0.3초, 문장 사이 호흡 유지(수동 청취 1회) |
| BGM | 음성 구간 RMS가 BGM 추가 후에도 −1dB 이내 |

### 10.4 `SHORTS_NO_STOCK` 환경변수

테스트·오프라인 재현용 스위치. `1`이면 `resolve_bg()`가 stock을 시도하지 않고 폴백으로 직행한다.
**Pixabay 영상·이미지 검색도 하지 않는다**(v1.2).
`--no-stock` CLI 플래그도 같은 역할로 제공한다(우선순위: 플래그 > 환경변수 > 대본).

---

## 11. 작업 순서 (커밋 단위)

각 단계는 **그 자체로 렌더가 성공**해야 한다(중간에 깨진 커밋을 main에 남기지 않는다).

| # | 작업 | 커밋 메시지 예 |
| --- | --- | --- |
| 1 | `draw_text_layers()` 추출 + `draw_frame()` 위임 (동작 불변) | `refactor: 텍스트 레이어 그리기를 draw_text_layers로 분리` |
| 2 | `trim_silence()` + `pad_sec` 인자화 | `feat: edge-tts 음성 앞뒤 무음 컷 옵션 추가` |
| 3 | `make_bg_clip()`(ken_burns) + `compose_scene()` + `draw_overlay()` | `feat: ken_burns 이미지 모션 배경 지원` |
| 4 | Pexels 검색·다운로드·캐시 + 폴백 체인 | `feat: Pexels 실사 영상 배경(stock_video) 지원` |
| 5 | `join_scenes()` xfade/acrossfade | `feat: 장면 간 0.3초 크로스페이드 전환` |
| 6 | `mix_bgm()` | `feat: 선택적 BGM 믹싱(-22dB)` |
| 7 | `write_meta()` 배경 출처 + README 갱신 | `docs: V2 배경·BGM 사용법과 출처 표기 안내` |
| 8 | `tests/fixtures/*`, 테스트 명령 문서화 | `test: V1 회귀·V2 폴백 픽스처 추가` |
| 9 | **Pixabay 프로바이더**(§4.10): `stock_provider()` · `fetch_pixabay_videos()` · `pick_rendition()` · `fetch_pixabay_image()` · `_pixabay_json()` · 메타 출처 | `feat: Pixabay 실사 배경 지원(PIXABAY_API_KEY)` |
| 10 | `tests/fixtures/v2-pixabay*.json` + README 키 표 갱신 | `test: Pixabay 픽스처와 키 안내 추가` |

`requirements.txt`는 4단계 커밋에 함께 넣는다(`requests>=2.31.0`).

---

## 12. 완료 정의 (Definition of Done)

- [ ] `python3 render.py scripts/sample-hometown-tax.json`이 변경 전과 SSIM ≥ 0.999로 같다
- [ ] 기존 3개 대본(`2026-mama-dooly`, `2026-youtube-korea-end`, `sample-hometown-tax`)이 **파일 수정 없이** 렌더된다
- [ ] `PEXELS_API_KEY` 없이 V2 대본이 완주한다(폴백)
- [ ] `PEXELS_API_KEY` 있으면 실사 클립 배경이 나오고 `[배경 출처]`가 meta.txt에 남는다
- [ ] **`PIXABAY_API_KEY` 있으면 Pixabay 클립이 배경으로 나오고 meta.txt 에 `Pixabay · 촬영자 · URL` 이 남는다**
- [ ] **Pixabay 실패(429·결과 0·키 없음)에서도 렌더가 끝까지 돌고 폴백 체인이 동작한다**
- [ ] **Actions 로그·아티팩트·meta.txt 어디에도 API 키 문자열이 없다**
- [ ] **`bg_image_query` 로 켄번즈 이미지를 찾을 수 있고, 결과 없으면 solid 로 떨어진다**
- [ ] 전환 켠 영상의 총 길이가 `sum(sec)`과 ±0.1초 이내다
- [ ] 무음 컷으로 장면 사이 공백이 줄었다(수동 청취 확인)
- [ ] `bgm` 지정 시 음성보다 확실히 작게 깔린다
- [ ] `README.md`에 V2 키 표와 예시가 있고, `CLAUDE.md` 규칙과 모순이 없다
- [ ] `.github/workflows/`와 `scripts/*.json`은 **변경되지 않았다**(`git diff --stat`로 확인)

---

## 부록 A. API 키 발급·등록 (Pixabay 1순위 / Pexels 2순위)

### A.1 Pixabay (1순위 — 현재 권장)

1. https://pixabay.com/api/docs/ → 무료 계정 로그인 → 문서 페이지 상단의 **API key** 확인(즉시 발급, 승인 대기 없음).
   - 키 형식 예: `xxxxxxxx-xxxxxxxxxxxxxxxxxxxxxx`(32자 내외).
2. GitHub 저장소 → Settings → Secrets and variables → Actions → **New repository secret**
   - Name: `PIXABAY_API_KEY`
   - Secret: 발급받은 키
   - 바로 가기: https://github.com/rejoice0809/shorts-factory/settings/secrets/actions/new
3. 워크플로에 키를 넘기는 한 줄은 부록 B.3(**사용자가 직접**).
4. 등록 확인: `python3 render.py tests/fixtures/v2-pixabay.json` 로컬 실행 또는 Actions 로그의 `[bg] … stock … pixabay:<id>` 줄.

> **중요**: Secret 등록만으로는 부족하다. 현재 워크플로 `env:` 에 키가 없어서(§1.4) `render.py` 가 키를 보지 못한다.
> 즉 **시크릿 + 부록 B.3 한 줄**이 둘 다 있어야 실사 배경이 켜지고, 그러기 전까지는 전 장면이 폴백으로 렌더된다.

### A.2 Pexels (2순위 — 이미 키가 있는 경우만)

1. https://www.pexels.com/api/ → 무료 계정으로 로그인 → **Your API Key** 확인.
   - ※ 2026-12 기준 **신규 키 발급이 중단**된 상태다(사용자 확인). 기존 키가 있으면 §4.10.2 의 2순위로 그대로 동작한다.
2. Secret 이름: `PEXELS_API_KEY` (등록 경로는 A.1 과 같다).
3. 워크플로 한 줄은 부록 B.1 또는 B.3.

> 키가 없어도 V2는 폴백으로 정상 렌더된다. 키는 "실사 배경을 켜는 스위치"일 뿐 필수 조건이 아니다.

## 부록 B. 워크플로 참고 수정 (우리는 이 파일을 건드리지 않는다)

현재 `.github/workflows/render-shorts.yml`에는 두 가지 손볼 곳이 있다. **Pickle GitHub App에는 `workflows` 권한이 없어
이 파일은 사용자가 GitHub 웹에서 직접 고쳐야 한다.** 아래는 그때 붙여 넣을 내용이다(적용 시점은 사용자가 정한다).

### B.1 `PEXELS_API_KEY` 전달

```yaml
      - name: Render vertical short
        env:
          SCRIPT_PATH: ${{ inputs.script_path || 'scripts/sample-hometown-tax.json' }}
          PEXELS_API_KEY: ${{ secrets.PEXELS_API_KEY }}   # ← 추가
        run: python render.py "$SCRIPT_PATH"
```

### B.2 push 트리거가 항상 샘플만 도는 문제

`push` 이벤트에는 `inputs`가 없어 `inputs.script_path || 'scripts/sample-hometown-tax.json'`이 **항상 샘플**이 된다.
`scripts/2026-mama-dooly.json`을 커밋해도 샘플이 다시 렌더된다는 뜻이다. 고치는 방법(택1):

```yaml
      - name: Resolve script path
        id: pick
        env:
          INPUT_PATH: ${{ inputs.script_path }}
          BEFORE: ${{ github.event.before }}
        run: |
          if [ -n "$INPUT_PATH" ]; then echo "path=$INPUT_PATH" >> "$GITHUB_OUTPUT"; exit 0; fi
          CHANGED=$(git diff --name-only "$BEFORE" "${{ github.sha }}" -- 'scripts/*.json' | tail -1)
          echo "path=${CHANGED:-scripts/sample-hometown-tax.json}" >> "$GITHUB_OUTPUT"

      - name: Render vertical short
        env:
          SCRIPT_PATH: ${{ steps.pick.outputs.path }}
          PEXELS_API_KEY: ${{ secrets.PEXELS_API_KEY }}
        run: |
          echo "렌더 대상: $SCRIPT_PATH"
          python render.py "$SCRIPT_PATH"
```

- `checkout`의 `fetch-depth: 0`이 필요할 수 있다(`github.event.before`와 비교하려면 히스토리).
- 여러 JSON을 한 번에 푸시하면 **마지막 1개만** 렌더된다. 전부 렌더하려면 matrix로 확장한다(별도 작업).

### B.3 `PIXABAY_API_KEY` 전달 (v1.2 — **필수**)

Pixabay를 쓰려면 **시크릿 등록과 이 한 줄이 둘 다** 있어야 한다. 이 파일은 Pickle GitHub App 권한 밖이라 사용자가 직접 넣는다.

```yaml
      - name: Render vertical short
        env:
          SCRIPT_PATH: ${{ inputs.script_path || 'scripts/sample-hometown-tax.json' }}
          PIXABAY_API_KEY: ${{ secrets.PIXABAY_API_KEY }}   # ← 추가 (1순위)
          PEXELS_API_KEY: ${{ secrets.PEXELS_API_KEY }}     # ← 기존 키가 있으면 함께(2순위)
        run: python render.py "$SCRIPT_PATH"
```

- B.2 를 이미 적용했다면 그 블록의 `env:` 에 위 두 줄만 넣으면 된다.
- `bg_provider` 를 대본에서 고정하고 싶으면 `SHORTS_STOCK_PROVIDER` 같은 추가 env 는 만들지 않는다(대본 키로만 제어 — 재현성).
- 확인: 렌더 로그에 `[bg] s1 프로바이더 pixabay (PIXABAY_API_KEY)` 와 `[bg] s1 stock 13.2MB / 1.8s / pixabay:150957` 이 보이면 성공.

## 부록 C. 이 문서 작성 시 실제로 돌려 확인한 값

로컬 환경: `ffmpeg 9.0.2`, `edge-tts 7.4.2`, `Pillow 13.0.0`, `requests 2.34.2`, Python 3.12.
(GitHub `ubuntu-latest`의 ffmpeg는 6.x대이며, 아래 필터는 모두 4.3 이후 안정 필터라 동작에 차이가 없다.)

| 검증 항목 | 명령 요지 | 결과 |
| --- | --- | --- |
| ken_burns 6초 | `zoompan ... d=180:s=1080x1920:fps=30` | **180프레임 / 6.000초 / 1080×1920**, 프레임 0↔179 평균차 19.87(모션 있음) |
| `-loop 1` + `d=180` 함정 | 동일 식 + `-loop 1` | 200프레임 상한에서 6.67초로 폭주 → **정지 입력은 `-loop` 금지** |
| 클립 루프 | `-stream_loop -1 -i 3s.mp4 -t 8` | **8.000초** |
| 무음 컷 | 2-pass `silenceremove + areverse` | 6.000초(앞1.5·음3.0·뒤1.5) → **2.960초** |
| xfade 3장면 | offset 3.0 / 7.0, `-t 12` | **12.000초** (`settb=AVTB` 필수) |
| acrossfade 3장면 | `d=0.3` 체인, `-t 12` | **12.000초** |
| 투명 PNG 오버레이 | 3.3초 배경 + PNG 1프레임 | **3.300초 유지** |
| in-point + 루프 | `-ss 1 -stream_loop -1 -i 3s` 4초 | 초록(0.2s)·파랑(1.2s)·**초록(3.2s)** → 첫 회차만 in-point 적용, 루프는 0초부터 |
| seed 컷 후 루프 | 1~3초 잘라 4초 루프 | 초록·파랑·초록·파랑 → **일관된 in-point** |
| BGM 믹싱 | `aloop + volume=-22dB + amix normalize=0`, `-c:v copy` | **12.000초**, h264 1080×1920 + aac |

### C.1 Pixabay (v1.2, 2026-12-07 실제 호출)

| 검증 항목 | 명령 요지 | 결과 |
| --- | --- | --- |
| 키 유효 | `GET /api/videos/?q=city+night&per_page=3&safesearch=true` | **200**, `totalHits 500`, `X-RateLimit-Limit: 100` |
| 이미지 엔드포인트 | `GET /api/?q=seoul+night&image_type=photo&orientation=vertical` | **200**, 세로 사진만 반환 |
| 세로 렌디션 | `q=vertical+phone` 1번 hit | `large 2160×3840` · `medium 1440×2560` · `small 1080×1920` · `tiny 720×1280` |
| 세로 클립 다운로드 | `small`(1080×1920, 30초) | 11.2MB, h264 **30fps(30000/1001)**, **aac 원음 포함** → `-an` 필수 |
| 파이프라인(세로) | `scale=1080:1920:…:increase,crop=1080:1920,setpts,fps=30` | **4.000초·120프레임·1080×1920** |
| 파이프라인(가로) | `medium` 1920×1080 클립 | **4.000초·1080×1920** |
| `bg_fit: blur` | 가로 1920×1080 | **4.000초·1080×1920** |
| 세로 비율 | `per_page=10` × 6개 쿼리 | 세로 **0~1건** → 가로 크롭이 정상 경로 |
| 렌디션 크기 | 4K 원본 클립들 | `large` 4K **13.2/17.9/20.6/23.5/31.9MB** vs `medium` 7.1~17.3MB → 4K가 40MB 이하인 경우 흔함 |
| 이미지 해상도 | `orientation=vertical` 응답 | `largeImageURL` 긴 변 **1280**, `webformatURL` 640, `fullHDURL`/`imageURL` **null**(권한 미승인) |
| CDN 직접 접근 | `cdn.pixabay.com/..._640.jpg` / `_1280.jpg` | 둘 다 **200** (`_960`/`_1920` 은 403) → 1280 초과 불가 |
| 검색 응답 시간 | `requests.get(..., params=...)` | 0.33초, 다운로드 즉시 시작(CDN) |

## 부록 D. 참고 링크

- **Pixabay API 문서**: https://pixabay.com/api/docs/ (영상 `GET /api/videos/`, 이미지 `GET /api/`, 키는 **쿼리 파라미터**)
- **Pixabay Content License**: https://pixabay.com/service/license-summary/ , 약관 https://pixabay.com/service/terms/
- Pexels API 문서: https://www.pexels.com/api/documentation/ (영상 검색 `GET /v1/videos/search`, 구 경로 `/videos/` 폐기 예정)
- Pexels 라이선스: https://www.pexels.com/license/
- ffmpeg `zoompan`: https://ffmpeg.org/ffmpeg-filters.html#zoompan
- ffmpeg `xfade` / `acrossfade`: https://ffmpeg.org/ffmpeg-filters.html#xfade , https://ffmpeg.org/ffmpeg-filters.html#acrossfade
- ffmpeg `silenceremove`: https://ffmpeg.org/ffmpeg-filters.html#silenceremove

## 부록 E. v1.1 구현 반영 변경점

| 위치 | v1.0 | v1.1 (구현) | 이유 |
| --- | --- | --- | --- |
| §3.1 V2 판정 | bg_type/bg_query/bg_image | + `bg_video_url` | URL만 고정한 장면도 실사 배경이어야 함 |
| §4.3.2 가로 재검색 | height ≥ 1280 | 재검색은 height ≥ 1080 | 가로 소스는 대부분 1920×1080이라 1280 조건이면 재검색이 무의미 |
| §4.3.4 배속 | `fps=30,setpts` | `setpts,fps=30` | 배속 후 30fps 격자 유지 |
| §4.4 이미지 채우기 | — | `place_cover()`로 9:16 채움, `bg_fit` 적용 | 가로 이미지 대응 |
| §4.5 오버레이 | 투명 RGBA에 직접 그리기 | 검정/흰 2회 그리기 → 프리멀티플라이드 RGBA | 반투명 요소가 실사 위에서 어두워지는 문제 |
| §4.7 마지막 클립 | sec+T | sec | 어차피 `-t sum(sec)`로 잘림 |
| §4.7 오디오 | acrossfade | 클립별 `atrim=0:sec` + concat | 다음 장면 첫 음절 페이드 손실 방지 |
| §4.8 BGM 입력 | joined.mp4 + voice.m4a + bgm | joined.mp4 + bgm | 음성은 joined 오디오 그대로 |
| §10.1 테스트 이미지 | `assets/test/` | `tests/fixtures/assets/` | 테스트 자산을 테스트 폴더에 모음 |

## 부록 F. v1.2 변경점 (Pixabay 프로바이더)

| 위치 | v1.1 | v1.2 | 이유 |
| --- | --- | --- | --- |
| 프로바이더 | Pexels 전용 | **Pixabay 1순위 + Pexels 2순위**, `bg_provider` 로 고정 가능 | Pexels 신규 키 발급 중단(2026-12) |
| 렌디션 선택 | `medium`/`small` 고정 | **`large`(4K)도 후보**, "크롭 후 1080×1920 이 나오는가" 로 결정 | 가로 1080p 크롭은 1.78배 확대(흐림), 가로 4K 크롭은 축소(선명). 측정: 4K `large` 가 13~32MB 로 40MB 안에 드는 경우가 흔함 |
| 세로 선택 | Pexels `orientation=portrait` | **클라이언트 정렬**(Pixabay 영상 API 에 orientation 없음) | 문서 확인 + 측정(세로 0~1/10건) |
| 이미지 | `bg_image` 고정/URL만 | **`bg_image_query` 로 Pixabay Images 검색** | 영상 실패 시 폴백 수준을 solid 보다 한 단계 높임 |
| 폴백 체인 | stock → ken_burns → solid | stock(Pixabay→Pexels) → 이미지 검색 ken_burns → solid | 동일 원칙, 단계만 하나 늘어남 |
| 보안 | 키 헤더 방식 | **키 쿼리 파라미터 + 예외 메시지 미기록** | `requests` 예외에는 키가 든 URL 이 포함된다. 공개 저장소 로그 노출 방지 |
| 캐시 | 다운로드만 | + **검색 응답 캐시**(`build/_pixabay`) | Pixabay 문서의 “결과 24시간 캐시” 요구 |
| 테스트 | 픽스처 8개 | + `v2-pixabay.json`, `v2-pixabay-image.json`, 키 노출 검사 | 네트워크 경로도 회귀 가능하게 |
| 워크플로 | 부록 B.1/B.2 | + **B.3 `PIXABAY_API_KEY` env** | Secret 만으로는 키가 전달되지 않음(§1.4) |

### F.2 구현하면서 정한 것 (v1.2 구현 커밋)

| 위치 | 스펙 초안 | 구현 | 이유 |
| --- | --- | --- | --- |
| §3.2/§3.4 `bg_type` 생략 | `bg_image` → ken_burns | `bg_image` **또는 `bg_image_query`** → ken_burns | `bg_image_query` 만 있는 장면도 V2 로 판정되므로 solid 로 떨어지면 키가 무의미 |
| §5 `fetch_pixabay_image` | `-> Path` | `-> (Path, credit)` | meta.txt 에 `Pixabay · 촬영자 · URL` 을 남기려면 hit 정보가 필요 |
| §4.10.7 429/401/400 | 그 호출만 폴백 | **job 전체에서 Pixabay 호출 중단** | 영상 429 후 이미지 폴백 검색까지 또 429 를 받는 낭비 방지(쿼터 보호) |
| §4.10.5 이미지 검색 | — | `bg_provider` 와 무관하게 `PIXABAY_API_KEY` 가 있으면 동작 | 이미지 소스는 Pixabay 하나뿐(Pexels 이미지 API 미사용) |
| `--no-stock` | — | 도움말을 "Pixabay/Pexels 실사 배경·이미지 검색"으로 | §10.4 와 일치 |

### F.1 이번 문서에서 하지 않은 것 (다음 단계)

- `render.py` 수정 — 이 커밋은 **문서만** 바꾼다. 구현은 클로드 코드가 §11 9단계로 진행한다.
- `README.md`·`CLAUDE.md` 키 표 — 구현 커밋에서 함께 갱신한다(`CLAUDE.md` §3 “스펙과 코드가 어긋나지 않게”).
- `.github/workflows/` 수정 — Pickle GitHub App 권한 밖. 부록 B.3 을 사용자가 직접.
- Pexels 이미지 API — 쓰지 않는다(영상만 2순위).
- Pixabay 음악 API — 범위 밖(BGM 은 저장소 파일만, §3.1 `bgm`).
