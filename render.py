#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
shorts-factory — 대본 JSON 하나로 9:16 세로 쇼츠(1080x1920 MP4)를 만든다.

사용법:
    python render.py scripts/sample-hometown-tax.json

동작:
    1) 각 장면(scene)의 narration 을 edge-tts 로 음성(.mp3)으로 만들고 ffprobe 로 길이 측정
    2) Pillow 로 1080x1920 다크네이비·에메랄드 그라데이션 카드(진행 바·배지·제목·보조문구·자막) 렌더링
    3) ffmpeg 로 장면별 영상 클립을 만들어 이어 붙이고 dist/{slug}.mp4 + dist/{slug}-meta.txt 생성

필요: python3, ffmpeg/ffprobe, pip install -r requirements.txt
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------- 기본 설정
W, H = 1080, 1920          # 세로 9:16
FPS = 30
PAD_SEC = 0.35             # 내레이션 뒤 여백 (V1 전용, 바꾸지 않는다)
ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
CACHE = BUILD / "_stock"   # 다운로드 캐시 (build/ 는 .gitignore 대상)

NAVY = (9, 17, 33)         # 배경 위쪽
EMERALD = (4, 46, 39)      # 배경 아래쪽
MINT = (52, 211, 153)
MINT_SOFT = (167, 243, 208)
WHITE = (240, 250, 248)
SUB = (150, 196, 183)
CAPTION = (232, 246, 241)

# V2 대본 기본값 (UPGRADE_SPEC §3.1). V1 대본에는 적용하지 않는다.
V2_PAD_SEC = 0.25          # 무음 컷 이후 장면 끝 여백
TRANSITION_SEC = 0.3       # xfade 길이
SILENCE_DB = -45           # 무음 판정 임계값(dB)
MIN_TRIMMED_SEC = 0.3      # 무음 컷 결과가 이보다 짧으면 원본 사용

# 실사 배경 위 가독성 스크림 (UPGRADE_SPEC §4.5)
SCRIM_BASE = 0.45          # 전면 검정 알파
SCRIM_TOP = 0.15           # 상단 0~420px 추가 알파(위로 갈수록 진함)
SCRIM_BOTTOM = 0.30        # 하단 1350~1920px 추가 알파(아래로 갈수록 진함)
SCRIM_MAX = 0.8
PEXELS_SEARCH = "https://api.pexels.com/v1/videos/search"   # 구 경로 /videos/ 는 폐기 예정
STOCK_MAX_MB = 40          # 실사 클립 1개 다운로드 상한
STOCK_SEED_SEC = 4         # bg_start 가 있을 때 잘라 둘 seed 길이
KB_ZOOM = 0.15             # ken_burns 줌 변화량
KB_PAN_ZOOM = 1.12         # ken_burns 패닝 시 고정 줌
# Pixabay (UPGRADE_SPEC §4.10) — 키는 쿼리 파라미터 key 로만 넘긴다(URL 직접 조립 금지)
PIXABAY_VIDEOS = "https://pixabay.com/api/videos/"
PIXABAY_IMAGES = "https://pixabay.com/api/"
PIXABAY_CACHE = BUILD / "_pixabay"   # 검색 응답 캐시(job 단위, build/ 는 커밋되지 않음)
PROVIDER_KEYS = {"pixabay": "PIXABAY_API_KEY", "pexels": "PEXELS_API_KEY"}
_PIXABAY_BLOCKED: list[int] = []   # 400/401/403/429 를 한 번 받으면 이 job 에서는 더 호출하지 않는다(쿼터 보호)

# BGM (UPGRADE_SPEC §4.8)
BGM_VOLUME_DB = -22.0      # 음성 대비 BGM 볼륨
BGM_FADE_IN = 1.0
BGM_FADE_OUT = 1.5

# 장면에 이 키 중 하나라도 있으면 "V2 대본"으로 본다 (UPGRADE_SPEC §3.1).
BG_SCENE_KEYS = ("bg_type", "bg_query", "bg_image", "bg_video_url", "bg_image_query", "bg_pixabay_id")

# fonts-noto-cjk(Ubuntu) / 로컬 설치본 / 저장소 동봉 폰트 순으로 찾는다.
FONT_CANDIDATES = [
    os.environ.get("SHORTS_FONT", ""),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Bold.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansKR-Bold.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJKkr-Bold.otf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "C:/Windows/Fonts/malgunbd.ttf",
]


# ---------------------------------------------------------------- 유틸
def log(msg: str, tag: str = "render") -> None:
    print(f"[{tag}] {msg}", flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def find_font() -> str:
    for cand in FONT_CANDIDATES:
        if cand and Path(cand).is_file():
            return cand
    for pattern in ("assets/fonts/*.ttf", "assets/fonts/*.otf", "assets/fonts/*.ttc"):
        hits = sorted(glob.glob(str(ROOT / pattern)))
        if hits:
            return hits[0]
    raise SystemExit(
        "한글 폰트를 찾지 못했습니다. `sudo apt-get install -y fonts-noto-cjk` 로 설치하거나 "
        "SHORTS_FONT 환경변수로 폰트 경로를 지정하세요."
    )


FONT_PATH: str | None = None
_font_cache: dict[int, ImageFont.FreeTypeFont] = {}


def font(size: int) -> ImageFont.FreeTypeFont:
    global FONT_PATH
    if FONT_PATH is None:
        FONT_PATH = find_font()
    size = max(10, int(size))
    if size not in _font_cache:
        try:
            _font_cache[size] = ImageFont.truetype(FONT_PATH, size, index=0)
        except OSError:
            _font_cache[size] = ImageFont.truetype(FONT_PATH, size)
    return _font_cache[size]


def text_w(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont) -> float:
    return draw.textlength(text, font=f)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """한글 위주 자동 줄바꿈. 공백이 있으면 공백에서, 없으면 글자 단위로 끊는다."""
    out: list[str] = []
    for para in str(text).replace("\r", "").split("\n"):
        para = para.strip()
        if not para:
            out.append("")
            continue
        cur = ""
        for ch in para:
            trial = cur + ch
            if text_w(draw, trial, f) <= max_w:
                cur = trial
                continue
            cut = cur.rfind(" ")
            if cut > max(0, len(cur) // 2):
                out.append(cur[:cut].rstrip())
                cur = (cur[cut + 1:] + ch).lstrip()
            else:
                out.append(cur.rstrip())
                cur = ch
        if cur:
            out.append(cur.rstrip())
    return out or [""]


def fit_block(draw, text, max_w, max_lines, max_size, min_size, gap=0.16, keep_breaks=True):
    """주어진 폭/줄 수에 맞는 가장 큰 폰트 크기로 줄바꿈 결과를 돌려준다.

    keep_breaks=True 이면 대본에 쓴 \\n 줄바꿈이 그대로 한 줄로 유지되는 크기를 먼저 찾는다.
    (예: '아직도 10만 원만' 이 '아직도 10만' / '원만' 으로 쪼개지지 않게)
    """
    paras = [p.strip() for p in str(text).replace("\r", "").split("\n")]

    def layout(size: int, strict: bool):
        f = font(size)
        lines: list[str] = []
        for p in paras:
            if not p:
                lines.append("")
                continue
            got = wrap(draw, p, f, max_w)
            if strict and len(got) > 1:
                return None
            lines.extend(got)
        return f, lines

    for strict in ((True, False) if keep_breaks else (False,)):
        size = max_size
        while size >= min_size:
            got = layout(size, strict)
            if got and len(got[1]) <= max_lines:
                return size, got[0], got[1]
            size -= 4
    f = font(min_size)
    lines: list[str] = []
    for p in paras:
        lines.extend(wrap(draw, p, f, max_w) if p else [""])
    return min_size, f, lines


def line_h(f: ImageFont.FreeTypeFont, gap: float = 0.16) -> int:
    box = f.getbbox("한글가Ag")
    return int((box[3] - box[1]) * (1 + gap))


# ---------------------------------------------------------------- 배경
def _vgrad(top: tuple, bottom: tuple) -> Image.Image:
    strip = Image.new("RGB", (1, H))
    px = strip.load()
    for y in range(H):
        t = y / (H - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((W, H), Image.BILINEAR)


def make_background() -> Image.Image:
    bg = _vgrad(NAVY, EMERALD).convert("RGBA")

    def glow(cx, cy, rx, ry, color, alpha) -> Image.Image:
        """캔버스 전체 크기 마스크로 만들어 가장자리에 하드 컷이 생기지 않게 한다."""
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=alpha)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=int(max(rx, ry) * 0.5)))
        layer = Image.new("RGBA", (W, H), tuple(color) + (0,))
        layer.putalpha(mask)
        return layer

    bg.alpha_composite(glow(980, 240, 640, 540, MINT, 78))
    bg.alpha_composite(glow(60, 1520, 560, 500, (16, 185, 129), 62))
    bg.alpha_composite(glow(760, 1180, 660, 420, (5, 150, 105), 40))

    # 아주 옅은 격자
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 90):
        gd.line([(x, 0), (x, H)], fill=(255, 255, 255, 7), width=1)
    for y in range(0, H, 90):
        gd.line([(0, y), (W, y)], fill=(255, 255, 255, 7), width=1)
    bg.alpha_composite(grid)

    # 위·아래 비네트 (부드러운 세로 그라데이션)
    ve = Image.new("L", (1, H), 0)
    vp = ve.load()
    top_ramp, bottom_ramp = 460, 420
    for y in range(H):
        a = 0.0
        if y < top_ramp:
            a = 95 * (1 - y / top_ramp) ** 1.6
        if y > H - bottom_ramp:
            a = max(a, 120 * ((y - (H - bottom_ramp)) / bottom_ramp) ** 1.5)
        vp[0, y] = int(a)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade.putalpha(ve.resize((W, H)))
    bg.alpha_composite(shade)
    return bg


def scrim_layer(alpha: float) -> Image.Image:
    """실사 배경 위에 깔 검정 스크림(RGBA). 전면 alpha + 상단·하단 추가 그라데이션."""
    alpha = min(SCRIM_MAX, max(0.0, alpha))
    img = Image.new("RGBA", (W, H), (0, 0, 0, int(round(255 * alpha))))
    mask = Image.new("L", (1, H), 0)
    mp = mask.load()
    top, b0 = 420, 1350
    for y in range(H):
        a = 0.0
        if y < top:
            a = SCRIM_TOP * (1 - y / top)
        if y >= b0:
            a = max(a, SCRIM_BOTTOM * (y - b0) / (H - 1 - b0))
        mp[0, y] = int(round(255 * a))
    extra = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    extra.putalpha(mask.resize((W, H)))
    img.alpha_composite(extra)
    return img


def place_cover(img: Image.Image, w: int, h: int, fit: str = "crop") -> Image.Image:
    """임의 비율 이미지를 w×h 로 채운다. crop=가운데 잘라 채우기, blur=흐린 배경 위에 원본 전체."""
    img = img.convert("RGB")
    scale = max(w / img.width, h / img.height)
    cover = img.resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))), Image.LANCZOS)
    left, top = (cover.width - w) // 2, (cover.height - h) // 2
    cover = cover.crop((left, top, left + w, top + h))
    if fit != "blur":
        return cover
    cover = cover.filter(ImageFilter.GaussianBlur(radius=max(8, w // 40)))
    fs = min(w / img.width, h / img.height)
    fg = img.resize((max(1, round(img.width * fs)), max(1, round(img.height * fs))), Image.LANCZOS)
    cover.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return cover


@dataclass
class BgPlan:
    kind: str                   # "solid" | "ken_burns" | "stock_video"
    image: Path | None = None   # ken_burns / 폴백 이미지
    video: Path | None = None   # stock_video (다운로드 완료된 로컬 파일)
    zoom: str = "in"
    speed: float = 1.0
    start: float = 0.0
    fit: str = "crop"
    credit: str = ""            # meta.txt 에 남길 출처 문구


SOLID_CREDIT = "단색 카드"
BG_TYPES = ("stock_video", "ken_burns", "solid")
BG_ZOOMS = ("in", "out", "pan_left", "pan_right")


def _bg_kind(scene: dict, idx: int) -> str:
    """bg_type 이 없으면 키로 추정한다 (UPGRADE_SPEC §3.2·§3.4)."""
    kind = str(scene.get("bg_type") or "").strip().lower()
    if kind in BG_TYPES:
        return kind
    if kind:
        log(f"s{idx} 알 수 없는 bg_type '{kind}' → 다른 bg 키로 판단", "bg")
    if scene.get("bg_video_url") or scene.get("bg_query"):
        return "stock_video"
    if scene.get("bg_image") or scene.get("bg_image_query"):
        return "ken_burns"
    return "solid"


def _is_url(ref: str) -> bool:
    return ref.lower().startswith(("https://", "http://"))


def repo_path(ref: str) -> Path | None:
    """저장소 상대 경로만 허용한다(절대경로·저장소 밖으로 나가는 '..' 거부)."""
    p = Path(ref)
    if p.is_absolute() or ".." in p.parts:
        return None
    full = (ROOT / p).resolve()
    try:
        full.relative_to(ROOT)
    except ValueError:
        return None
    return full


def download(url: str, dest: Path, max_mb: int = 40, idx: int = 0) -> bool:
    """URL 을 dest 로 내려받는다. 캐시(build/_stock) 히트 시 복사만 한다. 실패하면 False(예외 없음)."""
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    cached = CACHE / f"{key}{dest.suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if cached.is_file() and cached.stat().st_size > 0:
        shutil.copyfile(cached, dest)
        return True
    limit = max_mb * 1_048_576
    tmp = cached.with_suffix(cached.suffix + ".part")
    try:
        import requests

        CACHE.mkdir(parents=True, exist_ok=True)
        with requests.get(url, stream=True, timeout=(10, 60),
                          headers={"User-Agent": "shorts-factory/2"}) as res:
            if res.status_code != 200:
                log(f"s{idx} 다운로드 실패(HTTP {res.status_code}) → 폴백", "bg")
                return False
            size = int(res.headers.get("Content-Length") or 0)
            if size > limit:
                log(f"s{idx} {max_mb}MB 초과({size / 1_048_576:.0f}MB) → 폴백", "bg")
                return False
            got = 0
            with open(tmp, "wb") as fh:
                for chunk in res.iter_content(chunk_size=1_048_576):
                    got += len(chunk)
                    if got > limit:
                        raise ValueError(f"{max_mb}MB 초과")
                    fh.write(chunk)
        if got == 0:
            raise ValueError("빈 파일")
        tmp.replace(cached)
        shutil.copyfile(cached, dest)
        return True
    except Exception as exc:  # noqa: BLE001 — 배경 실패는 전부 폴백
        log(f"s{idx} 다운로드 실패({type(exc).__name__}: {str(exc)[:80]}) → 폴백", "bg")
        tmp.unlink(missing_ok=True)
        return False


def _load_image(ref: str, work: Path, idx: int) -> Path | None:
    """bg_image(저장소 상대 경로 또는 URL)를 확인된 로컬 이미지 경로로 만든다. 실패하면 None."""
    if _is_url(ref):
        ext = Path(ref.split("?")[0]).suffix.lower()
        ext = ext if ext in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"
        path = work / "bg" / f"img_{idx:02d}{ext}"
        if not download(ref, path, max_mb=12, idx=idx):
            return None
    else:
        path = repo_path(ref)
        if path is None or not path.is_file():
            log(f"s{idx} 이미지 없음: {ref} → solid", "bg")
            return None
    try:
        with Image.open(path) as im:
            im.verify()
    except Exception as exc:  # noqa: BLE001
        log(f"s{idx} 이미지 로드 실패({type(exc).__name__}) → solid", "bg")
        return None
    return path


def _ken_burns_plan(scene: dict, work: Path, idx: int, no_stock: bool = False) -> BgPlan | None:
    ref = str(scene.get("bg_image") or "").strip()
    credit = ""
    if ref:
        path = _load_image(ref, work, idx)
        if path is None:
            return None
        credit = ref if _is_url(ref) else f"{ref} (사용자 제공)"
    else:
        # bg_image 가 없으면 Pixabay Images 검색 (UPGRADE_SPEC §4.10.5): bg_image_query > bg_query
        query = str(scene.get("bg_image_query") or scene.get("bg_query") or "").strip()
        if not query:
            log(f"s{idx} 이미지 없음 → solid", "bg")
            return None
        if no_stock:
            log(f"s{idx} 이미지 검색 끔(--no-stock / SHORTS_NO_STOCK) → solid", "bg")
            return None
        got = fetch_pixabay_image(query, work, idx)
        if got is None:
            return None
        path, credit = got
    zoom = str(scene.get("bg_zoom") or "in").strip().lower()
    if zoom not in BG_ZOOMS:
        log(f"s{idx} bg_zoom '{zoom}' 미지원 → in", "bg")
        zoom = "in"
    fit = "blur" if str(scene.get("bg_fit", "")).strip().lower() == "blur" else "crop"
    return BgPlan("ken_burns", image=path, zoom=zoom, fit=fit, credit=credit)


def pick_video_file(video: dict, min_height: int = 1280) -> dict | None:
    """Pexels 영상 1개에서 쓸 mp4 파일을 결정적으로 고른다 (UPGRADE_SPEC §4.3.2).

    hls 항목·width/height 가 null 인 항목은 제외. 9:16 에 가까운 순 → 해상도 낮은 순 → id 순.
    """
    if (video.get("duration") or 0) < 3:          # 3초 미만 컷은 루프가 티가 난다
        return None
    files = [f for f in video.get("video_files") or []
             if f.get("file_type") == "video/mp4"
             and f.get("quality") in ("hd", "sd")
             and f.get("width") and f.get("height") and f.get("link")
             and f["height"] >= min_height]          # 세로 검색 1280(세로 720p) · 가로 재검색 1080
    if not files:
        return None
    files.sort(key=lambda f: (abs(f["width"] / f["height"] - 9 / 16), f["height"], f.get("id") or 0))
    return files[0]


def fetch_pexels(query: str, used_ids: set[int], idx: int,
                 prefer_id: int | None = None) -> tuple[dict, dict] | None:
    """Pexels Videos 검색 → (video, file). 429/401·타임아웃은 재시도 없이 None (쿼터 보호)."""
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        return None
    try:
        import requests
    except ImportError:
        log(f"s{idx} requests 미설치(pip install -r requirements.txt) → 폴백", "bg")
        return None

    def search(portrait: bool) -> list[dict] | None:
        params = {"query": query, "size": "medium", "per_page": 15, "page": 1}
        if portrait:
            params["orientation"] = "portrait"
        try:
            res = requests.get(PEXELS_SEARCH, params=params, headers={"Authorization": key}, timeout=(10, 30))
        except Exception as exc:  # noqa: BLE001
            log(f"s{idx} Pexels 요청 실패({type(exc).__name__}) → 폴백", "bg")
            return None
        remain = res.headers.get("X-Ratelimit-Remaining")
        if res.status_code != 200:
            log(f"s{idx} Pexels {res.status_code} → 폴백", "bg")
            return None
        try:
            videos = res.json().get("videos") or []
        except ValueError:
            log(f"s{idx} Pexels 응답 해석 실패 → 폴백", "bg")
            return None
        log(f"s{idx} Pexels '{query}' {'세로' if portrait else '전체'} {len(videos)}건"
            + (f" · 남은 요청 {remain}" if remain is not None else ""), "bg")
        return videos

    for portrait in (True, False):
        videos = search(portrait)
        if videos is None:
            return None                            # 429/401/네트워크 → 재시도 없이 폴백
        if prefer_id:
            videos = sorted(videos, key=lambda v: v.get("id") != prefer_id)   # 안정 정렬: 일치 항목만 앞으로
        for v in videos:
            if v.get("id") in used_ids:
                continue                           # 같은 클립 반복 방지
            f = pick_video_file(v, 1280 if portrait else 1080)
            if f:
                if not portrait:
                    log(f"s{idx} 세로 결과 없음 → 가로 소스 크롭(pexels:{v.get('id')})", "bg")
                return v, f
    log(f"s{idx} '{query}' 결과 0 → 폴백", "bg")
    return None


# --- v1.2 Pixabay (UPGRADE_SPEC §4.10) — 함수만 추가하고 make_bg_clip 이후 경로는 그대로 쓴다
def stock_provider(scene: dict, script: dict) -> str | None:
    """실사 배경 프로바이더 결정(장면 > 최상위 bg_provider > PIXABAY_API_KEY > PEXELS_API_KEY)."""
    for src in (scene, script):
        p = str(src.get("bg_provider") or "").strip().lower()
        if p in ("pixabay", "pexels"):
            return p
    if os.environ.get("PIXABAY_API_KEY", "").strip():
        return "pixabay"
    if os.environ.get("PEXELS_API_KEY", "").strip():
        return "pexels"
    return None


def _pixabay_json(endpoint: str, params: dict, idx: int = 0) -> dict | None:
    """Pixabay 검색 1회. 응답은 build/_pixabay 에 캐시한다. 실패하면 None(재시도 없음).

    키 보호(공개 저장소): 키는 params 로만 넘기고, URL·params·str(exc) 를 로그에 남기지 않는다.
    """
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        log(f"s{idx} PIXABAY_API_KEY 없음 → Pixabay 검색 생략", "bg")
        return None
    if _PIXABAY_BLOCKED:
        log(f"s{idx} 앞서 Pixabay {_PIXABAY_BLOCKED[0]} → 검색 생략", "bg")
        return None
    ident = endpoint + "|" + json.dumps(params, sort_keys=True, ensure_ascii=False)   # 키 제외
    cached = PIXABAY_CACHE / f"{hashlib.sha1(ident.encode('utf-8')).hexdigest()[:16]}.json"
    if cached.is_file():
        try:
            return json.loads(cached.read_text(encoding="utf-8"))
        except ValueError:
            cached.unlink(missing_ok=True)
    try:
        import requests
    except ImportError:
        log(f"s{idx} requests 미설치(pip install -r requirements.txt) → 폴백", "bg")
        return None
    try:
        res = requests.get(endpoint, params={"key": key, **params}, timeout=(10, 30),
                           headers={"User-Agent": "shorts-factory/2"})
    except Exception as exc:  # noqa: BLE001 — 예외 메시지에는 키가 든 URL 이 있어 타입만 남긴다
        log(f"s{idx} Pixabay 요청 실패({type(exc).__name__}) → 폴백", "bg")
        return None
    if res.status_code != 200:
        if res.status_code in (400, 401, 403, 429):
            _PIXABAY_BLOCKED.append(res.status_code)
        log(f"s{idx} Pixabay {res.status_code} → 폴백", "bg")
        return None
    try:
        data = res.json()
    except ValueError:
        log(f"s{idx} Pixabay 응답 해석 실패 → 폴백", "bg")
        return None
    if not isinstance(data, dict):
        log(f"s{idx} Pixabay 응답 해석 실패 → 폴백", "bg")
        return None
    remain = res.headers.get("X-RateLimit-Remaining")
    if remain is not None:
        log(f"s{idx} Pixabay 남은 요청 {remain}", "bg")
    try:
        PIXABAY_CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data


def pick_rendition(hit: dict, max_mb: int = STOCK_MAX_MB, need: tuple[int, int] = (W, H)
                   ) -> tuple[str, dict] | None:
    """hit 하나에서 받을 렌디션을 고른다(UPGRADE_SPEC §4.10.3). max_mb 넘는 것만 있으면 None."""
    rends = [(n, r) for n, r in (hit.get("videos") or {}).items()
             if isinstance(r, dict) and r.get("url") and r.get("width") and r.get("height")
             and 0 < (r.get("size") or 0) <= max_mb * 1_048_576]
    if not rends:
        return None
    native = [(n, r) for n, r in rends
              if r["width"] >= need[0] and r["height"] >= need[1]]     # 크롭 후 확대 없이 1080x1920
    if native:
        return min(native, key=lambda x: ((x[1].get("size") or 0), x[1]["height"], x[0]))
    return max(rends, key=lambda x: (x[1]["height"], (x[1].get("size") or 0)))


def _is_native(rend: dict) -> bool:
    """확대 없이 1080x1920 이 나오는가(pick_rendition 의 native 와 같은 기준). 가로 소스는 h>=1920 이어야 한다."""
    w, h = rend["width"], rend["height"]
    return w >= W and h >= H


def fetch_pixabay_videos(query: str, used_ids: set[int], idx: int,
                         prefer_id: int | None = None) -> tuple[dict, str, dict] | None:
    """Pixabay Videos 검색 → (hit, 렌디션 이름, 렌디션). 실패·결과 없음이면 None."""
    base = {"q": query, "per_page": 10, "safesearch": "true", "lang": "en",
            "order": "popular", "page": 1}
    for retry in (False, True):
        params = dict(base) if retry else {**base, "min_height": 1080}
        data = _pixabay_json(PIXABAY_VIDEOS, params, idx)
        if data is None:
            return None                                # 429/401/네트워크 → 재시도 없이 폴백
        hits = [h for h in data.get("hits") or [] if isinstance(h, dict)]
        log(f"s{idx} Pixabay '{query}' {len(hits)}건" + (" (min_height 없이)" if retry else ""), "bg")
        if not hits:
            if not retry:
                log(f"s{idx} 결과 0 → min_height 없이 재검색", "bg")
                continue
            break
        cands = []
        for h in hits:
            if h.get("id") in used_ids:
                continue                               # 같은 클립 반복 방지(Pexels 와 공유)
            got = pick_rendition(h)
            if got is None:
                log(f"s{idx} {STOCK_MAX_MB}MB 초과 → 다음 후보(pixabay:{h.get('id')})", "bg")
                continue
            name, rend = got
            cands.append((not _is_native(rend), rend["height"] <= rend["width"],
                          rend.get("size") or 0, h.get("id") or 0, h, name, rend))
        cands.sort(key=lambda c: c[:4])
        if prefer_id:
            cands.sort(key=lambda c: c[4].get("id") != prefer_id)   # 안정 정렬: 일치 항목만 앞으로
        if cands:
            _, _, _, _, hit, name, rend = cands[0]
            if rend["height"] <= rend["width"]:
                log(f"s{idx} 세로 후보 없음 → 가로 소스 크롭(pixabay:{hit.get('id')} {name} "
                    f"{rend['width']}x{rend['height']})", "bg")
            return hit, name, rend
        break
    log(f"s{idx} '{query}' 결과 0 → 폴백", "bg")
    return None


def fetch_pixabay_image(query: str, work: Path, idx: int) -> tuple[Path, str] | None:
    """Pixabay Images 검색 → (로컬 이미지, 출처 문구). ken_burns 이미지 소스(UPGRADE_SPEC §4.10.5)."""
    params = {"q": query, "image_type": "photo", "orientation": "vertical", "per_page": 10,
              "safesearch": "true", "min_width": 1080, "lang": "en"}
    data = _pixabay_json(PIXABAY_IMAGES, params, idx)
    if data is None:
        return None
    hits = [h for h in data.get("hits") or [] if isinstance(h, dict)]
    for h in hits:
        url = str(h.get("fullHDURL") or h.get("largeImageURL") or "")   # webformatURL(640)은 쓰지 않는다
        if not _is_url(url):
            continue
        path = work / "bg" / f"img_{idx:02d}.jpg"
        if not download(url, path, max_mb=12, idx=idx):
            continue
        try:
            with Image.open(path) as im:
                im.verify()
        except Exception as exc:  # noqa: BLE001
            log(f"s{idx} 이미지 로드 실패({type(exc).__name__}) → 다음 후보", "bg")
            continue
        user = h.get("user") or "Pixabay"
        page = h.get("pageURL") or f"https://pixabay.com/photos/id-{h.get('id')}/"
        log(f"s{idx} 이미지 검색 '{query}' → pixabay:{h.get('id')}", "bg")
        return path, f"Pixabay · {user} · {page}"
    log(f"s{idx} 이미지 검색 결과 0 → solid", "bg")
    return None


def _stock_plan(scene: dict, work: Path, idx: int, used_ids: set[int],
                provider: str | None = None) -> BgPlan | None:
    """stock_video 장면의 클립을 준비한다(검색·다운로드·in-point). 실패하면 None."""
    url = str(scene.get("bg_video_url") or "").strip()
    credit = ""
    vid = None
    tag = "pexels"
    if url:
        if not _is_url(url):
            log(f"s{idx} bg_video_url 이 URL 이 아님 → 폴백", "bg")
            return None
        if "pixabay.com" in url:
            credit = f"Pixabay · {url}"
        else:
            credit = f"Pexels · {url}" if "pexels.com" in url else url
    else:
        query = str(scene.get("bg_query") or "").strip()
        if not query:
            log(f"s{idx} bg_query 없음 → 폴백", "bg")
            return None
        if provider is None:
            log(f"s{idx} API 키 없음 → 폴백", "bg")
            return None
        env = PROVIDER_KEYS[provider]
        if not os.environ.get(env, "").strip():
            log(f"s{idx} bg_provider={provider} 인데 {env} 없음 → 폴백", "bg")
            return None
        explicit = bool(scene.get("bg_provider")) or provider != stock_provider({}, {})
        log(f"s{idx} 프로바이더 {provider} ({'bg_provider' if explicit else env})", "bg")
    if not url and provider == "pixabay":
        try:
            prefer = int(scene["bg_pixabay_id"]) if scene.get("bg_pixabay_id") else None
        except (TypeError, ValueError):
            prefer = None
        got_px = fetch_pixabay_videos(query, used_ids, idx, prefer)
        if not got_px:
            return None
        hit, _name, rend = got_px
        url, vid, tag = rend["url"], hit.get("id"), "pixabay"
        user = hit.get("user") or "Pixabay"
        page = hit.get("pageURL") or f"https://pixabay.com/videos/id-{vid}/"
        credit = f"Pixabay · {user} · {page}"
    elif not url:
        try:
            prefer = int(scene["bg_pexels_id"]) if scene.get("bg_pexels_id") else None
        except (TypeError, ValueError):
            prefer = None
        got = fetch_pexels(query, used_ids, idx, prefer)
        if not got:
            return None
        video, file = got
        url, vid = file["link"], video.get("id")
        user = (video.get("user") or {}).get("name") or "Pexels"
        page = video.get("url") or f"https://www.pexels.com/video/{vid}/"
        credit = f"Pexels · {user} · {page}"

    dest = work / "bg" / f"stock_{idx:02d}.mp4"
    t0 = time.time()
    if not download(url, dest, max_mb=STOCK_MAX_MB, idx=idx):
        return None
    try:
        run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
             "-of", "csv=p=0", str(dest)])
    except subprocess.CalledProcessError:
        log(f"s{idx} 디코드 실패 → 폴백", "bg")
        return None
    if vid is not None:
        used_ids.add(vid)
    log(f"s{idx} stock {dest.stat().st_size / 1_048_576:.1f}MB / {time.time() - t0:.1f}s / "
        f"{(tag + ':' + str(vid)) if vid else url[:60]}", "bg")
    fit = "blur" if str(scene.get("bg_fit", "")).strip().lower() == "blur" else "crop"
    return BgPlan("stock_video", video=dest, fit=fit, credit=credit,
                  speed=_num(scene.get("bg_speed"), 1.0, 0.5, 2.0),
                  start=_num(scene.get("bg_start"), 0.0, 0.0, 3600.0))


def _fallback_plan(scene: dict, work: Path, idx: int, fallback: str, no_stock: bool = False) -> BgPlan:
    """실사 배경 실패 시: bg_fallback=ken_burns 면 bg_image → (없으면) Pixabay 이미지 검색 1회, 아니면 solid."""
    if fallback == "ken_burns" and (scene.get("bg_image") or scene.get("bg_image_query")
                                    or scene.get("bg_query")):
        plan = _ken_burns_plan(scene, work, idx, no_stock)
        if plan:
            log(f"s{idx} 폴백 → ken_burns", "bg")
            return plan
    log(f"s{idx} 폴백 → solid", "bg")
    return BgPlan("solid", credit=SOLID_CREDIT)


def resolve_bg(scene: dict, work: Path, idx: int, used_ids: set[int],
               no_stock: bool = False, fallback: str = "ken_burns", *,
               provider: str | None = None) -> BgPlan:
    """장면 배경 계획을 세운다. 예외를 던지지 않는다 — 모든 실패는 로그 1줄 + 폴백.

    provider: render_v2 가 최상위 bg_provider·환경변수로 한 번 정한 값. 장면의 bg_provider 가 우선한다.
    """
    try:
        kind = _bg_kind(scene, idx)
        if kind == "stock_video":
            if no_stock:
                log(f"s{idx} 실사 배경 끔(--no-stock / SHORTS_NO_STOCK) → 폴백", "bg")
            else:
                scene_p = str(scene.get("bg_provider") or "").strip().lower()
                prov = scene_p if scene_p in PROVIDER_KEYS else (provider or stock_provider({}, {}))
                plan = _stock_plan(scene, work, idx, used_ids, prov)
                if plan:
                    return plan
            return _fallback_plan(scene, work, idx, fallback, no_stock)
        if kind == "ken_burns":
            return _ken_burns_plan(scene, work, idx, no_stock) or BgPlan("solid", credit=SOLID_CREDIT)
        return BgPlan("solid", credit=SOLID_CREDIT)
    except Exception as exc:  # noqa: BLE001
        log(f"s{idx} 배경 준비 오류({type(exc).__name__}: {str(exc)[:80]}) → solid", "bg")
        return BgPlan("solid", credit=SOLID_CREDIT)


# ---------------------------------------------------------------- 프레임
def draw_progress(img: Image.Image, idx: int, total: int) -> None:
    x0, x1, y, h = 80, W - 80, 104, 12
    full = x1 - x0
    seg_w = full / total
    gap = 12
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(total):
        sx0 = int(x0 + i * seg_w) + (gap // 2 if i else 0)
        sx1 = int(x0 + (i + 1) * seg_w) - (gap // 2 if i < total - 1 else 0)
        if i < idx:
            color = MINT + (255,)
        elif i == idx:
            color = (255, 255, 255, 240)
        else:
            color = (255, 255, 255, 40)
        d.rounded_rectangle([sx0, y, sx1, y + h], radius=h // 2, fill=color)
    img.alpha_composite(layer)


def draw_badge(img: Image.Image, text: str, cy: int) -> int:
    if not text:
        return cy
    f = font(44)
    tw = text_w(ImageDraw.Draw(img), text, f)
    pad_x, pad_y = 40, 18
    bw, bh = int(tw + pad_x * 2), int(line_h(f, 0.0) + pad_y * 2)
    x0, y0 = (W - bw) // 2, cy - bh // 2
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2,
                        fill=(16, 185, 129, 60), outline=(110, 231, 183, 200), width=3)
    img.alpha_composite(layer)
    d2 = ImageDraw.Draw(img)
    d2.text((W // 2, y0 + bh // 2), text, font=f, fill=MINT_SOFT, anchor="mm")
    return y0 + bh


def draw_frame(bg: Image.Image, scene: dict, idx: int, total: int, footer: str) -> Image.Image:
    """불투명 그라데이션 카드 위에 텍스트 레이어를 그린 RGB 프레임 (V1·solid 장면 전용)."""
    img = bg.copy()
    draw_text_layers(img, scene, idx, total, footer)
    return img.convert("RGB")


def draw_text_layers(img: Image.Image, scene: dict, idx: int, total: int, footer: str) -> None:
    """진행바·배지·제목·구분선·보조문구·자막상자·푸터를 RGBA 이미지 img 위에 그린다.

    draw_frame()(불투명 배경)과 draw_overlay()(투명 배경)가 같은 함수를 써서
    두 경로의 글자 위치·크기가 어긋날 수 없게 한다. 계산식은 V1과 한 줄도 다르지 않다.
    """
    d = ImageDraw.Draw(img, "RGBA")
    cx = W // 2

    draw_progress(img, idx, total)
    d = ImageDraw.Draw(img, "RGBA")

    # 1) 하단 자막 상자 크기를 먼저 계산해 제목 영역을 확보한다
    narr = str(scene.get("narration", "")).strip()
    clines: list[str] = []
    cf = None
    clh = 0
    box_h = 0
    if narr:
        csize, cf, clines = fit_block(d, narr, W - 260, 4, 50, 34, keep_breaks=False)
        clh = line_h(cf, 0.24)
        box_h = clh * len(clines) + 76
    by_bottom_max = 1722

    # 2) 배지
    badge_cy = 296
    badge_bottom = draw_badge(img, str(scene.get("badge", "")).strip(), badge_cy)
    d = ImageDraw.Draw(img, "RGBA")

    # 3) 제목 + 포인트 라인 + 보조 문구를 남는 공간에 수직 중앙 정렬
    size, hf, hlines = fit_block(d, scene.get("headline", ""), W - 170, 3, 128, 62)
    hlh = line_h(hf, 0.14)
    head_h = hlh * len(hlines)

    sub = str(scene.get("subtext", "")).strip()
    ssize, sf, slines = (0, None, [])
    if sub:
        ssize, sf, slines = fit_block(d, sub, W - 220, 2, 50, 34, keep_breaks=False)
    slh = line_h(sf, 0.12) if sf else 0
    sub_h = slh * len(slines)

    block_h = head_h + 46 + 9 + (46 + sub_h if sub else 0)
    zone_top = badge_bottom + 40
    zone_bottom = by_bottom_max - box_h - 70
    free = max(0, zone_bottom - zone_top - block_h)
    y = zone_top + int(free * 0.5)

    for i, line in enumerate(hlines):
        d.text((cx + 3, y + 5 + i * hlh), line, font=hf, fill=(0, 0, 0, 110), anchor="ma")
    for i, line in enumerate(hlines):
        d.text((cx, y + i * hlh), line, font=hf, fill=WHITE, anchor="ma")
    y += head_h + 46

    d.rounded_rectangle([cx - 60, y, cx + 60, y + 9], radius=5, fill=MINT)
    y += 9

    if sub:
        y += 46
        for i, line in enumerate(slines):
            d.text((cx, y + i * slh), line, font=sf, fill=SUB, anchor="ma")
        y += sub_h

    # 4) 자막 상자: 모든 장면에서 같은 위치(화면 아래 안전영역 위)에 고정
    if narr and cf:
        box_w = W - 140
        bx0 = (W - box_w) // 2
        by1 = by_bottom_max
        by0 = by1 - box_h
        d.rounded_rectangle([bx0, by0, bx0 + box_w, by1], radius=44,
                            fill=(6, 14, 24, 180), outline=(52, 211, 153, 90), width=2)
        for i, line in enumerate(clines):
            d.text((cx, by0 + 38 + i * clh), line, font=cf, fill=CAPTION, anchor="ma")

    # 5) 푸터
    if footer:
        d.text((cx, 1834), footer, font=font(32), fill=(255, 255, 255, 110), anchor="mm")


def draw_overlay(scene: dict, idx: int, total: int, footer: str,
                 overlay_alpha: float = SCRIM_BASE) -> Image.Image:
    """실사 배경 위에 얹을 오버레이 PNG: 스크림 + draw_frame 과 같은 텍스트 레이어.

    반투명 글자·상자(그림자 110, 자막상자 180 등)를 투명 캔버스에 바로 그리면 Pillow 가
    검정과 섞어 버려 실사 위에서 더 어둡게 보인다. 그래서 텍스트를 검정·흰 불투명 캔버스에
    한 번씩 그려 알파를 정확히 복원하고, **프리멀티플라이드 RGBA**로 돌려준다
    (compose_scene 의 overlay 가 alpha=premultiplied 로 합성한다).
    """
    on_black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    on_white = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    draw_text_layers(on_black, scene, idx, total, footer)
    draw_text_layers(on_white, scene, idx, total, footer)
    color = on_black.convert("RGB")                   # = 글자색 × 글자알파 (검정 스크림은 색 기여 0)
    see_through = ImageChops.subtract(on_white.convert("RGB"), color).convert("L")  # = 255×(1-글자알파)
    scrim_a = scrim_layer(overlay_alpha).getchannel("A")
    alpha = ImageChops.invert(ImageChops.multiply(see_through, ImageChops.invert(scrim_a)))
    img = color.convert("RGBA")
    img.putalpha(alpha)
    return img


# ---------------------------------------------------------------- 음성
async def _tts(text: str, voice: str, out: Path, rate: str, pitch: str) -> None:
    import edge_tts

    # rate/pitch 는 값이 있을 때만 넘긴다. 빈 문자열을 넘기면 edge-tts 가
    # `Invalid pitch ''` / `Invalid rate ''` 로 거부한다.
    kwargs: dict[str, str] = {}
    if rate:
        kwargs["rate"] = rate
    if pitch:
        kwargs["pitch"] = pitch
    communicate = edge_tts.Communicate(text, voice, **kwargs)
    await communicate.save(str(out))


def synth(text: str, voice: str, out: Path, rate: str = "", pitch: str = "") -> None:
    last = None
    for attempt in range(1, 4):
        try:
            asyncio.run(_tts(text, voice, out, rate, pitch))
            if out.is_file() and out.stat().st_size > 1000:
                return
            last = RuntimeError(f"edge-tts 결과가 비었습니다: {out}")
        except Exception as exc:  # noqa: BLE001
            last = exc
            log(f"TTS 실패({attempt}/3): {exc}")
            if out.exists():
                out.unlink()
    raise SystemExit(f"edge-tts 음성 생성에 실패했습니다: {text[:40]}… ({last})")


def duration(path: Path) -> float:
    res = run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ])
    return float(res.stdout.strip())


def trim_silence(mp3: Path, idx: int) -> Path:
    """edge-tts 음성의 앞뒤 무음만 잘라낸다(문장 사이 호흡은 보존). 실패하면 원본 경로를 돌려준다.

    silenceremove 를 정방향 → areverse → 다시 silenceremove → areverse 로 2번 걸어 앞뒤만 컷한다.
    stop_periods=-1 을 쓰면 문장 사이 침묵까지 지워지므로 쓰지 않는다 (UPGRADE_SPEC §4.6).
    """
    out = mp3.with_name(mp3.stem + "_trim.mp3")
    sr = (f"silenceremove=start_periods=1:start_duration=0.02:"
          f"start_threshold={SILENCE_DB}dB:detection=peak")
    try:
        run([
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
            "-af", f"{sr},areverse,{sr},areverse",
            "-c:a", "libmp3lame", "-q:a", "4", str(out),
        ])
        before, after = duration(mp3), duration(out)
    except (subprocess.CalledProcessError, ValueError) as exc:
        log(f"s{idx} 무음컷 실패({str(exc).strip()[:80]}) → 원본", "tts")
        return mp3
    if after < MIN_TRIMMED_SEC:
        log(f"s{idx} 무음컷 결과 이상({after:.2f}초) → 원본", "tts")
        return mp3
    log(f"s{idx} 무음컷 {before:.2f}초 → {after:.2f}초", "tts")
    return out


# ---------------------------------------------------------------- 영상
def build_clip(png: Path, mp3: Path, out: Path, sec: float, first: bool, last: bool) -> None:
    vf = [f"fps={FPS}", "scale=1080:1920", "format=yuv420p"]
    if first:
        vf.append("fade=t=in:st=0:d=0.4")
    if last and sec > 1.2:
        vf.append(f"fade=t=out:st={max(0.0, sec - 0.7):.3f}:d=0.7")
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-loop", "1", "-framerate", str(FPS), "-i", str(png),
        "-i", str(mp3),
        "-filter_complex",
        f"[0:v]{','.join(vf)}[v];[1:a]aresample=48000,apad,atrim=0:{sec:.3f},asetpts=N/SR/TB[a]",
        "-map", "[v]", "-map", "[a]",
        "-t", f"{sec:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(out),
    ]
    run(cmd)


def _kb_exprs(zoom: str, frames: int) -> tuple[str, str, str]:
    """ken_burns zoompan 의 z/x/y 식 (UPGRADE_SPEC §4.4 표)."""
    n = max(1, frames - 1)
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if zoom == "out":
        return f"{1 + KB_ZOOM:g}-{KB_ZOOM:g}*on/{n}", cx, cy
    if zoom == "pan_left":
        return f"{KB_PAN_ZOOM:g}", f"(iw-iw/zoom)*(1-on/{n})", cy
    if zoom == "pan_right":
        return f"{KB_PAN_ZOOM:g}", f"(iw-iw/zoom)*(on/{n})", cy
    return f"1+{KB_ZOOM:g}*on/{n}", cx, cy


def make_bg_clip(plan: BgPlan, length: float, work: Path, idx: int) -> Path | None:
    """ken_burns / stock_video 배경을 무음 1080x1920·30fps 클립으로 만든다. 실패하면 None."""
    out = work / "bg" / f"bg_{idx:02d}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    try:
        if plan.kind == "ken_burns" and plan.image:
            # 9:16 이 아닌 이미지는 Pillow 로 먼저 채워 둔다(crop/blur). 정지 이미지는 -loop 없이 1프레임 입력.
            src = work / "bg" / f"kb_{idx:02d}.jpg"
            with Image.open(plan.image) as im:
                place_cover(im, 1440, 2560, plan.fit).save(src, "JPEG", quality=94)
            frames = max(1, round(length * FPS))
            z, x, y = _kb_exprs(plan.zoom, frames)
            vf = (f"[0:v]scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,setsar=1,"
                  f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS}[v]")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
                 "-filter_complex", vf, "-map", "[v]", "-t", f"{length:.3f}", *enc, str(out)])
        elif plan.kind == "stock_video" and plan.video:
            seed = plan.video
            if plan.start > 0:
                # -ss 와 -stream_loop 를 함께 쓰면 첫 회차만 in-point 가 적용된다 → 구간을 먼저 잘라 seed 로 루프
                seed = work / "bg" / f"seed_{idx:02d}.mp4"
                run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{plan.start:.3f}", "-i", str(plan.video),
                     "-t", str(STOCK_SEED_SEC), "-an", *enc, str(seed)])
                if duration(seed) < 0.5:
                    raise ValueError(f"bg_start {plan.start}초 이후 영상이 없음")
            if plan.fit == "blur":
                head = (f"[0:v]split=2[a][b];"
                        f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=28[bgf];"
                        f"[b]scale={W}:-2[fg];[bgf][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
            else:
                head = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
            # 배속(setpts)을 먼저 하고 fps 로 30fps 격자에 맞춘다(반대 순서면 출력이 가변 프레임레이트가 된다)
            vf = f"{head},setpts=PTS/{plan.speed:g},fps={FPS}[v]"
            run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(seed),
                 "-filter_complex", vf, "-map", "[v]", "-an", "-t", f"{length:.3f}", *enc, str(out)])
        else:
            return None
        got = duration(out)
        if got < length - 0.1:
            log(f"s{idx} 배경 클립 길이 부족({got:.2f}/{length:.2f}초) → 폴백", "bg")
            return None
        return out
    except (subprocess.CalledProcessError, OSError, ValueError) as exc:
        err = getattr(exc, "stderr", "") or str(exc)
        log(f"s{idx} 배경 클립 생성 실패({str(err).strip()[:100]}) → 폴백", "bg")
        return None


def compose_scene(bg_clip: Path, overlay_png: Path, mp3: Path, out: Path,
                  length: float, sec: float, first: bool, last: bool) -> None:
    """배경 클립 + 투명 텍스트 PNG + 음성 → 장면 클립. 길이는 length(= sec 또는 sec+T)."""
    vf = [f"[0:v]scale={W}:{H},setsar=1,fps={FPS}[bg]",
          "[bg][1:v]overlay=0:0:format=auto:alpha=premultiplied,format=yuv420p"]
    if first:
        vf[-1] += ",fade=t=in:st=0:d=0.4"
    if last and sec > 1.2:
        vf[-1] += f",fade=t=out:st={max(0.0, sec - 0.7):.3f}:d=0.7"
    vf[-1] += "[v]"
    vf.append(f"[2:a]aresample=48000,apad,atrim=0:{length:.3f},asetpts=N/SR/TB[a]")
    run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(bg_clip), "-i", str(overlay_png), "-i", str(mp3),
        "-filter_complex", ";".join(vf),
        "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(out),
    ])


def concat(clips: list[Path], out: Path, expected: float) -> None:
    listing = clips[0].parent / "concat.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")
    tmp = out.with_name(out.stem + "-tmp.mp4")
    run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(tmp),
    ])
    got = duration(tmp)
    if abs(got - expected) > 0.6:
        log(f"concat 결과 길이가 어긋나 재인코딩합니다 ({got:.2f}s vs {expected:.2f}s)")
        run([
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out),
        ])
        tmp.unlink(missing_ok=True)
    else:
        tmp.replace(out)


def join_scenes(clips: list[Path], secs: list[float], trans_sec: float, out: Path) -> None:
    """장면 클립 이어붙이기. 전환이 없으면 V1 concat()(copy) 그대로, 있으면 xfade 재인코딩.

    전환 시 i번째 클립은 sec[i]+T 초(마지막은 sec)로 만들어져 있고, i번째 xfade 는
    offset = sum(sec[0..i]) 에서 시작한다 → 총 길이 = sum(sec) (UPGRADE_SPEC §4.7).
    오디오는 각 클립을 sec[i] 로 잘라 이어 붙인다. 잘리는 꼬리 T초는 pad_sec 무음 구간이라
    말소리는 잘리지 않고, acrossfade 처럼 다음 장면 첫 음절을 페이드로 깎지도 않는다.
    """
    total = round(sum(secs), 3)
    if trans_sec <= 0 or len(clips) == 1:
        concat(clips, out, sum(duration(c) for c in clips))
        return
    n = len(clips)
    inputs: list[str] = []
    for c in clips:
        inputs += ["-i", str(c)]
    parts = [f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]" for i in range(n)]
    prev, offset = "v0", 0.0
    for i in range(1, n):
        offset += secs[i - 1]
        tag = "v" if i == n - 1 else f"x{i}"
        parts.append(f"[{prev}][v{i}]xfade=transition=fade:duration={trans_sec:g}:offset={offset:.3f}[{tag}]")
        prev = tag
    parts += [f"[{i}:a]atrim=0:{secs[i]:.3f},asetpts=PTS-STARTPTS[a{i}]" for i in range(n)]
    parts.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]")
    tmp = out.with_name(out.stem + "-tmp.mp4")
    run([
        "ffmpeg", "-y", "-loglevel", "error", *inputs,
        "-filter_complex", ";".join(parts),
        "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(tmp),
    ])
    got = duration(tmp)
    if abs(got - total) > 0.6:
        log(f"전환 결과 길이가 어긋납니다 ({got:.2f}s vs {total:.2f}s)")
    tmp.replace(out)


def mix_bgm(video: Path, bgm: Path, out: Path, total: float, volume_db: float = BGM_VOLUME_DB) -> bool:
    """최종 영상에 BGM 을 한 번만 깐다(루프·페이드인/아웃). 영상은 -c:v copy. 실패하면 False."""
    fade_st = max(0.0, total - BGM_FADE_OUT)
    bg = (f"[1:a]aloop=loop=-1:size=2e9,volume={volume_db:g}dB,afade=t=in:d={BGM_FADE_IN:g},"
          f"afade=t=out:st={fade_st:.3f}:d={BGM_FADE_OUT:g}[bg]")
    mixes = [
        f"{bg};[0:a][bg]amix=inputs=2:duration=first:normalize=0[a]",
        # amix normalize 옵션이 없는 ffmpeg(5.1 미만): 음성을 +6dB 보정
        f"{bg};[0:a]volume=2[v0];[v0][bg]amix=inputs=2:duration=first[a]",
    ]
    for fc in mixes:
        try:
            run([
                "ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(bgm),
                "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-t", f"{total:.3f}",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", str(out),
            ])
            return True
        except subprocess.CalledProcessError as exc:
            log(f"믹싱 시도 실패({(exc.stderr or '').strip()[:100]})", "bgm")
    return False


def write_meta(script: dict, out: Path, total: float, credits: list[str] | None = None) -> None:
    tags = script.get("hashtags") or []
    tags = [t if str(t).startswith("#") else f"#{t}" for t in tags]
    total = round(total, 1)
    mm, ss = divmod(int(round(total)), 60)
    body = (
        f"[제목]\n{script.get('title', '')}\n\n"
        f"[설명]\n{script.get('description', '')}\n\n"
        f"[고정댓글]\n{script.get('pinned_comment', '')}\n\n"
        f"[해시태그]\n{' '.join(tags)}\n\n"
        f"[파일]\n{out.name} · {total}초 ({mm}분 {ss}초) · 1080x1920 · {FPS}fps\n"
    )
    if credits:
        # V2 배경 출처 (UPGRADE_SPEC §5.2·§9). Pexels 를 썼다면 설명란 끝에 '영상: Pexels' 를 붙인다.
        body += "\n[배경 출처]\n" + "".join(f"{i}. {c}\n" for i, c in enumerate(credits, 1))
        if any(c.startswith("Pexels") for c in credits):
            body += "※ 업로드 설명란 끝에 '영상: Pexels' 한 줄을 넣어 주세요.\n"
        if any(c.startswith("Pixabay") for c in credits):
            body += "※ 업로드 설명란 끝에 '영상: Pixabay' 한 줄을 넣어 주세요.\n"
    out.with_name(out.stem + "-meta.txt").write_text(body, encoding="utf-8")


def render_v1(script: dict, work: Path, out: Path) -> int:
    """V1(레거시) 대본 렌더. bg 키가 없는 대본은 이 경로만 탄다 — 동작을 바꾸지 않는다."""
    voice = script.get("voice") or "ko-KR-InJoonNeural"
    rate = str(script.get("rate", ""))
    pitch = str(script.get("pitch", ""))
    footer = str(script.get("footer", ""))
    scenes = script["scenes"]
    total = len(scenes)

    bg = make_background()
    clips: list[Path] = []
    tts_done = 0

    for i, scene in enumerate(scenes, 1):
        stem = f"scene_{i:02d}"
        mp3 = work / "audio" / f"{stem}.mp3"
        synth(str(scene["narration"]).strip(), voice, mp3, rate, pitch)
        sec = round(duration(mp3) + PAD_SEC, 3)
        tts_done += 1

        png = work / "frames" / f"{stem}.png"
        draw_frame(bg, scene, i - 1, total, footer).save(png, "PNG", optimize=True)

        clip = work / "clips" / f"{stem}.mp4"
        build_clip(png, mp3, clip, sec, first=(i == 1), last=(i == total))
        clips.append(clip)
        log(f"{i}/{total} 장면 완료 · {sec:.2f}초 · {scene.get('badge', '')}")

    expected = sum(duration(c) for c in clips)
    concat(clips, out, expected)
    return tts_done


# ---------------------------------------------------------------- V2 렌더
@dataclass
class V2Options:
    transition: str = "fade"
    transition_sec: float = TRANSITION_SEC
    trim_silence: bool = True
    pad_sec: float = V2_PAD_SEC
    bg_overlay: float = SCRIM_BASE
    bg_fallback: str = "ken_burns"


def is_v2_script(scenes: list[dict]) -> bool:
    """한 장면이라도 BG_SCENE_KEYS(bg_type·bg_query·bg_image·bg_video_url·bg_image_query·bg_pixabay_id)를 가지면 V2."""
    return any(any(sc.get(k) not in (None, "") for k in BG_SCENE_KEYS) for sc in scenes)


def _num(value, default: float, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, v))


def v2_options(script: dict) -> V2Options:
    """V2 대본의 최상위 옵션을 문서화된 기본값으로 해석한다 (UPGRADE_SPEC §3.1·§3.4)."""
    trans = str(script.get("transition", "fade")).strip().lower()
    if trans not in ("fade", "none"):
        log(f"transition '{trans}' 은(는) 지원하지 않아 fade 로 렌더합니다")
        trans = "fade"
    trim = script.get("trim_silence", True)
    return V2Options(
        transition=trans,
        transition_sec=_num(script.get("transition_sec"), TRANSITION_SEC, 0.05, 1.5),
        trim_silence=trim if isinstance(trim, bool) else str(trim).lower() not in ("0", "false", "no", ""),
        pad_sec=_num(script.get("pad_sec"), V2_PAD_SEC, 0.0, 3.0),
        bg_overlay=_num(script.get("bg_overlay"), SCRIM_BASE, 0.0, SCRIM_MAX),
        bg_fallback="solid" if str(script.get("bg_fallback", "")).strip().lower() == "solid" else "ken_burns",
    )


def render_v2(script: dict, work: Path, out: Path, no_stock: bool = False) -> tuple[int, list[BgPlan]]:
    """V2 대본 렌더. 장면별 배경(solid/ken_burns/stock_video) + 무음 컷 + 전환."""
    opts = v2_options(script)
    voice = script.get("voice") or "ko-KR-InJoonNeural"
    rate = str(script.get("rate", ""))
    pitch = str(script.get("pitch", ""))
    footer = str(script.get("footer", ""))
    scenes = script["scenes"]
    total = len(scenes)
    trans_sec = opts.transition_sec if opts.transition == "fade" and total > 1 else 0.0
    log(f"V2 대본 · 무음컷 {'켬' if opts.trim_silence else '끔'} · 여백 {opts.pad_sec:.2f}초 · "
        f"전환 {f'fade {trans_sec:g}초' if trans_sec else '없음'}")

    (work / "bg").mkdir(parents=True, exist_ok=True)
    bg: Image.Image | None = None      # 단색 카드는 필요할 때 한 번만 만든다
    used_ids: set[int] = set()
    provider = stock_provider({}, script)       # 최상위 bg_provider > 환경변수 키 (§4.10.2)
    clips: list[Path] = []
    secs: list[float] = []
    plans: list[BgPlan] = []
    for i, scene in enumerate(scenes, 1):
        stem = f"scene_{i:02d}"
        first, last = i == 1, i == total
        mp3 = work / "audio" / f"{stem}.mp3"
        synth(str(scene["narration"]).strip(), voice, mp3, rate, pitch)
        if opts.trim_silence:
            mp3 = trim_silence(mp3, i)
        sec = round(duration(mp3) + opts.pad_sec, 3)
        if trans_sec and sec <= trans_sec + 0.1:
            sec = round(trans_sec + 0.1, 3)            # 전환보다 짧은 장면 방지
        length = round(sec + (0.0 if last else trans_sec), 3)   # 다음 장면과 겹칠 T초 여유

        plan = resolve_bg(scene, work, i, used_ids, no_stock, opts.bg_fallback, provider=provider)
        bg_clip = make_bg_clip(plan, length, work, i) if plan.kind != "solid" else None
        if plan.kind != "solid" and bg_clip is None:
            # 클립 생성 실패(디코드 오류 등): stock 이면 이미지 폴백을 한 번 더 시도, 그래도 안 되면 solid
            plan = (_fallback_plan(scene, work, i, opts.bg_fallback, no_stock)
                    if plan.kind == "stock_video" else BgPlan("solid", credit=SOLID_CREDIT))
            if plan.kind != "solid":
                bg_clip = make_bg_clip(plan, length, work, i)
            if bg_clip is None:
                plan = BgPlan("solid", credit=SOLID_CREDIT)

        png = work / "frames" / f"{stem}.png"
        clip = work / "clips" / f"{stem}.mp4"
        if plan.kind == "solid" or bg_clip is None:
            if bg is None:
                bg = make_background()
            draw_frame(bg, scene, i - 1, total, footer).save(png, "PNG", optimize=True)
            build_clip(png, mp3, clip, length, first, last)
        else:
            alpha = _num(scene.get("bg_overlay"), opts.bg_overlay, 0.0, SCRIM_MAX)
            draw_overlay(scene, i - 1, total, footer, alpha).save(png, "PNG")
            compose_scene(bg_clip, png, mp3, clip, length, sec, first, last)
        clips.append(clip)
        secs.append(sec)
        plans.append(plan)
        log(f"{i}/{total} 장면 완료 · {sec:.2f}초 · {plan.kind} · {scene.get('badge', '')}")

    ref = str(script.get("bgm") or "").strip()
    if not ref:
        join_scenes(clips, secs, trans_sec, out)
        return total, plans
    joined = work / "joined.mp4"
    join_scenes(clips, secs, trans_sec, joined)
    bgm = repo_path(ref)
    if bgm is None or not bgm.is_file():
        log(f"파일 없음(저장소 상대 경로만 허용): {ref}", "bgm")
    else:
        vol = _num(script.get("bgm_volume_db"), BGM_VOLUME_DB, -60.0, 0.0)
        if mix_bgm(joined, bgm, out, duration(joined), vol):
            log(f"{ref} · {vol:g}dB 믹싱 완료", "bgm")
            return total, plans
        log("믹싱 실패 → BGM 없이", "bgm")
    shutil.copyfile(joined, out)
    return total, plans


# ---------------------------------------------------------------- main
def validate(script: dict) -> None:
    missing = [k for k in ("slug", "scenes") if not script.get(k)]
    if missing:
        raise SystemExit(f"대본 JSON에 필수 항목이 없습니다: {', '.join(missing)}")
    if not isinstance(script["scenes"], list) or not script["scenes"]:
        raise SystemExit("scenes 는 1개 이상의 배열이어야 합니다.")
    for i, sc in enumerate(script["scenes"], 1):
        if not str(sc.get("narration", "")).strip():
            raise SystemExit(f"{i}번째 장면에 narration 이 비어 있습니다.")
        sc.setdefault("badge", "")
        sc.setdefault("headline", "")
        sc.setdefault("subtext", "")
    if not script.get("title"):
        script["title"] = script["slug"]


def main() -> None:
    ap = argparse.ArgumentParser(description="JSON 대본 → 1080x1920 세로 쇼츠 MP4")
    ap.add_argument("script", help="대본 JSON 경로 (예: scripts/sample-hometown-tax.json)")
    ap.add_argument("--font", help="폰트 파일 경로 강제 지정")
    ap.add_argument("--no-build-clean", action="store_true", help="build 폴더를 비우지 않음")
    ap.add_argument("--no-stock", action="store_true",
                    help="Pixabay/Pexels 실사 배경·이미지 검색을 시도하지 않고 폴백으로 렌더 (SHORTS_NO_STOCK=1 과 같음)")
    args = ap.parse_args()

    global FONT_PATH
    if args.font:
        FONT_PATH = args.font

    json_path = Path(args.script)
    if not json_path.is_absolute():
        json_path = (Path.cwd() / json_path).resolve()
    if not json_path.is_file():
        raise SystemExit(f"대본 파일을 찾을 수 없습니다: {json_path}")

    script = json.loads(json_path.read_text(encoding="utf-8"))
    validate(script)

    slug = str(script["slug"])
    voice = script.get("voice") or "ko-KR-InJoonNeural"
    scenes = script["scenes"]
    total = len(scenes)

    work = BUILD / slug
    if work.exists() and not args.no_build_clean:
        shutil.rmtree(work)
    for sub in ("frames", "audio", "clips"):
        (work / sub).mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)

    log(f"폰트: {find_font()}")
    log(f"음성: {voice} · 장면 {total}개")

    out = DIST / f"{slug}.mp4"
    plans: list[BgPlan] = []
    if is_v2_script(scenes):
        no_stock = args.no_stock or os.environ.get("SHORTS_NO_STOCK", "").strip() not in ("", "0")
        tts_done, plans = render_v2(script, work, out, no_stock)
    else:
        tts_done = render_v1(script, work, out)
    write_meta(script, out, duration(out), [p.credit or SOLID_CREDIT for p in plans])

    info = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,codec_name",
        "-of", "default=noprint_wrappers=1", str(out),
    ]).stdout.strip().replace("\n", " ")
    log(f"완료: {out} ({out.stat().st_size / 1_048_576:.1f} MB · {duration(out):.1f}초 · {info})")
    log(f"메타: {out.with_name(out.stem + '-meta.txt')}")
    result = {
        "slug": slug,
        "video": str(out),
        "meta": str(out.with_name(out.stem + "-meta.txt")),
        "duration_sec": round(duration(out), 2),
        "size_bytes": out.stat().st_size,
        "scenes": tts_done,
    }
    if plans:                                  # V2 에서만 추가 필드(기존 필드는 그대로)
        result["backgrounds"] = [p.kind for p in plans]
    json.dump(
        result,
        sys.stdout,
        ensure_ascii=False,
    )
    print()


if __name__ == "__main__":
    main()
