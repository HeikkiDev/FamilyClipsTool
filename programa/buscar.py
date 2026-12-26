#!/usr/bin/env python3
"""Buscar en los vídeos de una familia los momentos en que salen las caras de su carpeta 'caras' y sacar los clips.

  python3 buscar.py caras   "Familias/Mi familia"                 comprueba las fotos de referencia
  python3 buscar.py buscar  "Familias/Mi familia" [--parecido .38] analiza los vídeos y crea los clips que falten
  python3 buscar.py aplicar "Familias/Mi familia"                 aplica QUITAR.txt y RECORTAR.txt

Los vídeos originales solo se leen: nunca se modifican, mueven ni borran."""
import argparse, json, math, multiprocessing as mp, os, re, shutil, subprocess, sys, tempfile, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VIDEOS = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.mpg', '.mpeg', '.mts', '.m2ts', '.dv', '.vob', '.wmv', '.3gp'}
TROZO = 60          # segundos de vídeo que analiza de una vez cada proceso
PROCESOS = 3
nfc = lambda s: unicodedata.normalize('NFC', s)


def avance(fraccion, texto):
    print(f'@ {fraccion:.4f} {texto}', flush=True)      # el visor lee estas líneas


def plural(n, x):
    return f"{n} {x if n == 1 else ' '.join(p + 's' for p in x.split())}"


def orden(args, **k):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, errors='replace', **k)


def natural(s):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r'(\d+)', nfc(s))]


# ---------- la carpeta de la familia ----------

def videos(fam):
    out = []
    for d in (fam, fam / 'videos'):
        if d.is_dir(): out += [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in VIDEOS and p.name[0] != '.']
    out.sort(key=lambda p: natural(p.stem)); return out


def nombre_cinta(p):
    return re.sub(r'\s+', ' ', re.sub(r'\s-\s|[|:/\\]', ' ', nfc(p.stem))).strip()


def segundos(t):
    """'3:45', '1:18:51', '1h18m51s' o '225' -> segundos"""
    t = t.strip().lower().replace(',', '.')
    m = re.fullmatch(r'(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s?)?', t)
    if ':' not in t and m and any(m.groups()): return int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + float(m[3] or 0)
    if not re.fullmatch(r'\d+(:\d+){1,2}(\.\d+)?', t): raise ValueError(t)
    s = 0.
    for x in t.split(':'): s = s * 60 + float(x)
    return s


def tramos(fam, archivo, cintas):
    """Lee SALTAR.txt / AÑADIR.txt: 'vídeo | desde - hasta | texto opcional' -> {vídeo: [(a, b, texto)]}"""
    out, avisos = {}, []
    f = next((p for p in fam.iterdir() if nfc(p.name) == nfc(archivo)), None)
    por = {n: p for p in cintas for n in (nfc(p.name).casefold(), nfc(p.stem).casefold())}
    for l in f.read_text(encoding='utf-8-sig').splitlines() if f else []:
        if not l.strip() or l.lstrip().startswith('#'): continue
        c = [x.strip() for x in l.split('|')]
        try:
            p = por[nfc(c[0]).casefold()]; a, b = map(segundos, re.split(r'\s*(?:-|–|\ba\b)\s*', c[1], maxsplit=1))
            if not b > a: raise ValueError
            out.setdefault(p, []).append((a, b, re.sub(r'[|:/\\\s]+', ' ', c[2]).strip() if len(c) > 2 else ''))
        except (KeyError, ValueError, IndexError): avisos.append(f'{archivo}: no entiendo la línea «{l.strip()}»')
    return out, avisos


def leer(f, defecto):
    try: return json.loads(f.read_text(encoding='utf-8'))
    except FileNotFoundError: return defecto


def guardar(f, datos):
    t = f.with_name('.' + f.name + '.tmp'); t.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding='utf-8'); os.replace(t, f)


# ---------- análisis de cada vídeo ----------

def ficha(p):
    r = orden(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', p]); j = json.loads(r.stdout or '{}')
    v = next((s for s in j.get('streams', []) if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')), None)
    if not v: raise ValueError('no tiene imagen o está dañado')
    dura = float(j['format'].get('duration') or v.get('duration') or 0)
    if dura <= 0: raise ValueError('no sé cuánto dura')
    n, d = map(int, (v.get('sample_aspect_ratio') or '1:1').replace('N/A', '1:1').split(':')); sar = n / d if n and d else 1
    w, h = v['width'] * sar, v['height']
    giro = next((abs(int(x['rotation'])) for x in v.get('side_data_list', []) if 'rotation' in x), 0)
    if giro % 180 == 90: w, h = h, w
    e = 576 / min(w, h); par = [0, 0, 0]
    for t in {max(0., dura * f - 3) for f in (.15, .5, .85)}:      # ¿entrelazado, y qué campo va primero?
        for m in re.findall(r'Multi frame detection: TFF:\s*(\d+) BFF:\s*(\d+) Progressive:\s*(\d+)', orden(['ffmpeg', '-hide_banner', '-nostdin', '-ss', t, '-t', 6, '-i', p, '-map', f"0:{v['index']}", '-vf', 'idet', '-an', '-f', 'null', '-']).stderr)[-1:]:
            par = [a + int(b) for a, b in zip(par, m)]
    tasa = int(v.get('bit_rate') or j['format'].get('bit_rate') or 0)
    return dict(dura=dura, ancho=int(w * e / 2 + .5) * 2, alto=int(h * e / 2 + .5) * 2, pista=v['index'], campos=('tff' if par[0] >= par[1] else 'bff') if par[0] + par[1] > par[2] else None,
                tasa=tasa, lineas=min(v['width'], v['height']), hdr=v.get('color_transfer') in ('arib-std-b67', 'smpte2084'), audio=any(s['codec_type'] == 'audio' for s in j['streams']))


_motor = None


def _empieza():
    global _motor
    import cv2; from caras import Caras
    cv2.setNumThreads(1); _motor = Caras(True)


def _analiza(a):
    """Un fotograma por segundo: guarda dónde hay caras, su huella y los cambios de plano."""
    import cv2, numpy as np
    p, f, t0, sal = a; w, h = f['ancho'], f['alto']; R, E, i = [], [], 0
    with tempfile.TemporaryDirectory(prefix='clips_') as tmp:
        cor, err = Path(tmp) / 'cortes.txt', open(Path(tmp) / 'err.txt', 'w+')
        fc = (f"[0:{f['pista']}]split[a][b];[a]" + (f"bwdif=mode=send_frame:parity={f['campos']}," if f['campos'] else '')
              + f"fps=1,scale={w}:{h},format=bgr24[o];[b]scale=180:144,scdet=t=8,metadata=print:key=lavfi.scd.time:file=cortes.txt[c]")
        P = subprocess.Popen(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-ss', str(t0), '-t', str(TROZO), '-i', str(p), '-filter_complex', fc,
                              '-map', '[o]', '-f', 'rawvideo', 'pipe:1', '-map', '[c]', '-f', 'null', '-'], stdout=subprocess.PIPE, stderr=err, cwd=tmp)
        while True:
            b = P.stdout.read(w * h * 3)
            if len(b) < w * h * 3: break
            im = np.frombuffer(b, np.uint8).reshape(h, w, 3)
            for B, s, k in _motor.detectar(im):
                if B[3] - B[1] < 28: continue
                e = _motor.huella(im, k)
                if e is not None: R.append([t0 + i, *B, s]); E.append(e)
            i += 1
        P.wait(); err.seek(0); fallo = err.read()[-300:]; err.close()
        c = [t0 + float(x) for x in re.findall(r'lavfi\.scd\.time=([\d.]+)', cor.read_text())] if cor.exists() else []

    def mini(t):
        b = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', f'{max(0, t):.2f}', '-i', str(p), '-map', f"0:{f['pista']}", '-frames:v', '1', '-vf', 'scale=98:72', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        return cv2.GaussianBlur(np.frombuffer(b, np.uint8).reshape(72, 98).astype(np.float32), (9, 9), 0).ravel() if len(b) == 7056 else None

    def cambia(t):          # un flash o un tirón de cámara no es un cambio de plano
        x, y = mini(t - .5), mini(t + .5)
        return x is None or y is None or x.std() < 1 or y.std() < 1 or np.corrcoef(x, y)[0, 1] < .7
    c = [t for t in c if t > t0 + .2 and cambia(t)]
    if i:
        t = sal.with_name('.' + sal.name); np.savez(t, R=np.array(R, np.float32).reshape(-1, 6), E=np.array(E, np.float32).reshape(-1, 512), C=np.array(c)); os.replace(t, sal)
    return p, i, len(R), fallo


def analizar(fam, cintas, avisos):
    """Analiza lo que falte; lo ya analizado se guarda en .analisis y no se repite."""
    base = fam / '.analisis'; F, faltan, total, hecho = {}, [], 0, 0; caja = {}
    for n, p in enumerate(cintas):
        avance(0, f'Mirando los vídeos ({n + 1} de {len(cintas)})')
        d = base / f'{nombre_cinta(p)}_{p.stat().st_size}'; d.mkdir(parents=True, exist_ok=True); caja[p] = d; f = leer(d / 'ficha.json', None)
        if not f:
            try: f = ficha(p)
            except Exception as e: avisos.append(f'{p.name}: no puedo leerlo ({e})'); continue
            guardar(d / 'ficha.json', f)
        F[p] = f
        for t0 in range(0, max(1, math.ceil(f['dura'] - .5)), TROZO):
            s = min(TROZO, f['dura'] - t0); total += s; sal = d / f'{t0:06d}.npz'
            if sal.exists(): hecho += s
            else: faltan.append(((p, f, t0, sal), s))
    if faltan:
        t, h0, seg = time.time(), hecho, {str(a[3]): s for a, s in faltan}
        avance(hecho / total * .8, 'Buscando caras… (preparando)')
        with mp.get_context('spawn').Pool(min(PROCESOS, len(faltan)), _empieza) as pool:
            for p, i, caras, fallo in pool.imap_unordered(_analiza, [a for a, _ in faltan]):
                hecho += TROZO if i >= TROZO - 1 else i
                if fallo and not i: avisos.append(f'{p.name}: hay un trozo que no se puede leer')
                queda = (time.time() - t) / max(1, hecho - h0) * max(0, total - hecho) / 60
                avance(min(hecho / total, 1) * .8, 'Buscando caras… ' + (f'quedan unos {math.ceil(queda)} min' if queda > 1 else 'queda menos de 1 min'))
    return F, caja


# ---------- creación de los clips ----------

def exportar(p, f, s, e, sal):
    v = [f"bwdif=mode=send_field:parity={f['campos']}:deint=all"] if f['campos'] else []
    minimo = 12 if f['lineas'] <= 576 else 20 if f['lineas'] <= 1080 else 45; m = int(min(60, max(minimo, f['tasa'] / 1e6 * 1.1)))
    if f['hdr']: cod = ['-c:v', 'hevc_videotoolbox', '-profile:v', 'main10', '-tag:v', 'hvc1', '-pix_fmt', 'p010le']      # conserva el color HDR de los móviles
    else: cod = ['-c:v', 'h264_videotoolbox', '-profile:v', 'high', '-pix_fmt', 'yuv420p']
    tmp = sal.with_name('.tmp_' + sal.name)
    r = orden(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-ss', f'{s:.2f}', '-i', p, '-t', f'{e - s:.2f}', '-map', f"0:{f['pista']}", '-map', '0:a:0?', *(['-vf', ','.join(v)] if v else []), *cod,
               '-b:v', f'{m}M', '-maxrate', f'{m * 3 // 2}M', '-bufsize', f'{m * 2}M', '-c:a', 'aac', '-b:a', '256k', '-map_metadata', '-1', '-movflags', '+faststart', tmp])
    if r.returncode or not tmp.exists() or duracion(tmp) < (e - s) * .8:
        tmp.unlink(missing_ok=True); return r.stderr.strip()[-200:] or 'ha salido incompleto'
    os.replace(tmp, sal)


def duracion(p):
    try: return float(orden(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p]).stdout)
    except ValueError: return 0.


def hms(t):
    t = int(t); return f'{t // 3600}h{t // 60 % 60:02d}m{t % 60:02d}s'


def buscar(fam, parecido=None):
    import numpy as np; from caras import referencias; from escenas import elegir, restar
    cintas = videos(fam); clips = fam / 'clips'; base = fam / '.analisis'; avisos = []
    if not cintas: sys.exit(f'No hay vídeos. Mételos en «{fam.name}/videos».')
    rep = {}
    for p in cintas: rep.setdefault(nombre_cinta(p), []).append(p.name)
    if any(len(x) > 1 for x in rep.values()): sys.exit('Hay vídeos con el mismo nombre: ' + '; '.join(' y '.join(x) for x in rep.values() if len(x) > 1) + '. Cambia uno.')
    avance(0, 'Leyendo las caras'); G, a = referencias(fam / 'caras'); avisos += a
    saltar, a = tramos(fam, 'SALTAR.txt', cintas); avisos += a; extra, b = tramos(fam, 'AÑADIR.txt', cintas); avisos += b
    if a: sys.exit('\n'.join(a) + '\nCorrígelo antes de seguir, para no sacar clips de un trozo que querías saltar.')
    if not G and not extra: sys.exit(f'No hay ninguna cara que buscar. Pon fotos recortadas en «{fam.name}/caras» (por ejemplo «Ana 1.png»).\n' + '\n'.join(avisos))
    clips.mkdir(exist_ok=True); base.mkdir(exist_ok=True)
    for t in clips.glob('.tmp_*'): t.unlink()
    F, caja = analizar(fam, cintas if G else [p for p in cintas if p in extra], avisos)
    H = leer(base / 'hechos.json', []); nuevos = []
    for p, f in F.items():
        c = nombre_cinta(p); ya = [(h['s'], h['e']) for h in H if h['cinta'] == c]; x = []
        for s, e, txt in extra.get(p, []):         # lo pedido a mano manda, salvo que ya se hubiera pedido
            e = min(e, f['dura'])
            if e - s > .3 and not any(abs(s - q['s']) < .05 and abs(e - q['e']) < .05 for q in H if q['cinta'] == c): x.append((s, e, [txt or 'Añadido a mano']))
        Z = [np.load(q) for q in sorted(caja[p].glob('[0-9]*.npz'))] if G else []
        R, E, C = (np.concatenate([z[k] for z in Z]) if Z else None for k in 'REC')
        if Z: x += restar(elegir(R, E, G, C, f['dura'], [q[:2] for q in saltar.get(p, [])], parecido), ya + [q[:2] for q in x])
        nuevos += [(p, c, s, e, q) for s, e, q in sorted(x)]
    num = max([0] + [h['n'] for h in H] + [int(m[1]) for q in clips.iterdir() if (m := re.match(r'(\d+) - ', q.name))]) + 1
    total = sum(e - s for _, _, s, e, _ in nuevos); peso = sum((e - s) * max(20, F[p]['tasa'] / 1e6 * 1.2) / 8 for p, _, s, e, _ in nuevos) / 1000
    if peso + 3 > (libre := shutil.disk_usage(fam).free / 1e9): sys.exit(f'No cabe: harían falta unos {peso:.0f} GB y quedan {libre:.0f} GB libres.')
    hecho = bien = 0

    def uno(a):
        i, (p, c, s, e, q) = a; n = f"{num + i:03d} - {c} - {hms(s)} - {', '.join(q)}"
        while len((n + '.mp4').encode()) > 240: n = n[:-1]
        return a, n + '.mp4', exportar(p, F[p], s, e, clips / (n + '.mp4'))
    with ThreadPoolExecutor(PROCESOS) as ex:
        for (i, (p, c, s, e, q)), n, mal in ex.map(uno, enumerate(nuevos)):
            hecho += e - s
            if mal: avisos.append(f'{n}: no se ha podido crear ({mal})')
            else: bien += 1; H.append(dict(n=num + i, cinta=c, s=s, e=e, nombre=n)); guardar(base / 'hechos.json', H)
            avance(.8 + .2 * hecho / total, f'Creando los clips ({i + 1} de {len(nuevos)})')
    for a in avisos: print('! ' + a)
    print(f'= {plural(bien, "clip nuevo")} ({int(total // 60)} min {int(total % 60)} s).' if bien else '= No hay clips nuevos: todo lo encontrado ya se había sacado antes.' if not nuevos else '= No se ha podido crear ningún clip.', flush=True)


# ---------- aplicar lo marcado en el visor ----------

def aplicar(fam):
    clips = {nfc(p.name): p for p in (fam / 'clips').iterdir() if p.suffix.lower() == '.mp4' and p.name[0] != '.'}
    L = lambda n: [l for l in (fam / n).read_text(encoding='utf-8-sig').splitlines() if l.strip()] if (fam / n).exists() else []
    quita = {nfc(l.split('|')[0].strip()) for l in L('QUITAR.txt')} & set(clips); corta, avisos = {}, []
    for l in L('RECORTAR.txt'):
        a, _, b = l.rpartition('|'); a = nfc(a.strip())
        try:
            if a in clips and a not in quita: corta[a] = float(b.replace(',', '.'))
        except ValueError: avisos.append(f'RECORTAR.txt: no entiendo «{l.strip()}»')
    if not quita and not corta: print('= No hay nada marcado.'); return
    papelera = lambda ps: not orden(['/usr/bin/trash', *ps]).returncode
    hechos, n = set(), 0

    def recorta(k):
        p, t = clips[k], corta[k]; tmp = p.with_name('.tmp_' + p.name); d = duracion(p)
        if t >= d - .05: return k, None, None
        r = orden(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', p, '-t', t, '-map', '0', '-c', 'copy', '-movflags', '+faststart', tmp])
        if r.returncode or abs(duracion(tmp) - t) > .15 or orden(['ffmpeg', '-nostdin', '-v', 'error', '-i', tmp, '-f', 'null', '-']).stderr.strip():
            tmp.unlink(missing_ok=True); return k, None, 'no se ha podido recortar; se queda como estaba'
        return k, tmp, None
    with ThreadPoolExecutor(PROCESOS) as ex:
        for k, tmp, mal in ex.map(recorta, corta):
            n += 1; avance(n / (len(corta) + 1), f'Recortando ({n} de {len(corta)})')
            if tmp:
                if papelera([clips[k]]): os.replace(tmp, clips[k])
                else: tmp.unlink(); mal = 'no he podido mandar el original a la Papelera; se queda como estaba'
            if mal: avisos.append(f'{k}: {mal}')
            else: hechos.add(k)
    r = len(hechos)
    if quita:
        if papelera([clips[k] for k in sorted(quita)]): hechos |= quita
        else: avisos.append('No he podido mandar los clips quitados a la Papelera')
    # lo aplicado sale de las listas y queda apuntado en el historial
    for a in ('QUITAR.txt', 'RECORTAR.txt'):
        l = L(a); va = [x for x in l if nfc(x.split('|')[0].strip()) in hechos]
        if va:
            (fam / '.analisis').mkdir(exist_ok=True)
            with open(fam / '.analisis' / 'historial.txt', 'a', encoding='utf-8') as h: h.writelines(f"{time.strftime('%Y-%m-%d %H:%M')} {a[:-4]} {x}\n" for x in va)
            (fam / a).write_text(''.join(x + '\n' for x in l if x not in va), encoding='utf-8')
    for a in avisos: print('! ' + a)
    print(f'= {plural(len(quita & hechos), "clip")} a la Papelera y {plural(r, "recortado")}.', flush=True)


if __name__ == '__main__':
    z = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    z.add_argument('orden', choices=['caras', 'buscar', 'aplicar']); z.add_argument('familia', type=Path); z.add_argument('--parecido', type=float, help='de .30 (más clips, más errores) a .50 (menos y más seguros)')
    o = z.parse_args(); fam = o.familia.resolve()
    if not fam.is_dir(): sys.exit(f'No existe la carpeta {fam}')
    if o.orden == 'buscar': buscar(fam, o.parecido)
    elif o.orden == 'aplicar': aplicar(fam)
    else:
        from caras import referencias
        G, avisos = referencias(fam / 'caras')
        for a in avisos: print('! ' + a)
        print('= ' + (', '.join(f'{k} ({len(v)} foto{"s" * (len(v) > 1)})' for k, v in sorted(G.items())) or 'No hay ninguna cara que buscar.'))
