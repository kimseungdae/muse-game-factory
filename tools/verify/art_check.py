#!/usr/bin/env python3
"""art-check: 후처리 프레임을 수치 측정해 checks 카드를 낸다.

측정: 프레임 수/치수, 전체 색상 수, 팔레트 이탈, 반투명 비율, 앵커
(발 최하단 y) 오차, 무게중심 x 흔들림, 인접 프레임 실루엣 IoU(걷기/공격
구분), 고립 픽셀 덩어리 수, 실루엣 높이 편차, 빈 프레임, 가장자리 잘림
(프레임 테두리 불투명 픽셀).
임계값은 규격 JSON의 thresholds에서 읽는다(기본값은 sprite_common 참조).

종료 코드: 0 통과(warn 포함) / 1 FAIL(미달 항목 있음) /
2 BLOCKED(입력·규격 문제로 검사 불가).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from PIL import Image, ImageDraw  # noqa: E402

from sprite_common import (SpecError, components, frame_metrics, load_spec,  # noqa: E402
                           silhouette_iou)


def load_frames(args, spec):
    """프레임 파일을 애니메이션별로 묶는다.

    파일명이 '<애니메이션>_<번호>.png'이면 이름으로, 아니면 규격 순서대로
    앞에서부터 나눈다. 규격에 animations가 없으면 전체를 한 그룹으로 본다.
    반환: [(anim, [(파일명, Image), ...]), ...]
    """
    if args.frames_dir:
        d = Path(args.frames_dir)
        if not d.is_dir():
            raise SpecError(f"프레임 디렉터리 없음: {args.frames_dir}")
        paths = sorted(d.glob("*.png"))
        if not paths:
            raise SpecError(f"프레임 PNG가 없음: {args.frames_dir} "
                            "(postprocess를 먼저 실행했는지 확인)")
    else:
        paths = [Path(p) for p in args.frames]
        missing = [str(p) for p in paths if not p.is_file()]
        if missing:
            raise SpecError(f"프레임 파일 없음: {missing}")

    loaded = []
    for p in paths:
        try:
            loaded.append((p.name, Image.open(p).convert("RGBA")))
        except OSError as e:
            raise SpecError(f"프레임 읽기 실패: {p}: {e}") from e

    anims = spec["animations"]
    if not anims:
        anim = {"name": "frames", "kind": "generic", "frames": len(loaded)}
        return [(anim, loaded)]

    by_name = {a["name"]: [] for a in anims}
    unmatched = []
    for name, img in loaded:
        m = re.match(r"^(.+?)_\d+\.png$", name)
        if m and m.group(1) in by_name:
            by_name[m.group(1)].append((name, img))
        else:
            unmatched.append((name, img))
    if unmatched and any(by_name.values()):
        raise SpecError(f"애니메이션 이름을 알 수 없는 프레임: "
                        f"{[n for n, _ in unmatched]} "
                        f"(파일명을 '<애니메이션>_<번호>.png'로 맞추거나 전부 순서대로 줄 것)")
    if unmatched:  # 이름 매칭이 전혀 안 되면 규격 순서대로 나눈다
        pos = 0
        for a in anims:
            by_name[a["name"]] = unmatched[pos:pos + a["frames"]]
            pos += a["frames"]
        if pos < len(unmatched):
            by_name[anims[-1]["name"]] += unmatched[pos:]
    return [(a, by_name[a["name"]]) for a in anims]


def _status_upper(value, limit, warn_limit=None):
    """상한 검사. 규격에 warn 한계가 있으면 그 안쪽은 warn, 없으면
    한계의 90%를 넘을 때 warn(통과지만 주의)."""
    if value > limit:
        if warn_limit is not None and value <= warn_limit:
            return "warn"
        return "fail"
    if warn_limit is None and limit > 0 and value > limit * 0.9:
        return "warn"
    return "pass"


def _status_range(lo_val, hi_val, lo, hi, warn_range=None):
    if lo_val < lo or hi_val > hi:
        if warn_range and warn_range[0] <= lo_val and hi_val <= warn_range[1]:
            return "warn"
        return "fail"
    if warn_range is None and (lo_val < lo + 0.03 or hi_val > hi - 0.03):
        return "warn"
    return "pass"


def check(groups, spec):
    thr = spec["thresholds"]
    warn_thr = spec.get("warn_thresholds") or {}
    W, H = spec["frame"]["width"], spec["frame"]["height"]
    anchor = spec["anchor"]
    checks = []
    not_run = []
    per_animation = {}

    all_metrics = []          # (anim_name, filename, metrics)
    for anim, frames in groups:
        ms = [(name, frame_metrics(img)) for name, img in frames]
        per_animation[anim["name"]] = [
            {"file": name, "bbox": m["bbox"], "bottom_y": m["bottom_y"],
             "centroid_x": None if m["centroid_x"] is None else round(m["centroid_x"], 2),
             "silhouette_height": m["silhouette_height"],
             "opaque_px": m["opaque_px"]}
            for name, m in ms]
        all_metrics += [(anim["name"], name, m) for name, m in ms]

    def add(name, value, threshold, status, detail=None):
        entry = {"name": name, "value": value, "threshold": threshold,
                 "status": status}
        if detail is not None:
            entry["detail"] = detail
        checks.append(entry)

    # 프레임 수
    expected = sum(a["frames"] for a in spec["animations"]) or None
    total = len(all_metrics)
    if expected is None:
        not_run.append("frame_count (규격에 animations 없음)")
    else:
        add("frame_count", total, {"equals": expected},
            "pass" if total == expected else "fail",
            {a["name"]: len(f) for a, f in groups})

    # 치수
    wrong = [name for _, name, m in all_metrics
             if (m["width"], m["height"]) != (W, H)]
    add("frame_dimensions", len(wrong), {"max": 0, "size": [W, H]},
        "pass" if not wrong else "fail", wrong or None)

    # 빈 프레임
    empty = [name for _, name, m in all_metrics if m["opaque_px"] == 0]
    add("empty_frames", len(empty), {"max": 0},
        "pass" if not empty else "fail", empty or None)

    # 색상 수 / 팔레트 이탈
    all_colors = set()
    for _, _, m in all_metrics:
        all_colors |= m["colors"]
    add("color_count", len(all_colors), {"max": thr["max_colors"]},
        _status_upper(len(all_colors), thr["max_colors"], warn_thr.get("max_colors")))
    if spec["palette"]:
        outside = all_colors - set(spec["palette"])
        add("palette_deviation", len(outside), {"max": 0},
            "pass" if not outside else "fail",
            ["#%02x%02x%02x" % c for c in sorted(outside)][:20] or None)
    else:
        not_run.append("palette_deviation (고정 palette 없음"
                       + (", palette.guide는 생성 가이드로만 취급)"
                          if spec.get("palette_guide") else ")"))

    # 반투명: 경계 소수 커버리지 픽셀은 허용, 내부 반투명만 금지
    # (규격 개정 4라운드: 소수 픽셀은 반투명으로 처리한다)
    total_px = sum(m["width"] * m["height"] for _, _, m in all_metrics)
    semi_px = sum(m["semi_transparent_px"] for _, _, m in all_metrics)
    boundary_px = sum(m.get("boundary_semi_px", 0) for _, _, m in all_metrics)
    interior_px = sum(m.get("interior_semi_px", 0) for _, _, m in all_metrics)
    add("semi_transparent_ratio", round(semi_px / total_px, 6) if total_px else 0.0,
        {"boundary_allowed": True,
         "interior_max": thr.get("interior_semi_transparent_px_max", 0)},
        _status_upper(interior_px,
                      thr.get("interior_semi_transparent_px_max", 0), None),
        {"semi_transparent_px": semi_px, "boundary_semi_px": boundary_px,
         "interior_semi_px": interior_px, "total_px": total_px})

    nonempty = [(a, n, m) for a, n, m in all_metrics if m["opaque_px"] > 0]

    # 앵커 오차: 발 최하단 y와 anchor.y의 차이
    if nonempty:
        errors = {n: abs(m["bottom_y"] - anchor["y"]) for _, n, m in nonempty}
        worst = max(errors.values())
        add("anchor_bottom_error_px", worst,
            {"max": thr["anchor_error_px_max"]},
            _status_upper(worst, thr["anchor_error_px_max"],
                          warn_thr.get("anchor_error_px_max")), errors)
    else:
        not_run.append("anchor_bottom_error_px (불투명 프레임 없음)")

    # 무게중심 x 흔들림: 애니메이션 내 표준편차(+최대 이탈을 detail로).
    # 공격 전용 임계값이 규격에 없고 공통값만 있으면 공통값을 쓴다.
    explicit = set(spec.get("_explicit_thresholds") or [])
    for anim, _ in groups:
        xs = [m["centroid_x"] for a, _, m in nonempty if a == anim["name"]]
        if len(xs) < 2:
            not_run.append(f"centroid_x_stddev_{anim['name']} (프레임 2장 미만)")
            continue
        stddev = round(statistics.pstdev(xs), 3)
        med = statistics.median(xs)
        if anim["kind"] == "attack" and (
                "attack_centroid_x_stddev_px_max" in explicit
                or "centroid_x_stddev_px_max" not in explicit):
            limit = thr["attack_centroid_x_stddev_px_max"]
        else:
            limit = thr["centroid_x_stddev_px_max"]
        add(f"centroid_x_stddev_{anim['name']}", stddev, {"max": limit},
            _status_upper(stddev, limit,
                          warn_thr.get("centroid_x_stddev_px_max")),
            {"kind": anim["kind"],
             "max_deviation_from_median": round(max(abs(x - med) for x in xs), 2)})

    # 인접 프레임 실루엣 IoU (애니메이션 종류별 임계값)
    for anim, _ in groups:
        ms = [m for a, _, m in all_metrics if a == anim["name"]]
        if len(ms) < 2:
            not_run.append(f"silhouette_iou_{anim['name']} (프레임 2장 미만)")
            continue
        ious = [round(silhouette_iou(ms[i]["mask"], ms[i + 1]["mask"]), 4)
                for i in range(len(ms) - 1)]
        key = {"walk": "walk_iou", "attack": "attack_iou"}.get(
            anim["kind"], "generic_iou")
        lo, hi = thr[key]
        add(f"silhouette_iou_{anim['name']}",
            {"min": min(ious), "max": max(ious), "pairs": ious},
            {"min": lo, "max": hi},
            _status_range(min(ious), max(ious), lo, hi, warn_thr.get(key)),
            {"kind": anim["kind"]})

    # 고립 픽셀 덩어리
    iso_detail, iso_total = {}, 0
    for _, name, m in all_metrics:
        n = sum(1 for c in components(m["mask"])
                if len(c) <= thr["isolated_max_px"])
        if n:
            iso_detail[name] = n
        iso_total += n
    add("isolated_components", iso_total,
        {"max": thr["isolated_components_max"],
         "component_max_px": thr["isolated_max_px"]},
        _status_upper(iso_total, thr["isolated_components_max"],
                          warn_thr.get("isolated_components_max")),
        iso_detail or None)

    # 실루엣 높이 편차
    height_detail, height_worst = {}, 0
    for anim, _ in groups:
        hs = [m["silhouette_height"] for a, _, m in nonempty
              if a == anim["name"]]
        if len(hs) >= 2:
            height_detail[anim["name"]] = max(hs) - min(hs)
            height_worst = max(height_worst, height_detail[anim["name"]])
    if height_detail:
        add("silhouette_height_deviation_px", height_worst,
            {"max": thr["height_deviation_px_max"]},
            _status_upper(height_worst, thr["height_deviation_px_max"],
                          warn_thr.get("height_deviation_px_max")),
            height_detail)
    else:
        not_run.append("silhouette_height_deviation_px (프레임 2장 미만)")

    # 가장자리 잘림: 프레임 테두리에 닿은 불투명 픽셀 = 잘림 의심.
    # 캐릭터/검/가방이 프레임 경계에서 잘리면 테두리에 픽셀이 남는다.
    edge_detail, edge_total, min_margin = {}, 0, None
    for _, name, m in all_metrics:
        if not m["mask"]:
            continue
        xs = [x for x, _ in m["mask"]]
        ys = [y for _, y in m["mask"]]
        margin = min(min(xs), min(ys), W - 1 - max(xs), H - 1 - max(ys))
        min_margin = margin if min_margin is None else min(min_margin, margin)
        n = sum(1 for x, y in m["mask"]
                if x == 0 or y == 0 or x == W - 1 or y == H - 1)
        if n:
            edge_detail[name] = {"edge_px": n, "margin_px": margin}
            edge_total += n
    add("edge_clipping_px", edge_total, {"max": 0},
        "pass" if edge_total == 0 else "fail",
        {"min_margin_px": min_margin, "frames": edge_detail or None})

    summary = {
        "pass": sum(1 for c in checks if c["status"] == "pass"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
        "not_run": not_run,
        "frames": total,
        "animations": per_animation,
    }
    return {"name": spec["name"], "frame": spec["frame"], "anchor": anchor,
            "checks": checks, "summary": summary}


def save_contact_sheet(groups, spec, path):
    W, H = spec["frame"]["width"], spec["frame"]["height"]
    gap, label_h = 4, 14
    cols = max((len(f) for _, f in groups), default=1)
    sheet = Image.new("RGB", (cols * (W + gap) + gap,
                              len(groups) * (H + label_h + gap) + gap),
                      (200, 200, 200))
    d = ImageDraw.Draw(sheet)
    for r, (anim, frames) in enumerate(groups):
        y0 = gap + r * (H + label_h + gap)
        d.text((gap, y0), f"{anim['name']} ({anim['kind']})", fill=(20, 20, 20))
        for c, (_, img) in enumerate(frames):
            x0, fy = gap + c * (W + gap), y0 + label_h
            sheet.paste(img, (x0, fy), img)
            ax, ay = x0 + spec["anchor"]["x"], fy + spec["anchor"]["y"]
            d.line([ax, fy, ax, fy + H - 1], fill=(255, 0, 0))
            d.line([x0, ay, x0 + W - 1, ay], fill=(255, 0, 0))
    sheet.save(path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="art-check: 프레임 수치검증 checks 카드 생성")
    parser.add_argument("--spec", help="아트 규격 JSON (없으면 기본값)")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--frames-dir", help="후처리 프레임 디렉터리")
    src.add_argument("--frames", nargs="+", metavar="PNG", help="프레임 PNG 목록")
    parser.add_argument("--out", help="checks 카드 JSON 저장 경로 (없으면 stdout)")
    parser.add_argument("--contact-sheet", help="앵커 오버레이 컨택트시트 저장 경로")
    parser.add_argument("--format", choices=["json", "text"], default="json",
                        help="stdout 출력 형식 (기본 json)")
    args = parser.parse_args(argv)

    try:
        spec = load_spec(args.spec)
        groups = load_frames(args, spec)
        if sum(len(f) for _, f in groups) == 0:
            raise SpecError("검사할 프레임이 없음")
        card = check(groups, spec)
        if args.contact_sheet:
            save_contact_sheet(groups, spec, args.contact_sheet)
    except SpecError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"BLOCKED: 입력 읽기 실패: {e}", file=sys.stderr)
        return 2

    if args.out:
        Path(args.out).write_text(json.dumps(card, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    if args.format == "text" or args.out:
        for c in card["checks"]:
            print(f"[{c['status'].upper():4}] {c['name']}: {c['value']} "
                  f"(threshold {c['threshold']})")
        for n in card["summary"]["not_run"]:
            print(f"[NOT_RUN] {n}")
        s = card["summary"]
        print(f"요약: pass {s['pass']} / warn {s['warn']} / fail {s['fail']} "
              f"/ not_run {len(s['not_run'])} (프레임 {s['frames']}장)")
    else:
        print(json.dumps(card, ensure_ascii=False, indent=2))
    return 1 if card["summary"]["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
