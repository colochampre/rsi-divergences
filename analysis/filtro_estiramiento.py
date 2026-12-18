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
    python analysis/filtro_estiramiento.py
"""
import datetime
import json
import math
import os
import statistics
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

import barrido as b                              # noqa: E402
import simular                                   # noqa: E402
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
    main()
