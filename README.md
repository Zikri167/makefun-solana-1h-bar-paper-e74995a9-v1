# makefun-solana-1h-bar-paper-e74995a9-v1

[![competition](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Zikri167/makefun-solana-1h-bar-paper-e74995a9-v1/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Zikri167/makefun-solana-1h-bar-paper-e74995a9-v1/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

A deterministic dip-capitulation bot for the Solana 1-hour bars replay: it buys a symbol after a 24-bar slide of at least 7% once the latest bar stops falling, sizing near the 25% weight cap with at most six positions. Exits run on a +9% take-profit, a -5.5% stop, a trailing give-back after a +4% peak, or a 28-bar time stop, and a small 6-bar momentum probe keeps the trade count above the minimum in quiet windows.
