# CLAUDE.md — shorts-factory

이 파일은 클로드 코드가 이 저장소에서 작업할 때 지키는 규칙이다.
**사용자에게 보이는 문서·커밋 메시지·보고는 한국어로 쓴다.**

## 1. 이 저장소가 하는 일

대본 JSON 하나(`scripts/{slug}.json`)를 넣으면 **9:16 세로 쇼츠(1080×1920 MP4)** 를 만든다.

```
scripts/{slug}.json
  → edge-tts 한국어 음성
  → Pillow 카드/텍스트 레이어
  → ffmpeg 클립 조립 + 이어붙이기
  → dist/{slug}.mp4 + dist/{slug}-meta.txt
```

- 실행 장소: **GitHub Actions** (`ubuntu-latest`). PC를 켜 둘 필요가 없다.
- 비용: **0원**. 무료 도구만 쓴다 — edge-tts, Pillow, ffmpeg, Pixabay API·Pexels API(무료).
- 사용자: 정진석(@rejoice0809). 휴대폰에서 주제만 말하면 대본 작성 → 커밋 → 렌더 → 아티팩트 전달까지 자동으로 흐르게 하는 것이 목적이다.

## 2. 지금 상태 (2026-12-07)

| 항목 | 상태 |
| --- | --- |
| 기본 파이프라인 | 동작. `#47665300345` 실행 1분 28초 성공 |
| 대본 | `scripts/` 3개 (`sample-hometown-tax`, `2026-youtube-korea-end`, `2026-mama-dooly`) |
| 배경 | V1 단색 카드 + V2 `stock_video`(Pixabay 1순위 · Pexels 2순위) · `ken_burns`(+Pixabay 이미지 검색) · `solid` (UPGRADE_SPEC v1.2 구현 완료) |
| 전환·음성 | V2 대본만 xfade 0.3초 · 무음 컷 · 선택 BGM. V1 대본은 이전과 바이트 단위로 같은 결과 |
| 테스트 | `tests/README.md` (V1 회귀 SSIM, V2 폴백·Pixabay 픽스처) |
| API 키 | `PIXABAY_API_KEY`(1순위, 영상+이미지) · `PEXELS_API_KEY`(2순위, 영상). 대본 `bg_provider` 로 고정 가능 |
| 사용자 할 일 | `PIXABAY_API_KEY` Secret 등록 + 워크플로 env 한 줄(스펙 부록 B.3) |

## 3. 최우선 문서: `UPGRADE_SPEC.md`

이 저장소에서 새 기능을 만들 때는 **`UPGRADE_SPEC.md`가 1순위 설계서**다.

- 스펙과 이 파일이 충돌하면 **스펙이 이긴다**(단, §4의 "절대 규칙"은 스펙보다 우선).
- 스펙 §11의 8단계 커밋 순서대로 진행한다. 단계마다 렌더가 성공해야 한다.
- 구현 중 스펙과 다르게 갈 수밖에 없으면 **스펙을 먼저 고치고** 코드를 고친다. 스펙과 코드가 어긋난 채 끝내지 않는다.
- 스펙 부록 C에 이미 검증된 ffmpeg 수치가 있다. 같은 문제를 다시 조사하지 말고 그 값을 쓴다.

## 4. 절대 규칙 (깨면 안 되는 것)

1. **하위 호환 100%** — 기존 `scripts/*.json` 3개는 **파일을 고치지 않고** 지금과 같은 영상이 나와야 한다.
   - `PAD_SEC`(0.35), `draw_frame()` 시그니처, `build_clip()` 동작, `concat()` copy 경로는 V1용으로 **그대로 둔다**.
   - 전환·무음컷은 "V2 대본"(bg 키가 있는 대본)에서만 기본 ON. V1에서 기본 ON으로 바꾸지 않는다.
2. **0원 원칙** — 유료 API, 유료 스톡, 영상 생성 AI, 크레딧 소모 도구를 추가하지 않는다.
3. **`scripts/*.json` 내용 수정 금지** — 대본은 사람이 쓴 콘텐츠다. 대본을 바꿔야 하면 사용자에게 묻는다.
4. **`.github/workflows/` 수정 금지** — Pickle GitHub App에는 `workflows` 권한이 없다. 필요한 변경은
   사용자가 GitHub 웹에서 직접 한다. 클로드 코드가 권한을 가지고 있더라도 **먼저 물어본다**.
5. **`build/`, `dist/`, `__pycache__/` 커밋 금지** (`.gitignore`에 있음). 결과물은 아티팩트로만 전달.
6. **시크릿 하드코딩 금지** — `PIXABAY_API_KEY`·`PEXELS_API_KEY` 등은 `os.environ`으로만 읽는다. 로그에 값을 찍지 않는다.
7. **배경 때문에 렌더가 실패하면 안 된다** — 네트워크·API·이미지 실패는 전부 폴백(ken_burns→solid)으로 흡수하고
   로그 한 줄만 남긴다. 종료시키는 것은 대본 오류·폰트 없음·TTS 실패뿐이다.
8. **대본 JSON에 없는 값을 추측해서 채우지 않는다** — 필드가 없으면 문서화된 기본값을 쓴다.

## 5. 실행 환경

| 도구 | 버전·비고 |
| --- | --- |
| Python | 3.12 (Actions `setup-python@v5`) |
| ffmpeg / ffprobe | Actions 러너의 apt 패키지(6.x대). 모든 필터는 4.3+ 안정 필터만 사용 |
| edge-tts | `>=7.0.0` — `rate`/`pitch`에 **빈 문자열을 넘기면 거부**한다. 값이 있을 때만 kwargs로 전달 |
| Pillow | `>=10.0.0` |
| requests | `>=2.31.0` (V2에서 추가) |
| 한글 폰트 | `fonts-noto-cjk` (Actions에서 apt 설치). 로컬은 `SHORTS_FONT` 또는 `--font` |

로컬 준비:

```bash
sudo apt-get install -y ffmpeg fonts-noto-cjk   # macOS: brew install ffmpeg
pip install -r requirements.txt
```

## 6. 자주 쓰는 명령

```bash
# 렌더
python3 render.py scripts/2026-mama-dooly.json
python3 render.py scripts/2026-mama-dooly.json --no-build-clean     # 중간 산출물 유지
SHORTS_NO_STOCK=1 python3 render.py tests/fixtures/v2-mixed.json    # 네트워크 없이 폴백 경로

# 문법 검사
python3 -m py_compile render.py

# 결과 규격 확인
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,codec_name \
  -show_entries format=duration -of default=noprint_wrappers=1 dist/{slug}.mp4

# V1 회귀 검증 (변경 전 영상을 /tmp/base.mp4 로 보관)
ffmpeg -i /tmp/base.mp4 -i dist/sample-hometown-tax.mp4 -lavfi ssim -f null -   # All:0.999 이상

# GitHub Actions 상태
gh run list -R rejoice0809/shorts-factory --limit 5
gh run view <run-id> -R rejoice0809/shorts-factory --log-failed

# 아티팩트 내려받기
gh run download <run-id> -R rejoice0809/shorts-factory -D downloads/ci-render
```

## 7. 코드 규칙

- **`render.py` 단일 파일 유지.** 모듈을 쪼개지 않는다(사용자가 파일 하나만 열어 고칠 수 있어야 한다).
  새 섹션은 기존 구분선 주석(`# ------- 제목`) 스타일을 따른다.
- 표준 라이브러리 + `edge-tts` + `Pillow` + `requests` 만 쓴다. 그 이상은 사용자에게 먼저 묻는다.
- 모든 외부 호출(ffmpeg, HTTP)은 `run()` 또는 명시적 try로 감싸고, 실패 시 **폴백 또는 명확한 한국어 메시지**.
- 상수는 파일 상단에 모은다: `W, H, FPS, PAD_SEC`, 스크림 `SCRIM_*`, BGM `BGM_*`.
- 렌더 진행 로그는 `[render]`, 배경은 `[bg]`, 음성은 `[tts]`, BGM은 `[bgm]` 접두어를 쓴다.
- `main()` 마지막의 **JSON 한 줄 출력 형식은 계약**이다(자동화가 파싱). 필드 추가는 되지만 삭제·개명은 안 된다.
- 타입 힌트와 `from __future__ import annotations` 유지. f-string 우선.

## 8. 대본(JSON)을 새로 만들 때

- `scripts/`에만 만든다. 파일명은 영어 소문자·하이픈, `slug`와 동일하게.
- 5~6장면이면 40~55초가 된다. 목표 45초.
- 숫자는 TTS가 읽는 대로 풀어 쓴다: `14.4만` → `14만 4천`, `44%` → `44퍼센트`.
- 제목 3줄 / 보조문구 2줄 / 자막 4줄을 넘기지 않는다(넘으면 글씨가 작아진다).
- V2 배경을 쓸 때 `bg_query`는 **영문**으로 쓴다(Pexels 검색 품질). 예: `tax form calculator desk`.
- 장면마다 다른 배경을 쓰되, 같은 클립이 반복되지 않게 `bg_query`를 구체적으로 나눈다.

## 9. 커밋·푸시

- 메시지: `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:` + **한국어 요약**
  (예: `feat: Pexels 실사 영상 배경(stock_video) 지원`)
- 한 커밋 = 한 단계. `render.py` 수정과 문서 수정은 되도록 분리한다.
- 푸시 후 `gh run list`로 워크플로가 실제로 돌았는지 확인한다. **"푸시했다"는 "렌더됐다"가 아니다.**
- 워크플로가 돌지 않았다면 부록 B(스펙)의 push 트리거 문제일 수 있다.

## 10. 작업 보고 형식

끝나면 다음을 남긴다.

1. 무엇을 바꿨는지 (파일 · 함수 · 커밋 해시)
2. 검증 결과: 렌더 성공 여부, `ffprobe` 값(길이·해상도·fps), V1 회귀 SSIM
3. 실패·미검증 항목과 그 이유
4. 사용자가 해야 할 일(예: GitHub Secret 등록, 워크플로 수정)

## 11. 알려진 함정

| 함정 | 대응 |
| --- | --- |
| `-loop 1 -i image` + `zoompan d>1` | 출력이 무한정 늘어난다. 정지 이미지는 `-loop` 없이 `d=프레임수` |
| `zoompan` 떨림 | 2160×3840으로 선확대 후 1080×1920 출력 |
| `xfade` timebase 불일치 | 각 입력에 `settb=AVTB` |
| `xfade` offset | `offset[i] = sum(sec[0..i])`, 클립은 `sec+T`초로 만든 뒤 `-t sum(sec)` |
| `silenceremove stop_periods=-1` | 문장 사이 호흡까지 잘린다. `areverse` 2-pass로 앞뒤만 |
| Pexels `quality: "hls"` 항목 | `width/height`가 `null`. 반드시 제외 |
| Pexels 구 경로 `/videos/search` | `/v1/videos/search`로 쓴다(구 경로 폐기 예정) |
| edge-tts `rate=""` | `Invalid rate ''` 오류. 값이 있을 때만 전달 |
| push 트리거가 항상 샘플 렌더 | `inputs`가 없어서. 스펙 부록 B 참고(워크플로는 사용자가 수정) |
| concat `-c copy` 길이 불일치 | 현재 코드가 자동 재인코딩한다. 전환 경로에도 같은 검증을 넣는다 |
