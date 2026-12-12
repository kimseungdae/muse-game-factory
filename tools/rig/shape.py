#!/usr/bin/env python3
"""shape: 3D 스틱맨 뼈대에 부드러운 쉐이프를 입힌 포즈 가이드 렌더러.

실험 A 5라운드 (사용자 지시):
"스틱맨 뼈대 구현에서 거기서 바로 블록 처리 말고 쉐이프 처리해
 그리고 그 쉐이프 처리한걸로 사용자의 요청 이미지를 스프레이트
 이미지 만들어 달라고 처리해봐"

- 블록(복셀)도, 파츠 컷아웃도 아니다. 뼈대 관절에 캡슐/타원/테이퍼
  곡면 실루엣을 입혀 "형태만 있는 캐릭터"를 먼저 만든다.
- 부위별 의미 색상(머리카락/피부/블레이저/셔츠/넥타이/바지/가방/검)을
  평면으로 칠해, 이미지 생성 모델이 부위를 읽고 그 위에 실제 캐릭터
  디테일(얼굴, 옷 주름, 도트 질감)을 입힐 수 있게 한다.
- 쉐이프 시트를 레퍼런스로 생성 모델에 넘기는 것이 본선 경로다.
  동작/포즈/프레임 수는 뼈대가 보장하고, 그림 퀄리티는 생성 모델이 맡는다.

표준 라이브러리 + Pillow만 사용한다.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import rig  # noqa: E402
import rig3d  # noqa: E402

SS = 4  # 슈퍼샘플 배율 (부드러운 곡면 -> 커버리지 축소)
CANVAS = rig3d.CANVAS
CAMERA = rig3d.CAMERAS["side"]

# 의미 색상: 생성 모델이 부위를 구분할 수 있게 서로 멀리 떨어진 평면 색.
# 실제 최종 색이 아니라 "이 영역은 무엇인가"를 알려주는 라벨에 가깝다.
SEMANTIC = {
    "hair": (43, 38, 64),
    "skin": (246, 201, 162),
    "blazer": (45, 58, 102),
    "shirt": (245, 245, 242),
    "tie": (198, 52, 44),
    "trouser": (108, 112, 122),
    "shoe": (36, 36, 44),
    "pack": (150, 94, 52),
    "pack_flap": (178, 118, 70),
    "blade": (176, 198, 224),
    "grip": (96, 62, 36),
    "guard": (205, 158, 66),
}
FAR_FACTOR = 0.74  # 먼 쪽 팔다리 명도 (깊이 구분)


def _shade(color, factor):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def _capsule(d, a, b, w0, w1, color):
    """a에서 b로 가며 폭이 w0->w1로 테이퍼되는 부드러운 캡슐."""
    ax, ay = a[:2]
    bx, by = b[:2]
    dx, dy = bx - ax, by - ay
    length = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    # 옆면 곡선: 중간이 살짝 부푸는 베지에 근사 폴리곤
    pts = []
    steps = 14
    for i in range(steps + 1):
        t = i / steps
        w = (w0 + (w1 - w0) * t) / 2 * (1 + 0.10 * math.sin(math.pi * t))
        pts.append((ax + dx * t + nx * w, ay + dy * t + ny * w))
    for i in range(steps, -1, -1):
        t = i / steps
        w = (w0 + (w1 - w0) * t) / 2 * (1 + 0.10 * math.sin(math.pi * t))
        pts.append((ax + dx * t - nx * w, ay + dy * t - ny * w))
    d.polygon(pts, fill=color + (255,))
    for (cx, cy), w in ((a[:2], w0), (b[:2], w1)):
        r = w / 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (255,))


def _ellipse_rot(canvas, center, rx, ry, angle_deg, color):
    """회전 타원을 별도 레이어에 그려 합성한다."""
    size = int(2 * max(rx, ry)) + 8
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse([size / 2 - rx, size / 2 - ry, size / 2 + rx, size / 2 + ry],
              fill=color + (255,))
    rot = layer.rotate(angle_deg, resample=Image.BICUBIC, center=(size / 2, size / 2))
    canvas.alpha_composite(rot, (round(center[0] - size / 2),
                                 round(center[1] - size / 2)))


DEFAULT_STYLE = {"head_scale": 1.0, "limb_width_scale": 1.0,
                 "torso_width_scale": 1.0, "weapon_length_scale": 1.0,
                 "weapon_width_scale": 1.0, "pack_scale": 1.0}


def render_shape(pose: dict, camera: dict = CAMERA, style: dict = None) -> Image.Image:
    st = {**DEFAULT_STYLE, **(style or {})}
    """뼈대 포즈 하나를 쉐이프 캐릭터로 렌더 (SS 해상도 RGBA)."""
    pj = {k: (v[0] * SS, v[1] * SS, v[2])
          for k, v in rig3d.project_joints(rig3d.joints3d(pose), camera).items()}
    c = Image.new("RGBA", (CANVAS[0] * SS, CANVAS[1] * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    S = SS

    def col(name, side="near"):
        f = 1.0 if side == "near" else FAR_FACTOR
        return _shade(SEMANTIC[name], f)

    order = sorted(("near", "far"), key=lambda s: pj[f"shoulder_{s}"][2])

    def arm(side):
        _capsule(d, pj[f"shoulder_{side}"], pj[f"elbow_{side}"],
                 11 * st["limb_width_scale"] * S, 9 * st["limb_width_scale"] * S, col("blazer", side))
        _capsule(d, pj[f"elbow_{side}"], pj[f"wrist_{side}"],
                 9 * st["limb_width_scale"] * S, 7 * st["limb_width_scale"] * S, col("blazer", side))
        wx, wy = pj[f"wrist_{side}"][:2]
        r = 4.2 * st["limb_width_scale"] * S
        d.ellipse([wx - r, wy - r, wx + r, wy + r], fill=col("skin", side) + (255,))

    def leg(side):
        _capsule(d, pj[f"hip_{side}"], pj[f"knee_{side}"],
                 13 * st["limb_width_scale"] * S, 10 * st["limb_width_scale"] * S, col("trouser", side))
        _capsule(d, pj[f"knee_{side}"], pj[f"foot_{side}"],
                 10 * st["limb_width_scale"] * S, 7.5 * st["limb_width_scale"] * S, col("trouser", side))
        # 신발: 발끝 방향 타원
        fx, fy = pj[f"foot_{side}"][:2]
        _ellipse_rot(c, (fx + 3.5 * S, fy - 1 * S), 7 * S, 3.4 * S,
                     0, col("shoe", side))

    # 먼 쪽 팔다리
    arm(order[0])
    leg(order[0])

    # 가방: 몸통 뒤 둥근 사각 + 덮개
    hip, neck = pj["hip"], pj["neck"]
    mx, my = (hip[0] + neck[0]) / 2, (hip[1] + neck[1]) / 2
    lean_deg = math.degrees(pose["lean"])
    pack = Image.new("RGBA", (44 * S, 52 * S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pack)
    pd.rounded_rectangle([2 * S, 2 * S, 42 * S, 50 * S], 10 * S,
                         fill=SEMANTIC["pack"] + (255,))
    pd.rounded_rectangle([2 * S, 2 * S, 42 * S, 20 * S], 10 * S,
                         fill=SEMANTIC["pack_flap"] + (255,))
    pack = pack.rotate(-lean_deg, resample=Image.BICUBIC, expand=False)
    if st["pack_scale"] != 1.0:
        pack = pack.resize((round(pack.width * st["pack_scale"]),
                            round(pack.height * st["pack_scale"])), Image.BICUBIC)
    c.alpha_composite(pack, (round(mx - 15 * S - pack.width / 2),
                             round(my - pack.height / 2)))

    # 몸통: 골반(넓음) -> 어깨 테이퍼 캡슐 + 셔츠 V + 넥타이
    _capsule(d, (hip[0], hip[1] + 6 * S), (neck[0], neck[1] - 2 * S),
             25 * st["torso_width_scale"] * S, 23 * st["torso_width_scale"] * S, SEMANTIC["blazer"])
    # 골반 커버 (바지 상단)
    _capsule(d, (hip[0] - 2 * S, hip[1] + 8 * S), (hip[0] + 2 * S, hip[1] - 2 * S),
             24 * st["torso_width_scale"] * S, 23 * st["torso_width_scale"] * S, SEMANTIC["trouser"])
    _capsule(d, (hip[0], hip[1] + 2 * S), (neck[0], neck[1] - 2 * S),
             24 * st["torso_width_scale"] * S, 22 * st["torso_width_scale"] * S, SEMANTIC["blazer"])
    # 셔츠 삼각 + 넥타이 줄
    sx = neck[0] + 6 * S
    d.polygon([(sx - 5 * S, neck[1] - 1 * S), (sx + 6 * S, neck[1] + 1 * S),
               (sx + 1 * S, neck[1] + 15 * S)], fill=SEMANTIC["shirt"] + (255,))
    _capsule(d, (sx + 1 * S, neck[1] + 3 * S),
             (hip[0] + 7 * S, hip[1] - 4 * S), 4.5 * S, 3.5 * S, SEMANTIC["tie"])

    # 목 + 머리 (피부 타원 + 머리카락 캡)
    _capsule(d, neck, pj["head"], 8 * S, 8 * S, SEMANTIC["skin"])
    hx, hy = pj["head"][0] + 2 * S, pj["head"][1] - 5 * S
    head_ang = -math.degrees(pose["lean"] + pose["head_pitch"])
    _ellipse_rot(c, (hx, hy), 14.5 * st["head_scale"] * S, 16.5 * st["head_scale"] * S, head_ang, SEMANTIC["skin"])
    # 머리카락: 머리 위쪽을 덮는 큰 타원을 살짝 뒤/위로 어긋나게
    _ellipse_rot(c, (hx - 2.5 * S, hy - 4.5 * st["head_scale"] * S), 15 * st["head_scale"] * S, 15 * st["head_scale"] * S,
                 head_ang, SEMANTIC["hair"])
    # 얼굴 앞쪽 피부 복원 (머리카락이 얼굴을 다 덮지 않게)
    _ellipse_rot(c, (hx + 5.5 * st["head_scale"] * S, hy + 3 * S), 9.5 * st["head_scale"] * S, 12 * st["head_scale"] * S,
                 head_ang, SEMANTIC["skin"])
    # 앞머리 경계
    _ellipse_rot(c, (hx + 3 * S, hy - 8 * st["head_scale"] * S), 11 * st["head_scale"] * S, 8 * st["head_scale"] * S,
                 head_ang, SEMANTIC["hair"])

    # 가까운 다리 -> 검 -> 가까운 팔
    leg(order[1])
    wr = pj["wrist_near"]
    _tip = pj["sword_tip"]
    tip = (wr[0] + (_tip[0] - wr[0]) * st["weapon_length_scale"],
           wr[1] + (_tip[1] - wr[1]) * st["weapon_length_scale"], _tip[2])
    dx, dy = tip[0] - wr[0], tip[1] - wr[1]
    length = max(1.0, math.hypot(dx, dy))
    ux, uy = dx / length, dy / length
    guard_at = (wr[0] + ux * 5 * S, wr[1] + uy * 5 * S)
    _capsule(d, (wr[0] - ux * 4 * S, wr[1] - uy * 4 * S), guard_at,
             4.5 * S, 4.5 * S, SEMANTIC["grip"])
    _capsule(d, (guard_at[0] - uy * 5 * S, guard_at[1] + ux * 5 * S),
             (guard_at[0] + uy * 5 * S, guard_at[1] - ux * 5 * S),
             3.5 * S, 3.5 * S, SEMANTIC["guard"])
    _capsule(d, guard_at, tip, 5.5 * st["weapon_width_scale"] * S, 1.2 * st["weapon_width_scale"] * S, SEMANTIC["blade"])
    arm(order[1])
    return c


def shape_frames(name: str, n: int, style: dict = None) -> list[Image.Image]:
    return [render_shape(p, style=style) for p in rig3d.poses3d(name, n)]


def make_sheet(frames: list[Image.Image], cols: int, cell_scale: int = 3,
               bg=(255, 255, 255)) -> Image.Image:
    """쉐이프 프레임들을 격자 시트로. 셀 크기는 CANVAS*cell_scale 고정."""
    rows = math.ceil(len(frames) / cols)
    cw, ch = CANVAS[0] * cell_scale, CANVAS[1] * cell_scale
    sheet = Image.new("RGB", (cols * cw, rows * ch), bg)
    for i, f in enumerate(frames):
        cell = f.resize((cw, ch), Image.LANCZOS)
        base = Image.new("RGBA", (cw, ch), bg + (255,))
        base.alpha_composite(cell)
        sheet.paste(base.convert("RGB"), ((i % cols) * cw, (i // cols) * ch))
    return sheet


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="뼈대+쉐이프 포즈 가이드 렌더")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
    from sprite_common import coverage_downscale
    groups = {}
    for name, n, fps in (("walk", 30, 24), ("attack", 18, 24)):
        frames = shape_frames(name, n)
        small = [coverage_downscale(f, CANVAS) for f in frames]
        groups[name] = small
        rig.save_gif(small, out / f"shape_{name}_x3.gif", fps)
        # 생성 레퍼런스용 청크 시트 (6프레임씩, 3x2)
        for s in range(0, n, 6):
            chunk = frames[s:s + 6]
            make_sheet(chunk, cols=3).save(
                out / f"shape_{name}_{s:02d}-{s + len(chunk) - 1:02d}.png")
    rig.contact_sheet(groups, out / "shape_contact_sheet.png", cols=10)
    print(f"done: shape sheets -> {out}")
