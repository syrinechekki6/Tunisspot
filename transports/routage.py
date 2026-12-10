"""Tracé des trajets à pied par les rues (service OSRM, profil piéton).

En cas d'indisponibilité du service, l'appelant garde l'estimation à vol d'oiseau.
"""
import json
import logging
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

URL_DEFAUT = 'https://routing.openstreetmap.de/routed-foot/route/v1/foot'
DELAI_S = 4


def trajet_pieton(a, b):
    """Retourne {'points', 'metres'} pour aller de a à b par les rues, ou None."""
    url_base = getattr(settings, 'TRANSPORT_ROUTAGE_PIETON_URL', URL_DEFAUT)
    if not url_base:
        return None
    coordonnees = f'{a.longitude:.5f},{a.latitude:.5f};{b.longitude:.5f},{b.latitude:.5f}'
    cle = f'routage-pieton:{coordonnees}'
    resultat = cache.get(cle)
    if resultat is not None:
        return resultat or None

    try:
        requete = Request(f'{url_base}/{coordonnees}?overview=full&geometries=geojson',
                          headers={'User-Agent': 'TunisSpot-transport'})
        with urlopen(requete, timeout=DELAI_S) as reponse:
            donnees = json.load(reponse)
        route = donnees['routes'][0]
        resultat = {
            'points': [[lat, lng] for lng, lat in route['geometry']['coordinates']],
            'metres': int(round(route['distance'])),
        }
    except (URLError, OSError, ValueError, KeyError, IndexError) as erreur:
        logger.warning("Routage piéton indisponible : %s", erreur)
        cache.set(cle, {}, 300)
        return None
    cache.set(cle, resultat, 24 * 3600)
    return resultat
