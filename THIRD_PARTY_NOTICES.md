# Third-Party Notices

이 레포의 설계와 일부 개념은 아래 프로젝트에서 가져왔습니다.
코드를 직접 가져올 때는 이 문서에 출처와 라이선스를 기록합니다.

## pixelcore

- 출처: https://github.com/xikhar/pixelcore
- 라이선스: MIT License, Copyright (c) 2026 Shikhar
- 가져온 것: 라운드 루프(결정적 캡처 → 수치 측정 → critic 패스) 개념,
  계약서(DECISIONS/plan) 방식, 이미지 측정 도구(refkit/look) 개념,
  결정적 구동 인터페이스 패턴.
- 가져오지 않은 것: 절차적 프리미티브 아트 생산 방식, 엔진 전체.
- pixelcore 코드를 직접 포함하게 되면 원본 저작권 고지와 MIT 라이선스
  문구를 해당 파일과 이 문서에 함께 남깁니다.

## 생성 도구 약관 주의

생성 에셋의 권리는 각 도구의 약관을 따릅니다. 사용 전에 확인하세요.

- PixelLab / Retro Diffusion: 출력물 권리와 학습 사용 조건을 도구 약관에서
  확인합니다. 무료 체험 산출물은 공개 조건이 붙을 수 있습니다.
- rembg: 기본 모델은 CC BY-NC 계열이라 상업 사용 시 모델 교체가 필요합니다.
  배경 제거는 크로마키를 우선합니다.

## 그 외

- 이 레포에는 개인 경로, 계정 정보, 비밀값을 포함하지 않습니다.
  설정 예시는 `config.example.json`을 보세요.
