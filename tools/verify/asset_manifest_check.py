#!/usr/bin/env python3
"""에셋 매니페스트 검사: 스타일 바이블 고정 입력과 STALE 판정.

docs/style-bible.md, docs/asset-tracking.md 규격 구현.
종료 코드: 0 통과 / 1 FAIL(STALE·해시 불일치) /
2 BLOCKED(매니페스트·바이블 없음, TODO 잔존, 미승인 에셋 릴리스 포함).
검사 못 한 항목은 not_run으로 분리한다. 통과로 섞지 않는다.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

APPROVED = {"VISUAL_APPROVED", "INTEGRATED"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--root", default=".", help="매니페스트 상대경로 기준 루트")
    ap.add_argument("--release", action="store_true",
                    help="릴리스 게이트: 빌드 포함 에셋은 승인 상태여야 함")
    ap.add_argument("--out", help="checks 카드 JSON 출력 경로 (기본 stdout)")
    args = ap.parse_args()

    root = Path(args.root)
    manifest_path = Path(args.manifest)
    checks, not_run = [], []

    def add(name, status, detail=""):
        checks.append({"name": name, "status": status, "detail": detail})

    def finish(code):
        summary = {s: sum(1 for c in checks if c["status"] == s)
                   for s in ("pass", "fail", "blocked")}
        card = {"tool": "asset_manifest_check", "manifest": str(manifest_path),
                "release": args.release, "checks": checks,
                "summary": {**summary, "not_run": not_run}}
        text = json.dumps(card, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return code

    if not manifest_path.is_file():
        add("manifest_exists", "blocked", f"없음: {manifest_path}")
        return finish(2)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        add("manifest_parse", "blocked", str(e))
        return finish(2)

    # 스타일 바이블: 존재, TODO 잔존, 해시 일치
    bible = manifest.get("style_bible") or {}
    bible_path = root / bible.get("path", "")
    bible_hash = None
    if not bible.get("path") or not bible_path.is_file():
        add("style_bible_exists", "blocked", f"없음: {bible.get('path')}")
        return finish(2)
    bible_text = bible_path.read_text(encoding="utf-8", errors="replace")
    if "TODO" in bible_text:
        add("style_bible_complete", "blocked", "TODO 잔존 — 생성 금지")
        return finish(2)
    add("style_bible_complete", "pass", f"version {bible.get('version')}")
    bible_hash = sha256(bible_path)
    if bible.get("sha256") in (None, "TODO"):
        not_run.append("style_bible_hash_recorded")
    elif bible["sha256"] != bible_hash:
        add("style_bible_hash", "fail",
            "매니페스트 기록 해시와 현재 바이블 불일치 — 바이블 변경 후 매니페스트 미갱신")
    else:
        add("style_bible_hash", "pass")

    def check_file(asset_id, label, entry):
        """{path, sha256} 항목 검사. 반환: stale 여부."""
        if not entry or not entry.get("path"):
            not_run.append(f"{asset_id}:{label}")
            return False
        p = root / entry["path"]
        if not p.is_file():
            add(f"{asset_id}:{label}_exists", "fail", f"없음: {entry['path']}")
            return True
        recorded = entry.get("sha256")
        if recorded in (None, "TODO"):
            not_run.append(f"{asset_id}:{label}_hash")
            return False
        if recorded != sha256(p):
            add(f"{asset_id}:{label}_hash", "fail",
                f"해시 불일치: {entry['path']}")
            return True
        add(f"{asset_id}:{label}_hash", "pass")
        return False

    blocked = False
    for asset in manifest.get("assets", []):
        aid = asset.get("asset_id", "?")
        status = asset.get("status", "?")
        stale = False

        # 1. 옛 바이블로 만들어진 에셋
        recorded_bible = asset.get("style_bible_sha256")
        if recorded_bible in (None, "TODO"):
            not_run.append(f"{aid}:style_bible_hash")
        elif recorded_bible != bible_hash:
            add(f"{aid}:style_bible_current", "fail",
                "STALE: 옛 스타일 바이블로 생성됨")
            stale = True
        else:
            add(f"{aid}:style_bible_current", "pass")

        # 2~3. 스펙/승인본 해시
        stale |= check_file(aid, "spec", asset.get("spec"))
        for f in asset.get("files", []):
            stale |= check_file(aid, f"file:{f.get('role', f.get('path'))}", f)

        # 5. 생성 기록 존재 (PLANNED 제외)
        record = asset.get("generation_record")
        if status != "PLANNED":
            if not record or not (root / record).is_file():
                add(f"{aid}:generation_record", "fail",
                    "STALE: 생성 기록 없음 — 출처 추적 불가")
                stale = True
            else:
                add(f"{aid}:generation_record", "pass")

        # 4. 빌드 복사본 해시 + 승인 게이트
        integrated = asset.get("integrated") or {}
        if integrated.get("in_build"):
            for copy in integrated.get("copies", []):
                stale |= check_file(aid, "build_copy", copy)
            if status not in APPROVED:
                add(f"{aid}:release_approval", "blocked",
                    f"미승인 상태({status})로 빌드에 포함됨")
                blocked = True
            if stale and status == "INTEGRATED":
                add(f"{aid}:integrated_stale", "fail",
                    "INTEGRATED인데 STALE 사유 있음 — 재검증 또는 교체 필요")

    if blocked:
        return finish(2)
    if any(c["status"] == "fail" for c in checks):
        return finish(1)
    return finish(0)


if __name__ == "__main__":
    sys.exit(main())
