# verify — 수치검증

art-check로 측정하고 checks 카드를 냅니다. (ui-check는 미구현)
asset_manifest_check.py는 스타일 바이블 고정 입력과 에셋
매니페스트 STALE(옛 바이블/해시 불일치/낡은 복사본/생성 기록 없음)을
검사합니다. 검증 수준: 실제 실행 확인 (자체 테스트
`tests/test_asset_manifest_check.py`, 학생 스프라이트 예시 매니페스트).

```bash
python3 tools/verify/asset_manifest_check.py \
  --manifest assets/asset-manifest.json --root . [--release]
```
검증 수준: 실제 실행 확인 (합성 스프라이트 자체 테스트, `tests/test_art_tools.py`)

## 사용법

```bash
python3 tools/verify/art_check.py \
  --spec examples/student-sprite/spec.json \
  --frames-dir out/frames --out out/checks.json
# --frames a.png b.png ... 도 가능. --format text, --contact-sheet 경로 지원
```

프레임 파일명이 `<애니메이션>_<NN>.png`이면 이름으로 묶고, 아니면
규격 `animations` 순서대로 나눕니다.

## 측정 항목 (checks 카드)

각 항목 `{name, value, threshold, status: pass|warn|fail, detail?}`:

| 항목 | 측정 | 기본 임계값 |
|---|---|---|
| `frame_count` | 프레임 수 = 규격 합계 | equals |
| `frame_dimensions` | 규격과 다른 크기 프레임 수 | 0 |
| `empty_frames` | 불투명 픽셀 없는 프레임 수 | 0 |
| `color_count` | 전 프레임 불투명 색상 수 | ≤ 24 |
| `palette_deviation` | 고정 팔레트 밖 색상 수 (팔레트 없으면 NOT_RUN) | 0 |
| `semi_transparent_ratio` | 0<α<255 픽셀 비율 | ≤ 0.0 |
| `anchor_bottom_error_px` | 발 최하단 y와 `anchor.y` 차이 최대 | ≤ 1 |
| `centroid_x_stddev_<anim>` | 무게중심 x 표준편차 (공격은 별도 한계) | ≤ 1.5 / 공격 3.0 |
| `silhouette_iou_<anim>` | 인접 프레임 실루엣 IoU min/max/pairs | 걷기 0.75~0.95, 공격 0.55~0.90 |
| `isolated_components` | `isolated_max_px`(기본 2) 이하 덩어리 수 | 0 |
| `silhouette_height_deviation_px` | 애니메이션 내 실루엣 높이 max-min | ≤ 6 |

카드에는 `summary {pass, warn, fail, not_run[], frames, animations{프레임별 측정}}`가
함께 들어갑니다. 안 한 검사는 `not_run`에 분리 기재합니다.

## 임계값

규격 JSON `thresholds`에서 읽습니다. 기본값은 `tools/lib/sprite_common.py`의
`DEFAULT_THRESHOLDS`. 별칭 이름 허용: `anchor_error_px`,
`max_semi_transparent_ratio`, `centroid_x_stddev_px`, `height_deviation_px`,
`isolated_blobs_per_frame`(프레임당 → 전체로 보수적 해석).
`warn_*` 임계값(예: `warn_colors`, `warn_walk_iou`)이 있으면 통과 한계와
경고 한계 사이를 `warn`으로 판정하고, 없으면 한계 90% 초과/범위 가장자리
0.03 이내를 `warn`으로 봅니다. `warn`은 종료 코드를 바꾸지 않습니다.

종료 코드: `0` 통과(warn 포함) / `1` FAIL(미달 항목 있음) /
`2` BLOCKED(입력·규격 문제로 검사 불가, 사유를 stderr에 안내).
