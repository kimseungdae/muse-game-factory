# 실험 A 6라운드 — 자체 sprite-forge 도구

사용자 지시 원문 (2026-12-13):

> Pixellab 전용도구도 결국 규칙이 있고 방법이 있는거잖아 그걸 우리가 만들면 되는거지

5라운드에서 쉐이프 -> 생성 모델 변환이 이미지 도구 거부로 BLOCKED 됐다.
6라운드는 외부 전용 도구/생성 모델에 의존하지 않고, 그 규칙과 방법을
하네스 안에 직접 구현한 `tools/sprite-forge/`로 쉐이프를 도트
스프라이트로 변환한다.

## 스타일 레퍼런스 (추가 지시 2026-12-13)

> 좀 구체적이여야지.. ai는 레퍼런스가 있어야 만들지..
> 던전앤 파이터 게임 캐릭터 처럼 만들어 달라고 해봐

던전앤파이터 인게임 도트 스타일(큰 머리 약 2.8등신/머리 36%, 짧고 굵은
팔다리, 과장된 무기 길이 키의 55%·날 폭 9px, 실루엣 외곽선 2px,
부위별 3톤 명암, 고채도 색 대비, 2.5D 벨트스크롤 측면 시점)을
수치로 고정해 쉐이프 비율과 forge 규칙에 반영했다. DNF 캐릭터 자체는
복사하지 않은 오리지널 교복 학생이다. 수치표는
`tools/sprite-forge/README.md` 참조.

## 방법

1. 뼈대 (`tools/rig/rig3d.py`): 걷기 30 / 공격 18프레임, 동작 보장.
2. 쉐이프 (`tools/rig/shape.py`): 부드러운 형태 + 부위별 의미 색상.
3. sprite-forge (`tools/sprite-forge/forge.py`): 의미 마스크 분류 ->
   부위별 3톤 명암(광원 좌상단 고정, 먼 쪽 한 단계 어둡게) ->
   실루엣 외곽선 + 선택적 내부 경계선 -> 관절 좌표 디테일 규칙
   (눈/눈썹/입/볼터치, 머리카락 결, 라펠/단추/주머니, 넥타이 줄무늬,
   가방 스트랩/버클, 바지 주름선, 소매 커프, 검 날 능선/손잡이 감기).
   캐릭터 색상/디테일 토글은 `tools/sprite-forge/characters/student.json`.
4. 커버리지 반투명 후보정 + 공유 팔레트 양자화 (4라운드 규격).
5. 수치검증 (`tools/verify/art_check.py`).

## 결과

- `walk_x3.gif` (30프레임), `attack_x3.gif` (18프레임), `frames/` 48장,
  `contact_sheet.png`, `actual_size_comparison.png` (44/60/80px,
  forge-r6 / shape-r5 / cutout-b-r4 / voxel-r4 비교).
- 수치: pass 13 / warn 0 / fail 0 / not_run 1
  (`reports/checks-round6.json`). 잘림 0px, 색상 22/24, 내부 반투명 0,
  걷기 IoU 0.856~0.962, 공격 IoU 0.569~0.985.
- 재현: `python3 examples/student-sprite/round6/build_round6.py`

## 남은 한계

- 사람 GIF 승인 전 `VISUAL_APPROVED` 승격 금지. 수치 통과가 승인이 아니다.
- 형태는 쉐이프 비율 그대로다 (큰 가방, 둥근 머리). 형태 수정은 쉐이프 단계.
- 디테일은 규칙 선/점 수준. 회화적 디테일(옷 주름 흐름, 머리카락 뭉치)은 없음.
- 얼굴은 측면 1눈 최소 표현. 정면/후면 방향 디테일 규칙은 미구현.
- 다른 캐릭터는 설정 파일 교체로 확장하되, 형태가 다르면 쉐이프 의미
  라벨 추가가 필요하다 (`tools/sprite-forge/README.md` 참조).
