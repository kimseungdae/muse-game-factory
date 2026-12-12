#!/usr/bin/env python3
"""실험 A 9라운드: 복셀 개선 (본선 확정 후 첫 개선).

사용자 지시: "복셀 개선부터 해줘" / "던파는 빼.. 그거 안쓸꺼야"
-> 외부 게임 레퍼런스 비율은 적용하지 않는다. 비율은 4라운드 복셀 기준 유지.

개선 항목:
1. 얼굴/머리 대비: 검은 머리 -> 갈색 머리 + 방향성 외곽선(위쪽 경계 림 색)
   -> 어두운 배경에서 분리.
2. 검 가독성: 날 폭 1->2복셀, 밝은 날끝 행 + 어두운 홈선, 길이 소폭 확대.
3. 블록 단위 확대: 3.6px -> 4.8px 큼직한 블록, 큰 머리/직사각 몸통/블록 팔다리,
   얼굴은 앞면 픽셀 패턴 (마인크래프트/로블록스 느낌, 에셋 복제 아님).
4. 방향 세트: 측면/대각/정면/후면 (카메라 회전).
5. 걷기 발 접지 슬라이딩 수치 검사.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "rig"))
import rig  # noqa: E402
import rig3d  # noqa: E402
sys.path.insert(0, str(ROOT / "tools" / "lib"))
from sprite_common import coverage_downscale, quantize_preserve_alpha  # noqa: E402

OUT = Path(__file__).parent
SS = 4
CANVAS = rig3d.CANVAS
ANCHOR = rig3d.ANCHOR
VOX = 4.8  # 큼직한 블록 단위 (마인크래프트/로블록스 느낌, 사용자 지시)

# 팔레트: 머리 명도 상향(어두운 배경 분리), 림라이트 색 추가
PAL = {
    "hair": (92, 62, 40), "hair_hi": (122, 86, 54),
    "skin": (250, 208, 166), "skin_sh": (232, 178, 134),
    "eye": (34, 30, 40), "mouth": (168, 92, 76),
    "blazer": (44, 68, 148), "blazer_hi": (66, 94, 184),
    "blazer_sh": (32, 50, 110), "shirt": (250, 250, 248),
    "tie": (224, 52, 44), "trouser": (96, 104, 122),
    "trouser_sh": (72, 80, 98), "shoe": (48, 46, 56),
    "pack": (196, 116, 52), "pack_sh": (152, 86, 36),
    "pack_hi": (226, 150, 76),
    "blade_edge": (240, 248, 255), "blade": (178, 204, 238),
    "blade_sh": (122, 152, 196), "grip": (120, 78, 44),
    "guard": (240, 186, 64),
}
OUTLINE_DARK = (34, 30, 40)
OUTLINE_RIM = (214, 178, 152)  # 위/뒤 경계 림라이트 외곽선


def _box(vox, x0, x1, y0, y1, z0, z1, color):
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            for z in range(z0, z1 + 1):
                c = color(x, y, z) if callable(color) else color
                if c:
                    vox[(x, y, z)] = c


def voxel_parts() -> dict[str, dict]:
    """블록 캐릭터 비율: 큰 머리 블록, 직사각 몸통, 블록 팔다리.
    x=앞, y=위, z=가까운쪽(+). 얼굴은 앞면(+x)에 픽셀 패턴."""
    P = {}
    # 머리: 5x5x5 블록 (24px). 위/뒤/옆상단=머리카락, 앞면=얼굴 패턴
    v = {}
    def head_col(x, y, z):
        if x == 2:  # 얼굴 면: 눈/입 픽셀 패턴 (스킨 텍스처 느낌)
            if y == 4:
                return PAL["hair"]
            if y == 2 and z in (-1, 1):
                return PAL["eye"]
            if y == 0 and z == 0:
                return PAL["mouth"]
            return PAL["skin"]
        if y == 4 or x == -2 or (abs(z) == 2 and y >= 3):
            return PAL["hair_hi"] if y == 4 and x >= 0 else PAL["hair"]
        return PAL["skin_sh"] if y == 0 else PAL["skin"]
    _box(v, -2, 2, 0, 4, -2, 2, head_col)
    # 옆면 눈 한 점 (측면 가독성)
    v[(1, 2, 2)] = PAL["eye"]
    P["head"] = v
    # 몸통: 직사각 블록 3x6x4 (깊이x높이x폭), 앞면에 셔츠/넥타이 패턴
    v = {}
    _box(v, -1, 1, 0, 5, -2, 1, lambda x, y, z:
         PAL["shirt"] if (x == 1 and y >= 4 and z in (-1, 0)) else
         PAL["tie"] if (x == 1 and 1 <= y <= 4 and z == 0) else
         PAL["blazer_hi"] if y == 5 else
         PAL["blazer_sh"] if x == -1 else PAL["blazer"])
    P["torso"] = v
    # 위팔: 2x2 블록 단면, 아래로 4 (소매)
    v = {}
    _box(v, -1, 0, -4, 0, -1, 0, lambda x, y, z:
         PAL["blazer_hi"] if y == 0 else PAL["blazer"])
    P["upper_arm"] = v
    # 아래팔: 커프 1 + 피부 블록
    v = {}
    _box(v, -1, 0, -4, 0, -1, 0, lambda x, y, z:
         PAL["blazer"] if y >= -1 else PAL["skin"])
    P["forearm"] = v
    # 허벅지/종아리: 2x2 블록 단면
    v = {}
    _box(v, -1, 0, -4, 0, -1, 0, lambda x, y, z:
         PAL["trouser_sh"] if x == -1 else PAL["trouser"])
    P["thigh"] = v
    v = {}
    _box(v, -1, 0, -4, 0, -1, 0, lambda x, y, z:
         PAL["shoe"] if y <= -4 else PAL["trouser"])
    _box(v, 1, 1, -4, -4, -1, 0, PAL["shoe"])  # 신발 앞코 블록
    P["shin"] = v
    # 가방: 등 뒤 블록
    v = {}
    _box(v, -2, -1, 0, 4, -2, 1, lambda x, y, z:
         PAL["pack_hi"] if y == 4 else
         PAL["pack_sh"] if x == -2 and y <= 1 else PAL["pack"])
    P["backpack"] = v
    # 검: 블록 검 — 손잡이/가드/굵은 날, 밝은 날끝 행
    v = {}
    _box(v, -2, -1, 0, 0, 0, 0, PAL["grip"])
    _box(v, 0, 0, -1, 1, 0, 0, PAL["guard"])
    for x in range(1, 6):
        v[(x, 1, 0)] = PAL["blade_edge"]
        v[(x, 0, 0)] = PAL["blade_sh"] if x % 3 == 0 else PAL["blade"]
    v[(6, 0, 0)] = PAL["blade_edge"]
    P["sword"] = v
    return P


def _rot_pitch(p, pitch):
    x, y, z = p
    c, s = math.cos(pitch), math.sin(pitch)
    return (x * c - y * s, x * s + y * c, z)


def _rot_yaw(p, yaw):
    x, y, z = p
    c, s = math.cos(yaw), math.sin(yaw)
    return (x * c + z * s, y, -x * s + z * c)


def voxel_world(parts, pose):
    j = rig3d.joints3d(pose)
    out = []

    def place(name, origin, pitch=0.0, yaw=0.0, shade=1.0):
        for (vx, vy, vz), col in parts[name].items():
            p = (vx * VOX, vy * VOX, vz * VOX)
            p = _rot_pitch(p, pitch)
            p = _rot_yaw(p, yaw)
            w = (origin[0] + p[0], origin[1] + p[1] + 7, origin[2] + p[2])
            c = tuple(int(v * shade) for v in col)
            out.append((w, c))

    tyaw, hyaw = pose["torso_yaw"], pose["hip_yaw"]
    for side in ("far", "near"):
        shade = 0.74 if side == "far" else 1.0
        place("upper_arm", j[f"shoulder_{side}"],
              pose[f"upper_arm_{side}"], tyaw, shade)
        place("forearm", j[f"elbow_{side}"],
              pose[f"upper_arm_{side}"] + pose[f"elbow_{side}"], tyaw, shade)
        place("thigh", j[f"hip_{side}"], pose[f"thigh_{side}"], hyaw, shade)
        place("shin", j[f"knee_{side}"],
              pose[f"thigh_{side}"] - pose[f"knee_{side}"], hyaw, shade)
    bp = (j["hip"][0] - 6, j["hip"][1] + 2, j["hip"][2])
    place("backpack", bp, -pose["lean"], tyaw)
    place("torso", (j["hip"][0], j["hip"][1] - 2, j["hip"][2]),
          -pose["lean"], tyaw)
    place("head", (j["neck"][0] + 1, j["neck"][1] + 1, j["neck"][2]),
          -(pose["lean"] + pose["head_pitch"]), tyaw)
    place("sword", j["wrist_near"], pose["sword_pitch"] - math.pi / 2, tyaw)
    return out


def render_voxel(parts, pose, camera):
    vox = voxel_world(parts, pose)
    az = math.radians(camera["azimuth_deg"])
    el = math.radians(camera["elevation_deg"])

    def proj(p):
        x, y, z = p
        sx = x * math.cos(az) + z * math.sin(az)
        depth = -x * math.sin(az) + z * math.cos(az)
        sy = y * math.cos(el) - depth * math.sin(el)
        return (ANCHOR[0] + sx, ANCHOR[1] - sy, depth)

    S = SS
    c = Image.new("RGBA", (CANVAS[0] * S, CANVAS[1] * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    h = VOX / 2
    faces = [
        ((0, 0, 1), [(-h, -h, h), (h, -h, h), (h, h, h), (-h, h, h)], 1.0),
        ((0, 1, 0), [(-h, h, -h), (h, h, -h), (h, h, h), (-h, h, h)], 1.18),
        ((1, 0, 0), [(h, -h, h), (h, -h, -h), (h, h, -h), (h, h, h)], 0.88),
        ((-1, 0, 0), [(-h, -h, -h), (-h, -h, h), (-h, h, h), (-h, h, -h)], 0.72),
        ((0, 0, -1), [(h, -h, -h), (-h, -h, -h), (-h, h, -h), (h, h, -h)], 0.62),
        ((0, -1, 0), [(-h, -h, h), (h, -h, h), (h, -h, -h), (-h, -h, -h)], 0.55),
    ]
    cam_dir = (math.sin(az) * math.cos(el), math.sin(el),
               math.cos(az) * math.cos(el))
    items = []
    for center, col in vox:
        depth = proj(center)[2]
        for normal, corners, bright in faces:
            if sum(normal[i] * cam_dir[i] for i in range(3)) <= 0.01:
                continue
            pts = [proj((center[0] + o[0], center[1] + o[1],
                         center[2] + o[2])) for o in corners]
            items.append((depth, pts, col, bright))
    items.sort(key=lambda it: it[0])
    for depth, pts, col, bright in items:
        cc = tuple(min(255, int(v * bright)) for v in col)
        d.polygon([(p[0] * S, p[1] * S) for p in pts], fill=cc + (255,))
    return add_directional_outline_ss(c)


def add_directional_outline_ss(img):
    """실루엣 외곽선: 위쪽/뒤쪽 경계는 밝은 림 색, 나머지는 어두운 색.
    어두운 배경에서 머리/어깨 실루엣이 분리되게 한다."""
    a = img.split()[3]
    dil = a.filter(ImageFilter.MaxFilter(SS * 2 + 1))
    # 림 영역: 실루엣을 아래로 민 복사본과의 차 = 위쪽 경계 띠
    shifted = Image.new("L", img.size, 0)
    shifted.paste(dil, (0, SS * 2))
    rim_mask = Image.new("L", img.size, 0)
    rp, dp, sp = rim_mask.load(), dil.load(), shifted.load()
    W, H = img.size
    for y in range(H):
        for x in range(W):
            if dp[x, y] and not sp[x, y]:
                rp[x, y] = 255
    out = Image.new("RGBA", img.size, OUTLINE_DARK + (0,))
    out.putalpha(dil)
    rim = Image.new("RGBA", img.size, OUTLINE_RIM + (0,))
    rim.putalpha(rim_mask)
    out.alpha_composite(rim)
    out.alpha_composite(img)
    return out


def finish(frames_ss, max_colors=48):
    rig.CANVAS = CANVAS
    small = [coverage_downscale(f, CANVAS) for f in frames_ss]
    return quantize_preserve_alpha(small, max_colors=max_colors)


def foot_sliding_report(n=30):
    """걷기 접지 구간 발 수평 속도 일정성 = 슬라이딩 지표.
    접지 발은 지면에 고정돼 일정 속도로 뒤로 흘러야 자연스럽다.
    in-place 걷기라 접지 발 x 속도의 변동계수(CV)를 잰다."""
    poses = rig3d.poses3d("walk", n)
    feet = {"near": [], "far": []}
    for p in poses:
        j = rig3d.joints3d(p)
        for side in feet:
            feet[side].append(j[f"foot_{side}"])
    report = {}
    for side, pts in feet.items():
        speeds = []
        for i in range(n):
            cur, nxt = pts[i], pts[(i + 1) % n]
            if cur[1] < 2 and nxt[1] < 2 and nxt[0] < cur[0]:  # 접지: 낮고 후진 중
                speeds.append(nxt[0] - cur[0])
        if speeds:
            mean = sum(speeds) / len(speeds)
            var = sum((s - mean) ** 2 for s in speeds) / len(speeds)
            report[side] = {
                "contact_frames": len(speeds),
                "mean_dx_px_per_frame": round(mean, 3),
                "std_dx": round(math.sqrt(var), 3),
                "cv": round(math.sqrt(var) / abs(mean), 3) if mean else None,
            }
    return report


def actual_size_comparison(new_frames):
    """개선 전(4라운드 voxel-side) vs 후(9라운드)를 44/60/80px, 어두운 배경."""
    old_dir = ROOT / "examples/student-sprite/round4/voxel-side/frames"
    rows = []
    for label, frames in (("old", [Image.open(old_dir / "walk_07.png"),
                                   Image.open(old_dir / "attack_09.png")]),
                          ("new", new_frames)):
        for f in frames:
            bbox = f.split()[3].getbbox()
            crop = f.crop(bbox)
            cells = []
            for hgt in (44, 60, 80):
                w = max(1, round(crop.width * hgt / crop.height))
                cells.append(crop.resize((w, hgt), Image.LANCZOS))
            rows.append(cells)
    bg = (30, 32, 46, 255)
    cell_w, cell_h = 130, 96
    sheet = Image.new("RGBA", (cell_w * 3, cell_h * len(rows)), bg)
    for r, cells in enumerate(rows):
        for ci, cell in enumerate(cells):
            sheet.alpha_composite(cell, (ci * cell_w + (cell_w - cell.width) // 2,
                                         r * cell_h + (cell_h - cell.height) // 2))
    sheet.convert("RGB").save(OUT / "actual_size_comparison.png")


def main():
    vp = voxel_parts()
    cams = {"side": rig3d.CAMERAS["side"], "diag": {"azimuth_deg": 18,
            "elevation_deg": 10}, "front": rig3d.CAMERAS["front"],
            "back": rig3d.CAMERAS["back"]}
    # 본선 프레임(측면 걷기30+공격18)은 공유 팔레트로 함께 양자화
    main_ss = [render_voxel(vp, p, cams["side"])
               for p in rig3d.poses3d("walk", 30)] + \
              [render_voxel(vp, p, cams["side"])
               for p in rig3d.poses3d("attack", 18)]
    main_q = finish(main_ss)
    (OUT / "frames").mkdir(parents=True, exist_ok=True)
    groups = {"walk": main_q[:30], "attack": main_q[30:]}
    for anim, frames in groups.items():
        for i, f in enumerate(frames):
            f.save(OUT / "frames" / f"{anim}_{i:02d}.png")
        rig.save_gif(frames, OUT / f"{anim}_x3.gif", 24)
    rig.contact_sheet(groups, OUT / "contact_sheet.png")
    # 방향 세트
    for name in ("diag", "front", "back"):
        anims = [("walk", 30), ("attack", 18)] if name == "diag" else [("walk", 30)]
        ss = [render_voxel(vp, p, cams[name])
              for anim, n in anims for p in rig3d.poses3d(anim, n)]
        q = finish(ss)
        pos = 0
        for anim, n in anims:
            frames = q[pos:pos + n]; pos += n
            rig.save_gif(frames, OUT / f"{anim}_{name}_x3.gif", 24)
            if name == "diag":
                d = OUT / "frames-diag"
                d.mkdir(exist_ok=True)
                for i, f in enumerate(frames):
                    f.save(d / f"{anim}_{i:02d}.png")
    actual_size_comparison([groups["walk"][7], groups["attack"][9]])
    meta = {"voxel_px": VOX, "canvas": CANVAS, "anchor": ANCHOR,
            "reference": "none (user: no DNF; blocky voxel feel only)",
            "foot_sliding": foot_sliding_report(),
            "sword_blade_px": 6 * VOX, "head_px": [5 * VOX, 5 * VOX], "style": "blocky voxel (Minecraft/Roblox feel, original character)"}
    (OUT / "build_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1))
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
