# postprocess — 후처리

결정적 도구만 사용합니다. 모델 개입 금지.
검증 수준: 실제 실행 확인 (합성 스프라이트 자체 테스트, `tests/test_art_tools.py`)

## 사용법

```bash
# 스프라이트 시트 (행=애니메이션, 열=프레임)
python3 tools/postprocess/postprocess.py \
  --spec examples/student-sprite/spec.json \
  --sheet candidates/sheet.png --out out/

# 프레임 PNG 목록 / 디렉터리 (규격 animations 순서대로 묶음)
python3 tools/postprocess/postprocess.py --spec spec.json \
  --frames-dir raw_frames/ --out out/
```

옵션: `--cols/--rows` 격자 덮어쓰기, `--bg-mode auto|chromakey|none`,
`--bg-color '#00ff00'`, `--bg-tolerance N`, `--max-colors N`. `--help` 참조.

## 처리 순서

1. 배경 제거: 테두리에서 flood fill로 배경색과 이어진 영역만 투명화
   (내부에 갇힌 같은 색은 보존). `auto`는 네 모서리 다수 색을 배경으로
   추정하고 이미 투명하면 건너뜀. `chromakey`는 규격/옵션 색 사용.
2. 프레임 분할: 규격 `animations`(행/프레임 수) 또는 `grid`로 격자 분할.
3. 격자 스냅: 셀 전체를 공통 격자로 셀 다수결 축소(불투명 과반 셀만
   남음). 트림 후 축소하면 프레임마다 격자 위상이 어긋나므로 셀 단위 유지.
   배율은 전 프레임 공통, 확대는 하지 않음.
4. 알파 이진화(0/255), 고립 픽셀 제거(`isolated_max_px` 이하 덩어리).
5. 고정 캔버스 앵커 정렬: 발 최하단 = `anchor.y`, 발 영역(하단 15%)
   무게중심 x = `anchor.x`. bbox 중심 정렬은 무기 같은 돌출 요소가
   몸통을 밀어내므로 쓰지 않음. 배율은 앵커 정렬 시 어느 프레임도
   캔버스를 넘지 않게 계산. `postprocess.align: "cell"`이면 셀 상대
   위치(바운스/런지)를 보존하는 공통 오프셋 정렬.
6. 전 프레임 공유 팔레트 양자화(디더링 끔): 규격 `palette`가 있으면
   최근접 색으로, 없으면 불투명 픽셀만 모아 median-cut으로
   `max_colors` 이하로 줄임.

## 출력 (`--out` 디렉터리)

- `frames/<애니메이션>_<NN>.png` — 고정 캔버스 프레임
- `contact_sheet.png` — 행=애니메이션, 체커보드 배경
- `<애니메이션>.gif` — 규격 fps/loop, 투명 배경
- `overlay_review.png` — 앵커 십자선 + bbox 오버레이 (실패해도 남김)
- `postprocess_report.json` — 배율, 팔레트, 프레임별 bbox/배경색/제거 수

종료 코드: `0` 통과 / `1` 빈 프레임 등 실패(오버레이는 남음) /
`2` BLOCKED(입력·규격 문제).

## 규격 JSON 스키마

실제 예시: `examples/student-sprite/spec.json`. 표준 형태:

```json
{
  "name": "student",
  "frame": {"width": 64, "height": 64},
  "anchor": {"x": 32, "y": 62},
  "max_colors": 24,
  "palette": null,
  "background": {"mode": "auto", "color": null, "tolerance": 40},
  "grid": {"cols": null, "rows": null},
  "animations": [
    {"name": "walk",   "kind": "walk",   "row": 0, "frames": 4, "fps": 8,  "loop": true},
    {"name": "attack", "kind": "attack", "row": 1, "frames": 4, "fps": 10, "loop": true}
  ],
  "postprocess": {"alpha_threshold": 128, "isolated_max_px": 2, "align": "anchor"},
  "thresholds": { "...": "tools/verify/README.md 참조" }
}
```

- `palette`: `null`(자동 양자화) / `["#rrggbb", ...]`(고정 팔레트) /
  `{"file": "palette.txt|png"}`(규격 파일 기준 상대경로) /
  `{"colors": [...]}`. `{"guide": [...]}`는 생성 가이드로만 취급하고
  고정 팔레트로 강제하지 않음(강제하려면 `colors`로 바꿀 것).
- `animations[].kind`: `walk`/`attack`/그 외. 검증 임계값 구분에 사용.
  `row` 생략 시 배열 순서가 행 번호. 프레임 목록 입력에서는 순서대로 묶음.
- 변형 표기 허용: `frame.anchor` 중첩, `palette.max_colors`.
  로딩/기본값은 `tools/lib/sprite_common.py`가 단일 출처.
