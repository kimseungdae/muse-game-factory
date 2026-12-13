#!/usr/bin/env python3
"""입력 영상 제작: round9 복셀 걷기 30프레임을 크로마 그린 배경에
4배 Lanczos 확대 합성해 H.264 MP4(640x512, 24fps, 1.25초 루프)로 인코딩.

주의: 이 입력은 이미 승인된 프레임에서 만든 영상이다. 파이프라인
(샘플링/크로마키/앵커/양자화/이음새) 실증용이며, 생성 영상의
프레임 동일성 드리프트는 이 실험으로 검증되지 않는다.
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "round9" / "frames"
CHROMA = (0, 177, 64)  # #00B140
SCALE = 4


def main() -> int:
    frames = sorted(SRC.glob("walk_*.png"))
    assert len(frames) == 30, len(frames)
    with tempfile.TemporaryDirectory() as td:
        for i, p in enumerate(frames):
            img = Image.open(p).convert("RGBA")
            bg = Image.new("RGBA", img.size, CHROMA + (255,))
            bg.alpha_composite(img)
            bg.convert("RGB").resize(
                (img.width * SCALE, img.height * SCALE),
                Image.LANCZOS).save(Path(td) / f"{i:03d}.png")
        out = HERE / "input_walk_chroma.mp4"
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-framerate", "24",
             "-i", str(Path(td) / "%03d.png"),
             "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
             "-y", str(out)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
