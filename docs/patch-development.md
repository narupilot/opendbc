# 패치 개발

1. Python 3.12, uv, Git, C/C++ 도구를 준비하고 전체 clone에서 git fetch origin --tags, git switch -c codex/feature origin/dev-source, 아래의 독립 제품 작업 공간을 준비합니다. 최상위 narupilot 카탈로그를 Python 패키지로 인식하지 않도록 설치는 재생된 제품에서 수행합니다.
2. 한 기능에 한 ID를 사용합니다. 제품 경로 opendbc 또는 examples에서 변경한 뒤 별도 후보 커밋을 만들고 git format-patch -1 --full-index --binary --no-signature --stdout으로 narupilot/patches/versions/ID/VERSION.patch를 작성합니다. 기존 기능 개선은 새 버전으로 관리합니다. catalog.json에 source_commit, sha256, file, version, depends_on, approval.status=experimental을 기록하고 dev.series에 정확한 ID@버전을 순서대로 넣습니다.
3. 기존 버전을 교체할 때는 기존 패치 직전까지 기준선에 git am --no-gpg-sign으로 재생한 위치에서 새 전체 패치를 만듭니다. 기존 파일과 기록은 그대로 둡니다. 제거와 복원은 선택 목록만 바꾸고 후행 의존성을 확인합니다.
4. 카탈로그와 제품을 작업 브랜치에 커밋한 뒤 아래 명령으로 목록을 만들고 커밋합니다. prepare는 적용한 제품 트리 SHA를 반환합니다. 기존 후보와 차이를 검토하고 운영 파일은 제품에 넣지 않습니다.

```sh
python3 scripts/narupilot/patch_stack.py render
git add docs/patches/README.md
git commit -m 'docs: 패치 선택 동기화'
python3 scripts/narupilot/patch_stack.py prepare --channel dev
python3 scripts/narupilot/patch_stack.py verify --previous origin/dev-source --channel dev
tree=$(python3 scripts/narupilot/patch_stack.py verify --channel dev | jq -er .tree)
target=$(mktemp -d)
git worktree add --detach "$target" "$(git commit-tree "$tree" -m verify)"
mkdir -p "$target/scripts" "$target/tests"
cp -R scripts/narupilot "$target/scripts/"
cp -R tests/narupilot "$target/tests/"
(cd "$target" && source setup.sh && bash scripts/narupilot/check_vehicle.sh)
gh pr create --draft --base dev-source
```

새 패치의 목적, 의존성, 안전 영향, 검증 근거와 미검증 사항을 작성합니다. Stable 요청은 검증된 Dev 소스, SHA-256과 승인 기록을 명시하고 main-source에서 별도로 재생합니다. 신규 승인과 복원 시에는 해당 버전과 모든 의존성이 검증된 `dev.series`에 실제로 선택되어야 합니다. 두 채널의 공통 패치 순서도 대조합니다. 카탈로그에만 있는 버전은 먼저 Dev에 복원하고 검증합니다. Stable 승인과 운영 변경은 별도 PR로 제출합니다.

개발 PR은 `codex/` 작업 브랜치에서 생성합니다. 필수 검사와 [독립 검토 기준](upstream-policy.md#검토와-자동-병합)을 확인한 뒤 초안을 해제합니다. CI 완료 후 제출한 승인은 다음 정기 검사에서도 확인합니다. 소스가 이동하면 기존 검증과 승인을 재사용하지 않습니다. 브랜치에 저장한 목록은 `patch_stack.py render`로 만들고, 두 채널의 실제 선택·배포 문서는 [자동 동기화](operations.md)에서 관리합니다. 변동이 있는 기능과 관련 없는 운영 파일을 제품 PR에 섞지 않습니다.

운영 회귀 시험은 전체 clone의 루트에서 실행합니다. 실제 차량·공개 데이터·안전 시험은 앞의 독립 제품 작업 공간에서 별도로 실행합니다.

```sh
for suite in stack publish intake ci_recovery pipeline automation; do
  python3 -S -m unittest discover -s tests/narupilot -p "test_$suite.py" || exit 1
done
```
