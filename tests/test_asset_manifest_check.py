"""asset_manifest_check 자체 테스트: 통과/STALE/TODO/미승인 릴리스."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "verify" / "asset_manifest_check.py"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(tmp: Path, bible_text="# 바이블\nversion: 1\n", asset_bible_hash=None,
          status="VERIFIED", in_build=False):
    (tmp / "spec").mkdir(parents=True, exist_ok=True)
    bible = tmp / "spec" / "style-bible.md"
    bible.write_text(bible_text, encoding="utf-8")
    spec = tmp / "spec" / "hero.json"
    spec.write_text("{}", encoding="utf-8")
    record = tmp / "hero.record.json"
    record.write_text("{}", encoding="utf-8")
    manifest = {
        "schema_version": 1, "project": "t",
        "style_bible": {"path": "spec/style-bible.md", "version": 1,
                        "sha256": sha(bible)},
        "assets": [{
            "asset_id": "hero", "version": 1, "status": status,
            "spec": {"path": "spec/hero.json", "sha256": sha(spec)},
            "style_bible_version": 1,
            "style_bible_sha256": asset_bible_hash or sha(bible),
            "generation_record": "hero.record.json",
            "files": [], "checks": {"path": None, "status": "pass"},
            "approval": {"status": "PENDING", "quote": None},
            "integrated": {"in_build": in_build, "build_id": None, "copies": []},
        }],
    }
    mp = tmp / "asset-manifest.json"
    mp.write_text(json.dumps(manifest), encoding="utf-8")
    return mp


def run(mp: Path, tmp: Path, *extra):
    r = subprocess.run([sys.executable, str(TOOL), "--manifest", str(mp),
                        "--root", str(tmp), *extra],
                       capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def test_pass():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        code, card = run(build(tmp), tmp)
        assert code == 0 and card["summary"]["fail"] == 0


def test_stale_old_bible():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        code, card = run(build(tmp, asset_bible_hash="0" * 64), tmp)
        assert code == 1
        assert any("STALE" in c["detail"] for c in card["checks"])


def test_todo_bible_blocked():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        code, _ = run(build(tmp, bible_text="# 바이블\nTODO 채우기\n"), tmp)
        assert code == 2


def test_unapproved_in_build_blocked():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        code, _ = run(build(tmp, status="GENERATED", in_build=True), tmp,
                      "--release")
        assert code == 2


if __name__ == "__main__":
    test_pass(); test_stale_old_bible(); test_todo_bible_blocked()
    test_unapproved_in_build_blocked()
    print("4 tests passed")
