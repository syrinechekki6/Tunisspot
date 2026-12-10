"""Tests de la vérification d'email et de la récupération du mot de passe."""
import os
import re
import subprocess
import sys
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from events.models import Evenement, ReservationBillet

from . import emails
from .models import JournalActivite, Utilisateur
from .tests import MDP, BaseUtilisateurs

NOUVEAU = 'Couscous-Royal-73'
LIEN = re.compile(r'https?://\S+')


class Base(BaseUtilisateurs):
    def setUp(self):
        # Envoi immédiat plutôt que dans un fil séparé, pour lire la boîte d'envoi de test
        patch = mock.patch.object(emails, 'envoyer_en_arriere_plan', emails.envoyer)
        patch.start()
        self.addCleanup(patch.stop)

    def inscrire(self, username='nouveau', client=None, **extra):
        return (client or self.client).post(reverse('users:register'), {
            'username': username, 'nom': 'Nouveau', 'email': f'{username}@example.com', 'role': 'VISITEUR', 'langue': 'FR',
            'password1': MDP, 'password2': MDP}, **extra)

    def lien(self, i=-1):
        url = LIEN.search(mail.outbox[i].body).group()
        return url, re.sub(r'^https?://[^/]+', '', url)

    def vieillir(self, **delta):
        for entree in JournalActivite.objects.all():
            JournalActivite.objects.filter(pk=entree.pk).update(date=entree.date - timedelta(**delta))


class VerificationTests(Base):
    def user(self):
        return Utilisateur.objects.get(username='nouveau')

    def test_parcours_complet(self):
        self.assertRedirects(self.inscrire(), reverse('users:verification_attente'))
        self.assertFalse(self.user().email_verifie)
        self.assertEqual(mail.outbox[0].to, ['nouveau@example.com'])
        _, chemin = self.lien()
        self.assertRedirects(self.client.get(reverse('spots:spot_create')), reverse('users:verification_attente'))
        autre_appareil = Client()
        self.assertContains(autre_appareil.get(chemin), 'Confirmer mon adresse')
        self.assertFalse(self.user().email_verifie, "un robot qui ouvre le lien ne doit rien valider")
        self.assertContains(autre_appareil.post(chemin), 'Adresse vérifiée')
        self.assertTrue(self.user().email_verifie)
        self.assertEqual(self.client.get(reverse('spots:spot_create')).status_code, 200)
        self.assertEqual(autre_appareil.post(chemin).status_code, 400, "lien à usage unique")

    def test_bandeau_disparait_des_la_confirmation(self):
        self.assertContains(self.inscrire(follow=True), 'pas encore vérifiée')
        self.assertNotContains(self.client.post(self.lien()[1]), 'pas encore vérifiée')

    def test_lien_expire(self):
        self.inscrire()
        _, chemin = self.lien()
        with mock.patch('django.core.signing.time.time', return_value=timezone.now().timestamp() + settings.VERIFICATION_EMAIL_TIMEOUT + 5):
            self.assertContains(self.client.post(chemin), 'Lien expiré', status_code=400)
        self.assertFalse(self.user().email_verifie)

    def test_lien_falsifie(self):
        self.inscrire()
        _, chemin = self.lien()
        for mauvais in (chemin[:-3] + 'x/', chemin.replace('verification/', 'verification/A'), '/users/verification/abc/'):
            self.assertEqual(self.client.post(mauvais).status_code, 400)
        self.assertFalse(self.user().email_verifie)

    def test_lien_inutilisable_apres_changement_dadresse_aller_retour(self):
        self.inscrire()
        _, ancien = self.lien()
        self.client.post(ancien)
        for adresse in ('autre@example.com', 'nouveau@example.com'):
            self.client.post(reverse('users:profil'), {'update_profil': 1, 'nom': 'N', 'email': adresse, 'langue': 'FR'})
        self.assertFalse(self.user().email_verifie)
        self.assertEqual(self.client.post(ancien).status_code, 400)

    def test_changement_dadresse(self):
        self.client.force_login(self.visiteur)
        self.client.post(reverse('users:profil'), {'update_profil': 1, 'nom': 'N', 'email': 'neuf@example.com', 'langue': 'FR', 'email_verifie': 'on'})
        self.visiteur.refresh_from_db()
        self.assertFalse(self.visiteur.email_verifie)
        self.assertEqual(mail.outbox[0].to, ['neuf@example.com'])

    def test_inscription_ne_peut_pas_forcer_la_verification(self):
        self.client.post(reverse('users:register'), {
            'username': 'nouveau', 'email': 'nouveau@example.com', 'role': 'VISITEUR', 'langue': 'FR',
            'password1': MDP, 'password2': MDP, 'email_verifie': 'true'})
        self.assertFalse(self.user().email_verifie)

    def test_renvoi_limite(self):
        self.inscrire()
        url = reverse('users:verification_renvoyer')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertEqual(len(mail.outbox), 1, "délai d'une minute")
        for _ in range(8):
            self.vieillir(minutes=2)
            self.client.post(url)
        self.assertEqual(len(mail.outbox), 5, 'plafond quotidien')
        self.assertEqual(Client().post(url).status_code, 302)
        self.assertEqual(len(mail.outbox), 5)

    def test_inscriptions_en_masse_limitees(self):
        JournalActivite.objects.bulk_create([JournalActivite(action='INSCRIPTION', adresse_ip='127.0.0.1') for _ in range(20)])
        self.inscrire()
        self.assertFalse(Utilisateur.objects.filter(username='nouveau').exists())

    def test_panne_smtp_ninterrompt_pas_linscription(self):
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('panne')), self.assertLogs('users.emails') as journaux:
            reponse = self.client.post(reverse('users:register'), {
                'username': 'nouveau', 'email': 'nouveau@example.com', 'role': 'VISITEUR', 'langue': 'FR',
                'password1': MDP, 'password2': MDP}, follow=True)
        self.assertContains(reponse, 'pas pu être envoyé')
        self.assertNotIn('nouveau@example.com', ''.join(journaux.output))
        self.assertTrue(Utilisateur.objects.filter(username='nouveau').exists())

    def test_acces_selon_les_comptes(self):
        Utilisateur.objects.update(email_verifie=False)
        for user, attendu in ((self.superadmin, 200), (self.admin, 200), (self.visiteur, 302)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('spots:spot_create')).status_code, attendu, user.username)
        for nom in ('events:event_create', 'itineraries:group_trips', 'itineraries:itinerary_create'):
            self.assertRedirects(self.client.get(reverse(nom)), reverse('users:verification_attente'))
        self.assertEqual(self.client.get(reverse('spots:home')).status_code, 200)

    def test_compte_existant_non_bloque(self):
        self.assertTrue(self.visiteur.email_verifie)

    def test_billets_dun_tiers_invisibles_sans_verification(self):
        evenement = Evenement.objects.create(
            lieu=self.creer_lieu(), titre='Concert', description='x',
            date_debut=timezone.now(), date_fin=timezone.now() + timedelta(days=1))
        ReservationBillet.objects.create(
            evenement=evenement, nom_complet='Tiers', email='nouveau@example.com', telephone='1', otp_email_code='1',
            otp_expire_at=timezone.now(), statut='CONFIRMEE')
        from events import views
        self.inscrire()
        requete = mock.Mock(user=self.user(), session={})
        acces = next(f for f in vars(views).values() if getattr(f, '__code__', None) and 'session_refs' in f.__code__.co_varnames)
        self.assertEqual(acces(requete).count(), 0)
        requete.user.email_verifie = True
        self.assertEqual(acces(requete).count(), 1)


class MotDePasseOublieTests(Base):
    def demander(self, email=None, **extra):
        return self.client.post(reverse('users:mdp_oublie'), {'email': email or self.visiteur.email}, **extra)

    def ouvrir(self, chemin, client=None):
        """Django déplace le jeton de l'URL vers la session, puis affiche le formulaire."""
        return (client or self.client).get(chemin, follow=True)

    def changer(self, mdp=NOUVEAU, confirmation=None):
        page = self.ouvrir(self.lien()[1])
        return self.client.post(page.request['PATH_INFO'], {'new_password1': mdp, 'new_password2': confirmation or mdp})

    def peut_se_connecter(self, mdp):
        return Client().login(username='visiteur', password=mdp)

    def test_parcours_complet_et_lien_unique(self):
        ouverte = Client()
        ouverte.force_login(self.visiteur)
        self.assertContains(self.client.get(reverse('users:login')), reverse('users:mdp_oublie'))
        self.demander(self.visiteur.email.upper())
        self.assertRedirects(self.changer(), reverse('users:mdp_termine'))
        self.assertTrue(self.peut_se_connecter(NOUVEAU))
        self.assertFalse(self.peut_se_connecter(MDP))
        self.assertEqual(ouverte.get(reverse('users:profil')).status_code, 302, 'sessions existantes fermées')
        self.assertContains(self.ouvrir(self.lien()[1], Client()), 'Lien non valable')

    def test_reinitialisation_depuis_un_navigateur_connecte(self):
        self.client.force_login(self.visiteur)
        self.demander()
        self.assertRedirects(self.changer(), reverse('users:mdp_termine'))
        self.assertEqual(self.client.get(reverse('users:profil')).status_code, 302)

    def test_reponse_identique_pour_une_adresse_inconnue(self):
        connue, inconnue = self.demander(), self.demander('personne@example.com')
        self.assertEqual((connue.status_code, connue.url), (inconnue.status_code, inconnue.url))
        self.assertEqual(len(mail.outbox), 1)

    def test_lien_expire_ou_invalide(self):
        self.demander()
        _, chemin = self.lien()
        futur = timezone.now().replace(tzinfo=None) + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 7200)
        with mock.patch('django.contrib.auth.tokens.PasswordResetTokenGenerator._now', return_value=futur):
            self.assertContains(self.ouvrir(chemin), 'Lien non valable')
        self.assertContains(self.ouvrir(chemin[:-4] + 'xyz/'), 'Lien non valable')

    def test_mots_de_passe_faibles_ou_differents_refuses(self):
        self.demander()
        for mdp in ('abc', 'password', '8246193750', 'visiteur1'):
            self.assertEqual(self.changer(mdp).status_code, 200, mdp)
        self.assertEqual(self.changer(NOUVEAU, 'Autre-Chose-99').status_code, 200)
        self.assertTrue(self.peut_se_connecter(MDP))

    def test_compte_suspendu_sans_email(self):
        Utilisateur.objects.filter(pk=self.visiteur.pk).update(is_active=False, statut_compte='SUSPENDU')
        self.demander()
        self.assertEqual(mail.outbox, [])

    def test_limite_par_compte_puis_par_ip(self):
        for _ in range(6):
            self.demander()
        self.assertEqual(len(mail.outbox), 3)
        for _ in range(6):
            self.demander('personne@example.com')
        self.assertRedirects(self.demander(self.admin.email), reverse('users:mdp_oublie_envoye'))
        self.assertEqual(len(mail.outbox), 3)

    def test_en_tete_host_falsifie(self):
        self.demander(HTTP_HOST='pirate.example')
        self.demander(HTTP_X_FORWARDED_HOST='pirate.example')
        self.demander(HTTP_HOST='localhost:8002')
        self.assertTrue(self.lien(0)[0].startswith('http://127.0.0.1:8000/'))
        self.assertNotIn('pirate', ''.join(m.body + m.alternatives[0][0] for m in mail.outbox))
        self.assertTrue(self.lien(2)[0].startswith('http://localhost:8002/'))

    def test_csrf_exige(self):
        strict = Client(enforce_csrf_checks=True)
        self.assertEqual(strict.post(reverse('users:mdp_oublie'), {'email': self.visiteur.email}).status_code, 403)


class ForceBruteTests(Base):
    def essayer(self, mdp, ip='41.1.1.1', url='users:login'):
        return Client(REMOTE_ADDR=ip).post(reverse(url), {'username': 'visiteur', 'password': mdp})

    def test_blocage_temporaire_par_compte_et_ip(self):
        for _ in range(10):
            self.essayer('faux')
        self.assertContains(self.essayer(MDP), 'Trop de tentatives')
        self.assertEqual(self.essayer(MDP, ip='41.2.2.2').status_code, 302, 'autre connexion non bloquée')
        self.vieillir(minutes=16)
        self.assertEqual(self.essayer(MDP).status_code, 302)

    def test_admin_django_protege(self):
        for _ in range(10):
            Client(REMOTE_ADDR='41.1.1.1').post(reverse('admin:login'), {'username': 'chef', 'password': 'faux'})
        reponse = Client(REMOTE_ADDR='41.1.1.1').post(reverse('admin:login'), {'username': 'chef', 'password': MDP})
        self.assertEqual(reponse.status_code, 200)


class ConfigurationTests(Base):
    def config(self, **env):
        code = ("import os;os.environ['DJANGO_SETTINGS_MODULE']='tunisspot.settings';from django.conf import settings as s;"
                "print(s.EMAIL_BACKEND.split('.')[-2],s.EMAIL_HOST,s.EMAIL_PORT,s.EMAIL_USE_TLS,s.DEFAULT_FROM_EMAIL,len(s.EMAIL_HOST_PASSWORD))")
        base = {'EMAIL_HOST_USER': '', 'EMAIL_HOST_PASSWORD': '', 'DEFAULT_FROM_EMAIL': '', 'EMAIL_MODE': '', 'TUNISSPOT_DEMO': ''}
        return subprocess.run([sys.executable, '-c', code], cwd=settings.BASE_DIR, env={**os.environ, **base, **env},
                              capture_output=True, text=True, check=True).stdout.split()

    def test_modes(self):
        gmail = {'EMAIL_HOST_USER': 'moi@gmail.com', 'EMAIL_HOST_PASSWORD': 'abcd efgh ijkl mnop'}
        self.assertEqual(self.config(**gmail), ['smtp', 'smtp.gmail.com', '587', 'True', 'moi@gmail.com', '16'])
        self.assertEqual(self.config(**gmail, EMAIL_MODE='console')[0], 'console')
        self.assertEqual(self.config()[0], 'filebased')
        self.assertEqual(self.config(EMAIL_HOST_USER='YOUR_GMAIL_ADDRESS', EMAIL_HOST_PASSWORD='YOUR_GOOGLE_APP_PASSWORD')[0], 'filebased')
