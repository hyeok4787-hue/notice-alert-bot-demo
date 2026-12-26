#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
알림 전용 초미니 봇 (notice-alert-bot-demo)
==========================================
· 표준 라이브러리만 사용 — 설치할 패키지 0개, 서버 0대(GitHub Actions 무료 실행)
· config.json 에 적은 공개 RSS / 공개 HTML 목록 페이지를 읽어 '새 공고'만 텔레그램으로 보냅니다.
· TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 가 없으면 DRY_RUN(콘솔 출력만, exit 0)으로 안전하게 동작합니다.
  → DRY_RUN(--dry-run · DRY_RUN 환경변수 · 토큰/chat_id 미설정)에서는 seen.json 을 저장하거나 덮어쓰지 않습니다.
· 같은 소스가 2회 연속 실패(HTTP 오류·파싱 0건)하면 [점검 필요] 장애 알림을 먼저 보냅니다.
  → 사이트가 막히거나 구조가 바뀌어 '먹통'이 된 사실을 고객이 나중에가 아니라 먼저 알게 됩니다.
  → alerted · 복구 카운트 확정은 텔레그램 발송이 성공한 뒤에만 반영합니다(실패하면 다음 실행에서 재시도).

실행 예시:
    python3 check_notices.py                      # 정상 실행 (GitHub Actions가 3시간마다 호출)
    python3 check_notices.py --dry-run            # 텔레그램 없이 출력만
    python3 check_notices.py --test-health-alert  # 장애 감지 문구 자가 테스트 (seen.json 무변경)
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

KST = timezone(timedelta(hours=9))
USER_AGENT = "notice-alert-bot-demo/1.0 (+https://github.com/hyeok4787-hue/notice-alert-bot-demo)"
DEFAULT_CONFIG = "config.json"
DEFAULT_STATE = "seen.json"
DEFAULT_URGENT_WORDS = [
    "긴급", "마감임박", "마감 임박", "조기마감", "조기 마감",
    "선착순", "오늘마감", "오늘 마감", "금일마감", "금일 마감",
]


# ────────────────────────────────────────────────────────────── 공통 유틸 ──
class FetchError(Exception):
    """HTTP 요청 실패(타임아웃·4xx/5xx·연결 오류)."""


class ParseError(Exception):
    """응답은 왔지만 해석 실패(구조 변경·0건)."""


class ConfigError(Exception):
    """config.json 설정 오류."""


def log(message: str) -> None:
    print(message, flush=True)


def now_kst() -> datetime:
    return datetime.now(KST)


def load_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, json.JSONDecodeError) as exc:
        log(f"[오류] {path} 를 읽지 못했습니다: {exc}")
        return None


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# ─────────────────────────────────────────────────────────── HTTP (재시도 1) ──
def http_get(url: str, timeout: int = 15, retries: int = 1) -> str:
    """GET 요청. 타임아웃·User-Agent 지정, 실패 시 1회만 다시 시도."""
    last_exc = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6",
            })
            with urllib.request.urlopen(req, timeout=timeout) as res:
                status = getattr(res, "status", 200)
                if status != 200:
                    raise FetchError(f"HTTP {status}")
                raw = res.read()
                charset = res.headers.get_content_charset() or "utf-8"
                return raw.decode(charset, errors="replace")
        except Exception as exc:  # noqa: BLE001 - 어떤 오류든 소스 단위로 기록
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5)
    if isinstance(last_exc, FetchError):
        raise last_exc
    if isinstance(last_exc, urllib.error.HTTPError):
        raise FetchError(f"HTTP {last_exc.code}")
    if isinstance(last_exc, urllib.error.URLError):
        raise FetchError(f"연결 실패: {last_exc.reason}")
    raise FetchError(f"{type(last_exc).__name__}: {last_exc}")


# ───────────────────────────────────────────────── 아주 작은 HTML 파서(DOM) ──
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
SKIP_TEXT_TAGS = {"script", "style"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs=None, parent=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent


class _DomBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not data or not data.strip():
            return
        if any(n.tag in SKIP_TEXT_TAGS for n in self.stack):
            return
        self.stack[-1].children.append(data)


def build_dom(html_text: str) -> Node:
    builder = _DomBuilder()
    builder.feed(html_text)
    builder.close()
    return builder.root


def _iter_nodes(node: Node):
    for child in node.children:
        if isinstance(child, Node):
            yield child
            yield from _iter_nodes(child)


def node_text(node: Node) -> str:
    parts = []

    def walk(n: Node):
        for child in n.children:
            if isinstance(child, str):
                parts.append(child)
            else:
                walk(child)

    walk(node)
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _parse_simple(token: str):
    m = re.match(r"^([a-zA-Z][\w-]*|\*)?((?:[.#][\w-]+)*)$", token)
    if not m:
        raise ConfigError(f"셀렉터를 해석할 수 없습니다: {token!r}")
    tag = m.group(1)
    rest = m.group(2) or ""
    ids = re.findall(r"#([\w-]+)", rest)
    classes = re.findall(r"\.([\w-]+)", rest)
    return (None if tag in (None, "*") else tag.lower(), ids[0] if ids else None, classes)


def _parse_selector(selector: str):
    tokens = selector.replace(">", " > ").split()
    steps = []
    combinator = " "
    for tok in tokens:
        if tok == ">":
            combinator = ">"
            continue
        steps.append((combinator, _parse_simple(tok)))
        combinator = " "
    if not steps:
        raise ConfigError(f"빈 셀렉터: {selector!r}")
    return steps


def _matches(node: Node, spec) -> bool:
    tag, id_, classes = spec
    if tag and node.tag != tag:
        return False
    if id_ and node.attrs.get("id") != id_:
        return False
    if classes:
        node_classes = node.attrs.get("class", "").split()
        if any(c not in node_classes for c in classes):
            return False
    return True


def _matches_chain(node: Node, steps, index: int) -> bool:
    combinator, spec = steps[index]
    if not _matches(node, spec):
        return False
    if index == 0:
        return True
    if combinator == ">":
        return node.parent is not None and _matches_chain(node.parent, steps, index - 1)
    ancestor = node.parent
    while ancestor is not None:
        if _matches_chain(ancestor, steps, index - 1):
            return True
        ancestor = ancestor.parent
    return False


def select(root: Node, selector: str):
    """아주 단순한 CSS 선택자(tag, #id, .class, 자손 ' ', 자식 '>')만 지원."""
    steps = _parse_selector(selector)
    return [n for n in _iter_nodes(root) if _matches_chain(n, steps, len(steps) - 1)]


def row_blob(row: Node) -> str:
    """행(row) 안의 글자 + 모든 속성값(href·onclick·title…)을 한 덩어리 문자열로."""
    parts = [node_text(row)]
    for attr_value in row.attrs.values():
        if attr_value:
            parts.append(attr_value)
    for node in _iter_nodes(row):
        for attr_value in node.attrs.values():
            if attr_value:
                parts.append(attr_value)
    return " ".join(parts)


# ───────────────────────────────────────────────────── 소스 파싱 (RSS / HTML) ──
def make_item(src: dict, uid: str, title: str, link: str,
              pub_date=None, deadline=None, org="") -> dict:
    return {
        "uid": uid,
        "title": title,
        "link": link,
        "org": org or src.get("org") or src.get("name") or src.get("id") or "",
        "date": pub_date,
        "deadline": deadline,
        "source_id": src.get("id", ""),
        "source_name": src.get("name") or src.get("id") or "",
    }


def pick_date(text: str, pattern, fmt: str):
    """정규식으로 뽑은 날짜 문자열을 YYYY-MM-DD 로 정규화. 없으면 None."""
    if not pattern or not text:
        return None
    m = re.search(pattern, text)
    if not m:
        return None
    raw = m.group(1) if m.groups() else m.group(0)
    try:
        return datetime.strptime(raw, fmt or "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def fill_template(template: str, match: re.Match) -> str:
    def repl(mm):
        idx = int(mm.group(1))
        return match.group(idx) if idx <= (match.lastindex or 0) else ""
    return re.sub(r"\\(\d+)", repl, template or "")


def parse_rss(src: dict, text: str):
    """RSS 2.0 / Atom 비슷한 XML에서 item 목록 추출."""
    try:
        root = ET.fromstring(text.lstrip("\ufeff \r\n\t"))
    except ET.ParseError as exc:
        raise ParseError(f"RSS XML 파싱 실패: {exc}")
    items = []
    for node in root.iter("item"):
        title = clean_text(html_lib.unescape(node.findtext("title") or ""))
        link = (node.findtext("link") or "").strip()
        guid = (node.findtext("guid") or "").strip() or link or title
        desc = clean_text(html_lib.unescape(re.sub(r"<[^>]+>", " ", node.findtext("description") or "")))
        if not title or not link:
            continue
        pub_date = None
        pub = (node.findtext("pubDate") or "").strip()
        if pub:
            try:
                pub_date = parsedate_to_datetime(pub).astimezone(KST).strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                pub_date = None
        deadline = pick_date(f"{title} {desc}", src.get("deadline_regex"), src.get("deadline_format") or "%Y-%m-%d")
        uid = hashlib.sha1(guid.encode("utf-8")).hexdigest()[:12]
        items.append(make_item(src, uid, title, link, pub_date, deadline))
    return items


def parse_html_list(src: dict, text: str):
    """공개 목록 페이지(HTML)에서 row_selector 행마다 제목·링크·날짜·마감일·기관 추출."""
    if not src.get("row_selector") or not src.get("title_selector"):
        raise ConfigError(f"{src.get('id')}: html 소스에는 row_selector 와 title_selector 가 필요합니다.")
    dom = build_dom(text)
    rows = select(dom, src["row_selector"])
    date_fmt = src.get("date_format") or "%Y-%m-%d"
    items = []
    for row in rows:
        title_nodes = select(row, src["title_selector"])
        if not title_nodes:
            continue
        title = clean_text(node_text(title_nodes[0]))
        if not title:
            continue
        blob = row_blob(row)
        uid, link = "", ""
        if src.get("link_regex"):
            m = re.search(src["link_regex"], blob)
            if m:
                uid = m.group(1) if m.groups() else ""
                link = fill_template(src.get("link_template", ""), m)
        if not link:
            link = src.get("url", "")
        if not uid:
            uid = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
        pub_date = pick_date(blob, src.get("date_regex"), date_fmt)
        deadline = pick_date(blob, src.get("deadline_regex"), date_fmt)
        org = ""
        if src.get("org_selector"):
            org_nodes = select(row, src["org_selector"])
            idx = int(src.get("org_index", 0))
            if 0 <= idx < len(org_nodes):
                org = clean_text(node_text(org_nodes[idx]))
        items.append(make_item(src, uid, title, link, pub_date, deadline, org))
    return items


def collect_items(src: dict, timeout: int, retries: int):
    stype = (src.get("type") or "rss").lower()
    body = http_get(src["url"], timeout=timeout, retries=retries)
    if stype == "rss":
        return parse_rss(src, body)
    if stype == "html":
        return parse_html_list(src, body)
    raise ConfigError(f"알 수 없는 소스 타입: {stype!r} (rss 또는 html)")


# ──────────────────────────────────────────────────── 필터·긴급 판정·메시지 ──
def matched_keywords(title: str, keywords) -> list:
    lowered = title.lower()
    return [k for k in (keywords or []) if k and k.lower() in lowered]


def apply_filters(item: dict, filters: dict):
    """통과하면 매칭된 include 키워드 목록을, 걸러지면 None 을 반환."""
    include = filters.get("include_keywords") or []
    exclude = filters.get("exclude_keywords") or []
    matched = matched_keywords(item["title"], include)
    if include and not matched:
        return None
    if matched_keywords(item["title"], exclude):
        return None
    return matched


def days_until(deadline, today: date):
    if not deadline:
        return None
    try:
        return (date.fromisoformat(deadline) - today).days
    except ValueError:
        return None


def is_urgent(item: dict, dl_days, urgent_days: int, urgent_keywords) -> bool:
    if dl_days is not None and 0 <= dl_days <= urgent_days:
        return True
    return bool(matched_keywords(item["title"], urgent_keywords))


def strip_leading_org(title: str, org: str) -> str:
    """제목 앞에 이미 기관명이 `[기관명]`(또는 기관명 그대로)으로 붙어 있으면 그 반복 접두를 떼어 낸다.

    예) org='강동구 청년해냄센터', title='[강동구 청년해냄센터] [강동구 청년해냄센터] 2027년 모집'
        → '2027년 모집'  (format_notice 가 '[강동구 청년해냄센터] ' 를 한 번만 다시 붙인다)
    """
    out = clean_text(title)
    org_norm = clean_text(org)
    if not org_norm:
        return out
    org_lower = org_norm.casefold()
    while out:
        m = re.match(r"^\[\s*([^\]]+?)\s*\]\s*", out)
        if m and clean_text(m.group(1)).casefold() == org_lower:
            out = out[m.end():].lstrip()
            continue
        if out.casefold().startswith(org_lower):
            rest = out[len(org_norm):]
            if not rest or rest[0] in " \t:·-–—]/>|":
                out = rest.lstrip(" \t:·-–—]/>|").lstrip()
                continue
        break
    return out


def format_notice(item: dict, keywords, dl_days, urgent: bool) -> str:
    """텔레그램 알림 문구: [기관명] 제목 / 키워드: … / 마감·등록 / 바로가기 링크."""
    org = clean_text(item.get("org") or "")
    title = clean_text(item.get("title") or "")
    if org:
        title = strip_leading_org(title, org)
        head = f"[{org}] {title}".strip()
    else:
        head = title
    head = f"🔔 [긴급/마감임박] {head}" if urgent else f"🔔 {head}"
    lines = [head]
    if keywords:
        lines.append("🏷 키워드: " + ", ".join(keywords[:5]))
    info = []
    if item.get("date"):
        info.append(f"등록 {item['date']}")
    if item.get("deadline"):
        if dl_days is None:
            info.append(f"마감 {item['deadline']}")
        elif dl_days == 0:
            info.append(f"오늘 마감 ({item['deadline']})")
        else:
            info.append(f"마감 D-{dl_days} ({item['deadline']})")
    if info:
        lines.append("📅 " + " · ".join(info))
    lines.append(f"🔗 바로가기: {item['link']}")
    lines.append(f"📌 출처: {item.get('source_name', '')}")
    return "\n".join(lines)


def format_health_alert(source_name: str, failures: int, last_error: str) -> str:
    return "\n".join([
        f"🛠 [점검 필요] {source_name} 응답/구조 변경 감지 (연속 {failures}회)",
        "사이트가 응답하지 않거나 공고 목록 구조가 바뀐 것으로 보입니다.",
        "잠시 후 자동으로 다시 시도하며, 복구되면 알려드립니다.",
        f"마지막 오류: {last_error or '알 수 없음'}",
    ])


def format_recovery(source_name: str, failures: int) -> str:
    return (f"✅ [복구 완료] {source_name} 정상 응답 확인 (연속 {failures}회 실패 후 복구)")


# ───────────────────────────────────────────────────────── 텔레그램 발송 ──
def send_message(token: str, chat_id: str, text: str, dry_run: bool) -> bool:
    """토큰·chat_id 가 있을 때만 실제 발송. 없으면 DRY_RUN 출력 후 성공으로 간주."""
    if dry_run:
        print("\n" + "━" * 60)
        print("[DRY_RUN] 텔레그램으로 보낼 메시지 (실제 발송 안 함)")
        print("─" * 60)
        print(text)
        print("━" * 60, flush=True)
        return True
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            payload = json.loads(res.read().decode("utf-8", "replace"))
            return bool(payload.get("ok"))
    except Exception as exc:  # noqa: BLE001 - 토큰은 절대 로그에 남기지 않는다
        log(f"[오류] 텔레그램 발송 실패: {type(exc).__name__}")
        return False


# ───────────────────────────────────────────────────────────── 상태 파일 ──
def load_state(path: str) -> dict:
    raw = load_json(path) if os.path.exists(path) else None   # 첫 실행이면 조용히 빈 상태로
    if not isinstance(raw, dict):
        return {"version": 1, "seen": {}, "sources": {}}
    seen = raw.get("seen")
    if isinstance(seen, list):          # 예전 형식(list)도 그대로 받아 준다
        seen = {str(x): "" for x in seen}
    if not isinstance(seen, dict):
        seen = {}
    raw["seen"] = seen
    if not isinstance(raw.get("sources"), dict):
        raw["sources"] = {}
    raw.setdefault("version", 1)
    return raw


def trim_seen(seen: dict, limit: int) -> dict:
    """최근 limit 건만 남기고, 키(sorted) 기준 결정론적 정렬로 저장한다."""
    if limit <= 0 or len(seen) <= limit:
        return {k: seen[k] for k in sorted(seen)}
    ranked = sorted(seen.items(), key=lambda kv: (str(kv[1]), kv[0]), reverse=True)[:limit]
    return {k: v for k, v in sorted(ranked)}


def save_state(path: str, state: dict) -> None:
    out = {
        "version": state.get("version", 1),
        "updated_at": state.get("updated_at"),
        "seen": {k: state["seen"][k] for k in sorted(state["seen"])},
        "sources": {
            k: {kk: state["sources"][k][kk] for kk in sorted(state["sources"][k])}
            for k in sorted(state["sources"])
        },
    }
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=2)
        fp.write("\n")


# ─────────────────────────────────────────────────────────────── 메인 실행 ──
def run_once(config: dict, state: dict, dry_run: bool = False, force_fail: dict | None = None) -> int:
    settings = config.get("settings") or {}
    filters = config.get("filters") or {}
    timeout = int(settings.get("timeout_seconds", 15))
    retries = int(settings.get("retries", 1))
    max_send = int(settings.get("max_notifications_per_run", 8))
    seen_limit = int(settings.get("seen_limit", 200))
    health_threshold = int(settings.get("health_alert_threshold", 2))
    urgent_days = int(settings.get("urgent_days", 3))
    urgent_keywords = settings.get("urgent_keywords") or DEFAULT_URGENT_WORDS

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on"):
        dry_run = True
    if not token or not chat_id:
        dry_run = True
    mode = "DRY_RUN (텔레그램 미발송)" if dry_run else "LIVE (텔레그램 발송)"

    now = now_kst()
    today = now.date()
    stamp = now.isoformat(timespec="seconds")
    log(f"== 알림 봇 시작 | {now.strftime('%Y-%m-%d %H:%M:%S')} KST | 모드: {mode}")

    state.setdefault("seen", {})
    state.setdefault("sources", {})
    outbox = []          # 보낼 메시지 목록 (장애/복구/신규 공고 순서 유지)
    notices_queued = 0

    for src in config.get("sources", []):
        sid = str(src.get("id") or "").strip()
        if not sid:
            log("[경고] id 가 없는 소스는 건너뜁니다.")
            continue
        sname = src.get("name") or sid
        st = state["sources"].setdefault(sid, {})
        st.setdefault("consecutive_failures", 0)
        st.setdefault("alerted", False)

        # 1) 수집 — 실패해도 다른 소스는 계속 돈다
        try:
            if force_fail and sid in force_fail:
                raise FetchError(str(force_fail[sid]))
            items = collect_items(src, timeout, retries)
            if not items:
                raise ParseError("파싱된 공고 0건 (사이트 구조 변경 의심)")
        except Exception as exc:  # noqa: BLE001
            failures = int(st.get("consecutive_failures", 0)) + 1
            st["consecutive_failures"] = failures
            st["last_error"] = str(exc)[:300]
            st["last_failure"] = stamp
            log(f"[실패] {sname}: {st['last_error']} (연속 {failures}회)")
            if failures >= health_threshold and not st.get("alerted"):
                # alerted = True 확정은 아래 4) 발송 단계에서 텔레그램 발송이 성공한 뒤에만
                outbox.append({"type": "health", "source_id": sid,
                               "text": format_health_alert(sname, failures, st["last_error"])})
            continue

        # 2) 성공 — 연속 실패 카운트 초기화, 복구 알림
        prev_failures = int(st.get("consecutive_failures", 0))
        was_alerted = bool(st.get("alerted"))
        st["last_success"] = stamp
        st["items_parsed"] = len(items)
        if was_alerted and prev_failures >= health_threshold:
            # [복구 완료] 발송이 성공해야만 alerted=False·카운트 초기화를 확정한다 (4) 발송 단계)
            outbox.append({"type": "recovery", "source_id": sid,
                           "text": format_recovery(sname, prev_failures)})
        else:
            st["consecutive_failures"] = 0
            st["alerted"] = False
            st["last_error"] = None

        # 3) 중복 제거 → 키워드 필터 → 마감 지남 제외 → 긴급 표시 → 발송 대기열
        new_count = filtered_count = 0
        for item in items:
            uid = f"{sid}:{item['uid']}"
            if uid in state["seen"]:
                continue
            keywords = apply_filters(item, filters)
            if keywords is None:
                filtered_count += 1
                continue
            dl_days = days_until(item.get("deadline"), today)
            if dl_days is not None and dl_days < 0:
                state["seen"][uid] = stamp      # 이미 마감된 공고는 알리지 않고 기억만
                continue
            if notices_queued >= max_send:
                break                           # 한도 초과분은 다음 실행에서
            urgent = is_urgent(item, dl_days, urgent_days, urgent_keywords)
            outbox.append({"type": "notice", "uid": uid,
                           "text": format_notice(item, keywords, dl_days, urgent)})
            notices_queued += 1
            new_count += 1
        log(f"[성공] {sname}: 공고 {len(items)}건 수집 · 신규 알림 {new_count}건 · 필터 제외 {filtered_count}건")

    # 4) 발송 — 발송에 성공한 공고만 seen 에 기록 (실패하면 다음 실행에 재시도)
    #    장애([점검 필요])·복구([복구 완료]) 상태 확정도 발송 성공 후에만 반영한다.
    for msg in outbox:
        if msg["type"] == "notice" and not dry_run:
            first_line = msg["text"].splitlines()[0]
            log(f"[신규 공고] {first_line}")
        ok = send_message(token, chat_id, msg["text"], dry_run)
        if msg.get("uid") and ok:
            state["seen"][msg["uid"]] = stamp
        if msg["type"] == "health":
            if ok:
                src_state = state["sources"].setdefault(msg["source_id"], {})
                src_state["alerted"] = True
                src_state["alerted_at"] = stamp
            else:
                log("[경고] [점검 필요] 알림 발송 실패 — alerted 를 확정하지 않고 다음 실행에서 재시도합니다.")
        elif msg["type"] == "recovery":
            if ok:
                src_state = state["sources"].setdefault(msg["source_id"], {})
                src_state["alerted"] = False
                src_state["consecutive_failures"] = 0
                src_state["last_error"] = None
                src_state["recovered_at"] = stamp
            else:
                log("[경고] [복구 완료] 알림 발송 실패 — alerted·실패 카운트를 유지하고 다음 실행에서 재시도합니다.")

    state["seen"] = trim_seen(state["seen"], seen_limit)
    state["updated_at"] = stamp
    state["version"] = 1
    log(f"== 완료 | 누적 기억 {len(state['seen'])}건 (최대 {seen_limit}건)")
    return 0


def self_test_health_alert(config: dict, state: dict) -> int:
    """연속 2회 실패 → [점검 필요] 알림이 나오는지 임시 상태로 확인한다 (seen.json 무변경)."""
    sources = config.get("sources") or []
    if not sources:
        log("[오류] config.json 에 소스가 없습니다.")
        return 2
    src = sources[0]
    sid = src.get("id") or "source"
    sname = src.get("name") or sid
    sim_config = {"settings": config.get("settings") or {}, "filters": {}, "sources": [src]}
    sim_state = {"version": 1, "seen": {}, "sources": {sid: {"consecutive_failures": 0, "alerted": False}}}
    log(f"== 장애 감지 자가 테스트: '{sname}' 가 2회 연속 실패하는 상황을 시뮬레이션합니다 (실제 파일 변경 없음)")
    for attempt in (1, 2):
        log(f"-- 시뮬레이션 {attempt}회차 (실패 강제)")
        run_once(sim_config, sim_state, dry_run=True,
                 force_fail={sid: "시뮬레이션: HTTP 503 Service Unavailable"})
    log("== 자가 테스트 완료: 위에 '[점검 필요] ... (연속 2회)' 메시지가 나왔다면 정상입니다.")
    return 0


def is_dry_run(cli_dry_run: bool) -> bool:
    """CLI --dry-run · DRY_RUN 환경변수 · 토큰/chat_id 미설정 중 하나라도 해당하면 DRY_RUN."""
    env_flag = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return bool(cli_dry_run) or env_flag or not token or not chat_id


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="공고 알림 초미니 봇 (notice-alert-bot-demo)")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="설정 파일 경로 (기본 config.json)")
    parser.add_argument("--state", default=DEFAULT_STATE, help="중복 제거 상태 파일 (기본 seen.json)")
    parser.add_argument("--dry-run", action="store_true", help="텔레그램으로 보내지 않고 콘솔 출력만")
    parser.add_argument("--test-health-alert", action="store_true",
                        help="[점검 필요] 장애 감지 문구를 임시 상태로 자가 테스트")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    config = load_json(args.config)
    if not isinstance(config, dict):
        log(f"[오류] 설정 파일을 읽지 못했습니다: {args.config}")
        return 2
    if args.test_health_alert:
        return self_test_health_alert(config, load_state(args.state))

    dry_run = is_dry_run(args.dry_run)
    state = load_state(args.state)
    code = run_once(config, state, dry_run=dry_run)
    if dry_run:
        # DRY_RUN(토큰/chat_id 미설정 포함)에서는 seen.json 을 기록·덮어쓰지 않는다
        log("[DRY_RUN] seen.json 은 변경하지 않습니다.")
    else:
        save_state(args.state, state)
    return code


if __name__ == "__main__":
    sys.exit(main())
