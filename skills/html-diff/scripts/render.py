#!/usr/bin/env python3
"""PR diff HTML 캔버스 렌더러 v2.

사용법:
    python3 render.py --output <path> < spec.json
    python3 render.py --input <spec.json> --output <path>

JSON spec(PR diff 요약) → 읽기 전용 HTML 캔버스. template.html 의 placeholder 치환.

본문 구성 (CodeRabbit walkthrough + 논리 레이어 패턴):
- header                — h1 + meta + review effort(1~5)
- 💡 의도               — 왜 이 변경
- 📋 변경 요약          — KPI (files/±/commits/tests)
- 🗂 변경 그룹          — 관련 변경 묶음 = 1행 + 평문 설명 테이블
- 레이어 walkthrough    — 작성자가 만든 순서(스키마→로직→접점→테스트) 챕터.
                          각 챕터 = 요약 + 파일 칩 + GitHub식 diff(구문 하이라이팅 + 라인번호 거터)
- ⚠️ 검토 포인트        — 신호만 (판정은 리뷰 도구 몫)
- 🔄 영향               — 의존/전파 mermaid
- 부록: 전체 파일       — 접힌 트리 + per-file "봤음" 체크(localStorage)

Python 3.8+ stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from html import escape as html_escape
from pathlib import Path

TEMPLATE_NAME = "template.html"
MERMAID_CDN = (
    '<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>'
)
# highlight.js — diff 코드 라인 구문 하이라이팅 (light/dark 테마는 JS 가 토글)
HLJS_ASSETS = (
    '<link id="hljs-light" rel="stylesheet" href="https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11/build/styles/github.min.css">\n'
    '  <link id="hljs-dark" rel="stylesheet" href="https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11/build/styles/github-dark.min.css" disabled>\n'
    '  <script src="https://cdn.jsdelivr.net/gh/highlightjs/cdn-release@11/build/highlight.min.js"></script>'
)

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")

# 변경 구성 type → 색 (hero 스택바)
COMP_COLORS = {
    "feature": "#0969da", "feat": "#0969da",
    "refactor": "#8250df",
    "fix": "#cf222e", "bugfix": "#cf222e",
    "test": "#1a7f37", "tests": "#1a7f37",
    "docs": "#59636e", "doc": "#59636e",
    "config": "#9a6700", "chore": "#9a6700", "build": "#9a6700",
    "perf": "#0e7490", "ci": "#0e7490", "style": "#bf3989",
}
COMP_DEFAULT = "#8b949e"


def esc(s):
    if s is None:
        return ""
    return html_escape(str(s), quote=True)


def _to_list(val):
    if val is None:
        return []
    if isinstance(val, list):
        return [x for x in val if x]
    return [val] if val else []


def _status_meta(status):
    if not status:
        return "st-m", "M"
    s = str(status).strip().lower()
    if s.startswith("a"):
        return "st-a", "A"
    if s.startswith("d") and not s.startswith("de"):  # deleted/removed
        return "st-d", "D"
    if s.startswith("rem"):
        return "st-d", "D"
    if s.startswith("r"):
        return "st-r", "R"
    return "st-m", "M"


def _sig_class(level):
    if not level:
        return "sig-mid"
    s = str(level).strip().lower()
    if s.startswith("l"):
        return "sig-low"
    if s.startswith("h"):
        return "sig-high"
    return "sig-mid"


def _pm(add, dele):
    """+N / -N HTML 조각."""
    return f'<span class="a">+{add or 0}</span> <span class="d">-{dele or 0}</span>'


# ---------- sidebar ----------


def render_sidebar(data):
    items = []
    if data.get("overview"):
        items.append('    <li><a href="#overview">🎯 30초 요약</a></li>')
    if data.get("groups"):
        items.append('    <li><a href="#groups">🗂 변경 그룹</a></li>')
    layers = data.get("layers") or []
    if layers:
        items.append('    <li><a href="#layers">🧭 레이어 따라 읽기</a></li>')
        for i, ly in enumerate(layers, 1):
            no = ly.get("no", i)
            title = esc(ly.get("nav_label") or ly.get("title", f"레이어 {no}"))
            items.append(
                f'    <li><a class="lyr" href="#layer-{no}"><span class="no">{no}</span> {title}</a></li>'
            )
    if data.get("decisions"):
        items.insert(
            1 if data.get("groups") else 0,
            '    <li><a href="#decisions">⚖️ 설계 결정</a></li>',
        )
    if data.get("risks"):
        items.append('    <li><a href="#risks">⚠️ 검토 포인트</a></li>')
    if data.get("contracts"):
        items.append('    <li><a href="#contracts">📜 계약 변화</a></li>')
    if (data.get("deployment") or {}).get("prerequisites") or (data.get("deployment") or {}).get("rollback"):
        items.append('    <li><a href="#deployment">🚀 배포·롤백</a></li>')
    if (data.get("impact") or {}).get("mermaid"):
        items.append('    <li><a href="#impact">🔄 영향</a></li>')
    if data.get("files"):
        items.append('    <li><a href="#appendix">📋 리뷰 관제판</a></li>')
    return "\n".join(items)


# ---------- header ----------


def render_effort(data):
    effort = data.get("effort") or {}
    score = effort.get("score")
    if score is None:
        return ""
    try:
        score = max(1, min(5, int(score)))
    except (TypeError, ValueError):
        return ""
    dots = "".join(
        f'<span class="dot{" on" if i < score else ""}"></span>' for i in range(5)
    )
    reason = effort.get("reason")
    reason_html = f'<span class="why">{esc(reason)}</span>' if reason else ""
    return (
        f'<div class="effort lv{score}">\n'
        f'    <span class="dots">{dots}</span>\n'
        f'    <span class="lbl">리뷰 난이도 {score}/5</span>\n'
        f"    {reason_html}\n"
        "  </div>"
    )


def render_hero_stats(data):
    """hero 하단 — KPI 타일 + effort 카드 + 변경 구성 스택바."""
    s = data.get("summary") or {}
    parts = []

    kpis = []

    def kpi(num, lbl, cls=""):
        c = f' class="num {cls}"' if cls else ' class="num"'
        return (
            f'    <div class="kpi"><span{c}>{esc(num)}</span>'
            f'<span class="lbl">{esc(lbl)}</span></div>'
        )

    if s.get("files_changed") is not None:
        kpis.append(kpi(s["files_changed"], "files"))
    if s.get("additions") is not None:
        kpis.append(kpi(f"+{s['additions']}", "additions", "add"))
    if s.get("deletions") is not None:
        kpis.append(kpi(f"-{s['deletions']}", "deletions", "del"))
    if s.get("commits") is not None:
        kpis.append(kpi(s["commits"], "commits"))
    if s.get("test_files") is not None:
        kpis.append(kpi(s["test_files"], "test files"))
    if kpis:
        parts.append('  <div class="kpi-strip">\n' + "\n".join(kpis) + "\n  </div>")

    effort_html = render_effort(data)
    if effort_html:
        parts.append("  " + effort_html)

    comp = s.get("composition") or []
    if comp:
        segs, legends = [], []
        for c in comp:
            ctype = str(c.get("type", "")).strip()
            pct = c.get("pct", 0)
            color = COMP_COLORS.get(ctype.lower(), COMP_DEFAULT)
            segs.append(f'<span style="width:{pct}%;background:{color}"></span>')
            legends.append(
                f'      <span><span class="dot" style="background:{color}"></span>'
                f"{esc(ctype)} {esc(pct)}%</span>"
            )
        parts.append(
            '  <div class="comp">\n'
            '    <div class="comp-bar">' + "".join(segs) + "</div>\n"
            '    <div class="comp-legend">\n' + "\n".join(legends) + "\n    </div>\n  </div>"
        )

    return "\n".join(parts)


def render_overview(data):
    """🎯 30초 요약 — 도메인 모르는 사람이 처음 읽는 곳 (what/where/keys/개념도)."""
    ov = data.get("overview") or {}
    if not ov:
        return ""
    parts = []
    if ov.get("what"):
        parts.append(f'    <p class="ov-what">{ov["what"]}</p>')
    if ov.get("where"):
        parts.append(f'    <p class="ov-where">{ov["where"]}</p>')
    keys = _to_list(ov.get("keys"))
    if keys:
        items = "\n".join(f"      <li>{k}</li>" for k in keys)
        parts.append(f'    <ul class="ov-keys">\n{items}\n    </ul>')
    if ov.get("mermaid"):
        parts.append(
            '    <div class="flow-wrap ov-flow">\n'
            f'      <div class="mermaid">{ov["mermaid"]}</div>\n'
            "    </div>"
        )
    return (
        '<section class="panel ov" id="overview">\n'
        '  <div class="panel-head">🎯 30초 요약 — 이 PR 이 뭐냐면</div>\n'
        '  <div class="panel-body">\n' + "\n".join(parts) + "\n  </div>\n"
        "</section>"
    )


def render_glossary_panel(data):
    """📖 용어·참조 풀이 — 접힘 패널. 본문 자동 툴팁은 JS 가 처리."""
    gl = data.get("glossary") or []
    if not gl:
        return ""
    rows = "\n".join(
        f'    <div class="gl-row"><span class="gl-term">{esc(g.get("term", ""))}</span>'
        f'<span class="gl-desc">{g.get("desc", "")}</span></div>'
        for g in gl
    )
    return (
        '<details class="panel gl-panel" id="glossary">\n'
        f'  <summary class="panel-head">📖 용어·참조 풀이 <span class="count">{len(gl)}</span>'
        '<span class="gl-hint">본문의 점선 단어에 마우스를 올려도 보입니다</span></summary>\n'
        f'  <div class="panel-body gl-list">\n{rows}\n  </div>\n'
        "</details>"
    )


def render_links(data):
    """hero — 추적 링크 칩 (티켓·spec·설계 문서)."""
    links = data.get("links") or []
    if not links:
        return ""
    chips = []
    for l in links:
        label, url = l.get("label", ""), l.get("url")
        if url:
            chips.append(
                f'    <a class="link-chip" href="{esc(url)}" target="_blank" rel="noopener">🔗 {esc(label)}</a>'
            )
        else:
            chips.append(f'    <span class="link-chip plain">📄 {esc(label)}</span>')
    return '  <div class="link-strip">\n' + "\n".join(chips) + "\n  </div>"


PR_URL_RE = re.compile(r"github\.com/([^/]+/[^/]+)/pull/(\d+)")


def render_meta(data):
    parts = []
    pr_url = data.get("pr_url")
    if pr_url:
        m = PR_URL_RE.search(str(pr_url))
        label = data.get("pr_label") or (f"{m.group(1)}#{m.group(2)}" if m else "PR 링크")
        parts.append(
            f'<a class="pr-link" href="{esc(pr_url)}" target="_blank" rel="noopener">'
            f"{esc(label)} ↗</a>"
        )
    base, branch = data.get("base"), data.get("branch")
    if base and branch:
        parts.append(f"<span><code>{esc(base)}</code> ← <code>{esc(branch)}</code></span>")
    elif branch:
        parts.append(f"<span><code>{esc(branch)}</code></span>")
    if data.get("commits") is not None:
        parts.append(f"<span>{esc(data['commits'])} commits</span>")
    if data.get("author"):
        parts.append(f"<span>{esc(data['author'])}</span>")
    if data.get("date"):
        parts.append(f"<span>{esc(data['date'])}</span>")
    return " ".join(parts)


# ---------- sections ----------


def render_intent(data):
    intent = data.get("intent")
    if not intent:
        return ""
    return (
        '<div class="callout" id="intent">\n'
        '  <span class="ico">💡</span>\n'
        f"  <p><strong>왜 이 변경</strong> — {intent}</p>\n"
        "</div>"
    )


def render_groups(data):
    """🗂 변경 그룹 — 관련 변경 묶음 = 1행 + 평문 설명 (CodeRabbit walkthrough 패턴)."""
    groups = data.get("groups") or []
    if not groups:
        return ""
    max_total = max(
        ((g.get("additions") or 0) + (g.get("deletions") or 0)) for g in groups
    ) or 1
    rows = []
    for g in groups:
        title = esc(g.get("title", ""))
        fc = g.get("files_count")
        fc_html = f"{fc}개" if fc is not None else ""
        add, dele = g.get("additions") or 0, g.get("deletions") or 0
        pm = _pm(add, dele)
        total = add + dele
        bar = ""
        if total:
            w = max(8, round((total / max_total) ** 0.5 * 100))
            aw = round(add / total * w)
            dw = w - aw
            bar = (
                '<span class="gbar">'
                + (f'<i class="ga" style="width:{aw}%"></i>' if aw else "")
                + (f'<i class="gd" style="width:{dw}%"></i>' if dw else "")
                + "</span>"
            )
        desc = g.get("desc", "")
        rows.append(
            "    <tr>"
            f'<td class="g-title">{title}</td>'
            f'<td class="g-files">{fc_html}</td>'
            f'<td class="g-pm">{pm}</td>'
            f"<td>{bar}</td>"
            f'<td class="g-desc">{desc}</td>'
            "</tr>"
        )
    return (
        '<section class="panel" id="groups">\n'
        f'  <div class="panel-head">🗂 변경 그룹 <span class="count">{len(groups)}</span></div>\n'
        '  <table class="groups">\n'
        "    <thead><tr><th>묶음</th><th>파일</th><th>±</th><th></th><th>무엇이 바뀌었나</th></tr></thead>\n"
        "    <tbody>\n" + "\n".join(rows) + "\n    </tbody>\n"
        "  </table>\n"
        "</section>"
    )


# ---------- diff (GitHub식 테이블) ----------


def _render_hunk_table(hunk_text, lang):
    """unified hunk 텍스트 → 라인번호 거터 + 구문 하이라이팅 대상 코드 테이블."""
    rows = []
    old_no = new_no = None
    lang_cls = f"language-{esc(lang)}" if lang else "language-plaintext"
    for raw in str(hunk_text).split("\n"):
        m = HUNK_RE.match(raw)
        if m:
            old_no, new_no = int(m.group(1)), int(m.group(2))
            rows.append(
                f'      <tr class="hunk"><td colspan="3">{esc(raw)}</td></tr>'
            )
            continue
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            cls, sign, content = "add", "+", raw[1:]
            lo = ""
            ln = new_no if new_no is not None else ""
            if new_no is not None:
                new_no += 1
        elif raw.startswith("-"):
            cls, sign, content = "del", "-", raw[1:]
            lo = old_no if old_no is not None else ""
            ln = ""
            if old_no is not None:
                old_no += 1
        else:
            cls, sign = "ctx", " "
            content = raw[1:] if raw.startswith(" ") else raw
            lo = old_no if old_no is not None else ""
            ln = new_no if new_no is not None else ""
            if old_no is not None:
                old_no += 1
            if new_no is not None:
                new_no += 1
        rows.append(
            f'      <tr class="{cls}">'
            f'<td class="ln">{lo}</td><td class="ln">{ln}</td>'
            f'<td class="code"><span class="sign">{sign}</span>'
            f'<code class="{lang_cls}">{esc(content)}</code></td></tr>'
        )
    return (
        '    <div class="diff-body">\n'
        '      <table class="dt"><tbody>\n'
        + "\n".join(rows)
        + "\n      </tbody></table>\n    </div>"
    )


def render_diff_card(d):
    file = d.get("file", "")
    why = d.get("why")
    add, dele = d.get("additions"), d.get("deletions")
    pm_html = (
        f'<span class="pm">{_pm(add, dele)}</span>'
        if (add is not None or dele is not None)
        else ""
    )
    head = (
        '    <div class="diff-head">\n'
        f'      <span class="fname">{esc(file)}</span>\n'
        f"      {pm_html}\n"
        "    </div>"
    )
    why_html = f'\n    <div class="diff-why">{why}</div>' if why else ""
    hunk_html = ""
    if d.get("hunk"):
        hunk_html = "\n" + _render_hunk_table(d["hunk"], d.get("lang"))
    return f'  <div class="diff">\n{head}{why_html}{hunk_html}\n  </div>'


# ---------- layers ----------


def render_layers(data):
    """🧭 레이어 walkthrough — 작성자가 만든 순서대로 챕터."""
    layers = data.get("layers") or []
    if not layers:
        return ""
    blocks = []
    for i, ly in enumerate(layers, 1):
        no = ly.get("no", i)
        title = esc(ly.get("title", f"레이어 {no}"))
        summary = ly.get("summary")
        files = _to_list(ly.get("files"))
        diffs = ly.get("diffs") or []

        meta_bits = []
        fc = ly.get("files_count")
        if fc is None:
            fc = len(files) if files else None
        if fc is not None:
            meta_bits.append(f"{fc} files")
        if ly.get("additions") is not None or ly.get("deletions") is not None:
            meta_bits.append(
                f'<span class="pm">{_pm(ly.get("additions"), ly.get("deletions"))}</span>'
            )
        meta_html = (
            f' <span class="layer-meta">{" · ".join(meta_bits)}</span>'
            if meta_bits
            else ""
        )
        parts = [
            f'<section class="layer" id="layer-{no}">',
            f'  <span class="layer-no">{no}</span>',
            f'  <h3 class="layer-title">{title}{meta_html}</h3>',
        ]
        if summary:
            parts.append(f'  <p class="layer-summary">{summary}</p>')
        if files:
            chips = "".join(f'<span class="fchip">{esc(f)}</span>' for f in files)
            parts.append(f'  <div class="layer-files">{chips}</div>')
        for d in diffs:
            parts.append(render_diff_card(d))
        parts.append("</section>")
        blocks.append("\n".join(parts))

    return (
        '<div class="layers-wrap" id="layers">\n'
        '  <h2 class="layers-head">🧭 레이어 따라 읽기</h2>\n'
        '  <p class="layers-sub">변경이 만들어진 순서대로 — 각 레이어를 이해한 뒤 다음으로.</p>\n'
        + "\n\n".join(blocks)
        + "\n</div>"
    )


# ---------- risks / impact / appendix ----------


def render_decisions(data):
    """⚖️ 주요 설계 결정 — 왜 이 방식인지(검토된 대안 포함). 레이어 읽기 전 프레임."""
    decisions = data.get("decisions") or []
    if not decisions:
        return ""
    rows = []
    for i, d in enumerate(decisions, 1):
        title = esc(d.get("title", ""))
        body = d.get("body", "")
        alt = d.get("alternative")
        alt_html = (
            f'\n      <p class="dec-alt">↩︎ 검토된 대안 — {alt}</p>' if alt else ""
        )
        rows.append(
            f'    <div class="dec">\n'
            f'      <span class="dec-no">{i}</span>\n'
            f'      <div class="dec-body"><p class="dec-title">{title}</p>\n'
            f"      <p>{body}</p>{alt_html}</div>\n"
            "    </div>"
        )
    return (
        '<section class="panel" id="decisions">\n'
        f'  <div class="panel-head">⚖️ 주요 설계 결정 <span class="count">{len(decisions)}</span></div>\n'
        '  <div class="panel-body dec-list">\n' + "\n".join(rows) + "\n  </div>\n"
        "</section>"
    )


CONTRACT_KIND = {
    "api": ("API", "sig-mid"),
    "schema": ("스키마", "sig-mid"),
    "data": ("데이터 규약", "sig-mid"),
    "dependency": ("의존성", "sig-low"),
    "port": ("내부 계약", "sig-low"),
}


def render_contracts(data):
    """📜 계약 변화 — 이 PR 이 외부/하류에 약속을 바꾸는 지점."""
    contracts = data.get("contracts") or []
    if not contracts:
        return ""
    rows = []
    for c in contracts:
        kind_key = str(c.get("kind", "")).lower()
        kind_label, kind_cls = CONTRACT_KIND.get(kind_key, (c.get("kind", ""), "sig-low"))
        breaking = c.get("breaking")
        br_html = (
            '<span class="sig sig-high">breaking</span>'
            if breaking
            else '<span class="sig sig-low">호환</span>'
        )
        change = c.get("change", "")
        impact = c.get("impact")
        impact_html = f'<div class="r-detail">{impact}</div>' if impact else ""
        rows.append(
            "    <tr>"
            f'<td><span class="sig {kind_cls}">{esc(kind_label)}</span></td>'
            f'<td><div class="r-title">{change}</div>{impact_html}</td>'
            f"<td>{br_html}</td>"
            "</tr>"
        )
    return (
        '<section class="panel" id="contracts">\n'
        f'  <div class="panel-head">📜 계약 변화 <span class="count">{len(contracts)}</span></div>\n'
        '  <table class="risk">\n'
        "    <thead><tr><th>종류</th><th>무엇이 바뀌나</th><th>호환성</th></tr></thead>\n"
        "    <tbody>\n" + "\n".join(rows) + "\n    </tbody>\n  </table>\n"
        "</section>"
    )


def render_deployment(data):
    """🚀 배포 전제·롤백 — 머지 후 행동 계약."""
    dep = data.get("deployment") or {}
    prereqs = _to_list(dep.get("prerequisites"))
    rollback = dep.get("rollback")
    if not prereqs and not rollback:
        return ""
    parts = []
    if prereqs:
        items = "\n".join(f"      <li>{p}</li>" for p in prereqs)
        parts.append(
            '    <div class="dep-block"><p class="dep-label">배포 전제</p>\n'
            f'    <ol class="dep-list">\n{items}\n    </ol></div>'
        )
    if rollback:
        parts.append(
            f'    <div class="dep-block"><p class="dep-label">롤백</p>\n'
            f"    <p>{rollback}</p></div>"
        )
    return (
        '<section class="panel" id="deployment">\n'
        '  <div class="panel-head">🚀 배포 전제·롤백</div>\n'
        '  <div class="panel-body dep">\n' + "\n".join(parts) + "\n  </div>\n"
        "</section>"
    )


def render_risks(data):
    risks = data.get("risks") or []
    if not risks:
        return ""
    rows = []
    for r in risks:
        cls = _sig_class(r.get("level"))
        level = esc(r.get("level", ""))
        title = esc(r.get("title", ""))
        detail = r.get("detail")
        files = _to_list(r.get("files"))
        detail_html = f'<div class="r-detail">{detail}</div>' if detail else ""
        files_html = (
            f'<div class="r-files">{esc(", ".join(str(f) for f in files))}</div>'
            if files
            else ""
        )
        rows.append(
            "    <tr>"
            f'<td><span class="sig {cls}">{level}</span></td>'
            f'<td><div class="r-title">{title}</div>{detail_html}</td>'
            f"<td>{files_html}</td>"
            "</tr>"
        )
    return (
        '<section class="panel" id="risks">\n'
        f'  <div class="panel-head">⚠️ 검토 포인트 <span class="count">{len(risks)}</span></div>\n'
        '  <table class="risk">\n'
        "    <thead><tr><th>신호</th><th>내용</th><th>파일</th></tr></thead>\n"
        "    <tbody>\n" + "\n".join(rows) + "\n    </tbody>\n"
        "  </table>\n"
        "</section>"
    )


def render_impact(data):
    impact = data.get("impact") or {}
    mermaid = impact.get("mermaid")
    if not mermaid:
        return ""
    return (
        '<section class="panel" id="impact">\n'
        '  <div class="panel-head">🔄 영향 — 의존 / 전파</div>\n'
        '  <div class="flow-wrap">\n'
        f'    <div class="mermaid">{mermaid}</div>\n'
        "  </div>\n"
        "</section>"
    )


def _github_file_anchor(pr_url, path):
    """GitHub PR files 페이지의 파일 anchor — #diff-{sha256(경로)}."""
    if not pr_url:
        return None
    h = hashlib.sha256(path.encode("utf-8")).hexdigest()
    return f"{str(pr_url).rstrip('/')}/files#diff-{h}"


def _risky_paths(data):
    out = []
    for rk in data.get("risks") or []:
        for f in _to_list(rk.get("files")):
            token = str(f).strip().split(" ")[0]
            if token:
                out.append(token)
    return out


def _is_risky(path, risk_tokens):
    name = path.rsplit("/", 1)[-1]
    for t in risk_tokens:
        if t.startswith("*"):
            if name.endswith(t[1:]):
                return True
        elif t in path:
            return True
    return False


def render_files_appendix(data):
    """📋 리뷰 관제판 — 전수 점검 + GitHub 라우팅 + 진행 관리 (기본 펼침).

    행 = 봤음 체크 + ⚠️(검토 포인트 연관) + 상태배지 + 파일명(GitHub diff 직링크)
        + note + ± 막대 + ± 숫자. 레이어별 그룹(헤더 = 레이어 챕터 점프).
    """
    files = data.get("files") or []
    if not files:
        return ""
    pr_url = data.get("pr_url")
    layers = data.get("layers") or []
    layer_title = {
        ly.get("no", i): (ly.get("nav_label") or ly.get("title", ""))
        for i, ly in enumerate(layers, 1)
    }
    risk_tokens = _risky_paths(data)

    groups, order = {}, []
    for f in files:
        key = f.get("layer")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(f)
    order.sort(key=lambda k: (k is None, k if isinstance(k, int) else 999))

    max_total = max(
        ((f.get("additions") or 0) + (f.get("deletions") or 0)) for f in files
    ) or 1

    blocks = []
    for key in order:
        members = groups[key]
        title = layer_title.get(key)
        if key is not None and title:
            head = (
                f'    <div class="bd-layer"><a href="#layer-{key}">'
                f'<span class="no">{key}</span> {esc(title)}</a>'
                f'<span class="cnt">{len(members)} files</span></div>'
            )
        else:
            label = f"레이어 {key}" if key is not None else "기타"
            head = (
                f'    <div class="bd-layer"><span class="plain">{esc(label)}</span>'
                f'<span class="cnt">{len(members)} files</span></div>'
            )
        rows = [head]
        for f in members:
            path = f.get("path", "")
            name = path.rsplit("/", 1)[-1]
            st_cls, st_ch = _status_meta(f.get("status"))
            risky = _is_risky(path, risk_tokens)
            link = _github_file_anchor(pr_url, path)
            if link:
                fname = (
                    f'<a href="{esc(link)}" target="_blank" rel="noopener"'
                    f' title="{esc(path)} — GitHub diff 열기">{esc(name)} <span class="ext">↗</span></a>'
                )
            else:
                fname = f'<span title="{esc(path)}">{esc(name)}</span>'
            note = f.get("note")
            note_html = f'<span class="note">{note}</span>' if note else ""
            churn = f.get("churn")
            hot = churn is not None and int(churn) >= 5
            if risky and hot:
                warn_html = f'<span class="warn-mark" title="검토 포인트 연관 · 최근 90일 {churn}회 변경">⚠️🔥</span>'
            elif risky:
                warn_html = '<span class="warn-mark" title="검토 포인트 연관">⚠️</span>'
            elif hot:
                warn_html = f'<span class="warn-mark" title="hotspot — 최근 90일 {churn}회 변경">🔥</span>'
            else:
                warn_html = "<span></span>"
            add, dele = f.get("additions") or 0, f.get("deletions") or 0
            total = add + dele
            bar = '<span class="fbar"></span>'
            if total:
                w = max(8, round((total / max_total) ** 0.5 * 100))
                aw = round(add / total * w)
                dw = w - aw
                bar = (
                    '<span class="fbar">'
                    + (f'<i class="a" style="width:{aw}%"></i>' if aw else "")
                    + (f'<i class="d" style="width:{dw}%"></i>' if dw else "")
                    + "</span>"
                )
            rows.append(
                f'    <div class="bd-row{" has-warn" if risky else ""}" data-path="{esc(path)}">\n'
                f'      <input type="checkbox" title="GitHub 에서 확인했음">\n'
                f"      {warn_html}\n"
                f'      <span class="st {st_cls}">{st_ch}</span>\n'
                f'      <span class="path">{fname}{note_html}</span>\n'
                f"      {bar}\n"
                f'      <span class="pm">{_pm(add, dele)}</span>\n'
                "    </div>"
            )
        blocks.append("\n".join(rows))

    return (
        '<section class="panel" id="appendix">\n'
        f'  <div class="panel-head">📋 리뷰 관제판 <span class="count">{len(files)}</span>\n'
        '    <span class="board-stat"><span class="seen-stat"></span><span class="warn-stat"></span></span>\n'
        "  </div>\n"
        '  <div class="board">\n' + "\n".join(blocks) + "\n  </div>\n"
        "</section>"
    )


# ---------- main ----------


def build(data):
    topic = data.get("topic", "PR diff")
    h1 = data.get("h1") or topic
    title = data.get("title") or topic

    layers = data.get("layers") or []
    has_diff = any((ly.get("diffs") or []) for ly in layers)
    use_mermaid = (
        bool((data.get("impact") or {}).get("mermaid"))
        or bool((data.get("overview") or {}).get("mermaid"))
        or bool(data.get("use_mermaid"))
    )

    storage_key = f"pr-diff-html:{data.get('branch') or topic}"

    substitutions = {
        "{{TITLE}}": esc(title),
        "{{HLJS_ASSETS}}": HLJS_ASSETS if has_diff else "",
        "{{MERMAID_SCRIPT}}": MERMAID_CDN if use_mermaid else "",
        "{{H1}}": esc(h1),
        "{{META}}": render_meta(data),
        "{{LINKS}}": render_links(data),
        "{{OVERVIEW}}": render_overview(data),
        "{{GLOSSARY_PANEL}}": render_glossary_panel(data),
        "{{GLOSSARY_JSON}}": json.dumps(
            {g.get("term", ""): g.get("desc", "") for g in (data.get("glossary") or [])},
            ensure_ascii=False,
        ),
        "{{HERO_STATS}}": render_hero_stats(data),
        "{{SIDEBAR_NAV}}": render_sidebar(data),
        "{{INTENT}}": render_intent(data),
        "{{GROUPS}}": render_groups(data),
        "{{LAYERS}}": render_layers(data),
        "{{DECISIONS}}": render_decisions(data),
        "{{RISKS}}": render_risks(data),
        "{{CONTRACTS}}": render_contracts(data),
        "{{DEPLOYMENT}}": render_deployment(data),
        "{{IMPACT}}": render_impact(data),
        "{{FILES_APPENDIX}}": render_files_appendix(data),
        "{{STORAGE_KEY}}": storage_key.replace('"', ""),
    }

    template_path = Path(__file__).parent / TEMPLATE_NAME
    result = template_path.read_text(encoding="utf-8")
    for key, val in substitutions.items():
        result = result.replace(key, val)

    leftover = re.findall(r"\{\{[A-Z_]+\}\}", result)
    if leftover:
        sys.stderr.write(f"warning: unresolved placeholders: {set(leftover)}\n")
    return result


def ensure_gitignore(output_path):
    """프로젝트의 .gitignore 에 `.claude-history/` 가 없으면 추가 (git repo 일 때만)."""
    try:
        output_path = Path(output_path).resolve()
        root = None
        for parent in output_path.parents:
            if parent.name == ".claude-history":
                root = parent.parent
                break
        if root is None:
            root = output_path.parent
        git_root = None
        for cand in [root, *root.parents]:
            if (cand / ".git").exists():
                git_root = cand
                break
        if git_root is None:
            return
        gitignore = git_root / ".gitignore"
        if gitignore.exists():
            for ln in gitignore.read_text(encoding="utf-8").splitlines():
                if ln.strip().startswith(".claude-history"):
                    return
            existing = gitignore.read_text(encoding="utf-8")
            sep = "" if existing.endswith("\n") or existing == "" else "\n"
            with gitignore.open("a", encoding="utf-8") as f:
                f.write(f"{sep}.claude-history/\n")
        else:
            gitignore.write_text(".claude-history/\n", encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"warning: .gitignore 처리 실패: {e}\n")


def parse_args():
    p = argparse.ArgumentParser(description="PR diff HTML 캔버스 렌더러 v2")
    p.add_argument("--output", "-o", required=True, help="출력 HTML 경로")
    p.add_argument("--input", "-i", help="JSON spec 파일 (생략 시 stdin)")
    return p.parse_args()


def main():
    args = parse_args()
    spec_text = (
        Path(args.input).read_text(encoding="utf-8") if args.input else sys.stdin.read()
    )
    try:
        data = json.loads(spec_text)
    except json.JSONDecodeError as e:
        sys.stderr.write(f"JSON parse 실패: {e}\n")
        sys.exit(1)

    html = build(data)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    ensure_gitignore(output_path)
    print(f"✅ {output_path} ({len(html.splitlines())} 줄)")


if __name__ == "__main__":
    main()
