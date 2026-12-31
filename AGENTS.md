# 작업 진입점

먼저 docs/upstream-policy.md를 읽고 제품 개발은 docs/patch-development.md, 게시·장애 대응은 docs/operations.md를 따릅니다. 본체와의 변경 경계는 docs/migration.md를 확인합니다. 새 작업 전 로컬 변경과 원격 기준선을 확인하고 기존 작업을 보존합니다. 차량 안전 조건이나 검증을 우회하지 않습니다. 수행하지 않은 실차 검증을 성공으로 기록하지 않습니다. 자체 문서는 한국어로 작성합니다.

[채널별 선택과 배포](https://github.com/narupilot/opendbc/blob/dev-source/docs/patches/channels.md)는 생성기가 갱신합니다. 검증 도구를 변경하면 [운영 변경 절차](docs/operations.md#운영-변경)에 따라 두 소스 브랜치에서 검증합니다.
