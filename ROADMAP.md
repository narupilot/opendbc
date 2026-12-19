# 개발 과제

- [ ] 현대 CAN FD CLU_SPEED의 단위·의미를 계기판 영상과 원시 프레임으로 검증
- [ ] 제조사별 순정 계기 속도 관측 인터페이스 표준화와 speedd 지원 차량 확대
- [ ] Hyundai HUD 신호 정의 고도화와 실제 제어 영향 검증
- [ ] 방향지시등 연동 인터페이스의 차량별 동등성 연구
- [ ] 차량별 센서 소스 선택 지원 확대

각 항목은 독립 검증과 별도 패치 검토를 거칩니다. 현재 지원 범위는 [이관 기록](docs/migration.md)을 참고하세요.

2차 진행 기록은 [이관 검토](docs/migration.md)를 참조합니다. CLU_SPEED 원시 읽기와 제조사별 수신 해석, HUD 및 방향지시등의 오프라인 인터페이스를 구현했습니다. 실제 HUD 비교와 물리 레버 검증은 남아 있습니다.

- [x] speed-observation 1.2.0에서 현대·기아·제네시스 CAN FD 24개 플랫폼의 DBC와 E-CAN 구성을 확인하고 CLU_SPEED를 Dev 표시 후보로 제공합니다. 차량별 적용 여부는 본체가 결정합니다.

## 공개 데이터 대조

- [x] [본체 통합 검증](https://github.com/narupilot/narupilot/pull/182)에서 고정 PT DBC 279개 플랫폼의 후보 정의 151개를 확인했습니다. 같은 이름과 주소가 있는 모든 차종에서 동일 단위나 버스를 가정하지 않습니다.
- [x] Sonata, Civic Bosch, Civic 2022, CR-V 5G, Rivian R1 1세대, Golf Mk7의 24개 구간에서 계기 표본 15,833개를 관측했습니다. 단일 구간으로 개인화 적용을 승인한 경우는 없습니다.
- [ ] Sorento의 단위·버스와 RAV4 TSS2의 독립 계기 신호를 검증합니다. 현대 CAN FD BYTE8의 Dev 표시 후보 채택과 별개로 계기판 영상 대조는 남아 있습니다.
- [x] [기준선 재검증](https://github.com/narupilot/opendbc/actions/runs/50471399456)에서 수용한 원본과 같은 입력에 미러 쓰기와 중복 PR이 생기지 않음을 확인했습니다.
