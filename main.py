"""Proven-curve limit-entry bot: hello, batch, orders, slot.

Lessons burned in by the dev replay, in order. Chasing newborn curves
loses: the two-slot latency means the launch bundle has already moved
the price before a market order lands. Capping winners with a small
take-profit on mature momentum also loses after the 125 bps-per-side
fee. What survives is narrower: only curves that already pulled real
money from many distinct buyers, entered with a tight max-slippage so
the order behaves like a limit order and simply fails (costing only
the fixed tx fee) when the price ran away during latency, retried a
bounded number of times while fresh buy flow continues. Exits cut
losers hard, harvest into strength with a tight-slippage sell, and
let larger winners run behind a trailing stop. Cash is the default.
Deterministic: no clock, no randomness, sorted candidates.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

SOL = 1_000_000_000
FEE_BPS = 125
TX_FEE = 105_000
FLOW_WINDOW = 300
MIN_REAL = 18 * SOL
MAX_REAL = 80 * SOL
MIN_BUYERS = 15
MAX_SIZE = 100_000_000
SIZE_FRAC = 0.009
MIN_SIZE = 11_000_000
BUY_SLIPPAGE = 500       # bps: a limit order, not a chase
MAX_ATTEMPTS = 20
STOP_LOSS = -0.12
HARVEST = 0.09
TRAIL_ARM = 0.18
TRAIL_FRAC = 0.22
STALL_AFTER = 1000
TIME_STOP = 6000
MAX_FILLED = 60


class Coin:
    __slots__ = ("born", "price", "peak", "real", "buyers", "flow",
                 "last_slot", "complete")

    def __init__(self, slot):
        self.born = slot
        self.price = 0.0
        self.peak = 0.0
        self.real = 0
        self.buyers = set()
        self.flow = deque()
        self.last_slot = slot
        self.complete = False


class Bot:
    def __init__(self):
        self.coins = {}
        self.filled = set()
        self.attempts = {}
        self.entries = {}
        self.first_slot = None

    def observe(self, batch):
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot
        for ev in batch["events"]:
            mint = ev.get("mint")
            if not mint:
                continue
            coin = self.coins.get(mint)
            if coin is None:
                coin = self.coins[mint] = Coin(ev.get("slot", slot))
            kind = ev.get("event")
            if kind == "CompleteEvent":
                coin.complete = True
                continue
            vt = int(ev.get("virtual_token_reserves") or 0)
            vs = int(ev.get("virtual_sol_reserves")
                     or ev.get("virtual_quote_reserves") or 0)
            if vt > 0 and vs > 0:
                coin.price = vs / vt
                coin.peak = max(coin.peak, coin.price)
            real = int(ev.get("real_sol_reserves")
                       or ev.get("real_quote_reserves") or 0)
            if real > 0 or kind == "CreateEvent":
                coin.real = real
            coin.last_slot = ev.get("slot", slot)
            if kind == "TradeEvent":
                amount = int(ev.get("sol_amount") or ev.get("quote_amount") or 0)
                coin.flow.append((ev.get("slot", slot), bool(ev.get("is_buy")), amount))
                while coin.flow and coin.flow[0][0] < slot - FLOW_WINDOW:
                    coin.flow.popleft()
                if ev.get("is_buy") and ev.get("user"):
                    coin.buyers.add(ev["user"])
        for mark in batch["marks"]:
            coin = self.coins.get(mark["mint"])
            if coin is None:
                coin = self.coins[mark["mint"]] = Coin(mark["slot"])
            vt = int(mark["virtual_token_reserves"])
            vs = int(mark["virtual_quote_reserves"])
            if vt > 0 and vs > 0:
                coin.price = vs / vt
                coin.peak = max(coin.peak, coin.price)
            coin.real = int(mark["real_quote_reserves"])
        for fill in batch["fills"]:
            if fill.get("status") == "filled" and fill.get("side") == "buy":
                mint = fill["mint"]
                self.filled.add(mint)
                cost = int(fill["quote_lamports"]) + int(
                    fill.get("tx_fee_lamports") or TX_FEE)
                if mint not in self.entries:
                    self.entries[mint] = {
                        "slot": fill.get("slot", slot), "cost": cost,
                        "peak_price": self.coins[mint].price
                        if mint in self.coins else 0.0,
                        "peak_net": -1.0,
                    }
                else:
                    self.entries[mint]["cost"] += cost

    def recent_flow(self, coin, slot):
        buys = sells = 0
        for fslot, is_buy, amount in coin.flow:
            if fslot < slot - FLOW_WINDOW:
                continue
            if is_buy:
                buys += amount
            else:
                sells += amount
        return buys, sells

    def urgent(self, slot):
        # The guardrail needs 20 round trips; do not drift under it.
        elapsed = slot - (self.first_slot or slot)
        return elapsed > 35_000 and len(self.filled) < 24

    def candidates(self, state, slot):
        pending_mints = {p.order["mint"] for p in state.pending.values()}
        urgent = self.urgent(slot)
        min_real = 6 * SOL if urgent else MIN_REAL
        min_buyers = 6 if urgent else MIN_BUYERS
        scored = []
        for mint, coin in self.coins.items():
            if mint in self.filled or mint in pending_mints or coin.complete:
                continue
            if self.attempts.get(mint, 0) >= MAX_ATTEMPTS:
                continue
            age = slot - coin.born
            if not (300 <= age <= 9000) or slot - coin.last_slot > 30:
                continue
            if not (min_real <= coin.real <= MAX_REAL):
                continue
            if len(coin.buyers) < min_buyers or coin.price <= 0:
                continue
            if coin.peak > 0 and coin.price < 0.75 * coin.peak:
                continue
            buys, sells = self.recent_flow(coin, slot)
            if buys < 2 * SOL or buys < 1.6 * max(sells, 1):
                continue
            scored.append((-buys, mint))
        scored.sort()
        return [mint for _, mint in scored]

    def net_mark(self, state, mint):
        pos = state.positions.get(mint)
        entry = self.entries.get(mint)
        coin = self.coins.get(mint)
        if pos is None or entry is None or coin is None or coin.price <= 0:
            return None
        gross = pos.token_amount * coin.price
        impact = gross / (coin.real + 30 * SOL) if coin.real > 0 else 0.05
        net = gross * (1.0 - FEE_BPS / 10_000.0) * (1.0 - min(impact, 0.2)) - TX_FEE
        return net / entry["cost"] - 1.0

    def exits(self, state, slot):
        orders = []
        pending_mints = {p.order["mint"] for p in state.pending.values()}
        for mint in sorted(state.positions):
            if mint in pending_mints:
                continue
            entry = self.entries.get(mint)
            coin = self.coins.get(mint)
            net = self.net_mark(state, mint)
            if entry is None or coin is None or net is None:
                continue
            entry["peak_price"] = max(entry["peak_price"], coin.price)
            entry["peak_net"] = max(entry["peak_net"], net)
            held = slot - entry["slot"]
            hard = (
                net <= STOP_LOSS
                or (entry["peak_net"] >= TRAIL_ARM
                    and coin.price <= entry["peak_price"] * (1.0 - TRAIL_FRAC))
                or (held >= STALL_AFTER and net < 0.0)
                or held >= TIME_STOP
            )
            if hard:
                orders.append({
                    "side": "sell", "mint": mint,
                    "token_amount": state.positions[mint].token_amount,
                    "max_slippage_bps": 3000,
                })
            elif net >= HARVEST and entry["peak_net"] < TRAIL_ARM:
                orders.append({
                    "side": "sell", "mint": mint,
                    "token_amount": state.positions[mint].token_amount,
                    "max_slippage_bps": 150,
                })
        return orders

    def on_batch(self, state, batch):
        slot = batch["slot"]
        self.observe(batch)
        orders = self.exits(state, slot)
        room = (state.hello["caps"]["max_open_positions"]
                - state.committed_position_count())
        if room > 0 and len(self.filled) < MAX_FILLED:
            cash = state.free_cash_lamports()
            slip = 800 if self.urgent(slot) else BUY_SLIPPAGE
            for mint in self.candidates(state, slot):
                if room <= 0:
                    break
                coin = self.coins[mint]
                size = min(MAX_SIZE, int(coin.real * SIZE_FRAC),
                           state.max_buy_lamports(mint))
                if size < MIN_SIZE or size + TX_FEE > cash:
                    continue
                orders.append({
                    "side": "buy", "mint": mint, "quote_lamports": size,
                    "max_slippage_bps": slip,
                })
                self.attempts[mint] = self.attempts.get(mint, 0) + 1
                cash -= size + TX_FEE
                room -= 1
        return orders[: state.hello["caps"]["max_orders_per_batch"]]


BOT = Bot()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
