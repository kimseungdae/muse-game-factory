# 실험 A 2라운드

1라운드 사람 불합격 원문: "이미지 잘리고 동작도 어설프고 퀄리티도 별로야"

## 진단 (1라운드)
- 잘림: 프레임 경계에서 검/캐릭터가 잘려 보임. 당시 verify에 잘림 검사가 없었음.
- 동작: 걷기는 상체 고정 + 다리 가위질, 팔 스윙·몸통 바운스 없음.
  공격은 검 위치가 프레임마다 튀고 마지막 두 프레임이 거의 중복.
- 퀄리티: 64px 축소 시 캐릭터가 프레임 절반만 차지하고 다리가 가늘어 뭉개짐.

## 바꾼 변수
- 치비 비율(큰 머리, 짧고 굵은 다리), 굵은 외곽선, 참고 이미지의 또렷한 실루엣.
- 셀 여백 크게 확보, 짧은 검, 슬래시 궤적·그림자 제거(잘림 원인 제거).
- 걷기/공격 분리 생성, 동작 단계를 프롬프트에 열거(예비-휘두름-회복).
- 후보 3종(A/B/C) 중 C 선별. A 걷기 붕괴, B 걷기 7프레임+검 경계 초과.
- 분할: 균등 격자 대신 열 투영 경계 탐색(`extract_frames.py`)으로 잘림 방지.
- 프레임별 높이 정규화 후 후처리. verify에 `edge_clipping_px` 검사 추가,
  postprocess 배율에 가장자리 여백 1px 확보.

## 수치 결과 (2라운드)
pass 10 / warn 0 / fail 3 / not_run 1 (`reports/checks-round2.json`)
- edge_clipping_px: 0 (pass) — 잘림 없음, 최소 여백 확보
- color_count 24, 반투명 0, 앵커 오차 0, 고립 픽셀 0, 높이 편차 2 (pass)
- fail: centroid_x_stddev_attack 2.94, silhouette_iou_walk 0.636~0.736,
  silhouette_iou_attack 0.44~0.65 — 동적 자세일수록 IoU가 낮아지는
  임계값 보정 문제. 1라운드의 뻣뻣한 자세가 오히려 IoU pass였다는 점이
  수치와 사람 판정이 갈린 핵심 지점.

## 산출물
- `frames/walk_x4.gif`, `frames/attack_x4.gif` (사람 승인용)
- `frames/contact_sheet.png`, `frames/frames/*.png` (64x64 14장)
- `candidates/` 원본 시트, `raw/` 분리 프레임
