#!/bin/zsh
# Doble clic para abrir el programa en el navegador. Cierra esta ventana para apagarlo.
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
URL=http://localhost:8770/
if curl -s -o /dev/null $URL; then open $URL; exit; fi
if ! command -v ffmpeg >/dev/null; then echo "Falta ffmpeg. Instálalo con:  brew install ffmpeg"; read -k1; exit 1; fi
PY=
for p in .venv/bin/python python3.11 python3; do
  if $p -c 'import cv2, numpy, onnxruntime' 2>/dev/null; then PY=$p; break; fi
done
if [[ -z $PY ]]; then
  echo "Faltan unas librerías de Python (unos 100 MB)."
  read -q "R?¿Las descargo e instalo en esta carpeta? (y/n) " || exit 1
  echo; B=$(command -v python3.11 || command -v python3)
  $B -m venv .venv && .venv/bin/pip install -r requisitos.txt || { echo "No se han podido instalar."; read -k1; exit 1; }
  PY=.venv/bin/python
fi
if [[ ! -s modelos/det_10g.onnx || ! -s modelos/w600k_r50.onnx ]]; then
  echo "Faltan los modelos de reconocimiento de caras (InsightFace buffalo_l, 289 MB, solo para uso no comercial)."
  read -q "R?¿Los descargo? (y/n) " || exit 1
  echo; mkdir -p modelos; Z=modelos/.descarga.zip
  curl -fL --progress-bar -o $Z "${MODELOS_URL:-https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip}" \
    && echo "80ffe37d8a5940d59a7384c201a2a38d4741f2f3c51eef46ebb28218a7b0ca2f  $Z" | shasum -a 256 -c - >/dev/null \
    && unzip -oqj $Z det_10g.onnx w600k_r50.onnx -d modelos \
    || { rm -f $Z; echo "La descarga ha fallado o no es el archivo esperado. Vuelve a intentarlo."; read -k1; exit 1; }
  rm -f $Z
fi
(sleep 1; open $URL) &
exec $PY programa/visor.py
