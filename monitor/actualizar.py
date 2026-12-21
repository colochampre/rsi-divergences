"""Recalcula el estado de cada par y el control de salud de la estrategia.

Pensado para correr una vez por mes. No necesita exports de TradingView: las
entradas las genera senales.py y las salidas las resuelve el replay contra
velas reales, así que lo único que hace falta es conexión.

Una regla que no se negocia: **este monitor compara consigo mismo**. Sus
números no son intercambiables con los del informe, que salen de los exports de
TradingView. Las operaciones que las dos vías comparten dan idéntico, pero el
simulador no puede generar el 2,8% que nace del recálculo intravela de
TradingView, y ese faltante deja el t entre 0,1 y 0,7 más bajo según el par.
Comparar una lectura de acá contra una del informe daría una alarma falsa;
comparar las de acá entre meses, no. Ver README.md.

El t de cada par queda como diagnóstico: ya no decide quién entra o sale. Lo que
se vigila es la estrategia entera con el filtro de estiramiento, neta de
slippage, contra lo que se espera de ella (ver `salud`).

Uso:
    python monitor/actualizar.py                  # todos los pares
    python monitor/actualizar.py AAVE SFP         # algunos
    python monitor/actualizar.py --reconstruir    # descarta la historia previa
    python monitor/actualizar.py --solo-liquidez  # solo refresca el volumen de cada par
"""
import collections
import datetime
import io
import json
import math
import re
import os
import statistics
import sys
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
BME = os.environ.get("BME_PATH") or os.path.join(os.path.dirname(RAIZ), "bar-magnifier-estimator")
if not os.path.isdir(BME):
    sys.exit("No encuentro bar-magnifier-estimator en %s. Cloná el repo al lado de este,\n"
             "o apuntá BME_PATH a donde esté." % BME)
sys.path.insert(0, BME)
sys.path.insert(0, AQUI)

from bme import candles, estimate                 # noqa: E402
import simular                                    # noqa: E402

PARES = os.path.join(AQUI, "pares.txt")
ESTADO = os.path.join(AQUI, "estado.json")
OPERACIONES = os.path.join(AQUI, "operaciones.json")
PLANTILLA = os.path.join(AQUI, "plantilla.html")
REGISTRO = os.path.join(AQUI, "corroboradas.json")    # lo escribe corroborar.py
#: Estiramiento de la versión filtrada que la página compara con la de siempre:
#: precio a más de este % de la SMA 300, en contra de la señal.
ESTIRAMIENTO = 25
PAGINA = os.path.join(RAIZ, "informe", "monitor.html")
INICIO = datetime.datetime(2021, 9, 1, tzinfo=datetime.timezone.utc)
#: Desde cuándo cuentan las operaciones. Las velas anteriores son calentamiento
#: del RSI y de los extremos del swing, nada más.
#:
#: El corte no es capricho: los últimos meses de 2021 contienen el techo del
#: ciclo, y ahí unas pocas decenas de operaciones producen más que los cuatro
#: años siguientes juntos. Midiendo desde 2021, ZEC daba 619% con t 2,60 y
#: entraba como candidato; midiendo desde 2022 da -23% con t -0,29. La ventana
#: también es la de los exports, así que las dos vías quedan comparables.
MEDIR_DESDE = datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc)
UMBRAL = 2.0
MARGEN_BAJO, MARGEN_ALTO = 1.8, 2.2
PERSISTENCIA = 2                # lecturas seguidas del mismo lado para avisar
#: Costo de ejecución por operación, en %: lo medido en el VPS del usuario.
SLIPPAGE = 0.08
#: Meses completos que mira el control de salud.
SALUD_MESES = 6
#: Lo que se espera de la estrategia con filtro, en la escala del simulador: el
#: control de salud se calcula con las operaciones simuladas, y el simulador lee
#: algo más bajo que los exports (+0,39% contra +0,43% por operación desde 2025)
#: porque no reproduce las reentradas intravela. Comparar contra el número de los
#: exports daría alarmas falsas. Simulador, 64 pares, filtro 25%, 2025 en
#: adelante, neto de funding y de 0,08% de slippage: 2.498 operaciones.
ESPERADO = dict(aciertos=67.4, media=0.39)
#: Operaciones efectivas que tiene que tener un export para que el aviso diga
#: sumar. Con 33 operaciones un t de 2,8 se sostiene en un puñado de ganadoras;
#: con cinco a ocho operaciones por mes, 100 son entre uno y dos años de historia.
MUESTRA_MINIMA = 100
PASO = datetime.timedelta(hours=4)

#: funding_cost espera entry_time / exit_time / long.
_Adaptada = collections.namedtuple("_Adaptada", "entry_time exit_time long")


def universo():
    out = []
    for linea in io.open(PARES, encoding="utf-8"):
        linea = linea.strip()
        if linea and not linea.startswith("#"):
            out.append(linea)
    return out


def leer(path, defecto):
    if not os.path.exists(path):
        return defecto
    return json.load(io.open(path, encoding="utf-8"))


def escribir(path, datos):
    json.dump(datos, io.open(path, "w", encoding="utf-8"), separators=(",", ":"))


def registro_filtrado(estiramiento):
    """Dónde guarda corroborar.py los exports con filtro de estiramiento."""
    return os.path.join(AQUI, "corroboradas_est%d.json" % estiramiento)


def _ops_pagina(registro):
    return {sym: [[_minutos(o[0]), _minutos(o[1]), o[2]] for o in r["ops"]]
            for sym, r in sorted(registro.get("pares", {}).items()) if r.get("ops")}


def _minutos(iso):
    return int(datetime.datetime.fromisoformat(iso).timestamp() // 60)


def _fecha_export(lote):
    """La fecha en que se bajó un export: la del nombre del archivo o, si no, la medición."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})\.csv$", lote.get("archivo", ""))
    return m.group(1) if m else lote.get("medido")


def empalmar(registro, simuladas):
    """Las operaciones del export y, desde la fecha del último export de cada par, las del simulador.

    Así las curvas de la página siguen creciendo con la corrida mensual aunque
    nadie vuelva a exportar de TradingView. Solo se extienden los pares que
    tienen export, y solo con operaciones que entran después de esa fecha y de la
    última entrada del export, para no repetir ninguna. El tramo simulado lee
    algo más bajo que los exports (le falta cerca del 4% de las entradas).

    Devuelve (ops, empalme): las operaciones por par en minutos y, por par
    extendido, desde qué día y cuántas operaciones simuladas se agregaron.
    """
    ops, empalme = {}, {}
    for sym, r in _ops_pagina(registro).items():
        fechas = [f for f in (_fecha_export(l) for l in registro["pares"][sym].get("lotes", [])) if f]
        extra = []
        if fechas and simuladas.get(sym):
            desde = max(fechas)
            corte = max(_minutos(desde + "T00:00:00+00:00"), max(o[0] for o in r) + 1)
            extra = sorted([_minutos(o[0]), _minutos(o[1]), o[2]] for o in simuladas[sym]
                           if _minutos(o[0]) >= corte)
        if extra:
            empalme[sym] = dict(desde=desde, n=len(extra))
        ops[sym] = r + extra
    return ops, empalme


def datos_pagina(estado):
    """El estado más lo que la página necesita para armar la cartera en el navegador.

    Las operaciones salen del registro de corroborar.py, en la escala del
    informe: entrada y salida en minutos desde epoch y el retorno neto. Después
    del último export de cada par siguen las del simulador (ver `empalmar`). Los
    umbrales viajan con los datos para que la página no repita ningún número
    que se decide acá.
    """
    datos = dict(estado)
    simuladas = leer(OPERACIONES, {})
    datos["ops"], empalme = empalmar(leer(REGISTRO, {}),
                                     {s: v for s, v in simuladas.items() if s != "filtradas"})
    filtradas, empalme_filtro = empalmar(leer(registro_filtrado(ESTIRAMIENTO), {}),
                                         simuladas.get("filtradas", {}))
    if filtradas:
        datos["filtro"] = dict(estiramiento=ESTIRAMIENTO, ops=filtradas, empalme=empalme_filtro)
    datos["empalme"] = empalme
    datos["slippage"] = SLIPPAGE
    datos["umbral"] = dict(umbral=UMBRAL, bajo=MARGEN_BAJO, alto=MARGEN_ALTO,
                           muestra=MUESTRA_MINIMA, persistencia=PERSISTENCIA)
    return datos


def render(estado):
    """Vuelca el estado dentro de la plantilla y deja la página lista.

    Los datos van embebidos en el HTML en vez de cargarse aparte: así la página
    se puede abrir desde el disco, mandar por mail o publicar sin arrastrar un
    JSON al lado.
    """
    plantilla = io.open(PLANTILLA, encoding="utf-8").read()
    html = plantilla.replace("__DATA__", json.dumps(datos_pagina(estado), separators=(",", ":")))
    if "__DATA__" in html:
        raise RuntimeError("la plantilla no tiene marcador __DATA__")
    io.open(PAGINA, "w", encoding="utf-8", newline="\n").write(html)
    return PAGINA


def estadisticas(ops):
    """Las mismas medidas que usa el informe, sobre las operaciones propias."""
    rets = [o.ret for o in ops]
    if len(rets) < 2:
        return None
    eq = peak = 1.0
    mdd = 0.0
    for x in rets:
        eq *= 1 + x / 100.0
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    anios = (ops[-1].salida - ops[0].entrada).total_seconds() / 31557600.0
    sd = statistics.pstdev(rets)
    return dict(n=len(rets), total=round(sum(rets), 1),
                t=round(statistics.mean(rets) / (sd / math.sqrt(len(rets))), 3) if sd else 0.0,
                cagr=round(100 * (eq ** (1 / anios) - 1), 1) if eq > 0 and anios > 0 else None,
                mdd=round(100 * mdd, 1),
                desde=ops[0].entrada.strftime("%Y-%m"), hasta=ops[-1].salida.strftime("%Y-%m"))


def medir(sym, proveedor, hasta):
    """Simula el par entero y devuelve (estadisticas, operaciones)."""
    velas = proveedor.series(sym, simular.CHART_TF, INICIO, hasta).candles
    if len(velas) < simular.CALENTAMIENTO:
        return None, [], []
    fina = proveedor.series(sym, simular.FINE_TF, INICIO + PASO * simular.CALENTAMIENTO, hasta)
    ops = _con_funding(simular.operaciones(velas, fina), proveedor, sym)
    if not ops:
        return None, [], []
    # La misma estrategia con el filtro de estiramiento, sobre las mismas velas:
    # alimenta el control de salud, que mide la cartera que se opera, no la del t.
    filtradas = _con_funding(simular.operaciones(
        velas, fina, filtro=simular.estiramiento(velas, ESTIRAMIENTO)), proveedor, sym)
    return estadisticas(ops), ops, filtradas


def _con_funding(ops, proveedor, sym):
    """Las operaciones desde MEDIR_DESDE, con el funding descontado del retorno."""
    ops = [o for o in ops if o.entrada >= MEDIR_DESDE]
    if ops:
        fee = estimate.funding_cost([_Adaptada(o.entrada, o.salida, o.largo) for o in ops],
                                    proveedor, sym)
        for o, f in zip(ops, fee):
            o.ret -= f
    return ops


def liquidez(sym):
    """Volumen diario medio de los últimos 30 días, en USDT, o None si no se pudo leer.

    Sale de las velas diarias públicas de Binance Futures (quoteVolume). La
    última vela es la del día en curso, incompleta, y se descarta para no
    promediar medio día contra días enteros.
    """
    url = "https://fapi.binance.com/fapi/v1/klines?symbol=%s&interval=1d&limit=31" % sym
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            velas = json.loads(r.read().decode("utf-8"))
        volumenes = [float(v[7]) for v in velas[:-1]]
        return round(sum(volumenes) / len(volumenes)) if volumenes else None
    except Exception:
        return None


def _mes(entrada):
    """'YYYY-MM' de una entrada que puede venir como datetime o como texto ISO."""
    if isinstance(entrada, str):
        return entrada[:7]
    return entrada.strftime("%Y-%m")


def _bloque(rets):
    """Cantidad, % de aciertos y media de una lista de retornos netos."""
    return dict(n=len(rets), aciertos=round(100.0 * sum(1 for x in rets if x > 0) / len(rets), 1),
                media=round(statistics.mean(rets), 3))


def salud(ops_por_par, ahora):
    """Control de salud de la estrategia entera, no de cada par.

    `ops_por_par` es {par: [(entrada, retorno), ...]} con la estrategia filtrada
    y el funding ya descontado; acá se resta el slippage por operación. Se mira
    la ventana de los últimos SALUD_MESES meses completos anteriores a `ahora`
    y se la compara con lo esperado. Un solo par no dice nada (los aciertos
    entre pares son ruido); la cartera junta sí.

    Reglas: alerta si la media neta es <= 0; vigilar si cae más de dos errores
    estándar por debajo de lo esperado; si no, en línea. Devuelve None si la
    ventana no tiene operaciones suficientes para medir.
    """
    por_mes = collections.defaultdict(list)
    for filas in ops_por_par.values():
        for entrada, ret in filas:
            por_mes[_mes(entrada)].append(ret - SLIPPAGE)

    idx = ahora.year * 12 + ahora.month - 1
    def etiqueta(i):
        return "%04d-%02d" % (i // 12, i % 12 + 1)
    ventana = [etiqueta(i) for i in range(idx - SALUD_MESES, idx)]
    rets = [x for m in ventana for x in por_mes.get(m, [])]
    if len(rets) < 2:
        return None

    b = _bloque(rets)
    ganadas = [x for x in rets if x > 0]
    perdidas = [-x for x in rets if x <= 0]
    mg = statistics.mean(ganadas) if ganadas else 0.0
    mp = statistics.mean(perdidas) if perdidas else 0.0
    # Con ganancia media mg y pérdida media mp, el % de aciertos que deja la
    # media en cero es mp / (mg + mp).
    equilibrio = round(100.0 * mp / (mg + mp), 1) if (mg + mp) else 0.0
    se = statistics.pstdev(rets) / math.sqrt(len(rets))
    t = round((b["media"] - ESPERADO["media"]) / se, 2) if se else 0.0

    # Coma decimal: la frase va tal cual a la página, que está en castellano.
    def c(v, d=2, signo=True):
        return ((("%+." if signo else "%.") + "%df" % d) % v).replace(".", ",") + "%"

    if b["media"] <= 0:
        estado = "alerta"
        por = ("En los últimos %d meses la media por operación es %s con %d operaciones: la "
               "estrategia no ganó en esta ventana. Ya pasó entre junio y noviembre de 2024 y se "
               "recuperó, así que es para revisar, no para apagar sin mirar."
               % (SALUD_MESES, c(b["media"]), b["n"]))
    elif b["media"] < ESPERADO["media"] - 2 * se:
        estado = "vigilar"
        por = ("La media de los últimos %d meses es %s, por debajo de lo esperado (%s) más "
               "allá del margen de azar (%s): conviene mirarla de cerca."
               % (SALUD_MESES, c(b["media"]), c(ESPERADO["media"]), c(2 * se, signo=False)))
    else:
        estado = "en_linea"
        por = ("La media de los últimos %d meses es %s con %s de aciertos sobre %d "
               "operaciones, dentro de lo esperado (%s)."
               % (SALUD_MESES, c(b["media"]), c(b["aciertos"], 1, False), b["n"],
                  c(ESPERADO["media"])))

    historia = [dict(m=m, **_bloque(por_mes[m])) for m in sorted(por_mes) if m < etiqueta(idx)]
    return dict(ventana_meses=SALUD_MESES, desde=ventana[0], hasta=ventana[-1], n=b["n"],
                aciertos=b["aciertos"], media=b["media"], equilibrio=equilibrio,
                esperado=dict(ESPERADO), t_vs_esperado=t, estado=estado, por=por,
                historia=historia)


def main():
    # La corrida mensual dura horas y se agenda redirigida a un log. Sin esto
    # Python bufferea la salida y el log queda vacío hasta que el proceso
    # termina, que es justo cuando ya no sirve para saber cómo viene.
    sys.stdout.reconfigure(line_buffering=True)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    reconstruir = "--reconstruir" in sys.argv
    estado = dict(tf=simular.FINE_TF, generado=None, pares={}, historia={}, pool=[])
    if not reconstruir:
        estado.update(leer(ESTADO, {}))
    estado.pop("alertas", None)     # los avisos por par los reemplazó el control de salud
    estado.setdefault("pool", [])
    estado.setdefault("historia", {})
    estado.setdefault("pares", {})

    todos = universo()
    elegidos = [a if a.endswith("USDT") else a + "USDT" for a in args] if args else todos
    if "--solo-liquidez" in sys.argv:
        for sym in elegidos:
            valor = liquidez(sym)
            print("%-14s %s" % (sym, "sin dato" if valor is None else "%.1f M USDT/dia" % (valor / 1e6)))
            if valor is not None:
                estado["pares"].setdefault(sym, {})["liquidez"] = valor
        escribir(ESTADO, estado)
        return
    ahora = datetime.datetime.now(datetime.timezone.utc)
    mes = ahora.strftime("%Y-%m")
    proveedor = candles.get_provider("binance")
    guardadas = leer(OPERACIONES, {}) if not reconstruir else {}
    # Las operaciones con filtro van aparte, bajo su propia clave, para no pisar
    # las de siempre: es un caché sin versión que nadie más lee.
    filtradas = guardadas.setdefault("filtradas", {})

    print("monitoreo a %s | %d pares | %s\n" % (simular.FINE_TF, len(elegidos), mes))
    print("%-14s %5s %8s %7s %8s %7s %s" % ("par", "ops", "total", "t", "anual", "caida", "cambio"))
    for sym in elegidos:
        try:
            st, ops, ops_filtro = medir(sym, proveedor, ahora)
        except Exception as exc:
            print("%-14s ERROR %s: %s" % (sym, type(exc).__name__, exc))
            continue
        if st is None:
            print("%-14s sin historia suficiente" % sym)
            continue
        anterior = estado["pares"].get(sym, {})
        previo = anterior.get("t")
        estado["pares"][sym] = st
        # Lo corroborado lo escribe corroborar.py desde los exports y no se
        # recalcula acá. Sobreescribir la fila entera lo borraba en la corrida
        # siguiente: la pagina se quedaba sin las columnas del export y los
        # avisos volvian a ser nominaciones hasta correr la corroboracion otra
        # vez. El registro no se pierde, pero el estado si.
        if anterior.get("corroborado"):
            estado["pares"][sym]["corroborado"] = anterior["corroborado"]
        # La liquidez tampoco la calcula medir(): se refresca y, si Binance no
        # contesta, queda la lectura anterior.
        vol = liquidez(sym)
        if vol is None:
            vol = anterior.get("liquidez")
        if vol is not None:
            estado["pares"][sym]["liquidez"] = vol
        serie = estado["historia"].setdefault(sym, [])
        if serie and serie[-1]["m"] == mes:
            serie[-1] = dict(m=mes, t=st["t"], n=st["n"], total=st["total"])
        else:
            serie.append(dict(m=mes, t=st["t"], n=st["n"], total=st["total"]))
        guardadas[sym] = [o.fila() for o in ops]
        filtradas[sym] = [o.fila() for o in ops_filtro]
        print("%-14s %5d %7.0f%% %7.2f %7.1f%% %6.1f%% %s" % (
            sym, st["n"], st["total"], st["t"],
            st["cagr"] if st["cagr"] is not None else float("nan"), st["mdd"],
            "" if previo is None else "%+.2f" % (st["t"] - previo)))
        escribir(ESTADO, estado)
        escribir(OPERACIONES, guardadas)

    estado["generado"] = ahora.strftime("%Y-%m-%d")
    # Salud de la estrategia con filtro sobre todos los pares guardados, no
    # solo los de esta corrida.
    control = salud({s: [(f[0], f[2]) for f in filas] for s, filas in filtradas.items()}, ahora)
    if control:
        estado["salud"] = control
    escribir(ESTADO, estado)
    escribir(OPERACIONES, guardadas)

    print("\npool actual: %s" % (", ".join(estado["pool"]) or "sin definir (editar estado.json)"))
    if control:
        print("salud: %s | %s" % (control["estado"].upper(), control["por"]))
    else:
        print("salud: sin operaciones suficientes en la ventana")
    print("\npagina actualizada: %s" % render(estado))


if __name__ == "__main__":
    main()
