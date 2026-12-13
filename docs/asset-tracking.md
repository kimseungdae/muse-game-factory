# 에셋 추적 — 무엇이 빌드에 들어갔고, 무엇이 낡았나

에셋 파일이 여기저기 흩어지면 "이 그림이 지금 빌드에 들어간 건가,
낡은 복사본인가"를 아무도 모르게 됩니다. 프로젝트마다 **에셋
매니페스트** 하나로 전 에셋의 상태와 빌드 반영 여부를 추적합니다.

## 매니페스트 파일

위치: `assets/asset-manifest.json` (템플릿:
`template/art/asset-manifest.json`, 예시:
`examples/student-sprite/asset-manifest.example.json`)

```json
{
  "schema_version": 1,
  "project": "my-game",
  "style_bible": {"path": "spec/style-bible.md", "version": 1, "sha256": "..."},
  "assets": [
    {
      "asset_id": "student-sprite",
      "version": 1,
      "status": "GENERATED",
      "spec": {"path": "spec/student-sprite.json", "sha256": "..."},
      "style_bible_version": 1,
      "style_bible_sha256": "...",
      "generation_record": "assets/candidates/student-sprite/voxel-round9.record.json",
      "files": [{"path": "assets/approved/student-sprite/atlas.png", "sha256": "...", "role": "atlas"}],
      "checks": {"path": "assets/approved/student-sprite/checks.json", "status": "pass"},
      "approval": {"status": "PENDING", "quote": null},
      "integrated": {"in_build": false, "build_id": null, "copies": []}
    }
  ]
}
```

경로는 전부 프로젝트 루트 기준 상대경로입니다. 개인 절대경로 금지.
해시는 sha256 hex입니다.

## 상태

| 상태 | 의미 |
|---|---|
| `PLANNED` | 계획만 있음, 아직 안 만듦 |
| `GENERATED` | 후보 생성됨, 검증 전 |
| `VERIFIED` | 수치검증 통과, 사람 승인 대기 |
| `VISUAL_APPROVED` | 사람 승인 완료 (승인 발언 원문 기록) |
| `INTEGRATED` | 빌드에 반영됨 (`integrated.copies`에 복사본 경로+해시) |
| `STALE` | 낡음 — 아래 사유 중 하나. 재검토 전까지 릴리스 금지 |
| `SUPERSEDED` | 새 버전으로 교체됨 (교체한 asset version 기록) |
| `REJECTED` | 반려됨 (이유 기록, 파일은 후보 디렉터리에 보존) |
| `BLOCKED` | 준비물 없음 (가입/승인 대기 등, 사유 기록) |

## STALE 판정 사유

다음 중 하나라도 해당하면 그 에셋은 `STALE`입니다. 사람이 상태를
고치는 게 아니라, 검사 도구가 해시 비교로 판정합니다.

1. 에셋의 `style_bible_sha256`가 현재 스타일 바이블 해시와 다름
   (바이블이 바뀌었는데 이 에셋은 옛 바이블로 만들어짐)
2. 에셋 스펙 파일 해시가 매니페스트 기록과 다름
3. 승인본 파일 해시가 기록과 다름 (검증 후 파일이 바뀜)
4. 빌드 복사본(`integrated.copies`) 해시가 승인본과 다름
   (빌드에 낡은 복사본이 들어 있음)
5. 생성 기록 파일이 없음 (출처를 추적할 수 없음)

STALE 해소는 재검증(6단계)부터 다시 밟거나, 새 버전으로 교체해
`SUPERSEDED`로 내리는 두 가지뿐입니다. 해시만 새 값으로 고쳐
쓰는 것은 금지입니다.

## 검증 단계 연동

- **통합(7단계)**: 통합 직후 매니페스트에 복사본 경로와 해시를
  기록합니다. 기록 없는 통합은 통합이 아닙니다.
- **실측 게이트(9단계)**: 게이트 전에
  `tools/verify/asset_manifest_check.py`를 돌립니다.
  - `INTEGRATED`인데 STALE 사유가 있으면 FAIL
  - 빌드에 들어 있는데 `VISUAL_APPROVED`/`INTEGRATED`가 아니면
    BLOCKED (승인 안 된 에셋의 릴리스 포함 금지 규칙과 동일)
  - 파일이 없어 검사 못 한 항목은 NOT_RUN으로 분리 보고
- **기준선 승격(11단계)**: 승격 시점의 매니페스트 사본을
  `baselines/`에 함께 동결합니다.

## 검사 도구

```bash
python3 tools/verify/asset_manifest_check.py \
  --manifest assets/asset-manifest.json --root . [--release]
```

종료 코드: `0` 통과 / `1` FAIL(STALE·해시 불일치) /
`2` BLOCKED(매니페스트·바이블 없음, TODO 잔존, 미승인 에셋의
릴리스 포함). 결과는 checks 카드 JSON으로 냅니다.
