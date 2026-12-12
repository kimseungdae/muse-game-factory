#!/usr/bin/env python3
"""sprite-forge: 쉐이프(의미 색상 마스크) -> 도트 스프라이트 자체 변환 도구.

실험 A 6라운드 (사용자 지시):
"Pixellab 전용도구도 결국 규칙이 있고 방법이 있는거잖아 그걸 우리가 만들면 되는거지"

전용 생성 도구가 내부적으로 하는 일을 규칙으로 대체한다:
  뼈대(rig3d) -> 쉐이프(shape, 부위별 의미 색상) -> [sprite-forge]
  -> 커버리지 축소 -> 공유 팔레트 양자화 -> 수치검증

sprite-forge의 규칙:
  1. 의미 마스크 분류: 쉐이프 픽셀을 가장 가까운 의미 색상으로 분류해
     부위 라벨맵을 만든다 (먼 쪽 팔다리는 far 변형으로 구분).
  2. 부위별 3톤 명암: 광원 방향(기본 좌상단) 기준, 부위 경계에서
     광원 쪽 테두리는 light, 반대쪽 테두리는 dark, 내부는 base.
     먼 쪽 부위는 한 단계 어둡게 (깊이 구분).
  3. 외곽선: 실루엣 경계 1px를 outline 색으로. 내부 경계는 설정된
     부위 쌍(머리카락/피부, 블레이저/셔츠 등)만 선택적으로 긋는다.
  4. 디테일 규칙: 눈/눈썹/입/볼터치, 머리카락 결, 라펠/단추/주머니,
     넥타이 줄무늬, 가방 스트랩/버클, 바지 주름선, 소매 커프,
     검 날 능선/손잡이 감기. 전부 관절 좌표 + 부위 마스크 클리핑으로
     그리므로 포즈가 바뀌어도 같은 규칙이 따라간다.
  5. 캐릭터 설정 분리: 색상 팔레트/디테일 토글은 characters/*.json.
     다른 캐릭터는 설정만 바꿔 재사용한다 (쉐이프 의미 라벨이 같을 때).

한계는 README.md 참조. 표준 라이브러리 + Pillow + numpy.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rig"))
sys.path.insert(0, str(HERE.parent / "lib"))
import rig  # noqa: E402
import rig3d  # noqa: E402
import shape  # noqa: E402
from sprite_common import coverage_downscale, quantize_preserve_alpha  # noqa: E402

CANVAS = rig3d.CANVAS


def hex2rgb(s):
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


# ------------------------------------------------------------ 의미 마스크
def semantic_labels(hires: Image.Image):
    """쉐이프 고해상도 이미지 -> (라벨맵, far맵, 알파) 고해상도 기준.

    라벨은 shape.SEMANTIC 키의 인덱스, 배경은 -1.
    먼 쪽 팔다리는 FAR_FACTOR만큼 어둡게 칠해져 있어 별도 후보로 분류한다.
    """
    names = list(shape.SEMANTIC)
    cands, cand_label, cand_far = [], [], []
    for i, name in enumerate(names):
        cands.append(shape.SEMANTIC[name]); cand_label.append(i); cand_far.append(False)
        cands.append(shape._shade(shape.SEMANTIC[name], shape.FAR_FACTOR))
        cand_label.append(i); cand_far.append(True)
    arr = np.asarray(hires.convert("RGBA")).astype(np.int32)
    alpha = arr[:, :, 3]
    rgb = arr[:, :, :3]
    cand = np.array(cands, dtype=np.int32)
    # 픽셀별 최근접 의미 색상 (청크 단위)
    h, w = alpha.shape
    flat = rgb.reshape(-1, 3)
    idx = np.empty(len(flat), dtype=np.int32)
    for s in range(0, len(flat), 65536):
        chunk = flat[s:s + 65536]
        d = ((chunk[:, None, :] - cand[None, :, :]) ** 2).sum(axis=2)
        idx[s:s + 65536] = d.argmin(axis=1)
    idx = idx.reshape(h, w)
    labels = np.array(cand_label, dtype=np.int32)[idx]
    far = np.array(cand_far, dtype=bool)[idx]
    labels = np.where(alpha >= 128, labels, -1)
    return names, labels, far, alpha


def majority_downscale(labels, far, size):
    """라벨맵을 목표 크기로 다수결 축소 (블록 내 최빈 라벨)."""
    h, w = labels.shape
    tw, th = size
    bh, bw = h // th, w // tw
    lab = labels[:th * bh, :tw * bw].reshape(th, bh, tw, bw)
    frm = far[:th * bh, :tw * bw].reshape(th, bh, tw, bw)
    n = int(labels.max()) + 2  # -1 배경 포함 오프셋
    out_lab = np.full((th, tw), -1, dtype=np.int32)
    out_far = np.zeros((th, tw), dtype=bool)
    for y in range(th):
        for x in range(tw):
            block = lab[y, :, x, :].ravel()
            counts = np.bincount(block + 1, minlength=n)
            best = int(counts.argmax()) - 1
            out_lab[y, x] = best
            if best >= 0:
                sel = block == best
                out_far[y, x] = frm[y, :, x, :].ravel()[sel].mean() > 0.5
    return out_lab, out_far


# ------------------------------------------------------------ 명암 규칙
def _shift(mask, dx, dy):
    out = np.zeros_like(mask)
    h, w = mask.shape
    ys = slice(max(0, dy), h + min(0, dy)); xs = slice(max(0, dx), w + min(0, dx))
    yt = slice(max(0, -dy), h - max(0, dy)); xt = slice(max(0, -dx), w - max(0, dx))
    out[yt, xt] = mask[ys, xs]
    return out


def tone_map(labels, light_dir, tones=3):
    """부위별 명암 밴드. tones=5면 테두리에서 안쪽으로
    dark2/dark/base/light/light2의 5단계 회화적 그라데이션을 만든다."""
    lx, ly = light_dir
    # 광원 방향 단위 스텝 (예: (-1,-1))
    sx = int(round(lx)) or (1 if lx > 0 else -1)
    sy = int(round(ly)) or (1 if ly > 0 else -1)
    mid = tones // 2
    tone = np.full(labels.shape, mid, dtype=np.int32)
    for lab in np.unique(labels):
        if lab < 0:
            continue
        mask = labels == lab
        # 광원 방향 거리 밴드: 광원 쪽 테두리부터 밝게, 반대쪽부터 어둡게
        for step in range(1, mid + 1):
            light_edge = mask & ~_shift(mask, sx * step, sy * step)
            dark_edge = mask & ~_shift(mask, -sx * step, -sy * step)
            # 바깥 밴드(step=1)가 가장 극단, 안쪽으로 갈수록 base에 접근
            tone[dark_edge] = min(tone[dark_edge].min(initial=mid), step - 1) if False else np.minimum(tone[dark_edge], step - 1)
            tone[light_edge] = np.maximum(tone[light_edge], tones - step)
    return tone


# ------------------------------------------------------------ 디테일 규칙
def _line(d, a, b, color, width=1):
    d.line([a, b], fill=color + (255,), width=width)


def draw_details(img, labels, names, joints, cfg):
    """관절 좌표 기반 디테일. 부위 마스크 밖으로 나간 선은 지운다."""
    det = cfg.get("details", {})
    mats = cfg["materials"]
    d = ImageDraw.Draw(img)
    idx = {n: i for i, n in enumerate(names)}

    def mask_of(name):
        return labels == idx[name]

    def clip(mask, fn):
        before = np.asarray(img).copy()
        fn()
        after = np.asarray(img)
        keep = mask[:, :, None]
        img.paste(Image.fromarray(np.where(keep, after, before).astype(np.uint8)))

    def J(name):
        p = joints[name]
        return (p[0], p[1])

    head = J("head"); neck = J("neck"); hip = J("hip")
    hx, hy = head[0] + 2, head[1] - 5  # shape.py 머리 중심과 동일 규약

    if det.get("hair_strands"):
        def strands():
            dark = hex2rgb(mats["hair"]["dark"]); light = hex2rgb(mats["hair"]["light"])
            for i, off in enumerate((-8, -4, 0, 4)):
                _line(d, (hx + off - 3, hy - 12), (hx + off + 2, hy - 2),
                      light if i % 2 else dark, 1)
        clip(mask_of("hair"), strands)
    if det.get("eye"):
        hs = cfg.get("style", {}).get("head_scale", 1.0)
        ex, ey = hx + 8 * hs, hy + 1
        ew, eh = max(2, round(2 * hs)), max(3, round(3.5 * hs))
        d.rectangle([ex, ey, ex + ew - 1, ey + eh - 1], fill=(20, 18, 28, 255))
        d.point((ex + ew - 1, ey), fill=(255, 255, 255, 255))
    if det.get("brow"):
        _line(d, (hx + 6, hy - 3), (hx + 10, hy - 3), hex2rgb(mats["hair"]["dark"]), 1)
    if det.get("mouth"):
        _line(d, (hx + 8, hy + 7), (hx + 10, hy + 7), hex2rgb(mats["skin"]["dark"]), 1)
    if det.get("blush"):
        def blush():
            d.rectangle([hx + 4, hy + 4, hx + 6, hy + 5], fill=(240, 150, 140, 255))
        clip(mask_of("skin"), blush)

    # 몸통 축 (목 -> 골반), 앞쪽 오프셋
    def torso_point(t, front=7):
        return (neck[0] + (hip[0] - neck[0]) * t + front,
                neck[1] + (hip[1] - neck[1]) * t)

    if det.get("lapel"):
        def lapel():
            dark = hex2rgb(mats["blazer"]["dark"])
            _line(d, (neck[0] + 1, neck[1] + 1), torso_point(0.45, 3), dark, 1)
            _line(d, (neck[0] + 11, neck[1] + 2), torso_point(0.45, 9), dark, 1)
        clip(mask_of("blazer"), lapel)
    if det.get("buttons"):
        def buttons():
            gold = hex2rgb(mats["guard"]["base"])
            for t in (0.55, 0.78):
                x, y = torso_point(t, 5)
                d.rectangle([x, y, x + 1, y + 1], fill=gold + (255,))
        clip(mask_of("blazer"), buttons)
    if det.get("pocket"):
        def pocket():
            x, y = torso_point(0.68, 0)
            _line(d, (x - 4, y), (x + 2, y), hex2rgb(mats["blazer"]["dark"]), 1)
        clip(mask_of("blazer"), pocket)
    if det.get("tie_stripe"):
        def stripe():
            light = hex2rgb(mats["tie"]["light"])
            for t in (0.25, 0.5, 0.75):
                x, y = torso_point(t, 6)
                _line(d, (x - 2, y), (x + 2, y - 2), light, 1)
        clip(mask_of("tie"), stripe)
    if det.get("pack_strap"):
        def strap():
            dark = hex2rgb(mats["pack"]["dark"])
            _line(d, J("shoulder_near"), (hip[0] - 2, hip[1] - 2), dark, 3)
        clip(mask_of("blazer"), strap)
    if det.get("pack_buckle"):
        def buckle():
            gold = hex2rgb(mats["guard"]["light"])
            mx, my = (hip[0] + neck[0]) / 2 - 15, (hip[1] + neck[1]) / 2
            d.rectangle([mx - 2, my - 2, mx + 2, my + 2], outline=gold + (255,))
        clip(mask_of("pack") | mask_of("pack_flap"), buckle)
    if det.get("trouser_crease"):
        def crease():
            light = hex2rgb(mats["trouser"]["light"])
            for side in ("near", "far"):
                for a, b in ((f"hip_{side}", f"knee_{side}"),
                             (f"knee_{side}", f"foot_{side}")):
                    pa, pb = J(a), J(b)
                    _line(d, (pa[0] + 2, pa[1]), (pb[0] + 2, pb[1]), light, 1)
        clip(mask_of("trouser"), crease)
    if det.get("sleeve_cuff"):
        def cuff():
            light = hex2rgb(mats["shirt"]["base"])
            for side in ("near", "far"):
                el, wr = J(f"elbow_{side}"), J(f"wrist_{side}")
                cx, cy = el[0] + (wr[0] - el[0]) * 0.82, el[1] + (wr[1] - el[1]) * 0.82
                dx, dy = wr[0] - el[0], wr[1] - el[1]
                ln = max(1.0, math.hypot(dx, dy)); nx, ny = -dy / ln, dx / ln
                _line(d, (cx - nx * 4, cy - ny * 4), (cx + nx * 4, cy + ny * 4),
                      light, 2)
        clip(mask_of("blazer"), cuff)
    if det.get("blade_ridge"):
        def ridge():
            wr = J("wrist_near"); _t = J("sword_tip")
            _ws = cfg.get("style", {}).get("weapon_length_scale", 1.0)
            tip = (wr[0] + (_t[0] - wr[0]) * _ws, wr[1] + (_t[1] - wr[1]) * _ws)
            dx, dy = tip[0] - wr[0], tip[1] - wr[1]
            ln = max(1.0, math.hypot(dx, dy)); ux, uy = dx / ln, dy / ln
            a = (wr[0] + ux * 7, wr[1] + uy * 7)
            _line(d, a, tip, hex2rgb(mats["blade"]["light"]), 1)
            _line(d, (a[0] - uy * 1.5, a[1] + ux * 1.5),
                  (tip[0] - uy * 1.5, tip[1] + ux * 1.5),
                  hex2rgb(mats["blade"]["dark"]), 1)
        clip(mask_of("blade"), ridge)
    if det.get("grip_wrap"):
        def wrap():
            wr = J("wrist_near"); _t = J("sword_tip")
            _ws = cfg.get("style", {}).get("weapon_length_scale", 1.0)
            tip = (wr[0] + (_t[0] - wr[0]) * _ws, wr[1] + (_t[1] - wr[1]) * _ws)
            dx, dy = tip[0] - wr[0], tip[1] - wr[1]
            ln = max(1.0, math.hypot(dx, dy)); ux, uy = dx / ln, dy / ln
            dark = hex2rgb(mats["grip"]["dark"])
            for t in (-3, -1, 1, 3):
                cx, cy = wr[0] + ux * t, wr[1] + uy * t
                _line(d, (cx + uy * 2, cy - ux * 2), (cx - uy * 2, cy + ux * 2),
                      dark, 1)
        clip(mask_of("grip"), wrap)
    return img


# ------------------------------------------------------------ 프레임 변환
def forge_frame(pose, cfg, camera=shape.CAMERA):
    hires = shape.render_shape(pose, camera, style=cfg.get("style"))
    names, labels_hi, far_hi, _ = semantic_labels(hires)
    labels, far = majority_downscale(labels_hi, far_hi, CANVAS)
    # 커버리지 알파: 고해상도 알파를 BOX 축소 (소수 픽셀 = 반투명)
    alpha_img = coverage_downscale(hires, CANVAS).split()[3]
    alpha = np.asarray(alpha_img).astype(np.int32)

    tones = int(cfg.get("shading_tones", 3))
    tone = tone_map(labels, cfg.get("light_dir", [-0.7, -0.7]), tones)
    mats = cfg["materials"]
    def tone_color(mat, t):
        # 5톤: dark/base/light에서 중간톤을 보간해 회화적 단계를 늘린다
        stops = [hex2rgb(mat["dark"]), hex2rgb(mat["base"]), hex2rgb(mat["light"])]
        pos = t / max(1, tones - 1) * 2
        lo = min(1, int(pos)); frac = pos - lo
        return tuple(round(stops[lo][c] * (1 - frac) + stops[lo + 1][c] * frac)
                     for c in range(3))
    img = np.zeros((CANVAS[1], CANVAS[0], 4), dtype=np.uint8)
    for i, name in enumerate(names):
        mat = mats.get(name)
        if mat is None:
            continue
        for t in range(tones):
            sel = (labels == i) & (tone == t) & ~far
            img[sel, :3] = tone_color(mat, t)
            sel_far = (labels == i) & (tone == t) & far
            img[sel_far, :3] = tone_color(mat, max(0, t - 1))
    img[:, :, 3] = np.where(labels >= 0, np.maximum(alpha, 128), alpha)
    img[labels < 0, 3] = np.minimum(img[labels < 0, 3], 127)
    out = Image.fromarray(img)

    # 내부 경계선 (설정된 부위 쌍만)
    idx = {n: i for i, n in enumerate(names)}
    arr = np.asarray(out).copy()
    outline = hex2rgb(cfg.get("outline", "#14161f"))
    for a_name, b_name in cfg.get("internal_boundary_pairs", []):
        if a_name not in idx or b_name not in idx:
            continue
        a_mask = labels == idx[a_name]
        b_mask = labels == idx[b_name]
        edge = a_mask & (_shift(b_mask, 1, 0) | _shift(b_mask, -1, 0)
                         | _shift(b_mask, 0, 1) | _shift(b_mask, 0, -1))
        arr[edge, :3] = outline
    # 실루엣 외곽선
    sil = labels >= 0
    edge = sil & (~_shift(sil, 1, 0) | ~_shift(sil, -1, 0)
                  | ~_shift(sil, 0, 1) | ~_shift(sil, 0, -1))
    arr[edge, :3] = outline
    arr[edge, 3] = 255
    for _ in range(max(0, int(cfg.get("outline_width", 1)) - 1)):
        inner = sil & ~edge & (_shift(edge, 1, 0) | _shift(edge, -1, 0)
                               | _shift(edge, 0, 1) | _shift(edge, 0, -1))
        arr[inner, :3] = outline
        arr[inner, 3] = 255
        edge = edge | inner
    out = Image.fromarray(arr)

    joints = rig3d.project_joints(rig3d.joints3d(pose), camera)
    out = draw_details(out, labels, names, joints, cfg)
    return out


def forge_animation(name, n, cfg):
    frames = [forge_frame(p, cfg) for p in rig3d.poses3d(name, n)]
    return frames


def main():
    ap = argparse.ArgumentParser(description="쉐이프 -> 도트 스프라이트 자체 변환")
    ap.add_argument("--character", default=str(HERE / "characters" / "student.json"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--walk", type=int, default=30)
    ap.add_argument("--attack", type=int, default=18)
    ap.add_argument("--fps", type=int, default=24)
    a = ap.parse_args()
    cfg = json.loads(Path(a.character).read_text(encoding="utf-8"))
    out = Path(a.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    groups, all_frames = {}, []
    for name, n in (("walk", a.walk), ("attack", a.attack)):
        frames = forge_animation(name, n, cfg)
        groups[name] = frames
        all_frames += frames
    quantized = quantize_preserve_alpha(all_frames,
                                        max_colors=cfg.get("max_colors", 24))
    pos = 0
    for name, n in (("walk", a.walk), ("attack", a.attack)):
        q = quantized[pos:pos + n]; pos += n
        groups[name] = q
        for i, f in enumerate(q):
            f.save(out / "frames" / f"{name}_{i:02d}.png")
        rig.save_gif(q, out / f"{name}_x3.gif", a.fps)
    rig.contact_sheet(groups, out / "contact_sheet.png", cols=10)
    print(f"done: sprite-forge {cfg.get('name')} walk {a.walk} / attack {a.attack} -> {out}")


if __name__ == "__main__":
    main()
