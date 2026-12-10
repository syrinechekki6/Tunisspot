import json
from datetime import datetime, time, timedelta

from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from spots.models import Categorie, Lieu, Quartier
from users.models import Notification, Utilisateur
from . import horaires, reseau, simulation, trace
from .models import Abonnement, LieuStation, Ligne, MoyenTransport, Perturbation, Station, TrajetHistorique


def heure(h, m=0, jour=14):
    # Le 14/12/2026 est un lundi
    return timezone.make_aware(datetime(2026, 12, jour, h, m))


@override_settings(TRANSPORT_ROUTAGE_PIETON_URL='')
class BaseTransport(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Utilisateur.objects.create_user('chef', 'chef@test.tn', 'MotDePasse!2026', role='ADMIN')
        cls.usager = Utilisateur.objects.create_user('usager', 'usager@test.tn', 'MotDePasse!2026')
        moyen = MoyenTransport.objects.create(nom='TGM', vitesse_moyenne_kmh=40, tarif_base_tnd=0.5, tarif_km_tnd=0.1)
        cls.l1 = Ligne.objects.create(code='A', nom='Ligne A', moyen_transport=moyen)
        cls.l2 = Ligne.objects.create(code='B', nom='Ligne B', moyen_transport=moyen)

        def station(nom, ligne, lat, lng, ordre):
            return Station.objects.create(nom=nom, ligne=ligne, latitude=lat, longitude=lng, ordre=ordre)

        cls.ouest = station('Ouest', cls.l1, 36.80, 10.10, 1)
        cls.centre = station('Centre', cls.l1, 36.80, 10.15, 2)
        cls.centre_b = station('Centre B', cls.l2, 36.801, 10.15, 1)
        cls.nord = station('Nord', cls.l2, 36.85, 10.15, 2)
        quartier = Quartier.objects.create(nom='Test')
        categorie = Categorie.objects.create(libelle='Café')

        def lieu(nom, lat, lng):
            return Lieu.objects.create(nom=nom, latitude=lat, longitude=lng, quartier=quartier,
                                       categorie=categorie, statut='ACTIF')

        cls.proche = lieu('Café proche', 36.851, 10.15)
        cls.isole = lieu('Café isolé', 36.95, 10.30)


class MetierTests(BaseTransport):
    def test_itineraire_avec_correspondance(self):
        resultat = reseau.itineraire(self.ouest, self.proche)
        self.assertEqual(resultat['correspondances'], 1)
        self.assertEqual([e['ligne'].code for e in resultat['etapes'] if e['ligne']], ['A', 'B'])

    def test_itineraire_entre_stations_sans_marche_inutile(self):
        resultat = reseau.itineraire(self.ouest, self.centre)
        self.assertEqual([e['ligne'] for e in resultat['etapes']], [self.l1])
        self.assertEqual(resultat['marche_metres'], 0)

    def test_itineraire_impossible(self):
        self.assertIsNone(reseau.itineraire(self.ouest, self.isole))

    def test_dessertes_sans_doublon(self):
        self.assertEqual(reseau.generer_dessertes(500), 1)
        self.assertEqual(reseau.generer_dessertes(500), 0)
        self.assertEqual(LieuStation.objects.get().station, self.nord)

    def test_couverture_et_proposition(self):
        bilan = reseau.couverture(500)
        self.assertEqual((bilan['desservis'], bilan['total']), (1, 2))
        propositions = reseau.propositions_stations(bilan['non_desservis'], 500)
        self.assertEqual(propositions[0]['lieu'], self.isole)

    def test_anomalie_positions_en_double(self):
        Station.objects.filter(pk=self.centre.pk).update(ordre=1)
        self.assertTrue(any('position 1' in a for a in reseau.anomalies()))


class VuesTests(BaseTransport):
    def noms(self, reponse):
        return [ligne['valeurs'][0] for ligne in reponse.context['lignes']]

    def test_recherche_filtre_et_tri(self):
        url = reverse('transports:stations')
        self.assertEqual(self.noms(self.client.get(url, {'q': 'centre', 'tri': '-nom'})), ['Centre B', 'Centre'])
        self.assertEqual(self.noms(self.client.get(url, {'ligne': self.l1.pk, 'tri': 'nom'})), ['Centre', 'Ouest'])
        self.assertEqual(self.client.get(url, {'tri': 'inconnu', 'ligne': 'abc'}).status_code, 200)

    def test_exports(self):
        self.client.force_login(self.usager)
        url = reverse('transports:stations')
        contenu = self.client.get(url, {'export': 'csv', 'q': 'nord'}).content.decode('utf-8-sig')
        self.assertIn('Nord', contenu)
        self.assertNotIn('Ouest', contenu)
        self.assertTrue(self.client.get(url, {'export': 'pdf'}).content.startswith(b'%PDF'))

    def test_toutes_les_pages_admin(self):
        self.client.force_login(self.admin)
        for nom in ['stations', 'lignes', 'moyens', 'dessertes', 'historique', 'itineraire', 'couverture',
                    'statistiques', 'ligne_create', 'moyen_create', 'desserte_create']:
            self.assertEqual(self.client.get(reverse(f'transports:{nom}')).status_code, 200, nom)

    def test_pages_admin_protegees(self):
        self.client.force_login(self.usager)
        for nom in ['couverture', 'statistiques', 'ligne_create']:
            self.assertRedirects(self.client.get(reverse(f'transports:{nom}')), reverse('transports:comparator'),
                                 fetch_redirect_response=False)

    def test_code_de_ligne_unique(self):
        self.client.force_login(self.admin)
        reponse = self.client.post(reverse('transports:ligne_create'), {
            'code': 'a', 'nom': 'Copie', 'moyen_transport': self.l1.moyen_transport_id, 'couleur': '#000000'})
        self.assertIn('code', reponse.context['form'].errors)

    def test_modification_station(self):
        self.client.force_login(self.admin)
        url = reverse('transports:station_edit', args=[self.nord.pk])
        self.assertContains(self.client.get(url), 'value="Nord"')
        self.client.post(url, {'nom': 'Nord 2', 'type': 'TGM', 'ligne': self.l2.pk,
                               'latitude': '36.85', 'longitude': '10.15', 'ordre': '7'})
        self.nord.refresh_from_db()
        self.assertEqual((self.nord.nom, self.nord.ordre), ('Nord 2', 7))

    def test_historique_limite_a_son_proprietaire(self):
        trajet = TrajetHistorique.objects.create(
            user=self.admin, depart_nom='Secret', distance_km=1, duree_minutes=2,
            mode_choisi='Test', cout_estime_tnd=1)
        self.client.force_login(self.usager)
        self.assertNotContains(self.client.get(reverse('transports:historique')), 'Secret')
        url = reverse('transports:trajet_delete', args=[trajet.pk])
        self.assertEqual(self.client.post(url).status_code, 404)


class HorairesEtPerturbationsTests(BaseTransport):
    def test_frequence_de_pointe_puis_creuse(self):
        self.assertEqual(horaires.prochain_passage(self.l1, 0, heure(8, 1)), heure(8, 10))
        self.assertEqual(horaires.prochain_passage(self.l1, 0, heure(10, 5)), heure(10, 20))
        # Le week-end, pas de pointe
        self.assertEqual(horaires.prochain_passage(self.l1, 0, heure(8, 1, jour=19)), heure(8, 20, jour=19))

    def test_service_apres_minuit(self):
        Ligne.objects.filter(pk=self.l1.pk).update(dernier_depart=time(0, 30))
        self.l1.refresh_from_db()
        self.assertEqual(horaires.prochain_passage(self.l1, 0, heure(0, 15, jour=15)), heure(0, 20, jour=15))

    def test_itineraire_horaire(self):
        resultat = reseau.itineraire(self.ouest, self.proche, heure(10, 5))
        premiere = next(e for e in resultat['etapes'] if e['ligne'])
        self.assertEqual(premiere['heure_depart'], heure(10, 20))
        self.assertEqual(resultat['arrivee'], heure(10, 5) + timedelta(minutes=sum(
            e['minutes_trajet'] + e.get('attente', 0) for e in resultat['etapes'])))

    def test_aucun_trajet_la_nuit(self):
        self.assertIsNone(reseau.itineraire(self.ouest, self.proche, heure(2, 0)))

    def test_interruption_et_retard(self):
        Perturbation.objects.create(type='RETARD', ligne=self.l1, retard_minutes=7, debut=heure(6), motif='Panne')
        avec = reseau.itineraire(self.ouest, self.proche, heure(10, 5))
        self.assertEqual(avec['etapes'][0]['heure_depart'], heure(10, 27))
        self.assertEqual(len(avec['alertes']), 1)
        Perturbation.objects.create(type='INTERRUPTION', ligne=self.l2, debut=heure(6), fin=heure(12), motif='Travaux')
        self.assertIsNone(reseau.itineraire(self.ouest, self.proche, heure(10, 5)))
        self.assertIsNotNone(reseau.itineraire(self.ouest, self.proche, heure(13, 0)))

    def test_station_fermee(self):
        Perturbation.objects.create(type='FERMETURE', station=self.centre_b, debut=heure(6), motif='Travaux')
        self.assertIsNone(reseau.itineraire(self.ouest, self.proche, heure(10, 5)))


class TraceTests(BaseTransport):
    def test_projection_et_extraction(self):
        points = [[36.80, 10.10], [36.80, 10.12], [36.82, 10.12]]
        abscisse, ecart = trace.projeter(points, 36.801, 10.11)
        self.assertAlmostEqual(abscisse, trace.longueur(points[:2]) / 2, delta=5)
        self.assertLess(ecart, 120)
        portion = trace.extraire(points, trace.longueur(points), 0)
        self.assertEqual(portion[0], [36.82, 10.12])
        self.assertEqual(portion[-1], [36.80, 10.10])

    def test_distance_le_long_du_trace(self):
        # Le tracé fait un crochet vers le nord entre Ouest et Centre
        self.l1.trace = json.dumps([[36.80, 10.10], [36.83, 10.10], [36.83, 10.15], [36.80, 10.15]])
        self.l1.save()
        etape = reseau.itineraire(self.ouest, self.centre)['etapes'][0]
        self.assertGreater(etape['metres'], reseau.distance_m(self.ouest, self.centre) + 6000)
        self.assertEqual(etape['points'][1], [36.83, 10.10])

    def test_reordonner_selon_le_trace(self):
        Station.objects.create(nom='Milieu', ligne=self.l1, latitude=36.80, longitude=10.12, ordre=3)
        self.l1.trace = json.dumps([[36.80, 10.09], [36.80, 10.16]])
        self.l1.save()
        self.assertTrue(any("ne suit pas le tracé" in a for a in reseau.anomalies()))
        self.assertEqual(reseau.reordonner_stations(self.l1), 2)
        self.assertEqual(list(self.l1.stations.order_by('ordre').values_list('nom', flat=True)),
                         ['Ouest', 'Milieu', 'Centre'])
        self.assertEqual(reseau.anomalies(), [])

    def test_analyse_ligne(self):
        analyse = reseau.analyse_ligne(self.l1)
        self.assertAlmostEqual(analyse['longueur_km'], 4.46, delta=0.05)
        # 4,46 km à 40 km/h + 1 min d'arrêt = 7,7 min ; aller-retour avec battements : 25,4 min
        self.assertEqual(analyse['parcours_min'], 8)
        self.assertEqual((analyse['rames_pointe'], analyse['rames_creuse']), (3, 2))
        self.assertTrue(any('Éloignée' in a for a in analyse['lignes'][1]['alertes']))


class GestionAvanceeTests(BaseTransport):
    def test_perturbation_validation_et_cycle(self):
        self.client.force_login(self.admin)
        url = reverse('transports:perturbation_create')
        reponse = self.client.post(url, {'type': 'FERMETURE', 'debut': '2026-12-14T08:00', 'motif': 'Travaux'})
        self.assertIn('station', reponse.context['form'].errors)
        reponse = self.client.post(url, {'type': 'RETARD', 'ligne': self.l1.pk, 'retard_minutes': '0',
                                         'debut': '2026-12-14T08:00', 'fin': '2026-12-14T07:00', 'motif': 'x'})
        self.assertEqual(set(reponse.context['form'].errors), {'retard_minutes', 'fin'})
        self.client.post(url, {'type': 'FERMETURE', 'station': self.nord.pk, 'ligne': self.l1.pk,
                               'debut': '2020-01-01T08:00', 'motif': 'Travaux'})
        perturbation = Perturbation.objects.get()
        self.assertEqual((perturbation.auteur, perturbation.ligne, perturbation.etat()), (self.admin, None, 'En cours'))

        liste = reverse('transports:perturbations')
        self.assertEqual(len(self.client.get(liste, {'etat': 'en_cours'}).context['lignes']), 1)
        self.client.post(reverse('transports:perturbation_cloturer', args=[perturbation.pk]))
        perturbation.refresh_from_db()
        self.assertEqual(perturbation.etat(), 'Terminée')
        self.assertEqual(len(self.client.get(liste, {'etat': 'en_cours'}).context['lignes']), 0)
        self.assertEqual(len(self.client.get(liste, {'etat': 'terminee', 'q': 'nord'}).context['lignes']), 1)

    def test_perturbations_reservees_aux_administrateurs(self):
        self.client.force_login(self.usager)
        self.assertRedirects(self.client.get(reverse('transports:perturbation_create')),
                             reverse('transports:comparator'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('transports:perturbations')).status_code, 200)

    def test_trace_de_ligne_valide(self):
        self.client.force_login(self.admin)
        url = reverse('transports:ligne_edit', args=[self.l1.pk])
        donnees = {'code': 'A', 'nom': 'Ligne A', 'moyen_transport': self.l1.moyen_transport_id, 'couleur': '#000000',
                   'premier_depart': '05:00', 'dernier_depart': '23:00', 'frequence_pointe_min': 10,
                   'frequence_creuse_min': 20, 'trace': '[[36.8, 10.1]]'}
        self.assertIn('trace', self.client.post(url, donnees).context['form'].errors)
        donnees['trace'] = '[[36.8, 10.1], [36.8, "10.15"]]'
        self.client.post(url, donnees)
        self.l1.refresh_from_db()
        self.assertEqual(self.l1.points_trace(), [[36.8, 10.1], [36.8, 10.15]])

    def test_pages_metier(self):
        self.client.force_login(self.usager)
        reponse = self.client.get(reverse('transports:departs'),
                                  {'station': self.centre.pk, 'quand': '2026-12-14T10:05'})
        tableaux = reponse.context['tableaux']
        self.assertEqual([t['station'] for t in tableaux], [self.centre, self.centre_b])
        self.assertEqual(tableaux[0]['sens'][0]['direction'], self.ouest)
        self.assertEqual(self.client.get(reverse('transports:ligne_analyse', args=[self.l1.pk])).status_code, 200)

        reponse = self.client.get(reverse('transports:itineraire'), {
            'depart': f's{self.ouest.pk}', 'arrivee': f'l{self.proche.pk}', 'quand': '2026-12-14T10:05',
            'preference': 'correspondances'})
        self.assertEqual(reponse.context['resultat']['correspondances'], 1)
        self.assertEqual(TrajetHistorique.objects.get(user=self.usager).mode_choisi, 'Itinéraire réseau')


class ArriveeEtAccessibiliteTests(BaseTransport):
    def test_depart_le_plus_tardif(self):
        objectif = heure(11, 0)
        resultat = reseau.itineraire_arrivee(self.ouest, self.proche, objectif, marge=5)
        self.assertLessEqual(resultat['arrivee'], heure(10, 55))
        # Partir une minute plus tard ne permet plus d'arriver à temps
        plus_tard = reseau.itineraire(self.ouest, self.proche, resultat['depart'] + timedelta(minutes=1))
        self.assertGreater(plus_tard['arrivee'], heure(10, 55))

    def test_arrivee_impossible_la_nuit(self):
        self.assertIsNone(reseau.itineraire_arrivee(self.ouest, self.proche, heure(3, 0)))

    def test_lieux_atteignables(self):
        resultat = reseau.accessibilite(self.ouest, heure(10, 5), 60)
        atteints = {l['lieu']: l for l in resultat['lieux']}
        self.assertIn(self.proche, atteints)
        self.assertEqual(atteints[self.proche]['via'], self.nord)
        self.assertNotIn(self.isole, atteints)
        self.assertNotIn(self.proche, {l['lieu'] for l in reseau.accessibilite(self.ouest, heure(10, 5), 15)['lieux']})

    def test_formulaire_arrivee_exige_une_heure(self):
        reponse = self.client.get(reverse('transports:itineraire'), {
            'depart': f's{self.ouest.pk}', 'arrivee': f'l{self.proche.pk}', 'mode': 'arrivee'})
        self.assertIn('quand', reponse.context['form'].errors)

    def test_page_accessibilite(self):
        reponse = self.client.get(reverse('transports:accessibilite'), {
            'depart': f's{self.ouest.pk}', 'quand': '2026-12-14T10:05', 'budget': 60})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.context['resultat']['lieux'][0]['bande'], 60)


class AlertesTests(BaseTransport):
    def test_abonnes_prevenus_a_la_declaration_et_a_la_levee(self):
        autre = Utilisateur.objects.create_user('autre', 'autre@test.tn', 'MotDePasse!2026')
        self.client.force_login(self.usager)
        self.client.post(reverse('transports:suivre'), {'ligne': self.l2.pk})
        self.client.post(reverse('transports:suivre'), {'ligne': self.l2.pk})
        self.client.post(reverse('transports:suivre'), {'station': self.nord.pk})
        self.assertEqual(Abonnement.objects.filter(user=self.usager).count(), 2)

        self.client.force_login(self.admin)
        self.client.post(reverse('transports:perturbation_create'), {
            'type': 'FERMETURE', 'station': self.nord.pk, 'debut': '2020-01-01T08:00', 'motif': 'Travaux'})
        notes = Notification.objects.filter(user=self.usager)
        self.assertEqual(notes.count(), 1)
        self.assertIn('Nord', notes.get().titre)
        self.assertFalse(Notification.objects.filter(user=autre).exists())

        self.client.post(reverse('transports:perturbation_cloturer', args=[Perturbation.objects.get().pk]))
        self.assertTrue(notes.filter(titre__startswith='Fin de perturbation').exists())

    def test_abonnement_reserve_a_son_proprietaire(self):
        abonnement = Abonnement.objects.create(user=self.admin, ligne=self.l1)
        self.client.force_login(self.usager)
        self.client.post(reverse('transports:ne_plus_suivre', args=[abonnement.pk]))
        self.assertTrue(Abonnement.objects.filter(pk=abonnement.pk).exists())

    def test_redirection_externe_refusee(self):
        self.client.force_login(self.usager)
        reponse = self.client.post(reverse('transports:suivre'), {'ligne': self.l1.pk, 'suivant': 'https://exemple.com/'})
        self.assertRedirects(reponse, reverse('transports:mes_alertes'))


class SimulationTests(BaseTransport):
    def setUp(self):
        TrajetHistorique.objects.create(
            user=self.usager, depart_nom='Ouest', depart_latitude=36.80, depart_longitude=10.10,
            arrivee_nom='Café proche', arrivee_latitude=36.851, arrivee_longitude=10.15,
            distance_km=7, duree_minutes=40, mode_choisi='Itinéraire réseau', cout_estime_tnd=1)

    def test_frequence_sans_modifier_la_base(self):
        resultat = simulation.simuler({'ligne_frequence': self.l2, 'frequence_creuse': 5}, heure(10, 5))
        indicateurs = {i['libelle']: i for i in resultat['indicateurs']}
        self.assertEqual(indicateurs['Rames nécessaires en pointe']['ecart'], 0)
        self.assertEqual(indicateurs['Kilomètres commerciaux par jour']['tendance'], 'moins bien')
        self.assertEqual(indicateurs['Temps moyen des trajets recherchés']['tendance'], 'mieux')
        self.assertEqual(len(resultat['variations']), 1)
        self.l2.refresh_from_db()
        self.assertEqual(self.l2.frequence_creuse_min, 20)

    def test_nouvelle_station_inseree_au_bon_rang(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                simulation.appliquer({'nouvelle_ligne': self.l1, 'nouvelle_nom': 'Milieu',
                                      'nouvelle_latitude': 36.80, 'nouvelle_longitude': 10.12})
                self.assertEqual(list(self.l1.stations.order_by('ordre').values_list('nom', flat=True)),
                                 ['Ouest', 'Milieu', 'Centre'])
                raise RuntimeError
        self.assertFalse(Station.objects.filter(nom='Milieu').exists())

    def test_station_supprimee_et_couverture(self):
        resultat = simulation.simuler({'station_fermee': self.nord}, heure(10, 5), 500)
        indicateurs = {i['libelle']: i for i in resultat['indicateurs']}
        self.assertEqual((indicateurs['Lieux desservis']['avant'], indicateurs['Lieux desservis']['apres']), (1, 0))
        self.assertTrue(Station.objects.filter(pk=self.nord.pk).exists())

    def test_page_reservee_et_scenario_vide(self):
        self.client.force_login(self.usager)
        self.assertEqual(self.client.get(reverse('transports:simulation')).status_code, 302)
        self.client.force_login(self.admin)
        reponse = self.client.get(reverse('transports:simulation'), {'quand': '2026-12-14T08:00', 'rayon': 1000})
        self.assertIn('aucune modification', str(reponse.context['form'].non_field_errors()))
