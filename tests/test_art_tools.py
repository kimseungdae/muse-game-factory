#!/usr/bin/env python3
"""postprocess / art_check 자체 테스트 (합성 스프라이트 가짜 주입).

실행: python3 -m unittest discover -s tests -v
도형으로 그린 가짜 학생 스프라이트(걷기 4 + 공격 4, 크로마키 배경,
그라데이션으로 색 수 초과, 고립 픽셀, 반투명 픽셀 포함)를 만들어
후처리 -> 수치검증이 통과하는지, 오염시킨 프레임은 FAIL(1),
입력 없으면 BLOCKED(2)인지 확인한다.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
POSTPROCESS = ROOT / "tools" / "postprocess" / "postprocess.py"
ART_CHECK = ROOT / "tools" / "verify" / "art_check.py"

SPEC = {
    "name": "synthetic-student",
    "frame": {"width": 64, "height": 64},
    "anchor": {"x": 32, "y": 62},
    "max_colors": 24,
    "palette": None,
    "background": {"mode": "auto", "color": None, "tolerance": 40},
    "animations": [
        {"name": "walk", "kind": "walk", "row": 0, "frames": 4, "fps": 8},
        {"name": "attack", "kind": "attack", "row": 1, "frames": 4, "fps": 10},
    ],
    "thresholds": {
        "max_colors": 24,
        "semi_transparent_ratio_max": 0.0,
        "anchor_error_px_max": 1,
        "walk_iou": [0.75, 0.95],
        "attack_iou": [0.55, 0.90],
        "isolated_components_max": 0,
    },
}

CELL = 128
CHROMA = (0, 200, 0, 255)


def draw_student(draw, ox, oy, leg_swing=0, weapon_len=0, lean=0):
    """셀 원점 (ox, oy) 기준 가짜 학생. 발바닥 y = oy+116 고정."""
    cx = ox + 64
    # 다리 (교대 스윙) + 신발
    for leg_x, swing in ((cx - 14, leg_swing), (cx + 4, -leg_swing)):
        draw.rectangle([leg_x + swing, oy + 84, leg_x + swing + 9, oy + 112],
                       fill=(60, 60, 90, 255))
        draw.rectangle([leg_x + swing - 2, oy + 112, leg_x + swing + 12, oy + 116],
                       fill=(30, 30, 30, 255))
    # 몸통: 행마다 색이 달라져 전체 색 수가 24를 넘는다 (양자화 시험)
    for i, y in enumerate(range(oy + 42, oy + 85)):
        draw.line([cx - 16 + lean, y, cx + 16 + lean, y],
                  fill=(30 + i, 40 + i // 2, 120 + i, 255))
    # 팔 + 무기(연필)
    draw.rectangle([cx - 22 + lean, oy + 46, cx - 16 + lean, oy + 72], fill=(240, 200, 160, 255))
    if weapon_len:
        draw.rectangle([cx + 16 + lean, oy + 46, cx + 16 + lean + weapon_len, oy + 59],
                       fill=(250, 200, 40, 255))
        draw.polygon([(cx + 16 + lean + weapon_len, oy + 46),
                      (cx + 26 + lean + weapon_len, oy + 52),
                      (cx + 16 + lean + weapon_len, oy + 59)], fill=(240, 220, 180, 255))
    else:
        draw.rectangle([cx + 16 + lean, oy + 46, cx + 22 + lean, oy + 72],
                       fill=(240, 200, 160, 255))
    # 머리 + 머리카락
    draw.ellipse([cx - 14 + lean, oy + 14, cx + 14 + lean, oy + 42], fill=(245, 205, 170, 255))
    draw.pieslice([cx - 15 + lean, oy + 12, cx + 15 + lean, oy + 40], 180, 360,
                  fill=(40, 30, 25, 255))
    # 고립 픽셀 덩어리(다리 사이)와 반투명 픽셀 — 후처리가 지워야 한다
    draw.rectangle([cx - 1, oy + 100, cx, oy + 101], fill=(255, 0, 255, 255))
    draw.rectangle([cx - 20, oy + 60, cx - 18, oy + 66], fill=(255, 255, 255, 100))


def make_sheet(path):
    sheet = Image.new("RGBA", (CELL * 4, CELL * 2), CHROMA)
    draw = ImageDraw.Draw(sheet)
    for i, swing in enumerate((-7, 0, 7, 0)):
        draw_student(draw, i * CELL, 0, leg_swing=swing)
    for i, (length, lean) in enumerate(((2, 0), (18, 4), (30, 8), (8, 2))):
        draw_student(draw, i * CELL, CELL, weapon_len=length, lean=lean)
    sheet.save(path)


def run_tool(script, *args):
    return subprocess.run([sys.executable, str(script), *args],
                          capture_output=True, text=True)


class ArtToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.spec_path = self.dir / "spec.json"
        self.spec_path.write_text(json.dumps(SPEC), encoding="utf-8")
        self.sheet_path = self.dir / "sheet.png"
        make_sheet(self.sheet_path)
        self.out = self.dir / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def postprocess(self):
        result = run_tool(POSTPROCESS, "--spec", str(self.spec_path),
                          "--sheet", str(self.sheet_path),
                          "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_postprocess_outputs(self):
        self.postprocess()
        frames = sorted((self.out / "frames").glob("*.png"))
        self.assertEqual([f.name for f in frames],
                         [f"attack_{i:02d}.png" for i in range(4)]
                         + [f"walk_{i:02d}.png" for i in range(4)])
        colors = set()
        for f in frames:
            img = Image.open(f).convert("RGBA")
            self.assertEqual(img.size, (64, 64))
            alphas = {px[3] for px in img.getdata()}
            self.assertLessEqual(alphas, {0, 255}, "알파는 0/255만")
            bottom = max(y for y in range(64) for x in range(64)
                         if img.getpixel((x, y))[3] == 255)
            self.assertEqual(bottom, SPEC["anchor"]["y"], "발이 앵커에 정렬")
            colors |= {px[:3] for px in img.getdata() if px[3] == 255}
        self.assertLessEqual(len(colors), 24, "공유 팔레트 양자화")
        for name in ("contact_sheet.png", "overlay_review.png",
                     "walk.gif", "attack.gif", "postprocess_report.json"):
            self.assertTrue((self.out / name).is_file(), name)
        with Image.open(self.out / "walk.gif") as gif:
            self.assertEqual(gif.n_frames, 4)

    def test_art_check_passes(self):
        self.postprocess()
        card_path = self.dir / "checks.json"
        result = run_tool(ART_CHECK, "--spec", str(self.spec_path),
                          "--frames-dir", str(self.out / "frames"),
                          "--out", str(card_path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        card = json.loads(card_path.read_text(encoding="utf-8"))
        self.assertEqual(card["summary"]["fail"], 0)
        names = {c["name"]: c for c in card["checks"]}
        for expected in ("frame_count", "frame_dimensions", "color_count",
                         "semi_transparent_ratio", "anchor_bottom_error_px",
                         "centroid_x_stddev_walk", "silhouette_iou_walk",
                         "silhouette_iou_attack", "isolated_components",
                         "silhouette_height_deviation_px", "edge_clipping_px"):
            self.assertIn(expected, names)
            self.assertIn(names[expected]["status"], ("pass", "warn"))
        self.assertGreaterEqual(names["silhouette_iou_walk"]["value"]["min"], 0.75)
        self.assertLessEqual(names["silhouette_iou_walk"]["value"]["max"], 0.95)
        self.assertGreaterEqual(names["silhouette_iou_attack"]["value"]["min"], 0.55)
        self.assertLessEqual(names["silhouette_iou_attack"]["value"]["max"], 0.90)

    def test_art_check_fails_on_corrupted_frame(self):
        self.postprocess()
        target = self.out / "frames" / "walk_01.png"
        img = Image.open(target).convert("RGBA")
        draw = ImageDraw.Draw(img)
        draw.rectangle([2, 2, 3, 2], fill=(255, 0, 255, 255))   # 고립 덩어리(2px)
        # 내부 반투명: 불투명 영역 한가운데를 반투명으로 오염 (경계 반투명은 허용)
        px = img.load()
        cx, cy = next((x, y) for y in range(8, 56) for x in range(8, 56)
                      if all(px[x + dx, y + dy][3] == 255
                             for dx in (-2, 0, 2) for dy in (-2, 0, 2)))
        draw.rectangle([cx - 1, cy - 1, cx + 1, cy + 1], fill=(10, 20, 30, 128))
        img.save(target)
        result = run_tool(ART_CHECK, "--spec", str(self.spec_path),
                          "--frames-dir", str(self.out / "frames"))
        self.assertEqual(result.returncode, 1, result.stdout)
        card = json.loads(result.stdout)
        status = {c["name"]: c["status"] for c in card["checks"]}
        self.assertEqual(status["isolated_components"], "fail")
        self.assertEqual(status["semi_transparent_ratio"], "fail")

    def test_blocked_on_missing_input(self):
        result = run_tool(ART_CHECK, "--spec", str(self.spec_path),
                          "--frames-dir", str(self.dir / "nope"))
        self.assertEqual(result.returncode, 2)
        result = run_tool(POSTPROCESS, "--spec", str(self.spec_path),
                          "--sheet", str(self.dir / "nope.png"),
                          "--out", str(self.out))
        self.assertEqual(result.returncode, 2)

    def test_frame_list_input_native_size(self):
        # 64x64 원본 프레임 목록: 축소 없이 고립 픽셀만 제거되는지
        paths = []
        for i in range(8):
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rectangle([24, 10, 40, 62], fill=(80, 90, 160, 255))
            draw.rectangle([4, 4, 5, 4], fill=(255, 0, 255, 255))  # 고립 덩어리(2px)
            p = self.dir / f"src_{i}.png"
            img.save(p)
            paths.append(str(p))
        result = run_tool(POSTPROCESS, "--spec", str(self.spec_path),
                          "--frames", *paths, "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        frame = Image.open(self.out / "frames" / "walk_00.png").convert("RGBA")
        self.assertEqual(frame.getpixel((4, 4))[3], 0, "고립 픽셀 제거")
        report = json.loads((self.out / "postprocess_report.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(report["scale"], 1.0)


if __name__ == "__main__":
    unittest.main()
