# -*- coding: utf-8 -*-
"""
텔레그램 한글 명령어 + 버튼 메뉴 (2026-12-10)
=============================================

freqtrade 텔레그램 명령은 영어(/status, /forceexit 131 ...)뿐이고, 텔레그램은 한글을
슬래시 명령 이름으로 쓸 수 없다. 그래서

  1) 봇 채팅에 보낸 "한글 글자"(상태, 수익, 청산 131 ...)를 받아 같은 일을 하는 영어
     명령 처리기로 넘긴다. 슬래시를 붙여도(/상태) 된다.
  2) "메뉴"(또는 /menu)를 보내면 버튼 메뉴가 뜬다. 버튼만 눌러서 조회·청산·봇 조작을 한다.
  3) 채팅창 아래 고정 버튼(키보드)을 한글로 바꾸고, 텔레그램 "/" 명령 목록에 한글 설명을 단다.

  - 권한 확인은 freqtrade 와 같다(설정된 chat_id 에서 온 메시지·버튼만, authorized_only 그대로).
  - 포지션을 닫거나 봇을 멈추는 버튼은 "확인 / 취소"를 한 번 더 누르게 한다.
    (직접 번호를 쓴 "청산 131" 은 영어 /forceexit 131 처럼 바로 실행)
  - 영어 명령은 그대로 다 된다(영어로 부르면 답장도 freqtrade 원래 영어 표).
  - 포지션·수익·일별·잔고·거래내역·성과는 쉬운 한글 답장으로 보여준다(ko_views.py).

전략 모듈(XSectMomentumStrategy)이 로드될 때 install() 이 한 번 불린다. freqtrade 는 전략을
불러온 뒤 텔레그램을 시작하므로, 텔레그램 앱이 만들어질 때 이 처리기들이 같이 등록된다.
"""
import asyncio
import logging
import re

import ko_views

logger = logging.getLogger(__name__)

# 한글 명령 -> (freqtrade 처리기 이름, 인자). 인자가 None 이면 사용자가 뒤에 쓴 글자를 그대로 넘긴다.
SIMPLE = {
    "상태": ("_status", ["table"]),
    "포지션": ("_status", ["table"]),
    "상세": ("_status", None),       # 자세한 영어 원본(필요할 때만)
    "수익": ("_profit", None),
    "롱수익": ("_profit_long", None),
    "숏수익": ("_profit_short", None),
    "일별": ("_daily", None),
    "주별": ("_weekly", None),
    "월별": ("_monthly", None),
    "잔고": ("_balance", []),
    "거래내역": ("_trades", None),
    "성과": ("_performance", []),
    "통계": ("_stats", []),
    "개수": ("_count", []),
    "잠금": ("_locks", []),
    "점검": ("_health", []),
    "버전": ("_version", []),
    "로그": ("_logs", None),
}

# 쉬운 한글 답장으로 보여줄 명령(ko_views) - SIMPLE 보다 먼저 본다
VIEWS = {"상태", "포지션", "수익", "일별", "잔고", "거래내역", "성과"}

# 한 번 더 확인받는 명령 -> 확인 문구
CONFIRM = {
    "정지": "봇을 정지합니다. 열린 포지션의 익절·시간 청산 관리도 멈춥니다(거래소 손절 주문은 남아 있음).",
    "진입중지": "새 진입만 멈춥니다. 열린 포지션 관리는 계속합니다. 다시 진입하려면 '시작'.",
    "설정새로고침": "설정을 다시 읽습니다. 봇이 잠깐 멈췄다가 정지 상태로 다시 뜹니다(그 뒤 '시작' 필요).",
    "전부청산": "열린 포지션을 모두 시장가로 청산합니다.",
    "롱전부청산": "열린 롱 포지션을 모두 시장가로 청산합니다.",
    "숏전부청산": "열린 숏 포지션을 모두 시장가로 청산합니다.",
}
CONFIRM_METHOD = {"정지": "_rpc_stop", "진입중지": "_rpc_pause", "설정새로고침": "_rpc_reload_config"}
CONFIRM_KEY = {"정지": "stop", "진입중지": "pause", "설정새로고침": "reload",
               "전부청산": "all", "롱전부청산": "long", "숏전부청산": "short"}
KEY_TO_CMD = {v: k for k, v in CONFIRM_KEY.items()}

# 버튼 메뉴: (버튼 글자, 실행할 한글 명령)
MENU = [
    [("📋 포지션", "포지션"), ("💰 수익", "수익"), ("📅 일별 손익", "일별")],
    [("🏦 잔고", "잔고"), ("🧾 거래내역", "거래내역"), ("📈 종목별 성과", "성과")],
    [("✂️ 포지션 하나 청산", "청산")],
    [("🔻 롱 전부 청산", "롱전부청산"), ("🔺 숏 전부 청산", "숏전부청산")],
    [("⏸ 새 진입 중지", "진입중지"), ("▶️ 시작", "시작"), ("⏹ 정지", "정지")],
    [("❓ 도움말", "도움말")],
]
MENU_TEXT = "태리의 매매봇 메뉴\n버튼을 누르세요. 포지션을 닫거나 봇을 멈추는 버튼은 한 번 더 확인합니다."
# 버튼 callback_data 는 짧은 영문 키로(텔레그램 64바이트 제한)
RUN_KEYS = {"포지션": "pos", "수익": "profit", "일별": "daily", "잔고": "bal", "거래내역": "trades",
            "성과": "perf", "청산": "fx", "롱전부청산": "c_long", "숏전부청산": "c_short",
            "진입중지": "c_pause", "시작": "start", "정지": "c_stop", "도움말": "help"}
RUN_TO_CMD = {v: k for k, v in RUN_KEYS.items()}

# 채팅창 아래 고정 버튼
KEYBOARD = [["포지션", "수익", "일별"], ["잔고", "거래내역", "청산"], ["메뉴", "도움말"]]

# 텔레그램 "/" 명령 목록(이름은 영어만 가능, 설명은 한글)
BOT_COMMANDS = [
    ("menu", "버튼 메뉴 열기"),
    ("pos", "열린 포지션"),
    ("pnl", "누적 손익"),
    ("day", "일별 손익 (/day 14 = 14일)"),
    ("bal", "잔고"),
    ("hist", "최근 거래내역 (/hist 20 = 20건)"),
    ("perf", "종목별 손익"),
    ("close", "포지션 청산 (번호 없이 = 골라서)"),
    ("pause", "새 진입 중지"),
    ("start", "봇 시작"),
    ("guide", "한글 사용법"),
]
# 위 짧은 이름 -> 한글 명령(답장도 한글). 영어 원래 명령(/status, /profit ...)은 원래 영어 답장 그대로.
# start/stop/pause 는 freqtrade 원래 명령 이름을 덮어써 한글 답장으로 바꾼다(정지·진입중지는 확인 버튼).
SLASH = {"menu": "메뉴", "pos": "포지션", "pnl": "수익", "day": "일별", "bal": "잔고", "hist": "거래내역",
         "perf": "성과", "close": "청산", "pause": "진입중지", "start": "시작", "stop": "정지", "guide": "도움말"}

# 봇 조작 결과(freqtrade 영어 상태 문구) -> 한글
CONTROL_KO = {
    "starting trader ...": "봇을 시작했습니다.",
    "already running": "이미 가동 중입니다.",
    "stopping trader ...": "봇을 정지했습니다. 다시 켜려면 '시작'.",
    "already stopped": "이미 정지 상태입니다.",
    "Reloading config ...": "설정을 다시 읽는 중입니다. 봇이 정지 상태로 다시 뜨면 '시작'을 눌러 주세요.",
}

HELP = "\n".join([
    "[한글 명령어] 버튼을 누르거나, 글자로 치거나, 앞에 / 를 붙여도 됩니다",
    "",
    "메뉴 : 버튼 메뉴 열기 (제일 쉬움)",
    "",
    "조회",
    "  포지션 / 상태 : 열린 포지션 표 (거래 번호 포함)",
    "  상세 : 열린 포지션 자세히 (영어 원본, 상세 131 = 그 거래만)",
    "  수익 / 롱수익 / 숏수익 : 누적 손익",
    "  일별 / 주별 / 월별 : 기간별 손익 (일별 14 = 14일)",
    "  잔고 : 계좌 잔고",
    "  거래내역 : 최근 청산 거래 (거래내역 20 = 20건)",
    "  성과 : 종목별 성과",
    "  통계 : 청산 사유·보유 시간 통계",
    "  개수 : 열린 포지션 수 / 최대",
    "  잠금 : 재진입 대기 중인 종목",
    "  점검 / 버전 / 로그 : 봇 상태 확인",
    "",
    "청산",
    "  청산 : 포지션을 버튼으로 골라 청산 (확인 한 번 더)",
    "  청산 131 : 131번 거래 바로 청산",
    "  롱전부청산 / 숏전부청산 / 전부청산 : 확인 후 한꺼번에 청산",
    "",
    "봇 조작 (확인 후 실행)",
    "  진입중지 : 새 진입만 멈춤",
    "  정지 : 봇 정지",
    "  시작 : 봇 다시 시작",
    "  설정새로고침 : 설정 다시 읽기",
    "",
    "입력창 옆 메뉴(/)에서 /pos /pnl /day /bal /hist /close 를 눌러도 같은 한글 답장이 나옵니다.",
    "영어 원래 명령(/status, /forceexit 131 ...)은 원래 영어 답장 그대로입니다.",
])

_ALL = sorted(set(SIMPLE) | set(CONFIRM) | {"청산", "메뉴", "도움말", "명령어", "시작", "포지션", "상태", "수익",
                                              "일별", "잔고", "거래내역", "성과"}, key=len, reverse=True)
PATTERN = re.compile(r"^/?\s*(" + "|".join(map(re.escape, _ALL)) + r")(?:\s+(.*))?\s*$", re.S)


class _AsMessage:
    """버튼(콜백)으로 받은 요청을 "그 채팅방에 명령 메시지가 온 것"처럼 보이게 한다.
    freqtrade 처리기는 콜백으로 불리면 버튼이 달린 메시지를 고쳐 쓰는데, 메뉴는 남겨 두고
    결과를 새 메시지로 받으려는 것이다. 권한 확인은 원래 메시지의 chat_id 로 그대로 된다."""

    def __init__(self, update):
        self._u = update
        self.callback_query = None
        self.message = update.callback_query.message

    def __getattr__(self, name):
        return getattr(self._u, name)


def install() -> None:
    try:
        from telegram import BotCommand, InlineKeyboardButton
        from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler, filters

        from freqtrade.persistence import Trade
        from freqtrade.rpc.telegram import Telegram, authorized_only
    except Exception as exc:  # noqa: BLE001
        logger.warning("한글 텔레그램 명령어 설치 실패(텔레그램 모듈 없음): %s", exc)
        return
    if getattr(Telegram, "_ko_installed", False):
        return

    def menu_keyboard():
        return [[InlineKeyboardButton(label, callback_data=f"ko_run__{RUN_KEYS[cmd]}") for label, cmd in row]
                for row in MENU]

    def confirm_keyboard(key):
        return [[InlineKeyboardButton("확인", callback_data=f"ko__{key}"),
                 InlineKeyboardButton("취소", callback_data="ko__cancel")]]

    def side_ko(t):
        return "숏" if t.is_short else "롱"

    async def run_command(self, update, context, cmd, args):
        """한글 명령 하나를 실행한다(글자로 받았든 버튼으로 받았든)."""
        if cmd in ("도움말", "명령어"):
            await self._send_msg(HELP, parse_mode=None)
        elif cmd == "메뉴":
            await self._send_msg(MENU_TEXT, parse_mode=None, keyboard=menu_keyboard())
        elif cmd == "시작":
            await control(self, "_rpc_start")
        elif cmd in CONFIRM:
            await self._send_msg(f"{cmd}: {CONFIRM[cmd]}\n진행할까요?", parse_mode=None,
                                 keyboard=confirm_keyboard(CONFIRM_KEY[cmd]))
        elif cmd in VIEWS:
            await self._send_msg(build_view(self, cmd, args), parse_mode=None)
        elif cmd == "청산":
            if args:
                context.args = args[:1]
                await self._force_exit(update, context)
            else:
                await pick_trade(self)
        else:
            method, fixed = SIMPLE[cmd]
            context.args = list(fixed) if fixed is not None else list(args)
            # 처리기도 authorized_only 로 감싸져 있어 권한 확인이 한 번 더 된다
            await getattr(self, method)(update, context)

    def bot_state(self):
        try:
            ft = self._rpc._freqtrade
            st = ft.strategy
            return {"running": str(getattr(ft.state, "name", ft.state)).upper() == "RUNNING",
                    "long_ok": getattr(st, "_long_ok", None) if getattr(st, "long_filter_btc_ma", None) else None,
                    "vol_scale": getattr(st, "_vol_scale", None) if getattr(st, "btc_vol_target", None) else None,
                    "ma_days": getattr(st, "long_filter_btc_ma", None)}
        except Exception:  # noqa: BLE001
            return None

    def open_trades_json(self):
        try:
            return self._rpc._rpc_trade_status()
        except Exception:  # noqa: BLE001 (열린 거래가 없으면 freqtrade 가 예외를 낸다)
            return []

    def build_view(self, cmd, args):
        stake = self._config["stake_currency"]
        fiat = self._config.get("fiat_display_currency", "")
        num = int(args[0]) if args and str(args[0]).isdigit() else None
        try:
            if cmd in ("상태", "포지션"):
                return ko_views.positions(open_trades_json(self), bot_state(self))
            if cmd == "수익":
                stats = self._rpc._rpc_trade_statistics(stake, fiat)
                d30 = self._rpc._rpc_timeunit_profit(30, stake, fiat, "days")["data"]
                opens = open_trades_json(self)
                return ko_views.profit(stats, sum(float(r.get("abs_profit") or 0) for r in d30),
                                       sum(float(t.get("profit_abs") or 0) for t in opens))
            if cmd == "일별":
                days = min(max(num or 7, 1), 31)
                return ko_views.daily(self._rpc._rpc_timeunit_profit(days, stake, fiat, "days")["data"], days)
            if cmd == "잔고":
                opens = open_trades_json(self)
                return ko_views.balance(self._rpc._rpc_balance(stake, fiat),
                                        sum(float(t.get("profit_abs") or 0) for t in opens))
            if cmd == "거래내역":
                n = min(max(num or 10, 1), 30)
                return ko_views.trades(self._rpc._rpc_trade_history(n + 10)["trades"], n)
            if cmd == "성과":
                return ko_views.performance(self._rpc._rpc_performance())
        except Exception as exc:  # noqa: BLE001
            logger.warning("한글 답장 만들기 실패(%s): %s", cmd, exc)
            return f"{cmd}: 지금 불러오지 못했습니다. 잠시 뒤 다시 눌러 주세요."
        return ""

    async def pick_trade(self):
        """열린 포지션을 "#번호 종목 롱/숏 수익률" 버튼으로 보여준다."""
        trades = Trade.get_open_trades()
        if not trades:
            await self._send_msg("열린 포지션이 없습니다.", parse_mode=None)
            return
        profit = {}
        try:
            rows, _, _, _ = self._rpc._rpc_status_table(self._config["stake_currency"],
                                                        self._config.get("fiat_display_currency", ""))
            profit = {str(r[0]): str(r[3]) for r in rows}
        except Exception:  # noqa: BLE001
            pass
        buttons = [[InlineKeyboardButton(
            f"#{t.id} {t.pair.split('/')[0]} {side_ko(t)}  {profit.get(str(t.id), '')}".rstrip(),
            callback_data=f"ko_fx__{t.id}")] for t in sorted(trades, key=lambda x: (x.is_short, x.id))]
        buttons.append([InlineKeyboardButton("취소", callback_data="ko__cancel")])
        await self._send_msg("어느 포지션을 청산할까요?", parse_mode=None, keyboard=buttons)

    async def _ko_command(self, update, context):
        m = PATTERN.match((update.message.text or "").strip())
        if not m:
            return
        rest = (m.group(2) or "").strip()
        await run_command(self, update, context, m.group(1), rest.split() if rest else [])

    async def control(self, rpc_method):
        """봇 시작·정지·진입중지·설정새로고침을 실행하고 결과를 한글로 알린다."""
        try:
            res = getattr(self._rpc, rpc_method)()
            raw = str((res or {}).get("status", ""))
        except Exception as exc:  # noqa: BLE001
            await self._send_msg(f"실행하지 못했습니다: {exc}", parse_mode=None)
            return
        if raw.startswith("paused"):
            ko = "새 진입을 멈췄습니다. 열린 포지션 관리는 계속합니다. 다시 진입하려면 '시작'."
        else:
            ko = CONTROL_KO.get(raw, raw or "완료했습니다.")
        await self._send_msg(ko, parse_mode=None)

    async def _ko_slash(self, update, context):
        """/pos, /pnl ... 짧은 영어 명령 -> 한글 명령."""
        name = (update.message.text or "").split()[0].lstrip("/").split("@")[0].lower()
        cmd = SLASH.get(name)
        if cmd:
            await run_command(self, update, context, cmd, list(context.args or []))

    async def _ko_menu(self, update, context):
        await run_command(self, update, context, "메뉴", [])

    async def _ko_run(self, update, context):
        """메뉴 버튼."""
        query = update.callback_query
        await query.answer()
        cmd = RUN_TO_CMD.get((query.data or "").split("__", 1)[-1])
        if not cmd:
            return
        await run_command(self, _AsMessage(update), context, cmd, [])

    async def _ko_pick(self, update, context):
        """포지션 고르기 버튼 -> 확인 단계."""
        query = update.callback_query
        await query.answer()
        tid = (query.data or "").split("__", 1)[-1]
        trade = Trade.get_trades(trade_filter=Trade.id == int(tid)).first() if tid.isdigit() else None
        if not trade or not trade.is_open:
            await query.edit_message_text(text=f"#{tid} 포지션이 이미 닫혔거나 없습니다.")
            return
        await query.edit_message_text(
            text=f"#{trade.id} {trade.pair.split('/')[0]} {side_ko(trade)} 포지션을 시장가로 청산할까요?",
            reply_markup=_markup(confirm_keyboard(f"fx{trade.id}")))

    async def _ko_confirm(self, update, context):
        query = update.callback_query
        await query.answer()
        key = (query.data or "").split("__", 1)[-1]
        if key.startswith("fx") and key[2:].isdigit():
            tid = key[2:]
            trade = Trade.get_trades(trade_filter=Trade.id == int(tid)).first()
            if not trade or not trade.is_open:
                await query.edit_message_text(text=f"#{tid} 포지션이 이미 닫혔거나 없습니다.")
                return
            await query.edit_message_text(text=f"#{tid} {trade.pair.split('/')[0]} {side_ko(trade)} 청산 주문을 보냅니다.")
            await self._force_exit_action(tid)
            return
        if key == "cancel" or key not in KEY_TO_CMD:
            await query.edit_message_text(text="취소했습니다.")
            return
        cmd = KEY_TO_CMD[key]
        if key in ("all", "long", "short"):
            trades = Trade.get_open_trades()
            if key == "long":
                trades = [t for t in trades if not t.is_short]
            elif key == "short":
                trades = [t for t in trades if t.is_short]
            if not trades:
                await query.edit_message_text(text=f"{cmd}: 닫을 포지션이 없습니다.")
                return
            names = ", ".join(f"#{t.id} {t.pair.split('/')[0]}" for t in trades)
            await query.edit_message_text(text=f"{cmd}: {len(trades)}건 청산 주문을 보냅니다 - {names}")
            for t in trades:
                await self._force_exit_action(str(t.id))
            return
        await query.edit_message_text(text=f"{cmd} 실행합니다.")
        await control(self, CONFIRM_METHOD[cmd])

    def _markup(rows):
        from telegram import InlineKeyboardMarkup
        return InlineKeyboardMarkup(rows)

    Telegram._ko_command = authorized_only(_ko_command)
    Telegram._ko_menu = authorized_only(_ko_menu)
    Telegram._ko_slash = authorized_only(_ko_slash)
    Telegram._ko_run = authorized_only(_ko_run)
    Telegram._ko_pick = authorized_only(_ko_pick)
    Telegram._ko_confirm = authorized_only(_ko_confirm)

    original_app = Telegram._init_telegram_app

    def _init_telegram_app(self):
        app = original_app(self)
        # freqtrade 원래 처리기보다 먼저 등록되므로 start/stop/pause 는 여기 한글 처리기가 받는다
        app.add_handler(CommandHandler(list(SLASH), self._ko_slash))
        app.add_handler(MessageHandler(filters.TEXT & filters.Regex(PATTERN), self._ko_command))
        app.add_handler(CallbackQueryHandler(self._ko_run, pattern=r"^ko_run__"))
        app.add_handler(CallbackQueryHandler(self._ko_pick, pattern=r"^ko_fx__"))
        app.add_handler(CallbackQueryHandler(self._ko_confirm, pattern=r"^ko__"))
        logger.info("한글 텔레그램 명령어·버튼 메뉴 사용 가능: %s", ", ".join(_ALL))
        return app

    Telegram._init_telegram_app = _init_telegram_app

    original_kb = Telegram._init_keyboard

    def _init_keyboard(self):
        original_kb(self)
        if not self._config.get("telegram", {}).get("keyboard"):
            self._keyboard = [list(row) for row in KEYBOARD]

    Telegram._init_keyboard = _init_keyboard

    original_startup = Telegram._startup_telegram

    async def _startup_telegram(self):
        async def set_commands():
            await asyncio.sleep(8)  # 앱이 시작된 뒤
            try:
                await self._app.bot.set_my_commands([BotCommand(c, d) for c, d in BOT_COMMANDS])
                logger.info("텔레그램 명령 목록에 한글 설명 등록")
            except Exception as exc:  # noqa: BLE001
                logger.warning("텔레그램 명령 목록 등록 실패: %s", exc)
        asyncio.get_running_loop().create_task(set_commands())
        await original_startup(self)

    Telegram._startup_telegram = _startup_telegram
    Telegram._ko_installed = True
