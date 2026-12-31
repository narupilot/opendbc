# 운영 및 복구

[운영 정책](upstream-policy.md)을 먼저 확인합니다. [채널 목록](https://github.com/narupilot/opendbc/blob/dev-source/docs/patches/channels.md), [전체 실행](https://github.com/narupilot/opendbc/actions), [수용 PR](https://github.com/narupilot/opendbc/pulls?q=is%3Apr+is%3Aopen+head%3Anarupilot-intake-)과 [릴리스](https://github.com/narupilot/opendbc/releases)를 함께 확인합니다. 목록은 보호 소스와 배포 커밋을 구분합니다. 실행 당시 승인 원본과 진행·실패 상태는 수용 작업 요약 및 JSON 기록에 남습니다.

## 수동 확인과 재실행

인증된 `gh`와 전체 clone에서 다음 명령을 사용합니다. `gh workflow run`은 운영 쓰기를 수반할 수 있습니다. 자격 증명은 출력하거나 다른 저장소에서 복사하지 않습니다.

```sh
git fetch --prune origin --tags
git fetch --no-tags https://github.com/sunnypilot/opendbc.git refs/heads/master
bash scripts/narupilot/verify_parent.sh
gh run list -R narupilot/opendbc --limit 15
gh pr list -R narupilot/opendbc --base dev-source
gh workflow run narupilot-intake.yml -R narupilot/opendbc --ref main-source
gh workflow run narupilot-publish.yml -R narupilot/opendbc --ref main-source
```

- `narupilot-intake.yml`은 3시간마다, 수동 실행 및 관련 CI 완료 시 최신 입력을 다시 확인합니다. `changed`는 미러 변화, `pending`은 보호 Dev의 수용 대기, `changes`는 보호 Dev와 새 pin 사이의 전체 변경입니다. `accepted.json`, `proposal.json`과 생성된 `candidate.bundle`을 확인합니다. 과거 보류 기록은 지우지 않습니다.
- `narupilot-intake-` 브랜치는 최초 후보 SHA를 이름으로 씁니다. 기존 PR을 찾으면 보호 브랜치·pin과 모든 자동 생성 부모에서 다시 계산한 SHA를 확인합니다. 새 보호 base나 새 승인 쌍은 이전 후보를 추가 부모로 한 fast-forward로 같은 PR에 반영합니다. 미러와 후보를 원자적으로 갱신합니다. 갱신 직후 PR 또는 Git ref가 직전 검증 커밋을 반환하거나 새 PR의 브랜치 조회가 404이면 2·5·10초 간격으로 조회만 재시도합니다. 둘 다 새 SHA와 일치해야 문서와 이전 초안을 갱신합니다. 다른 변경이나 보호 기준선 이동은 즉시 중단합니다. PR 생성 응답 유실은 기존 PR을 조회해 복구합니다. 닫힌 동일 제안은 재생성하지 않습니다. 수동 편집이 섞인 경우 자동으로 덮어쓰지 않습니다. 충돌한 초안의 API가 예전 base를 반환하면 그 커밋과 후보의 생성 기준이 현재 보호 Dev의 첫 번째 부모 계보에 있는지 확인합니다. 이력 증명은 자동 생성 초안의 갱신·정리에만 씁니다. GitHub가 PR을 열던 시점의 base SHA를 계속 보고하면 현재 보호 브랜치 tip과 후보를 정확히 두 부모로 갖는 GitHub 시험 병합 커밋을 확인합니다. 그 트리가 후보와 같고 검증 작업 및 모든 차량 시험의 실제 checkout SHA가 해당 병합 커밋과 일치해야 병합할 수 있습니다. 새 판정에 이전 실행의 성공을 이월하지 않습니다.
- 기존 중복 초안 중 생성기 SHA·원본 계보·작성자·기존 본문이 맞고 댓글과 리뷰가 없는 이전 후보만 새 PR을 확인한 뒤 닫습니다. 커밋과 검토 기록은 유지합니다. 민감한 후보는 검토한 SHA에서 초안을 해제하고 독립 리뷰를 남깁니다. 새 커밋은 이전 승인을 승계하지 않습니다.
- `narupilot-channels-`는 `dev-source`의 `docs/patches/channels.md`만 관리합니다. 두 보호 브랜치의 카탈로그와 패치 선택, 배포 커밋과 태그에서 재생성합니다. 결과물이 같으면 PR을 만들지 않습니다. 각 브랜치의 `docs/patches/README.md`는 해당 브랜치에 담긴 카탈로그 스냅샷입니다.
- `narupilot-auto-merge.yml`은 개발 PR의 자동 병합과 러너 장애 복구를 담당합니다. `workflow_run`에서 CI ID·시도·저장소·base·head를 확인하고 정기 실행으로 늦은 검토와 일시적 오류를 다시 처리합니다. 자동 병합은 동일한 Dev 잠금을 사용합니다. 필수 검사와 보호 규칙을 바꾸지 않습니다.
- `narupilot-publish.yml`은 보호 소스 CI 성공 후, 3시간 주기 및 수동 실행에서 채널별로 확인합니다. `release.json`과 `source.tar.gz` 및 `SHA256SUMS`를 원본과 비교합니다. 완료된 게시에는 새 태그나 커밋을 만들지 않습니다. 실패한 초안은 일치하는 태그와 자산만 재사용하고 누락분만 채웁니다. 공개 후 ref 쓰기가 실패했다면 동일 태그와 내용을 검증한 뒤 fast-forward합니다. 새 게시 전에는 반드시 해당 채널의 CI와 부모가 유효해야 합니다.

## Stable 편입과 복구

관리자가 지정한 버전과 의존성, 승인 근거를 `main-source` 대상 PR에 명시합니다. 검증된 Dev 패치만 가져와 별도로 재생합니다. 작성자와 다른 쓰기 권한 보유자가 최종 head를 승인해야 합니다. 관리자가 해당 head를 승인하거나 직접 일반 병합합니다. 이후 게시자는 마지막 배포 소스부터 현재까지 첫 번째 부모를 따라 모든 패치·기준선 변경의 병합 PR과 관리자 결정을 대조합니다. 후속 문서 변경으로 미승인 편입을 건너뛰지 않습니다. 태그 생성, 릴리스 공개와 배포 브랜치 갱신 직전에 이력과 해당 Dev 검사 성공을 다시 확인합니다. 기존 공개본 검증은 읽기 전용입니다.

## 장애 판정

|증상|처리|
|---|---|
|원장 불일치·보류·역행|본체의 원장·승인 원본·공식 계보를 확인합니다. 임의 pin을 주입하지 않습니다.|
|패치 중복·충돌 또는 DBC 이상|실패한 패치와 이전 pin 대비 차이를 확인합니다. `check_dbc.audit()`의 튜플을 이전 승인 집합과 비교하고 추가·삭제된 신호와 비트를 검토합니다. 해시만 자동 교체하지 않습니다.|
|러너 미배정|job·체크런·GitHub 배정 실패 주석까지 일치할 때만 원 실행 포함 최대 세 번 시도합니다. 수동 취소, 실제 시험 실패나 불명확한 실패는 자동 재실행하지 않습니다.|
|병합 API 오류|일시 오류는 현재 PR·검사·권한·기준선을 재검사하고 제한된 횟수로 재시도합니다. 응답 유실 시 merge 부모와 트리를 확인합니다. 권한 거절은 중지합니다. 최신성·충돌 문제는 다음 수용 작업에서 자동 생성 PR만 재생성합니다.|
|게시 불일치·전송 중단|채널별 소스, 배포 트리, 태그, 공개 여부, 자산 목록과 해시를 대조합니다. 유효한 소스 CI가 없으면 해당 보호 브랜치에서 `narupilot-ci.yml`을 정상 실행합니다. 이후 게시 작업을 다시 실행합니다. 잘못된 태그나 자산을 덮어쓰지 않습니다.|

## 운영 변경

신뢰된 검증기를 변경할 때는 깨끗한 전체 clone에서 `main-source` 보호 PR과 `dev-source` 동기화 PR을 독립 검토합니다. 신뢰된 변경을 먼저 병합합니다. 소스 간 검증 계약이 다르면 수용을 멈추며, 운영 동기화 후 다시 실행합니다. 아래 명령은 새 Dev 작업 브랜치에서 사용합니다. 채널별 카탈로그·기준선·제품·상속 보관본은 복사하지 않습니다.

```sh
git fetch origin --tags
git switch -c codex/sync-reviewed-operations origin/dev-source
git restore --source=origin/main-source --staged --worktree -- .github/workflows scripts/narupilot tests/narupilot AGENTS.md README.md docs/operations.md docs/upstream-policy.md docs/patch-development.md
git diff --cached --stat
git diff --cached --check
```

`narupilot-automation` 환경은 `main-source`만 허용합니다. 전용 `NARUPILOT_AUTOMATION_TOKEN`은 이 저장소에만 Contents·Pull requests 쓰기와 기존 미러 갱신 권한이 필요합니다. 운영자가 등록한 자격 증명을 이용해 실제 제안을 쓰고 제품 PR을 병합합니다. 문서 병합에는 `GITHUB_TOKEN`만 사용합니다. 문서 병합은 후속 push CI를 유발하지 않으므로 기존 제품 게시가 정상인지 먼저 확인합니다. 러너 복구 작업만 Actions 쓰기를 사용합니다. 변경 없는 수동 수용은 미러 push dry-run과 같은 브랜치 간 PR 거절 응답으로 자격을 확인합니다.

공식 pin의 워크플로 변경은 `prepare_update.py`에 검토한 이전·이후 Git 트리 쌍만 등록합니다. 최초 [d37d7157](https://github.com/sunnypilot/opendbc/commit/d37d7157)의 비활성 상속 워크플로 변경과 자체 Linux·macOS 시험을 구분합니다. 권한이 부족하면 같은 승인 스냅샷과 후보를 다시 검증하고 필요한 권한을 가진 운영자가 기존 보호 절차를 수행합니다.

본체 Dev는 릴리스가 검증된 `dev`의 불변 커밋을 `opendbc_repo`에 고정합니다. 본체의 `narupilot-opendbc.yml`에서 승인 원본 일치와 배포 계보를 검증해 별도의 통합 초안을 준비합니다. URL 변경 후 본체에서 `git submodule sync --recursive` 및 `git submodule update --init --recursive`를 사용합니다. 롤백은 이전 선택을 재생하는 새 보호 PR로 진행합니다.
