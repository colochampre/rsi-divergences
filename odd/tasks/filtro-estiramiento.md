# Filtro de estiramiento en 4h

Objective: simulate, as an entry rule, taking 4h signals only when price is stretched against the signal relative to its 300-bar SMA, and check whether it holds.
Branch: `feat/filtro-estiramiento`. Delivery: ask-on-risk. Checks: `analysis/filtro_estiramiento.py`, `monitor/validar_*.py` unchanged on 4h.

## Specs

- S1. Simulate the filter as a rule, not as a split of existing trades: "¿Armo la simulación del filtro como regla, con esos umbrales y el control en pares no vistos?" / "Dale, si."
- S2. Thresholds near 25% (15, 20, 30) and a volatility-normalized version.
- S3. Choose on 2022-24 with half of the monitor pairs; control on 2025+ and on the other half.
- S5. "Dale, agregalo": add the filter to `strategy.pine` as an input, off by default.
- S4. Ask the user for exports when needed: "Si precisas algo de mi parte, como exports nuevos, avisame".

## Tasks

- [x] T1 (S1) inline: optional `filtro` in `simular.operaciones`, applied to signals at close and to intrabar re-entries; default unchanged.
- [x] T2 (S1-S3) inline: `analysis/filtro_estiramiento.py`, % and z-score thresholds, choice/control by period and by pair half. 529e873
- [x] T3 (S5) inline: `useStretch` / `stretchPerc` / `stretchLen` inputs in `strategy.pine`, applied to longSignal and shortSignal only.
- [x] T4 (S4) inline: compare the simulator with filtered 4h exports (AAVE, SFP, BAT, NEO, STX, DOGS): `--validar`.

## Log

- L1 (2026-12-18) User: "Dale, si. Si precisas algo de mi parte, como exports nuevos, avisame" (answering the question in S1).
- L2 Diagnostic before this feature (scratch, 65 pairs, 4h, from 2022): stretch d*(close/SMA300-1) < -25% gave 67.4% / 0.52% per trade in 2022-24 and 68.1% / 0.54% in 2025+; the other 75% of trades about 0.07%. Positive in 50 of 60 months.
- L3 T1: `filtro=None` leaves the simulator unchanged (SFPUSDT: 332 trades, 355.9%, same as `Par.operaciones`).
- L4 T2 (65 pairs, 5m exits, funding, `neto` = sum minus 0.1% per trade): mean per trade rises with the % threshold in all three blocks (choice 0.13% -> 0.46% at 20%; A 2025+ 0.26% -> 0.42%; B 0.18% -> 0.29%; at 25%: 0.54 / 0.56 / 0.43). t holds or rises with about a third of the trades. Total `neto` is similar to no filter (A 2025+: 692 vs 527 at 20%, 572 at 25%; B: 757 vs 659 / 848): the filter wins on total only if slippage exceeds about 0.04-0.07% per side. The z-score version is worse than % in every block. Choice picks 20% (best t and neto in A 2022-24, plateau 15-30%).
- L5 (2026-12-18) User: "Dale, agregalo. Luego exporto solo algunos pares en 4h o también de 1D?"
- L6 (2026-12-18) User: "Exportados". T4 (`--validar`, exits replayed at 4h): 95.9% of the 558 export entries covered, 0 extra, 23 missing; t below the export by 0.00-0.51 per pair. Strategy Tester from 2022 on the same pairs: filtered 558 trades, 72.6% wins, 1.68% per trade, t 8.70; unfiltered 1887, 69.6%, 1.23%, t 11.66.
- L7 (2026-12-18) Real slippage from the user's live Binance account (85 fills, AAVE, SFP, STX, PNUT, Sep-Dec 2026; positive = worse than the alert or trigger price): signal opens n 43, mean 4.2 bps, median 3.8; signal closes n 37, mean 1.7, median 0; stop closes n 5, mean 12.6, median 9.3. About 7 bps per round trip, 0.035-0.04% per side, between the 0.025% and 0.05% columns of L4: at that cost the unfiltered strategy still totals somewhat more in both controls (roughly 810 vs 610 in A 2025+, 1020 vs 920 in B, interpolated). Fees were not measured.
