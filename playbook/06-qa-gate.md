# 06. QA 게이트와 출시

독립 검토(critic) → 실측 게이트 → 사람 결정 ② → 기준선 승격.

- 측정 에이전트는 매번 신선하게, 제작 맥락 없이 판정합니다.
- 게이트 카드는 PASS/FAIL/NOT_RUN을 분리합니다.
- VISUAL_APPROVED 아닌 에셋이 릴리스에 포함되면 BLOCKED.
- 게이트 전에 asset_manifest_check --release로 STALE(옛 바이블,
  해시 불일치, 낡은 복사본)을 검사합니다. STALE은 재검증이나
  교체 전까지 릴리스 금지입니다.
- 외부 행위(push/릴리스/공개) 앞에는 사람 승인을 둡니다.
