"""세 봇(토스 스윙·키움 단타·바이낸스)의 매매현황을 한 페이지(HTML)로 만든다.

봇이 남긴 상태 파일·로그만 읽는다 (API 조회·주문 없음, .env 는 드라이런 여부 한 줄만 확인).
  python scripts/make_status_page.py [--out state/매매현황_페이지.html] [--local]
바탕화면 바로가기용: windows\\status_page.bat (토스 현재가 조회 → 페이지 만들기 → 브라우저로 열기)
토스 현재가는 `windows\\export_trades.bat` 이 만든 state/매매현황.json 의 값을 쓴다.
"""
from __future__ import annotations

import argparse
import base64
import csv
import html
import json
import re
import struct
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ 읽기
def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def env_flag(path: Path, key: str) -> bool | None:
    """.env 파일에서 key=true/false 한 줄만 본다 (다른 값은 읽지 않음)."""
    for line in read_lines(path):
        m = re.match(rf"\s*{re.escape(key)}\s*=\s*(\w+)", line)
        if m:
            return m.group(1).lower() in ("1", "true", "yes", "on")
    return None


def env_num(path: Path, key: str) -> float | None:
    """.env 파일에서 key=숫자 한 줄만 본다 (다른 값은 읽지 않음)."""
    for line in read_lines(path):
        m = re.match(rf"\s*{re.escape(key)}\s*=\s*([\d_.]+)\s*(?:#.*)?$", line)
        if m:
            try:
                return float(m.group(1).replace("_", ""))
            except ValueError:
                return None
    return None


def ret_fact(pnl: float, base: float, note: str) -> str:
    """계좌 수익률 칸 (손익 / 시작 금액)."""
    if not base:
        return f'<div><dt>계좌 수익률</dt><dd>-<small>{esc(note)}</small></dd></div>'
    r = pnl / base * 100
    return f'<div><dt>계좌 수익률</dt><dd class="{tone(r)}">{signed(r, "%", 2)}<small>{esc(note)}</small></dd></div>'


def icon_data_uri(path: Path) -> str:
    """ICO 안의 PNG(64px 우선)를 data URI 로."""
    try:
        b = path.read_bytes()
        n = struct.unpack_from("<H", b, 4)[0]
        best = None
        for i in range(n):
            w = b[6 + 16 * i] or 256
            size, off = struct.unpack_from("<II", b, 6 + 16 * i + 8)
            if best is None or abs(w - 64) < abs(best[0] - 64):
                best = (w, off, size)
        png = b[best[1]:best[1] + best[2]]
        return "data:image/png;base64," + base64.b64encode(png).decode()
    except Exception:  # noqa: BLE001
        return ""


# ------------------------------------------------------------------ 표시 도우미
def esc(x) -> str:
    return html.escape(str(x))


def won(x: float) -> str:
    return f"{x:,.0f}"


def signed(x: float, unit: str = "", digits: int = 0) -> str:
    return f"{x:+,.{digits}f}{unit}" if x else f"0{unit}"


def chart_link(on: bool, href: str, label: str) -> str:
    """현황 서버로 볼 때만 종목 이름을 차트 링크로 (아티팩트·파일로 볼 때는 그냥 이름)."""
    return f'<a href="{href}">{label} <span aria-hidden="true">↗</span></a>' if on else label


def tone(x: float) -> str:
    return "up" if x > 0 else "down" if x < 0 else "flat"


RECENT_DAYS = 30  # '최근 한 달' 승률 기간


DRAW_PCT = 1.0  # 2026-12-07 사용자 요청: 수익률 0 ~ +1% 미만은 무승부


def win_stats(trades: list[tuple], days: int | None = None) -> dict:
    """trades = [(날짜 'YYYY-MM-DD', 손익, 수익률%), ...] → 건수·승·무·패·승률(승 ÷ 전체)·손익 합.
    수익률 0 ~ DRAW_PCT 미만은 무승부, 0 미만은 패. days 를 주면 오늘부터 그 기간만."""
    if days is not None:
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        trades = [t for t in trades if t[0] >= since]
    n = len(trades)
    wins = sum(1 for t in trades if t[2] >= DRAW_PCT)
    losses = sum(1 for t in trades if t[2] < 0)
    return {"n": n, "wins": wins, "draws": n - wins - losses, "losses": losses,
            "rate": wins / n * 100 if n else None, "pnl": sum(t[1] for t in trades)}


def wdl(s: dict) -> str:
    return f'{s["wins"]}승 {s["draws"]}무 {s["losses"]}패'



def rate_txt(s: dict) -> str:
    return f'{s["rate"]:.0f}%' if s["rate"] is not None else "-"


def win_fact(trades: list[tuple[str, float]], unit: str = "원") -> str:
    """요약 칸: 전체 승률 + 최근 한 달 승률·손익."""
    a, r = win_stats(trades), win_stats(trades, RECENT_DAYS)
    digits = 2 if unit == "USDT" else 0
    recent = (f'최근 {RECENT_DAYS}일 {rate_txt(r)} ({wdl(r)}) · {signed(r["pnl"], "", digits)}{"" if unit == "USDT" else unit}'
              if r["n"] else f"최근 {RECENT_DAYS}일 거래 없음")
    return (f'<div><dt>승률 (전체)</dt><dd>{rate_txt(a)}<small>{wdl(a)} · {esc(recent)}</small></dd></div>')


def short_dt(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return esc(iso or "-")


# ------------------------------------------------------------------ 토스
def toss_section(links: bool = False, sell: bool = False) -> tuple[str, str, dict]:
    snap = read_json(ROOT / "state" / "매매현황.json") or {}
    state = read_json(ROOT / "state" / "state.json") or {}
    sl, tp = float(snap.get("stop_loss_pct") or 4.7), float(snap.get("take_profit_pct") or 20)
    prices = {p["symbol"]: p.get("last_price") for p in snap.get("positions", [])}
    positions = list((state.get("positions") or {}).values()) or snap.get("positions", [])
    history = state.get("history") or snap.get("history") or []
    live = env_flag(ROOT / ".env", "DRY_RUN") is False

    equity, equity_day = None, ""
    for line in reversed(read_lines(ROOT / "logs" / "tossbot.log")):
        m = re.search(r"^(\d{4}-\d{2}-\d{2}).*봇 평가금액 ([\d,]+)원", line)
        if m:
            equity_day, equity = m.group(1), float(m.group(2).replace(",", ""))
            break

    rows, cost_sum, value_sum = [], 0.0, 0.0
    for p in positions:
        entry, qty = float(p["entry_price"]), int(p["quantity"])
        last = float(prices.get(p["symbol"]) or p.get("last_price") or entry)
        ret = (last / entry - 1) * 100
        pnl = (last - entry) * qty
        cost_sum += entry * qty
        value_sum += last * qty
        rsi = p.get("kind") == "rsi"
        lo, hi = (-10.0, 10.0) if rsi else (-sl, tp)
        pos_pct = min(100.0, max(0.0, (ret - lo) / (hi - lo) * 100))
        zero_pct = (0 - lo) / (hi - lo) * 100
        gauge = (f'<div class="gauge" role="img" aria-label="손절 {lo:g}% 부터 {hi:g}% 사이에서 현재 {ret:+.1f}%">'
                 f'<span class="g-zero" style="left:{zero_pct:.1f}%"></span>'
                 f'<span class="g-dot {tone(ret)}" style="left:{pos_pct:.1f}%"></span></div>'
                 f'<div class="g-ends"><span>손절 {won(entry * (1 + lo / 100))}</span>'
                 f'<span>{"RSI 50↑ 매도" if rsi else "익절 " + won(entry * (1 + hi / 100))}</span></div>')
        rows.append(
            f'<tr><th scope="row">{chart_link(links, "/chart/toss/%s/%s" % (p["symbol"], str(p.get("opened_at", ""))[:10]), esc(p["name"]))}<small>{esc(p["symbol"])}</small></th>'
            f'<td><span class="tag">{"RSI" if rsi else "신고가"}</span></td>'
            f'<td class="num">{qty}</td><td class="num">{won(entry)}</td><td class="num">{won(last)}</td>'
            f'<td class="num {tone(ret)}">{signed(ret, "%", 2)}</td>'
            f'<td class="num {tone(pnl)}">{signed(pnl)}</td>'
            f'<td class="num">{int(p.get("hold_days", 0))}일</td><td class="gcell">{gauge}</td>'
            + (f'<td><button type="button" class="sellbtn" data-sell="{esc(p["symbol"])}" data-name="{esc(p["name"])}" '
               f'data-qty="{qty}">팔기</button></td>' if sell else '') + '</tr>')

    unreal = value_sum - cost_sum
    unreal_pct = unreal / cost_sum * 100 if cost_sum else 0.0
    realized = sum((float(h["exit_price"]) - float(h["entry_price"])) * int(h.get("quantity", 0)) for h in history)
    base = env_num(ROOT / ".env", "TOTAL_BUDGET") or 1_000_000  # 봇에 배정한 금액 (tossbot 기본 100만원)
    first = min((str(x.get("opened_at", ""))[:10] for x in list(history) + list(positions) if x.get("opened_at")), default="")
    acct = {"name": "토스 스윙 봇", "since": first, "base": base, "pnl": realized + unreal, "unit": "원",
            "n": len(history), "note": f"실현 {signed(realized)} + 보유 평가 {signed(unreal)}",
            "trades": [(str(h.get("closed_at", ""))[:10], (float(h["exit_price"]) - float(h["entry_price"])) * int(h.get("quantity", 0)), float(h.get("return_pct") or 0)) for h in history]}

    reasons = {"STOP_LOSS": "손절", "TAKE_PROFIT": "익절", "RSI_EXIT": "RSI 매도", "MAX_HOLD": "보유 기간 끝", "MANUAL": "직접 매도"}
    hist_rows = [
        f'<tr><th scope="row">{chart_link(links, "/chart/toss/%s/%s" % (h["symbol"], str(h.get("opened_at", ""))[:10]), esc(h["name"]))}<small>{esc(h["symbol"])}</small></th>'
        f'<td><span class="tag">{"RSI" if h.get("kind") == "rsi" else "신고가"}</span></td>'
        f'<td class="num">{int(h.get("quantity", 0))}</td><td class="num">{won(h["entry_price"])}</td>'
        f'<td class="num">{won(h["exit_price"])}</td>'
        f'<td class="num {tone(h["return_pct"])}">{signed(h["return_pct"], "%", 2)}</td>'
        f'<td class="num {tone(h["return_pct"])}">{signed((h["exit_price"] - h["entry_price"]) * h.get("quantity", 0))}</td>'
        f'<td>{esc(reasons.get(h.get("reason"), h.get("reason", "")))}</td><td class="num">{short_dt(h.get("closed_at"))}</td></tr>'
        for h in reversed(history)]

    price_note = f'현재가는 {short_dt(snap.get("generated_at"))} 조회 값' if snap.get("generated_at") else "현재가 조회 기록 없음 (매수가로 표시)"
    summary = (
        f'<dl class="facts">'
        f'<div><dt>봇 평가금액</dt><dd>{won(equity) + "원" if equity else "-"}<small>{esc(equity_day)} 매수 때</small></dd></div>'
        f'<div><dt>보유</dt><dd>{len(positions)}종목<small>최대 {int(snap.get("num_stocks") or 10)}</small></dd></div>'
        f'<div><dt>평가손익</dt><dd class="{tone(unreal)}">{signed(unreal)}원<small>{signed(unreal_pct, "%", 2)}</small></dd></div>'
        f'<div><dt>실현손익</dt><dd class="{tone(realized)}">{signed(realized)}원<small>끝난 거래 {len(history)}건</small></dd></div>'
        + win_fact(acct["trades"])
        + ret_fact(realized + unreal, base, f"시작 {won(base)}원 대비 · 실현+평가")
        + '</dl>')
    body = (
        f'<h3>보유 종목</h3><p class="note">{esc(price_note)}. 막대는 손절선과 익절선 사이에서 지금 위치, 세로선이 매수가입니다.</p>'
        f'<div class="scroll"><table><thead><tr><th>종목</th><th>구분</th><th class="num">수량</th><th class="num">매수가</th>'
        f'<th class="num">현재가</th><th class="num">수익률</th><th class="num">평가손익</th><th class="num">보유</th>'
        f'<th>손절 ↔ 익절</th>{"<th>즉시 매도</th>" if sell else ""}</tr></thead>'
        f'<tbody>{"".join(rows) or empty_row(10 if sell else 9, "보유 종목 없음")}</tbody></table></div>'
        + fold("toss-hist", "끝난 거래", f"{len(history)}건 · 실현 {signed(realized)}원",
               f'<div class="scroll"><table><thead><tr><th>종목</th><th>구분</th><th class="num">수량</th>'
               f'<th class="num">매수가</th><th class="num">매도가</th><th class="num">수익률</th><th class="num">손익</th>'
               f'<th>사유</th><th class="num">매도 시각</th></tr></thead><tbody>{"".join(hist_rows) or empty_row(9, "아직 끝난 거래 없음")}</tbody></table></div>'))
    return bot_block("toss", "토스 스윙 봇", "국내 주식 · 20일 신고가 + RSI 평균회귀 · 15:10 종가 매수",
                     live, summary, body), ("실전" if live else "드라이런"), acct


def empty_row(cols: int, text: str) -> str:
    return f'<tr><td colspan="{cols}" class="empty">{esc(text)}</td></tr>'


def fold(key: str, title: str, info: str, inner: str) -> str:
    """끝난 거래 표를 접었다 펴는 칸 (기본 접힘, 펼친 상태는 브라우저가 기억 — build 끝의 스크립트)."""
    return (f'<details class="fold" data-fold="{esc(key)}"><summary><h3>{esc(title)}</h3>'
            f'<span>{esc(info)}</span></summary>{inner}</details>')


# ------------------------------------------------------------------ 키움
KW_STATUS = {"watch": "감시 중", "bought": "매수", "skip_gap": "갭상승 뒤 조건 안 맞음", "missed_chase": "너무 올라 추격 안 함",
             "full": "자리 다 참", "too_expensive": "금액 부족", "expired": "돌파 없이 시간 끝"}
KW_TRADE = {"pending": "주문 중", "open": "보유", "closing": "매도 중", "closed": "끝", "canceled": "취소"}


def kiwoom_section(links: bool = False) -> tuple[str, str, dict]:
    days = sorted((ROOT / "state_kiwoom").glob("daytrade_*.json"))
    states = [s for s in (read_json(p) for p in days) if s]
    latest = states[-1] if states else {}
    dry = env_flag(ROOT / ".env.kiwoom", "KIWOOM_DRY_RUN")
    live = dry is False
    logs = read_lines(ROOT / "state_kiwoom" / "daytrade.log")
    setting = next((l.split("설정: ", 1)[1] for l in reversed(logs) if "설정: " in l), "")
    waiting = next((l.split(" ", 2)[2] for l in reversed(logs) if "다음 실행" in l), "")
    orderable = next((re.search(r"^\d{4}-(\d{2}-\d{2} \d{2}:\d{2}).*주문가능금액\(9시 직후\) ([\d,]+)원", l)
                      for l in reversed(logs) if "9시 직후" in l), None)

    day = latest.get("date", "")
    day_txt = f"{day[:4]}-{day[4:6]}-{day[6:]}" if len(day) == 8 else "-"
    cand_rows = [
        f'<tr><th scope="row">{chart_link(links, "/chart/kiwoom/%s/%s" % (c["code"], day), esc(c["name"]))}<small>{esc(c["code"])}</small></th>'
        f'<td class="num up">{signed(c["prev_change"], "%", 1)}</td><td class="num">{won(c["prev_close"])}</td>'
        f'<td>{esc(KW_STATUS.get(c.get("status"), c.get("status", "")))}</td></tr>'
        for c in latest.get("candidates", [])]

    trade_rows, total_pnl, n_trades, wl = [], 0.0, 0, []
    for s in reversed(states):
        d = s.get("date", "")
        for t in s.get("trades", []):
            qty, entry, exit_px = int(t.get("qty") or 0), float(t.get("entry_price") or 0), float(t.get("exit_price") or 0)
            if not qty:
                continue
            n_trades += 1
            ret = (exit_px / entry - 1) * 100 if entry and exit_px else 0.0
            pnl = (exit_px - entry) * qty if exit_px else 0.0
            total_pnl += pnl
            if exit_px:
                wl.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", pnl, ret))
            trade_rows.append(
                f'<tr><td class="num">{d[4:6]}-{d[6:]}</td><th scope="row">{chart_link(links, "/chart/kiwoom/%s/%s" % (t["code"], d), esc(t["name"]))}<small>{esc(t["code"])}</small></th>'
                f'<td class="num">{qty}</td><td class="num">{won(entry)}</td>'
                f'<td class="num">{won(exit_px) if exit_px else "-"}</td>'
                f'<td class="num {tone(ret)}">{signed(ret, "%", 2) if exit_px else "-"}</td>'
                f'<td class="num {tone(pnl)}">{signed(pnl) if exit_px else "-"}</td>'
                f'<td>{esc(t.get("exit_reason") or KW_TRADE.get(t.get("status"), ""))}</td></tr>')

    # 2026-12-07 사용자 요청: ETF 오버나이트(10-15 부터 꺼 둠)는 페이지에서 뺌 — 손익·승률은 단타만

    equity = float(latest.get("equity") or 0)
    both = total_pnl
    first = next((s for s in states if float(s.get("equity") or 0) > 0), {})
    base = float(first.get("equity") or 0)  # 기록이 시작된 날의 평가금액
    fd = first.get("date", "")
    acct = {"name": "키움 단타 봇", "since": f"{fd[:4]}-{fd[4:6]}-{fd[6:]}" if len(fd) == 8 else "", "base": base,
            "pnl": both, "unit": "원", "n": n_trades, "note": "단타만 (ETF 오버나이트 제외)", "trades": wl}
    summary = (
        f'<dl class="facts">'
        f'<div><dt>평가금액</dt><dd>{won(equity) + "원" if equity else "-"}<small>{esc(day_txt)} 기준</small></dd></div>'
        f'<div><dt>주문가능금액</dt><dd>{orderable.group(2) + "원" if orderable else "-"}<small>{esc(orderable.group(1)) + " 봇이 조회" if orderable else "조회 기록 없음"}</small></dd></div>'
        f'<div><dt>단타 손익</dt><dd class="{tone(total_pnl)}">{signed(total_pnl)}원<small>{n_trades}건 · 기록 {len(states)}일 · 수수료·세금 전</small></dd></div>'
        + win_fact(wl)
        + ret_fact(both, base, f"시작 {won(base)}원 대비" if base else "시작 금액 기록 없음")
        + '</dl>')
    body = (
        (f'<p class="note">{esc(setting)}</p>' if setting else "")
        + (f'<p class="note">봇 창: {esc(waiting)}</p>' if waiting else "")
        + f'<h3>{esc(day_txt)} 대상 종목</h3><div class="scroll"><table><thead><tr><th>종목</th><th class="num">전일 상승률</th>'
          f'<th class="num">전일 종가</th><th>결과</th></tr></thead><tbody>{"".join(cand_rows) or empty_row(4, "대상 종목 없음")}</tbody></table></div>'
        + fold("kiwoom-day", "단타 거래 내역", f"{n_trades}건 · {signed(total_pnl)}원",
               f'<div class="scroll"><table><thead><tr><th class="num">날짜</th><th>종목</th><th class="num">수량</th>'
               f'<th class="num">매수가</th><th class="num">매도가</th><th class="num">수익률</th><th class="num">손익</th><th>상태</th></tr></thead>'
               f'<tbody>{"".join(trade_rows) or empty_row(8, "아직 거래 없음")}</tbody></table></div>'))
    return bot_block("kiwoom", "키움 단타 봇", "국내 주식 · 전일 +20% 종목 종가 재돌파 · 9:05 까지 매수, 12시 정리",
                     live, summary, body), ("실전" if live else "드라이런"), acct


# ------------------------------------------------------------------ 바이낸스
BN_REASON = {"target": "익절", "stop": "손절", "time": "시간 정리", "night": "종가 매매 · 장 시작 정리", "night_stop": "종가 매매 · 손절"}
BN_PHASE = {"new": "준비 중", "watch": "신호 감시 중", "position": "보유 중", "done": "끝"}
BN_SINCE = "2026-11-27"  # 2026-12-02 사용자 요청: 이날(증거금 100달러 x 3배로 바꾼 날)부터의 기록만 보여 줌


def binance_section(links: bool = False) -> tuple[str, str, dict]:
    sdir = ROOT / "state_binance"
    dry = env_flag(ROOT / ".env.binance", "BINANCE_DRY_RUN")
    live = dry is False
    logs = read_lines(sdir / "bot.log")
    waiting = next((l.split(" ", 2)[2] for l in reversed(logs) if "다음 실행" in l), "")
    mode_line = next((l.split(" ", 2)[2] for l in reversed(logs) if "주문 모드" in l), "")

    top, top_day = [], ""
    for line in reversed(logs):
        m = re.search(r"전날\((\d{4}-\d{2}-\d{2})\) 거래대금 상위 \d+: (.+)$", line)
        if m:
            top_day = m.group(1)
            for part in m.group(2).split(", "):
                pm = re.match(r"(\w+?)USDT ([\d,]+)M", part.strip())
                if pm:
                    top.append((pm.group(1), float(pm.group(2).replace(",", ""))))
            break
    peak = max((v for _, v in top), default=1.0)
    bars = "".join(
        f'<li><span class="b-name">{esc(sym)}</span><span class="b-track"><span class="b-fill" style="width:{v / peak * 100:.1f}%"></span></span>'
        f'<span class="b-val">{v:,.0f}M</span></li>' for sym, v in top)

    days = [d for d in sorted(sdir.glob("day_*.json")) if d.stem[4:] >= BN_SINCE]
    latest = read_json(days[-1]) if days else None
    open_rows = []
    if latest:
        for sym, p in (latest.get("positions") or {}).items():
            if p.get("result"):
                continue
            side = "롱" if p.get("side", 1) > 0 else "숏"
            open_rows.append(
                f'<tr><th scope="row">{esc(sym.replace("USDT", ""))}</th><td>{side}</td><td class="num">{esc(p.get("qty", "-"))}</td>'
                f'<td class="num">{esc(p.get("entry", "-"))}</td><td class="num">{esc(p.get("stop", "-"))}</td>'
                f'<td class="num">{esc(p.get("tp", "-"))}</td></tr>')

    night = (read_json(sdir / "overnight.json") or {}).get("positions") or {}
    for sym, p in night.items():
        open_rows.append(
            f'<tr><th scope="row">{esc(sym.replace("USDT", ""))}<small>종가 매매 {esc(p.get("day", ""))}</small></th><td>롱</td>'
            f'<td class="num">{esc(p.get("qty", "-"))}</td><td class="num">{esc(p.get("entry", "-"))}</td>'
            f'<td class="num">{esc(p.get("stop", "-"))}</td><td class="num">다음 9:30</td></tr>')

    trade_rows, total, n = [], 0.0, 0
    try:
        with open(sdir / "trades.csv", newline="", encoding="utf-8") as fh:
            trades = [t for t in csv.DictReader(fh) if t.get("day", "") >= BN_SINCE]
    except OSError:
        trades = []
    for t in reversed(trades):
        ret, pnl = float(t.get("ret_pct") or 0), float(t.get("pnl") or 0)
        n += 1
        total += pnl
        side = "롱" if float(t.get("side") or 1) > 0 else "숏"
        name = esc(t.get("symbol", "").replace("USDT", ""))
        if links and re.fullmatch(r"[A-Z0-9]+", t.get("symbol", "")) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", t.get("day", "")):
            kind = "night" if str(t.get("reason", "")).startswith("night") else "day"
            name = f'<a href="/chart/binance/{t["symbol"]}/{t["day"]}/{kind}">{name} <span aria-hidden="true">↗</span></a>'
        trade_rows.append(
            f'<tr><td class="num">{esc(t.get("day", "")[5:])}</td><th scope="row">{name}'
            f'<small>{"드라이런" if t.get("mode") == "dry" else "실전"}</small></th><td>{side}</td>'
            f'<td class="num">{esc(t.get("qty", ""))}</td><td class="num">{esc(t.get("entry", ""))}</td>'
            f'<td class="num">{esc(t.get("exit", ""))}</td><td class="num {tone(ret)}">{signed(ret, "%", 2)}</td>'
            f'<td class="num {tone(pnl)}">{signed(pnl, "", 2)}</td><td>{esc(BN_REASON.get(t.get("reason"), t.get("reason", "")))}</td></tr>')

    phase = BN_PHASE.get((latest or {}).get("phase"), "첫 실행 대기")
    margin = env_num(ROOT / ".env.binance", "BN_MAX_MARGIN") or 0
    lev_now = env_num(ROOT / ".env.binance", "BN_LEVERAGE") or 5
    size = f"증거금 최대 {margin:g}달러 x {lev_now:g}배" if margin else f"평가금액 x {lev_now:g}배"
    # 11-27 부터는 종목마다 증거금 100달러(상한) 고정이라 그 금액을 시작 금액으로 봄
    base = margin
    acct = {"name": "바이낸스 FVG 봇", "since": BN_SINCE, "base": base, "pnl": total,
            "unit": "USDT", "n": n, "note": f"{BN_SINCE} 부터 · 시작 금액 = 종목당 증거금 {margin:g}달러",
            "trades": [(t.get("day", ""), float(t.get("pnl") or 0), float(t.get("ret_pct") or 0)) for t in trades]}
    summary = (
        f'<dl class="facts">'
        f'<div><dt>오늘 상태</dt><dd>{esc(phase)}<small>{esc((latest or {}).get("day", "기록 없음"))}</small></dd></div>'
        f'<div><dt>보유 포지션</dt><dd>{len(open_rows)}개<small>하루 최대 2종목</small></dd></div>'
        f'<div><dt>거래</dt><dd>{n}건<small>{BN_SINCE[5:]} 부터 · 기록 {len(days)}일</small></dd></div>'
        f'<div><dt>손익 (USDT)</dt><dd class="{tone(total)}">{signed(total, "", 2)}<small>수수료 전</small></dd></div>'
        + win_fact(acct["trades"], "USDT")
        + ret_fact(total, base, f"종목당 증거금 {base:g} USDT 대비" if base else "시작 금액 기록 없음")
        + '</dl>')
    body = (
        (f'<p class="note">{esc(mode_line)}</p>' if mode_line else "")
        + (f'<p class="note">봇 창: {esc(waiting)}</p>' if waiting else "")
        + (f'<h3>감시 대상 — {esc(top_day)} 거래대금 상위 {len(top)}</h3><ol class="bars">{bars}</ol>'
           f'<p class="note">단위 M = 백만 USDT. 이 중 첫 5분봉 뒤 FVG 신호가 먼저 닿는 2종목까지 진입합니다.</p>' if top else "")
        + f'<h3>보유 포지션</h3><div class="scroll"><table><thead><tr><th>종목</th><th>방향</th><th class="num">수량</th>'
          f'<th class="num">진입가</th><th class="num">손절</th><th class="num">익절</th></tr></thead>'
          f'<tbody>{"".join(open_rows) or empty_row(6, "보유 포지션 없음")}</tbody></table></div>'
        + fold("binance-hist", "거래 내역", f"{n}건 · {signed(total, '', 2)} USDT",
               f'<div class="scroll"><table><thead><tr><th class="num">날짜</th><th>종목</th><th>방향</th>'
               f'<th class="num">수량</th><th class="num">진입가</th><th class="num">청산가</th><th class="num">수익률</th>'
               f'<th class="num">손익</th><th>사유</th></tr></thead><tbody>{"".join(trade_rows) or empty_row(9, "아직 거래 없음")}</tbody></table></div>'))
    return bot_block("binance", "바이낸스 FVG 봇", f"미국 주식 선물 · 첫 5분봉 + 1분봉 FVG · 하루 2종목 · {size} · 15:20 정리",
                     live, summary, body), ("실전" if live else "드라이런"), acct


# ------------------------------------------------------------------ 바이낸스 스플릿
def kst(utc: str) -> str:
    """trades.csv 의 UTC 시각 → 한국 시각 'MM-DD HH:MM'."""
    try:
        return (datetime.fromisoformat(utc) + timedelta(hours=9)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return esc(utc or "-")


def split_section(links: bool = False) -> tuple[str, str, dict]:
    sdir = ROOT / "state_binance_split"
    env = ROOT / ".env.binance_split"
    live = env_flag(env, "BINANCE_DRY_RUN") is False
    st = read_json(sdir / "state.json") or {}
    capital = env_num(env, "SP_CAPITAL") or 0.0
    drop = env_num(env, "SP_REENTRY_DROP")
    drop = 2.0 if drop is None else drop
    logs = read_lines(sdir / "bot.log")
    mode_line = next((l.split(" ", 2)[2] for l in reversed(logs) if "주문 모드" in l), "")
    try:
        with open(sdir / "trades.csv", newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("mode") == ("live" if live else "dry")]
    except OSError:
        rows = []

    # 사이클별로 묶기
    cycles: dict[int, dict] = {}
    for r in rows:
        try:
            c = int(r["cycle"])
            k, px, pnl = int(r["k"] or 0), float(r["price"]), float(r["pnl"])
        except (KeyError, ValueError):
            continue
        cy = cycles.setdefault(c, {"start": r["time"], "end": r["time"], "first": None, "deep": 0, "buys": 0, "tps": 0,
                                   "stop": False, "pnl": 0.0})
        cy["end"] = r["time"]
        cy["pnl"] += pnl
        if r["event"] == "buy":
            cy["buys"] += 1
            cy["deep"] = max(cy["deep"], k)
            if k == 1 and cy["first"] is None:
                cy["first"] = px
        elif r["event"] == "tp":
            cy["tps"] += 1
        elif r["event"] == "stop":
            cy["stop"] = True

    cur = int(st.get("cycle") or 0)
    held = [h for h in (st.get("held") or []) if h]
    waiting = st.get("waiting_high") is not None
    cyc_rows, done_rows, done_pnl = [], [], 0.0
    for c in sorted(cycles, reverse=True):
        cy = cycles[c]
        if cy["stop"]:
            result = "손절"
        elif c == cur and not waiting:
            result = f"진행 중 · {len(held)}차수 보유"
        else:
            result = "전 차수 익절"
        if not result.startswith("진행"):
            done_pnl += cy["pnl"]
        (cyc_rows if result.startswith("진행") else done_rows).append(
            f'<tr><th scope="row">{c}</th><td class="num">{kst(cy["start"])}</td>'
            f'<td class="num">{"-" if result.startswith("진행") else kst(cy["end"])}</td>'
            f'<td class="num">{cy["first"]:.2f}</td><td class="num">{cy["deep"]}차</td>'
            f'<td class="num">{cy["buys"]}</td><td class="num">{cy["tps"]}</td>'
            f'<td class="num {tone(cy["pnl"])}">{signed(cy["pnl"], "", 4)}</td><td>{esc(result)}</td></tr>'
            if cy["first"] is not None else "")

    def table(trs: list[str], empty: str) -> str:
        return ('<div class="scroll"><table><thead><tr><th>사이클</th><th class="num">시작</th><th class="num">끝</th>'
                '<th class="num">1차 가격</th><th class="num">가장 깊이</th><th class="num">매수</th><th class="num">익절</th>'
                f'<th class="num">손익</th><th>결과</th></tr></thead><tbody>{"".join(trs) or empty_row(9, empty)}</tbody></table></div>')

    stake = float(st.get("stake") or 0)
    pnl = stake - capital if capital and stake else sum(cy["pnl"] for cy in cycles.values())
    tps, stops = int(st.get("tps") or 0), int(st.get("stops") or 0)
    if st.get("ended"):
        now_txt, now_sub = "멈춤", st["ended"]
    elif st.get("paused"):
        now_txt, now_sub = "새 주문 멈춤", st["paused"]
    elif waiting:
        trig = float(st["waiting_high"]) * (1 - drop / 100)
        entry = next((o for o in (st.get("orders") or {}).values() if o.get("kind") == "entry"), None)
        now_txt = "재진입 대기"
        now_sub = f"고점 {float(st['waiting_high']):.2f} → {trig:.2f} 에서 1차" + (f" (지정가 {entry['price']:.2f} 걸림)" if entry else "")
    elif cur:
        deep = max((i + 1 for i, h in enumerate(st.get("held") or []) if h), default=0)
        now_txt = f"사이클 {cur} · {len(held)}차수 보유"
        now_sub = f"1차 {float(st.get('start_price') or 0):.2f} · 가장 깊은 {deep}차 · 간격 {float(st.get('step') or 0):.4f}"
    else:
        now_txt, now_sub = "첫 실행 대기", ""
    avg = (sum(h["price"] * h["qty"] for h in held) / sum(h["qty"] for h in held)) if held else 0.0
    acct = {"name": "바이낸스 스플릿 봇", "since": kst(rows[0]["time"])[:5] if rows else "", "base": capital, "pnl": pnl,
            "unit": "USDT", "n": tps + stops, "note": "장부 기준 (지정가 0.02%·시장가 0.05% 수수료 포함, 펀딩비 제외)"}
    summary = (
        f'<dl class="facts">'
        f'<div><dt>지금</dt><dd>{esc(now_txt)}<small>{esc(now_sub)}</small></dd></div>'
        f'<div><dt>보유</dt><dd>{sum(h["qty"] for h in held):g}개<small>{"평균 " + format(avg, ".2f") if held else "보유 없음"}</small></dd></div>'
        f'<div><dt>장부 금액</dt><dd>{stake:,.2f}<small>시작 {capital:g} USDT</small></dd></div>'
        f'<div><dt>손익 (USDT)</dt><dd class="{tone(pnl)}">{signed(pnl, "", 2)}<small>익절 {tps}번 · 손절 {stops}번 · 사이클 {len(cycles)}</small></dd></div>'
        + ret_fact(pnl, capital, f"시작 {capital:g} USDT 대비 (수수료 포함)" if capital else "시작 금액 기록 없음")
        + '</dl>')
    body = (
        (f'<p class="note">{esc(mode_line)}</p>' if mode_line else "")
        + f'<h3>사이클별 요약</h3><p class="note">사이클 = 1차를 사서 모든 차수가 익절되거나 손절될 때까지. '
          f'손익은 그 사이클의 익절·손절 손익에서 매수 수수료를 뺀 값입니다. 시각은 한국 시각.</p>'
        + table(cyc_rows, "진행 중인 사이클 없음 (재진입 대기)")
        + fold("split-done", "끝난 사이클", f"{len(done_rows)}개 · {signed(done_pnl, '', 4)} USDT",
               table(done_rows, "아직 끝난 사이클 없음")))
    return bot_block("split", "바이낸스 스플릿 봇", "SOXL 무기한 선물 · 박스 10% 20분할 3배 · 차수마다 1간격 익절 · 전 차수 익절 뒤 고점 -2% 재진입",
                     live, summary, body), ("실전" if live else "드라이런"), acct


# ------------------------------------------------------------------ 토스 스플릿 (229200)
TOSS_SPLIT_INIT_AVG = 14176  # 스플릿 시작 전 계좌 평균 단가 (8주) — 1~8차 차수 자리로 나눠 기록함


def toss_split_section(links: bool = False) -> tuple[str, str, dict]:
    env = ROOT / ".env"
    sym = "229200"
    st = read_json(ROOT / "state" / f"split_{sym}.json") or {}
    snap = read_json(ROOT / "state" / "매매현황.json") or {}
    live = env_flag(env, "DRY_RUN") is False and env_flag(env, "SPLIT_ENABLED") is not False
    gap = int(st.get("gap") or 0)
    lots = sorted(st.get("lots") or [], key=lambda x: x["level"])
    held = [x for x in lots if int(x.get("qty") or 0) > 0]
    hist = st.get("history") or []
    realized = float(st.get("realized") or 0)

    sp = snap.get("split_price") or {}
    last = float(sp.get("last_price") or 0)
    price_note = f'{short_dt(snap.get("generated_at"))} 조회' if last else "조회 안 됨 · 마지막 체결가"
    if not last:
        last = float(hist[-1]["price"]) if hist else 0.0

    qty = sum(int(x["qty"]) for x in held)
    cost = sum(float(x.get("cost") or x["price"]) * int(x["qty"]) for x in held)
    value = last * qty
    unreal = value - cost
    avg = cost / qty if qty else 0.0
    be = (cost - realized) / qty if qty else 0.0  # 지금 다 팔아도 본전인 가격 (확정 수익 반영, 수수료 전)
    total = realized + unreal

    def tp_price(x: dict) -> int:
        return int(x["price"]) + int(x.get("gap") or gap)

    bo, so = st.get("buy_order"), st.get("sell_order")
    rows = []
    for x in held:
        lv, q = int(x["level"]), int(x["qty"])
        c = float(x.get("cost") or x["price"])
        ret = (last / c - 1) * 100 if c else 0.0
        src = "기존 보유" if lv <= 8 else "수동 매수" if (lv <= 13 and abs(c - 11910) < 1) else "봇 매수"
        mark = ' <span class="tag">익절 주문 중</span>' if so and int(so.get("level", 0)) == lv else ""
        rows.append(
            f'<tr><th scope="row">{lv}차</th><td><span class="tag">{src}</span></td>'
            f'<td class="num">{won(x["price"])}</td><td class="num">{won(c)}</td><td class="num">{q}</td>'
            f'<td class="num">{won(tp_price(x))}{mark}</td>'
            f'<td class="num {tone(ret)}">{signed(ret, "%", 2)}</td>'
            f'<td class="num {tone((last - c) * q)}">{signed((last - c) * q)}</td></tr>')

    orders = []
    if bo:
        orders.append(f'{int(bo["level"])}차 매수 {won(bo["price"])}원')
    if so:
        orders.append(f'{int(so["level"])}차 익절 {won(so["price"])}원')
    nxt = next((x for x in lots if not int(x.get("qty") or 0)), None)
    low = held[-1] if held else None

    days: dict[str, list] = {}
    for h in hist:
        d = days.setdefault(str(h["at"])[:10], [0, 0, 0.0])
        if h["side"] == "BUY":
            d[0] += int(h.get("qty") or 0)
        else:
            d[1] += int(h.get("qty") or 0)
            d[2] += float(h.get("pnl") or 0)
    day_rows = [f'<tr><th scope="row">{d[5:]}</th><td class="num">{v[0]}</td><td class="num">{v[1]}</td>'
                f'<td class="num {tone(v[2])}">{signed(v[2])}</td></tr>' for d, v in sorted(days.items(), reverse=True)]
    trade_rows = [
        f'<tr><th scope="row">{short_dt(h["at"])}</th><td>{"매수" if h["side"] == "BUY" else "익절"}</td>'
        f'<td class="num">{int(h["level"])}차</td><td class="num">{int(h.get("qty") or 0)}</td><td class="num">{won(h["price"])}</td>'
        f'<td class="num {tone(float(h.get("pnl") or 0))}">{signed(float(h["pnl"])) if h.get("pnl") is not None else "-"}</td>'
        f'<td><small>{esc(h.get("note", ""))}</small></td></tr>' for h in reversed(hist)]
    n_sell = sum(1 for h in hist if h["side"] == "SELL")

    split_wl = []  # 수익률 = 손익 ÷ 매수 원가 (매도가 x 수량 - 손익)
    for h in hist:
        if h["side"] == "SELL":
            pl = float(h.get("pnl") or 0)
            buy = float(h["price"]) * int(h.get("qty") or 0) - pl
            split_wl.append((str(h["at"])[:10], pl, pl / buy * 100 if buy > 0 else 0.0))
    if st.get("paused"):
        now_txt, now_sub = "멈춤", st["paused"]
    else:
        now_txt, now_sub = f"{len(held)}차수 보유", " · ".join(orders) or "걸린 주문 없음"
    summary = (
        '<dl class="facts">'
        f'<div><dt>지금</dt><dd>{esc(now_txt)}<small>{esc(now_sub)}</small></dd></div>'
        f'<div><dt>현재가</dt><dd>{won(last)}<small>{esc(price_note)}</small></dd></div>'
        f'<div><dt>손익분기가</dt><dd class="{tone(last - be)}">{won(be)}<small>현재가 대비 {signed((be / last - 1) * 100 if last else 0, "%", 2)} · 평균 단가 {won(avg)}</small></dd></div>'
        f'<div><dt>보유</dt><dd>{qty}주<small>원가 {won(cost)} · 평가 {won(value)}</small></dd></div>'
        f'<div><dt>평가손익</dt><dd class="{tone(unreal)}">{signed(unreal)}원<small>{signed(unreal / cost * 100 if cost else 0, "%", 2)}</small></dd></div>'
        f'<div><dt>확정 수익</dt><dd class="{tone(realized)}">{signed(realized)}원<small>익절 {n_sell}번</small></dd></div>'
        f'<div><dt>합계</dt><dd class="{tone(total)}">{signed(total)}원<small>확정 + 평가</small></dd></div>'
        + win_fact(split_wl)
        + '</dl>')
    where = (f'다음 매수 {nxt["level"]}차 {won(nxt["price"])}원' if nxt else "모든 차수 보유") + (
        f' · 가장 아래 보유 {low["level"]}차 익절가 {won(tp_price(low))}원' if low else "")
    body = (
        f'<p class="note">{esc(where)}. 손익분기가 = (보유 원가 - 확정 수익) ÷ 보유 수량 — 가격이 이 위면 스플릿 전체(기존 8주 포함)가 이익입니다. 수수료 전.</p>'
        f'<h3>차수별 보유</h3><p class="note">스플릿 전부터 갖고 있던 8주(실제 평균 {won(TOSS_SPLIT_INIT_AVG)}원)는 '
        f'1~8차 자리(15,540 ~ 12,810원, 390원 간격)에 들어간 것으로 정리했습니다 — 8주 원가 합계 113,400원으로 실제(113,408원)와 같습니다. '
        f'9~13차는 10-30 종가에 수동으로 산 11,910원이 실제 매수가입니다. 익절가 = 차수 자리 + 간격.</p>'
        '<div class="scroll"><table><thead><tr><th>차수</th><th>구분</th><th class="num">차수 자리</th>'
        '<th class="num">실제 매수가</th><th class="num">수량</th><th class="num">익절가</th>'
        '<th class="num">수익률</th><th class="num">평가손익</th></tr></thead>'
        f'<tbody>{"".join(rows) or empty_row(8, "보유 없음")}</tbody></table></div>'
        + fold("tsplit-days", "날짜별 매매", f"{len(days)}일 · 확정 {signed(realized)}원",
               '<div class="scroll"><table><thead><tr><th>날짜</th><th class="num">매수(주)</th><th class="num">익절(주)</th>'
               f'<th class="num">확정 수익</th></tr></thead><tbody>{"".join(day_rows) or empty_row(4, "아직 없음")}</tbody></table></div>')
        + fold("tsplit-trades", "체결 내역", f"{len(hist)}건",
               '<div class="scroll"><table><thead><tr><th>시각</th><th>구분</th><th class="num">차수</th><th class="num">수량</th>'
               f'<th class="num">가격</th><th class="num">손익</th><th>메모</th></tr></thead><tbody>{"".join(trade_rows) or empty_row(7, "아직 없음")}</tbody></table></div>'))
    acct = {"name": "토스 스플릿 (229200)", "since": str(hist[0]["at"])[:10] if hist else "", "base": cost, "pnl": total,
            "unit": "원", "n": n_sell, "note": f"확정 {signed(realized)} + 평가 {signed(unreal)} · 시작 금액 칸은 지금 보유 원가",
            "trades": split_wl}
    return bot_block("toss_split", "토스 스플릿 봇", f"KODEX 코스닥150({sym}) · 차수마다 2만원어치 · 9차부터 {gap}원 간격 · 손절 없음",
                     live, summary, body), ("실전" if live else "드라이런"), acct


# ------------------------------------------------------------------ 토스 달러 환전 스플릿 (수동)
# 2026-12-07 사용자 결정: 토스뱅크 외화통장 원 → 달러 환전을 손으로 하는 스플릿 (자동 주문 없음).
# 6원 간격·칸마다 2달러·매수 환율 +6원 익절·손절 없음. 기존 29.58달러(실제 평균 1,351.49원)는 1,318~1,402원 15칸.
# 체결되면 이 페이지의 버튼으로 직접 체크 → state/usd_split.json (계획 전체는 reports/usd_split_plan.md)
USD_FILE = ROOT / "state" / "usd_split.json"
USD_GAP = 6


USD_RATE_FILE = ROOT / "state" / "usd_rate.json"
USD_RATE_EVERY = 60  # 환율을 다시 조회하는 최소 간격(초)


def usd_rate() -> dict:
    """원/달러 환율 (야후 KRW=X, 조회만). 60초 안에 다시 부르면 파일에 남긴 값을 씀. 실패하면 마지막 값 + error."""
    old = read_json(USD_RATE_FILE) or {}
    if old.get("rate") and datetime.now().timestamp() - float(old.get("fetched") or 0) < USD_RATE_EVERY:
        return old
    try:
        import urllib.request
        req = urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/KRW=X?range=1d&interval=1m",
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            meta = json.load(r)["chart"]["result"][0]["meta"]
        new = {"rate": float(meta["regularMarketPrice"]), "at": int(meta.get("regularMarketTime") or 0),
               "prev": meta.get("previousClose"), "high": meta.get("regularMarketDayHigh"),
               "low": meta.get("regularMarketDayLow"), "fetched": datetime.now().timestamp()}
        USD_RATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        USD_RATE_FILE.write_text(json.dumps(new), encoding="utf-8")
        return new
    except Exception as exc:  # noqa: BLE001 — 조회 실패해도 페이지는 만듦
        return dict(old, error=type(exc).__name__)


def usd_plan() -> list[dict]:
    lots = [{"name": f"기존 {i}", "price": 1318 + USD_GAP * (i - 1), "usd": 1.58 if i == 15 else 2.0, "held": True}
            for i in range(15, 0, -1)]
    lots += [{"name": f"{k}차", "price": 1312 - USD_GAP * (k - 1), "usd": 2.0, "held": False} for k in range(1, 36)]
    return lots


def usd_state() -> dict:
    st = read_json(USD_FILE)
    if not st or not st.get("lots"):
        st = {"lots": usd_plan(), "history": [], "real_avg_existing": 1351.49}
    return st


def usd_save(st: dict) -> None:
    USD_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = USD_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(USD_FILE)


def usd_action(action: str, idx: int | None = None) -> str:
    """status_server 가 부름: 'fill' = 그 칸 체결 체크(보유 ↔ 빈 칸), 'undo' = 마지막 기록 되돌리기."""
    st = usd_state()
    lots, hist = st["lots"], st.setdefault("history", [])
    now = datetime.now().isoformat(timespec="seconds")
    if action == "undo":
        if not hist:
            return "되돌릴 기록이 없습니다."
        h = hist.pop()
        lots[h["idx"]]["held"] = h["side"] == "SELL"  # 산 기록을 지우면 빈 칸, 판 기록을 지우면 다시 보유
        usd_save(st)
        return f'{h["name"]} {"매수" if h["side"] == "BUY" else "매도"} 기록을 지웠습니다.'
    if idx is None or not 0 <= idx < len(lots):
        return "칸을 찾지 못했습니다."
    lot = lots[idx]
    if lot["held"]:
        pnl = round(lot["usd"] * USD_GAP, 2)
        hist.append({"at": now, "idx": idx, "name": lot["name"], "side": "SELL", "price": lot["price"] + USD_GAP,
                     "usd": lot["usd"], "pnl": pnl})
        lot["held"] = False
        msg = f'{lot["name"]} {lot["usd"]:g}달러를 {lot["price"] + USD_GAP:,}원에 판 것으로 기록했습니다 (+{pnl:,.0f}원).'
    else:
        hist.append({"at": now, "idx": idx, "name": lot["name"], "side": "BUY", "price": lot["price"], "usd": lot["usd"]})
        lot["held"] = True
        msg = f'{lot["name"]} {lot["usd"]:g}달러를 {lot["price"]:,}원에 산 것으로 기록했습니다.'
    usd_save(st)
    return msg


def usd_section(links: bool = False, edit: bool = False) -> tuple[str, str, dict]:
    st = usd_state()
    lots, hist = st["lots"], st.get("history") or []
    held = [i for i, x in enumerate(lots) if x["held"]]
    usd = sum(lots[i]["usd"] for i in held)
    cost = sum(lots[i]["usd"] * lots[i]["price"] for i in held)
    sells = [h for h in hist if h["side"] == "SELL"]
    realized = sum(float(h.get("pnl") or 0) for h in sells)
    low = max(held) if held else None  # 가장 낮은 보유 칸 (목록이 높은 환율부터라 번호가 클수록 낮음)
    nxt = (low + 1) if low is not None else None
    if nxt is None:  # 보유가 없으면 맨 위 빈 칸부터
        nxt = 0
    buy_txt = (f'{lots[nxt]["name"]} {lots[nxt]["price"]:,}원에 {lots[nxt]["usd"]:g}달러 매수'
               if nxt is not None and nxt < len(lots) else "모든 칸 보유 — 매수 없음")
    sell_txt = (f'{lots[low]["name"]} {lots[low]["usd"]:g}달러를 {lots[low]["price"] + USD_GAP:,}원에 매도'
                if low is not None else "보유 없음 — 매도 없음")

    rows = []
    for i, x in enumerate(lots):
        mark = ""
        if i == nxt and not x["held"]:
            mark = ' <span class="tag">오늘 매수 주문</span>'
        elif i == low:
            mark = ' <span class="tag">오늘 매도 주문</span>'
        btn = ""
        if edit:
            label = "팔림 체크" if x["held"] else "삼 체크"
            btn = (f'<td><button type="button" class="sellbtn" data-usd="{i}" data-name="{esc(x["name"])}" '
                   f'data-held="{1 if x["held"] else 0}" data-price="{x["price"] + USD_GAP if x["held"] else x["price"]}" '
                   f'data-amt="{x["usd"]:g}">{label}</button></td>')
        rows.append(
            f'<tr><th scope="row">{esc(x["name"])}</th><td class="num">{x["price"]:,}</td><td class="num">{x["usd"]:g}</td>'
            f'<td class="num">{x["price"] + USD_GAP:,}</td>'
            f'<td>{"보유" if x["held"] else "빈 칸"}{mark}</td>{btn}</tr>')
    hist_rows = [
        f'<tr><th scope="row">{short_dt(h["at"])}</th><td>{"매수" if h["side"] == "BUY" else "매도"}</td>'
        f'<td>{esc(h["name"])}</td><td class="num">{h["price"]:,}</td><td class="num">{h["usd"]:g}</td>'
        f'<td class="num {tone(float(h.get("pnl") or 0))}">{signed(float(h["pnl"])) if h.get("pnl") is not None else "-"}</td></tr>'
        for h in reversed(hist)]
    avg = cost / usd if usd else 0.0
    fx = usd_rate()
    rate = float(fx.get("rate") or 0)
    unreal = usd * rate - cost if rate else 0.0
    real_cost = cost  # 기존 15칸은 칸 평균(약 1,360원)보다 실제 평균(1,351.49원)이 낮음 → 실제 원가로 바꿔 계산
    ex_usd = sum(lots[i]["usd"] for i in held if lots[i]["name"].startswith("기존"))
    if ex_usd:
        ex_cost = sum(lots[i]["usd"] * lots[i]["price"] for i in held if lots[i]["name"].startswith("기존"))
        real_cost = cost - ex_cost + ex_usd * float(st.get("real_avg_existing") or 1351.49)
    real_unreal = usd * rate - real_cost if rate else 0.0
    if rate:
        at = datetime.fromtimestamp(fx["at"]).strftime("%m-%d %H:%M") if fx.get("at") else "-"
        chg = (rate / float(fx["prev"]) - 1) * 100 if fx.get("prev") else None
        rate_sub = (f'{at} 야후 기준' + (f' · 전일 대비 {signed(chg, "%", 2)}' if chg is not None else "")
                    + (f' · 오늘 {float(fx["low"]):,.1f} ~ {float(fx["high"]):,.1f}' if fx.get("low") and fx.get("high") else "")
                    + (" · 조회 실패, 마지막 값" if fx.get("error") else ""))
    else:
        rate_sub = "조회 실패"

    def gap(target: float, side: str) -> str:
        if not rate:
            return ""
        d = rate - target if side == "buy" else target - rate
        return " · 지금 닿음" if d <= 0 else f" · {d:,.1f}원 남음"
    if nxt is not None and nxt < len(lots):
        buy_txt += gap(lots[nxt]["price"], "buy")
    if low is not None:
        sell_txt += gap(lots[low]["price"] + USD_GAP, "sell")
    summary = (
        '<dl class="facts">'
        f'<div><dt>지금 환율</dt><dd>{f"{rate:,.2f}원" if rate else "-"}<small>{esc(rate_sub)}</small></dd></div>'
        f'<div><dt>오늘 걸어 둘 매수</dt><dd style="font-size:15px">{esc(buy_txt)}</dd></div>'
        f'<div><dt>오늘 걸어 둘 매도</dt><dd style="font-size:15px">{esc(sell_txt)}</dd></div>'
        f'<div><dt>보유</dt><dd>{usd:,.2f}달러<small>{len(held)}칸 · 칸 평균 {avg:,.1f}원 · 원가 {won(cost)}원</small></dd></div>'
        f'<div><dt>확정 수익</dt><dd class="{tone(realized)}">{signed(realized)}원<small>익절 {len(sells)}번 · 수수료 없음</small></dd></div>'
        f'<div><dt>평가손익</dt><dd class="{tone(real_unreal)}">{signed(real_unreal) + "원" if rate else "-"}'
        f'<small>실제 원가 기준 · 칸 기준 {signed(unreal)}원</small></dd></div>'
        f'<div><dt>합계</dt><dd class="{tone(realized + real_unreal)}">{signed(realized + real_unreal) + "원" if rate else "-"}<small>확정 + 평가</small></dd></div>'
        + '</dl>')  # 승률은 안 넣음: 익절이 늘 +6원(약 0.5%)이라 '1% 미만 = 무승부' 기준으로 전부 무승부가 됨
    undo = ('<p><button type="button" class="sellbtn" data-usd-undo="1">마지막 기록 되돌리기</button></p>' if edit and hist else "")
    body = (
        '<p class="note">자동 주문이 없는 수동 스플릿입니다. 토스뱅크에서 환전이 체결되면 그 칸의 버튼을 눌러 체크하세요 '
        '(이 PC 에서 연 페이지에서만 버튼이 보입니다). 칸마다 매수 환율 +6원에 팝니다. 기존 15칸은 실제 평균 1,351.49원짜리 '
        '29.58달러를 칸에 나눠 넣은 것이라 칸 평균(1,360원)이 실제보다 약 8원 높습니다.</p>'
        + undo
        + '<div class="scroll"><table><thead><tr><th>차수</th><th class="num">매수 환율</th><th class="num">달러</th>'
          f'<th class="num">매도 환율</th><th>상태</th>{"<th>체크</th>" if edit else ""}</tr></thead>'
          f'<tbody>{"".join(rows)}</tbody></table></div>'
        + fold("usd-hist", "체크 기록", f"{len(hist)}건 · 확정 {signed(realized)}원",
               '<div class="scroll"><table><thead><tr><th>시각</th><th>구분</th><th>차수</th><th class="num">환율</th>'
               f'<th class="num">달러</th><th class="num">손익</th></tr></thead><tbody>{"".join(hist_rows) or empty_row(6, "아직 체크한 기록 없음")}</tbody></table></div>'))
    first = str(hist[0]["at"])[:10] if hist else "2026-12-07"
    acct = {"name": "토스 달러 스플릿 (수동)", "since": first, "base": real_cost, "pnl": realized + real_unreal, "unit": "원",
            "n": len(sells), "trades": [],
            "note": f"확정 {signed(realized)} + 평가 {signed(real_unreal)} (환율 {rate:,.1f}원) · 시작 금액 칸은 지금 보유 실제 원가 · 승률 없음 (익절이 늘 +6원)"}
    return bot_block("usd", "토스 달러 스플릿 (수동)", "토스뱅크 외화통장 원 → 달러 · 6원 간격 · 칸마다 2달러 · +6원 익절 · 손절 없음",
                     False, summary, body).replace('<span class="pill dry">드라이런 · 주문 안 나감</span>',
                                                   '<span class="pill dry">수동 · 직접 체크</span>'), "수동", acct


# ------------------------------------------------------------------ 페이지
ICONS = {"toss": "toss_bot.ico", "toss_split": "toss_bot.ico", "kiwoom": "kiwoom_bot.ico", "binance": "binance_bot.ico", "split": "split_bot.ico", "usd": "toss_bot.ico"}


def bot_block(key: str, name: str, desc: str, live: bool, summary: str, body: str) -> str:
    icon = icon_data_uri(ROOT / "windows" / ICONS[key])
    img = f'<img src="{icon}" alt="" width="44" height="44">' if icon else ""
    pill = '<span class="pill live">실전</span>' if live else '<span class="pill dry">드라이런 · 주문 안 나감</span>'
    return (f'<section class="bot" id="{key}"><header class="bot-head">{img}<div class="bot-title"><h2>{esc(name)}</h2>'
            f'<p>{esc(desc)}</p></div>{pill}</header>{summary}{body}</section>')


CSS = """
/* 레이아웃: 한 줄 머리말 → 봇 3개가 세로로 쌓이는 장부. 봇마다 요약 4칸 → 표. */
:root{
  --bg:#F2F4F7; --surface:#FFFFFF; --ink:#141922; --muted:#5B6575; --line:#DDE2EA; --soft:#EEF1F5;
  --up:#D42F3E; --down:#1D5BD1; --live:#0E7A4F; --live-bg:#DDF3E8; --dry:#8A5A00; --dry-bg:#FBEBC8;
  --font:'IBM Plex Sans KR','Malgun Gothic','Apple SD Gothic Neo',sans-serif;
  --mono:'IBM Plex Mono','Consolas',monospace;
}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]){
  --bg:#0E1218; --surface:#171C25; --ink:#E7EBF1; --muted:#97A1B2; --line:#2A3241; --soft:#1F2632;
  --up:#FF6B77; --down:#74A6FF; --live:#5FD6A2; --live-bg:#123526; --dry:#F2C15A; --dry-bg:#3A2C0C; color-scheme:dark } }
:root[data-theme="dark"]{
  --bg:#0E1218; --surface:#171C25; --ink:#E7EBF1; --muted:#97A1B2; --line:#2A3241; --soft:#1F2632;
  --up:#FF6B77; --down:#74A6FF; --live:#5FD6A2; --live-bg:#123526; --dry:#F2C15A; --dry-bg:#3A2C0C; color-scheme:dark }
*{box-sizing:border-box}
body{background:var(--bg);color:var(--ink);font-family:var(--font);font-size:15px;line-height:1.55}
.wrap{max-width:1040px;margin:0 auto;padding-inline:16px;padding-block:28px 56px;display:flex;flex-direction:column;gap:20px}
.top{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:6px 20px}
h1{font-size:26px;font-weight:700;margin:0;letter-spacing:-0.02em}
.stamp{color:var(--muted);font-size:13px;margin:0}
.stamp b{color:var(--ink);font-family:var(--mono);font-weight:500}
.legend{color:var(--muted);font-size:13px;margin:0}
.bot{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:20px;display:flex;flex-direction:column;gap:14px;min-width:0}
.bot-head{display:flex;flex-wrap:wrap;align-items:center;gap:12px}
.bot-head img{border-radius:10px;flex:none}
.bot-title{flex:1 1 220px;min-width:0}
h2{font-size:19px;font-weight:700;margin:0;letter-spacing:-0.01em}
.bot-title p{margin:0;color:var(--muted);font-size:13px}
.pill{font-size:12.5px;font-weight:600;padding:4px 10px;border-radius:999px;white-space:nowrap}
.pill.live{background:var(--live-bg);color:var(--live)} .pill.dry{background:var(--dry-bg);color:var(--dry)}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;background:var(--line);border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:0}
.facts div{background:var(--surface);padding:12px 14px;min-width:0}
.facts dt{font-size:12.5px;color:var(--muted)}
.facts dd{margin:2px 0 0;font-family:var(--mono);font-size:19px;font-weight:500;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.facts small{display:block;font-family:var(--font);font-size:12px;font-weight:400;color:var(--muted)}
h3{font-size:14px;font-weight:600;margin:6px 0 0}
.note{margin:0;color:var(--muted);font-size:13px}
.sum-h{margin:22px 0 6px} .sum-h+.note{margin-bottom:10px}
.scroll{overflow-x:auto;border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:9px 12px;text-align:left;white-space:nowrap;border-bottom:1px solid var(--line)}
tbody tr:last-child th,tbody tr:last-child td{border-bottom:0}
thead th{background:var(--soft);color:var(--muted);font-size:12.5px;font-weight:500}
tbody th{font-weight:600}
td.num small{display:block;font-size:11.5px;color:var(--muted)}
tbody th small{display:block;font-family:var(--mono);font-size:11.5px;font-weight:400;color:var(--muted)}
.num{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
thead .num{font-family:var(--font)}
.up{color:var(--up)} .down{color:var(--down)} .flat{color:var(--muted)}
.tag{font-size:12px;padding:2px 8px;border-radius:6px;background:var(--soft);color:var(--muted)}
.empty{text-align:center;color:var(--muted);padding:18px}
.gcell{min-width:210px}
.gauge{position:relative;height:6px;border-radius:3px;background:var(--soft);margin:7px 6px 5px}
.g-zero{position:absolute;top:-4px;width:2px;height:14px;background:var(--muted);transform:translateX(-1px)}
.g-dot{position:absolute;top:-4px;width:14px;height:14px;border-radius:50%;transform:translateX(-7px);border:2px solid var(--surface)}
.g-dot.up{background:var(--up)} .g-dot.down{background:var(--down)} .g-dot.flat{background:var(--muted)}
.g-ends{display:flex;justify-content:space-between;gap:10px;font-family:var(--mono);font-size:11px;color:var(--muted)}
.bars{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.bars li{display:grid;grid-template-columns:52px 1fr 64px;align-items:center;gap:10px;font-family:var(--mono);font-size:13px}
.b-track{height:10px;background:var(--soft);border-radius:5px;overflow:hidden}
.b-fill{display:block;height:100%;background:var(--muted);border-radius:5px}
.b-val{text-align:right;color:var(--muted);font-variant-numeric:tabular-nums}
.foot{color:var(--muted);font-size:12.5px;margin:0}
tbody th a{color:inherit;text-decoration:underline;text-decoration-color:var(--line);text-underline-offset:3px}
tbody th a:hover{text-decoration-color:var(--ink)}
tbody th a:focus-visible{outline:2px solid var(--down);outline-offset:2px}
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;color:var(--muted);font-size:13px}
.bar button{font:inherit;font-weight:600;color:var(--surface);background:var(--ink);border:0;border-radius:8px;padding:8px 16px;cursor:pointer}
.bar button:hover{opacity:.85} .bar button:focus-visible{outline:2px solid var(--down);outline-offset:2px}
.bar button[disabled]{opacity:.5;cursor:default}
.sellbtn{font:inherit;font-size:12px;font-weight:600;color:var(--ink);background:transparent;border:1px solid var(--line);border-radius:6px;padding:4px 10px;cursor:pointer;white-space:nowrap}
.sellbtn:hover{border-color:var(--ink)} .sellbtn:focus-visible{outline:2px solid var(--down);outline-offset:2px}
.sellbtn[disabled]{opacity:.5;cursor:default}
.fold{display:flex;flex-direction:column;gap:8px}
.fold>summary{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;cursor:pointer;list-style:none;padding:6px 0;border-radius:6px}
.fold>summary::-webkit-details-marker{display:none}
.fold>summary::before{content:"▸";color:var(--muted);font-size:12px;transition:transform .15s;display:inline-block}
.fold[open]>summary::before{transform:rotate(90deg)}
.fold>summary h3{margin:0;display:inline}
.fold>summary span{color:var(--muted);font-size:13px;font-family:var(--mono)}
.fold>summary:hover h3{text-decoration:underline;text-underline-offset:3px}
.fold>summary:focus-visible{outline:2px solid var(--down);outline-offset:2px}
"""

# 접은·편 상태를 브라우저에 기억 (60초 자동 새로고침 뒤에도 그대로). 저장이 막혀 있으면 그냥 접힌 채로
FOLD_JS = ('<script>(function(){var k="fold:";document.querySelectorAll("details.fold").forEach(function(d){'
           'try{if(localStorage.getItem(k+d.dataset.fold)==="1")d.open=true;}catch(e){}'
           'd.addEventListener("toggle",function(){try{localStorage.setItem(k+d.dataset.fold,d.open?"1":"0");}catch(e){}});});})();</script>')


def accounts_table(accts: list[dict]) -> str:
    """계좌별 수익률 한눈에 보기."""
    rows = []
    for a in accts:
        usd = a["unit"] == "USDT"
        base_txt = (f'{a["base"]:,.2f}' if usd else won(a["base"])) + " " + a["unit"] if a["base"] else "-"
        ret = a["pnl"] / a["base"] * 100 if a["base"] else None
        tr = a.get("trades") or []
        wa, wr = win_stats(tr), win_stats(tr, RECENT_DAYS)
        dg = 2 if usd else 0
        rows.append(
            f'<tr><th scope="row">{esc(a["name"])}<small>{esc(a["since"] or "-")} 부터 · 끝난 거래 {a["n"]}건</small></th>'
            f'<td class="num">{base_txt}</td>'
            f'<td class="num {tone(a["pnl"])}">{signed(a["pnl"], "", 2 if usd else 0)} {a["unit"]}</td>'
            f'<td class="num {tone(ret or 0)}"><b>{signed(ret, "%", 2) if ret is not None else "-"}</b></td>'
            f'<td class="num">{rate_txt(wa)}<small>{wdl(wa)}</small></td>'
            f'<td class="num">{rate_txt(wr)}<small>{wdl(wr)}</small></td>'
            f'<td class="num {tone(wr["pnl"])}">{signed(wr["pnl"], "", dg) + " " + a["unit"] if wr["n"] else "-"}</td>'
            f'<td><small>{esc(a["note"])}</small></td></tr>')
    return ('<h2 class="sum-h">계좌별 수익률</h2>'
            '<p class="note">수익률 = 손익 ÷ 시작 금액. 손익은 수수료·세금을 빼기 전 값이고, 중간에 넣거나 뺀 돈은 반영하지 않습니다. '
            f'승률 = 끝난 거래 중 +{DRAW_PCT:g}% 이상 이익으로 끝난 비율(승 ÷ 전체), 0 ~ +{DRAW_PCT:g}% 미만은 무승부, 손실은 패. 최근 {RECENT_DAYS}일은 오늘부터 {RECENT_DAYS}일 안에 끝난 거래만.</p>'
            '<div class="scroll"><table><thead><tr><th>계좌</th><th class="num">시작 금액</th><th class="num">손익</th>'
            f'<th class="num">수익률</th><th class="num">승률 전체</th><th class="num">승률 최근 {RECENT_DAYS}일</th>'
            f'<th class="num">최근 {RECENT_DAYS}일 손익</th><th>내용</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def build(toolbar: str = "", links: bool = False, sell: bool = False) -> str:
    """sell=True 면 토스 보유 종목에 '팔기' 버튼을 넣는다 (status_server 가 이 PC 에서 연 페이지에만 켬)."""
    now = datetime.now().astimezone()
    # 2026-12-02 사용자 요청: 토스 스윙 봇 대신 바이낸스 FVG 봇 (스플릿은 2026-11-18 부터 뺌, toss_section 은 남겨 둠)
    parts = [binance_section(links), toss_split_section(links), kiwoom_section(links), usd_section(links, edit=sell)]
    blocks = [accounts_table([p[2] for p in parts])] + [p[0] for p in parts]
    return (
        '<title>봇 매매현황</title>\n'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans+KR:wght@400;500;600;700&display=swap">\n'
        f'<style>{CSS}</style>\n'
        '<div class="wrap">'
        f'<header class="top"><h1>봇 매매현황</h1><p class="stamp">기준 시각 <b>{now.strftime("%Y-%m-%d %H:%M")}</b> (한국)</p></header>'
        + (toolbar or '<p class="legend">이 페이지는 만든 순간의 기록입니다.</p>')
        + '<p class="legend">수익은 <span class="up">빨강</span>, 손실은 <span class="down">파랑</span>으로 표시합니다.</p>'
        + "".join(blocks)
        + '<p class="foot">봇이 PC에 남긴 상태 파일과 로그로 만들었습니다. 증권사 계좌 잔고와는 수수료·세금·체결 시점만큼 다를 수 있습니다.</p>'
        '</div>\n' + FOLD_JS + '\n')


def main() -> None:
    ap = argparse.ArgumentParser(description="세 봇 매매현황 페이지 만들기")
    ap.add_argument("--out", default=str(ROOT / "state" / "매매현황_페이지.html"))
    ap.add_argument("--local", action="store_true", help="PC 브라우저에서 바로 여는 완전한 HTML 문서로 저장")
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    page = build()
    if args.local:  # 아티팩트로 올릴 때는 게시 쪽에서 문서 틀을 씌우므로 본문만 저장
        page = ('<!doctype html>\n<html lang="ko"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<style>body{margin:0}</style></head><body>\n' + page + '</body></html>\n')
    out.write_text(page, encoding="utf-8")
    print(f"만들었습니다: {out}")


if __name__ == "__main__":
    main()
