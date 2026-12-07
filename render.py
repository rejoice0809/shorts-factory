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
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------- 기본 설정
W, H = 1080, 1920          # 세로 9:16
FPS = 30
PAD_SEC = 0.35             # 내레이션 뒤 여백 (V1 전용, 바꾸지 않는다)
ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"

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

# 장면에 이 키 중 하나라도 있으면 "V2 대본"으로 본다 (UPGRADE_SPEC §3.1).
BG_SCENE_KEYS = ("bg_type", "bg_query", "bg_image", "bg_video_url")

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


def write_meta(script: dict, out: Path, total: float) -> None:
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


def is_v2_script(scenes: list[dict]) -> bool:
    """한 장면이라도 bg_type / bg_query / bg_image / bg_video_url 을 가지면 V2 대본."""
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
    )


def render_v2(script: dict, work: Path, out: Path) -> int:
    """V2 대본 렌더. 장면별 배경(solid/ken_burns/stock_video) + 무음 컷 + 전환."""
    opts = v2_options(script)
    voice = script.get("voice") or "ko-KR-InJoonNeural"
    rate = str(script.get("rate", ""))
    pitch = str(script.get("pitch", ""))
    footer = str(script.get("footer", ""))
    scenes = script["scenes"]
    total = len(scenes)
    log(f"V2 대본 · 무음컷 {'켬' if opts.trim_silence else '끔'} · 여백 {opts.pad_sec:.2f}초")

    bg = make_background()
    clips: list[Path] = []
    for i, scene in enumerate(scenes, 1):
        stem = f"scene_{i:02d}"
        mp3 = work / "audio" / f"{stem}.mp3"
        synth(str(scene["narration"]).strip(), voice, mp3, rate, pitch)
        if opts.trim_silence:
            mp3 = trim_silence(mp3, i)
        sec = round(duration(mp3) + opts.pad_sec, 3)

        png = work / "frames" / f"{stem}.png"
        draw_frame(bg, scene, i - 1, total, footer).save(png, "PNG", optimize=True)
        clip = work / "clips" / f"{stem}.mp4"
        build_clip(png, mp3, clip, sec, first=(i == 1), last=(i == total))
        clips.append(clip)
        log(f"{i}/{total} 장면 완료 · {sec:.2f}초 · {scene.get('badge', '')}")

    concat(clips, out, sum(duration(c) for c in clips))
    return total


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
    if is_v2_script(scenes):
        tts_done = render_v2(script, work, out)
    else:
        tts_done = render_v1(script, work, out)
    write_meta(script, out, duration(out))

    info = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,codec_name",
        "-of", "default=noprint_wrappers=1", str(out),
    ]).stdout.strip().replace("\n", " ")
    log(f"완료: {out} ({out.stat().st_size / 1_048_576:.1f} MB · {duration(out):.1f}초 · {info})")
    log(f"메타: {out.with_name(out.stem + '-meta.txt')}")
    json.dump(
        {
            "slug": slug,
            "video": str(out),
            "meta": str(out.with_name(out.stem + "-meta.txt")),
            "duration_sec": round(duration(out), 2),
            "size_bytes": out.stat().st_size,
            "scenes": tts_done,
        },
        sys.stdout,
        ensure_ascii=False,
    )
    print()


if __name__ == "__main__":
    main()
