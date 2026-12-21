# Monitoreo mensual

Recalcula el rendimiento de cada par del universo y controla la salud de la
estrategia entera: si la ventaja del conjunto de pares, con el filtro de
estiramiento y neta de deslizamiento, sigue donde se espera.

La cartera ya no se arma eligiendo pares por su `t`: las diferencias entre pares
no se distinguen del azar, y el ranking de 2022-2024 no predice el de 2025 en
adelante. El destino son todos los pares con el filtro al 25%, 5% de margen por
operación y sin apalancamiento; mientras las señales las mande TradingView (20
alertas como máximo), la transición son los 20 pares más líquidos que operan
al menos 0,5 veces por mes con el filtro en los últimos 24 meses.

No hace falta exportar nada de TradingView. Las entradas las genera
[`senales.py`](senales.py), que es la lógica de divergencia de
[`../strategy.pine`](../strategy.pine) traducida a Python, y las salidas las
resuelve el motor de replay contra velas reales de Binance.

```bash
python monitor/actualizar.py                  # todos los pares
python monitor/actualizar.py AAVE SFP         # algunos
python monitor/actualizar.py --reconstruir    # descarta la historia previa
python monitor/actualizar.py --solo-liquidez  # solo refresca la liquidez, sin simular
```

Requiere Python 3 y [bar-magnifier-estimator](https://github.com/colochampre/bar-magnifier-estimator)
clonado al lado de este repo, o `BME_PATH` apuntando a él.

---

## Lo primero: el simulador corre solo, el export calibra

El simulador mira los 65 pares todos los meses sin que nadie mueva un dedo, pero
sus números **no son intercambiables** con los del informe, que salen de los
exports de TradingView. Mezclarlos produce alarmas falsas. El motivo está
medido:

| | |
|---|---|
| entradas de TradingView que la reimplementación reproduce | 97,1% (15.588 de 16.052) |
| diferencia de retorno en las operaciones que ambas toman | 0,0000 pp |
| señales sobrantes sin explicación | 13 en 65 pares |
| operaciones que TradingView toma y acá no aparecen | 2,8% |

Ese 2,8% nace del recálculo intravela de TradingView: con
`calc_on_order_fills`, cuando un stop se ejecuta en medio de una vela la
estrategia se reevalúa ahí mismo, con el precio de ese instante como `close`.
Reproducirlo exigiría simular el orden de los eventos dentro de la vela, que es
justamente lo que un backtest no puede saber — el mismo límite que documenta la
auditoría del Bar Magnifier. Como esas operaciones resultaron rentables, su
ausencia deja el `t` de cada par entre 0,1 y 0,7 más bajo que el del informe.

Un termómetro que lee medio grado bajo sirve perfectamente para detectar fiebre,
siempre que no compares sus lecturas con las de otro termómetro. De ahí sale el
reparto de tareas:

- **El simulador corre todos los meses.** Cubre los 65 pares sin que nadie
  exporte nada y alimenta el control de salud, que lo compara contra un
  esperado medido en su misma escala, nunca contra los exports.
- **El export calibra.** [`corroborar.py`](corroborar.py) mide los exports de
  TradingView, que están en la escala del informe. Las curvas de la página usan
  los exports hasta la fecha del último de cada par y, desde ahí, las
  operaciones del simulador (`actualizar.empalmar`); la página dice cuántas son
  simuladas. No hace falta exportar todos los meses: alcanza con hacerlo de vez
  en cuando, por ejemplo una vez por año, para que el tramo simulado no crezca
  demasiado y para comprobar que el simulador sigue reproduciendo a TradingView.

```bash
python monitor/corroborar.py        # mide los CSV de backtest/corroboracion/
```

### Por qué se acumula lo corroborado

TradingView tiene un límite de velas y su ventana **se desliza**. Hoy los exports
de 4 horas arrancan en enero de 2022 —26 de los 65 pares empiezan exactamente
ahí, BTC y ETH incluidos, que cotizan desde mucho antes—, y dentro de un año van
a arrancar en enero de 2023. Sin registro, cada corroboración mediría una
ventana distinta y perdería los años más difíciles justo cuando más historia
tenés.

Por eso `corroborar.py` guarda lo medido en `corroboradas.json` y cada export
nuevo solo aporta lo que falta. La clave es el momento de entrada, así que los
exports pueden superponerse todo lo que quieran: la superposición es un control
gratis, porque una operación ya conocida tiene que volver con el mismo
resultado. Si vuelve distinta, el script avisa en vez de promediar.

TradingView a veces exporta los precios con menos decimales de los que tiene el
par: AGT, que cotiza cerca de 0,01, salió con 6 decimales en septiembre y con 5
en noviembre. Como el stop y el trailing se calculan desde el precio de entrada,
ese redondeo alcanzaba para que una operación conocida volviera distinta. Por
eso, cuando la apertura de la vela de 4 horas en Binance, redondeada a los
decimales del export, da el precio del CSV, `corroborar.py` usa la apertura, y
la salida dice cuántos precios tomó así. Las entradas que nacen del recálculo
intravela se llenan a otro precio y quedan como vienen.

El registro guarda también los parámetros con los que se midió. Si cambiás el
stop o el trailing, se niega a mezclar: las operaciones viejas describen otra
estrategia.

### La versión con filtro de estiramiento

Los exports de la estrategia con el filtro de estiramiento al 25% van a un
registro aparte, `corroboradas_est25.json`:

```bash
python monitor/corroborar.py --estiramiento=25 "backtest/SL 5.0 - Trailing 3.0 Offset 0.6 - Estiramiento 25"
```

No tocan el t ni `estado.json`, que siguen midiendo la estrategia
sin filtro. La página los usa para el botón **Filtro 25%**, que arma todo el
análisis de la cartera (curva, caída, mapa mensual, baldes, tamaño por operación,
pares que sostienen el resultado y correlaciones) con esas operaciones. El
porcentaje que lee la página es `ESTIRAMIENTO` en `actualizar.py`.

### El número que decide: descontado, no cortado

De lo registrado salen dos medidas. El **acumulado** toma todas las operaciones
por igual y tarda años en enterarse de que un par se apagó. El **descontado**
pesa cada operación según su antigüedad, con una **vida media de 24 meses**: una
operación de hace dos años vale la mitad que una de hoy, y una de enero de 2022
todavía vale un quinto.

Ese es el que decide, y reemplaza a la ventana con corte duro que había antes.
El corte duro tenía dos defectos, y los dos se pagaron caro:

- **Tiraba el pasado de golpe.** Un par que sobrevivió el mercado difícil de 2022
  no recibía ningún crédito por eso.
- **Castigaba la historia larga.** El `t` crece con la raíz del tamaño de
  muestra, así que quedarse con 107 operaciones en vez de 259 baja el `t` a la
  mitad aunque la ventaja sea idéntica. A STX casi lo saca de la cartera por
  nada: su `t` caía de 2,45 a 1,20 con la ventana, pero descontando queda en
  2,39 y su ventaja por operación sigue siendo +0,6%.

Descontar no tiene ninguno de los dos problemas, y de yapa resuelve el caso
contrario: un par con poca historia acumula poco peso total, así que su **n
efectivo** queda chico y su `t` tarda en volverse creíble. Ese n efectivo se
informa al lado del número, porque un `t` de 2,5 sobre 95 operaciones efectivas
no dice lo mismo que uno sobre 300.

Sacar un par tampoco es una condena: el monitor lo sigue midiendo estando
afuera, y si vuelve a rendir, su descontado sube y el mismo mecanismo lo nomina
para volver a entrar.

---

## El control de salud

Los avisos de sumar o sacar un par se retiraron: se apoyaban en el `t` de cada
par, y ese `t` no predice el período siguiente. Lo que sí se puede vigilar es la
ventaja del conjunto.

Cada corrida simula también cada par **con el filtro de estiramiento**
(`ESTIRAMIENTO` en `actualizar.py`), descuenta funding y `SLIPPAGE` (0,08% por
operación, medido en el VPS) y junta las operaciones de todos los pares en
`estado["salud"]`:

- la ventana son los últimos `SALUD_MESES` (6) meses completos;
- se comparan los aciertos y la media por operación con `ESPERADO` (67,4% y
  +0,39%: el simulador con filtro de 2025 en adelante, en su propia escala,
  porque lee algo más bajo que los exports) y con el punto de
  equilibrio de la ventana;
- **en línea** si la media no cae más de dos errores estándar por debajo de lo
  esperado; **vigilar** si cae más; **alerta** si la media es cero o negativa.

Las pérdidas se agrupan en el tiempo (los meses de movimientos grandes del
mercado pegan a muchos pares juntos), así que el error estándar por operación
es optimista y "vigilar" aparece también en baches que después se recuperan:
con los exports filtrados, la ventana de junio a noviembre de 2024 terminó en
alerta y el semestre siguiente volvió a +0,57%. Es una señal para mirar, no una
regla para apagar.

La cartera en vivo sigue en `pool` dentro de `estado.json`, editada a mano.

La liquidez de cada par (`estado["pares"][sym]["liquidez"]`) es el volumen medio
diario en USDT de los últimos 30 días, de las velas diarias públicas de Binance.
La página la usa para la cartera de transición de 20 pares: no se eligen por
rendimiento sino por costo, porque el deslizamiento pesa más en los pares chicos.
Se saltean los pares que casi no operan con el filtro (menos de 0,5 operaciones
por mes en los últimos 24 meses, como BTC y ETC): una alerta en un par que no
dispara es un lugar perdido. Ordenar por cantidad de señales no le ganó al azar,
así que la actividad solo descarta, no ordena.

Un par que deja de operarse (por ejemplo, una baja en Binance) se saca de
`pares.txt` y de `pool`. Su historia queda en `estado.json`, pero ya no se mide.

---

## Archivos

| Archivo | Qué hace |
|---|---|
| `senales.py` | La divergencia del Pine traducida, con el RSI de Wilder y los extremos del swing |
| `simular.py` | Estado de posición y salidas replayadas: produce las operaciones |
| `actualizar.py` | La corrida mensual: mide, guarda la historia, la liquidez y el control de salud |
| `corroborar.py` | Mide desde exports de TradingView, en la escala del informe |
| `validar_senales.py` | Contrasta las señales contra los exports de TradingView |
| `validar_simulacion.py` | Contrasta las estadísticas punta a punta, a la temporalidad del gráfico |
| `plantilla.html` | La página "Los pares vigentes": salud de la estrategia, armador de cartera, los pares y cómo se arma la cartera. `render()` la llena con `estado.json` y las operaciones de `corroboradas.json` y `corroboradas_est25.json` y la deja en `informe/monitor.html` |
| `pares.txt` | El universo monitoreado, un símbolo por línea |
| `estado.json` | Estadísticas y liquidez por par, historia mensual, cartera en vivo y control de salud |
| `corroboradas.json` | Registro acumulado de operaciones corroboradas, export tras export |
| `corroboradas_est25.json` | El mismo registro para los exports con filtro de estiramiento al 25% |
| `operaciones.json` | Las operaciones generadas, para reusar sin recalcular |

Los dos JSON los escribe el script, pero solo uno se versiona. `estado.json` es
chico y guarda la historia mensual: sin él no hay con qué comparar la corrida
siguiente, así que va al repo y cada commit muestra qué cambió. `operaciones.json`
son varios megas que se reescriben enteros cada mes y se regeneran solos: es
caché, no historia, y está ignorado.

---

## Correrlo cada mes

No hay CI en este repo, así que se agenda en la máquina. En Windows, una tarea
programada mensual:

```powershell
schtasks /create /tn "RSI monitor" /sc monthly /d 1 /st 09:00 ^
  /tr "cmd /c cd /d D:\Code\RSI Divergence Strategy && python monitor\actualizar.py >> monitor\ultima-corrida.log 2>&1"
```

La primera corrida baja años de velas de 5 minutos para todos los pares y tarda
horas. Las siguientes reusan el caché en `~/.bme-cache` y solo piden el mes
nuevo.

---

## Validar después de tocar la estrategia

Si cambian los parámetros de `strategy.pine`, hay que actualizar las constantes
de `senales.py` y `simular.py`, **y volver a validar**: los exports viejos dejan
de servir como referencia en cuanto la estrategia cambia, así que hace falta
exportar de nuevo al menos unos pares y correr

```bash
python monitor/validar_senales.py --todos
python monitor/validar_simulacion.py
```

Sin ese paso, el monitor sigue reportando números con toda confianza y ninguna
base.

Los dos validadores aceptan `--chart 1d` para contrastar contra los exports
diarios de `backtest/1D - SL 5.0 - Trailing 3.0 Offset 0.6/`. Esos exports
traen solo la fecha, que es el día UTC en que abre la vela de Binance, así que
no se les corrige el huso. Medido el 2026-12-17 sobre 21 pares: el 98,9% de
las entradas cubiertas, y un error medio de 16 pp en el total y de 0,21 en el
`t` por par. Igual que en 4h, las operaciones que faltan bajan el `t`.

`--chart 1h` contrasta contra `backtest/1h - SL 5.0 - Trailing 3.0 Offset 0.6/`,
en UTC-3 como los de 4h. Medido el 2026-12-17 sobre 6 pares: el 97,0% de las
entradas cubiertas, y un error medio de 50 pp en el total y de 0,40 en el `t`
por par, siempre con la simulación por debajo. Una operación puede durar 60
velas del gráfico con un piso de 240 horas: en 1h hay operaciones de hasta 179
velas, que con 60 se descartaban por abiertas.
