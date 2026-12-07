# tests — V1 회귀 · V2 폴백 확인

`UPGRADE_SPEC.md` §10 의 테스트를 손으로 돌리는 방법입니다. 픽스처는 `scripts/` 밖에 두어
워크플로 push 트리거(`scripts/*.json`)가 테스트 커밋마다 렌더를 돌리지 않게 합니다.

## 픽스처

| 파일 | 내용 | 합격 조건 |
| --- | --- | --- |
| `fixtures/v1-copy.json` | `scripts/sample-hometown-tax.json` 사본(bg 키 없음, slug만 다름) | 샘플과 SSIM ≥ 0.999 · 프레임 수 동일 |
| `fixtures/v2-none.json` | V2 최상위 키(transition·trim_silence·bgm 등)만 있고 장면 bg 키 없음 | V1 경로 → 샘플과 동일 |
| `fixtures/v2-kenburns.json` | 세로 이미지 줌인 + 가로 이미지 `blur` 채우기·`pan_left` | 2장면 렌더, 배경이 움직임 |
| `fixtures/v2-bgm.json` | `v2-kenburns` + `bgm` | 음성 구간 RMS 차 ≤ 1dB, 무음 구간에 BGM |
| `fixtures/v2-stock.json` | `bg_query` 2장면 (Pexels 키·네트워크 필요) | 실사 배경, 1080×1920·30fps, 총 길이 = 장면 합 ±0.1초 |
| `fixtures/v2-pixabay.json` | `bg_query` 만 있는 2장면 (Pixabay 키·네트워크 필요) | `[bg] sN stock … pixabay:<id>`, 실사 배경, 1080×1920·30fps, meta.txt 에 `Pixabay · …` 와 `'영상: Pixabay'` |
| `fixtures/v2-pixabay-image.json` | `bg_type: ken_burns` + `bg_image_query` 1장면 | `이미지 검색 '…' → pixabay:<id>` 로그, `backgrounds: ["ken_burns"]` |
| `fixtures/v2-mixed.json` | solid / ken_burns / stock(+이미지 폴백) / 엉터리 검색어 | 키 없이도 종료코드 0, 4장면 모두 렌더 |
| `fixtures/assets/` | 테스트 이미지 2장(직접 생성), 8초 사인파 BGM(직접 생성) | — |

## 명령

```bash
python3 -m py_compile render.py

# 1) V1 회귀 — 변경 전 커밋에서 기준 영상을 먼저 만든다
git stash; python3 render.py scripts/sample-hometown-tax.json; cp dist/sample-hometown-tax.mp4 /tmp/base.mp4; git stash pop
python3 render.py scripts/sample-hometown-tax.json
ffmpeg -i /tmp/base.mp4 -i dist/sample-hometown-tax.mp4 -lavfi ssim -f null - 2>&1 | grep -o 'All:[0-9.]*'   # 0.999 이상
python3 render.py tests/fixtures/v1-copy.json     # 위와 같은 방법으로 /tmp/base.mp4 와 비교
python3 render.py tests/fixtures/v2-none.json     # 〃

# 2) V2, 네트워크 없이 (폴백 경로)
SHORTS_NO_STOCK=1 python3 render.py tests/fixtures/v2-mixed.json

# 3) V2 이미지 모션 · BGM
python3 render.py tests/fixtures/v2-kenburns.json
python3 render.py tests/fixtures/v2-bgm.json
ffmpeg -ss 0.5 -t 1 -i dist/v2-bgm.mp4 -vn -af astats=measure_perchannel=none -f null - 2>&1 | grep 'RMS level'

# 4) V2 실사 배경
PEXELS_API_KEY=발급키 python3 render.py tests/fixtures/v2-stock.json

# 4-1) Pixabay (1순위) · 이미지 검색 · 오프라인 재현(네트워크 요청 0회)
PIXABAY_API_KEY=발급키 python3 render.py tests/fixtures/v2-pixabay.json
PIXABAY_API_KEY=발급키 python3 render.py tests/fixtures/v2-pixabay-image.json
SHORTS_NO_STOCK=1 PIXABAY_API_KEY=발급키 python3 render.py tests/fixtures/v2-pixabay.json   # 전 장면 solid
# 키 노출 검사(0 이어야 함): 로그·meta·build 캐시 어디에도 키가 없어야 한다
grep -rc "$PIXABAY_API_KEY" dist/ build/_pixabay/ | grep -v ':0$' || echo OK

# 5) 산출물 규격 · 프레임 수
ffprobe -v error -count_frames -select_streams v:0 \
  -show_entries stream=width,height,r_frame_rate,codec_name,nb_read_frames \
  -show_entries format=duration -of default=noprint_wrappers=1 dist/v2-stock.mp4
```

> edge-tts 음성은 매 실행 같은 결과가 나오지만, 서버 쪽 음성 모델이 바뀌면 길이가 달라질 수 있습니다.
> 기준 영상과 비교 영상은 **같은 날 연달아** 만드세요.
