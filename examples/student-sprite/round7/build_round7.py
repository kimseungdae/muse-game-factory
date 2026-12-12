#!/usr/bin/env python3
"""실험 A 7라운드: 자체 sprite-forge 도구로 쉐이프 -> 도트 스프라이트.

사용자 지시: "Pixellab 전용도구도 결국 규칙이 있고 방법이 있는거잖아
그걸 우리가 만들면 되는거지"

외부 생성 도구 없이 tools/sprite-forge/forge.py 규칙 렌더링으로
걷기 30/공격 18프레임을 산출하고 실제 표시 크기 비교 이미지를 만든다.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).parent


def actual_size_comparison() -> None:
    sources = [
        ("forge-r7", OUT / "frames" / "walk_07.png"),
        ("forge-r6-chibi", OUT.parent / "round6/frames/walk_07.png"),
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
    subprocess.run([sys.executable, str(ROOT / "tools/sprite-forge/forge.py"),
                    "--out", str(OUT)], check=True)
    actual_size_comparison()
    print(f"done: round7 sprite-forge -> {OUT}")


if __name__ == "__main__":
    main()
