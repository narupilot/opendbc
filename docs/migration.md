# DBC 경계와 마이그레이션 검토

## 범위와 기준

이 문서는 narupilot 소스의 DBC 의존성을 검토한 기록입니다. 제품 기능의 활성화나 안정 채널 편입을 승인하지 않습니다. 안정 채널은 동결하며 아래 검토 대상은 개발·초안 상태로 유지합니다. 기준은 `narupilot/narupilot`의 `dev-source` 커밋 [708ede3](https://github.com/narupilot/narupilot/commit/708ede3f8e81c9b3ed8eb34a47f82246e88c7cb5), 로컬 `origin/main-source` 스냅샷, 원격 upstream 조회 및 두 공개 PR 설명입니다. PR 상태와 증거는 검토 시점의 기록이며 변경 시 다시 확인해야 합니다.

## 저장소별 책임

- narupilot 소스는 자체 UI, 관측·학습, 공통 상태 게시 및 설정 연동을 관리합니다. 제품 변경은 `narupilot/patches/catalog.json`과 채널별 series에 버전을 고정합니다. 승인된 패치 바이트와 해시는 변경하지 않습니다.
- sunnypilot은 직접 소스 업스트림입니다. staging에 대응하는 검증된 master 소스가 기준선입니다. 원본 계보와 작성자를 보존하고 upstream에는 쓰지 않습니다.
- `opendbc_repo`는 `https://github.com/sunnypilot/opendbc.git`의 gitlink입니다. DBC 신호 정의, CAN 파싱·체크섬, 차량별 인터페이스·펌웨어 식별 및 안전 관련 구현은 고정된 하위 저장소에 있습니다. 부모 저장소 패치에서 외부 저장소의 내용을 수정하거나 외부 저장소에 push하지 않습니다. 차량별 해석은 반드시 해당 gitlink의 소스로 확인합니다.
- `panda` 등 다른 하위 저장소의 안전 경계도 유지합니다. DBC 해독 성공은 안전 검증이나 실차 적격성의 증거가 아닙니다.

## 고정 버전과 변경 내역

| 위치 | opendbc gitlink |
| --- | --- |
| `origin/main-source` 및 로컬 `origin/upstream` (오래된 스냅샷) | `bce48b33482ade404091adcf06f5e3d601769bb4` |
| `dev-source` 708ede3 | `1ed5c2331c72d832ad39affeb09ad2eb684f75f6` |
| [원격 upstream a5e55a4](https://github.com/narupilot/narupilot/commit/a5e55a425449d09d4f977f56d9a513b75b7e183c) | `1ed5c2331c72d832ad39affeb09ad2eb684f75f6` |

원격 upstream은 GitHub contents 조회로 확인했습니다. 로컬 upstream ref는 이전 관측이므로 새 기준선 판정에 사용하지 않습니다. 개발 소스의 `b45fb75`와 `178d318`은 각각 `a493e867`, `1ed5c233`으로 gitlink를 올린 커밋입니다. 해당 opendbc 이력은 Tucson PHEV 2025 캐나다 펌웨어·차종 메타데이터 갱신으로, 두 끝점 사이 변경 파일은 `opendbc/car/fingerprints.py`, `opendbc/car/hyundai/values.py`, `opendbc/sunnypilot/car/car_list.json`, `opendbc/sunnypilot/car/hyundai/fingerprints_ext.py`입니다. 이 범위에 DBC 파일 변경은 없습니다. 카탈로그의 제품 패치에는 `opendbc_repo` gitlink 변경이 없습니다. 따라서 gitlink 갱신과 제품 패치의 해독 가정은 별도로 검토해야 합니다.

## 제품 패치의 의존성

- `steering-angle-source@1.3.12`는 고정 opendbc가 제공하는 차량 상태와 MDPS 신호의 의미·유효성에 의존합니다. 공통 상태, 학습, 설정 및 표시 경로에 영향을 줍니다. 과거 `steering-angle-engagement`, `steering-angle-sunnylink`는 1.2.0에 통합된 이력이며 별도 재적용하지 않습니다. 기존 차량 인터페이스와 Panda 제한을 보존해야 합니다. 기록된 로그 비교는 실차 폐루프 안정성 증거가 아닙니다. [상세 기록](patches/steering-angle-source.md)
- `speed-source-selection@1.0.0`은 `1ed5c233`을 기준으로 Hyundai/Honda 원시 CAN 해독, 체크섬, 속도 관측·학습 및 UI를 연결합니다. `speed_data/other.py`는 Honda 오프라인 비트 추출을 제공하며 `speedd.decode`는 opendbc 체크섬을 사용합니다. DBC 이름만으로 신호의 단위나 실제 계기 속도 의미를 확정할 수 없습니다. 문서에 기록된 Motorola 6,000건 대조는 비트 해독 검증이며 계기 표시와 실차 폐루프 검증은 별도입니다. [상세 기록](patches/speed-source-selection.md)
- `steering-delay@1.0.0`은 발행 지연과 제어 경로에 의존합니다. 오프라인 기록 비교는 실제 폐루프 검증을 대체하지 않습니다. `vehicle-ui@1.4.1`은 차종·지원 조건과 설정 접근 권한을 사용합니다. 설정 UI와 실제 센서 해석·차량 제어의 검증 범위를 구분합니다. [지연 기록](patches/steering-delay.md) · [설정 기록](patches/vehicle-ui.md)
- 개발 series의 제품 버전은 안정 승인과 다릅니다. 기준 스냅샷의 `stable.series`는 `vehicle-ui@1.4.1`을 선택하지만 위 조향 소스·속도 소스·조향 지연 버전은 선택하지 않습니다. 안정 series 및 승인 상태는 이 검토로 변경하지 않습니다.

## 초안과 보류

- [PR #150](https://github.com/narupilot/narupilot/pull/150)은 기존 순정 선행차 바 위치 보정의 `1.0.1` 초안입니다. PR 설명은 121,853건 중 조건을 만족한 751건을 오프라인 비교했고 739건이 바뀌었으며 좌표·CRC 외 변경은 0건이라고 보고합니다. 수신 ECU 영향과 순정 횡좌표 의미는 미확정입니다. 전송 경로를 추가하거나 병합·배포하지 않습니다.
- [PR #77](https://github.com/narupilot/narupilot/pull/77)은 `maneuver-linked-turn-signals@1.0.1` 초안입니다. PR 설명은 고정 opendbc `bce48b33`에서 필요한 차종 지원과 안전 허용 조건이 확인되지 않았고 차량 출력은 연결되지 않았다고 기록합니다. 물리 입력과 피드백의 구분, 요청 종료 후 권한 반환 및 차종별 복구 검증이 남아 있습니다. 단위 시험 및 재생 기록으로 안전 승인하지 않습니다.

두 PR은 검토 시점에 열려 있는 draft입니다. PR 설명의 시험 결과는 해당 PR의 보고이며 이 문서 작성 중 재실행하지 않았습니다. 안정 series로 가져오지 않습니다.

## 최소 분리 후보와 호환성 검증

가장 작은 오프라인 후보는 `speed_data/other.py`의 `motorola(data, start, size)`입니다. 이 함수는 비트 추출만 수행합니다. 개발 예정인 이동 범위는 이 함수가 아니라 `speedd.decode` 전체입니다. 체크섬, opendbc 지연 import, 메시지 길이·유효 범위 검사와 반환값을 그대로 유지해 `opendbc/narupilot/speed.py`에 둡니다. 읽기 전용 해독이며 차량 송신이나 제어 연결을 추가하지 않습니다.

opendbc 측 `speed-observation@1.0.0`과 부모 저장소의 `opendbc-integration@1.0.0`을 별도로 고정합니다. 부모 패치는 기존 함수 본문을 가져오기 문으로 바꾸고 `speed-source-selection@1.0.0`에 의존합니다. 외부 opendbc를 직접 수정하지 않고 승인된 자체 소유 경계 및 gitlink를 확인해야 합니다. 두 변경은 개발 채널에만 등록하는 계획이며 안정 채널은 동결합니다. 작성 시점에는 이 이동을 구현하거나 동등성을 검증하지 않았습니다.

마이그레이션을 시작하려면 다음 근거를 먼저 준비합니다.

1. 대상 기준선과 양쪽 opendbc SHA, 원본 DBC 및 파서 버전, 관련 패치 ID·버전·해시를 고정합니다. 신호 이름·비트 위치·길이·부호·배율·단위와 메시지 길이, 체크섬 및 카운터 의미를 버전별로 대조합니다.
2. 고정된 DBC 파서와 순수 함수에 같은 오프라인 입력을 넣어 정상·경계·무작위 비트 패턴을 비교합니다. 잘못된 길이, 누락, 무효 값, 단위 전환 및 부호를 별도로 시험합니다. 단순 비트 추출과 체크섬·유효성 판정의 결과를 구분합니다.
3. 런타임 경로의 기존 결과와 새 결과를 로그로 비교합니다. 차량 식별, 신호 신선도, 실패 시 기존 동작, 캐시·스키마 호환성, 전환 시 상태를 검증합니다. 읽기 전용 결과를 제어 적격성의 증거로 확대하지 않습니다.
4. 제품 변경이 필요하면 새 불변 패치 버전을 개발 series에 등록하고 전체 재생과 제품 트리 일치, 단위·통합·안전 회귀 및 요구되는 빌드를 확인합니다. 차량별 영향이 있는 변경은 별도 벤치·실차 검증과 명시적 승인 전 안정 채널에 편입하지 않습니다. 기존 안정 series는 그대로 유지합니다.

검토 중 원격 쓰기, 배포, 빌드, 실기기 시험은 수행하지 않았습니다. 일반 CI 성공은 실차 안전 승인에 해당하지 않습니다.

## 관측 계약 2차 이관

- speed-observation@1.1.0은 기존 decode를 유지합니다. [현대 CAN FD](https://github.com/sunnypilot/opendbc/blob/1ed5c2331c72d832ad39affeb09ad2eb684f75f6/opendbc/dbc/generator/hyundai/hyundai_canfd.dbc#L411-L439) 0x1AA의 BYTE8(64|8 LE)은 읽기 전용 CLU_SPEED로도 조회합니다. 쓰기 가능한 별칭을 중복 정의하지 않습니다. 256가지 값과 CRC를 대조했으며 단위나 현재속도 의미는 확정하지 않았습니다. 구형 현대 CAN, Honda, MQB, Rivian 수신 레이아웃은 cluster.py에서 분리합니다. 표시 자격과 학습은 본체가 관리합니다.
- hyundai-lead-display@1.0.0은 [본체 #150](https://github.com/narupilot/narupilot/pull/150)의 SCC_CONTROL 비트 해석만 이관합니다. 공개 CAN 438,283개 중 3,001개 수신 프레임이 일치합니다. 필터·대상 전환·비교 프레임은 본체의 오프라인 처리에만 사용합니다. 실차 제어 영향은 미확인입니다.
- maneuver-linked-turn-signals@1.0.0은 [본체 #77](https://github.com/narupilot/narupilot/pull/77)의 물리 레버 입력 조건을 정규화합니다. 램프 유지 신호는 터치와 고정 조작을 구별할 수 없습니다. 실제 차종별 레버 매핑과 송신은 미지원이며 패치 단독으로 차량을 조작하지 않습니다.

## 현대 CAN FD Dev 표시 입력

[speed-observation 1.2.0](../narupilot/patches/versions/speed-observation/1.2.0.patch)은 24개 명시 플랫폼과 CAN FD 플래그, PT DBC, 안전 구성의 일치 여부를 확인하고 순정 CanBus의 E-CAN을 반환합니다. ALT_BUTTONS는 0x1CF 부재에서 추론하므로 0x1AA 수신 증거로 쓰지 않습니다. 0xA0·0x1AA의 길이와 CRC, 카운터 및 유효 범위를 검증합니다. 연속성·신선도는 본체 관측기가 검사합니다.

공개 CAN에서 DISTANCE_UNIT 비트와 무관하게 BYTE8을 km/h로 해석해 휠과 대조했습니다. 이 비트만으로 mph 원시 코드라고 추정하거나 이중 환산하지 않습니다. 표시 단위 변환은 본체 HUD에서 한 번 수행합니다. 계기 영상 대조는 미수행입니다. DBC 송신, CarState, 안전 코드에는 변경이 없습니다.

## 표시 관측 속도 범위

speed-observation@1.2.1은 휠 및 ESP 속도 관측 상한을 255 km/h로 확장합니다. Honda WHEEL_SPEEDS는 DBC의 250 km/h 명시 범위를 유지합니다. 8비트 계기 코드 0xFF는 계속 무효이며 휠 값의 상한 255 km/h와 별도로 판단합니다.

현대 CAN/FD는 14비트 × 0.03125 km/h, Honda는 15비트 × 0.01 km/h, MQB는 16비트 × 0.0075 km/h, Rivian ESP는 16비트 × 0.01 km/h를 읽습니다. 경계 초과, 휠 간 3 km/h 이상 편차, 기존 CRC 및 카운터 오류 검사를 유지합니다. 실제 계기 표시와 고속 주행의 정확성은 검증하지 않았습니다. 차량 제어·안전 및 Stable series는 변경하지 않습니다.
