#!/usr/bin/env python3
"""스프라이트 후처리: 배경 제거 -> 프레임 분할 -> 앵커 정렬 -> 공유 팔레트 양자화.

결정적 도구만 사용한다(모델 개입 금지). 입력은 스프라이트 시트 한 장
(행=애니메이션, 열=프레임) 또는 프레임 PNG 목록이다.
출력: 고정 캔버스 프레임 PNG, 컨택트시트, 애니메이션별 GIF,
오버레이 리뷰 이미지, postprocess_report.json.

종료 코드: 0 통과 / 1 빈 프레임 등 후처리 실패(오버레이는 남김) /
2 BLOCKED(입력·규격 문제).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from PIL import Image, ImageDraw  # noqa: E402

from sprite_common import SpecError, components, load_spec, opaque_mask, parse_color  # noqa: E402


# ------------------------------------------------------------------ 입력 분할

def split_sheet(sheet, spec, cols_override=None, rows_override=None):
    """시트를 애니메이션별 셀 목록으로 자른다. 반환: [(anim, [cell, ...]), ...]"""
    anims = spec["animations"]
    grid = spec["grid"]
    if anims:
        rows = rows_override or grid.get("rows") or len(anims)
        cols = cols_override or grid.get("cols") or max(a["frames"] for a in anims)
    else:
        rows = rows_override or grid.get("rows") or 1
        cols = cols_override or grid.get("cols")
        if not cols:
            raise SpecError("animations가 없으면 --cols 또는 규격 grid.cols가 필요함")
        anims = [{"name": f"row{r}", "kind": "generic", "row": r,
                  "frames": cols, "fps": 8, "loop": True} for r in range(rows)]
    if sheet.width < cols or sheet.height < rows:
        raise SpecError(f"시트({sheet.width}x{sheet.height})가 격자 {cols}x{rows}보다 작음")
    # 나눠떨어지지 않아도 경계를 균등 분배한다(셀 크기가 1px 차이 날 수 있음)
    ys = [round(i * sheet.height / rows) for i in range(rows + 1)]
    groups = []
    for i, anim in enumerate(anims):
        row = anim["row"] if anim["row"] is not None else i
        if not (0 <= row < rows):
            raise SpecError(f"애니메이션 {anim['name']}의 row={row}가 격자 행 수 {rows} 밖임")
        # 행마다 프레임 수가 다르면(걷기 8 / 공격 6) 각 행을 자기 프레임 수로
        # 나눈다. --cols나 규격 grid.cols가 있으면 그 격자를 전 행에 강제한다.
        row_cols = cols if (cols_override or grid.get("cols")) else anim["frames"]
        if anim["frames"] > row_cols:
            raise SpecError(f"애니메이션 {anim['name']} 프레임 {anim['frames']} > 열 수 {row_cols}")
        xs = [round(j * sheet.width / row_cols) for j in range(row_cols + 1)]
        cells = [sheet.crop((xs[c], ys[row], xs[c + 1], ys[row + 1]))
                 for c in range(anim["frames"])]
        groups.append((anim, cells))
    return groups, {"cols": cols, "rows": rows,
                    "cell_size": [sheet.width // cols, sheet.height // rows]}


def group_frame_files(paths, spec):
    """프레임 PNG 목록을 규격 animations 순서대로 묶는다."""
    anims = spec["animations"]
    images = []
    for p in paths:
        if not Path(p).is_file():
            raise SpecError(f"프레임 파일 없음: {p}")
        images.append(Image.open(p).convert("RGBA"))
    if not anims:
        anim = {"name": "frames", "kind": "generic", "row": None,
                "frames": len(images), "fps": 8, "loop": True}
        return [(anim, images)]
    expected = sum(a["frames"] for a in anims)
    if len(images) != expected:
        raise SpecError(f"프레임 수 불일치: 파일 {len(images)}장, 규격 합계 {expected}장")
    groups, pos = [], 0
    for anim in anims:
        groups.append((anim, images[pos:pos + anim["frames"]]))
        pos += anim["frames"]
    return groups


# ------------------------------------------------------------------ 배경 제거

def _color_dist2(a, b):
    return sum((x - y) ** 2 for x, y in zip(a[:3], b[:3]))


def remove_background(cell, bg_spec):
    """테두리에서 flood fill로 배경색과 이어진 영역만 투명화한다.

    내부에 갇힌 같은 색(예: 초록 옷)은 보존된다. auto 모드는 네 모서리
    다수 색을 배경으로 추정하고, 모서리가 이미 투명하면 건너뛴다.
    반환: (RGBA 이미지, 감지된 배경색 또는 None)
    """
    img = cell.convert("RGBA")
    mode = bg_spec["mode"]
    if mode == "none":
        return img, None
    w, h = img.size
    px = img.load()
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    if mode == "auto":
        opaque_corners = [c for c in corners if c[3] >= 128]
        if len(opaque_corners) <= 1:
            return img, None  # 이미 투명 배경으로 봄
        bg = Counter(c[:3] for c in opaque_corners).most_common(1)[0][0]
    else:  # chromakey
        bg = bg_spec["color"]
    tol2 = bg_spec["tolerance"] ** 2
    seen = [[False] * w for _ in range(h)]
    queue = deque()
    for x in range(w):
        queue += [(x, 0), (x, h - 1)]
    for y in range(h):
        queue += [(0, y), (w - 1, y)]
    while queue:
        x, y = queue.popleft()
        if seen[y][x]:
            continue
        seen[y][x] = True
        p = px[x, y]
        if p[3] < 128 or _color_dist2(p, bg) > tol2:
            continue
        px[x, y] = (p[0], p[1], p[2], 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx]:
                queue.append((nx, ny))
    return img, bg


# ------------------------------------------------------------------ 격자 스냅

def majority_downscale(img, tw, th, alpha_threshold):
    """셀 다수결 축소: 출력 픽셀 = 대응 셀 안 불투명 픽셀의 최빈 색.

    불투명 비율이 절반 미만인 셀은 투명이 된다. 알파는 0/255로 이진화된다.
    """
    src = img.convert("RGBA")
    sw, sh = src.size
    if (sw, sh) == (tw, th):
        out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        out.putdata([(r, g, b, 255) if a >= alpha_threshold else (0, 0, 0, 0)
                     for r, g, b, a in src.getdata()])
        return out
    counters = [Counter() for _ in range(tw * th)]
    opaque_counts = [0] * (tw * th)
    cell_counts = [0] * (tw * th)
    data = list(src.getdata())
    for sy in range(sh):
        oy = min(th - 1, sy * th // sh)
        row = sy * sw
        for sx in range(sw):
            ox = min(tw - 1, sx * tw // sw)
            idx = oy * tw + ox
            cell_counts[idx] += 1
            r, g, b, a = data[row + sx]
            if a >= alpha_threshold:
                opaque_counts[idx] += 1
                counters[idx][(r, g, b)] += 1
    out_data = []
    for idx in range(tw * th):
        if opaque_counts[idx] * 2 >= cell_counts[idx] and counters[idx]:
            r, g, b = counters[idx].most_common(1)[0][0]
            out_data.append((r, g, b, 255))
        else:
            out_data.append((0, 0, 0, 0))
    out = Image.new("RGBA", (tw, th))
    out.putdata(out_data)
    return out


def remove_isolated(img, max_px):
    """max_px 이하 크기의 연결 덩어리를 지운다. 반환: (이미지, 제거 덩어리 수)"""
    if max_px <= 0:
        return img, 0
    mask = opaque_mask(img)
    removed = 0
    px = img.load()
    for comp in components(mask):
        if len(comp) <= max_px:
            removed += 1
            for x, y in comp:
                px[x, y] = (0, 0, 0, 0)
    return img, removed


# ------------------------------------------------------------------ 팔레트 양자화

def shared_palette(frames, spec):
    """전 프레임 공유 팔레트. 규격 팔레트가 있으면 그것, 없으면 median-cut."""
    if spec["palette"]:
        return list(spec["palette"]), "spec"
    colors = Counter()
    for f in frames:
        for r, g, b, a in f.getdata():
            if a >= 128:
                colors[(r, g, b)] += 1
    if len(colors) <= spec["max_colors"]:
        return sorted(colors), "already_within_limit"
    # 불투명 픽셀만 모아 양자화해야 투명 영역 색이 팔레트를 오염시키지 않는다
    strip_w = 256
    strip_h = max(1, (sum(colors.values()) + strip_w - 1) // strip_w)
    strip = Image.new("RGB", (strip_w, strip_h))
    pixels = []
    for color, n in colors.items():
        pixels.extend([color] * n)
    pixels.extend([(0, 0, 0)] * (strip_w * strip_h - len(pixels)))
    strip.putdata(pixels)
    quantized = strip.quantize(colors=spec["max_colors"],
                               method=Image.MEDIANCUT, dither=Image.NONE)
    raw = quantized.getpalette()[:spec["max_colors"] * 3]
    palette = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    # 실제로 쓰인 색만 남긴다
    used = {palette[i] for i in quantized.getdata()}
    return sorted(used), "median_cut"


def apply_palette(img, palette, cache):
    out = []
    for r, g, b, a in img.getdata():
        if a < 128:
            out.append((0, 0, 0, 0))
            continue
        key = (r, g, b)
        mapped = cache.get(key)
        if mapped is None:
            mapped = min(palette, key=lambda c: _color_dist2(key, c))
            cache[key] = mapped
        out.append((*mapped, 255))
    result = Image.new("RGBA", img.size)
    result.putdata(out)
    return result


# ------------------------------------------------------------------ 정렬/출력

def foot_centroid_x(mask, content_height):
    """하단 15% 영역(발·다리) 불투명 픽셀의 무게중심 x.

    bbox 중심 정렬은 공격 무기처럼 한쪽으로 뻗는 요소가 몸통까지 밀어
    프레임 간 실루엣을 어긋나게 한다. 발 기준 정렬이 앵커 규격의 취지다.
    """
    bottom = max(y for _, y in mask)
    band_top = bottom - max(2, round(content_height * 0.15)) + 1
    xs = [x for x, y in mask if y >= band_top]
    return sum(xs) / len(xs)


def place_on_canvas(content, spec, offset_x, offset_y):
    """스냅된 셀을 고정 캔버스에 놓는다(캔버스 밖은 잘린다)."""
    W, H = spec["frame"]["width"], spec["frame"]["height"]
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(content, (offset_x, offset_y), content)
    return canvas


def checkerboard(w, h, cell=8):
    img = Image.new("RGB", (w, h), (200, 200, 200))
    d = ImageDraw.Draw(img)
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if (x // cell + y // cell) % 2:
                d.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(160, 160, 160))
    return img


def save_contact_sheet(groups_frames, spec, path, overlay=False):
    """행=애니메이션 컨택트시트. overlay면 앵커 십자선과 bbox를 그린다."""
    W, H = spec["frame"]["width"], spec["frame"]["height"]
    gap, label_h = 4, 14
    cols = max(len(frames) for _, frames in groups_frames)
    sheet = checkerboard(cols * (W + gap) + gap,
                         len(groups_frames) * (H + label_h + gap) + gap)
    d = ImageDraw.Draw(sheet)
    for r, (anim, frames) in enumerate(groups_frames):
        y0 = gap + r * (H + label_h + gap)
        d.text((gap, y0), f"{anim['name']} ({anim['kind']})", fill=(20, 20, 20))
        for c, frame in enumerate(frames):
            x0 = gap + c * (W + gap)
            fy = y0 + label_h
            sheet.paste(frame, (x0, fy), frame)
            if overlay:
                ax, ay = x0 + spec["anchor"]["x"], fy + spec["anchor"]["y"]
                d.line([ax, fy, ax, fy + H - 1], fill=(255, 0, 0))
                d.line([x0, ay, x0 + W - 1, ay], fill=(255, 0, 0))
                mask = opaque_mask(frame)
                if mask:
                    xs = [p[0] for p in mask]
                    ys = [p[1] for p in mask]
                    d.rectangle([x0 + min(xs), fy + min(ys),
                                 x0 + max(xs), fy + max(ys)], outline=(0, 128, 255))
                else:
                    d.line([x0, fy, x0 + W - 1, fy + H - 1], fill=(255, 0, 0), width=2)
                    d.line([x0 + W - 1, fy, x0, fy + H - 1], fill=(255, 0, 0), width=2)
    sheet.save(path)


def save_gif(frames, anim, path):
    """투명 배경 GIF. 팔레트 모드로 바꿔 투명 인덱스를 지정한다."""
    converted = []
    for frame in frames:
        p = frame.convert("RGB").quantize(colors=255, method=Image.MEDIANCUT,
                                          dither=Image.NONE)
        alpha = frame.getchannel("A")
        transparent = [255 if a < 128 else 0 for a in alpha.getdata()]
        mask = Image.new("L", frame.size)
        mask.putdata(transparent)
        p.paste(255, mask=mask)
        p.info["transparency"] = 255
        converted.append(p)
    duration = max(20, round(1000 / anim["fps"]))
    converted[0].save(path, save_all=True, append_images=converted[1:],
                      duration=duration, loop=0 if anim["loop"] else 1,
                      transparency=255, disposal=2)


# ------------------------------------------------------------------ 파이프라인

def run(groups, spec, out_dir):
    pp = spec["postprocess"]
    W, H = spec["frame"]["width"], spec["frame"]["height"]
    anchor_y = spec["anchor"]["y"]
    report = {"name": spec["name"], "frame": spec["frame"], "anchor": spec["anchor"],
              "animations": [], "empty_frames": []}

    # 1) 배경 제거 + 프레임별 bbox/발 중심 측정 (셀 좌표계)
    prepared = []  # (anim, [{img, bbox, foot_cx, bg, cell_size}...])
    measured = []
    for anim, cells in groups:
        items = []
        for cell in cells:
            img, bg = remove_background(cell, spec["background"])
            mask = opaque_mask(img, pp["alpha_threshold"])
            bbox = foot_cx = None
            if mask:
                xs = [p[0] for p in mask]
                ys = [p[1] for p in mask]
                bbox = (min(xs), min(ys), max(xs), max(ys))
                foot_cx = foot_centroid_x(mask, bbox[3] - bbox[1] + 1)
                measured.append((bbox, foot_cx, cell.size))
            items.append({"img": img, "bbox": bbox, "foot_cx": foot_cx,
                          "bg": bg, "cell_size": cell.size})
        prepared.append((anim, items))

    # 2) 공통 축소 배율 (확대는 하지 않음).
    #    anchor 정렬: 발 중심을 앵커에 놓았을 때 어느 프레임도 캔버스를
    #    넘지 않는 가장 큰 배율. cell 정렬: 셀 전체가 캔버스에 들어가는 배율.
    anchor_x = spec["anchor"]["x"]
    if not measured:
        scale = 1.0
    elif pp["align"] == "cell":
        scale = min([1.0] + [W / s[0] for _, _, s in measured]
                    + [H / s[1] for _, _, s in measured])
    else:
        # 가장자리 여백 1px를 남긴다: 캔버스 끝에 딱 붙으면 잘림으로
        # 읽히고 verify의 edge_clipping 검사가 잡는다.
        margin = 1
        scale = 1.0
        for (x0, y0, x1, y1), foot_cx, _ in measured:
            scale = min(scale,
                        (anchor_x - margin) / max(1.0, foot_cx - x0),
                        (W - 1 - margin - anchor_x) / max(1.0, x1 - foot_cx),
                        (anchor_y - margin) / max(1.0, y1 - y0))
    report["scale"] = scale

    # cell 정렬용 공통 오프셋: 합집합 bbox 하단/발 중심을 앵커에 맞춘다
    cell_offset = None
    if pp["align"] == "cell" and measured:
        uy1 = max(b[3] for b, _, _ in measured)
        mean_foot = sum(f for _, f, _ in measured) / len(measured)
        cell_offset = (round(anchor_x - mean_foot * scale),
                       round(anchor_y - uy1 * scale))

    # 3) 격자 스냅 + 알파 이진화 + 고립 픽셀 제거 + 캔버스 배치.
    #    트림하지 않고 셀 전체를 공통 격자로 스냅해야 프레임 간 격자
    #    위상이 어긋나지 않는다.
    groups_frames = []
    for anim, items in prepared:
        frames, frame_reports = [], []
        for i, item in enumerate(items):
            if item["bbox"] is None:
                frames.append(Image.new("RGBA", (W, H), (0, 0, 0, 0)))
                report["empty_frames"].append(f"{anim['name']}_{i:02d}")
                frame_reports.append({"index": i, "empty": True,
                                      "bg_detected": item["bg"]})
                continue
            cw, ch = item["cell_size"]
            snapped = majority_downscale(
                item["img"], max(1, round(cw * scale)),
                max(1, round(ch * scale)), pp["alpha_threshold"])
            snapped, removed = remove_isolated(snapped, pp["isolated_max_px"])
            if pp["align"] == "cell":
                offset = cell_offset
            else:
                mask = opaque_mask(snapped)
                if mask:
                    bottom = max(y for _, y in mask)
                    foot = foot_centroid_x(
                        mask, bottom - min(y for _, y in mask) + 1)
                    offset = (round(anchor_x - foot), anchor_y - bottom)
                else:  # 스냅/제거 후 비어 버린 프레임
                    offset = (0, 0)
                    report["empty_frames"].append(f"{anim['name']}_{i:02d}")
            frames.append(place_on_canvas(snapped, spec, *offset))
            frame_reports.append({
                "index": i, "empty": False, "source_bbox": list(item["bbox"]),
                "bg_detected": list(item["bg"]) if item["bg"] else None,
                "isolated_removed": removed, "offset": list(offset),
            })
        groups_frames.append((anim, frames))
        report["animations"].append({"name": anim["name"], "kind": anim["kind"],
                                     "frames": frame_reports})

    # 4) 전 프레임 공유 팔레트 양자화 (디더링 끔)
    flat = [f for _, frames in groups_frames for f in frames]
    palette, palette_source = shared_palette(flat, spec)
    cache = {}
    groups_frames = [(anim, [apply_palette(f, palette, cache) for f in frames])
                     for anim, frames in groups_frames]
    report["palette_source"] = palette_source
    report["palette"] = ["#%02x%02x%02x" % c for c in palette]
    report["color_count"] = len({px[:3] for f in
                                  [fr for _, fs in groups_frames for fr in fs]
                                  for px in f.getdata() if px[3] >= 128})

    # 5) 출력 (실패한 프레임이 있어도 오버레이 리뷰는 남긴다)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(exist_ok=True)
    for anim, frames in groups_frames:
        for i, frame in enumerate(frames):
            frame.save(frames_dir / f"{anim['name']}_{i:02d}.png")
        if frames:
            save_gif(frames, anim, out_dir / f"{anim['name']}.gif")
    save_contact_sheet(groups_frames, spec, out_dir / "contact_sheet.png")
    save_contact_sheet(groups_frames, spec, out_dir / "overlay_review.png",
                       overlay=True)
    (out_dir / "postprocess_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="스프라이트 후처리: 배경 제거/분할/앵커 정렬/공유 팔레트 양자화")
    parser.add_argument("--spec", help="아트 규격 JSON (없으면 기본값 64x64)")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--sheet", help="스프라이트 시트 이미지 (행=애니메이션, 열=프레임)")
    src.add_argument("--frames", nargs="+", metavar="PNG",
                     help="프레임 PNG 목록 (규격 animations 순서대로 묶음)")
    src.add_argument("--frames-dir", help="프레임 PNG 디렉터리 (파일명 정렬 순)")
    parser.add_argument("--out", required=True, help="출력 디렉터리")
    parser.add_argument("--cols", type=int, help="시트 열 수 덮어쓰기")
    parser.add_argument("--rows", type=int, help="시트 행 수 덮어쓰기")
    parser.add_argument("--bg-mode", choices=["auto", "chromakey", "none"],
                        help="배경 제거 모드 덮어쓰기")
    parser.add_argument("--bg-color", help="크로마키 색상 '#rrggbb'")
    parser.add_argument("--bg-tolerance", type=int, help="배경색 허용 거리")
    parser.add_argument("--max-colors", type=int, help="최대 색 수 덮어쓰기")
    args = parser.parse_args(argv)

    try:
        spec = load_spec(args.spec)
        if args.bg_mode:
            spec["background"]["mode"] = args.bg_mode
        if args.bg_color:
            spec["background"]["color"] = parse_color(args.bg_color)
            if not args.bg_mode:
                spec["background"]["mode"] = "chromakey"
        if args.bg_tolerance is not None:
            spec["background"]["tolerance"] = args.bg_tolerance
        if args.max_colors:
            spec["max_colors"] = args.max_colors

        if args.sheet:
            if not Path(args.sheet).is_file():
                raise SpecError(f"시트 파일 없음: {args.sheet}")
            groups, grid_info = split_sheet(
                Image.open(args.sheet).convert("RGBA"), spec, args.cols, args.rows)
        else:
            if args.frames_dir:
                d = Path(args.frames_dir)
                if not d.is_dir():
                    raise SpecError(f"프레임 디렉터리 없음: {args.frames_dir}")
                paths = sorted(str(p) for p in d.glob("*.png"))
                if not paths:
                    raise SpecError(f"프레임 PNG가 없음: {args.frames_dir}")
            else:
                paths = args.frames
            groups = group_frame_files(paths, spec)
            grid_info = None

        report = run(groups, spec, Path(args.out))
        if grid_info:
            report["grid"] = grid_info
            (Path(args.out) / "postprocess_report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except SpecError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"BLOCKED: 입력 읽기 실패: {e}", file=sys.stderr)
        return 2

    total = sum(len(a["frames"]) for a in report["animations"])
    print(f"프레임 {total}장 -> {args.out}/frames, 색상 {report['color_count']}개 "
          f"(팔레트: {report['palette_source']}), 배율 {report['scale']:.3f}")
    print(f"컨택트시트/GIF/오버레이: {args.out}/contact_sheet.png, "
          f"{args.out}/overlay_review.png")
    if report["empty_frames"]:
        print(f"FAIL: 빈 프레임 {report['empty_frames']} — overlay_review.png 확인",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
