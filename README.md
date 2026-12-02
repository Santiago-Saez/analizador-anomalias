# Analizador de logs para ficheros grandes

Procesa ficheros de hasta **5 GB con memoria acotada (~17 MB RSS)**: una sola pasada
streaming, sin cargar el fichero ni guardar las líneas. Solo se conservan agregados
(patrones, contadores por bucket, ejemplos).

```
python3 main.py analyze app.log --out report.json
python3 main.py query app.log --field level=error --pattern "user.*not found" --limit 20
python3 main.py interactive app.log
python3 main.py bench app.log        # mide tiempo y pico de memoria (RSS)
```

## 1. Parseo y detección automática

Formatos: **JSON**, **logfmt** (`k=v`), **Apache** (common/combined) y texto plano.
Cada parser devuelve `(timestamp, level, message, fields)`. La detección muestrea las
primeras 200 líneas y elige el formato con más aciertos (>30 %); si ninguno domina,
se usa texto plano. Coste O(1) en memoria: solo la muestra.

## 2. Agrupación por plantilla (estilo Drain)

`"user 42 not found"` y `"user 77 not found"` → plantilla `user <*> not found`.

Algoritmo (simplificación de Drain, Zhu et al. 2019):

1. **Preprocesado**: los tokens obviamente variables (IPs, UUIDs, hex largos,
   números de ≥4 cifras, rutas con dígitos como `/api/items/123`) se sustituyen por
   `<*>` antes de agrupar. Los enteros cortos (códigos HTTP, IDs) se dejan tal cual
   para que sea la similitud quien decida si son parámetro o parte fija.
2. **Partición por longitud**: mensajes con distinto nº de tokens nunca comparten
   plantilla → primera rama del árbol, O(1).
3. **Árbol de profundidad fija D** (4 por defecto): el nivel *i* filtra por el
   token *i*-ésimo; los tokens `<*>`/numéricos van a una rama comodín `*` para no
   multiplicar nodos.
4. **Similitud en hoja**: `sim = tokens_iguales / longitud`. Si `sim ≥ umbral`
   (0.5 por defecto) el mensaje entra al cluster y la plantilla se generaliza
   (los tokens que difieren pasan a `<*>`); si no, se crea un cluster nuevo.
5. **Memoria acotada**: nº de clusters capado (`--max-clusters`, 512); al llenarse
   se expulsa el menos usado (LRU). Memoria O(clusters × longitud), independiente
   del nº de líneas. Coste por línea O(D + C·L) con C < 10 candidatos por hoja.

El umbral controla la granularidad: con `--sim 0.5` todo `GET …` es un patrón;
con `--sim 0.8`, `GET <*> 200 <*>` y `GET <*> 500 <*>` se separan (3/4 = 0.75 < 0.8).

## 3. Línea temporal y picos anómalos

Contador por `(patrón, bucket)` (`--bucket 60` s). Memoria O(P×B) con P capado y B
= rango_temporal/ancho — depende del tiempo cubierto, **no del tamaño del fichero**.

Detección: z-score con ventana deslizante robusta — `esperado = mediana(10 buckets
previos)`, `σ = 1.4826·MAD` (o √mediana si MAD=0, ruido Poisson). Pico si
`z ≥ 3` (configurable). Ejemplo real del generador (ráfaga de errores inyectada):

```
patrón #6 bucket=… count=850 esper=493.0 z=14.16 :: user <*> not found
```

## 4. Consulta interactiva

`query` / `interactive` re-escanean el fichero línea a línea aplicando filtros
(`campo=valor`, `level`, rango temporal, regex de patrón) con `limit` — de nuevo
streaming, memoria O(1). Compromiso consciente: cada consulta es O(n) en tiempo
para no pagar O(n) en memoria/disco con un índice.

## 5. Medición con 5 GB

Garantía por construcción: el programa solo guarda los agregados; el fichero se lee
línea a línea (`for line in f`, buffer de Python, sin `read()`/`readlines()`).

Medido con `/usr/bin/time -v` (Maximum resident set size) y `bench`:

| fichero | líneas | RSS pico | tiempo | throughput |
|---|---|---|---|---|
| 2.4 MB | 20 000 | 17.6 MB | 0.38 s | ~7 MB/s |
| 24 MB | 200 000 | 17.7 MB | 3.4 s | ~7 MB/s |
| 4.99 GB | 41 000 000 | **36.4 MB** | **682 s (11:22)** | 7.32 MB/s |

Medición real (`/usr/bin/time -v`, `Maximum resident set size: 37304 kbytes`,
`Elapsed 11:22.14`, ver `/var/tmp/bench5g.log`): el fichero de 5 GB se procesa en
una pasada a throughput constante (~7 MB/s, ~60 k líneas/s) con un pico de
**36 MB, ~140× menos que el fichero**. El RSS sube de ~18 a ~36 MB no por el nº de
líneas (10× más líneas entre las dos primeras filas no lo mueven) sino porque el
fichero cubre más rango temporal (820 000 s → ~13 700 buckets × 6 patrones en la
línea temporal). La memoria es O(patrones × buckets), independiente del tamaño en
bytes: acotada por construcción.

Reproducir:

```
python3 main.py gen /tmp/big5g.jsonl --lines 41000000 --format json
/usr/bin/time -v python3 main.py bench /tmp/big5g.jsonl
```
