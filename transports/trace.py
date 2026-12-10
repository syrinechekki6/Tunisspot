"""Calculs sur le tracé d'une ligne (polyligne de points [latitude, longitude]).

Les distances sont calculées dans une projection locale équirectangulaire,
largement suffisante à l'échelle d'une agglomération.
"""
import math

M_PAR_DEGRE = 111_320


def _xy(point, lat0):
    return point[1] * M_PAR_DEGRE * math.cos(math.radians(lat0)), point[0] * M_PAR_DEGRE


def longueur(points):
    if len(points) < 2:
        return 0.0
    lat0 = points[0][0]
    total = 0.0
    for a, b in zip(points, points[1:]):
        (xa, ya), (xb, yb) = _xy(a, lat0), _xy(b, lat0)
        total += math.hypot(xb - xa, yb - ya)
    return total


def projeter(points, lat, lng):
    """Abscisse (m depuis le premier point) du point du tracé le plus proche, et distance à ce point."""
    lat0 = points[0][0]
    px, py = _xy((lat, lng), lat0)
    meilleur = (float('inf'), 0.0)
    cumul = 0.0
    for a, b in zip(points, points[1:]):
        (xa, ya), (xb, yb) = _xy(a, lat0), _xy(b, lat0)
        dx, dy = xb - xa, yb - ya
        segment = math.hypot(dx, dy)
        t = 0.0 if segment == 0 else max(0.0, min(1.0, ((px - xa) * dx + (py - ya) * dy) / segment ** 2))
        ecart = math.hypot(px - (xa + t * dx), py - (ya + t * dy))
        if ecart < meilleur[0]:
            meilleur = (ecart, cumul + t * segment)
        cumul += segment
    return meilleur[1], meilleur[0]


def extraire(points, debut, fin):
    """Portion du tracé entre deux abscisses, dans le sens de parcours (inversée si debut > fin)."""
    inverse = debut > fin
    if inverse:
        debut, fin = fin, debut
    lat0 = points[0][0]
    portion = []
    cumul = 0.0
    for a, b in zip(points, points[1:]):
        (xa, ya), (xb, yb) = _xy(a, lat0), _xy(b, lat0)
        segment = math.hypot(xb - xa, yb - ya)
        if cumul + segment >= debut and cumul <= fin and segment > 0:
            for abscisse in (max(debut, cumul), min(fin, cumul + segment)):
                t = (abscisse - cumul) / segment
                point = [round(a[0] + t * (b[0] - a[0]), 6), round(a[1] + t * (b[1] - a[1]), 6)]
                if not portion or portion[-1] != point:
                    portion.append(point)
        cumul += segment
    return portion[::-1] if inverse else portion
