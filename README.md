# 🎬 shorts-factory

> **⚠️ 지금 상태(2026-12-06):** 렌더링 코드·대본·README 는 모두 올라와 있고, 로컬에서 `dist/sample-hometown-tax.mp4` 를 뽑아 검증까지 마쳤습니다.
> 다만 Pickle GitHub 연결에 **`workflows` 권한이 없어** `.github/workflows/render-shorts.yml` 푸시가 GitHub 에서 거절되었습니다.
> 그래서 워크플로 파일은 **`ci/render-shorts.yml`** 에 그대로 보관해 두었습니다.
> GitHub → Settings → Applications → Pickle → Configure 에서 **Actions/Workflows 권한을 허용**한 뒤, 아래 한 줄로 옮기면 자동 렌더링이 켜집니다.
>
> ```bash
> mkdir -p .github/workflows && git mv ci/render-shorts.yml .github/workflows/render-shorts.yml && git commit -m "ci: enable shorts render workflow" && git push
> ```

대본 JSON 하나만 올리면 **9:16 세로 쇼츠(1080×1920 MP4)** 를 GitHub Actions 클라우드에서 무료로 자동 렌더링하는 파이프라인입니다.
휴대폰·PC 어디서든 GitHub 앱이나 웹에서 JSON 파일을 고치면 영상이 만들어집니다. 설치할 것도, 켜 둘 PC도 필요 없습니다.

- 음성: **edge-tts** (한국어 남성 `ko-KR-InJoonNeural` 기본)
- 화면: **Pillow** 로 다크네이비·에메랄드 그라데이션 카드 + 상단 진행 바 + 배지 + 큰 제목 + 보조 문구 + 하단 자막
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
| `scenes[]` | 장면 목록. 각 장면 길이는 `narration` 음성 길이 + 0.35초로 자동 결정 |
| `scenes[].badge` | 상단 작은 알약 배지 (예: `2026 개정`) |
| `scenes[].headline` | 큰 굵은 제목 |
| `scenes[].subtext` | 제목 아래 보조 문구 |
| `scenes[].narration` | 음성 대본 = 하단 자막 |

> 팁
> - 숫자는 TTS가 읽는 대로 풀어 쓰세요. `14.4만` → `14만 4천`, `44%` → `44퍼센트`.
> - 제목은 3줄, 보조 문구는 2줄, 자막은 4줄을 넘으면 글씨가 자동으로 작아집니다. 너무 길면 미리 줄여 주세요.
> - 장면 4~6개면 30~50초 정도의 쇼츠가 됩니다.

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

---

## 5. 문제가 생기면

| 증상 | 원인 / 해결 |
| --- | --- |
| Actions 실패, `edge-tts` 오류 | MS 음성 서버 일시 오류. Actions 에서 **Re-run jobs** |
| 한글이 네모(□)로 나옴 | `fonts-noto-cjk` 설치 단계가 빠졌는지 확인 |
| 자막이 화면 밖으로 잘림 | `narration` 이 너무 김. 문장을 나누거나 장면을 추가 |
| 워크플로가 안 돌아감 | 커밋 경로가 `scripts/*.json` 인지, `main` 브랜치인지 확인 |

---

## 구조

```
render.py                          # 렌더링 본체
scripts/sample-hometown-tax.json   # 2026 고향사랑기부 20만 원 4장면 샘플
.github/workflows/render-shorts.yml
requirements.txt
dist/                              # 결과물 (git 제외)
build/                             # 중간 산출물 (git 제외)
```
