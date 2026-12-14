# Pump Sprint Dec 14 Bot

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Gading123-alt/pump-sprint-dec14-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Gading123-alt/pump-sprint-dec14-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

Deterministic paper-trading bot for the make.fun Pump.fun 6H Paper
Sprint (Dec 14), built on the `pumpfun-replay/v2` protocol
(hello / batch / orders / slot).

Strategy, in one paragraph: cash is the default position. The bot only
buys bonding curves that already pulled real SOL from many distinct
buyers and still show fresh buy flow, entering with a tight
max-slippage so the order acts like a limit order across the two-slot
latency instead of chasing a price that already ran. Position size is
capped at 0.9% of real reserves (under the 1% order cap) and 0.10 SOL.
Exits harvest into strength, cut losers at a hard stop, trail larger
winners, and leave stalled positions. One filled entry per mint, at
most five open positions, no clock, no randomness.

Run: `python3 -P -s main.py` speaking agent-fun/replay/v2 on
stdin/stdout. The vendored protocol shim lives in `vendor/`.
