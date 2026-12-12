# lib — 공통 계약

- `sprite_common.py`: 아트 규격(spec.json) 로딩/기본값/별칭 정규화,
  임계값 기본값(`DEFAULT_THRESHOLDS`), 실루엣 측정 유틸(연결 성분,
  프레임 측정, IoU). postprocess와 art_check가 같은 규격 스키마와
  같은 측정 정의를 쓰도록 한 곳에서 관리합니다.
  검증 수준: 실제 실행 확인 (`tests/test_art_tools.py` 경유)

미구현: 카드 계약, 매니페스트, ui-spec 스키마. 계약이 바뀌면 이 문서와
스키마를 함께 고칩니다.
