#!/usr/bin/env python3
"""sprite-forge 자체 테스트: 한 프레임 변환의 기본 계약을 확인한다."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "sprite-forge"))
sys.path.insert(0, str(ROOT / "tools" / "rig"))
sys.path.insert(0, str(ROOT / "tools" / "lib"))

import forge  # noqa: E402
import rig3d  # noqa: E402
from sprite_common import frame_metrics  # noqa: E402


class TestSpriteForge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads(
            (ROOT / "tools/sprite-forge/characters/student.json")
            .read_text(encoding="utf-8"))

    def test_frame_contract(self):
        frame = forge.forge_frame(rig3d.poses3d("walk", 30)[7], self.cfg)
        self.assertEqual(frame.size, rig3d.CANVAS)
        m = frame_metrics(frame)
        self.assertGreater(m["opaque_px"], 1000)
        self.assertEqual(m["interior_semi_px"], 0)
        # 테두리 잘림 없음
        self.assertGreater(m["bbox"][0], 0)
        self.assertLess(m["bbox"][2], rig3d.CANVAS[0] - 1)

    def test_deterministic(self):
        pose = rig3d.poses3d("attack", 18)[9]
        a = forge.forge_frame(pose, self.cfg)
        b = forge.forge_frame(pose, self.cfg)
        self.assertEqual(a.tobytes(), b.tobytes())


if __name__ == "__main__":
    unittest.main()
