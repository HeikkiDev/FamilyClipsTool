# Clips familiares

Busca en vídeos familiares los momentos en que salen las personas que tú elijas, los guarda como clips y te deja revisarlos rápido: quitar, recortar o dejar. Todo ocurre en este Mac; no se sube nada a internet.

![Revisar los clips: quitar, recortar o pasar al siguiente](capturas/revisar.jpg)

## Instalar

Solo para Mac (usa la aceleración de vídeo y el reconocimiento por hardware de macOS).

    brew install ffmpeg python@3.11
    git clone https://github.com/HeikkiDev/FamilyClipsTool.git

La primera vez, `Abrir.command` ofrece descargar los modelos de caras (289 MB) y las librerías de Python que falten.

## Cómo se usa

1. Doble clic en **Abrir.command**. Se abre el visor en el navegador. Para apagarlo, cierra la ventana de Terminal.
2. **Nueva familia** crea su carpeta dentro de `Familias` y la abre en el Finder.
3. Mete los vídeos en `videos`.
4. Recorta a mano las caras (⌘⇧4 sobre un vídeo en pausa) y guárdalas en `caras` como `Ana 1.png`, `Ana 2.png`…
5. **Buscar clips**. Una hora de cinta tarda unos 10 minutos. Puedes parar y seguir otro día.
6. Revisa: `Q` quitar, `R` recortar aquí (se queda desde el principio hasta ese momento), `←` `→` cambiar de clip, espacio pausa.
7. **Aplicar cambios**. Los clips quitados y la versión entera de los recortados van a la Papelera.

Los vídeos originales solo se leen: nunca se modifican ni se borran.

Mientras busca, ya puedes ir revisando los clips que van saliendo:

![Los clips aparecen en la lista mientras se crean](capturas/buscar.jpg)

<sub>Capturas de demostración: caras pixeladas y nombres inventados. El programa no pixela los vídeos.</sub>

## Consejos para las caras

- Una sola cara por foto, lo más de frente y nítida posible. Entre 3 y 6 fotos por persona va bien.
- Los niños cambian mucho: pon fotos de cada edad. `Ana bebé`, `Ana 1` y `Ana 2` cuentan como la misma persona, Ana.
- También vale una carpeta por persona: `caras/Ana/loquesea.png`.
- Al terminar de buscar, el visor avisa de las fotos que no le sirven (sin cara, con dos caras o que se parecen más a otra persona).

## Lo que no encuentra solo

No ve lo que no tiene una cara reconocible: paisajes, recién nacidos, gente de espaldas o muy lejos. Para eso, crea un archivo de texto `AÑADIR.txt` en la carpeta de la familia y vuelve a pulsar **Buscar clips**:

    cinta2.mp4 | 3:45 - 4:00 | Fiesta de disfraces
    cinta1.mp4 | 1:18:51 - 1:19:04

Y para trozos que no quieres que saque nunca (por ejemplo, niños en el baño), `SALTAR.txt`, antes de buscar:

    cinta2.mp4 | 17:30 - 21:43

El programa no distingue qué escenas son delicadas: si no lo pones en `SALTAR.txt`, puede sacarlas y te tocará quitarlas al revisar.

## Montar la película

El programa llega hasta los clips revisados. Son archivos `.mp4` normales, así que puedes montarlos como quieras: en iMovie, DaVinci Resolve, Final Cut, CapCut… o con ffmpeg, que ya tienes instalado.

Van numerados, así que por nombre salen en el orden de las cintas. Para cambiar el orden, reordena las líneas de `lista.txt` antes del último comando.

**Si todos los clips vienen del mismo tipo de cinta**, se unen en segundos y sin perder calidad:

```bash
cd "Familias/Mi familia/clips"
ls *.mp4 | sed "s/'/'\\\\''/g; s/.*/file '&'/" > lista.txt
ffmpeg -f concat -safe 0 -i lista.txt -c copy ../../pelicula.mp4
```

**Si mezclas cintas con vídeos de móvil** u otros formatos, iguálalos primero a 1080p (con franjas negras donde haga falta) y luego únelos:

```bash
cd "Familias/Mi familia/clips"
mkdir -p ../iguales
for f in *.mp4; do
  if [ -n "$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$f")" ]; then a=0; else a=1; fi
  ffmpeg -nostdin -v error -y -i "$f" -f lavfi -i anullsrc=r=48000:cl=stereo -map 0:v:0 -map ${a}:a:0 -shortest \
    -vf "scale=iw*sar:ih,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:-1:-1,setsar=1,fps=50,format=yuv420p" \
    -c:v h264_videotoolbox -b:v 15M -video_track_timescale 12800 -c:a aac -b:a 256k -ar 48000 -ac 2 "../iguales/$f"
done
cd ../iguales
ls *.mp4 | sed "s/'/'\\\\''/g; s/.*/file '&'/" > lista.txt
ffmpeg -f concat -safe 0 -i lista.txt -c copy ../../pelicula.mp4
```

La película queda en `Familias/pelicula.mp4`. Si ffmpeg avisa de algún «Non-monotonic DTS», no pasa nada: es un ajuste de milésimas en una unión.

Con ffmpeg también se pueden añadir transiciones (filtro `xfade`), música de fondo (`amix`) o títulos. Si no te apetece pelearte con los comandos, pídeselo a un asistente de IA como Claude Code.

## Si llegan más vídeos o más caras

Añádelos a la misma carpeta y pulsa **Buscar clips**. Solo saca lo nuevo: no repite clips ni devuelve los que quitaste.

Para empezar de cero con una familia, borra sus carpetas `clips` y `.analisis` (⌘⇧. enseña las carpetas ocultas).

## Ajustes

En `programa/escenas.py`. El principal es `PARECIDO`: ahora .38. Más bajo (.33) saca más clips con más errores; más alto (.45), menos y más seguros. En una prueba con 11 cintas, .38 encontró 147 de los 165 clips elegidos a mano, y sacó 330 para revisar.

## Archivos

| | |
|---|---|
| `Abrir.command` | Arranca el visor en http://localhost:8770 |
| `programa/buscar.py` | Analizar, crear clips y aplicar cambios. También va por Terminal: `python3.11 programa/buscar.py --help` |
| `programa/caras.py` | Detectar y reconocer caras |
| `programa/escenas.py` | Decidir qué trozos son un clip |
| `programa/visor.py`, `index.html` | El visor web |
| `modelos/` | Los dos modelos de caras (InsightFace buffalo_l, solo para uso no comercial) |
| `Familias/<nombre>/` | `videos`, `caras`, `clips`, `QUITAR.txt`, `RECORTAR.txt`; el análisis guardado, en `.analisis` |

Los vídeos, las caras, los clips y los modelos no se guardan en el repositorio: `.gitignore` los deja fuera.

## Licencia

El código tiene licencia [MIT](LICENSE). Los modelos de caras (InsightFace buffalo_l) se descargan aparte y son solo para uso no comercial.
