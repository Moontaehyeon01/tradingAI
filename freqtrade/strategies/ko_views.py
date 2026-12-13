# -*- coding: utf-8 -*-
"""
텔레그램 답장을 쉬운 한글로 (2026-12-10)
========================================

freqtrade 텔레그램 답장(/status table, /profit, /daily ...)은 영어 약어 표라 일반인이 읽기
어렵다. 버튼·한글 명령(포지션, 수익, 일별 손익, 잔고, 거래내역, 종목별 성과)으로 부를 때는
여기서 꼭 필요한 숫자만 골라 한글 문장으로 만든다.

  - 숫자는 freqtrade 가 주는 값 그대로(봇 기록 기준). 수익률은 증거금 기준(대시보드와 같음).
  - 시간은 한국 시간.
  - 이 파일은 순수 문자열 만들기만 한다(텔레그램·거래소 호출 없음) - 시험하기 쉽게.
"""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
WEEKDAY = "월화수목금토일"

EXIT_REASON = {
    "rebalance": "보유기간 끝 (순위 밖)",
    "max_hold": "최대 보유기간 끝",
    "take_profit": "익절",
    "stop_loss": "손절",
    "stoploss_on_exchange": "손절",
    "trailing_stop_loss": "손절",
    "liquidation": "강제청산(거래소)",
    "sold_on_exchange": "직접 청산",
    "force_exit": "직접 청산 (텔레그램)",
    "force_sell": "직접 청산 (텔레그램)",
    "emergency_exit": "긴급 청산",
    "exit_signal": "청산 신호",
    "roi": "익절",
}


def money(v):
    v = float(v or 0)
    return f"{v:+,.2f} USDT"


def pct(r):
    return f"{float(r or 0) * 100:+.1f}%"


def coin(pair):
    return str(pair or "?").split("/")[0]


def side(is_short):
    return "숏" if is_short else "롱"


def kst(ts_ms=None, text=None):
    """밀리초 타임스탬프나 'YYYY-MM-DD HH:MM:SS'(UTC) 문자열 -> 한국 시간."""
    if ts_ms:
        return datetime.fromtimestamp(ts_ms / 1000, tz=KST)
    if text:
        d = datetime.fromisoformat(str(text).replace("Z", "").split("+")[0].strip())
        return d.replace(tzinfo=timezone.utc).astimezone(KST)
    return None


def held(start, now=None):
    now = now or datetime.now(KST)
    sec = max(0, int((now - start).total_seconds()))
    d, h = sec // 86400, (sec % 86400) // 3600
    if d:
        return f"{d}일 {h}시간째"
    return f"{h}시간째" if h else "방금"


def reason_ko(r):
    if not r or r == "None":
        return "직접 청산"
    return EXIT_REASON.get(r, r)


def rule_line(state):
    """state: {"running": bool, "long_ok": bool|None, "vol_scale": float|None, "ma_days": int}"""
    if state is None:
        return ""
    parts = ["봇 가동 중" if state.get("running") else "봇 정지 상태"]
    if state.get("long_ok") is False:
        parts.append(f"하락장이라 새 롱은 쉬는 중 (BTC가 {state.get('ma_days') or 50}일 평균 아래)")
    elif state.get("long_ok") is True:
        parts.append("롱·숏 모두 진입")
    vs = state.get("vol_scale")
    if isinstance(vs, (int, float)) and vs < 0.999:
        parts.append(f"시장이 거칠어 진입 금액 {vs * 100:.0f}%로 줄임")
    return "· " + "\n· ".join(parts)


def positions(trades, state=None, now=None):
    """trades: freqtrade _rpc_trade_status() 결과(dict 목록)."""
    if not trades:
        msg = "📋 지금 열린 포지션이 없습니다."
        rl = rule_line(state)
        return msg + ("\n\n" + rl if rl else "")
    trades = sorted(trades, key=lambda t: (bool(t.get("is_short")), t.get("trade_id") or 0))
    nl = sum(1 for t in trades if not t.get("is_short"))
    total = sum(float(t.get("profit_abs") or 0) for t in trades)
    lines = [f"📋 열린 포지션 {len(trades)}개 (롱 {nl} · 숏 {len(trades) - nl})",
             f"지금 팔면 합계 {money(total)}", ""]
    for t in trades:
        start = kst(t.get("open_timestamp"), t.get("open_date"))
        mark = "🔴" if float(t.get("profit_abs") or 0) < 0 else "🟢"
        lines.append(f"{mark} #{t.get('trade_id')} {coin(t.get('pair'))} {side(t.get('is_short'))}  "
                     f"{pct(t.get('profit_ratio'))} ({money(t.get('profit_abs'))})")
        if start:
            lines.append(f"     {start.month}/{start.day} {start:%H:%M} 진입 · {held(start, now)}")
    rl = rule_line(state)
    if rl:
        lines += ["", rl]
    lines += ["", "청산하려면 메뉴의 [✂️ 포지션 하나 청산]"]
    return "\n".join(lines)


def profit(stats, last30=None, open_total=None):
    """stats: freqtrade _rpc_trade_statistics() 결과."""
    closed = int(stats.get("closed_trade_count") or 0)
    win, lose = int(stats.get("winning_trades") or 0), int(stats.get("losing_trades") or 0)
    first = kst(stats.get("first_trade_timestamp")) if stats.get("first_trade_timestamp") else None
    since = f"{first.month}/{first.day} 이후 " if first else ""
    lines = ["💰 봇 손익 (닫은 거래 기준)",
             f"{since}전체 {money(stats.get('profit_closed_coin'))}"]
    if last30 is not None:
        lines.append(f"최근 30일 {money(last30)}")
    if open_total is not None:
        lines.append(f"열린 포지션 (아직 확정 전) {money(open_total)}")
    lines.append("")
    if closed:
        rate = win / (win + lose) * 100 if (win + lose) else 0
        lines.append(f"닫은 거래 {closed}건 · 번 거래 {win} / 잃은 거래 {lose} (승률 {rate:.0f}%)")
    else:
        lines.append("아직 닫은 거래가 없습니다.")
    if stats.get("best_pair"):
        lines.append(f"가장 많이 번 종목 {coin(stats.get('best_pair'))}")
    return "\n".join(lines)


def daily(data, days):
    """data: freqtrade _rpc_timeunit_profit(...)["data"] (최근 날짜부터)."""
    rows = list(data or [])[:days]
    if not rows:
        return "📅 손익 기록이 없습니다."
    today = datetime.now(KST).date()
    lines = [f"📅 최근 {len(rows)}일 손익 (닫은 거래 기준)", ""]
    for r in rows:
        d = r.get("date")
        d = d if hasattr(d, "month") else datetime.fromisoformat(str(d)).date()
        v = float(r.get("abs_profit") or 0)
        n = int(r.get("trade_count") or 0)
        label = f"{d.month}/{d.day}({WEEKDAY[d.weekday()]})" + (" 오늘" if d == today else "")
        mark = "⚪" if n == 0 else ("🟢" if v > 0 else "🔴")
        lines.append(f"{mark} {label}  {money(v) if n else '거래 없음'}" + (f"  · {n}건" if n else ""))
    tot = sum(float(r.get("abs_profit") or 0) for r in rows)
    up = sum(1 for r in rows if float(r.get("abs_profit") or 0) > 0)
    down = sum(1 for r in rows if float(r.get("abs_profit") or 0) < 0)
    lines += ["", f"합계 {money(tot)} · 번 날 {up}일 / 잃은 날 {down}일"]
    return "\n".join(lines)


def balance(bal, open_total=None):
    """bal: freqtrade _rpc_balance() 결과."""
    total = float(bal.get("total") or 0)
    lines = ["🏦 계좌 잔고", f"총액 {total:,.2f} USDT (열린 포지션 손익 포함)"]
    if open_total is not None:
        lines.append(f"그중 열린 포지션 손익 {money(open_total)}")
    return "\n".join(lines)


def trades(history, n):
    """history: freqtrade _rpc_trade_history(n)["trades"] (닫힌 거래, 최근 것부터)."""
    rows = [t for t in (history or []) if not t.get("is_open")][:n]
    if not rows:
        return "🧾 닫은 거래가 아직 없습니다."
    lines = [f"🧾 최근 닫은 거래 {len(rows)}건", ""]
    for t in rows:
        end = kst(t.get("close_timestamp"), t.get("close_date"))
        mark = "🟢" if float(t.get("profit_abs") or 0) > 0 else "🔴"
        when = f"{end.month}/{end.day} {end:%H:%M}" if end else ""
        lines.append(f"{mark} {when} {coin(t.get('pair'))} {side(t.get('is_short'))}  "
                     f"{pct(t.get('profit_ratio'))} ({money(t.get('profit_abs'))})")
        lines.append(f"     {reason_ko(t.get('exit_reason'))}")
    tot = sum(float(t.get("profit_abs") or 0) for t in rows)
    lines += ["", f"합계 {money(tot)}"]
    return "\n".join(lines)


def performance(perf, top=5):
    """perf: freqtrade _rpc_performance() 결과([{pair, profit_abs, count}, ...])."""
    rows = sorted(perf or [], key=lambda p: float(p.get("profit_abs") or 0), reverse=True)
    if not rows:
        return "📈 닫은 거래가 아직 없습니다."
    good = [p for p in rows if float(p.get("profit_abs") or 0) > 0][:top]
    bad = [p for p in reversed(rows) if float(p.get("profit_abs") or 0) < 0][:top]
    lines = ["📈 종목별 손익 (닫은 거래 기준)", ""]
    if good:
        lines.append("많이 번 종목")
        lines += [f"🟢 {coin(p.get('pair'))}  {money(p.get('profit_abs'))} · {p.get('count')}건" for p in good]
        lines.append("")
    if bad:
        lines.append("많이 잃은 종목")
        lines += [f"🔴 {coin(p.get('pair'))}  {money(p.get('profit_abs'))} · {p.get('count')}건" for p in bad]
    return "\n".join(lines).rstrip()
