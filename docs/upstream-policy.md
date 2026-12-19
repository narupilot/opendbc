# 운영 정책

본체 narupilot/narupilot의 승인된 sunnypilot staging 원장, 미해결 안전 보류 및 upstream에 결합합니다. 공식 master HEAD를 임의 수용하지 않습니다. 공식 본체 소스에 있는 opendbc_repo gitlink가 sunnypilot/opendbc master 계보에 있고 미러의 후손인지 검사합니다. 기준선과 본체 SHA는 narupilot/patches/baselines.json에 쌍으로 보존합니다. 기존 커밋·작성자·라이선스·정상 릴리스는 변경하지 않습니다.

|브랜치|역할|
|---|---|
|upstream|승인된 sunnypilot/opendbc 원본|
|main-source|기본 브랜치, 운영 코드와 Stable 제품|
|dev-source|개발 PR 및 독립 Dev 제품|
|main|검증된 Stable 라이브러리 트리|
|dev|검증된 Dev 라이브러리 트리|

일반 merge와 필수 검사를 사용합니다. 전체 Dev를 Stable로 올리지 않습니다. 채널별 series는 불변 카탈로그에서 버전·내용과 선행 의존성을 고릅니다. Stable은 관리자가 정확한 패치 버전을 명시적으로 승인한 경우에만 검증된 Dev 바이트를 가져오며 approved만 선택합니다. 초기 Stable은 본체의 기존 bce48b33을 유지하고 이관 패치를 포함하지 않습니다. 본체 Stable 전환에는 별도 승인이 필요합니다.

차량 상태·제어·안전·CAN·식별·펌웨어 변경과 운영 코드 변경은 독립 검토가 필요합니다. 실패나 역행 시 이전 산출물을 유지하며 임의 패치 제거와 강제 푸시를 금지합니다. 실기기 검사는 별개입니다. 외부 저장소에 쓰지 않습니다.

상속 workflow는 원문 그대로 .github/inherited-disabled에 보관합니다. 리뷰·외부 게시·예약 갱신은 실행하지 않습니다. 운영 파일은 재생 도구의 OPS와 PREFIXES가 관리합니다. 제품은 업스트림에 채널 패치를 순서대로 적용하고 상속 workflow를 제외한 트리입니다. 게시자는 신뢰된 main-source 코드로 후보를 재확인하고 별도 커밋·태그·출처 및 SHA256SUMS를 만듭니다. 라이브러리 릴리스와 본체 설치용 릴리스는 서로 다른 결과입니다.
