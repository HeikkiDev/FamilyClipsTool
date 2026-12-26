"""Decidir, con las caras encontradas en cada cinta, qué trozos merecen ser un clip."""
import numpy as np

# Ajustes. Más PARECIDO = menos clips y más seguros; menos = más clips y más errores.
PARECIDO = .38      # mínimo parecido con las fotos para dar por reconocida una cara
VENTAJA = .05       # cuánto debe ganar a la segunda persona más parecida
CARA_MIN = 42       # altura mínima de la cara, con el fotograma reducido a 576 líneas
HUECO = 15          # segundos sin ver a nadie conocido antes de cortar el clip
MARGEN = 2.5        # segundos que se añaden antes y después
MINIMO = 4          # duración mínima de un clip


def parecidos(E, G, P):
    """Parecido de cada cara con cada persona. Aprende de las caras muy seguras de la propia cinta."""
    S = np.stack([(E @ G[p].T).max(1) for p in P], 1); base = S.copy()
    if len(P) == 1: T2 = lambda s: np.hstack([np.full((len(s), 1), -1.), s])
    else: T2 = lambda s: np.sort(s, 1)
    for _ in range(2):
        T = T2(S); gana = S.argmax(1)
        for j in range(len(P)):
            k = np.where((gana == j) & (S[:, j] > .52) & (T[:, -1] - T[:, -2] > .12) & (base[:, j] > .38))[0]
            if len(k) > 150: k = k[np.linspace(0, len(k) - 1, 150).astype(int)]
            if len(k) > 2: S[:, j] = np.maximum(S[:, j], np.sort(E @ E[k].T, 1)[:, -3:].mean(1) - .10)
    return S, T2(S)


def elegir(R, E, G, cortes, dura, saltar=(), parecido=None, hueco=None, margen=None):
    """R: filas (segundo, x1, y1, x2, y2, …); E: huellas; cortes: cambios de plano. -> [(inicio, fin, [personas])]"""
    parecido, hueco, margen = parecido or PARECIDO, hueco or HUECO, MARGEN if margen is None else margen
    P = sorted(G); fuera = np.zeros(len(R), bool)
    for a, b in saltar: fuera |= (R[:, 0] >= a - .5) & (R[:, 0] < b + .5)
    R, E = R[~fuera], E[~fuera]
    if not len(R) or not P: return []
    S, T = parecidos(E, G, P); j = S.argmax(1)
    ok = (S.max(1) > parecido) & (T[:, -1] - T[:, -2] > VENTAJA) & (R[:, 4] - R[:, 2] >= CARA_MIN)
    lim = sorted({0., float(dura), *map(float, cortes), *[float(x) for s in saltar for x in s if 0 < x < dura]}); out = []
    for a, b in zip(lim, lim[1:]):
        if any(a >= x - .01 and b <= y + .01 for x, y in saltar): continue
        q = np.where(ok & (R[:, 0] >= a - .3) & (R[:, 0] < b - .3))[0]
        if not len(q): continue
        ts = np.unique(R[q, 0])
        for h in np.split(ts, np.where(np.diff(ts) > hueco)[0] + 1):
            s, e = max(a + .12 * (a > 0), h[0] - margen), min(b - .12, h[-1] + margen)
            # si el plano empieza o acaba muy cerca, se aprovecha entero
            if s - a < 1.6: s = a + .12 * (a > 0)
            if b - e < 1.6: e = b - .12
            if e - s < MINIMO or len(h) < 2: continue
            w = q[(R[q, 0] >= h[0]) & (R[q, 0] <= h[-1])]; n = np.bincount(j[w], minlength=len(P))
            out.append((round(float(s), 2), round(float(e), 2), [P[x] for x in np.argsort(-n) if n[x] >= max(2, .12 * n.sum())] or [P[int(n.argmax())]]))
    return out


def restar(tramos, hechos):
    """Quita de los tramos nuevos lo que ya se sacó otra vez (aunque luego se quitara)."""
    out = []
    for s, e, quien in tramos:
        piezas = [(s, e)]
        for a, b in hechos: piezas = [q for x, y in piezas for q in ((x, min(y, a)), (max(x, b), y)) if q[1] - q[0] > .01]
        out += [(round(x, 2), round(y, 2), quien) for x, y in piezas if y - x >= MINIMO]
    return out
