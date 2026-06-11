# html-diff

> **Claude Code 용 PR diff 캔버스 플러그인.** GitHub PR 의 변경을 *읽기 전용 HTML 캔버스* 로 시각화 — 30초 요약 → 논리 레이어 walkthrough → 검토 포인트 → 리뷰 관제판. 처음 보는 사람(도메인 모름) 기준으로 작성된다.

**`/html-diff <PR번호 | PR URL>` 로 명시 호출**. ★ 자동 발동 X.

[![Version](https://img.shields.io/badge/version-0.1.0-2563eb)](https://github.com/yeonjun-cho/html-diff)
[![License](https://img.shields.io/badge/license-MIT-10b981)](LICENSE)

---

## 🎯 컨셉

코드리뷰의 1번 난제는 결함 발견이 아니라 **변경 이해(change understanding)** 다 (Bacchelli & Bird, ICSE'13). GitHub 의 raw diff 는 파일 알파벳 순 나열이라 "왜·어떤 순서로·어디가 위험한지"를 운반하지 못한다.

html-diff 는 PR 하나를 **이해 → 점검** 두 축의 캔버스로 변환한다:

- **이해**: 30초 요약(도메인 개념도) → 변경 그룹 → 설계 결정 → **레이어 walkthrough**(변경이 만들어진 순서로 챕터화 + 구문 하이라이팅 diff)
- **점검**: 검토 포인트(신호) → 계약 변화 → 배포/롤백 → **리뷰 관제판**(전체 파일 + GitHub diff 직링크 + 봤음 체크)

raw diff 전체는 GitHub 에 있다 — 캔버스는 핵심 hunk 만 주석과 함께 운반하고, 실코드 확인은 관제판 링크로 GitHub 에 보낸다.

---

## 🧱 캔버스 구성

| 구성 | 내용 | 패턴 근거 |
|---|---|---|
| 헤더(hero) | 결론형 한 줄 + 추적 링크 칩(JIRA·spec) + KPI + **리뷰 난이도 1~5** + 변경 구성 스택바 | CodeRabbit effort estimate |
| 🎯 30초 요약 | 도메인 모르는 사람 기준 — 뭐냐/어디냐/원칙 + **개념도**(이번 PR 하이라이트) | change understanding |
| 💡 의도 | 왜 이 변경 (diff 보다 먼저) | 리뷰 가이드 공통 |
| 🗂 변경 그룹 | 관련 변경 묶음 = 1행 + 평문 설명 + ± 막대 | CodeRabbit walkthrough |
| ⚖️ 설계 결정 | 왜 이 방식 + 기각된 대안 | Google eng-practices (design) |
| 🧭 레이어 따라 읽기 | **변경이 만들어진 순서**(스키마→로직→접점→테스트) 챕터. 각 챕터 = 요약 + 파일 + 대표 diff | 논리 레이어 / order-based reading |
| diff 카드 | 구문 하이라이팅(highlight.js) + GitHub 식 라인번호 거터 + hunk 헤더 | diff2html |
| ⚠️ 검토 포인트 | **신호만** — 판정은 리뷰어/리뷰 도구 몫 | — |
| 📜 계약 변화 / 🚀 배포·롤백 | 외부 약속이 바뀌는 지점 + 배포 전제 | breaking change 검출 관행 |
| 🔄 영향 | 의존/전파 mermaid (확대 모달) | — |
| 📖 용어 풀이 | 본문 약어·도메인어 **hover 즉시 커스텀 툴팁**(클릭 고정) + 용어집 패널 | — |
| 📋 리뷰 관제판 | 레이어별 전체 파일 + **GitHub diff 직링크**(`#diff-sha256`) + ⚠️/🔥(churn) 마커 + **봤음 체크**(localStorage·사이드바 진행률) | Reviewable / GitHub file tree |

디자인 = GitHub Primer 풍 토큰 (light/dark 토글). 외부 의존 = Pretendard · highlight.js · Mermaid CDN.

---

## 📦 설치

```text
/plugin marketplace add https://github.com/yeonjun-cho/html-diff
/plugin install html-diff@html-diff
```

확인:

```text
/plugin
```

요구 사항: `python3` (macOS/Linux 기본 설치) + `gh` (GitHub CLI, 로그인 상태).

---

## 🚀 쓰는 법

PR 이 있는 레포 디렉토리에서:

```text
/html-diff 144
/html-diff https://github.com/owner/repo/pull/144
```

### 결과 흐름

1. Claude 가 `gh` 로 PR diff·메타를 읽고 JSON spec 작성 (레이어 분해·검토 신호·용어집 — *모두 자율 판단*)
2. `render.py` 가 HTML 렌더 → `<CWD>/.claude-history/html-diff/<YYYY-MM-DD>-pr<N>-<slug>.html`
3. `.gitignore` 에 `.claude-history/` 가 없으면 자동 추가
4. 브라우저로 열어 — 점선 용어 hover = 풀이, 관제판 파일명 클릭 = GitHub 해당 파일 diff, 체크 = 점검 진행

---

## 📂 구조

```
html-diff/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
├── README.md
├── LICENSE
└── skills/
    └── html-diff/
        ├── SKILL.md             # 절차 + spec 스키마 + 작성 규칙
        └── scripts/
            ├── render.py        # JSON spec → HTML (Python 3.8+, stdlib only)
            └── template.html    # Primer 풍 scaffold (CSS + JS)
```

---

## 🧠 설계 원칙

| 원칙 | 적용 |
|---|---|
| Bundled scripts > generated code | render.py 가 결정성 boilerplate 담당. Claude 는 JSON spec 만 (~5x 압축) |
| Change understanding 우선 | 레이어 walkthrough = 변경이 만들어진 순서. 알파벳 파일 순 금지 |
| 신호 ≠ 판정 | 검토 포인트는 신호만 — 사람/리뷰 도구의 판정을 대체하지 않음 |
| 캔버스 = 이해, GitHub = 검증 | 핵심 hunk 만 운반, 전수 점검은 관제판 직링크로 GitHub 에 위임 |
| 처음 보는 사람 기준 | 30초 요약 의무 + glossary 에 없는 약어 본문 사용 금지 |
| Self-contained HTML | 외부 의존 = Pretendard·highlight.js·Mermaid CDN 만 |

---

## 📝 라이선스

MIT
