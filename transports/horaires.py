"""Horaires théoriques des lignes : départs aux terminus et passages en station.

Une ligne part de chaque terminus entre `premier_depart` et `dernier_depart`,
avec la fréquence de pointe en semaine (7 h - 9 h et 16 h 30 - 19 h) et la
fréquence creuse le reste du temps. Un dernier départ antérieur au premier
signifie que le service se termine après minuit.
"""
from datetime import datetime, time, timedelta
from functools import lru_cache

from django.utils import timezone

POINTES = ((time(7, 0), time(9, 0)), (time(16, 30), time(19, 0)))


def est_pointe(instant):
    instant = timezone.localtime(instant)
    return instant.weekday() < 5 and any(debut <= instant.time() < fin for debut, fin in POINTES)


@lru_cache(maxsize=256)
def _departs(jour, premier, dernier, pointe, creuse):
    debut = timezone.make_aware(datetime.combine(jour, premier))
    fin = timezone.make_aware(datetime.combine(jour, dernier))
    if fin <= debut:
        fin += timedelta(days=1)
    departs, instant = [], debut
    while instant <= fin:
        departs.append(instant)
        instant += timedelta(minutes=pointe if est_pointe(instant) else creuse)
    return tuple(departs)


def departs_terminus(ligne, jour):
    return _departs(jour, ligne.premier_depart, ligne.dernier_depart,
                    max(1, ligne.frequence_pointe_min), max(1, ligne.frequence_creuse_min))


def passages(ligne, decalage_min, instant, nombre=1):
    """Prochains passages, à partir de `instant`, à une station située à `decalage_min` du terminus de départ."""
    jour = timezone.localtime(instant).date()
    decalage = timedelta(minutes=decalage_min)
    resultat = []
    # Le service de la veille peut se prolonger après minuit
    for j in (jour - timedelta(days=1), jour, jour + timedelta(days=1)):
        for depart in departs_terminus(ligne, j):
            passage = depart + decalage
            if passage >= instant:
                resultat.append(passage)
                if len(resultat) == nombre:
                    return resultat
    return resultat


def prochain_passage(ligne, decalage_min, instant, horizon_h=3):
    """Prochain passage dans les `horizon_h` heures, sinon None (service terminé)."""
    suivants = passages(ligne, decalage_min, instant)
    if suivants and suivants[0] - instant <= timedelta(hours=horizon_h):
        return suivants[0]
    return None
