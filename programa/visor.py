#!/usr/bin/env python3
"""Visor local de clips y mando del buscador. Uso: python3 visor.py [carpeta de familias] [puerto]
Marca los clips a quitar en 'Familia/QUITAR.txt' y los que hay que acortar en 'Familia/RECORTAR.txt'
('archivo.mp4 | 23.4' = se queda desde el inicio hasta el segundo 23.4). Marcar no toca los vídeos: eso lo hace «Aplicar»."""
import json, math, os, re, signal, subprocess, sys, threading, unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from buscar import videos

AQUI = Path(__file__).resolve().parent
BASE = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else AQUI.parent / 'Familias'
PUERTO = int(sys.argv[2]) if len(sys.argv) > 2 else 8770
CERROJO = threading.Lock()
nfc = lambda s: unicodedata.normalize('NFC', s)

def familias():
    return sorted(p.name for p in BASE.iterdir() if p.is_dir() and p.name[0] != '.')

def clips(fam):
    if not (BASE / fam / 'clips').is_dir(): return []
    return sorted(p.name for p in (BASE / fam / 'clips').iterdir()
                  if p.suffix.lower() == '.mp4' and not p.name.startswith('.'))

def lineas(fam, archivo):
    f = BASE / fam / archivo
    return f.read_text(encoding='utf-8-sig').splitlines() if f.exists() else []

def clip_de(linea):
    return nfc(linea.split('|')[0].strip())

def anotar(fam, archivo, clip, linea):
    """Sustituye la línea de ese clip (linea=None la borra) y respeta lo que haya escrito a mano."""
    with CERROJO:
        ls = [l for l in lineas(fam, archivo) if clip_de(l) != nfc(clip)]
        if linea:
            ls.append(linea)
        ls = sorted((l for l in ls if l.strip()), key=nfc)
        f = BASE / fam / archivo
        tmp = f.with_name(f'.{archivo}.tmp')
        tmp.write_text(''.join(l + '\n' for l in ls), encoding='utf-8')
        os.replace(tmp, f)

def estado(fam):
    q = {clip_de(l) for l in lineas(fam, 'QUITAR.txt')}
    r = {}
    for l in lineas(fam, 'RECORTAR.txt'):
        m = re.fullmatch(r'(.+?)\s*\|\s*(\d+(?:[.,]\d+)?)\s*', l)
        if m: r[clip_de(m[1])] = float(m[2].replace(',', '.'))
    return [{'nombre': c, 'quitar': nfc(c) in q, 'hasta': r.get(nfc(c))} for c in clips(fam)]

FOTOS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif'}
trabajo = {'activo': False}; proceso = None

def ficha(fam):
    """Lo que hay en la carpeta, para saber qué falta por hacer."""
    d = BASE / fam; caras = d / 'caras'
    return {'clips': estado(fam), 'videos': [p.name for p in videos(d)],
            'fotos': sum(p.suffix.lower() in FOTOS and p.name[0] != '.' for p in caras.rglob('*')) if caras.is_dir() else 0, 'trabajo': trabajo}

def lanzar(fam, orden):
    """Pone en marcha buscar.py y va leyendo su avance. Solo uno a la vez."""
    global trabajo, proceso
    with CERROJO:
        if trabajo['activo']: return False
        proceso = subprocess.Popen(['caffeinate', '-i', sys.executable, '-u', str(AQUI / 'buscar.py'), orden, str(BASE / fam)], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, errors='replace', start_new_session=True)
        trabajo = t = {'activo': True, 'familia': fam, 'orden': orden, 'avance': 0, 'texto': 'Empezando…', 'avisos': [], 'mal': False}
    error = []
    lee = threading.Thread(target=lambda: error.extend(proceso.stderr), daemon=True); lee.start()

    def sigue(p=proceso):
        for l in p.stdout:
            l = l.rstrip('\n')
            if l.startswith('@ '): _, a, x = l.split(' ', 2); t.update(avance=float(a), texto=x)
            elif l.startswith('! '): t['avisos'].append(l[2:])
            elif l.startswith('= '): t['texto'] = l[2:]
        c = p.wait(); lee.join(2)
        if t.get('parado'): t['texto'] = 'Parado. Si vuelves a buscar, sigue por donde iba.'
        elif c: t.update(mal=True, texto=(''.join(error).strip() if c == 1 and 'Traceback' not in ''.join(error) else 'Ha fallado: ' + (error[-1].strip() if error else f'código {c}'))[-900:])
        t['activo'] = False
    threading.Thread(target=sigue, daemon=True).start(); return True

def parar():
    if trabajo['activo'] and proceso and proceso.poll() is None:
        trabajo['parado'] = True
        try: os.killpg(proceso.pid, signal.SIGTERM)
        except ProcessLookupError: pass

class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass

    def responde(self, codigo, cuerpo=b'', tipo='application/json; charset=utf-8'):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(cuerpo)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(cuerpo)

    def local(self):   # solo se atiende a esta misma página, abierta en este Mac
        propios = {f'127.0.0.1:{PUERTO}', f'localhost:{PUERTO}'}
        o = self.headers.get('Origin')
        return self.headers.get('Host') in propios and (o is None or urlsplit(o).netloc in propios)

    def do_GET(self):
        if not self.local(): return self.responde(403, {'error': 'no permitido'})
        partes = [unquote(p) for p in urlsplit(self.path).path.split('/') if p]
        if not partes:
            return self.responde(200, (AQUI / 'index.html').read_bytes(), 'text/html; charset=utf-8')
        if partes == ['api', 'familias']:
            return self.responde(200, familias())
        if len(partes) == 3 and partes[:2] == ['api', 'clips'] and partes[2] in familias():
            return self.responde(200, ficha(partes[2]))
        if len(partes) == 3 and partes[0] == 'video' and partes[1] in familias() and partes[2] in clips(partes[1]):
            return self.video(BASE / partes[1] / 'clips' / partes[2])
        self.responde(404, {'error': 'no existe'})

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        datos = self.rfile.read(min(n, 10000))
        if not self.local() or self.headers.get('Content-Type') != 'application/json':
            return self.responde(403, {'error': 'no permitido'})
        try:
            d = json.loads(datos); fam = d['familia']; assert isinstance(fam, str)
        except (ValueError, KeyError, TypeError, AssertionError):
            return self.responde(400, {'error': 'petición incorrecta'})
        if self.path == '/api/nueva':
            fam = fam.strip()
            if not fam or len(fam) > 60 or fam[0] == '.' or re.search(r'[/:\\\x00-\x1f]', fam): return self.responde(400, {'error': 'ese nombre no vale'})
            if nfc(fam).casefold() in {nfc(f).casefold() for f in familias()}: return self.responde(409, {'error': 'ya hay una carpeta con ese nombre'})
            for x in ('videos', 'caras'): (BASE / fam / x).mkdir(parents=True)
            return self.responde(200, familias())
        if fam not in familias(): return self.responde(404, {'error': 'esa carpeta no existe'})
        if self.path in ('/api/buscar', '/api/aplicar'):
            return self.responde(200, trabajo) if lanzar(fam, self.path[5:]) else self.responde(409, {'error': 'ya hay un trabajo en marcha'})
        if self.path == '/api/parar':
            parar(); return self.responde(200, trabajo)
        if self.path == '/api/carpeta':
            subprocess.run(['open', str(BASE / fam)]); return self.responde(200, {})
        clip = d.get('clip')
        if trabajo['activo'] and trabajo['familia'] == fam and trabajo['orden'] == 'aplicar':
            return self.responde(409, {'error': 'espera a que termine de aplicar los cambios'})
        if clip not in clips(fam):
            return self.responde(404, {'error': 'ese clip no existe'})
        if self.path == '/api/quitar' and isinstance(d.get('quitar'), bool):
            nota = 'QUITAR.txt', clip, clip if d['quitar'] else None
        elif self.path == '/api/recortar' and 'hasta' in d and d['hasta'] is None:
            nota = 'RECORTAR.txt', clip, None
        elif self.path == '/api/recortar' and type(d.get('hasta')) in (int, float) and math.isfinite(d['hasta']) and 0 < d['hasta'] < 36000:
            nota = 'RECORTAR.txt', clip, f"{clip} | {d['hasta']:.1f}"
        else:
            return self.responde(400, {'error': 'petición incorrecta'})
        try:
            anotar(fam, *nota)
        except OSError as e:
            return self.responde(500, {'error': str(e)})
        self.responde(200, estado(fam))

    def video(self, ruta):
        total = ruta.stat().st_size; a, b, codigo = 0, total - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
        if m and any(m.groups()):
            if m[1]: a = int(m[1]); b = min(int(m[2]), b) if m[2] else b
            else: a = max(0, total - int(m[2]))
            codigo = 206
            if a > b:
                self.send_response(416); self.send_header('Content-Range', f'bytes */{total}')
                self.send_header('Content-Length', '0'); self.end_headers(); return
        self.send_response(codigo)
        self.send_header('Content-Type', 'video/mp4'); self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(b - a + 1))
        if codigo == 206: self.send_header('Content-Range', f'bytes {a}-{b}/{total}')
        self.end_headers()
        try:
            with open(ruta, 'rb') as f:
                f.seek(a); falta = b - a + 1
                while falta > 0:
                    t = f.read(min(1 << 18, falta))
                    if not t: break
                    self.wfile.write(t); falta -= len(t)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

def cerrar(*_):
    parar(); os._exit(0)

if __name__ == '__main__':
    BASE.mkdir(exist_ok=True)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP): signal.signal(s, cerrar)
    print(f'Clips familiares en http://localhost:{PUERTO}  (cierra esta ventana para apagarlo)', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PUERTO), H).serve_forever()
