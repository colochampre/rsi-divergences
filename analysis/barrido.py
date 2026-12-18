"""Barrido de parámetros de la estrategia en 1D y 1h: salidas y largo del RSI.

La config de 4h (SL 5, activación 3, offset 0.6, RSI 8) se ajustó para velas
de 4 horas. En 1D el rango de cada vela es varias veces mayor, así que esos
valores probablemente quedan chicos. Este script prueba una grilla de
combinaciones con el simulador propio (monitor/simular.py), sin exportar nada
de TradingView.

Cómo se elige, para no quedarse con un pico de azar:

- Solo se mide desde 2022, como el monitor (ver MEDIR_DESDE en
  monitor/actualizar.py: el techo de 2021 distorsiona todo lo que lo incluye).
- Tramo de elección: 2022-2024. Tramo de control: 2025 en adelante. La grilla
  se ordena solo con el primero; el segundo se mira únicamente para los
  finalistas.
- Se ordena por la meseta, no por el pico: el puntaje de una combinación es el
  peor t agregado entre ella y sus vecinas de grilla (un paso en cada eje).
- El t es el de todas las operaciones de los 21 pares juntas, con el costo de
  funding descontado como en el monitor.

Las salidas se resuelven a 5m en toda la grilla. La idea inicial era filtrar
a 30m y afinar solo los finalistas, pero la sonda (2026-12-17, config actual,
6 pares) mostró que no hace falta y que además confundiría: el replay a 5m
tarda 0,23 s contra 0,06 s a 30m, y el t agregado pasa de 0,90 a 30m a 0,49 a
15m y a 0,17 a 5m. Lo que pesa es cargar las velas, no el replay. Las de 5m
ya están en el caché de bar-magnifier-estimator desde la corrida del monitor;
las de 15m y 30m de la sonda se arman agregando esas, sin descargar nada.

Uso:
    python analysis/barrido.py --sonda     # costo y efecto de 30m, 15m y 5m con la config actual
    python analysis/barrido.py             # la grilla 1 entera a 5m
    python analysis/barrido.py --grilla 2  # la grilla 2, con control en los otros pares del monitor
    python analysis/barrido.py --chart 1h  # la grilla de 1h; ver pares_de_eleccion()

En 1h (sonda del 2026-12-17, mismos 6 pares) el replay a 5m tarda 1,85 s por
combinación y el t agregado de la config actual cae de 2,34 a 30m a 0,25 a 5m.
"""
import collections
import datetime
import glob
import itertools
import json
import math
import os
import re
import statistics
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
MONITOR = os.path.join(RAIZ, "monitor")
BME = os.environ.get("BME_PATH") or os.path.join(os.path.dirname(RAIZ), "bar-magnifier-estimator")
if not os.path.isdir(BME):
    sys.exit("No encuentro bar-magnifier-estimator en %s." % BME)
sys.path.insert(0, BME)
sys.path.insert(0, MONITOR)

from bme import candles, estimate                # noqa: E402
import actualizar                                # noqa: E402
import simular                                   # noqa: E402
import validar_senales as vs                     # noqa: E402

CHART = "1d"                     # se cambia con --chart
CORTE = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
SALIDA = os.path.join(AQUI, "resultados")
MUESTRA = ["AAVEUSDT", "SFPUSDT", "BATUSDT", "NEOUSDT", "STXUSDT", "DOGSUSDT"]

#: Ejes de cada grilla. Grilla 1: el SL y la activación se estiran respecto de
#: 4h porque la vela diaria recorre más; el RSI va del 8 de 4h al 14 por
#: defecto. Grilla 2: afina donde la 1 mostró la misma dirección en los dos
#: tramos (RSI 10-14, activación cerca de 7, offset chico) y suma el offset de
#: 1-1,5 que propuso el usuario. Como la dirección de la 2 salió de mirar el
#: tramo de control de la 1, ese tramo ya no está limpio: sus finalistas se
#: miden además en los pares del monitor que el barrido nunca vio.
GRILLAS_1D = {
    "1": collections.OrderedDict([
        ("rsi", [8, 10, 11, 12, 14]),
        ("sl", [5.0, 7.5, 10.0, 12.5, 15.0]),
        ("act", [3.0, 5.0, 7.0, 9.0, 11.0]),
        ("off", [0.6, 1.0, 1.5, 2.0, 3.0]),
    ]),
    "2": collections.OrderedDict([
        ("rsi", [14, 13, 12, 11, 10]),
        ("sl", [5.0, 7.5, 10.0, 12.5, 15.0]),
        ("act", [5.0, 6.0, 7.0, 8.0, 9.0]),
        ("off", [0.4, 0.6, 0.8, 1.0, 1.2, 1.5]),
    ]),
}
#: En 1h la vela recorre menos que en 4h, así que la grilla baja el SL, la
#: activación y el offset alrededor de la config actual, y el RSI va de 6 a 14.
GRILLAS_1H = {
    "1": collections.OrderedDict([
        ("rsi", [6, 8, 10, 12, 14]),
        ("sl", [2.0, 3.0, 4.0, 5.0, 7.0]),
        ("act", [1.0, 1.5, 2.0, 3.0, 4.0]),
        ("off", [0.2, 0.3, 0.4, 0.6, 0.8]),
    ]),
}
GRILLAS = {"1d": GRILLAS_1D, "1h": GRILLAS_1H}
GRILLA = GRILLAS_1D["1"]
ARCHIVOS = {"1d": {"1": "barrido-1d.json", "2": "barrido-1d-g2.json"},
            "1h": {"1": "barrido-1h.json"}}
ACTUAL = dict(rsi=8, sl=5.0, act=3.0, off=0.6)
FINALISTAS = 15


class _Funding(object):
    """Proveedor mínimo para estimate.funding_cost() con las tasas ya bajadas.

    funding_cost() pide las tasas al proveedor con un rango que sale de las
    operaciones, y el caché guarda rangos exactos: cada combinación de la
    grilla sería una descarga nueva. Así se baja una vez por par y se reusa la
    misma cuenta que el monitor.
    """

    def __init__(self, tasas):
        self.tasas = tasas

    def funding(self, symbol, start, end):
        return self.tasas


def serie_cacheada(proveedor, sym, tf="5m"):
    """La serie fina más larga que ya está en el caché, sin descargar nada.

    El caché de bme guarda cada rango por separado, con el inicio y el fin en
    el nombre. Pedir exactamente un rango que ya existe lo lee del disco.
    """
    patron = os.path.join(proveedor.cache_dir, "%s_%s_%s_*_*.json" % (proveedor.name, sym, tf))
    mejor = None
    for f in glob.glob(patron):
        m = re.search(r"_(\d+)_(\d+)\.json$", f)
        desde, hasta = int(m.group(1)), int(m.group(2))
        if mejor is None or (desde, -hasta) < (mejor[0], -mejor[1]):
            mejor = (desde, hasta)
    if mejor is None:
        return None
    utc = datetime.timezone.utc
    return proveedor.series(sym, tf, datetime.datetime.fromtimestamp(mejor[0], utc),
                            datetime.datetime.fromtimestamp(mejor[1], utc))


def agrupar(serie, tf):
    """Velas de `tf` armadas desde una serie más fina, alineadas a UTC."""
    paso = candles.SECONDS[tf] * 1000
    out = []
    for c in serie.candles:
        inicio = c.time - c.time % paso
        if out and out[-1].time == inicio:
            u = out[-1]
            out[-1] = candles.Candle(inicio, u.open, max(u.high, c.high), min(u.low, c.low), c.close)
        else:
            out.append(candles.Candle(inicio, c.open, c.high, c.low, c.close))
    return candles.CandleSeries(out, candles.SECONDS[tf])


class Par(object):
    """Las velas de un par, cargadas una vez para todas las combinaciones."""

    def __init__(self, sym, proveedor, lupas):
        self.sym = sym
        fina = serie_cacheada(proveedor, sym)
        if fina is None or not len(fina):
            raise ValueError("sin velas de 5m en el caché para %s" % sym)
        self.desde_fino = datetime.datetime.fromtimestamp(fina.candles[0].time / 1000,
                                                          datetime.timezone.utc)
        self.fin = datetime.datetime.fromtimestamp(fina.candles[-1].time / 1000,
                                                   datetime.timezone.utc)
        self.velas = proveedor.series(sym, CHART, actualizar.INICIO, self.fin).candles
        self.finas = {tf: (fina if tf == "5m" else agrupar(fina, tf)) for tf in lupas}
        self.funding = _Funding(proveedor.funding(
            sym, actualizar.MEDIR_DESDE - datetime.timedelta(days=1),
            self.fin + datetime.timedelta(days=1)))

    def operaciones(self, combo, tf):
        salidas = simular.reglas(combo["sl"], combo["act"], combo["off"])
        ops = [o for o in simular.operaciones(self.velas, self.finas[tf], fine_tf=tf,
                                              chart_tf=CHART, salidas=salidas,
                                              rsi_len=combo["rsi"])
               if o.entrada >= actualizar.MEDIR_DESDE]
        if ops:
            fee = estimate.funding_cost([actualizar._Adaptada(o.entrada, o.salida, o.largo)
                                         for o in ops], self.funding, self.sym)
            for o, f in zip(ops, fee):
                o.ret -= f
        return ops


def t_de(rets):
    if len(rets) < 2:
        return 0.0
    sd = statistics.pstdev(rets)
    return statistics.mean(rets) / (sd / math.sqrt(len(rets))) if sd else 0.0


def resumen(ops_por_par):
    """t agregado de todas las operaciones, en cada tramo, y el de cada par."""
    eleccion = [o.ret for ops in ops_por_par.values() for o in ops if o.entrada < CORTE]
    control = [o.ret for ops in ops_por_par.values() for o in ops if o.entrada >= CORTE]
    return dict(
        n=len(eleccion), t=round(t_de(eleccion), 3),
        media=round(statistics.mean(eleccion), 3) if eleccion else 0.0,
        n_ctrl=len(control), t_ctrl=round(t_de(control), 3),
        media_ctrl=round(statistics.mean(control), 3) if control else 0.0,
        por_par={s: round(t_de([o.ret for o in ops if o.entrada < CORTE]), 2)
                 for s, ops in ops_por_par.items()})


def clave(combo):
    return "rsi%(rsi)d_sl%(sl)g_act%(act)g_off%(off)g" % combo


def valida(combo):
    """bme rechaza offset >= activación: esa salida cerraría en o bajo la entrada."""
    return combo["off"] < combo["act"]


def combos():
    ejes = list(GRILLA)
    for valores in itertools.product(*GRILLA.values()):
        combo = dict(zip(ejes, valores))
        if valida(combo):
            yield combo


def vecinas(combo):
    """La combinación y las que están a un paso de grilla en un solo eje."""
    out = [combo]
    for eje, valores in GRILLA.items():
        i = valores.index(combo[eje])
        for j in (i - 1, i + 1):
            if 0 <= j < len(valores):
                v = dict(combo)
                v[eje] = valores[j]
                if valida(v):
                    out.append(v)
    return out


def cargar(pares, lupas):
    proveedor = candles.get_provider("binance")
    out = []
    for sym in pares:
        try:
            out.append(Par(sym, proveedor, lupas))
        except ValueError as e:
            print("  %s" % e)
    return out


def sonda():
    """¿Cuánto cuesta y cuánto cambia mirar a 30m, 15m y 5m?"""
    lupas = ["30m", "15m", "5m"]
    print("config actual en %s, %d pares, desde %s\n" % (CHART, len(MUESTRA), actualizar.MEDIR_DESDE.date()))
    pares = cargar(MUESTRA, lupas)
    filas = {}
    for tf in lupas:
        inicio = time.time()
        ops = {p.sym: p.operaciones(ACTUAL, tf) for p in pares}
        seg = time.time() - inicio
        todas = [o.ret for v in ops.values() for o in v]
        filas[tf] = {s: t_de([o.ret for o in v]) for s, v in ops.items()}
        print("%-4s %5.2f s  ops %4d  t agregado %5.2f  media %5.2f%%" % (
            tf, seg, len(todas), t_de(todas), statistics.mean(todas)))
    print("\nt por par:   %s" % "  ".join("%8s" % tf for tf in lupas))
    for p in pares:
        print("%-12s %s" % (p.sym, "  ".join("%8.2f" % filas[tf][p.sym] for tf in lupas)))


def control_externo(elegidos, proveedor, excluir):
    """Los finalistas en los pares del monitor que el barrido no usó, desde 2022."""
    otros = [s for s in actualizar.universo() if s not in excluir]
    ops = {clave(c): {} for c in elegidos}
    inicio = time.time()
    for k, sym in enumerate(otros, 1):
        try:
            par = Par(sym, proveedor, ["5m"])
        except ValueError as e:
            print("  %s" % e)
            continue
        for c in elegidos:
            ops[clave(c)][sym] = par.operaciones(c, "5m")
        del par
        if k % 10 == 0:
            print("  control externo %d/%d  %.0f s" % (k, len(otros), time.time() - inicio))
    out = {}
    for c in elegidos:
        rets = [o.ret for v in ops[clave(c)].values() for o in v]
        pares = [t_de([o.ret for o in v]) for v in ops[clave(c)].values() if len(v) > 1]
        out[clave(c)] = dict(pares=len(pares), n=len(rets), t=round(t_de(rets), 3),
                             media=round(statistics.mean(rets), 3) if rets else 0.0,
                             positivos=sum(1 for t in pares if t > 0))
    return out


def pares_de_eleccion():
    """Los pares con los que se elige, y los que quedan fuera del control externo.

    En 1D se eligió con los pares de los exports. En 1h los exports los eligió
    el usuario entre los que subían sin ruido, así que no sirven ni para elegir
    ni para controlar: quedan fuera, y el resto del monitor se reparte en orden
    alfabético alternado, uno para elegir y el siguiente para el control.
    """
    exports = set(vs.archivos(CHART))
    if CHART == "1d":
        return sorted(exports), exports
    resto = sorted(s for s in actualizar.universo() if s not in exports)
    eleccion = resto[0::2]
    return eleccion, exports | set(eleccion)


def barrido(nombre="1"):
    """La grilla entera a 5m, par por par para no tener 21 series en memoria."""
    os.makedirs(SALIDA, exist_ok=True)
    proveedor = candles.get_provider("binance")
    lista = list(combos())
    ops = {clave(c): {} for c in lista}
    simbolos, excluir = pares_de_eleccion()
    print("%s | %d pares | grilla de %d combinaciones a 5m" % (CHART, len(simbolos), len(lista)))
    inicio = time.time()
    for k, sym in enumerate(simbolos, 1):
        try:
            par = Par(sym, proveedor, ["5m"])
        except ValueError as e:
            print("  %s" % e)
            continue
        for c in lista:
            ops[clave(c)][sym] = par.operaciones(c, "5m")
        del par
        print("  %2d/%d %-10s %5.0f s" % (k, len(simbolos), sym, time.time() - inicio))

    grilla = {clave(c): dict(c, **resumen(ops[clave(c)])) for c in lista}
    for c in lista:
        grilla[clave(c)]["meseta"] = round(min(grilla[clave(v)]["t"] for v in vecinas(c)), 3)
    orden = sorted(lista, key=lambda c: -grilla[clave(c)]["meseta"])
    elegidos = orden[:FINALISTAS]
    if nombre == "1" and ACTUAL not in elegidos:
        elegidos.append(ACTUAL)
    externo = {}
    if nombre != "1" or CHART != "1d":
        externo = control_externo(elegidos, proveedor, excluir)
        for c in elegidos:
            grilla[clave(c)]["externo"] = externo[clave(c)]
    with open(os.path.join(SALIDA, ARCHIVOS[CHART][nombre]), "w", encoding="utf-8") as f:
        json.dump(grilla, f, indent=1)

    print("\nmejores mesetas (elección 2022-2024 | control 2025+)")
    print("%-28s %7s | %6s %6s %7s | %6s %6s %7s" % (
        "combinación", "meseta", "n", "t", "media", "n", "t", "media"))
    for c in elegidos:
        r = grilla[clave(c)]
        print("%-28s %7.2f | %6d %6.2f %6.2f%% | %6d %6.2f %6.2f%%" % (
            clave(c), r["meseta"], r["n"], r["t"], r["media"],
            r["n_ctrl"], r["t_ctrl"], r["media_ctrl"]))
    if externo:
        print("\ncontrol externo: %d pares del monitor que no se usaron, desde 2022"
              % len([s for s in actualizar.universo() if s not in excluir]))
        print("%-28s %6s %6s %7s %10s" % ("combinación", "n", "t", "media", "pares t>0"))
        for c in elegidos:
            e = externo[clave(c)]
            print("%-28s %6d %6.2f %6.2f%% %6d/%d" % (
                clave(c), e["n"], e["t"], e["media"], e["positivos"], e["pares"]))


if __name__ == "__main__":
    if "--chart" in sys.argv:
        CHART = sys.argv[sys.argv.index("--chart") + 1].lower()
    if "--sonda" in sys.argv:
        sonda()
    else:
        nombre = sys.argv[sys.argv.index("--grilla") + 1] if "--grilla" in sys.argv else "1"
        if CHART not in GRILLAS:
            sys.exit("--chart tiene que ser una de: %s" % ", ".join(sorted(GRILLAS)))
        if nombre not in GRILLAS[CHART]:
            sys.exit("--grilla tiene que ser una de: %s" % ", ".join(sorted(GRILLAS[CHART])))
        GRILLA = GRILLAS[CHART][nombre]
        barrido(nombre)
