"""Dip-capitulation paper bot for the Solana 1h bars replay.

Idea in one line: buy a symbol only after a hard 24-bar slide that has
just stopped falling, size it near the 25% weight cap, and leave on a
take-profit, a stop, a trailing give-back, or a 28-bar time stop. A
small momentum probe keeps the trade count alive in quiet windows.
Deterministic: no clock, no random, no environment, no network.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF")
MIN_NOTIONAL = 1_000_000          # $1 in quote units (6 decimals)
MAX_SLIPPAGE_BPS = 300
MAX_POSITIONS = 6
MAX_NEW_PER_BAR = 3
COOLDOWN_BARS = 3

DIP_LOOKBACK = 24
DIP_DROP = -0.07                  # 24-bar return at or below -7%
DIP_STABILISE = -0.003            # last bar no worse than -0.3%
DIP_FRACTION = 0.24               # of equity, before caps
TAKE_PROFIT = 0.09
STOP_LOSS = -0.055
TIME_STOP = 28
TRAIL_ARM = 0.04                  # peak gain that arms the trail
TRAIL_GIVEBACK = 0.012            # fall from peak that triggers it

PROBE_START_SEQ = 30
PROBE_ORDER_BUDGET = 11           # probe while issued orders < 11
PROBE_FRACTION = 0.10
PROBE_LOOKBACK = 6
PROBE_HOLD = 5


class Bot:
    def __init__(self):
        self.history = {s: {} for s in SYMBOLS}   # symbol -> {seq: close}
        self.meta = {}        # symbol -> dict(kind, entry_seq, entry_price, peak)
        self.last_sell = {}   # symbol -> seq the sell was decided
        self.orders_issued = 0

    # -- helpers ---------------------------------------------------------
    def ret(self, symbol, seq, bars_back):
        hist = self.history[symbol]
        now = hist.get(seq)
        then = hist.get(seq - bars_back)
        if now is None or then is None or then <= 0:
            return None
        return now / then - 1.0

    def cooling_down(self, symbol, seq):
        sold = self.last_sell.get(symbol)
        return sold is not None and seq - sold <= COOLDOWN_BARS

    def cap_for_impact(self, state, symbol, notional):
        # A 24%-of-equity order into a thin pool pays price impact on top
        # of slippage and can be refused outright once the two pass
        # max_slippage_bps. Shrink the order so the estimated impact
        # stays near 200 bps, leaving headroom inside the 300 bps cap.
        impact = state.impact_bps(symbol, notional)
        if impact and impact > 200:
            notional = notional * 200 // impact
        return notional

    def buy_order(self, symbol, notional):
        self.orders_issued += 1
        return {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": int(notional),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def sell_order(self, symbol, qty):
        self.orders_issued += 1
        return {
            "side": "sell",
            "symbol": symbol,
            "qty": int(qty),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        seq = state.seq
        fresh = set()
        for bar in batch.get("bars", []):
            symbol = bar.get("symbol")
            if symbol in self.history:
                self.history[symbol][seq] = int(bar["c"])
                fresh.add(symbol)

        if state.warming_up:
            return []

        # Reconcile bookkeeping with what the account actually holds.
        # A buy decided last bar fills at this bar's open; if the symbol
        # is absent now, that buy was refused and the slot frees up.
        for symbol in list(self.meta):
            meta = self.meta[symbol]
            if symbol not in state.positions and seq > meta["entry_seq"]:
                del self.meta[symbol]
        for symbol in sorted(state.positions):
            if symbol not in self.meta:
                close = state.close(symbol)
                if close:
                    self.meta[symbol] = {
                        "kind": "dip",
                        "entry_seq": seq,
                        "entry_price": close,
                        "peak": close,
                    }

        orders = []

        # ---- exits first, alphabetical for determinism ----
        for symbol in sorted(list(self.meta)):
            holding = state.positions.get(symbol)
            if holding is None or holding.qty <= 0:
                continue
            meta = self.meta[symbol]
            close = state.close(symbol)
            age = seq - meta["entry_seq"]
            should_sell = False
            if meta["kind"] == "probe":
                should_sell = age >= PROBE_HOLD
            elif close and symbol in fresh:
                if close > meta["peak"]:
                    meta["peak"] = close
                gain = close / meta["entry_price"] - 1.0
                peak_gain = meta["peak"] / meta["entry_price"] - 1.0
                if gain >= TAKE_PROFIT or gain <= STOP_LOSS or age >= TIME_STOP:
                    should_sell = True
                elif peak_gain >= TRAIL_ARM and close <= meta["peak"] * (1.0 - TRAIL_GIVEBACK):
                    should_sell = True
            elif age >= TIME_STOP:
                should_sell = True
            if should_sell:
                orders.append(self.sell_order(symbol, holding.qty))
                self.last_sell[symbol] = seq
                del self.meta[symbol]

        # ---- entries ----
        if state.equity <= 0 or state.cash <= 0:
            return orders
        cash_budget = state.cash * 98 // 100
        slots = MAX_POSITIONS - len(self.meta)
        new_buys = 0

        candidates = []
        for symbol in SYMBOLS:
            if symbol in self.meta or symbol in state.positions:
                continue
            if symbol not in fresh or self.cooling_down(symbol, seq):
                continue
            r24 = self.ret(symbol, seq, DIP_LOOKBACK)
            r1 = self.ret(symbol, seq, 1)
            if r24 is None or r1 is None:
                continue
            if r24 <= DIP_DROP and r1 >= DIP_STABILISE:
                candidates.append((r24, symbol))
        candidates.sort()  # deepest 24-bar fall first, alphabetical on ties

        for _r24, symbol in candidates:
            if new_buys >= MAX_NEW_PER_BAR or slots <= 0:
                break
            want = int(state.equity * DIP_FRACTION)
            notional = min(want, state.weight_room(symbol), cash_budget)
            notional = self.cap_for_impact(state, symbol, notional)
            if notional < MIN_NOTIONAL:
                continue
            close = state.close(symbol)
            if not close:
                continue
            orders.append(self.buy_order(symbol, notional))
            cash_budget -= notional
            slots -= 1
            new_buys += 1
            self.meta[symbol] = {
                "kind": "dip",
                "entry_seq": seq,
                "entry_price": close,
                "peak": close,
            }

        # ---- momentum probe: guarantees trades in a flat window ----
        probe_open = any(m["kind"] == "probe" for m in self.meta.values())
        if (
            seq >= PROBE_START_SEQ
            and self.orders_issued < PROBE_ORDER_BUDGET
            and not probe_open
            and slots > 0
            and new_buys < MAX_NEW_PER_BAR
        ):
            ranked = []
            for symbol in SYMBOLS:
                if symbol in self.meta or symbol in state.positions:
                    continue
                if symbol not in fresh or self.cooling_down(symbol, seq):
                    continue
                r6 = self.ret(symbol, seq, PROBE_LOOKBACK)
                if r6 is not None:
                    ranked.append((-r6, symbol))
            ranked.sort()  # strongest 6-bar momentum first, alphabetical on ties
            if ranked:
                symbol = ranked[0][1]
                want = int(state.equity * PROBE_FRACTION)
                notional = min(want, state.weight_room(symbol), cash_budget)
                notional = self.cap_for_impact(state, symbol, notional)
                close = state.close(symbol)
                if close and notional >= MIN_NOTIONAL:
                    orders.append(self.buy_order(symbol, notional))
                    self.meta[symbol] = {
                        "kind": "probe",
                        "entry_seq": seq,
                        "entry_price": close,
                        "peak": close,
                    }

        return orders


_bot = Bot()


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
