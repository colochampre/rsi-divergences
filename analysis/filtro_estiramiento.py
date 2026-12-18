"""Filtro de estiramiento en 4h: tomar la señal solo con el precio lejos de su media.

El diagnóstico del 2026-12-18 mostró que casi toda la ventaja de 4h está en las
señales que llegan con el precio estirado en contra de la operación: el largo
con el precio muy por debajo de su SMA de 300 velas (unos 50 días), el corto
muy por encima. Este script lo simula como regla de entrada, con
simular.operaciones(filtro=...), así que una señal descartada deja libre la
posición para la siguiente.

Dos medidas del estiramiento, con d = +1 en largos y -1 en cortos:

- en %:      d * (close / SMA(300) - 1) * 100 < -umbral
- en desvíos: d * (close - SMA(300)) / STDEV(300) < -umbral, que se adapta a
  lo volátil que es cada par.

Las dos se escriben en Pine con ta.sma(close, 300) y ta.stdev(close, 300).

Cómo se controla: el monitor se reparte en orden alfabético alternado, y la
mitad A elige con 2022-2024; la mitad A en 2025+ y la mitad B desde 2022 son
el control. Ojo: el corte de 25% salió de un diagnóstico que ya miró los 65
pares y 2025+, así que ese umbral en particular no tiene un control limpio;
los demás umbrales y la versión en desvíos sí.

Uso:
    python analysis/filtro_estiramiento.py             # la simulación en los 65 pares
    python analysis/filtro_estiramiento.py --validar   # contra los exports con el filtro en 20%

--validar hace lo mismo que monitor/validar_simulacion.py, con el filtro: las
entradas del export y las simuladas se replayan con las mismas salidas a 4h,
que es la resolución del Strategy Tester. Abajo compara además lo que reporta
TradingView para esos pares desde 2022, con y sin el filtro.
"""
import datetime
import glob
import json
import math
import os
import re
import statistics
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

import barrido as b                              # noqa: E402
import simular                                   # noqa: E402
import validar_senales as vs                     # noqa: E402
import validar_simulacion as vsim                # noqa: E402
from bme import estimate                         # noqa: E402

b.CHART = "4h"
LARGO = 300
CORTE = b.CORTE
SLIPPAGE = 0.1                  # % por operación, 0,05% por lado
SALIDA = os.path.join(AQUI, "resultados", "filtro-estiramiento.json")
CONFIGS = [("sin filtro", None, None)] + \
          [("%% > %g" % u, "pct", u) for u in (10, 15, 20, 25, 30, 35)] + \
          [("desvíos > %g" % u, "z", u) for u in (1.0, 1.5, 2.0, 2.5, 3.0)]


class Estiramiento(object):
    """SMA y desvío de las últimas LARGO velas, con el precio del instante en la última."""

    def __init__(self, velas):
        self.s1 = [0.0]
        self.s2 = [0.0]
        for c in velas:
            self.s1.append(self.s1[-1] + c.close)
            self.s2.append(self.s2[-1] + c.close * c.close)

    def medir(self, i, largo, precio):
        """Devuelve (en %, en desvíos), o None si todavía no hay LARGO velas."""
        if i < LARGO - 1:
            return None
        s1 = self.s1[i] - self.s1[i - LARGO + 1] + precio
        s2 = self.s2[i] - self.s2[i - LARGO + 1] + precio * precio
        media = s1 / LARGO
        desvio = math.sqrt(max(s2 / LARGO - media * media, 0.0))
        d = 1 if largo else -1
        return d * (precio / media - 1) * 100, (d * (precio - media) / desvio if desvio else 0.0)

    def filtro(self, tipo, umbral):
        if tipo is None:
            return None
        k = 0 if tipo == "pct" else 1

        def f(i, largo, precio):
            m = self.medir(i, largo, precio)
            return m is not None and m[k] < -umbral
        return f


def operaciones(par, est, tipo, umbral):
    ops = [o for o in simular.operaciones(par.velas, par.finas["5m"], fine_tf="5m", chart_tf="4h",
                                          salidas=simular.reglas(), rsi_len=8,
                                          filtro=est.filtro(tipo, umbral))
           if o.entrada >= b.actualizar.MEDIR_DESDE]
    if ops:
        fee = estimate.funding_cost([b.actualizar._Adaptada(o.entrada, o.salida, o.largo) for o in ops],
                                    par.funding, par.sym)
        for o, f in zip(ops, fee):
            o.ret -= f
    return [(o.entrada, o.ret) for o in ops]


def bloque(ops):
    r = [x for _, x in ops]
    if len(r) < 2:
        return dict(n=len(r))
    meses = {}
    for t, x in ops:
        meses[t.strftime("%Y-%m")] = meses.get(t.strftime("%Y-%m"), 0.0) + x
    return dict(n=len(r), aciertos=round(100 * sum(x > 0 for x in r) / len(r), 1),
                media=round(statistics.mean(r), 3), t=round(b.t_de(r), 2),
                neto=round(sum(r) - SLIPPAGE * len(r), 1),
                meses=len(meses), meses_pos=sum(1 for v in meses.values() if v > 0))


EXPORTS_FILTRO = os.path.join(b.RAIZ, "backtest", "SL 5.0 - Trailing 3.0 Offset 0.6 - Estiramiento 20")
UMBRAL_EXPORTS = 20.0


def exports_filtrados():
    out = {}
    for f in sorted(glob.glob(os.path.join(EXPORTS_FILTRO, "*.csv"))):
        m = re.search(r"_BINANCE_([A-Z0-9]+)\.P_", os.path.basename(f))
        if m:
            out[m.group(1)] = f
    return out


def comparar(sym, path, prov):
    """validar_simulacion.comparar() con el filtro, a la resolución del gráfico."""
    trades = vs.leer(path)
    primera = min(t.entry_time for t in trades)
    ultima = max(t.exit_time for t in trades)
    paso = datetime.timedelta(hours=4)
    exp = estimate.run(trades, prov, sym, "4h", simular.reglas(), simular.COMISION)
    ref = {t.entry_time: f.pct for t, f in exp.pairs if f is not None}
    velas = prov.series(sym, "4h", primera - paso * simular.CALENTAMIENTO, ultima + paso * 2).candles
    fina = prov.series(sym, "4h", primera - paso, ultima + simular.horizonte("4h"))
    filtro = Estiramiento(velas).filtro("pct", UMBRAL_EXPORTS)
    ops = [o for o in simular.operaciones(velas, fina, fine_tf="4h", chart_tf="4h", filtro=filtro)
           if primera <= o.entrada <= ultima]
    mias = {}
    for o in ops:
        mias.setdefault(o.entrada, o.ret)
    return (vsim.stats(list(ref.values())), vsim.stats([o.ret for o in ops]),
            len(set(ref) & set(mias)), len(set(mias) - set(ref)), len(set(ref) - set(mias)))


def tradingview(path):
    """Lo que reporta el Strategy Tester desde 2022: retorno por operación."""
    return [t.ret for t in vs.leer(path) if t.entry_time >= b.actualizar.MEDIR_DESDE]


def validar():
    prov = b.candles.get_provider("binance")
    sin_filtro = vs.archivos("4h")
    print("salidas replayadas a 4h, filtro en %g%%\n" % UMBRAL_EXPORTS)
    print("%-10s %13s %13s %9s %7s %6s %6s" % ("par", "export n/t", "simulada n/t", "cubiertas",
                                                "extras", "faltan", "dif t"))
    tot = [0, 0, 0, 0]
    tv = {"con filtro": [], "sin filtro": []}
    for sym, path in exports_filtrados().items():
        e, s, cub, extra, falta = comparar(sym, path, prov)
        tot = [tot[0] + e["n"], tot[1] + cub, tot[2] + extra, tot[3] + falta]
        print("%-10s %6d %6.2f %6d %6.2f %8d %7d %6d %6.2f" % (
            sym, e["n"], e["t"], s["n"], s["t"], cub, extra, falta, s["t"] - e["t"]))
        tv["con filtro"] += tradingview(path)
        if sym + "USDT" in sin_filtro or sym in sin_filtro:
            tv["sin filtro"] += tradingview(sin_filtro.get(sym, sin_filtro.get(sym + "USDT")))
    print("%-10s %6d %22s %6.1f%% %5d %6d" % ("TOTAL", tot[0], "", 100.0 * tot[1] / tot[0], tot[2], tot[3]))
    print("\nStrategy Tester desde 2022, mismos pares:")
    for nombre, r in tv.items():
        if len(r) > 1:
            print("  %-10s n %5d  aciertos %4.1f%%  media %6.3f%%  t %5.2f" % (
                nombre, len(r), 100 * sum(x > 0 for x in r) / len(r), statistics.mean(r), b.t_de(r)))


def main():
    universo = sorted(b.actualizar.universo())
    mitad_a, mitad_b = set(universo[0::2]), set(universo[1::2])
    prov = b.candles.get_provider("binance")
    ops = {nombre: {"A": [], "B": []} for nombre, _, _ in CONFIGS}
    for sym in universo:
        try:
            par = b.Par(sym, prov, ["5m"])
        except ValueError as e:
            print("  %s" % e)
            continue
        est = Estiramiento(par.velas)
        lado = "A" if sym in mitad_a else "B"
        for nombre, tipo, umbral in CONFIGS:
            ops[nombre][lado] += operaciones(par, est, tipo, umbral)
        print("  %-12s %s" % (sym, lado), flush=True)

    res = {}
    for nombre, _, _ in CONFIGS:
        a = ops[nombre]["A"]
        res[nombre] = dict(
            eleccion=bloque([o for o in a if o[0] < CORTE]),
            control_periodo=bloque([o for o in a if o[0] >= CORTE]),
            control_pares=bloque(ops[nombre]["B"]))
    with open(SALIDA, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)

    print("\nneto = suma de retornos menos %.2f%% de slippage por operación\n" % SLIPPAGE)
    for clave, titulo in (("eleccion", "ELECCIÓN: mitad A, 2022-2024"),
                          ("control_periodo", "CONTROL: mitad A, 2025+"),
                          ("control_pares", "CONTROL: mitad B, 2022+")):
        print(titulo)
        print("  %-14s %6s %7s %8s %6s %8s %7s" % ("", "n", "acier.", "media", "t", "neto", "meses+"))
        for nombre, _, _ in CONFIGS:
            r = res[nombre][clave]
            if r["n"] < 2:
                print("  %-14s %6d" % (nombre, r["n"]))
                continue
            print("  %-14s %6d %6.1f%% %7.3f%% %6.2f %7.0f%% %3d/%d" % (
                nombre, r["n"], r["aciertos"], r["media"], r["t"], r["neto"], r["meses_pos"], r["meses"]))
        print()


if __name__ == "__main__":
    if "--validar" in sys.argv:
        validar()
    else:
        main()
