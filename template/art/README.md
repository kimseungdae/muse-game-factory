# template/art

아트 에셋과 매니페스트 자리입니다. 승인 전 후보는
`assets/candidates/<실험>/`, 승인본은 `assets/approved/`에 둡니다.
`asset-manifest.json`으로 전 에셋의 상태와 빌드 반영 복사본 해시를
추적합니다. 매니페스트 상태가 VISUAL_APPROVED가 아닌 에셋과 STALE
에셋은 릴리스에 못 들어갑니다. 상세: docs/asset-tracking.md.
