# KNUE PICK

한국교원대학교 주변에서 식사할 곳이나 카페를 찾을 때, 교직원이 자주 이용한 곳을 [지도와 목록](https://kadragon.github.io/knue-pic/)에서 살펴볼 수 있습니다. 한국교원대학교 업무추진비 공개자료에 나온 이용 횟수를 집계하므로 맛이나 만족도를 나타내는 순위는 아닙니다.

- 기간과 업종을 고르면 자주 찾은 곳을 순위로 보여 줍니다. 이름·분류·주소로 검색할 때는 전체 기간에서 찾습니다.
- 장소를 선택하면 이용 횟수와 최근 이용일을 확인하고 상세 화면 주소를 공유할 수 있습니다.
- 즐겨찾기는 현재 브라우저에만 저장됩니다. 브라우저 데이터를 지우면 즐겨찾기도 사라집니다.

## 로컬에서 실행하기

Node.js 22 최신 패치 버전과 npm을 준비합니다. 웹 앱은 저장소에 있는 [장소 데이터](data/places.json)를 읽으므로 별도 서버나 수집 작업이 필요 없습니다.

```sh
npm ci
npm run dev
```

[로컬 화면](http://localhost:5173/knue-pic/)에서 목록과 검색은 키 없이도 쓸 수 있습니다. 지도를 보려면 루트의 `.env.local`에 `VITE_NAVER_MAP_CLIENT_ID`를 설정하고 개발 서버를 다시 시작하세요. 브라우저에 공개되는 Naver Maps Client ID만 사용합니다.

## 검사와 빌드

```sh
npm run lint
npm run typecheck
npm test
npm run build
```

수집기와 공개 데이터를 검사하려면 Python 3.11 가상 환경에서 다음 명령을 실행합니다.

```sh
python3 -m pip install -r collector/requirements-dev.txt
python3 -m pytest collector
python3 -m collector.validate data/places.json
```

## 데이터 갱신과 배포

- [src/](src/)에서 화면을 구성하고 브라우저에서 기간별 통계를 계산합니다.
- [collector/](collector/)로 매달 데이터를 갱신합니다. [검토 목록](review_candidates.csv)에서 승인한 장소만 공개합니다. 장소 후보 검색에 쓰는 `NAVER_SEARCH_CLIENT_ID`와 `NAVER_SEARCH_CLIENT_SECRET`은 로컬 수집용입니다.
- [GitHub Actions](.github/workflows/ci.yml)는 `main`에 변경 사항이 올라오면 검사와 데이터 검증을 거쳐 빌드 결과를 GitHub Pages에 배포합니다. 지도용 `VITE_NAVER_MAP_CLIENT_ID`는 저장소의 Actions 변수로 설정합니다.

자세한 갱신 절차와 지도 키 설정은 [운영 가이드](docs/runbook.md)를 참고하세요.
