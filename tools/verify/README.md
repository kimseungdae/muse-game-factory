# verify — 수치검증

art-check와 ui-check로 측정하고 checks 카드를 냅니다.

## 인터페이스 규격 (구현 예정)

- art-check 입력: 후처리 프레임, 아트 규격. 측정: 프레임 수/치수, 색상 수,
  팔레트 이탈, 반투명 비율, 앵커 오차, 무게중심 흔들림, 실루엣 IoU,
  고립 픽셀, 높이 편차.
- ui-check 입력: 결정적 캡처, ui-spec.json. 측정: 영역 박스 IoU, 중심 오차,
  면적 비율 오차, 영역 팔레트 거리, 캐비닛 SSIM.
- 출력: checks 카드 `{name, value, threshold, status}` 항목 목록 +
  컨택트시트/GIF. 미달 항목이 있으면 종료 코드 1(FAIL).
- 임계값은 규격 파일에서 읽습니다. 코드에 하드코딩하지 않습니다.
