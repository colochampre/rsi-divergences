# Estrategia 1h

Objective: check whether the 4h strategy, or a variant of its exits and RSI length, holds on 1h.
Branch: `feat/estrategia-1h`, stacked on `feat/estrategia-1d` (PR #25). Delivery: ask-on-risk. Checks: `monitor/validar_*.py --chart 1h`, `analysis/barrido.py`.

## Specs

- S1. Calibrate the simulator on 1h against the user's exports: "Exporté algunos. En la carpeta '/backtest/1h -...'".
- S2. Test the current 4h config and variants on 1h, the way 1D was swept: "se puede probar directamente qué pasaría con las configuraciones actuales de 4h y variandolas como hicimos con 1D?"
- S3. The exports were hand-picked: "las que subí son solo algunas de las que ascencían sin tanto ruido visual". They serve calibration only; the sweep must not choose pairs from them (assumption: use the monitor universe, `monitor/pares.txt`).

## Tasks

- [x] T1 (S1) inline: add the 1h exports to the validators; signal coverage and simulation error. 480c9d1
- [x] T2 (S2, S3) inline: make `analysis/barrido.py` take the chart timeframe and a pair list not drawn from exports; horizon check; probe of the replay cost.
- [ ] T3 (S2) inline: grid on 1h, control on unseen pairs and 2025+.

## Log

- L1 (2026-12-17) User: "Después, como pasar de 4h a 1D empeoró, me interesa saber qué pasaría en 1h. Para esto precisaria generar backtests para esa temporalidad? O se puede probar directamente qué pasaría con las configuraciones actuales de 4h y variandolas como hicimos con 1D?"
- L2 (2026-12-17) User: "Exporté algunos. En la carpeta '/backtest/1h -...'. Las curvas del strategy tester son mucho más ruidosas en general, y las que subí son solo algunas de las que ascencían sin tanto ruido visual. En las de 4h era más raro que se genere ruido, pero acá es mucho más común, por lo que genera dudas de entrada, al menos con las configs actuales"
- L3 Six exports (ACU, AGT, BAN, COAI, JELLYJELLY, VVV), all in `monitor/pares.txt`, 2025-01 to 2026-12 (TradingView history limit on 1h). 5m cache covers them.
- L4 T1: signals 97.0% covered (2146 of 2212), 0 unexplained. Trades last up to 179 bars on 1h (p99 67), so the 60-bar horizon dropped trades; added a 240-hour floor (4h and 1D unchanged: 240 h and 60 days). Simulation error at 1h: 49.6 pp total, 0.40 t, always below the export (4h: 0.38).
- L5 T2 probe, current config, 6 neutral pairs from 2022: pooled t 2.34 at 30m, 1.12 at 15m, 0.25 at 5m; 1.85 s per combo at 5m. Pair split for 1h: the 6 hand-picked export pairs are left out; the other 59 alternate alphabetically, 30 to choose and 29 for external control. 1D splits unchanged (600 / 750 combos, 21 pairs, 44 control).
