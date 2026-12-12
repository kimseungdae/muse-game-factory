"""공통 계약: 아트 규격(spec.json) 로딩/기본값, 실루엣 측정 유틸.

postprocess와 art_check가 같은 규격 스키마와 같은 측정 정의를 쓰도록
한 곳에 모은다. 규격 스키마 문서는 tools/postprocess/README.md 참조.
표준 라이브러리 + Pillow만 사용한다.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path

from PIL import Image, ImageChops

# 임계값 기본값. 규격 파일의 "thresholds"가 항목별로 덮어쓴다.
DEFAULT_THRESHOLDS = {
    "max_colors": 24,
    "semi_transparent_ratio_max": 0.0,  # 구 규격(참고용)
    "interior_semi_transparent_px_max": 0,  # 경계 반투명은 허용, 내부만 금지
    "anchor_error_px_max": 1,
    "centroid_x_stddev_px_max": 1.5,
    "attack_centroid_x_stddev_px_max": 3.0,
    "walk_iou": [0.75, 0.95],
    "attack_iou": [0.55, 0.90],
    "generic_iou": [0.55, 0.95],
    "isolated_components_max": 0,
    "isolated_max_px": 2,          # 이 크기 이하의 덩어리를 고립 픽셀로 본다
    "height_deviation_px_max": 6,
}

DEFAULT_SPEC = {
    "name": "sprite",
    "frame": {"width": 64, "height": 64},
    "anchor": {"x": 32, "y": 62},   # 발 앵커: 최하단 불투명 픽셀 y, 중심 x
    "max_colors": 24,
    "palette": None,                # ["#rrggbb", ...] 또는 null(자동 양자화)
    "background": {"mode": "auto", "color": None, "tolerance": 40},
    "grid": {"cols": None, "rows": None},
    "animations": [],               # [{name, kind, row?, frames, fps, loop}]
    "postprocess": {
        "alpha_threshold": 128,
        "isolated_max_px": 2,
        "align": "anchor",          # anchor: 프레임별 발 정렬 / cell: 셀 상대 위치 보존
    },
    "thresholds": {},
}


class SpecError(Exception):
    """규격/입력 문제 -> 호출자는 종료 코드 2(BLOCKED)로 보고한다."""


def parse_color(value):
    """'#rrggbb' / [r,g,b] / (r,g,b) -> (r,g,b). 실패 시 SpecError."""
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip().lstrip("#")
        if len(s) == 6:
            try:
                return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                pass
        raise SpecError(f"색상 형식이 잘못됨: {value!r} ('#rrggbb' 필요)")
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(int(c) for c in value)
    raise SpecError(f"색상 형식이 잘못됨: {value!r}")


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


_THRESHOLD_ALIASES = {
    "anchor_error_px": "anchor_error_px_max",
    "max_semi_transparent_ratio": "semi_transparent_ratio_max",
    "centroid_x_stddev_px": "centroid_x_stddev_px_max",
    "centroid_x_jitter_px": "centroid_x_stddev_px_max",
    "height_deviation_px": "height_deviation_px_max",
    # 프레임당 허용치를 전체 허용치로 보수적으로 해석한다(0이면 동일)
    "isolated_blobs_per_frame": "isolated_components_max",
}
_WARN_ALIASES = {
    "warn_colors": "max_colors",
    "warn_anchor_error_px": "anchor_error_px_max",
    "warn_semi_transparent_ratio": "semi_transparent_ratio_max",
    "warn_centroid_x_stddev_px": "centroid_x_stddev_px_max",
    "warn_height_deviation_px": "height_deviation_px_max",
    "warn_isolated_blobs_per_frame": "isolated_components_max",
    "warn_walk_iou": "walk_iou",
    "warn_attack_iou": "attack_iou",
}


def _normalize_raw(raw):
    """실험 규격의 변형 표기를 표준 스키마로 맞춘다.

    허용 변형: frame.anchor 중첩, palette {"guide": [...], "max_colors": n}
    (guide는 생성 가이드일 뿐 고정 팔레트가 아님), thresholds 별칭 이름과
    warn_* 경고 임계값.
    """
    raw = dict(raw)
    frame = raw.get("frame") or {}
    if "anchor" not in raw and isinstance(frame.get("anchor"), dict):
        raw["anchor"] = {k: frame["anchor"][k] for k in ("x", "y")
                         if k in frame["anchor"]}
    pal = raw.get("palette")
    if isinstance(pal, dict):
        if pal.get("max_colors") and "max_colors" not in raw:
            raw["max_colors"] = pal["max_colors"]
        if pal.get("guide") and not pal.get("colors") and not pal.get("file"):
            raw["palette_guide"] = pal["guide"]
            raw["palette"] = None
        elif pal.get("colors"):
            raw["palette"] = pal["colors"]
    thr = dict(raw.get("thresholds") or {})
    warn = {}
    for key in list(thr):
        if key in _WARN_ALIASES:
            warn[_WARN_ALIASES[key]] = thr.pop(key)
        elif key in _THRESHOLD_ALIASES:
            thr.setdefault(_THRESHOLD_ALIASES[key], thr.pop(key))
    raw["thresholds"] = thr
    raw["warn_thresholds"] = warn
    return raw


def load_spec(path):
    """규격 JSON을 읽어 기본값과 병합하고 검증한 dict를 돌려준다."""
    if path is None:
        spec = _deep_merge(DEFAULT_SPEC, {"warn_thresholds": {}})
    else:
        p = Path(path)
        if not p.is_file():
            raise SpecError(f"규격 파일 없음: {path}")
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise SpecError(f"규격 파일 읽기 실패: {path}: {e}") from e
        if not isinstance(raw, dict):
            raise SpecError(f"규격 파일은 JSON 객체여야 함: {path}")
        spec = _deep_merge(DEFAULT_SPEC, _normalize_raw(raw))
        spec["_spec_dir"] = str(p.resolve().parent)

    w, h = spec["frame"]["width"], spec["frame"]["height"]
    if not (isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0):
        raise SpecError(f"frame.width/height는 양의 정수여야 함: {spec['frame']}")
    ax, ay = spec["anchor"]["x"], spec["anchor"]["y"]
    if not (0 <= ax < w and 0 <= ay < h):
        raise SpecError(f"anchor가 프레임 밖임: {spec['anchor']} (프레임 {w}x{h})")
    if not (isinstance(spec["max_colors"], int) and 1 <= spec["max_colors"] <= 256):
        raise SpecError(f"max_colors는 1..256 정수여야 함: {spec['max_colors']}")

    # 팔레트: 리스트 또는 {"file": "palette.txt|png"} (규격 파일 기준 상대경로)
    pal = spec.get("palette")
    if isinstance(pal, dict) and pal.get("file"):
        spec["palette"] = _load_palette_file(
            Path(spec.get("_spec_dir", ".")) / pal["file"])
    elif pal is not None:
        if not isinstance(pal, list) or not pal:
            raise SpecError("palette는 비어 있지 않은 색상 목록이거나 null이어야 함")
        spec["palette"] = [parse_color(c) for c in pal]

    bg = spec["background"]
    if bg.get("mode") not in ("auto", "chromakey", "none"):
        raise SpecError(f"background.mode는 auto/chromakey/none 중 하나: {bg.get('mode')}")
    bg["color"] = parse_color(bg.get("color"))
    if bg["mode"] == "chromakey" and bg["color"] is None:
        raise SpecError("background.mode=chromakey이면 background.color가 필요함")

    if spec["postprocess"].get("align") not in ("anchor", "cell"):
        raise SpecError("postprocess.align은 anchor/cell 중 하나여야 함")

    anims = []
    for i, a in enumerate(spec.get("animations") or []):
        if not isinstance(a, dict) or not a.get("name"):
            raise SpecError(f"animations[{i}]에 name이 필요함")
        frames = a.get("frames")
        if not (isinstance(frames, int) and frames > 0):
            raise SpecError(f"animations[{i}].frames는 양의 정수여야 함")
        anims.append({
            "name": str(a["name"]),
            "kind": a.get("kind") or a["name"],   # walk/attack/그 외
            "row": a.get("row"),                  # 시트 입력 시 행 번호
            "frames": frames,
            "fps": a.get("fps") or 8,
            "loop": bool(a.get("loop", True)),
        })
    spec["animations"] = anims

    spec["_explicit_thresholds"] = sorted((spec.get("thresholds") or {}).keys())
    thr = dict(DEFAULT_THRESHOLDS)
    thr.update(spec.get("thresholds") or {})
    # max_colors는 최상위 값이 임계값 기본을 정한다(thresholds가 명시하면 그쪽 우선)
    if "max_colors" not in (spec.get("thresholds") or {}):
        thr["max_colors"] = spec["max_colors"]
    spec["thresholds"] = thr
    return spec


def _load_palette_file(path):
    if not path.is_file():
        raise SpecError(f"팔레트 파일 없음: {path}")
    if path.suffix.lower() == ".png":
        img = Image.open(path).convert("RGB")
        colors = sorted(set(img.getdata()))
    else:  # 텍스트: 한 줄에 #rrggbb 하나 (# 주석 허용)
        colors = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("//"):
                colors.append(parse_color(line.split()[0]))
    if not colors:
        raise SpecError(f"팔레트 파일이 비어 있음: {path}")
    return colors


# ---------------------------------------------------------------- 실루엣 측정

def opaque_mask(img, alpha_threshold=128):
    """RGBA 이미지 -> 불투명 픽셀 좌표 집합 {(x, y)}."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    data = rgba.getdata()
    return {(i % w, i // w) for i, px in enumerate(data) if px[3] >= alpha_threshold}


def components(mask):
    """8방향 연결 성분 목록. 각 성분은 좌표 집합."""
    remaining = set(mask)
    comps = []
    while remaining:
        seed = remaining.pop()
        comp = {seed}
        queue = deque([seed])
        while queue:
            x, y = queue.popleft()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nb = (x + dx, y + dy)
                    if nb in remaining:
                        remaining.discard(nb)
                        comp.add(nb)
                        queue.append(nb)
        comps.append(comp)
    return comps


def frame_metrics(img, alpha_threshold=128):
    """프레임 하나의 측정값. 빈 프레임이면 bbox 관련 값은 None."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    mask = opaque_mask(rgba, alpha_threshold)
    alpha = rgba.split()[3].load()
    semi = boundary_semi = interior_semi = 0
    for y in range(h):
        for x in range(w):
            if 0 < alpha[x, y] < 255:
                semi += 1
                # 경계 반투명: 투명 픽셀과 맞닿은 소수 커버리지 픽셀 (허용)
                # 내부 반투명: 투명과 안 닿은 반투명 (금지: 구멍/오염 신호)
                # 경계: 이웃에 낮은 커버리지(<128) 픽셀이 있는 반투명 띠.
                # 내부: 사방이 전부 높은 커버리지인데 혼자 반투명인 픽셀.
                if any(not (0 <= x + dx < w and 0 <= y + dy < h)
                       or alpha[x + dx, y + dy] < 128
                       for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy):
                    boundary_semi += 1
                else:
                    interior_semi += 1
    colors = {px[:3] for px in rgba.getdata() if px[3] >= alpha_threshold}
    m = {
        "width": w, "height": h,
        "opaque_px": len(mask),
        "semi_transparent_px": semi,
        "boundary_semi_px": boundary_semi,
        "interior_semi_px": interior_semi,
        "colors": colors,
        "mask": mask,
        "bbox": None, "bottom_y": None, "centroid_x": None,
        "centroid_y": None, "silhouette_height": None,
    }
    if mask:
        xs = [p[0] for p in mask]
        ys = [p[1] for p in mask]
        m["bbox"] = [min(xs), min(ys), max(xs), max(ys)]
        m["bottom_y"] = max(ys)
        m["centroid_x"] = sum(xs) / len(xs)
        m["centroid_y"] = sum(ys) / len(ys)
        m["silhouette_height"] = max(ys) - min(ys) + 1
    return m


def silhouette_iou(mask_a, mask_b):
    union = mask_a | mask_b
    if not union:
        return 1.0
    return len(mask_a & mask_b) / len(union)


# ------------------------------------------------------------ 소수 픽셀 후보정
def coverage_downscale(img, size):
    """고해상도 렌더를 목표 크기로 축소하되 소수 픽셀을 반투명으로 남긴다.

    사용자 지적 (실험 A 4라운드): "실제 줄으면 애매하게 픽셀이 반개 또는
    0.3개 이런식으로 되어버릴꺼야 그래서 픽셀 후보정을 해야될꺼 같은데
    소수점은 반투명으로 처리하는거지"

    알파 = 픽셀 커버리지 비율, 색상 = 커버리지 가중 평균 (premultiplied
    BOX 축소 후 unpremultiply). 내부 픽셀은 불투명하게 남고 경계 소수
    픽셀만 반투명이 된다. 이진 알파로 강제하면 계단/깜빡임이 생긴다.
    """
    rgba = img.convert("RGBA")
    if rgba.size == size:
        return rgba
    r, g, b, a = rgba.split()
    # premultiply: 채널*알파/255 (BOX 축소하면 커버리지 가중합)
    premul = Image.merge("RGBA", (ImageChops.multiply(r, a),
                                  ImageChops.multiply(g, a),
                                  ImageChops.multiply(b, a), a))
    small = premul.resize(size, Image.BOX)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    sp, op = small.load(), out.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pr, pg, pb, pa = sp[x, y]
            if pa == 0:
                continue
            op[x, y] = (min(255, pr * 255 // pa), min(255, pg * 255 // pa),
                        min(255, pb * 255 // pa), pa)
    return out


def quantize_preserve_alpha(frames, max_colors=24):
    """공유 팔레트 양자화하되 알파(커버리지)는 그대로 유지한다.

    순서: 커버리지 축소 -> 팔레트 양자화(색상만) -> 알파 재부착.
    팔레트는 알파>=128 픽셀만으로 뽑아 경계 반투명 색이 팔레트를
    오염시키지 않게 한다. 반대로 양자화 후 축소하면 팔레트 색이
    섞여 색상 수가 다시 늘어난다.
    """
    samples = []
    for f in frames:
        samples += [px[:3] for px in list(f.convert("RGBA").getdata())[::4]
                    if px[3] >= 128]
    if not samples:
        return frames
    strip = Image.new("RGB", (len(samples), 1))
    strip.putdata(samples)
    pal_img = strip.quantize(colors=max_colors, method=Image.MEDIANCUT)
    out = []
    for f in frames:
        rgba = f.convert("RGBA")
        q = rgba.convert("RGB").quantize(palette=pal_img,
                                         dither=Image.NONE).convert("RGB")
        img = q.convert("RGBA")
        img.putalpha(rgba.split()[3])
        # 내부 반투명 스냅: 사방이 높은 커버리지인 반투명 픽셀은
        # 실루엣 내부이므로 불투명으로 확정한다 (경계 띠만 반투명 유지)
        alpha = img.split()[3]
        for _ in range(4):  # 반투명 덩어리도 안쪽부터 확정
            ap = alpha.load()
            snap = [(x, y) for y in range(img.height) for x in range(img.width)
                    if 0 < ap[x, y] < 255 and all(
                        0 <= x + dx < img.width and 0 <= y + dy < img.height
                        and ap[x + dx, y + dy] >= 128
                        for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy)]
            if not snap:
                break
            for x, y in snap:
                alpha.putpixel((x, y), 255)
        img.putalpha(alpha)
        px = img.load()
        for y in range(img.height):
            for x in range(img.width):
                if px[x, y][3] == 0:
                    px[x, y] = (0, 0, 0, 0)
        out.append(img)
    return out
