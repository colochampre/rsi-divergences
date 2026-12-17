"""Contrasta las señales generadas contra los exports de TradingView.

Sin esto, senales.py es una hipótesis. Los 70 exports son el conjunto de
prueba: si la reimplementación dispara en las mismas velas en que TradingView
abrió posición, reproduce la estrategia; si no, se ve acá y no más tarde,
cuando los números ya estén publicados.

Dos medidas, y las dos importan:

  cubiertas   entradas del export que caen en una vela donde también
              disparamos nosotros. Es lo que no podemos perder.
  sobrantes   señales nuestras sin entrada correspondiente. La mayoría son
              esperables: TradingView ignora una señal si ya hay posición
              abierta en esa dirección. Las que caen con la posición cerrada
              son las que delatan un error de traducción.

Uso:
    python monitor/validar_senales.py            # una muestra de 6 pares
    python monitor/validar_senales.py AAVE SFP   # pares puntuales
    python monitor/validar_senales.py --todos
    python monitor/validar_senales.py --chart 1d # contra los exports diarios
"""
import csv
import datetime
import glob
import io
import os
import re
import shutil
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
BME = os.environ.get("BME_PATH") or os.path.join(os.path.dirname(RAIZ), "bar-magnifier-estimator")
if not os.path.isdir(BME):
    sys.exit("No encuentro bar-magnifier-estimator en %s. Cloná el repo al lado de este,\n"
             "o apuntá BME_PATH a donde esté." % BME)
sys.path.insert(0, BME)
sys.path.insert(0, AQUI)

from bme import candles, tradingview           # noqa: E402
import senales                                  # noqa: E402

#: Carpeta de exports por temporalidad del gráfico, todos con SL 5.0,
#: activación 3.0 y offset 0.6.
EXPORTS = {
    "4h": os.path.join(RAIZ, "backtest", "SL 5.0 - Trailing 3.0 Offset 0.6"),
    "1d": os.path.join(RAIZ, "backtest", "1D - SL 5.0 - Trailing 3.0 Offset 0.6"),
    "1h": os.path.join(RAIZ, "backtest", "1h - SL 5.0 - Trailing 3.0 Offset 0.6"),
}
TF = "4h"
OFFSET = 3                      # los exports vienen en UTC-3
CALENTAMIENTO = 500             # velas previas a la primera operación, como max_bars_back


def chart_de_argv(argv):
    """La temporalidad de `--chart`, 4h si no se pasa. Devuelve (chart, resto)."""
    resto = list(argv)
    chart = TF
    if "--chart" in resto:
        i = resto.index("--chart")
        if i + 1 >= len(resto):
            sys.exit("--chart necesita una temporalidad: %s" % ", ".join(sorted(EXPORTS)))
        chart = resto[i + 1].lower()
        del resto[i:i + 2]
    if chart not in EXPORTS:
        sys.exit("No hay exports para --chart %s. Opciones: %s" % (chart, ", ".join(sorted(EXPORTS))))
    return chart, resto


def leer(path):
    """tradingview.read_trades(), también para los exports diarios.

    En 1D TradingView exporta solo la fecha ("2020-11-19"), que es el día UTC
    en que abre la vela de Binance: no hay huso que corregir. El parser de bme
    espera fecha y hora, así que se completa con 00:00 en una copia temporal.
    """
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        filas = list(csv.reader(f))
    col = filas[0].index("Date and time")
    if not any(len(r) > col and len(r[col]) == 10 for r in filas[1:]):
        return tradingview.read_trades(path, OFFSET)
    for r in filas[1:]:
        if len(r) > col and len(r[col]) == 10:
            r[col] += " 00:00"
    carpeta = tempfile.mkdtemp()
    try:
        copia = os.path.join(carpeta, "export.csv")
        with io.open(copia, "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(filas)
        return tradingview.read_trades(copia, 0)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def archivos(chart=TF):
    out = {}
    for f in sorted(glob.glob(os.path.join(EXPORTS[chart], "*.csv"))):
        m = re.search(r"v1\.3_([A-Z]+)_([A-Z0-9]+)\.P_", os.path.basename(f))
        if m and m.group(1) == "BINANCE":
            out[m.group(2)] = f
    return out


def validar(sym, path, proveedor, chart=TF):
    trades = leer(path)
    paso = datetime.timedelta(seconds=candles.SECONDS[chart])
    desde = min(t.entry_time for t in trades) - paso * CALENTAMIENTO
    hasta = max(t.exit_time for t in trades) + paso * 2
    serie = proveedor.series(sym, chart, desde, hasta)
    velas = serie.candles
    cuando = [datetime.datetime.fromtimestamp(c.time / 1000, datetime.timezone.utc) for c in velas]

    # La orden se ejecuta en la apertura de la vela siguiente a la señal. Las
    # señales previas a la primera operación del export caen en el
    # calentamiento: son reales, pero no hay con qué compararlas.
    primera = min(t.entry_time for t in trades)
    ultima = max(t.exit_time for t in trades)
    disparos = senales.divergencias(velas)
    predichas = {cuando[s.index + 1]: s.long for s in disparos
                 if s.index + 1 < len(velas) and primera <= cuando[s.index + 1] <= ultima}

    exportadas = {t.entry_time: t.long for t in trades}
    cubiertas = sum(1 for e in exportadas if e in predichas)
    direccion = sum(1 for e, l in exportadas.items() if e in predichas and predichas[e] != l)

    # Una señal sobrante se explica sola si la posición seguía abierta. El caso
    # del borde es la vela donde la posición cerró: el cierre pasa adentro de
    # la vela, así que al cierre de esa misma vela TradingView todavía la tenía
    # abierta cuando evaluó la señal.
    abiertas = [(t.entry_time, t.exit_time) for t in trades]
    sobrantes = [p for p in predichas if p not in exportadas]
    dentro = sum(1 for p in sobrantes if any(a <= p < b for a, b in abiertas))
    cierre = sum(1 for p in sobrantes
                 if not any(a <= p < b for a, b in abiertas)
                 and any(b <= p < b + paso for _a, b in abiertas))
    return dict(sym=sym, n=len(exportadas), cubiertas=cubiertas, direccion=direccion,
                sobrantes=len(sobrantes), dentro=dentro, cierre=cierre,
                fuera=len(sobrantes) - dentro - cierre, velas=len(velas))


def main():
    chart, argv = chart_de_argv(sys.argv[1:])
    args = [a for a in argv if not a.startswith("--")]
    todos = "--todos" in argv
    disponibles = archivos(chart)
    if args:
        elegidos = [a if a.endswith("USDT") else a + "USDT" for a in args]
    elif todos:
        elegidos = sorted(disponibles)
    else:
        elegidos = ["AAVEUSDT", "SFPUSDT", "BATUSDT", "NEOUSDT", "STXUSDT", "DOGSUSDT"]
    proveedor = candles.get_provider("binance")

    print("%-14s %6s %9s %8s %10s %9s %8s %9s" % (
        "par", "export", "cubiertas", "%", "sobrantes", "en pos.", "cerro", "sin expl."))
    tot = dict(n=0, cubiertas=0, sobrantes=0, dentro=0, cierre=0, fuera=0, direccion=0)
    for sym in elegidos:
        if sym not in disponibles:
            print("%-14s sin export" % sym)
            continue
        r = validar(sym, disponibles[sym], proveedor, chart)
        for k in tot:
            tot[k] += r[k]
        print("%-14s %6d %9d %7.1f%% %10d %9d %8d %9d%s" % (
            r["sym"], r["n"], r["cubiertas"], 100.0 * r["cubiertas"] / r["n"],
            r["sobrantes"], r["dentro"], r["cierre"], r["fuera"],
            "  DIRECCION x%d" % r["direccion"] if r["direccion"] else ""))
    if tot["n"]:
        print("%-14s %6d %9d %7.1f%% %10d %9d %8d %9d" % (
            "TOTAL", tot["n"], tot["cubiertas"], 100.0 * tot["cubiertas"] / tot["n"],
            tot["sobrantes"], tot["dentro"], tot["cierre"], tot["fuera"]))
        if tot["direccion"]:
            print("señales con la dirección invertida: %d" % tot["direccion"])


if __name__ == "__main__":
    main()
