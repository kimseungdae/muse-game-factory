#!/usr/bin/env python3
"""rig: 스틱맨 뼈대(스켈레톤) 포즈 시퀀스 + 파츠 컷아웃 렌더러.

접근 전환 (실험 A 3라운드, 사용자 제안):
생성 모델에게 동작 전체를 맡기지 않는다. 관절/본 규격을 먼저 고정하고
걷기/공격 포즈 시퀀스를 수식·키프레임 보간으로 만든 뒤, 그 뼈대에
캐릭터 파츠 이미지(머리/몸통/팔/다리/가방/검)를 입힌다.

- 뼈대만 그린 스틱맨 시트/GIF를 먼저 산출해 동작 자체를 검증한다.
- 파츠는 한 번 생성한 이미지 시트에서 분리해 재사용하므로 프레임 간
  캐릭터 동일성이 구조적으로 보장된다.
- 파츠 회전은 NEAREST 리샘플 + 공유 팔레트 양자화 + 알파 이진화로
  픽셀 격자 깨짐을 완화한다 (완전 제거는 아님, lessons 참조).

표준 라이브러리 + Pillow만 사용한다.
"""
from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw

# ---------------------------------------------------------------- 규격
CANVAS = 128                 # 프레임 캔버스 (64에서 확대: 근거는 spec 참조)
ANCHOR = (64, 118)           # 발 접지점 (x, y)
BONES = {                    # 본 길이 px (캔버스 기준)
    "spine": 26,             # 골반 -> 목
    "neck": 6,               # 목 -> 머리 중심
    "upper_arm": 15,
    "forearm": 14,
    "thigh": 17,
    "shin": 17,
}
PART_HEIGHT = {              # 파츠 이미지 목표 높이 (본 길이 + 겹침 여유)
    "head": 38, "torso": 34, "upper_arm": 18, "forearm": 17,
    "thigh": 20, "shin": 21, "backpack": 32,
}
SWORD_LENGTH = 36
# 파츠 피벗 (파츠 bbox 내 상대 좌표). 사지는 위쪽 관절이 피벗.
PART_PIVOT = {
    "head": (0.46, 0.94), "torso": (0.50, 0.96),
    "upper_arm": (0.50, 0.10), "forearm": (0.50, 0.08),
    "thigh": (0.50, 0.08), "shin": (0.42, 0.06),
    "backpack": (0.50, 0.50), "sword": (0.14, 0.50),
}
FAR_SHADE = 0.72             # 먼 쪽 팔다리 명도 배율 (깊이 구분)


# ---------------------------------------------------------------- 포즈
def _walk_pose(i: int, n: int) -> dict:
    """걷기 한 사이클. 각도는 수직 아래 방향 기준 시계방향(+x) 라디안."""
    t = 2 * math.pi * i / n
    s = math.sin(t)
    pose = {
        "hip_dx": 0.0,
        "hip_dy": -2.2 * (0.5 - 0.5 * math.cos(2 * t)),   # 두 번 바운스
        "lean": 0.10 + 0.035 * math.sin(2 * t),           # 몸통 전경+흔들림
        "head": -0.06 + 0.03 * math.sin(2 * t + 0.6),
    }
    for side, ph in (("near", t), ("far", t + math.pi)):
        swing = math.sin(ph)
        pose[f"thigh_{side}"] = 0.58 * swing
        # 무릎: 다리가 앞으로 넘어올 때(스윙 구간) 크게 굽힌다
        pose[f"knee_{side}"] = 0.12 + 0.85 * max(0.0, math.sin(ph - 2.2)) ** 1.5
        pose[f"shin_{side}"] = pose[f"thigh_{side}"] - pose[f"knee_{side}"]
        # 팔은 같은 쪽 다리와 반대 스윙
        pose[f"upper_arm_{side}"] = -0.48 * swing
        pose[f"forearm_{side}"] = pose[f"upper_arm_{side}"] + 0.55 + 0.18 * math.sin(ph + 0.8)
    # 검은 가까운 손에 쥐고 아래-앞으로 늘어뜨린다
    pose["sword"] = pose["forearm_near"] + 1.15
    return pose


# 공격 키프레임: (시점 0..1, 포즈) 예비 -> 휘두름 -> 팔로스루 -> 회복
_ATTACK_KEYS = [
    (0.00, dict(hip_dx=0, hip_dy=0, lean=0.08, head=-0.04,
                thigh_near=0.18, shin_near=-0.10, thigh_far=-0.22, shin_far=-0.30,
                upper_arm_near=-0.30, forearm_near=0.45,
                upper_arm_far=0.25, forearm_far=0.70, sword=0.9)),
    (0.28, dict(hip_dx=-4, hip_dy=3, lean=-0.22, head=0.10,          # 예비: 뒤로 젖힘
                thigh_near=0.30, shin_near=-0.25, thigh_far=-0.35, shin_far=-0.55,
                upper_arm_near=-1.55, forearm_near=-2.15,
                upper_arm_far=0.55, forearm_far=0.95, sword=-2.5)),
    (0.50, dict(hip_dx=5, hip_dy=2, lean=0.42, head=-0.18,           # 휘두름 정점
                thigh_near=0.62, shin_near=0.05, thigh_far=-0.55, shin_far=-0.85,
                upper_arm_near=0.85, forearm_near=1.05,
                upper_arm_far=-0.65, forearm_far=0.10, sword=1.35)),
    (0.68, dict(hip_dx=6, hip_dy=3, lean=0.50, head=-0.20,           # 팔로스루
                thigh_near=0.68, shin_near=0.02, thigh_far=-0.62, shin_far=-0.95,
                upper_arm_near=0.55, forearm_near=0.35,
                upper_arm_far=-0.80, forearm_far=-0.05, sword=1.9)),
    (1.00, dict(hip_dx=0, hip_dy=0, lean=0.08, head=-0.04,           # 회복
                thigh_near=0.18, shin_near=-0.10, thigh_far=-0.22, shin_far=-0.30,
                upper_arm_near=-0.30, forearm_near=0.45,
                upper_arm_far=0.25, forearm_far=0.70, sword=0.9)),
]


def _ease(u: float) -> float:
    return u * u * (3 - 2 * u)


def _attack_pose(i: int, n: int) -> dict:
    t = i / max(1, n - 1)
    for (t0, p0), (t1, p1) in zip(_ATTACK_KEYS, _ATTACK_KEYS[1:]):
        if t0 <= t <= t1:
            u = _ease((t - t0) / (t1 - t0)) if t1 > t0 else 0.0
            # 휘두름 구간(예비->정점)은 가속 이징으로 빠르게
            if t0 == 0.28:
                u = ((t - t0) / (t1 - t0)) ** 1.6
            return {k: p0[k] + (p1[k] - p0[k]) * u for k in p0}
    return dict(_ATTACK_KEYS[-1][1])


def poses(name: str, n: int) -> list[dict]:
    fn = _walk_pose if name == "walk" else _attack_pose
    return [fn(i, n) for i in range(n)]


def joints(pose: dict) -> dict:
    """포즈 각도 -> 관절 좌표 (FK). 각도 0 = 수직 아래, + = 앞(+x)."""
    ax, ay = ANCHOR
    hip = (ax + pose["hip_dx"], ay - BONES["thigh"] - BONES["shin"] + 4 + pose["hip_dy"])
    lean = pose["lean"]
    neck = (hip[0] + math.sin(lean) * BONES["spine"],
            hip[1] - math.cos(lean) * BONES["spine"])
    head_c = (neck[0] + math.sin(lean + pose["head"]) * BONES["neck"],
              neck[1] - math.cos(lean + pose["head"]) * BONES["neck"])
    j = {"hip": hip, "neck": neck, "head": head_c}
    for side in ("near", "far"):
        dx = 2.5 if side == "near" else -2.5
        sh = (neck[0] + dx, neck[1] + 3)
        el = (sh[0] + math.sin(pose[f"upper_arm_{side}"]) * BONES["upper_arm"],
              sh[1] + math.cos(pose[f"upper_arm_{side}"]) * BONES["upper_arm"])
        wr = (el[0] + math.sin(pose[f"forearm_{side}"]) * BONES["forearm"],
              el[1] + math.cos(pose[f"forearm_{side}"]) * BONES["forearm"])
        hp = (hip[0] + dx * 0.7, hip[1] + 1)
        kn = (hp[0] + math.sin(pose[f"thigh_{side}"]) * BONES["thigh"],
              hp[1] + math.cos(pose[f"thigh_{side}"]) * BONES["thigh"])
        ft = (kn[0] + math.sin(pose[f"shin_{side}"]) * BONES["shin"],
              kn[1] + math.cos(pose[f"shin_{side}"]) * BONES["shin"])
        j[f"shoulder_{side}"], j[f"elbow_{side}"], j[f"wrist_{side}"] = sh, el, wr
        j[f"hip_{side}"], j[f"knee_{side}"], j[f"foot_{side}"] = hp, kn, ft
    return j


# ---------------------------------------------------------------- 파츠 추출
def extract_parts(sheet_path: Path) -> dict[str, Image.Image]:
    """흰 배경 파츠 시트에서 연결 요소로 파츠를 분리한다.

    배치는 2행 4열(머리/몸통/위팔/아래팔, 허벅지/종아리/가방/검) 전제.
    흰 구멍(눈·셔츠)은 bbox 가장자리 flood fill로 메운다.
    """
    im = Image.open(sheet_path).convert("RGB")
    w, h = im.size
    px = im.load()
    mask = [[not (px[x, y][0] > 242 and px[x, y][1] > 242 and px[x, y][2] > 242)
             for x in range(w)] for y in range(h)]
    seen = [[False] * w for _ in range(h)]
    comps = []
    for y in range(h):
        for x in range(w):
            if mask[y][x] and not seen[y][x]:
                q, pts = deque([(x, y)]), []
                seen[y][x] = True
                while q:
                    cx, cy = q.popleft()
                    pts.append((cx, cy))
                    for nx, ny in ((cx+1, cy), (cx-1, cy), (cx, cy+1), (cx, cy-1)):
                        if 0 <= nx < w and 0 <= ny < h and mask[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            q.append((nx, ny))
                if len(pts) > 800:
                    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
                    comps.append((min(xs), min(ys), max(xs), max(ys), set(pts)))
    comps.sort(key=lambda c: (c[1] // (h // 2), c[0]))   # 행 우선, 열 순
    names = ["head", "torso", "upper_arm", "forearm",
             "thigh", "shin", "backpack", "sword"]
    if len(comps) != len(names):
        raise ValueError(f"파츠 {len(names)}개 기대, {len(comps)}개 검출")
    parts = {}
    for name, (x0, y0, x1, y1, pts) in zip(names, comps):
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        part = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        pp = part.load()
        for (x, y) in pts:
            pp[x - x0, y - y0] = px[x, y] + (255,)
        # 내부 흰 구멍 메우기: bbox 가장자리에서 닿지 않는 투명 = 구멍
        outside = [[False] * bw for _ in range(bh)]
        q = deque()
        for x in range(bw):
            q += [(x, 0), (x, bh - 1)]
        for y in range(bh):
            q += [(0, y), (bw - 1, y)]
        while q:
            cx, cy = q.popleft()
            if outside[cy][cx] or pp[cx, cy][3] > 0:
                continue
            outside[cy][cx] = True
            for nx, ny in ((cx+1, cy), (cx-1, cy), (cx, cy+1), (cx, cy-1)):
                if 0 <= nx < bw and 0 <= ny < bh:
                    q.append((nx, ny))
        for y in range(bh):
            for x in range(bw):
                if pp[x, y][3] == 0 and not outside[y][x]:
                    pp[x, y] = px[x0 + x, y0 + y] + (255,)
        parts[name] = _scale_part(name, part)
    return parts


def _scale_part(name: str, part: Image.Image) -> Image.Image:
    if name == "sword":
        w = SWORD_LENGTH
        h = max(4, round(part.height * w / part.width))
    else:
        h = PART_HEIGHT[name]
        w = max(4, round(part.width * h / part.height))
    return part.resize((w, h), Image.NEAREST)


def _shade(part: Image.Image, factor: float) -> Image.Image:
    out = part.copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            if a:
                px[x, y] = (int(r * factor), int(g * factor), int(b * factor), a)
    return out


# ---------------------------------------------------------------- 렌더
def _paste(canvas: Image.Image, part: Image.Image, pivot_name: str,
           at: tuple[float, float], angle_rad: float, pointing: str = "down"):
    """파츠 피벗을 at에 놓고 회전해 붙인다.

    pointing="down": 파츠가 아래를 향한 원본, angle 0=수직 아래, +=앞으로 기울기.
    pointing="right": 파츠가 오른쪽을 향한 원본(검), angle 0=수평 오른쪽,
    +=아래로 기울기.
    피벗을 정사각 캔버스 중심에 놓고 회전시켜 피벗 오차를 없앤다.
    """
    deg = math.degrees(angle_rad)
    fx, fy = PART_PIVOT[pivot_name]
    # 피벗에서 가장 먼 모서리까지의 거리의 2배 (회전 시 잘림 방지)
    reach = max(math.hypot(fx * part.width, fy * part.height),
                math.hypot((1 - fx) * part.width, fy * part.height),
                math.hypot(fx * part.width, (1 - fy) * part.height),
                math.hypot((1 - fx) * part.width, (1 - fy) * part.height))
    size = int(2 * reach) + 4
    if size % 2:
        size += 1
    sq = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sq.alpha_composite(part, (round(size / 2 - fx * part.width),
                              round(size / 2 - fy * part.height)))
    rot = sq.rotate(deg if pointing == 'down' else -deg, resample=Image.NEAREST,
                    center=(size / 2, size / 2))
    canvas.alpha_composite(rot, (round(at[0] - size / 2),
                                 round(at[1] - size / 2)))


def render_frame(parts: dict, pose: dict) -> Image.Image:
    j = joints(pose)
    c = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    far = {k: _shade(v, FAR_SHADE) for k, v in parts.items()}
    lean = pose["lean"]
    # 먼 쪽 팔다리 -> 가방 -> 몸통 -> 머리 -> 가까운 다리 -> 검 -> 가까운 팔
    _paste(c, far["upper_arm"], "upper_arm", j["shoulder_far"], pose["upper_arm_far"])
    _paste(c, far["forearm"], "forearm", j["elbow_far"], pose["forearm_far"])
    _paste(c, far["thigh"], "thigh", j["hip_far"], pose["thigh_far"])
    _paste(c, far["shin"], "shin", j["knee_far"], pose["shin_far"])
    bp = ((j["hip"][0] + j["neck"][0]) / 2 - 13, (j["hip"][1] + j["neck"][1]) / 2 - 2)
    _paste(c, parts["backpack"], "backpack", bp, lean)
    _paste(c, parts["torso"], "torso", (j["hip"][0], j["hip"][1] + 4), lean)
    _paste(c, parts["head"], "head", (j["neck"][0] + 2, j["neck"][1] + 2),
           lean + pose["head"])
    _paste(c, parts["thigh"], "thigh", j["hip_near"], pose["thigh_near"])
    _paste(c, parts["shin"], "shin", j["knee_near"], pose["shin_near"])
    _paste(c, parts["sword"], "sword", j["wrist_near"],
           pose["sword"] - math.pi / 2, pointing="right")
    _paste(c, parts["upper_arm"], "upper_arm", j["shoulder_near"], pose["upper_arm_near"])
    _paste(c, parts["forearm"], "forearm", j["elbow_near"], pose["forearm_near"])
    return c


def render_stickman(pose: dict) -> Image.Image:
    j = joints(pose)
    c = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    bones = [("hip", "neck"), ("neck", "head")]
    for side in ("near", "far"):
        bones += [(f"shoulder_{side}", f"elbow_{side}"),
                  (f"elbow_{side}", f"wrist_{side}"),
                  (f"hip_{side}", f"knee_{side}"),
                  (f"knee_{side}", f"foot_{side}")]
    for a, b in bones:
        d.line([j[a], j[b]], fill=(40, 40, 60, 255), width=3)
    # 검 방향선
    wr = j["wrist_near"]
    tip = (wr[0] + math.sin(pose["sword"]) * SWORD_LENGTH,
           wr[1] + math.cos(pose["sword"]) * SWORD_LENGTH)
    d.line([wr, tip], fill=(200, 60, 60, 255), width=3)
    for name, p in j.items():
        r = 3 if name == "head" else 2
        d.ellipse([p[0]-r, p[1]-r, p[0]+r, p[1]+r], fill=(220, 40, 40, 255))
    d.ellipse([j["head"][0]-13, j["head"][1]-16, j["head"][0]+13, j["head"][1]+10],
              outline=(40, 40, 60, 255), width=2)
    return c


def _wh() -> tuple[int, int]:
    return CANVAS if isinstance(CANVAS, tuple) else (CANVAS, CANVAS)


def quantize_shared(frames: list[Image.Image], max_colors: int = 24) -> list[Image.Image]:
    """전 프레임 공유 팔레트로 양자화 + 알파 이진화."""
    W, H = _wh()
    strip = Image.new("RGB", (W * len(frames), H), (255, 0, 255))
    for i, f in enumerate(frames):
        strip.paste(f, (i * W, 0), f)
    pal = strip.quantize(colors=max_colors, method=Image.MEDIANCUT)
    palette = pal.getpalette()
    out = []
    for i, f in enumerate(frames):
        q = pal.crop((i * W, 0, (i + 1) * W, H)).convert("RGB")
        alpha = f.split()[3].point(lambda a: 255 if a > 0 else 0)
        img = q.convert("RGBA")
        img.putalpha(alpha)
        # 투명 픽셀 색상 제거 (색상 수 측정 오염 방지)
        px = img.load()
        for y in range(H):
            for x in range(W):
                if px[x, y][3] == 0:
                    px[x, y] = (0, 0, 0, 0)
        out.append(img)
    return out


def save_gif(frames: list[Image.Image], path: Path, fps: int, scale: int = 3):
    big = []
    for f in frames:
        bg = Image.new("RGBA", f.size, (240, 240, 240, 255))
        bg.alpha_composite(f)
        big.append(bg.convert("RGB").resize(
            (f.width * scale, f.height * scale), Image.NEAREST))
    big[0].save(path, save_all=True, append_images=big[1:],
                duration=round(1000 / fps), loop=0)


def contact_sheet(groups: dict[str, list[Image.Image]], path: Path, cols: int = 10):
    rows = []
    for name, frames in groups.items():
        for s in range(0, len(frames), cols):
            rows.append(frames[s:s + cols])
    W, H = _wh()
    sheet = Image.new("RGBA", (cols * W, len(rows) * H), (235, 235, 235, 255))
    for r, row in enumerate(rows):
        for i, f in enumerate(row):
            sheet.alpha_composite(f, (i * W, r * H))
    sheet.convert("RGB").save(path)


def build(sheet_path: Path, out_dir: Path, walk_n=30, attack_n=18,
          walk_fps=24, attack_fps=24) -> dict:
    parts = extract_parts(sheet_path)
    (out_dir / "parts").mkdir(parents=True, exist_ok=True)
    for name, p in parts.items():
        p.save(out_dir / "parts" / f"{name}.png")
    result = {}
    all_frames = []
    groups, stick_groups = {}, {}
    for name, n, fps in (("walk", walk_n, walk_fps), ("attack", attack_n, attack_fps)):
        ps = poses(name, n)
        frames = [render_frame(parts, p) for p in ps]
        stick = [render_stickman(p) for p in ps]
        groups[name], stick_groups[name] = frames, stick
        all_frames += frames
        result[name] = {"frames": n, "fps": fps,
                        "poses": [{k: round(v, 4) for k, v in p.items()} for p in ps]}
    quantized = quantize_shared(all_frames)
    pos = 0
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for name, n, fps in (("walk", walk_n, walk_fps), ("attack", attack_n, attack_fps)):
        q = quantized[pos:pos + n]; pos += n
        groups[name] = q
        for i, f in enumerate(q):
            f.save(frames_dir / f"{name}_{i:02d}.png")
        save_gif(q, out_dir / f"{name}_x3.gif", fps)
        save_gif(stick_groups[name], out_dir / f"stickman_{name}_x3.gif", fps)
    contact_sheet(groups, out_dir / "contact_sheet.png")
    contact_sheet(stick_groups, out_dir / "stickman_sheet.png")
    (out_dir / "poses.json").write_text(
        json.dumps({"canvas": CANVAS, "anchor": ANCHOR, "bones": BONES,
                    "animations": result}, ensure_ascii=False, indent=1))
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="뼈대+파츠 컷아웃 렌더")
    ap.add_argument("--sheet", required=True, help="파츠 시트 이미지")
    ap.add_argument("--out", required=True, help="산출 디렉터리")
    ap.add_argument("--walk-frames", type=int, default=30)
    ap.add_argument("--attack-frames", type=int, default=18)
    a = ap.parse_args()
    build(Path(a.sheet), Path(a.out), a.walk_frames, a.attack_frames)
    print(f"done: walk {a.walk_frames} / attack {a.attack_frames} -> {a.out}")
