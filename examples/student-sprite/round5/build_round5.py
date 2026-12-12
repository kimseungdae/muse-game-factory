#!/usr/bin/env python3
"""실험 A 5라운드: 뼈대 -> 쉐이프 -> (생성 모델) 스프라이트.

사용자 지시: "스틱맨 뼈대 구현에서 거기서 바로 블록 처리 말고 쉐이프
처리해 그리고 그 쉐이프 처리한걸로 사용자의 요청 이미지를 스프레이트
이미지 만들어 달라고 처리해봐"

이 스크립트는 쉐이프 단계까지를 결정적으로 산출한다:
- 걷기 30/공격 18프레임 쉐이프 프레임 (커버리지 축소 + 팔레트 양자화)
- 생성 레퍼런스용 청크 시트 (6프레임씩 3x2, 흰 배경)
- 쉐이프 GIF, 컨택트시트, 실제 표시 크기 비교 이미지

생성 모델 변환 단계는 이 스크립트 밖(에이전트 이미지 도구)에서 수행하고
결과를 candidates/에 넣은 뒤 같은 후처리/검증을 돌린다.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "rig"))
sys.path.insert(0, str(ROOT / "tools" / "lib"))
import rig  # noqa: E402
import shape  # noqa: E402
from sprite_common import coverage_downscale, quantize_preserve_alpha  # noqa: E402

OUT = Path(__file__).parent
CANVAS = shape.CANVAS


def actual_size_comparison() -> None:
    """실제 게임 표시 높이 44/60/80px, 어두운 배경에서 후보 비교."""
    sources = [
        ("shape-r5", OUT / "frames" / "walk_07.png"),
        ("cutout-a-r4", OUT.parent / "round4/cutout-a/frames/walk_07.png"),
        ("cutout-b-r4", OUT.parent / "round4/cutout-b/frames/walk_07.png"),
        ("voxel-r4", OUT.parent / "round4/voxel-diag/frames/walk_07.png"),
    ]
    heights = [44, 60, 80]
    cell_w, label_h, pad = 150, 18, 10
    img = Image.new("RGB", (cell_w * len(heights) + pad * 2,
                            (max(heights) + label_h + pad) * len(sources) + pad),
                    (24, 26, 38))
    d = ImageDraw.Draw(img)
    for r, (name, path) in enumerate(sources):
        if not path.exists():
            continue
        frame = Image.open(path).convert("RGBA")
        y0 = pad + r * (max(heights) + label_h + pad)
        d.text((pad, y0), name, fill=(230, 230, 230))
        for c, h in enumerate(heights):
            w = round(frame.width * h / frame.height)
            small = frame.resize((w, h), Image.LANCZOS)
            x = pad + c * cell_w + (cell_w - w) // 2
            y = y0 + label_h + (max(heights) - h)
            img.paste(small, (x, y), small)
            d.text((pad + c * cell_w + 4, y0 + label_h), f"{h}px",
                   fill=(160, 165, 180))
    img.save(OUT / "actual_size_comparison.png")


def main() -> None:
    shape_dir = OUT / "shape"
    frames_dir = OUT / "frames"
    shape_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    groups, all_small = {}, []
    for name, n, fps in (("walk", 30, 24), ("attack", 18, 24)):
        hires = shape.shape_frames(name, n)
        small = [coverage_downscale(f, CANVAS) for f in hires]
        groups[name] = small
        all_small += small
        for s in range(0, n, 6):
            chunk = hires[s:s + 6]
            shape.make_sheet(chunk, cols=3).save(
                shape_dir / f"shape_{name}_{s:02d}-{s + len(chunk) - 1:02d}.png")
    quantized = quantize_preserve_alpha(all_small, max_colors=24)
    pos = 0
    for name, n, fps in (("walk", 30, 24), ("attack", 18, 24)):
        q = quantized[pos:pos + n]
        pos += n
        groups[name] = q
        for i, f in enumerate(q):
            f.save(frames_dir / f"{name}_{i:02d}.png")
        rig.save_gif(q, OUT / f"shape_{name}_x3.gif", fps)
    rig.contact_sheet(groups, OUT / "shape_contact_sheet.png", cols=10)
    actual_size_comparison()
    print(f"done: round5 shape walk 30 / attack 18 -> {OUT}")


if __name__ == "__main__":
    main()
