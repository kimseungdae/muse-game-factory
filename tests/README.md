# tests — 도구 자체 테스트

```bash
python3 -m unittest discover -s tests -v
```

- `test_art_tools.py`: 합성 스프라이트(도형으로 그린 가짜 학생, 걷기 4 +
  공격 4, 크로마키 배경, 색 수 초과 그라데이션, 고립/반투명 픽셀 포함)
  가짜 주입으로 postprocess → art_check 통과, 오염 프레임 FAIL(1),
  입력 없음 BLOCKED(2), 프레임 목록 입력까지 확인합니다.
  검증 수준: 실제 실행 확인.

미구현: 자리표시자/개인 경로 잔존 검사. 안 돌린 테스트는 NOT_RUN으로 보고합니다.
