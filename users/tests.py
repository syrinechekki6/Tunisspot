"""Tests de non-régression du module Gestion des Utilisateurs et de ses points d'intégration."""
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

import oracle_sync
from events.models import Evenement
from spots.models import Avis, Categorie, Lieu, Photo, Quartier, Revendication
from users.models import Badge, Utilisateur

MDP = 'MotDePasse2026!'


class BaseUtilisateurs(TestCase):
    @classmethod
    def setUpTestData(cls):
        def creer(username, role, **extra):
            return Utilisateur.objects.create_user(
                username=username, email=f'{username}@tunisspot.tn', password=MDP, role=role, **extra
            )

        cls.superadmin = creer('chef', 'ADMIN', is_staff=True, is_superuser=True)
        cls.admin = creer('admin_role', 'ADMIN')
        cls.moderateur = creer('modo', 'MODERATEUR')
        cls.visiteur = creer('visiteur', 'VISITEUR')
        cls.categorie = Categorie.objects.create(libelle='Cafés', slug='cafes')
        cls.quartier = Quartier.objects.create(nom='Carthage')

    def creer_lieu(self, nom='Lieu Test', **extra):
        valeurs = {'categorie': self.categorie, 'quartier': self.quartier, 'adresse': 'Rue 1'}
        valeurs.update(extra)
        return Lieu.objects.create(nom=nom, **valeurs)


class AuthentificationTests(BaseUtilisateurs):
    def _login(self, next_url=None, password=MDP):
        url = reverse('users:login')
        if next_url:
            url += f'?next={next_url}'
        return self.client.post(url, {'username': 'visiteur', 'password': password})

    def test_login_refuse_redirection_externe(self):
        resp = self._login('https://site-pirate.example/vol')
        self.assertRedirects(resp, reverse('spots:home'), fetch_redirect_response=False)

    def test_login_conserve_redirection_interne(self):
        resp = self._login('/users/profil/')
        self.assertRedirects(resp, '/users/profil/', fetch_redirect_response=False)

    def test_login_affiche_erreur_si_mot_de_passe_invalide(self):
        resp = self._login(password='faux')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'role="alert"')

    def test_inscription_refuse_email_deja_utilise(self):
        resp = self.client.post(reverse('users:register'), {
            'username': 'clone', 'email': 'VISITEUR@tunisspot.tn', 'role': 'VISITEUR', 'langue': 'FR',
            'password1': MDP, 'password2': MDP,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Utilisateur.objects.filter(username='clone').exists())


class ProfilTests(BaseUtilisateurs):
    def setUp(self):
        self.client.force_login(self.visiteur)

    def _profil(self, email):
        return self.client.post(reverse('users:profil'), {
            'update_profil': '1', 'nom': 'V', 'email': email, 'telephone': '', 'langue': 'FR',
        })

    def test_profil_affiche_les_erreurs(self):
        resp = self._profil('pas-un-email')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context['p_form'].errors)
        self.assertContains(resp, resp.context['p_form'].errors['email'][0])

    def test_profil_refuse_email_d_un_autre_compte(self):
        self._profil('chef@tunisspot.tn')
        self.visiteur.refresh_from_db()
        self.assertEqual(self.visiteur.email, 'visiteur@tunisspot.tn')

    def test_profil_accepte_de_garder_son_email(self):
        self.assertRedirects(self._profil('visiteur@tunisspot.tn'), reverse('users:profil'))

    def test_preferences_invalides_affichent_les_erreurs(self):
        resp = self.client.post(reverse('users:profil'), {
            'update_pref': '1', 'budget_max': 'abc', 'ambiances': 'calme', 'regimes': 'halal',
        })
        self.assertTrue(resp.context['pref_form'].errors)
        self.assertContains(resp, resp.context['pref_form'].errors['budget_max'][0])

    def test_badge_debloque_visible_immediatement(self):
        badge = Badge.objects.create(nom='Débutant', description='-', points_requis=10)
        resp = self.client.get(reverse('users:profil'))
        self.assertIn(badge.id, list(resp.context['user_badges_ids']))
        self.assertContains(resp, 'Débloqué</span>')


class AdministrationUtilisateursTests(BaseUtilisateurs):
    def _supprimer(self, acteur, cible):
        self.client.force_login(acteur)
        self.client.post(reverse('dashboard:admin_user_delete', args=[cible.pk]))
        return not Utilisateur.objects.filter(pk=cible.pk).exists()

    def test_moderateur_ne_gere_pas_les_comptes(self):
        self.client.force_login(self.moderateur)
        self.assertEqual(self.client.get(reverse('dashboard:admin_users')).status_code, 302)
        self.assertFalse(self._supprimer(self.moderateur, self.admin))

    def test_admin_simple_ne_supprime_pas_un_superutilisateur(self):
        self.assertFalse(self._supprimer(self.admin, self.superadmin))

    def test_suppression_definitive_reservee_aux_comptes_archives(self):
        self.assertFalse(self._supprimer(self.admin, self.visiteur))
        self.client.post(reverse('dashboard:admin_user_action', args=[self.visiteur.pk]), {'action': 'archiver'})
        self.assertTrue(self._supprimer(self.admin, self.visiteur))

    def test_filtre_propose_tous_les_roles(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('dashboard:admin_users'), {'role': 'VISITEUR'})
        for code, _ in Utilisateur.ROLE_CHOICES:
            self.assertContains(resp, f'<option value="{code}"')
        self.assertEqual([u.username for u in resp.context['users_list']], ['visiteur'])

    def test_django_admin_utilisateur(self):
        self.client.force_login(self.superadmin)
        for url in (reverse('admin:users_utilisateur_changelist'),
                    reverse('admin:users_utilisateur_add'),
                    reverse('admin:users_utilisateur_change', args=[self.visiteur.pk])):
            self.assertEqual(self.client.get(url).status_code, 200)


class ModerationTests(BaseUtilisateurs):
    def setUp(self):
        self.client.force_login(self.moderateur)

    def test_get_ne_modifie_rien(self):
        lieu = self.creer_lieu(statut='EN_ATTENTE', proprietaire=self.visiteur)
        resp = self.client.get(reverse('dashboard:admin_valider_lieu', args=[lieu.pk, 'refuser']))
        self.assertEqual(resp.status_code, 405)
        self.assertTrue(Lieu.objects.filter(pk=lieu.pk).exists())

    def test_acceptation_ne_credite_qu_une_fois(self):
        lieu = self.creer_lieu(statut='EN_ATTENTE', proprietaire=self.visiteur)
        url = reverse('dashboard:admin_valider_lieu', args=[lieu.pk, 'accepter'])
        self.client.post(url)
        self.client.post(url)
        self.visiteur.refresh_from_db()
        self.assertEqual(self.visiteur.points, 80)

    def test_refus_ne_supprime_pas_un_lieu_deja_publie(self):
        lieu = self.creer_lieu(statut='ACTIF')
        self.client.post(reverse('dashboard:admin_valider_lieu', args=[lieu.pk, 'refuser']))
        self.assertTrue(Lieu.objects.filter(pk=lieu.pk).exists())

    def test_avis_en_quarantaine_moderable_depuis_le_back_office(self):
        avis = Avis.objects.create(
            lieu=self.creer_lieu(), user=self.visiteur, commentaire='À vérifier', statut_moderation='EN_ATTENTE'
        )
        url = reverse('dashboard:moderer_avis', args=[avis.pk, 'approuver'])
        self.assertContains(self.client.get(reverse('dashboard:admin_dashboard')), url)
        self.client.post(url)
        avis.refresh_from_db()
        self.assertEqual(avis.statut_moderation, 'APPROUVE')

    def test_revendication_ne_retrograde_pas_un_moderateur(self):
        rev = Revendication.objects.create(
            lieu=self.creer_lieu(), user=self.moderateur, justificatif='x', telephone_contact='20123456'
        )
        self.client.post(reverse('dashboard:traiter_revendication', args=[rev.pk, 'valider']))
        self.moderateur.refresh_from_db()
        self.assertEqual(self.moderateur.role, 'MODERATEUR')


class RobustesseVuesTests(BaseUtilisateurs):
    """Entrées invalides ou données incomplètes qui provoquaient des erreurs 500."""

    def test_comparateur_identifiant_invalide(self):
        self.assertEqual(self.client.get(reverse('transports:comparator'), {'depart': 'abc'}).status_code, 200)

    def test_signalement_avis_id_invalide(self):
        url = reverse('spots:signalement_create', args=[self.creer_lieu().pk])
        self.assertEqual(self.client.get(url, {'avis_id': 'abc'}).status_code, 200)

    def test_station_coordonnees_invalides(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse('transports:station_create'), {
            'nom': 'S', 'type': 'TGM', 'latitude': '', 'longitude': 'x',
        })
        self.assertEqual(resp.status_code, 200)

    def test_generateur_sans_lieu_ou_sans_quartier(self):
        url = reverse('itineraries:generator')
        self.assertEqual(self.client.get(url, {'generate': '1'}).status_code, 200)
        self.creer_lieu(quartier=None)
        self.assertEqual(self.client.get(url, {'generate': '1', 'ambiance': 'CULTURE'}).status_code, 200)

    def test_itineraire_depuis_lieu_sans_quartier(self):
        self.client.force_login(self.visiteur)
        lieu = self.creer_lieu(quartier=None)
        resp = self.client.get(reverse('itineraries:create_with_spot', args=[lieu.pk]))
        self.assertEqual(resp.status_code, 302)

    def test_scanner_code_illisible(self):
        ev = Evenement.objects.create(
            lieu=self.creer_lieu(), titre='E', description='-', cree_par=self.visiteur,
            date_debut=timezone.now(), date_fin=timezone.now() + timezone.timedelta(hours=2),
        )
        self.client.force_login(self.visiteur)
        resp = self.client.post(reverse('events:event_checkin_api', args=[ev.pk]), {'code': 'pas-un-uuid'})
        self.assertEqual(resp.status_code, 404)

    def test_menu_d_un_lieu_en_attente_non_public(self):
        lieu = self.creer_lieu(statut='EN_ATTENTE', proprietaire=self.visiteur)
        url = reverse('spots:spot_menu', args=[lieu.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.visiteur)
        self.assertEqual(self.client.get(url).status_code, 200)


class CartesTests(BaseUtilisateurs):
    """Le français écrit 36,87 : injecté tel quel dans le JavaScript, cela cassait toutes les cartes."""

    def setUp(self):
        self.lieu = self.creer_lieu(nom='<img src=x onerror=alert(1)>', slug='xss', latitude=36.8712, longitude=10.3468)

    def test_coordonnees_non_localisees_et_nom_echappe(self):
        for url in (reverse('spots:home'), reverse('spots:spot_list'), reverse('spots:spot_detail', args=['xss'])):
            html = self.client.get(url).content.decode()
            self.assertIn('36.8712', html, url)
            self.assertNotIn('36,8712', html, url)
            self.assertNotIn('\\u003Cimg src', html, url)

    def test_comparateur_conserve_les_coordonnees(self):
        resp = self.client.get(reverse('transports:comparator'), {
            'depart_lat': '36.8065', 'depart_lng': '10.1815', 'arrivee_lat': '36.8785', 'arrivee_lng': '10.3425',
        })
        self.assertContains(resp, 'id="depart_lat" value="36.8065"')


class OracleSyncTests(SimpleTestCase):
    def test_valeur_multiligne_reste_sur_une_seule_ligne(self):
        """Une ligne vide puis `HOST ...` dans un commentaire serait exécutée par SQL*Plus."""
        sql = oracle_sync.sql_str("Bravo l'équipe\r\n\r\nHOST calc.exe\n/")
        self.assertNotIn('\n', sql)
        self.assertNotIn('\r', sql)
        self.assertIn("l''équipe", sql)
        self.assertIn('CHR(10)', sql)

    def test_aucun_appel_oracle_pendant_les_tests(self):
        with mock.patch.object(oracle_sync.os.path, 'exists', return_value=True), \
                mock.patch.object(oracle_sync.subprocess, 'run') as run:
            oracle_sync.run_oracle_commands('SELECT 1 FROM DUAL;')
        run.assert_not_called()

    def test_photo_synchronisable(self):
        with mock.patch.object(oracle_sync, 'run_oracle_commands', return_value=(True, '')) as run:
            oracle_sync.sync_oracle_photo(Photo(id=1, lieu_id=1, url='https://exemple.tn/p.jpg'))
        self.assertIn('https://exemple.tn/p.jpg', run.call_args.args[0])
