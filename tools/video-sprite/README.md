# video-sprite

`docs/asset-routes.md` 비디오→스프라이트 경로의 결정적 변환 도구.

검증 수준: 실제 실행 확인 (2026-12-13, 학생 걷기 1건 —
`examples/student-sprite/video-route/report.md`. 같은 날 회화
디테일 캐릭터 걷기 30/뛰기·점프·공격 각 24프레임 생성 영상
실증 후 복셀과 함께 본선 승격, 근거와 한계는
`docs/asset-routes.md`).

## 사용법

```bash
python3 tools/video-sprite/video_to_sprite.py \
  --input input.mp4 --out-dir out/ --name walk \
  --frames 30 --width 160 --height 128 \
  --anchor-x 74 --anchor-y 115 --max-colors 48 \
  --chroma 00B140 --source-note "출처/라이선스"
```

- 입력: 크로마 배경 영상 (키 색상은 `--chroma`). 모델 기반 배경
  제거 폴백은 미구현 — 크로마 없는 영상은 BLOCKED가 아니라
  품질 미달로 나올 수 있으니 계획 카드에서 경로를 먼저 정한다.
- 순서: ffprobe 메타데이터+해시 기록 → 구간 시작 타임스탬프 균등
  샘플링 → 크로마키(거리→커버리지 알파, 디스필) → 커버리지 축소
  (`tools/lib` 공유) → 발 앵커 전역 정렬(프레임별 정렬 금지,
  걷기 바운스 보존) → 공유 팔레트 양자화(색상만, 알파 유지) →
  내부 반투명 스냅 → 프레임/시트/GIF/metadata.json.
- metadata.json에 입력 해시, 파라미터, 타임스탬프, 루프 이음새
  (첫/마지막 IoU·앵커 차이)가 남는다. `visual_approved`는 항상
  false로 시작한다 — 사람 GIF 승인 전에는 승격 금지.
- 수치검증은 `tools/verify/art_check.py`로 따로 돌린다.
- 종료 코드: 0 통과 / 1 FAIL(빈 프레임) / 2 BLOCKED(입력·ffmpeg 없음).
- 요구: Python 3 + Pillow + ffmpeg/ffprobe (시스템 도구, 설치는 승인 후).

- GIF 미리보기는 disposal=2 + 투명 인덱스로 저장한다. disposal이
  없으면 이전 프레임이 지워지지 않아 겹쳐 보이는 잔상이 생긴다
  (2026-12-13 실증에서 발생·해소 확인).

## 실측에서 배운 것

- 구간 중앙 타임스탬프 샘플링은 ffmpeg가 pts가 탐색 시각보다 앞인
  프레임을 버려 마지막 구간에서 프레임이 안 나온다. 구간 시작
  타임스탬프를 쓴다.
- 내부 반투명 스냅은 art_check의 내부 정의(8방향 이웃에
  저커버리지 없음)와 맞춰 반복 적용해야 한다. 한 번만 하면
  두꺼운 경계 띠가 FAIL로 남는다.
