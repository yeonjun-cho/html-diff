---
name: html-diff
description: GitHub PR 의 diff 를 읽기 전용 HTML 캔버스로 시각화. `/html-diff <PR번호 | PR URL>` 명시 호출 시 동작. Claude 가 diff 를 읽고 JSON spec 작성 → `scripts/render.py` 가 HTML 렌더 → `<CWD>/.claude-history/html-diff/` 저장 + SendUserFile 전달. 구성 = 30초 요약(도메인 모르는 사람 기준) · 변경 그룹 · 논리 레이어 walkthrough(구문 하이라이팅 diff) · 설계 결정 · 검토 포인트(신호) · 계약 변화 · 배포/롤백 · 용어 툴팁 · 리뷰 관제판(GitHub 직링크+봤음 체크). ★ 자동 발동 X — 명시 호출만.
argument-hint: <PR번호 또는 PR URL>
---

# /html-diff

GitHub PR 의 변경을 **한눈에 이해하고 전수 점검**하는 읽기 전용 HTML 캔버스 생성.
처음 보는 사람(도메인 모름) 기준으로 작성한다 — 작성자에게 자명한 것일수록 풀어쓴다.

**Claude = JSON spec 만 작성, HTML 은 render.py 가 렌더** (직접 HTML 생성 금지 — 토큰 절감 + 디자인 결정성).

호출 인자: `$ARGUMENTS` — PR 번호(현 레포) 또는 PR URL. 비어있으면 사용자에게 묻는다.

---

## 1. 동작 (6 step)

1. **PR 식별** — 번호만 오면 CWD 레포 기준, URL 이면 `--repo <owner/repo>` 추출
2. **데이터 수집**
   ```bash
   gh pr view <N> --json title,body,url,headRefName,baseRefName,additions,deletions,changedFiles,commits,author
   gh api repos/<owner>/<repo>/pulls/<N>/files --paginate   # status·±·patch(hunk)
   ```
3. **churn 측정** (수정 M 파일만) — 로컬 git 우선, 실패 시 생략:
   ```bash
   git log --since="90 days ago" --oneline -- <path> | wc -l
   ```
4. **spec.json 작성** (§2 스키마 + §3 규칙) — `/tmp/html-diff-spec-<N>.json`
5. **렌더**
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/skills/html-diff/scripts/render.py" \
     --input /tmp/html-diff-spec-<N>.json \
     --output "<CWD>/.claude-history/html-diff/<YYYY-MM-DD>-pr<N>-<topic-slug>.html"
   ```
   - `CLAUDE_PLUGIN_ROOT` = Claude Code 가 export 한 env. 없으면 `~/.claude/plugins/cache/html-diff/html-diff/<version>/` 사용
   - `.gitignore` 에 `.claude-history/` 가 없으면 render.py 가 **자동 추가** (git repo 아니면 skip) — 별도 작업 X
   - 검증: 출력에 `{{...}}` placeholder 잔재가 없어야 한다 (`grep -o '{{[A-Z_]*}}'`)
6. **SendUserFile** + 짧은 채팅 응답 (§4)

---

## 2. JSON spec 스키마

```json
{
  "topic": "<PR 제목>",
  "h1": "<이 PR 이 무엇을 바꾸는지 — 결론형 한 줄>",
  "intent": "<왜 이 변경인가 1~2문장. PR 본문 기반. <strong>/<code> 허용>",
  "pr_url": "<PR url 그대로>",
  "base": "<baseRefName>", "branch": "<headRefName>",
  "commits": <n>, "author": "<login>", "date": "<YYYY-MM-DD>",

  "links": [{"label": "<JIRA·spec·설계문서>", "url": "<있으면>"}],

  "overview": {
    "what": "<이 기능/도메인이 뭔지 — 모르는 사람 기준 평어 1~2문장>",
    "where": "<이번 PR 이 그 중 어디인지>",
    "keys": ["<꼭 알아야 할 원칙 2~4개>"],
    "mermaid": "<도메인 흐름 개념도 — 이번 PR 부분을 style 로 하이라이트, 후속은 점선·⏳>"
  },

  "effort": {"score": <1~5>, "reason": "<근거 — 어디에 시간이 들지>"},
  "summary": {"files_changed": <n>, "additions": <n>, "deletions": <n>, "commits": <n>,
              "test_files": <n — 없으면 생략>,
              "composition": [{"type": "feature|refactor|fix|test|docs|config", "pct": <합≈100>}]},

  "groups": [{"title": "<관련 변경 묶음>", "files_count": <n>, "additions": <n>, "deletions": <n>,
              "desc": "<무엇이 바뀌었나 평문 한 줄>"}],

  "decisions": [{"title": "<결정 한 줄>", "body": "<내용·이유>",
                 "alternative": "<검토된 대안 + 기각 사유 — 있으면>"}],

  "layers": [{"no": 1, "title": "<레이어 — 변경이 만들어진 순서>", "nav_label": "<목차용>",
              "files_count": <n>, "additions": <n>, "deletions": <n>,
              "summary": "<이 레이어가 하는 일 + 읽을 때 알아야 할 것 1~3문장>",
              "files": ["<짧은 이름>"],
              "diffs": [{"file": "<전체 경로>", "additions": <n>, "deletions": <n>,
                         "why": "<왜 이렇게 1~2문장>", "lang": "<kotlin|sql|...>",
                         "hunk": "<patch 에서 @@ 헤더 포함 그대로 발췌 — 핵심만>"}]}],

  "risks": [{"level": "low|mid|high", "title": "<신호>", "detail": "<왜 확인 필요>", "files": ["<경로>"]}],

  "contracts": [{"kind": "api|schema|data|dependency|port", "breaking": false,
                 "change": "<무엇이 바뀌나>", "impact": "<하류 영향>"}],

  "deployment": {"prerequisites": ["<배포 전제>"], "rollback": "<롤백 방법 + 주의>"},

  "impact": {"mermaid": "<변경 모듈 의존·전파 flowchart — 단순하면 키 생략>"},

  "glossary": [{"term": "<본문에 등장하는 약어·도메인어>", "desc": "<모르는 사람용 한 줄 풀이>"}],

  "files": [{"path": "<전체 경로>", "status": "A|M|D|R", "additions": <n>, "deletions": <n>,
             "layer": <소속 레이어 no>, "note": "<요지 — 핵심 파일만>", "churn": <90일 변경 수 — M 파일만>}]
}
```

## 3. 작성 규칙 (★ 의무)

| 규칙 | 내용 |
|---|---|
| 사실만 | diff·PR 본문에 실제로 보이는 것만. 추측 단정 금지. 숫자·status 는 API 값 그대로 |
| **overview 의무** | 캔버스의 첫인상 — 도메인 모르는 사람이 30초에 잡히게. 개념도 mermaid 에서 이번 PR 부분 하이라이트 |
| **layers = 본문 중심** | 변경이 **만들어진 순서**(스키마→로직→접점→테스트)로 2~6개. 알파벳·디렉토리 순 금지. 모든 파일이 정확히 한 레이어 소속(`files[].layer` 일치) |
| **레이어당 hunk 1개 이상** | 동형 반복·테스트 레이어도 대표 1개. `hunk` 는 patch 의 `@@` 헤더 포함 그대로 발췌(라인번호 정확). 레이어당 1~2개, 전체 4~8개 |
| **glossary 충실** | 본문(summary·why·detail)에 쓴 약어·티켓번호·도메인어·기술용어를 빠짐없이. 렌더 후 본문에서 자동 매칭되어 hover 툴팁이 된다 — **glossary 에 없는 약어를 본문에 쓰지 말 것** |
| risks = 신호만 | 판정·단정 금지 ("확인 신호" 톤). 별도 리뷰 도구/사람의 몫을 빼앗지 않는다 |
| decisions | PR 본문의 설계 결정 운반 + diff 에서 읽히는 결정. 가능하면 `alternative`(기각된 대안)도 |
| contracts | 외부/하류에 약속이 바뀌는 지점만 — 없으면 "변화 없음" 1행이 아니라 키 생략 |
| churn | 로컬 `git log` 90일 — M 파일만. ≥5 면 렌더러가 🔥 hotspot 표시 |
| 문서(.md) PR 적응 | 레이어 = 결정 변경→영향 문서→하류 spec / risks = SSOT·끊긴 참조·확정경계 신호 / lang = markdown |
| 한국어 | 전체 한국어. 영어는 코드 심볼·고유명사만 |

## 4. 채팅 응답 template

```
PR diff HTML 캔버스 생성 완료.

| | |
|---|---|
| 파일 | `<output path>` |
| PR | <owner/repo>#<N> |
| 구성 | 레이어 <N>개 · 검토 포인트 <N>건 · 관제판 <N>파일 |

브라우저로 열어 확인 — 점선 용어 hover = 풀이, 관제판 파일명 클릭 = GitHub diff.
```

## 5. invariant

| 항목 | 의무 |
|---|---|
| HTML 생성 | render.py 만 사용 — Claude 직접 생성 X |
| 출력 경로 | `<CWD>/.claude-history/html-diff/<YYYY-MM-DD>-pr<N>-<slug>.html` 절대경로 |
| .gitignore | render.py 가 자동 처리 — 중복 작업 X |
| 렌더 검증 | placeholder 잔재 0 확인 후 전달 |
| 독립성 | 다른 리뷰 봇/코멘트 결과에 의존하지 않는다 — diff 자체를 읽는다 |
| spec 보존 | spec.json 은 /tmp 에 — 산출물 아님 |
