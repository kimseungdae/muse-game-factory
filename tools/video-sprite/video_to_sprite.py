#!/usr/bin/env python3
"""video-to-sprite: 영상 -> 스프라이트 프레임 결정적 변환.

docs/asset-routes.md 비디오→스프라이트 규격 구현:
  1. 원본 메타데이터 기록 (ffprobe: 해상도/fps/길이/코덱 + 파일 해시)
  2. 타임스탬프 균등 샘플링으로 목표 프레임 수 추출 (ffmpeg -ss 정확 탐색)
  3. 배경 제거: 크로마키 (키 색상 거리 -> 커버리지 알파, 디스필)
  4. 고정 캔버스 발 앵커 정렬: 프레임별이 아니라 전체 중앙값 기준
     전역 이동만 적용한다 (프레임별 정렬은 걷기 바운스를 지운다)
  5. 공유 팔레트 양자화 (색상만, 알파 유지, 디더링 없음),
     내부 반투명은 불투명으로 스냅 (커버리지 규칙)
  6. 프레임 PNG + 스트립 시트 + GIF + 메타데이터 JSON 산출,
     루프 이음새(첫/마지막 IoU·앵커 차이) 측정 포함

모델 개입 없음. 같은 입력+파라미터면 같은 출력.
종료 코드: 0 통과 / 1 FAIL(빈 프레임 등) / 2 BLOCKED(입력·도구 문제).
표준 라이브러리 + Pillow + ffmpeg/ffprobe(시스템 도구)만 사용.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from PIL import Image  # noqa: E402

from sprite_common import coverage_downscale, frame_metrics, silhouette_iou  # noqa: E402

TOOL_VERSION = "1.0.0"


class Blocked(Exception):
    pass


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(path: Path) -> dict:
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise Blocked("ffmpeg/ffprobe 없음 — 설치는 사람 승인 후에만 한다")
    if not path.is_file():
        raise Blocked(f"입력 영상 없음: {path}")
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise Blocked(f"ffprobe 실패: {r.stderr.strip()[:300]}")
    info = json.loads(r.stdout)
    vs = next((s for s in info.get("streams", [])
               if s.get("codec_type") == "video"), None)
    if vs is None:
        raise Blocked("비디오 스트림 없음")
    num, _, den = (vs.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return {
        "file": path.name,
        "sha256": sha256_file(path),
        "width": vs.get("width"), "height": vs.get("height"),
        "codec": vs.get("codec_name"),
        "fps": round(fps, 3),
        "duration_s": round(float(info.get("format", {}).get("duration", 0)), 4),
        "nb_frames": vs.get("nb_frames"),
    }


def extract_frames(path: Path, timestamps: list[float],
                   tmp: Path) -> list[Image.Image]:
    frames = []
    for i, ts in enumerate(timestamps):
        out = tmp / f"raw_{i:03d}.png"
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{ts:.4f}", "-i", str(path),
             "-frames:v", "1", "-y", str(out)],
            capture_output=True, text=True)
        if r.returncode != 0 or not out.is_file():
            raise Blocked(f"프레임 추출 실패 t={ts}: {r.stderr.strip()[:200]}")
        frames.append(Image.open(out).convert("RGB"))
    return frames


def chroma_key(img: Image.Image, key: tuple[int, int, int],
               inner: float, outer: float) -> Image.Image:
    """키 색상 거리 -> 알파. inner 이내는 완전 투명, outer 이상 불투명,
    사이는 거리 비례 커버리지 알파. 그린 스필은 g를 max(r,b)로 눌러 제거."""
    kr, kg, kb = key
    px = img.load()
    out = Image.new("RGBA", img.size)
    op = out.load()
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            d = math.dist((r, g, b), (kr, kg, kb))
            if d <= inner:
                a = 0
            elif d >= outer:
                a = 255
            else:
                a = round(255 * (d - inner) / (outer - inner))
            if a and g > max(r, b):  # 디스필
                g = max(r, b)
            op[x, y] = (r, g, b, a)
    return out


def shared_palette_quantize(frames: list[Image.Image],
                            max_colors: int) -> tuple[list[Image.Image], list]:
    """전 프레임 공유 팔레트. 알파>=128 픽셀만으로 팔레트를 뽑아
    배경색이 경계에 새는 것을 막고, 색상만 최근접으로 매핑(알파 유지)."""
    strip = Image.new("RGB", (sum(f.width for f in frames), frames[0].height))
    x = 0
    for f in frames:
        solid = Image.new("RGB", f.size, (0, 0, 0))
        mask = f.split()[3].point(lambda a: 255 if a >= 128 else 0)
        solid.paste(f.convert("RGB"), (0, 0), mask)
        strip.paste(solid, (x, 0))
        x += f.width
    q = strip.quantize(colors=max_colors, method=Image.MEDIANCUT,
                       dither=Image.NONE)
    pal = q.getpalette()[:max_colors * 3]
    colors = [tuple(pal[i:i + 3]) for i in range(0, len(pal), 3)]
    colors = [c for c in colors if c != (0, 0, 0)] or colors
    cache: dict[tuple, tuple] = {}

    def nearest(c):
        if c not in cache:
            cache[c] = min(colors, key=lambda p: math.dist(c, p))
        return cache[c]

    out_frames = []
    for f in frames:
        px = f.load()
        out = Image.new("RGBA", f.size)
        op = out.load()
        for yy in range(f.height):
            for xx in range(f.width):
                r, g, b, a = px[xx, yy]
                if a == 0:
                    op[xx, yy] = (0, 0, 0, 0)
                else:
                    nr, ng, nb = nearest((r, g, b))
                    op[xx, yy] = (nr, ng, nb, a)
        out_frames.append(out)
    return out_frames, colors


def snap_interior_semi(frames: list[Image.Image]) -> list[Image.Image]:
    """내부 반투명은 불투명으로. 내부 정의는 art_check와 동일:
    8방향 이웃에 저커버리지(<128) 픽셀이 없는 반투명. 경계 띠는
    이웃에 저커버리지가 있어 보존된다. 띠가 두꺼우면 한 번으로
    안 끝나므로 변화가 없을 때까지 반복한다."""
    out_frames = []
    for f in frames:
        out = f.copy()
        for _ in range(16):
            ap = out.split()[3].load()
            px = out.load()
            changed = 0
            for y in range(out.height):
                for x in range(out.width):
                    r, g, b, a = px[x, y]
                    if 0 < a < 255 and all(
                            0 <= x + dx < out.width
                            and 0 <= y + dy < out.height
                            and ap[x + dx, y + dy] >= 128
                            for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                            if dx or dy):
                        px[x, y] = (r, g, b, 255)
                        changed += 1
            if not changed:
                break
        out_frames.append(out)
    return out_frames

def save_gif(frames: list[Image.Image], path: Path, fps: int) -> None:
    """투명 배경 GIF. disposal=2(프레임마다 지우고 그리기)를 강제한다.

    disposal이 없으면 이전 프레임이 지워지지 않아 겹쳐 보이는 잔상이
    생긴다 (2026-12-13 실증에서 실제 발생). 팔레트 모드로 바꿔
    투명 인덱스(255)를 지정하는 방식은 tools/postprocess와 동일하다.
    """
    converted = []
    for frame in frames:
        p = frame.convert("RGB").quantize(colors=255, method=Image.MEDIANCUT,
                                          dither=Image.NONE)
        alpha = frame.getchannel("A")
        mask = Image.new("L", frame.size)
        mask.putdata([255 if a < 128 else 0 for a in alpha.getdata()])
        p.paste(255, mask=mask)
        p.info["transparency"] = 255
        converted.append(p)
    converted[0].save(path, save_all=True, append_images=converted[1:],
                      duration=max(20, round(1000 / fps)), loop=0,
                      transparency=255, disposal=2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--name", default="walk")
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--width", type=int, default=160)
    ap.add_argument("--height", type=int, default=128)
    ap.add_argument("--anchor-x", type=int, default=74)
    ap.add_argument("--anchor-y", type=int, default=115)
    ap.add_argument("--max-colors", type=int, default=48)
    ap.add_argument("--chroma", default="00B140")
    ap.add_argument("--chroma-inner", type=float, default=60.0)
    ap.add_argument("--chroma-outer", type=float, default=140.0)
    ap.add_argument("--fps", type=int, default=24, help="출력 GIF fps")
    ap.add_argument("--source-note", default="",
                    help="입력 출처/라이선스 (생성 기록용)")
    args = ap.parse_args()

    src = Path(args.input)
    out_dir = Path(args.out_dir)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    try:
        meta_in = probe(src)
        dur = meta_in["duration_s"]
        if dur <= 0:
            raise Blocked("영상 길이를 알 수 없음")
        # 균등 샘플링: 각 구간 시작 타임스탬프 (루프 영상 전제).
        # 구간 중앙을 쓰면 ffmpeg가 pts<탐색시각 프레임을 버려
        # 마지막 구간에서 프레임이 안 나온다 (실측).
        timestamps = [round(dur * i / args.frames, 4)
                      for i in range(args.frames)]
        key = tuple(int(args.chroma[i:i + 2], 16) for i in (0, 2, 4))
        with tempfile.TemporaryDirectory() as td:
            raw = extract_frames(src, timestamps, Path(td))
        keyed = [chroma_key(f, key, args.chroma_inner, args.chroma_outer)
                 for f in raw]
        small = [coverage_downscale(f, (args.width, args.height))
                 for f in keyed]

        # 발 앵커 정렬: 전역 이동만 (중앙값 bottom/centroid -> 앵커)
        ms = [frame_metrics(f) for f in small]
        if any(m["bbox"] is None for m in ms):
            print("FAIL: 빈 프레임 존재 (크로마키 과다 제거 의심)",
                  file=sys.stderr)
            return 1
        med_bottom = statistics.median(m["bottom_y"] for m in ms)
        med_cx = statistics.median(m["centroid_x"] for m in ms)
        dx = round(args.anchor_x - med_cx)
        dy = round(args.anchor_y - med_bottom)
        aligned = []
        for f in small:
            canvas = Image.new("RGBA", (args.width, args.height))
            canvas.alpha_composite(f, (dx, dy))
            aligned.append(canvas)

        quantized, palette = shared_palette_quantize(aligned, args.max_colors)
        final = snap_interior_semi(quantized)

        paths = []
        for i, f in enumerate(final):
            p = frames_dir / f"{args.name}_{i:02d}.png"
            f.save(p)
            paths.append(p)
        sheet = Image.new("RGBA", (args.width * len(final), args.height))
        for i, f in enumerate(final):
            sheet.paste(f, (i * args.width, 0))
        sheet.save(out_dir / f"{args.name}_sheet.png")
        gif_frames = [f.resize((args.width * 3, args.height * 3),
                               Image.NEAREST) for f in final]
        save_gif(gif_frames, out_dir / f"{args.name}_x3.gif", args.fps)

        fm = [frame_metrics(f) for f in final]
        seam_iou = silhouette_iou(fm[0]["mask"], fm[-1]["mask"])
        metadata = {
            "tool": "video_to_sprite.py", "tool_version": TOOL_VERSION,
            "route": "video-to-sprite (docs/asset-routes.md)",
            "input": meta_in, "source_note": args.source_note,
            "params": {
                "frames": args.frames, "canvas": [args.width, args.height],
                "anchor": [args.anchor_x, args.anchor_y],
                "max_colors": args.max_colors, "chroma": args.chroma,
                "chroma_inner": args.chroma_inner,
                "chroma_outer": args.chroma_outer, "gif_fps": args.fps,
                "sampling": "uniform segment-start timestamps",
                "timestamps_s": timestamps,
                "global_align_shift_px": [dx, dy],
            },
            "palette_size": len(palette),
            "loop_seam": {
                "first_last_iou": None if seam_iou is None
                else round(seam_iou, 4),
                "anchor_bottom_diff_px": abs(fm[0]["bottom_y"]
                                             - fm[-1]["bottom_y"]),
                "centroid_x_diff_px": round(abs(fm[0]["centroid_x"]
                                                - fm[-1]["centroid_x"]), 2),
            },
            "outputs": [p.name for p in paths]
            + [f"{args.name}_sheet.png", f"{args.name}_x3.gif"],
            "visual_approved": False,
            "note": "VISUAL_APPROVED는 사람이 GIF를 보고 승인한 경우에만",
        }
        (out_dir / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print(json.dumps({"frames": len(final), "palette": len(palette),
                          "loop_seam": metadata["loop_seam"],
                          "shift": [dx, dy]}, ensure_ascii=False))
        return 0
    except Blocked as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
