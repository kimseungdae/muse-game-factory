#!/usr/bin/env python3
"""rig3d: 3D 스틱맨 뼈대 + 카메라 투영 + 이미지 입히기.

사용자 제안 (실험 A 3라운드):
"포즈는 3d 스틱맨을 만들고 카메라 시점 맞춰서 스샷 찍고 거기에
이미지를 입히는 방식이면 어때?"

- 관절/본을 3D 좌표(x=전진, y=위, z=측면)로 정의하고 걷기/공격
  포즈 시퀀스를 수식·키프레임 보간으로 생성한다.
- 카메라는 규격으로 고정한다(방위각/앙각/배율). 방향별 포즈
  (측면/정면/후면/대각)는 동작을 다시 만들지 않고 카메라만 돌려 얻는다.
- 프레임별 스틱맨 스샷(포즈 가이드)을 먼저 산출해 동작을 검증한다.
- 이미지 입히기 방식:
  (c) 2D 파츠 컷아웃을 3D 관절 투영 좌표에 배치 — 본선.
      투영된 본 방향으로 회전, 투영 길이로 축소(foreshortening),
      깊이로 명도/그리기 순서 결정.
  (b) 3D 파츠 캡슐 렌더링 — 비교용. 본을 굵은 캡슐로 그리고
      옷 색을 입힌 뒤 도트 후처리.
  (a) 포즈 가이드를 레퍼런스로 이미지 생성/편집 — 비교용, 별도 기록.

표준 라이브러리 + Pillow만 사용한다.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

import rig  # 같은 디렉터리의 2D 파츠 추출/양자화/GIF 유틸 재사용

CANVAS = (160, 128)           # 검 휘두름 폭 확보 (공격 x 스팬 142px 실측)
ANCHOR = (74, 115)            # 발 접지점 화면 좌표
SCALE = 1.0                   # 월드 단위 = px (카메라 배율은 여기에 흡수)

# 본 길이 (월드 단위 = px). 캐릭터 총 높이 약 104px / 128 캔버스.
BONES = {"spine": 30, "neck": 7, "upper_arm": 17, "forearm": 16,
         "thigh": 20, "shin": 20}
HIP_HALF_WIDTH = 4.5          # 골반 관절 좌우 간격/2 (z)
SHOULDER_HALF_WIDTH = 6.0
SWORD_LENGTH = 36

# 카메라 규격: 방위각 0 = 측면(전진 방향이 화면 오른쪽), 90 = 정면.
# 앙각은 약간 위에서 보는 게임 시점.
CAMERAS = {
    "side": {"azimuth_deg": 0, "elevation_deg": 8},
    "front": {"azimuth_deg": 90, "elevation_deg": 8},
    "back": {"azimuth_deg": -90, "elevation_deg": 8},
    "diag": {"azimuth_deg": 35, "elevation_deg": 12},
}


# ---------------------------------------------------------------- 3D 포즈
def _walk_pose3d(i: int, n: int) -> dict:
    t = 2 * math.pi * i / n
    s = math.sin(t)
    pose = {
        "hip": (0.0, BONES["thigh"] + BONES["shin"] - 3
                + 2.4 * (0.5 - 0.5 * math.cos(2 * t)), 1.8 * s),  # 바운스+좌우 흔들림
        "lean": 0.10 + 0.03 * math.sin(2 * t),
        "torso_yaw": 0.14 * s,          # 골반과 반대 방향 비틀림
        "hip_yaw": -0.10 * s,
        "head_pitch": -0.05 + 0.03 * math.sin(2 * t + 0.6),
    }
    for side, ph in (("near", t), ("far", t + math.pi)):
        swing = math.sin(ph)
        pose[f"thigh_{side}"] = 0.58 * swing
        pose[f"knee_{side}"] = 0.12 + 0.85 * max(0.0, math.sin(ph - 2.2)) ** 1.5
        pose[f"upper_arm_{side}"] = -0.50 * swing
        pose[f"elbow_{side}"] = 0.60 + 0.20 * math.sin(ph + 0.8)
    pose["sword_pitch"] = 0.55          # 검은 아래-앞으로 늘어뜨림
    return pose


_ATTACK_KEYS = [
    # 시점, hip(x,y,z), lean, torso_yaw, 팔/다리 각도, 검 각도
    (0.00, dict(hip=(0, 37, 0), lean=0.08, torso_yaw=0.0, hip_yaw=0.0, head_pitch=-0.04,
                thigh_near=0.18, knee_near=0.28, thigh_far=-0.22, knee_far=0.35,
                upper_arm_near=-0.30, elbow_near=0.75,
                upper_arm_far=0.25, elbow_far=0.70, sword_pitch=0.55)),
    (0.28, dict(hip=(-5, 34, 0), lean=-0.20, torso_yaw=-0.55, hip_yaw=-0.20, head_pitch=0.10,
                thigh_near=0.32, knee_near=0.55, thigh_far=-0.38, knee_far=0.65,
                upper_arm_near=-1.70, elbow_near=0.55,
                upper_arm_far=0.60, elbow_far=0.90, sword_pitch=-2.35)),
    (0.50, dict(hip=(6, 35, 0), lean=0.42, torso_yaw=0.50, hip_yaw=0.25, head_pitch=-0.18,
                thigh_near=0.65, knee_near=0.60, thigh_far=-0.60, knee_far=0.25,
                upper_arm_near=0.95, elbow_near=0.15,
                upper_arm_far=-0.70, elbow_far=0.55, sword_pitch=1.45)),
    (0.68, dict(hip=(7, 34, 0), lean=0.50, torso_yaw=0.58, hip_yaw=0.30, head_pitch=-0.20,
                thigh_near=0.72, knee_near=0.70, thigh_far=-0.68, knee_far=0.20,
                upper_arm_near=0.60, elbow_near=0.30,
                upper_arm_far=-0.85, elbow_far=0.45, sword_pitch=2.0)),
    (1.00, dict(hip=(0, 37, 0), lean=0.08, torso_yaw=0.0, hip_yaw=0.0, head_pitch=-0.04,
                thigh_near=0.18, knee_near=0.28, thigh_far=-0.22, knee_far=0.35,
                upper_arm_near=-0.30, elbow_near=0.75,
                upper_arm_far=0.25, elbow_far=0.70, sword_pitch=0.55)),
]


def _attack_pose3d(i: int, n: int) -> dict:
    t = i / max(1, n - 1)
    for (t0, p0), (t1, p1) in zip(_ATTACK_KEYS, _ATTACK_KEYS[1:]):
        if t0 <= t <= t1:
            u = (t - t0) / (t1 - t0)
            u = u ** 1.6 if t0 == 0.28 else u * u * (3 - 2 * u)  # 휘두름은 가속
            out = {}
            for k in p0:
                if k == "hip":
                    out[k] = tuple(p0[k][c] + (p1[k][c] - p0[k][c]) * u for c in range(3))
                else:
                    out[k] = p0[k] + (p1[k] - p0[k]) * u
            return out
    return dict(_ATTACK_KEYS[-1][1])


def poses3d(name: str, n: int) -> list[dict]:
    fn = _walk_pose3d if name == "walk" else _attack_pose3d
    return [fn(i, n) for i in range(n)]


def _dir(pitch: float, yaw: float = 0.0) -> tuple:
    """수직 아래에서 pitch만큼 앞(+x)으로 기운 단위 벡터 (yaw는 y축 회전)."""
    v = (math.sin(pitch), -math.cos(pitch), 0.0)
    c, s = math.cos(yaw), math.sin(yaw)
    return (v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c)


def _add(a, b, k=1.0):
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def joints3d(pose: dict) -> dict:
    hip = pose["hip"]
    lean, tyaw, hyaw = pose["lean"], pose["torso_yaw"], pose["hip_yaw"]
    spine_dir = _dir(-lean, tyaw)            # 위쪽 방향 (pitch 부호 반전)
    spine_dir = (-spine_dir[0], -spine_dir[1], -spine_dir[2])
    neck = _add(hip, spine_dir, BONES["spine"])
    head_dir = _dir(-(lean + pose["head_pitch"]), tyaw)
    head = _add(neck, (-head_dir[0], -head_dir[1], -head_dir[2]), BONES["neck"])
    j = {"hip": hip, "neck": neck, "head": head}
    # 몸통 좌우 축 (yaw 적용)
    side_axis = (math.sin(tyaw), 0.0, math.cos(tyaw))
    hip_axis = (math.sin(hyaw), 0.0, math.cos(hyaw))
    for side, sign in (("near", 1), ("far", -1)):
        sh = _add(neck, side_axis, sign * SHOULDER_HALF_WIDTH)
        sh = (sh[0], sh[1] - 3, sh[2])
        el = _add(sh, _dir(pose[f"upper_arm_{side}"], tyaw), BONES["upper_arm"])
        wr = _add(el, _dir(pose[f"upper_arm_{side}"] + pose[f"elbow_{side}"], tyaw),
                  BONES["forearm"])
        hp = _add(hip, hip_axis, sign * HIP_HALF_WIDTH)
        kn = _add(hp, _dir(pose[f"thigh_{side}"], hyaw), BONES["thigh"])
        ft = _add(kn, _dir(pose[f"thigh_{side}"] - pose[f"knee_{side}"], hyaw),
                  BONES["shin"])
        j[f"shoulder_{side}"], j[f"elbow_{side}"], j[f"wrist_{side}"] = sh, el, wr
        j[f"hip_{side}"], j[f"knee_{side}"], j[f"foot_{side}"] = hp, kn, ft
    sword_dir = _dir(pose["sword_pitch"], tyaw)
    j["sword_tip"] = _add(j["wrist_near"], sword_dir, SWORD_LENGTH)
    j["sword_dir"] = sword_dir
    return j


# ---------------------------------------------------------------- 카메라
def project(p: tuple, camera: dict) -> tuple[float, float, float]:
    """3D 점 -> (화면 x, 화면 y, 깊이). 깊이가 클수록 카메라에 가깝다."""
    az = math.radians(camera["azimuth_deg"])
    el = math.radians(camera["elevation_deg"])
    x, y, z = p
    # 방위각 회전 (y축): 측면(0)에서는 x가 화면 가로, z가 깊이
    sx = x * math.cos(az) + z * math.sin(az)
    depth = -x * math.sin(az) + z * math.cos(az)
    # 앙각: 위에서 내려다보면 깊이가 화면 세로에 섞인다
    sy = y * math.cos(el) - depth * math.sin(el)
    return (ANCHOR[0] + sx * SCALE, ANCHOR[1] - sy * SCALE, depth)


def project_joints(j: dict, camera: dict) -> dict:
    return {k: project(v, camera) for k, v in j.items() if k != "sword_dir"}


# ---------------------------------------------------------------- 스틱맨 스샷
def render_stickman3d(pose: dict, camera: dict) -> Image.Image:
    pj = project_joints(joints3d(pose), camera)
    c = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    bones = [("hip", "neck"), ("neck", "head"),
             ("shoulder_near", "shoulder_far"), ("hip_near", "hip_far")]
    for side in ("near", "far"):
        bones += [(f"shoulder_{side}", f"elbow_{side}"),
                  (f"elbow_{side}", f"wrist_{side}"),
                  (f"hip_{side}", f"knee_{side}"),
                  (f"knee_{side}", f"foot_{side}")]
    for a, b in sorted(bones, key=lambda ab: pj[ab[0]][2] + pj[ab[1]][2]):
        depth = (pj[a][2] + pj[b][2]) / 2
        shade = 60 if depth < 0 else 30
        d.line([pj[a][:2], pj[b][:2]], fill=(shade, shade, shade + 30, 255), width=3)
    d.line([pj["wrist_near"][:2], pj["sword_tip"][:2]], fill=(200, 60, 60, 255), width=3)
    hx, hy, _ = pj["head"]
    d.ellipse([hx - 15, hy - 18, hx + 15, hy + 12], outline=(30, 30, 60, 255), width=2)
    for name, p in pj.items():
        r = 3 if name in ("head", "hip", "neck") else 2
        d.ellipse([p[0]-r, p[1]-r, p[0]+r, p[1]+r], fill=(220, 40, 40, 255))
    return c


# ---------------------------------------------------------------- (c) 파츠 컷아웃
def _paste_bone(canvas, part, pivot_name, a, b, base_len, overlap=1.18, flip=False):
    """파츠를 투영 본 a->b에 맞춰 회전·축소해 붙인다 (a가 피벗 관절).

    flip=False: 파츠가 피벗에서 아래로 뻗는 사지. flip=True: 피벗에서
    위로 뻗는 몸통/머리 (a->b가 위 방향).
    """
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = max(4.0, math.hypot(dx, dy))
    angle = math.atan2(-dx, -dy) if flip else math.atan2(dx, dy)
    h = max(6, round(length * overlap))
    w = max(4, round(part.width * h / part.height))
    scaled = part.resize((w, h), Image.NEAREST)
    rig._paste(canvas, scaled, pivot_name, a[:2], angle)


def render_cutout(parts: dict, pose: dict, camera: dict) -> Image.Image:
    j = joints3d(pose)
    pj = project_joints(j, camera)
    c = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    far = {k: rig._shade(v, rig.FAR_SHADE) for k, v in parts.items()}

    def limb(side, src):
        _paste_bone(c, src["upper_arm"], "upper_arm",
                    pj[f"shoulder_{side}"], pj[f"elbow_{side}"], BONES["upper_arm"])
        _paste_bone(c, src["forearm"], "forearm",
                    pj[f"elbow_{side}"], pj[f"wrist_{side}"], BONES["forearm"])

    def leg(side, src):
        _paste_bone(c, src["thigh"], "thigh",
                    pj[f"hip_{side}"], pj[f"knee_{side}"], BONES["thigh"])
        _paste_bone(c, src["shin"], "shin",
                    pj[f"knee_{side}"], pj[f"foot_{side}"], BONES["shin"])

    # 깊이 순서: 먼 쪽 팔다리 -> 가방 -> 몸통 -> 머리 -> 가까운 다리 -> 검 -> 가까운 팔
    order = sorted(("near", "far"), key=lambda s: pj[f"shoulder_{s}"][2])
    limb(order[0], far if order[0] == "far" else parts)
    leg(order[0], far if order[0] == "far" else parts)
    # 가방: 몸통 뒤쪽에 고정
    bp = ((pj["hip"][0] + pj["neck"][0]) / 2 - 15,
          (pj["hip"][1] + pj["neck"][1]) / 2 - 2, 0)
    rig._paste(c, parts["backpack"], "backpack", bp[:2], pose["lean"])
    _paste_bone(c, parts["torso"], "torso",
                (pj["hip"][0], pj["hip"][1] + 5, 0), pj["neck"], BONES["spine"],
                overlap=1.22, flip=True)
    _paste_bone(c, parts["head"], "head",
                (pj["neck"][0] + 2, pj["neck"][1] + 3, 0),
                (pj["head"][0] + 2, pj["head"][1] - 16, 0), 30, overlap=1.0,
                flip=True)
    leg(order[1], parts if order[1] == "near" else far)
    # 검: 손목에서 검끝 방향으로
    wr, tip = pj["wrist_near"], pj["sword_tip"]
    ang = math.atan2(tip[1] - wr[1], tip[0] - wr[0])
    sword = parts["sword"].resize(
        (max(10, round(math.hypot(tip[0]-wr[0], tip[1]-wr[1]) * 1.05)),
         parts["sword"].height), Image.NEAREST)
    rig._paste(c, sword, "sword", wr[:2], ang, pointing="right")
    limb(order[1], parts if order[1] == "near" else far)
    return c


# ---------------------------------------------------------------- (b) 캡슐 렌더
CAPSULE_COLORS = {
    "upper_arm": (46, 58, 92), "forearm": (240, 200, 160),
    "thigh": (107, 114, 128), "shin": (90, 96, 110),
    "torso": (46, 58, 92), "skin": (240, 200, 160),
    "hair": (27, 30, 43), "backpack": (122, 74, 43),
    "sword": (217, 222, 230), "outline": (20, 22, 30), "tie": (192, 57, 43),
}


def _capsule(d, a, b, width, color):
    d.line([a[:2], b[:2]], fill=CAPSULE_COLORS["outline"] + (255,), width=width + 3)
    d.line([a[:2], b[:2]], fill=color + (255,), width=width)
    for p in (a, b):
        r = width / 2
        d.ellipse([p[0]-r-1, p[1]-r-1, p[0]+r+1, p[1]+r+1],
                  fill=CAPSULE_COLORS["outline"] + (255,))
        d.ellipse([p[0]-r, p[1]-r, p[0]+r, p[1]+r], fill=color + (255,))


def render_capsule(pose: dict, camera: dict) -> Image.Image:
    pj = project_joints(joints3d(pose), camera)
    c = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    order = sorted(("near", "far"), key=lambda s: pj[f"shoulder_{s}"][2])

    def shade(color, side):
        f = 1.0 if side == "near" else rig.FAR_SHADE
        return tuple(int(v * f) for v in color)

    for side in order[:1]:
        _capsule(d, pj[f"shoulder_{side}"], pj[f"elbow_{side}"], 9,
                 shade(CAPSULE_COLORS["upper_arm"], side))
        _capsule(d, pj[f"elbow_{side}"], pj[f"wrist_{side}"], 7,
                 shade(CAPSULE_COLORS["forearm"], side))
        _capsule(d, pj[f"hip_{side}"], pj[f"knee_{side}"], 11,
                 shade(CAPSULE_COLORS["thigh"], side))
        _capsule(d, pj[f"knee_{side}"], pj[f"foot_{side}"], 9,
                 shade(CAPSULE_COLORS["shin"], side))
    bp = ((pj["hip"][0] + pj["neck"][0]) / 2 - 14, (pj["hip"][1] + pj["neck"][1]) / 2)
    d.rounded_rectangle([bp[0]-11, bp[1]-16, bp[0]+11, bp[1]+16], 6,
                        fill=CAPSULE_COLORS["backpack"] + (255,),
                        outline=CAPSULE_COLORS["outline"] + (255,), width=2)
    _capsule(d, (pj["hip"][0], pj["hip"][1] + 4, 0), pj["neck"], 22,
             CAPSULE_COLORS["torso"])
    d.line([pj["neck"][:2], (pj["hip"][0] + 3, pj["hip"][1] - 6)],
           fill=CAPSULE_COLORS["tie"] + (255,), width=4)
    hx, hy = pj["head"][0] + 2, pj["head"][1] - 4
    d.ellipse([hx-16, hy-18, hx+16, hy+14], fill=CAPSULE_COLORS["skin"] + (255,),
              outline=CAPSULE_COLORS["outline"] + (255,), width=2)
    d.pieslice([hx-17, hy-20, hx+17, hy+12], 180, 360,
               fill=CAPSULE_COLORS["hair"] + (255,))
    d.ellipse([hx+7, hy-2, hx+11, hy+3], fill=(20, 20, 20, 255))
    side = order[1]
    _capsule(d, pj[f"hip_{side}"], pj[f"knee_{side}"], 11,
             shade(CAPSULE_COLORS["thigh"], side))
    _capsule(d, pj[f"knee_{side}"], pj[f"foot_{side}"], 9,
             shade(CAPSULE_COLORS["shin"], side))
    d.line([pj["wrist_near"][:2], pj["sword_tip"][:2]],
           fill=CAPSULE_COLORS["outline"] + (255,), width=6)
    d.line([pj["wrist_near"][:2], pj["sword_tip"][:2]],
           fill=CAPSULE_COLORS["sword"] + (255,), width=3)
    _capsule(d, pj[f"shoulder_{side}"], pj[f"elbow_{side}"], 9,
             shade(CAPSULE_COLORS["upper_arm"], side))
    _capsule(d, pj[f"elbow_{side}"], pj[f"wrist_{side}"], 7,
             shade(CAPSULE_COLORS["forearm"], side))
    return c


# ---------------------------------------------------------------- 빌드
def build(sheet_path: Path, out_dir: Path, walk_n=30, attack_n=18,
          walk_fps=24, attack_fps=24, camera_name="side") -> dict:
    rig.CANVAS = CANVAS
    rig.PART_HEIGHT = {"head": 44, "torso": 38, "upper_arm": 20,
                       "forearm": 19, "thigh": 23, "shin": 24, "backpack": 34}
    rig.SWORD_LENGTH = SWORD_LENGTH
    parts = rig.extract_parts(sheet_path)
    (out_dir / "parts").mkdir(parents=True, exist_ok=True)
    for name, p in parts.items():
        p.save(out_dir / "parts" / f"{name}.png")
    camera = CAMERAS[camera_name]
    groups, stick_groups, capsule_groups = {}, {}, {}
    all_frames = []
    meta = {"camera": {camera_name: camera}, "canvas": CANVAS, "anchor": ANCHOR,
            "bones": BONES, "animations": {}}
    for name, n, fps in (("walk", walk_n, walk_fps), ("attack", attack_n, attack_fps)):
        ps = poses3d(name, n)
        frames = [render_cutout(parts, p, camera) for p in ps]
        groups[name] = frames
        all_frames += frames
        stick_groups[name] = [render_stickman3d(p, camera) for p in ps]
        capsule_groups[name] = [render_capsule(p, camera) for p in ps]
        meta["animations"][name] = {"frames": n, "fps": fps}
    quantized = rig.quantize_shared(all_frames)
    capsule_q = rig.quantize_shared(
        capsule_groups["walk"] + capsule_groups["attack"])
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    pos = 0
    for name, n, fps in (("walk", walk_n, walk_fps), ("attack", attack_n, attack_fps)):
        q = quantized[pos:pos + n]
        cq = capsule_q[pos:pos + n]
        pos += n
        groups[name] = q
        for i, f in enumerate(q):
            f.save(frames_dir / f"{name}_{i:02d}.png")
        rig.save_gif(q, out_dir / f"{name}_x3.gif", fps)
        rig.save_gif(stick_groups[name], out_dir / f"stickman_{name}_x3.gif", fps)
        rig.save_gif(cq, out_dir / f"capsule_{name}_x3.gif", fps)
    rig.contact_sheet(groups, out_dir / "contact_sheet.png")
    rig.contact_sheet(stick_groups, out_dir / "stickman_sheet.png")
    # 같은 걷기 동작, 다른 카메라 시점 (방향별 포즈 가능성 시연)
    for cam_name in ("front", "diag"):
        cam = CAMERAS[cam_name]
        ps = poses3d("walk", walk_n)
        frames = rig.quantize_shared([render_cutout(parts, p, cam) for p in ps])
        rig.save_gif(frames, out_dir / f"walk_{cam_name}_x3.gif", walk_fps)
        rig.save_gif([render_stickman3d(p, cam) for p in ps],
                     out_dir / f"stickman_walk_{cam_name}_x3.gif", walk_fps)
    (out_dir / "rig3d.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    return meta


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="3D 스틱맨 + 파츠 컷아웃 렌더")
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--walk-frames", type=int, default=30)
    ap.add_argument("--attack-frames", type=int, default=18)
    ap.add_argument("--camera", default="side", choices=list(CAMERAS))
    a = ap.parse_args()
    build(Path(a.sheet), Path(a.out), a.walk_frames, a.attack_frames,
          camera_name=a.camera)
    print(f"done: 3D rig walk {a.walk_frames} / attack {a.attack_frames} -> {a.out}")
