# Estrategia 1D: exits and RSI length for the daily timeframe

Objective: find stop, trailing activation/offset and RSI length that fit the same strategy on 1D, using the own simulator and confirming finalists with TradingView exports.
Branch: feat/estrategia-1d · Delivery: ask-on-risk · Test runner: none in repo (checks are scripted comparisons against TradingView exports).

## Specs

- S1. Simulator accepts 1D: "Dale, arrancá con el simulador mientras exporto los 1D." Chart timeframe, RSI length and exits (SL, activation, offset) become parameters; defaults stay the current 4h values so the monthly monitor does not change.
- S2. Calibrate against 1D exports: "Ya dejé varios backtests en 1D con la misma config que la de 4h. Los dejé en '/backtest/1D - SL 5.0 - Trailing 3.0 Offset 0.6'". Measure entry coverage and return difference like the 4h 97.1%.
- S3. Sweep: "buscar un patrón que tenga más sentido con esta temporalidad más alta para los valores de stop, trailing activation y offset. Además el RSI lenght en 4h se usa en 8 para un poco más de volatilidad del RSI, pero se podria probar por defecto en 14 o valores intermedios." Not yet authorized beyond the plan; replay at 30m to filter, 5m for finalists; pick a plateau, time split out of sample, pooled t.
- S4. Finalists confirmed with TradingView exports through corroboration (the simulator nominates, the export decides).

## Tasks

- [x] T1 · S1 · inline · parametrize senales/simular, validators take `--chart 1d` and date-only exports · commit: 0cd0869
- [x] T2 · S2 · inline · run validar_senales and validar_simulacion on the 1D exports · commit: 0cd0869
- [x] T3 · S3 · inline · sweep script `analysis/barrido.py`, whole grid at 5m (see L7, L9) · commit: pending
- [ ] T4 · S4 · pending · corroborate finalists

## Log

- L1 (2026-12-17, user, verbatim): "Qué necesitamos para analizar backtests y buscar un patrón adecuado para la misma estrategia pero aplicada en temporalidad 1D? En principio puedo aportar los backtests del strategy tester de TradingView con la configuración que logramos para 4h y a partir de ahí correr los mismos analisis del bar magnifier y buscar un patrón que tenga más sentido con esta temporalidad más alta para los valores de stop, trailing activation y offset. Además el RSI lenght en 4h se usa en 8 para un poco más de volatilidad del RSI, pero se podria probar por defecto en 14 o valores intermedios."
- L2 (2026-12-17, user, verbatim): "Dale, arrancá con el simulador mientras exporto los 1D. Ya dejé varios backtests en 1D con la misma config que la de 4h. Los dejé en '/backtest/1D - SL 5.0 - Trailing 3.0 Offset 0.6'"
- L3: Hardcoded 4h points: simular.CHART_TF, reglas(), MAX_HORAS=240 (10 days, would cut 1D trades at 10 bars), senales.RSI_LEN (also in the intrabar update), validators' 4h step and export folder. 1D exports carry date-only stamps ("2020-11-19"); bme.tradingview._parse expects "%Y-%m-%d %H:%M". 21 Binance exports + 1 Pionex (ignored, like in 4h).
- L4: Differential check on 4h against main (scratch copy): validar_senales identical; validar_simulacion identical except the new header line. Horizon is now 60 chart bars (240 h on 4h, unchanged). Date-only 1D stamps are the UTC day of the Binance candle (offset 0); 98.9% coverage confirms it.
- L5: 1D calibration, 21 Binance exports (2026-12-17): signals cover 2109/2132 (98.9%), 4 unexplained extras. Simulation at 1d: mean error 16.3 pp total and 0.206 t per pair with intrabar re-entry (15 extra / 72 missing), 15.1 pp and 0.186 without it. 4h sample for reference: 37.5 pp, 0.383. Missing trades lower t, as in 4h. Exports versioned because they back this finding. Next: T3 needs the user's go-ahead.
- L6 (2026-12-17, user, verbatim): "En este caso, afinar a 5m los finalistas, sería mucho más pesado que hacerlo como con los de 4h? Vale la pena en comparación con por ejemplo 15m? Si vale la pena, o el peso no es significativo, vamos con 5m. Podes arrancar el barrido"
- L7: Probe (`barrido.py --sonda`, current config on 1D, 6 pairs, from 2022): replay 0.06 s at 30m, 0.10 s at 15m, 0.23 s at 5m; pooled t 0.90 / 0.49 / 0.17. 5m is cheap (loading candles dominates) and 15m still overstates, so the whole grid runs at 5m and the 30m filter is dropped. 5m candles come from the monitor's cache (2021-11-23 to 2026-12-02), no downloads. Window from 2022-01-01 like the monitor (MEDIR_DESDE); choice 2022-2024, control 2025+; ranking by plateau (worst pooled t among the combo and its one-step neighbours); funding subtracted with estimate.funding_cost.
- L8: TradingView 1D exports from 2022 still give t 1.8-4.4 per pair on the probe's pairs (pooled 11.92 over 1732 trades across 21), against -1.1 to 1.4 replayed at 5m. The simulator at 1d resolution matches the exports (L5), so the gap is the emulator's assumed intrabar path on daily candles with a 0.6% offset. Consequence for S4: a 1D export without bar magnifier cannot decide; finalists must be measured at 5m (corroborar.py replays at 5m) or exported with use_bar_magnifier.
- L9: Sweep (600 valid combos, 21 pairs, 5m, 1070 s). Best plateau rsi14_sl5_act9_off0.6: choice t 2.22 (n 540), control t -0.04 (n 341). None of the top 15 plateaus holds in control (best: rsi14_sl7.5_act7_off0.6, 0.81). 22 combos reach choice t > 2 and 4 reach control t > 2; correlation choice vs control 0.32. Current config: -0.20 plateau, control -0.74. Consistent across both periods (median t choice/control): RSI 8 worst (0.36/-0.86), RSI 10-14 better; activation 7 best (1.31/0.29); offset 0.6, the grid edge, best (1.20/0.44). Conclusion: no robust 1D config in this grid; the only stable signals are direction, not a pick. Decision pending with the user.
