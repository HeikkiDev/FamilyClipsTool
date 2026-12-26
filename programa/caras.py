"""Detectar caras, reconocerlas y leer las fotos de referencia de la carpeta 'caras'."""
import os, re, subprocess, tempfile, unicodedata
from pathlib import Path
import cv2, numpy as np, onnxruntime as ort

MODELOS = Path(__file__).resolve().parent.parent / 'modelos'
FOTOS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif'}
nfc = lambda s: unicodedata.normalize('NFC', s)


def _sesion(archivo, coreml):
    o = ort.SessionOptions(); o.log_severity_level = 3
    hay = ort.get_available_providers()
    p = [x for x in (['CoreMLExecutionProvider'] if coreml else []) + ['CPUExecutionProvider'] if x in hay]
    return ort.InferenceSession(str(MODELOS / archivo), o, providers=p)


class Caras:
    PLANTILLA = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)

    def __init__(s, coreml=False, lado=640):
        s.det, s.rec, s.n = _sesion('det_10g.onnx', coreml), _sesion('w600k_r50.onnx', coreml), lado
        s.di, s.ri = s.det.get_inputs()[0].name, s.rec.get_inputs()[0].name

    def detectar(s, img, minimo=.5):
        """[(caja x1 y1 x2 y2, confianza, 5 puntos)]"""
        h, w = img.shape[:2]; r = min(s.n / h, s.n / w)
        im = cv2.resize(img, (int(w * r), int(h * r))); c = np.zeros((s.n, s.n, 3), np.uint8); c[:im.shape[0], :im.shape[1]] = im
        o = s.det.run(None, {s.di: cv2.dnn.blobFromImage(c, 1 / 128, (s.n, s.n), (127.5,) * 3, swapRB=True)}); B, S, K = [], [], []
        for i, paso in enumerate((8, 16, 32)):
            conf = o[i].reshape(-1); caja = o[i + 3].reshape(-1, 4) * paso; pts = o[i + 6].reshape(-1, 10) * paso
            g = s.n // paso; a = np.repeat(np.stack(np.mgrid[:g, :g][::-1], -1).reshape(-1, 2) * paso, 2, 0).astype(np.float32)
            k = conf >= minimo
            if not k.any(): continue
            a, caja = a[k], caja[k]
            B.append(np.hstack([a - caja[:, :2], a + caja[:, 2:]])); S.append(conf[k]); K.append(pts[k].reshape(-1, 5, 2) + a[:, None])
        if not B: return []
        B, S, K = np.vstack(B) / r, np.hstack(S), np.vstack(K) / r
        q = cv2.dnn.NMSBoxes([[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in B], S.tolist(), minimo, .4)
        return [(B[i], float(S[i]), K[i]) for i in np.array(q).reshape(-1)]

    def huella(s, img, puntos):
        """512 números que describen la cara; dos caras de la misma persona dan un producto alto."""
        m, _ = cv2.estimateAffinePartial2D(puntos.astype(np.float32), s.PLANTILLA, method=cv2.LMEDS)
        if m is None: return None
        x = cv2.dnn.blobFromImage(cv2.warpAffine(img, m, (112, 112)), 1 / 127.5, (112, 112), (127.5,) * 3, swapRB=True)
        e = s.rec.run(None, {s.ri: x})[0][0]
        return e / np.linalg.norm(e)


def personas(nombres):
    """{foto: persona}. 'Ana 3' y 'Ana bebé 2' son Ana si hay otra foto que se llame solo 'Ana' o 'Ana <número>'."""
    base = {n: re.sub(r'[\s_-]*\d+$', '', n).strip() or n for n in map(nfc, nombres)}
    solos = set(base.values())
    def corta(p):
        t = p.split()
        for i in range(1, len(t)):
            if ' '.join(t[:i]) in solos: return ' '.join(t[:i])
        return p
    return {n: corta(p) for n, p in base.items()}


def fotos(carpeta):
    """Fotos sueltas ('Ana 1.png') y también carpetas por persona ('Ana/loquesea.png'): [(ruta, nombre, persona)]"""
    carpeta = Path(carpeta); sueltas, out = [], []
    if not carpeta.is_dir(): return out
    for p in sorted(carpeta.iterdir()):
        if p.name.startswith('.'): continue
        if p.is_dir(): out += [(q, f'{nfc(p.name)}/{nfc(q.stem)}', nfc(p.name)) for q in sorted(p.iterdir()) if q.suffix.lower() in FOTOS and q.name[0] != '.']
        elif p.suffix.lower() in FOTOS: sueltas.append(p)
    P = personas([p.stem for p in sueltas])
    return [(p, nfc(p.stem), P[nfc(p.stem)]) for p in sueltas] + out


def depurar(X, quien):
    """Quita las fotos que se parecen más a otra persona que a la suya (recién nacidos, caras borrosas…)."""
    X, quien = np.asarray(X), np.asarray(quien); malas = {}
    while True:
        k = [i for i in range(len(X)) if i not in malas]; peor = None
        for i in k:
            C = X[k] @ X[i]; q = quien[k]; yo = np.array(k) == i
            suya = C[(q == quien[i]) & ~yo]; otra = C[q != quien[i]]
            if not len(suya) or not len(otra): continue          # si es la única foto de alguien, se respeta
            d = otra.max() - suya.max()
            if otra.max() > .3 and d > 0 and (peor is None or d > peor[0]): peor = (d, i, quien[np.array(k)[np.argmax(np.where(q != quien[i], C, -1))]])
        if peor is None: return malas
        malas[peor[1]] = str(peor[2])


def abrir(ruta):
    if ruta.suffix.lower() in ('.heic', '.heif'):       # fotos de iPhone: las convierte el propio Mac
        with tempfile.TemporaryDirectory() as t:
            q = Path(t) / 'f.jpg'; subprocess.run(['sips', '-s', 'format', 'jpeg', str(ruta), '--out', str(q)], capture_output=True)
            return cv2.imread(str(q)) if q.exists() else None
    fd, nada = os.dup(2), os.open(os.devnull, os.O_WRONLY)     # calla los avisos inofensivos de libpng
    try: os.dup2(nada, 2); return cv2.imdecode(np.fromfile(ruta, np.uint8), cv2.IMREAD_COLOR)
    finally: os.dup2(fd, 2); os.close(fd); os.close(nada)


def referencias(carpeta, motor=None):
    """({persona: matriz de huellas}, [avisos])"""
    F = fotos(carpeta); motor = motor or (Caras() if F else None); X, Q, N, avisos = [], [], [], []
    for ruta, nombre, quien in F:
        im = abrir(ruta)
        if im is None: avisos.append(f'{nombre}: no puedo abrir esta foto'); continue
        e = min(1, 500 / max(im.shape[:2])); im = cv2.resize(im, None, fx=e, fy=e, interpolation=cv2.INTER_AREA) if e < 1 else im
        h, w = im.shape[:2]; im = cv2.copyMakeBorder(im, *[int(h * .4)] * 2, *[int(w * .4)] * 2, cv2.BORDER_CONSTANT)
        c = sorted(motor.detectar(im, .3), key=lambda t: -(t[0][2] - t[0][0]) * (t[0][3] - t[0][1]))
        if not c: avisos.append(f'{nombre}: no veo ninguna cara, no la uso'); continue
        a = [(b[2] - b[0]) * (b[3] - b[1]) for b, _, _ in c]
        if len(a) > 1 and a[1] > .45 * a[0]: avisos.append(f'{nombre}: hay más de una cara, no la uso (recorta una sola)'); continue
        v = motor.huella(im, c[0][2])
        if v is not None: X.append(v); Q.append(quien); N.append(nombre)
    malas = depurar(X, Q) if X else {}
    avisos += [f'{N[i]}: se parece más a {o} que a {Q[i]}, no la uso' for i, o in malas.items()]
    G = {}
    for i, q in enumerate(Q):
        if i not in malas: G.setdefault(q, []).append(X[i])
    return {q: np.array(v) for q, v in G.items()}, avisos
