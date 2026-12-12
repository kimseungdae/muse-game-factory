# 실험 A 9라운드 — 복셀 개선 (블록 캐릭터 스타일)

사용자 지시 원문:
- "복셀 개선부터 해줘"
- "던파는 빼.. 그거 안쓸꺼야" → DNF 레퍼런스/비율 적용 취소
- "차라리 복셀은 마인크래프트나 로블록스 느낌으로 가는게 익숙하고 좋아"

## 스타일 방향

- 블록 단위 3.6px → **4.8px**로 키워 블록이 또렷하게 읽히게 함
  (세밀화 과제는 이 방향과 충돌해 폐기)
- 큰 머리 블록(5x5x5), 직사각 몸통, 2x2 블록 팔다리
- 얼굴은 앞면(+x) 픽셀 패턴: 눈/입, 측면 눈 한 점
- 선명하고 단순한 색상, 면별 명암 또렷하게
- 실제 마인크래프트/로블록스 에셋·스킨은 복제하지 않음. 오리지널 교복 학생

## 개선 항목

1. 얼굴/머리 대비: 검은 머리 → 갈색 머리, 방향성 외곽선(위쪽 경계 밝은 림 색).
   실제 표시 크기 44/60/80px 어두운 배경 비교에서 머리/얼굴 분리 확인
   (`actual_size_comparison.png`, 위 2줄=4라운드, 아래 2줄=9라운드)
2. 검 가독성: 날 폭 2복셀, 밝은 날끝 행 + 홈선, 가드 확대.
   길이는 잘림 검사에 걸려 최종 6복셀(28.8px)로 조정 (과장보다 잘림 우선)
3. 방향 세트: 측면/대각(18도)/정면/후면 GIF
4. 발 접지 슬라이딩 검사 추가: 접지 구간 발 수평 속도 CV 0.117 (일정할수록 0)

## 수치 결과

- 측면 (`reports/checks-round9.json`): pass 12 / warn 0 / **fail 1** / not_run 1
  - fail: centroid_x_stddev_attack 10.59 (임계 10.0) — 런지 동작 + 블록 질량.
    임계 재보정은 사람 승인 사항이라 임의로 바꾸지 않음
  - 잘림 0px, 색상 48/48, 내부 반투명 0, IoU 걷기 0.80~0.95 / 공격 0.48~0.97
- 대각 (`reports/checks-round9-diag.json`): pass 13 / warn 0 / fail 0 / not_run 1

## 산출물

- `walk_x3.gif` / `attack_x3.gif` (측면), `walk_diag_x3.gif` / `attack_diag_x3.gif`
- `walk_front_x3.gif` / `walk_back_x3.gif` (방향 세트)
- `frames/` 측면 48장, `frames-diag/` 대각 48장, `contact_sheet.png`
- `actual_size_comparison.png`, `build_meta.json`, `build_round9.py`

사람 GIF 승인 전 `VISUAL_APPROVED` 승격 금지.
