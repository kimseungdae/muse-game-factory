#!/usr/bin/env python3
"""실험 A 4라운드: 스킨 퀄리티 개선 비교.

3라운드 판정: 동작/연결 승인 수준, 스킨(이미지) 퀄리티와 덧붙인 티가 문제.
뼈대/동작/프레임 수(걷기 30/공격 18)는 유지하고 스킨만 바꾼다.

후보:
 A. cutout-hires: 새 파츠 시트(둥근 관절 끝, 관절면 외곽선 없음)를
    원본 해상도 그대로 4배 슈퍼샘플 캔버스에 합성(회전은 BICUBIC),
    관절 커버 원으로 이음새를 덮고, 축소 후 공유 팔레트 양자화.
 B. voxel: 캐릭터를 3D 블록(복셀)으로 코드 정의해 쌓고, 뼈대 관절
    회전을 그대로 적용해 카메라 시점 스샷을 찍는다 (사용자 제안:
    "어차피 3d니깐 3d블록으로 마인크래프트처럼 쌓아올리고 스샷을 찍어버릴까?")
    면별 명암(위/앞/옆)으로 입체감, 이음새 자체가 없음.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "rig"))
import rig  # noqa: E402
import rig3d  # noqa: E402
sys.path.insert(0, str(ROOT / "tools" / "lib"))
from sprite_common import coverage_downscale, quantize_preserve_alpha  # noqa: E402

OUT = Path(__file__).parent
SS = 4  # 슈퍼샘플 배율
CANVAS = rig3d.CANVAS
ANCHOR = rig3d.ANCHOR
CAMERA = rig3d.CAMERAS["side"]


# ------------------------------------------------------------ A. 컷아웃 개선
def extract_native(sheet: Path) -> dict[str, Image.Image]:
    """파츠를 원본 해상도 그대로 분리 (3라운드의 작은 크기 축소 제거)."""
    rig.PART_HEIGHT = {"head": 44, "torso": 38, "upper_arm": 20,
                       "forearm": 19, "thigh": 23, "shin": 24, "backpack": 34}
    # extract_parts는 _scale_part로 축소하므로, 축소를 무력화해 원본을 얻는다
    orig = rig._scale_part
    rig._scale_part = lambda name, part: part
    try:
        return rig.extract_parts(sheet)
    finally:
        rig._scale_part = orig


def _paste_ss(canvas, part, pivot, at, angle_deg, target_h):
    """슈퍼샘플 캔버스에 파츠를 회전해 붙인다 (BICUBIC)."""
    scale = target_h / part.height
    w = max(4, round(part.width * scale))
    scaled = part.resize((w, round(target_h)), Image.LANCZOS)
    fx, fy = pivot
    reach = max(math.hypot(fx * w, fy * target_h),
                math.hypot((1 - fx) * w, fy * target_h),
                math.hypot(fx * w, (1 - fy) * target_h),
                math.hypot((1 - fx) * w, (1 - fy) * target_h))
    size = int(2 * reach) + 8
    if size % 2:
        size += 1
    sq = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sq.alpha_composite(scaled, (round(size / 2 - fx * w),
                                round(size / 2 - fy * target_h)))
    rot = sq.rotate(angle_deg, resample=Image.BICUBIC, center=(size / 2, size / 2))
    canvas.alpha_composite(rot, (round(at[0] - size / 2), round(at[1] - size / 2)))


JOINT_COVER = {  # 관절 커버 원: (반경 px 최종기준, 색)
    "shoulder": (7.5, (43, 54, 96)), "elbow": (5.5, (43, 54, 96)),
    "hip": (8.0, (96, 100, 110)), "knee": (6.0, (96, 100, 110)),
    "neck": (6.0, (238, 195, 160)),
}


def render_cutout_hires(parts, pose, joint_covers=True):
    j = rig3d.joints3d(pose)
    pj = {k: (v[0] * SS, v[1] * SS, v[2]) for k, v in
          rig3d.project_joints(j, CAMERA).items()}
    c = Image.new("RGBA", (CANVAS[0] * SS, CANVAS[1] * SS), (0, 0, 0, 0))
    far = {k: rig._shade(v, 0.78) for k, v in parts.items()}
    piv = rig.PART_PIVOT

    def bone(src, name, a, b, overlap=1.22, flip=False):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = max(8.0, math.hypot(dx, dy))
        angle = math.degrees(math.atan2(-dx, -dy) if flip else math.atan2(dx, dy))
        _paste_ss(c, src[name], piv[name], a[:2], angle, length * overlap)

    def cover(kind, at, shade=1.0):
        if not joint_covers:
            return
        r, col = JOINT_COVER[kind]
        r *= SS
        col = tuple(int(v * shade) for v in col)
        d = ImageDraw.Draw(c)
        d.ellipse([at[0] - r, at[1] - r, at[0] + r, at[1] + r],
                  fill=col + (255,))

    def limb(side, src, shade):
        cover("shoulder", pj[f"shoulder_{side}"], shade)
        bone(src, "upper_arm", pj[f"shoulder_{side}"], pj[f"elbow_{side}"])
        cover("elbow", pj[f"elbow_{side}"], shade)
        bone(src, "forearm", pj[f"elbow_{side}"], pj[f"wrist_{side}"])

    def leg(side, src, shade):
        cover("hip", pj[f"hip_{side}"], shade)
        bone(src, "thigh", pj[f"hip_{side}"], pj[f"knee_{side}"])
        cover("knee", pj[f"knee_{side}"], shade)
        bone(src, "shin", pj[f"knee_{side}"], pj[f"foot_{side}"], overlap=1.12)

    order = sorted(("near", "far"), key=lambda s: pj[f"shoulder_{s}"][2])
    for side in order[:1]:
        src = far if side == "far" else parts
        limb(side, src, 0.78 if side == "far" else 1.0)
        leg(side, src, 0.78 if side == "far" else 1.0)
    bp = ((pj["hip"][0] + pj["neck"][0]) / 2 - 15 * SS,
          (pj["hip"][1] + pj["neck"][1]) / 2 - 2 * SS)
    _paste_ss(c, parts["backpack"], piv["backpack"], bp,
              math.degrees(pose["lean"]), 36 * SS)
    bone(parts, "torso", (pj["hip"][0], pj["hip"][1] + 6 * SS, 0), pj["neck"],
         overlap=1.18, flip=True)
    cover("neck", pj["neck"])
    bone(parts, "head", (pj["neck"][0] + 2 * SS, pj["neck"][1] + 4 * SS, 0),
         (pj["head"][0] + 2 * SS, pj["head"][1] - 17 * SS, 0),
         overlap=1.02, flip=True)
    side = order[1]
    src = parts if side == "near" else far
    leg(side, src, 1.0 if side == "near" else 0.78)
    wr, tip = pj["wrist_near"], pj["sword_tip"]
    ang = math.degrees(math.atan2(tip[1] - wr[1], tip[0] - wr[0]))
    sword = parts["sword"]
    target_w = math.hypot(tip[0] - wr[0], tip[1] - wr[1]) * 1.08
    _paste_ss(c, sword, piv["sword"], wr[:2], -ang,
              sword.height * target_w / sword.width)
    limb(side, src, 1.0 if side == "near" else 0.78)
    return c  # SS 해상도 유지: 축소는 coverage_downscale 담당


# ------------------------------------------------------------ B. 복셀 스킨
# 복셀 단위: 최종 화면 4px = 1복셀. 캐릭터 높이 약 26복셀.
VOX = 3.6
PAL = {
    "hair": (32, 30, 38), "hair_hi": (74, 66, 84), "skin": (244, 198, 158),
    "skin_sh": (222, 168, 128), "eye": (24, 22, 28),
    "blazer": (44, 56, 98), "blazer_hi": (66, 82, 130),
    "blazer_sh": (32, 40, 72), "shirt": (242, 242, 240),
    "tie": (196, 52, 44), "trouser": (104, 108, 118),
    "trouser_sh": (80, 84, 94), "shoe": (34, 34, 40),
    "pack": (146, 92, 52), "pack_sh": (112, 68, 38),
    "pack_hi": (178, 118, 70), "blade": (168, 192, 220),
    "blade_sh": (120, 145, 180), "grip": (96, 62, 36),
    "guard": (198, 152, 62),
}


def _box(vox, x0, x1, y0, y1, z0, z1, color):
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            for z in range(z0, z1 + 1):
                c = color(x, y, z) if callable(color) else color
                if c:
                    vox[(x, y, z)] = c


def voxel_parts() -> dict[str, dict]:
    """파츠별 복셀 정의. 로컬 좌표: x=앞, y=위, z=가까운쪽(+).
    사지는 관절 원점에서 아래(-y)로, 몸통/머리는 위(+y)로 뻗는다."""
    P = {}
    # 머리: 7x8x6, 원점=목. 얼굴은 +x, 머리카락은 위/뒤/옆
    v = {}
    _box(v, -3, 2, 0, 6, -3, 2, lambda x, y, z:
         PAL["hair"] if (y >= 5 or x <= -2 or (y >= 4 and x <= 0)
                         or (z == 2 and y >= 5 and x <= 1)
                         or (z == -3 and y >= 3)) else
         PAL["hair_hi"] if (y == 6 and x >= -1) else
         PAL["eye"] if (x == 2 and y in (3, 4) and z == 2) else
         PAL["skin_sh"] if y == 0 else PAL["skin"])
    # 앞머리 한 줄, 귀
    _box(v, 2, 2, 5, 5, -2, 2, PAL["hair"])  # 앞머리
    _box(v, -3, 1, 7, 7, -2, 1, PAL["hair"])  # 정수리 계단
    v[(0, 3, 2)] = PAL["skin_sh"]
    P["head"] = v
    # 몸통: 원점=골반, 위로 8. 앞(+x)에 셔츠/넥타이
    v = {}
    _box(v, -2, 2, 0, 7, -3, 2, lambda x, y, z:
         PAL["shirt"] if (x == 2 and y >= 5 and -1 <= z <= 0) else
         PAL["tie"] if (x == 2 and 2 <= y <= 6 and z == 0) else
         PAL["blazer_hi"] if (y == 7 or (x == 2 and z == 2)) else
         PAL["blazer_sh"] if (x == -2 or y == 0) else PAL["blazer"])
    P["torso"] = v
    # 위팔: 원점=어깨, 아래로 5 (소매)
    v = {}
    _box(v, -1, 1, -5, 0, -1, 1, lambda x, y, z:
         PAL["blazer_hi"] if y == 0 else
         PAL["blazer_sh"] if x == -1 else PAL["blazer"])
    P["upper_arm"] = v
    # 아래팔: 원점=팔꿈치, 소매 커프 2 + 피부 3 + 손
    v = {}
    _box(v, -1, 1, -5, 0, -1, 1, lambda x, y, z:
         PAL["blazer"] if y >= -1 else
         PAL["skin_sh"] if x == -1 else PAL["skin"])
    P["forearm"] = v
    # 허벅지/종아리: 원점=고관절/무릎, 아래로 6/6, 신발은 앞(+x)
    v = {}
    _box(v, -2, 1, -6, 0, -1, 1, lambda x, y, z:
         PAL["trouser_sh"] if x == -2 else PAL["trouser"])
    P["thigh"] = v
    v = {}
    _box(v, -1, 1, -6, 0, -1, 1, lambda x, y, z:
         PAL["shoe"] if y <= -5 else
         PAL["trouser_sh"] if x == -1 else PAL["trouser"])
    _box(v, 2, 3, -6, -6, -1, 1, PAL["shoe"])  # 신발 앞코
    P["shin"] = v
    # 가방: 몸통 뒤(-x), 원점=골반 기준 오프셋은 배치에서
    v = {}
    _box(v, -3, 0, 0, 6, -3, 2, lambda x, y, z:
         PAL["pack_hi"] if y == 6 else
         PAL["pack_sh"] if (x == -3 and (y <= 2 or z in (-3, 2))) else
         PAL["pack"])
    _box(v, -4, -4, 1, 3, -2, 1, PAL["pack_sh"])  # 뒤 포켓
    P["backpack"] = v
    # 검: 원점=손잡이, +x로 10
    v = {}
    _box(v, -2, 0, 0, 0, 0, 0, PAL["grip"])
    _box(v, 1, 1, -1, 1, 0, 0, PAL["guard"])
    _box(v, 2, 8, 0, 1, 0, 0, lambda x, y, z:
         PAL["blade"] if x <= 8 else PAL["blade_sh"])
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
    """전 파츠 복셀을 월드 좌표(최종 px 단위)로 변환. (중심, 색, 깊이보정)"""
    j = rig3d.joints3d(pose)
    out = []

    def place(name, origin, pitch=0.0, yaw=0.0, shade=1.0):
        for (vx, vy, vz), col in parts[name].items():
            p = (vx * VOX, vy * VOX, vz * VOX)
            p = _rot_pitch(p, pitch)
            p = _rot_yaw(p, yaw)
            w = (origin[0] + p[0], origin[1] + p[1] + 7, origin[2] + p[2])  # 발바닥 앵커 보정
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
    # 검: 손목에서 sword_pitch 방향. 로컬 +x를 그 방향으로 회전
    # sword_pitch는 수직 아래 기준 각도라 +x축 기준으로는 pitch-90도 회전
    place("sword", j["wrist_near"], pose["sword_pitch"] - math.pi / 2, tyaw)
    return out


def render_voxel(parts, pose, camera, outline=True):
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
    # 면 정의: (법선, 모서리 오프셋 4개, 밝기)
    faces = [
        ((0, 0, 1), [(-h, -h, h), (h, -h, h), (h, h, h), (-h, h, h)], 1.0),
        ((0, 1, 0), [(-h, h, -h), (h, h, -h), (h, h, h), (-h, h, h)], 1.18),
        ((1, 0, 0), [(h, -h, h), (h, -h, -h), (h, h, -h), (h, h, h)], 0.88),
        ((-1, 0, 0), [(-h, -h, -h), (-h, -h, h), (-h, h, h), (-h, h, -h)], 0.72),
        ((0, 0, -1), [(h, -h, -h), (-h, -h, -h), (-h, h, -h), (h, h, -h)], 0.62),
        ((0, -1, 0), [(-h, -h, h), (h, -h, h), (h, -h, -h), (-h, -h, -h)], 0.55),
    ]
    # 카메라 방향 (월드): 방위각/앙각에서 역산한 시선 반대 벡터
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
    if outline:
        c = add_outline_ss(c)
    return c  # SS 해상도 유지


def add_outline_ss(img, color=(26, 24, 32)):
    """슈퍼샘플 단계에서 실루엣을 팽창시켜 외곽선을 깐다.
    이후 커버리지 축소가 외곽선 가장자리를 반투명 소수 픽셀로 만든다."""
    from PIL import ImageFilter
    a = img.split()[3]
    dil = a.filter(ImageFilter.MaxFilter(SS * 2 + 1))
    out = Image.new("RGBA", img.size, color + (0,))
    out.putalpha(dil)
    out.alpha_composite(img)
    return out


def add_outline(img, color=(26, 24, 32)):
    """실루엣 바깥 1px 외곽선 재생성 (통합 후처리)."""
    a = img.split()[3].point(lambda v: 255 if v > 90 else 0)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    op = out.load(); ap = a.load()
    W, H = img.size
    for y in range(H):
        for x in range(W):
            if ap[x, y] == 0 and any(
                    0 <= x + dx < W and 0 <= y + dy < H and ap[x + dx, y + dy]
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                op[x, y] = color + (255,)
    out.alpha_composite(img)
    # 알파 이진화
    alpha = out.split()[3].point(lambda v: 255 if v > 90 else 0)
    out.putalpha(alpha)
    px = out.load()
    for y in range(H):
        for x in range(W):
            if px[x, y][3] == 0:
                px[x, y] = (0, 0, 0, 0)
    return out


# ------------------------------------------------------------ 빌드/비교
def finish(frames_ss):
    """소수 픽셀 후보정 순서: 커버리지 축소(알파=커버리지) ->
    공유 팔레트 양자화(색상만, 알파 유지)."""
    rig.CANVAS = CANVAS
    small = [coverage_downscale(f, CANVAS) for f in frames_ss]
    return quantize_preserve_alpha(small, max_colors=24)


def finish_binary(frames_ss):
    """대조군: 이진 알파 강제 (구 규격). 계단 현상 비교용."""
    rig.CANVAS = CANVAS
    small = [coverage_downscale(f, CANVAS) for f in frames_ss]
    binary = []
    for f in small:
        a = f.split()[3].point(lambda v: 255 if v >= 128 else 0)
        img = f.copy(); img.putalpha(a)
        px = img.load()
        for y in range(img.height):
            for x in range(img.width):
                if px[x, y][3] == 0:
                    px[x, y] = (0, 0, 0, 0)
        binary.append(img)
    return quantize_preserve_alpha(binary, max_colors=24)


def save_variant(name, render_fn, finish_fn=finish):
    groups = {}
    allf = []
    for anim, n in (("walk", 30), ("attack", 18)):
        frames = [render_fn(p) for p in rig3d.poses3d(anim, n)]
        groups[anim] = frames
        allf += frames
    q = finish_fn(allf)
    pos = 0
    out = OUT / name
    (out / "frames").mkdir(parents=True, exist_ok=True)
    for anim, n, fps in (("walk", 30, 24), ("attack", 18, 24)):
        g = q[pos:pos + n]; pos += n
        groups[anim] = g
        for i, f in enumerate(g):
            f.save(out / "frames" / f"{anim}_{i:02d}.png")
        rig.save_gif(g, out / f"{anim}_x3.gif", fps)
    rig.contact_sheet(groups, out / "contact_sheet.png")
    return groups


def main():
    sheets = {
        "cutout-a": OUT / "candidates" /
        "media-generation-student-parts-sheet-round4-0-96fbc69c-5c89-4f65-b77a-280e2d500d99.webp",
        "cutout-b": OUT / "candidates" /
        "media-generation-student-parts-sheet-round4-chi-0-53deed69-ccdc-4368-97d4-b5b99dd47391.webp",
    }
    for name, sheet in sheets.items():
        parts = extract_native(sheet)
        pdir = OUT / name / "parts"
        pdir.mkdir(parents=True, exist_ok=True)
        for k, v in parts.items():
            v.save(pdir / f"{k}.png")
        save_variant(name, lambda p, parts=parts: render_cutout_hires(parts, p))
        print(name, "done")
    # 관절 커버 없는 대조군 (cutout-a)
    parts = extract_native(sheets["cutout-a"])
    save_variant("cutout-a-nocover",
                 lambda p: render_cutout_hires(parts, p, joint_covers=False))
    print("cutout-a-nocover done")
    # 복셀: 측면(방위각 0)과 약간 돌린 시점(18도) 비교
    vp = voxel_parts()
    save_variant("voxel-side", lambda p: render_voxel(vp, p, CAMERA))
    print("voxel-side done")
    cam18 = {"azimuth_deg": 18, "elevation_deg": 10}
    save_variant("voxel-diag", lambda p: render_voxel(vp, p, cam18))
    print("voxel-diag done")
    # 복셀 정면 시연 (방향 자유 검증)
    front = [render_voxel(vp, p, rig3d.CAMERAS["front"])
             for p in rig3d.poses3d("walk", 30)]
    rig.save_gif(finish(front), OUT / "voxel-diag" / "walk_front_x3.gif", 24)
    # 소수 픽셀 후보정 전/후 비교 (복셀 대각 기준)
    save_variant("voxel-diag-binary",
                 lambda p: render_voxel(vp, p, cam18),
                 finish_fn=finish_binary)
    make_comparison()
    (OUT / "build_meta.json").write_text(json.dumps(
        {"canvas": CANVAS, "anchor": ANCHOR, "supersample": SS,
         "voxel_px": VOX, "variants": ["cutout-a", "cutout-b",
                                       "cutout-a-nocover", "voxel-side",
                                       "voxel-diag"]},
        ensure_ascii=False, indent=1))


def make_comparison():
    """반투명 후보정 전(이진)/후(커버리지)를 확대해 나란히, 배경 위 합성 포함."""
    pose = rig3d.poses3d("attack", 18)[9]
    vp = voxel_parts()
    ss = render_voxel(vp, pose, {"azimuth_deg": 18, "elevation_deg": 10})
    cov = quantize_preserve_alpha([coverage_downscale(ss, CANVAS)], 24)[0]
    binf = finish_binary([ss])[0]
    crop = (40, 8, 150, 122)
    zoom = 6
    panels = []
    for img, bg in ((binf, (235, 235, 235)), (cov, (235, 235, 235)),
                    (binf, (86, 140, 74)), (cov, (86, 140, 74)),
                    (binf, (38, 40, 58)), (cov, (38, 40, 58))):
        base = Image.new("RGBA", CANVAS, bg + (255,))
        base.alpha_composite(img)
        panels.append(base.crop(crop).resize(
            ((crop[2] - crop[0]) * zoom, (crop[3] - crop[1]) * zoom),
            Image.NEAREST))
    W = panels[0].width
    sheet = Image.new("RGB", (W * 2 + 12, panels[0].height * 3 + 24),
                      (255, 255, 255))
    for i, panel in enumerate(panels):
        sheet.paste(panel.convert("RGB"),
                    ((i % 2) * (W + 12), (i // 2) * (panels[0].height + 12)))
    sheet.save(OUT / "coverage_comparison.png")
    # 알파 히스토그램 수치
    def stats(img):
        alphas = [px[3] for px in img.getdata()]
        return {"semi_px": sum(1 for a in alphas if 0 < a < 255),
                "opaque_px": sum(1 for a in alphas if a == 255)}
    (OUT / "coverage_stats.json").write_text(json.dumps(
        {"binary": stats(binf), "coverage": stats(cov)},
        ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()

