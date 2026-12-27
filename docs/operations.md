# 운영 및 복구

[정책](upstream-policy.md)에 따라 본체 원장을 읽습니다. 전체 clone에서 GH_TOKEN을 값 출력 없이 gh 인증 환경으로 제공하고 bash scripts/narupilot/verify_parent.sh를 실행합니다. 과거 관측은 삭제하지 않습니다. 새 SHA는 변경 경로·안전 영향·중복 및 충돌을 검토하고 신규 기준선 쌍과 전체 패치 재생 결과를 보호 PR로 검증합니다.

소스 채널 CI는 패치 재생, Linux와 macOS 검증, 공개 데이터, 제조사 모델, 안전·커버리지·변이 검사를 수행합니다. uv 의존성 캐시는 잠금 파일로 구분합니다. 캐시는 통과 증거가 아닙니다. publisher는 성공한 동일 원격 소스의 workflow_run에만 연결합니다. 임시 실패는 해당 소스 브랜치에서 narupilot-ci.yml을 다시 실행합니다. 동일 제품은 이전 자산을 검증해 재사용합니다. 초안에서 없는 자산만 채우고 손상은 중단합니다. 복구 전 태그 대상과 release.json, SHA256SUMS, 소스·배포 트리를 대조합니다. 롤백은 이전 선택을 재생한 새 보호 PR로 처리합니다.

본체 Dev는 narupilot/opendbc의 dev 배포 커밋을 160000 gitlink로 고정합니다. 브랜치 HEAD를 직접 빌드하지 않습니다. 새 릴리스는 본체의 별도 검증 PR을 거치며 본체 Stable은 자동 변경하지 않습니다. 서브모듈 URL 변경 후 git submodule sync --recursive 및 git submodule update --init --recursive를 실행합니다. 본체의 ARM64 빌드와 설치 트리 검증이 끝나야 기기용 배포가 완료됩니다.

수용 작업은 3시간마다 본체 원장을 확인합니다. 기준선 쌍이 바뀌면 변경 분류와 candidate.bundle을 보관하고 원장을 다시 조회합니다. 전용 환경 narupilot-automation의 NARUPILOT_AUTOMATION_TOKEN은 마지막 제안 단계에서만 사용합니다. 해당 저장소에만 Contents 및 Pull requests 쓰기와 upstream 갱신 권한이 있는 게시 계정이 필요합니다. 본체 토큰을 복사하지 않습니다. 미설정 시 검증과 후보 생성까지 수행하고 쓰기는 중단합니다.

미러와 후보는 일반 fast-forward 원자적 push로 동기화합니다. 초안 생성만 실패했으면 같은 작업을 재실행합니다. 동일한 부모와 제품은 같은 후보 SHA로 복구합니다. 닫힌 PR을 반복 생성하지 않습니다. workflow 파일 변경은 인벤토리를 검토할 때까지 차단합니다. 차량·안전 변경은 초안의 차이와 전체 CI를 검토한 뒤 일반 병합합니다. 게시 실패 시 먼저 실패한 publisher를 재실행하면 기존 태그와 자산을 확인하고 중단 지점부터 복구합니다.

자동 병합은 동일 저장소 기여자의 codex/ 브랜치에서 dev-source로 제출한 비초안 중 ROADMAP.md 및 docs/migration.md의 기존 문서 수정만 허용합니다. 성공한 필수 CI의 workflow ID, PR 번호, base와 head SHA 및 전체 파일 목록을 대조합니다. 운영 파일·차량 코드·승인 내역은 대상에서 제외합니다. 읽기 전용 검사 후 별도 환경 작업에서 base와 head를 재확인하고 해당 저장소 GITHUB_TOKEN의 Contents 쓰기와 PR 읽기로 정확한 SHA를 일반 병합합니다. 필수 검사와 최신 base 조건이 적용됩니다. 이 병합은 push 게시를 촉발하지 않으며 제품 입력이 바뀌지 않는 위 두 문서에만 사용합니다. 미러 갱신 자격 증명은 문서 병합에 쓰지 않습니다.

토큰 등록 또는 교체 후 main-source에서 수용 작업을 수동 실행합니다. 수용 변경이 없으면 환경 토큰으로 미러 갱신 계정의 관리자 권한과 Git 원자적 push의 dry-run을 확인합니다. PR 생성 API에는 dev-source 자체를 양쪽에 지정해 커밋 차이가 없다는 응답만 인정합니다. 임의 오류는 실패입니다. 이 검사는 실제 변경의 서버 규칙 통과나 PR 생성 성공을 입증하지 않습니다. 실제 갱신은 수용된 새 기준선으로만 수행합니다. 정기 실행과 실제 후보 제안 경로는 그대로 유지합니다.

### 상속 워크플로 변경 검토

수용 시 공식 pin의 `.github/workflows` 전체를 후보의 `.github/inherited-disabled`에 원문과 모드 그대로 교체합니다. 새 파일과 삭제도 대조하고 Dev에서 실행하는 워크플로 트리는 그대로 둡니다. 미러나 기존 Dev의 보관 트리가 공식 pin과 다르면 검토한 이전·이후 Git 트리 조합만 신뢰된 `main-source`의 `prepare_update.py`에 보호 PR로 등록합니다. 후보 재생 후와 원자적 push 직전에 동일한 검사를 수행합니다. 등록되지 않은 변경은 중단합니다.

최초 검토한 [d37d7157](https://github.com/sunnypilot/opendbc/commit/d37d7157)은 상속 `tests.yml`의 macOS 두 작업만 비활성화합니다. 자체 차량 CI의 Linux·macOS 시험과 안전·변이 회귀는 유지합니다. 미러 쓰기 계정에 워크플로 갱신 권한이 없으면 검증된 동일 스냅샷·번들과 후보 부모, 최신 원장, 미러 및 소스 head를 다시 확인하고 기존 권한이 있는 운영자가 같은 `propose.sh`의 일반 fast-forward 절차를 수행합니다. 임의 pin이나 강제 갱신을 사용하지 않습니다.
