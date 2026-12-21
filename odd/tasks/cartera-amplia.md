# Cartera amplia con filtro y control de salud

Objective: rebuild "Los pares vigentes" around how the strategy is best used: many pairs with the stretch filter at 25%, net of slippage, with a strategy-wide health check instead of per-pair add/remove alerts.
Branch: `feat/cartera-amplia`, stacked on `feat/filtro-estiramiento-monitor` (PR #30, not merged yet). Delivery: ask-on-risk. Checks: `python monitor/validar_simulacion.py` / `validar_senales.py` unchanged; page rendered headless with no JS errors.

## Specs

- S1. Destination portfolio: all pairs with the stretch filter at 25%, 5% margin per trade, no leverage. "Primero construimos cómo se provecha mejor la estrategia en el artefacto. Si hay que pasar de los 3 pares vigentes a muchos más pares, hacelo." The page opens on this portfolio with the filter on.
- S2. Transition portfolio of 20 pairs while TradingView sends the signals: "con mi plan de TradingView actual, solo puedo tener activas 20 alertas, por lo que no podría tener más de 20 pares en la cartera". Selected by liquidity (no performance rule beat random 20-pair portfolios out of sample; see L3). Pairs with fewer than 0.5 filtered trades a month over the last 24 months are skipped: "Dale, cambiá el preset de transición" (L10-L11). The transition preset sets the margin to 10% and the destination preset back to 5%: "Dale, poné el 10% en el preset de transición" (L12-L13). Answer to "¿la armo para los 64 pares (el destino, con el VPS generando señales) y muestro los 20 líquidos como la cartera de transición mientras tanto?": "Dale, si."
- S3. Slippage of 0.08% per trade subtracted from every portfolio simulation on the page, and stated in the text (measured on the user's VPS).
- S4. Replace the add/remove alerts by a health check of the whole strategy: "Dale, reemplazá los avisos por el control de salud." Proposal accepted: compare win rate and mean per trade of recent months against what is expected (~67% and ~+0.43%) and warn when they fall near break-even.
- S5. Rewrite the explanations that are no longer true: the t no longer decides the portfolio (diagnostic only); slippage is now modeled; there are out-of-sample tests. User: "Lo tuviste en cuenta? Hace falta actualizar algo de las explicaciones?"
- S6. Margin choices that fit many pairs: 3, 5, 10, 15, 20%.

## Data contract (shared by T1 and T2)

- `estado["salud"]` (written by the monthly run, embedded as `D.salud`):
  `{"ventana_meses": 6, "desde": "YYYY-MM", "hasta": "YYYY-MM", "n": int, "aciertos": pct, "media": pct_net_of_slippage, "equilibrio": pct, "esperado": {"aciertos": 67.4, "media": 0.39}, "t_vs_esperado": float, "estado": "en_linea" | "vigilar" | "alerta", "por": "one sentence in Spanish", "historia": [{"m": "YYYY-MM", "n": int, "aciertos": pct, "media": pct}, ...]}`.
  Source: simulated trades of all universe pairs WITH the stretch filter at 25%, net of funding and of `SLIPPAGE`. `equilibrio` = break-even win rate from mean win and mean loss in the window. Rule: `alerta` if `media <= 0`; `vigilar` if `media < esperado.media - 2 * se` (se = sd/sqrt(n)); else `en_linea`.
- `estado["pares"][sym]["liquidez"]`: 30-day mean daily quote volume in USDT (Binance futures public daily klines, field quoteVolume), refreshed by the monthly run.
- `D.slippage`: 0.08 (constant `SLIPPAGE` in `actualizar.py`).

## Tasks

- [x] T1 (S2, S4) delegated writer (Sonnet), parallel with T2; parent set ESPERADO on the simulator scale and comma decimals: monthly run computes filtered trades, `salud`, `liquidez`; `alertas()` retired. Surfaces: `monitor/actualizar.py`, `monitor/simular.py`, `monitor/tests/` if present.
- [x] T2 (S1-S3, S5, S6) delegated writer (Sonnet), parallel with T1; parent limited the health table to 12 months: page defaults, presets, slippage, margins, health section, texts. Surface: `monitor/plantilla.html`.
- [x] T3 parent: README, feed `salud`/`liquidez` once (bootstrap from the filtered export registry if the monthly run is not done), render, headless check, commit.
- [x] T4 (S2) inline: transition preset skips pairs with fewer than 0.5 filtered trades a month over the last 24 months (drops BTC, ETC; adds DASH, BR). Surfaces: `monitor/plantilla.html`, `monitor/README.md`, `informe/monitor.html`. Commit "feat(monitor): la transición saltea los pares que casi no operan con el filtro".
- [x] T5 (S2) inline: presets carry a margin (transition 10%, destination 5%, others keep it) and repaint the margin buttons. Surfaces: `monitor/plantilla.html`, `informe/monitor.html`. Commit "feat(monitor): el preset de transición pone 10% de margen".

Route evidence: writer trigger (a) parallel units with disjoint surfaces, each several hundred changed lines; plus context backstop of the parent session.

## Log

- L1 (2026-12-20) User: "Lo que corre en vivo lo puedo cambiar luego. Primero construimos cómo se provecha mejor la estrategia en el artefacto. Si hay que pasar de los 3 pares vigentes a muchos más pares, hacelo. Cuáles o cuántos pres deberían incluirse? Con qué porcentajes el pool y apalancamiento?"
- L2 Evidence (filtered TradingView exports, 64 pairs, net of 0.08% slippage): pair ranking does not persist (rho 0.06); more pairs raise MAR; listings since 2024 perform like older ones (+0.40 vs +0.45% per trade in 2025+); MAR is flat between 3% and 12.5% margin; above ~7.5% with 64 pairs signals are lost (8-13%); 5% loses 0-3%. 5% 1x: 12% / 14% / 22% a year (2022-24 / 2025+ / since Jul 25), max drawdown 9 / 13 / 15%.
- L3 Selecting 20 pairs (choose before, measure after, three splits, percentile vs 200 random portfolios): t highest 4/83/85, fewest signals 14/95/29, oldest 24/88/66, most signals 28/26/55. No rule is consistent.
- L4 User: "Dale, reemplazá los avisos por el control de salud. ... Con mi plan de TradingView actual, solo puedo tener activas 20 alertas". Then: "Dale, si." to 64 as destination plus 20 liquid as transition.
- L5 Strategy Manager feasibility mapped read-only; handoff left at `D:/Code/strategy-manager-senales-internas.md` for the user's Strategy Manager session.
- L6 T1: `simular.estiramiento` equals `analysis/filtro_estiramiento.Estiramiento.filtro("pct", 25)` on SFPUSDT (28/28 trades, same entries and returns); `filtro=None` unchanged (364).
- L7 Health check on the filtered exports, last 6 months (2026-06..11): 742 trades, 63.5% wins, +0.10% net, `vigilar`; Oct -0.15%, Nov -0.29% (294 trades). Clustered by month the deviation is -1.6 se instead of -2.1: losses cluster, so `vigilar` also fires in drawdowns that recover (2024-06..11 ended at -0.18%, next half +0.57%).
- L8 Scale: the monthly run feeds `salud` with simulated trades, which read lower than exports (+0.39% vs +0.43% per trade, 2025+). ESPERADO moved to the simulator scale (67.4%, +0.39%; 2,498 trades). Bootstrap `estado["salud"]` from the scratch simulator run (65 pairs, filter 25, funding): 732 trades, 62.7%, +0.03%, `vigilar`, t -2.31.
- L9 T3: `--solo-liquidez` filled 64 pairs; transition top 20 by volume: BTC ETH ZEC SOL NEAR STRK ZETA AAVE AKE VVV CKB USELESS ETC AGT FARTCOIN CRV JASMY BLUR APE SKY. Page headless OK (default 64 pairs, filter on, 5%: 17.9% a year, 14.8% max drawdown, MAR 1.21; transition preset 20 pairs). Note: the sizing table flags 5% as "borde" with 64 pairs (1/20 of capital, 20 positions reached).
- L10 2026-12-21 user: "Creo que lo prefiero así, porque BTC tiene desde 2022 solo 23 operaciones en el strategy tester y una curva inconsistente [...] Claramente hay pares que hay que priorizar por sobre otros para aprovechar, como dijiste, liquidez y cantidad de operaciones" / "Dale, cambiá el preset de transición".
- L11 Evidence: ranking the transition by filtered signal count does not beat random 20-of-top-40 out of sample (CAGR percentile 98/81/54 raw count, 77/46/55 monthly rate, 77/55/9 last 12 months). Excluding dead slots is kept as a floor only: BTC and ETC fire 0.3 filtered trades a month; the rest of the top 20 fire 0.8-5. Threshold 0.5 (not 1.0, which would also drop SKY at 0.8). New list: ETH ZEC SOL NEAR STRK ZETA AAVE AKE VVV CKB USELESS AGT FARTCOIN CRV JASMY BLUR APE SKY DASH BR (headless). At 5%, net of slippage: 2025+ 7.2%/5.6%/MAR 1.29/911 trades vs 5.5%/5.7%/0.97/850 before; in-sample, BR's +1.88% (z 2.1) inflates it.
- L12 2026-12-21 user: "Con el 5% y 20 los pares cuántas señales se pierden? A lo mejor buscar que no se pierda ninguna señal vale menos que aumentar el % del pool. Se puede buscar un % que se beneficie más aunque pierda más señales?" / "Dale, poné el 10% en el preset de transición".
- L13 Margin sweep on the new 20 (net of slippage, 1x): max 10 simultaneous positions ever, so 3-10% lose no signal and MAR is flat (2025+: 5% 7.2%/5.6%/1.29; 10% 14.5%/10.9%/1.32). From 12.5% signals are lost and MAR falls; since Jul 2025, 20% earned 5.4% vs 7.0% at 10% with double drawdown. Headless: transition preset gives 10% (button pressed) and 9.2% a year over 2022+; destination preset returns to 5% and 17.9%.
