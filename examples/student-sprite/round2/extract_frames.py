#!/usr/bin/env python3
"""마젠타 배경 시트에서 캐릭터를 열 투영 클러스터로 분리한다.

균등 격자 분할은 캐릭터 간격이 불균일하면 검/가방을 잘라먹는다.
비배경 픽셀의 열 투영에서 빈 열 구간으로 클러스터를 나누고,
각 클러스터 bbox에 여백을 붙여 프레임 원본으로 저장한다.
"""
import sys
from pathlib import Path
from PIL import Image

def clusters(path, expected, out_dir, prefix, pad=6):
    img = Image.open(path).convert("RGB")
    w, h = img.size
    px = img.load()
    col_has = [False] * w
    for x in range(w):
        for y in range(0, h, 2):
            r, g, b = px[x, y]
            if not (r > 180 and g < 110 and b > 180):  # 마젠타 아님
                col_has[x] = True
                break
    # 기대 경계 근처에서 비배경 픽셀이 가장 적은 열을 경계로 잡는다.
    # 검처럼 옆 셀 쪽으로 뻗은 요소가 있어도 잘림이 최소인 지점을 찾는다.
    col_count = [0] * w
    for x in range(w):
        col_count[x] = sum(1 for y in range(0, h, 2)
                           if not (px[x, y][0] > 180 and px[x, y][1] < 110
                                   and px[x, y][2] > 180))
    bounds = [0]
    for i in range(1, expected):
        ideal = round(i * w / expected)
        lo, hi = max(1, ideal - 160), min(w - 1, ideal + 160)
        b = min(range(lo, hi), key=lambda x: (col_count[x], abs(x - ideal)))
        bounds.append(b)
        print(f"경계 {i}: ideal={ideal} 선택={b} 비배경열픽셀={col_count[b]}")
    bounds.append(w)
    runs = []
    for i in range(expected):
        seg = [x for x in range(bounds[i], bounds[i + 1]) if col_has[x]]
        if not seg:
            raise SystemExit(f"{path}: {i}번 셀 비어 있음")
        runs.append((min(seg), max(seg)))
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, (x0, x1) in enumerate(runs):
        # 세로 bbox
        ys = [y for y in range(h) for x in range(x0, x1 + 1, 2)
              if not (px[x, y][0] > 180 and px[x, y][1] < 110 and px[x, y][2] > 180)]
        y0, y1 = min(ys), max(ys)
        box = (max(0, x0 - pad), max(0, y0 - pad),
               min(w, x1 + pad + 1), min(h, y1 + pad + 1))
        p = out_dir / f"{prefix}_{i:02d}.png"
        crop = img.crop(box)
        # 프레임마다 캐릭터 높이를 540px로 정규화한다. 원본 시트에서
        # 자세마다 크기가 달라 64px 캔버스에서 작아지는 것을 막는다.
        scale = 540 / crop.height
        crop = crop.resize((round(crop.width * scale), 540), Image.NEAREST)
        crop.save(p)
        saved.append(str(p))
        print(p, box)
    return saved

if __name__ == "__main__":
    base = Path("examples/student-sprite/round2")
    walk = clusters(base / "candidates/media-generation-student-walk-round2-c-0-493f8224-6dcb-405a-b3a0-2d2160ba420a.png",
                    8, base / "raw", "walk")
    attack = clusters(base / "candidates/media-generation-student-attack-round2-c-0-d6edec1f-5165-41ed-8cc0-67a1c03fd254.png",
                      6, base / "raw", "attack")
    print(" ".join(walk + attack))
