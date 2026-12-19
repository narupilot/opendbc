# 운영 및 복구

[정책](upstream-policy.md)에 따라 본체 원장을 읽습니다. 전체 clone에서 GH_TOKEN을 값 출력 없이 gh 인증 환경으로 제공하고 bash scripts/narupilot/verify_parent.sh를 실행합니다. 과거 관측은 삭제하지 않습니다. 새 SHA는 변경 경로·안전 영향·중복 및 충돌을 검토하고 신규 기준선 쌍과 전체 패치 재생 결과를 보호 PR로 검증합니다.

소스 채널 CI는 패치 재생, Linux와 macOS 검증, 공개 데이터, 제조사 모델, 안전·커버리지·변이 검사를 수행합니다. uv 의존성 캐시는 잠금 파일로 구분합니다. 캐시는 통과 증거가 아닙니다. publisher는 성공한 동일 원격 소스의 workflow_run에만 연결합니다. 임시 실패는 해당 소스 브랜치에서 narupilot-ci.yml을 다시 실행합니다. 동일 제품은 이전 자산을 검증해 재사용합니다. 초안에서 없는 자산만 채우고 손상은 중단합니다. 복구 전 태그 대상과 release.json, SHA256SUMS, 소스·배포 트리를 대조합니다. 롤백은 이전 선택을 재생한 새 보호 PR로 처리합니다.

본체 Dev는 narupilot/opendbc의 dev 배포 커밋을 160000 gitlink로 고정합니다. 브랜치 HEAD를 직접 빌드하지 않습니다. 새 릴리스는 본체의 별도 검증 PR을 거치며 본체 Stable은 자동 변경하지 않습니다. 서브모듈 URL 변경 후 git submodule sync --recursive 및 git submodule update --init --recursive를 실행합니다. 본체의 ARM64 빌드와 설치 트리 검증이 끝나야 기기용 배포가 완료됩니다.
