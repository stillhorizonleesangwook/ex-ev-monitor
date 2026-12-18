# EX-EV Monitor v1.1

고속도로 전기차 충전시설 관리용 시범 웹사이트. 실제 데이터 미연결과 가상 시범 데이터를 구분합니다.

## API 검토 (2026-12-18)
- [15119741](https://www.data.go.kr/data/15119741/fileData.do): CSV 위치·설치·운영 기준정보. 수시/1회성, 현재 사용 상태 미제공.
- [15156662](https://www.data.go.kr/data/15156662/openapi.do): pbnstFstChrgrChgcpcyInfo. 공공급속 충전기 위치·용량 등 조회. 실시간 갱신으로 분류되지만 공개 명세에 현재 충전 상태 코드가 명시되지 않으므로 상태 판정에 사용하지 않음.
- [15076352](https://www.data.go.kr/data/15076352/openapi.do): 한국환경공단 EvCharger. getChargerInfo에서 설치 및 상태 스냅샷, getChargerStatus에서 최근 1~10분 변경 상태 제공. 이 버전은 getChargerInfo를 사용함.

## 운영 시작
1. 공공데이터포털에서 API 15076352 활용 승인을 확인합니다. 노출된 키는 폐기/재발급합니다.
2. Settings > Secrets and variables > Actions > New repository secret. 이름 EV_API_KEY, 값은 신규 일반 인증키(Decoding). 소스나 채팅에 입력하지 않습니다.
3. Settings > Pages > Build and deployment > Source: GitHub Actions.
4. Actions > EX-EV Monitor · Pages > Run workflow (main). 실행 로그에서 수집 성공/실패 확인.
5. 사이트에서 수집시각, 수집 범위, 실제 데이터 표시 여부를 확인합니다.

6시간 간격(UTC 00:17, 06:17, 12:17, 18:17; KST 09:17, 15:17, 21:17, 03:17) 수집을 시도합니다. GitHub Actions 일정은 지연될 수 있습니다. 인증키 누락 또는 수집 실패 시 v1.1 배포를 중단하여 마지막 성공 배포를 유지합니다. 자동 실행 내역에서 오류를 확인합니다. 가상 데이터는 직접 선택한 경우에만 표시됩니다.
실제 운영 전 공사 휴게소 기준정보(15164202)와 충전소/충전기 ID 매칭이 필요합니다. '휴게소' 명칭 기반 후보는 누락 및 타 기관 혼입 가능성이 있으며, 전체 도로공사 관리 충전기 수로 해석할 수 없습니다. 상태는 수집 시점 스냅샷이며 주차면 점유 및 실시간 이용 가능을 보장하지 않습니다. 야간/시간대별 가동률, 장애 이력, 통합 지도, 노선/본부 분석은 후속 개발입니다.

출처: 한국환경공단, 공공데이터포털.

## v1.1 변경
XML/JSON 중첩·평면 구조와 단일 item 처리, 네임스페이스, 누락 필드 검증, 서버 페이지 크기 조정, 안전 진단 로그 추가. VERIFIED_SNAPSHOT 로그에서 실제 수집 건수 및 상태별 집계를 검증합니다.
