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
- [ ] T3 · S3 · pending authorization · sweep script
- [ ] T4 · S4 · pending · corroborate finalists

## Log

- L1 (2026-12-17, user, verbatim): "Qué necesitamos para analizar backtests y buscar un patrón adecuado para la misma estrategia pero aplicada en temporalidad 1D? En principio puedo aportar los backtests del strategy tester de TradingView con la configuración que logramos para 4h y a partir de ahí correr los mismos analisis del bar magnifier y buscar un patrón que tenga más sentido con esta temporalidad más alta para los valores de stop, trailing activation y offset. Además el RSI lenght en 4h se usa en 8 para un poco más de volatilidad del RSI, pero se podria probar por defecto en 14 o valores intermedios."
- L2 (2026-12-17, user, verbatim): "Dale, arrancá con el simulador mientras exporto los 1D. Ya dejé varios backtests en 1D con la misma config que la de 4h. Los dejé en '/backtest/1D - SL 5.0 - Trailing 3.0 Offset 0.6'"
- L3: Hardcoded 4h points: simular.CHART_TF, reglas(), MAX_HORAS=240 (10 days, would cut 1D trades at 10 bars), senales.RSI_LEN (also in the intrabar update), validators' 4h step and export folder. 1D exports carry date-only stamps ("2020-11-19"); bme.tradingview._parse expects "%Y-%m-%d %H:%M". 21 Binance exports + 1 Pionex (ignored, like in 4h).
- L4: Differential check on 4h against main (scratch copy): validar_senales identical; validar_simulacion identical except the new header line. Horizon is now 60 chart bars (240 h on 4h, unchanged). Date-only 1D stamps are the UTC day of the Binance candle (offset 0); 98.9% coverage confirms it.
- L5: 1D calibration, 21 Binance exports (2026-12-17): signals cover 2109/2132 (98.9%), 4 unexplained extras. Simulation at 1d: mean error 16.3 pp total and 0.206 t per pair with intrabar re-entry (15 extra / 72 missing), 15.1 pp and 0.186 without it. 4h sample for reference: 37.5 pp, 0.383. Missing trades lower t, as in 4h. Exports versioned because they back this finding. Next: T3 needs the user's go-ahead.
