"""Complète les lignes TGM et M1 avec leur tracé réel et leurs stations (données OpenStreetMap).

Les stations déjà saisies sont conservées : une station du fichier est rapprochée d'une
station existante de la même ligne par son nom ou par sa position (moins de 300 m).
Une station reconnue par son nom reçoit la position relevée dans OpenStreetMap.
Les horaires ne sont renseignés que s'ils ont gardé leurs valeurs par défaut.
"""
import json
import re
import unicodedata
from datetime import time
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from transports import reseau
from transports.models import Ligne, MoyenTransport, Station

FICHIER = Path(__file__).resolve().parents[2] / 'donnees' / 'reseau_tunis.json'
RAPPROCHEMENT_M = 300
CORRECTION_M = 50

# (premier départ, dernier départ, fréquence en pointe, fréquence en creux)
HORAIRES = {
    'TGM': (time(4, 0), time(0, 30), 12, 20),
    'M1': (time(5, 0), time(0, 0), 6, 12),
}
HORAIRES_DEFAUT = (time(5, 0), time(23, 0), 10, 20)

# g CO2 par voyageur et par km, ordres de grandeur usuels
EMISSIONS = (('pied', 0), ('vélo', 0), ('tgm', 25), ('métro', 20), ('metro', 20), ('train', 25),
             ('bus', 70), ('taxi', 200), ('vtc', 200), ('voiture', 193))


def _normaliser(nom):
    nom = unicodedata.normalize('NFKD', nom).encode('ascii', 'ignore').decode().lower()
    nom = re.sub(r'\(.*?\)|\bstation\b|\bterminus\b', ' ', nom)
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', nom).split())


class _Point:
    def __init__(self, latitude, longitude):
        self.latitude, self.longitude = latitude, longitude


class Command(BaseCommand):
    help = "Importe le tracé réel et les stations des lignes TGM et M1."

    @transaction.atomic
    def handle(self, *args, **options):
        donnees = json.loads(FICHIER.read_text(encoding='utf-8'))
        for bloc in donnees['lignes']:
            ligne = Ligne.objects.filter(code__iexact=bloc['code']).first()
            if not ligne:
                self.stdout.write(f"Ligne {bloc['code']} absente de la base : ignorée.")
                continue
            ligne.trace = json.dumps(bloc['trace'], separators=(',', ':'))
            horaires = (ligne.premier_depart, ligne.dernier_depart, ligne.frequence_pointe_min,
                        ligne.frequence_creuse_min)
            if horaires == HORAIRES_DEFAUT and ligne.code.upper() in HORAIRES:
                (ligne.premier_depart, ligne.dernier_depart, ligne.frequence_pointe_min,
                 ligne.frequence_creuse_min) = HORAIRES[ligne.code.upper()]
            ligne.save()

            existantes = list(ligne.stations.all())
            type_station = existantes[0].type if existantes else ('TGM' if ligne.code.upper() == 'TGM' else 'METRO')
            a_creer, par_nom = self._rapprocher(bloc['stations'], existantes)
            for s in a_creer:
                Station.objects.create(nom=s['nom'], type=type_station, ligne=ligne,
                                       latitude=s['latitude'], longitude=s['longitude'])
            corrigees = 0
            for s, station in par_nom:
                if reseau.distance_m(station, _Point(s['latitude'], s['longitude'])) > CORRECTION_M:
                    Station.objects.filter(pk=station.pk).update(latitude=s['latitude'], longitude=s['longitude'])
                    corrigees += 1
            renumerotees = reseau.reordonner_stations(ligne)
            self.stdout.write(f"Ligne {ligne.code} : tracé de {len(bloc['trace'])} points, {len(a_creer)} station(s) "
                              f"ajoutée(s), {corrigees} repositionnée(s), {renumerotees} renumérotée(s).")

        for moyen in MoyenTransport.objects.filter(co2_g_km=0):
            nom = moyen.nom.lower()
            valeur = next((v for cle, v in EMISSIONS if cle in nom), None)
            if valeur:
                moyen.co2_g_km = valeur
                moyen.save(update_fields=['co2_g_km'])
                self.stdout.write(f"{moyen.nom} : {valeur} g CO2/km.")
        self.stdout.write(self.style.SUCCESS(f"Import terminé ({donnees['source']})."))

    @staticmethod
    def _rapprocher(stations, existantes):
        """Rapproche par nom identique, puis nom inclus, puis proximité.

        Retourne les stations du fichier sans équivalent et les couples rapprochés par le nom.
        """
        restantes = list(stations)
        libres = list(existantes)
        par_nom = []
        criteres = (
            lambda s, e: _normaliser(s['nom']) == _normaliser(e.nom),
            lambda s, e: _normaliser(s['nom']) in _normaliser(e.nom) or _normaliser(e.nom) in _normaliser(s['nom']),
            lambda s, e: reseau.distance_m(e, _Point(s['latitude'], s['longitude'])) <= RAPPROCHEMENT_M,
        )
        for rang, correspond in enumerate(criteres):
            for s in list(restantes):
                trouvee = next((e for e in libres if correspond(s, e)), None)
                if trouvee:
                    libres.remove(trouvee)
                    restantes.remove(s)
                    if rang < 2:
                        par_nom.append((s, trouvee))
        return restantes, par_nom
