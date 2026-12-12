# 실험 A — 학생 스프라이트

학생 캐릭터 1종, 걷기 8프레임 / 공격 6프레임, 64×64, 투명 배경.
규격은 [spec.json](spec.json), 상태와 후보 기록은 [manifest.json](manifest.json).

## 최종 결정 (2026-12-13)

사람 원문: "아... 포기다.. 이건 안된다.. 약간의 유의미한점은 있는데..
너무 애매하게 나온다.. 포기포기 그냥 복셀이.최고인거 같아."

- **복셀(4라운드) 본선 확정.** 쉐이프 레퍼런스 생성 변환(8라운드)은
  청크 간 동일성 드리프트와 애매한 퀄리티로 포기.
- 컷아웃/규칙 렌더링(sprite-forge)은 보조·실험 기록.
- 보존: 쉐이프 포즈 유지 확인, DNF 실측 수치
  (`round8/reference-analysis.md`), 커버리지 반투명 규격, 걷기 30/공격 18.
- 복셀 다음 과제와 결정 상세는 `manifest.json`의 `final_decision`,
  `docs/art-pipeline.md`, `docs/lessons.md` 참조.
- 본선 확정과 `VISUAL_APPROVED` 승격은 별개다. 사람 GIF 승인 전 승격 금지.

## 현재 상태 (2026-12-13)

- **Muse 이미지 생성 기준선 완료**: 시트 1장 생성 → 후처리 → 수치검증
  **pass 9 / warn 3 / fail 0 / not_run 1**. 산출물은 `frames/`
  (프레임 14장, `contact_sheet.png`, `walk.gif`, `attack.gif`,
  육안 검토용 4배 확대 `walk_x4.gif`, `attack_x4.gif`),
  검증 리포트는 `reports/checks-muse-baseline.json`.
- **PixelLab / Retro Diffusion 비교는 BLOCKED**: 둘 다 무료 범위가 있지만
  계정 가입이 필요하다. 사용자 승인 없이 가입하지 않는다.
  - PixelLab: 무료 체험, 카드 불필요. Animate with text(신)는 구독 없이
    무료(64×64 = 1 gen). API 토큰은 계정 페이지 발급, 무료 체험 API
    가능 여부는 가입 후 확인 필요.
  - Retro Diffusion: 신규 계정 $0.50 잔액, 카드 불필요.
    Advanced Animations $0.10~로 무료 잔액 약 5회. 단 무료 출력물은
    공개·홍보 사용 가능 조항이 있다.
- **사람 승인 대기**: GIF를 보고 "같은 학생이 걷고 공격하는가" 승인 필요.
  수치 통과만으로 `VISUAL_APPROVED` 승격 금지.

## 수치 결과 (Muse 기준선)

| 기준 | 측정 | 판정 |
|---|---|---|
| 프레임 수/치수 | 14장, 전부 64×64 | pass |
| 색상 수 | 24 (≤24) | pass |
| 반투명 픽셀 | 0% | pass |
| 앵커(발) 오차 | 0px (≤1) | pass |
| 무게중심 x 흔들림 | 걷기 1.59px / 공격 0.96px (≤1.5) | warn / pass |
| 인접 실루엣 IoU 걷기 | 0.674~0.914 (0.75~0.95) | warn |
| 인접 실루엣 IoU 공격 | 0.685~0.923 (0.55~0.90) | warn |
| 고립 픽셀 덩어리 | 0개 | pass |
| 실루엣 높이 편차 | 1px (≤2) | pass |
| 팔레트 이탈 | 고정 팔레트 없음 | NOT_RUN |

warn 해석: 걷기 IoU 최저 쌍(0.674)은 다리 교차 프레임 전환이 커서이고,
공격 IoU 상한 초과(0.923)는 마지막 두 프레임이 거의 같은 자세라서다.
임계값 보정 대상이지 에셋 결함으로 단정하지 않는다.

## 재현

```bash
python3 tools/postprocess/postprocess.py --spec examples/student-sprite/spec.json \
  --sheet examples/student-sprite/candidates/muse-baseline/<sheet>.png \
  --out examples/student-sprite/frames
python3 tools/verify/art_check.py --spec examples/student-sprite/spec.json \
  --frames-dir examples/student-sprite/frames/frames \
  --out examples/student-sprite/reports/checks-muse-baseline.json --format text
```

실험에서 잡은 도구 결함: 행마다 프레임 수가 다른 시트(걷기 8/공격 6)를
전 행 공통 격자로 자르면 공격 프레임이 잘린다. 후처리 도구가 행별
프레임 수로 나누도록 수정했다.
