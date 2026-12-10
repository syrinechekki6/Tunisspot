"""Tests de la gestion avancée des utilisateurs : journal, sessions, cycle de vie, recherche, exports et IA."""
from datetime import timedelta
from unittest import mock

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from itineraries.models import ListeFavoris
from spots.models import Avis, Categorie, Quartier

from . import cycle_vie, exports, ia_corpus, ia_gouts, ia_risque
from .models import EvaluationRisque, JournalActivite, Preference, SessionUtilisateur, Utilisateur
from .tests import BaseUtilisateurs

LISTE = 'dashboard:admin_users'


def url_action(cible):
    return reverse('dashboard:admin_user_action', args=[cible.pk])


class Base(BaseUtilisateurs):
    def setUp(self):
        self.visiteur.set_password('Motdepasse!42')
        self.visiteur.save()

    def connecter(self, mdp='Motdepasse!42', client=None, **extra):
        return (client or self.client).post(
            reverse('users:login'), {'username': self.visiteur.username, 'password': mdp}, **extra)

    def deleguer(self, *codes):
        cycle_vie.definir_permissions(self.moderateur, self.superadmin, codes)
        self.client.force_login(self.moderateur)

    def statut(self, user):
        user.refresh_from_db()
        return user.statut_compte


class JournalEtSessionsTests(Base):
    def test_connexion_echec_et_deconnexion(self):
        self.connecter('mauvais', REMOTE_ADDR='41.1.2.3')
        self.connecter()
        self.client.get(reverse('users:logout'))
        actions = list(self.visiteur.journal.order_by('id').values_list('action', flat=True))
        self.assertEqual(actions, ['ECHEC_CONNEXION', 'CONNEXION', 'DECONNEXION'])
        self.assertEqual(self.visiteur.journal.get(action='ECHEC_CONNEXION').adresse_ip, '41.1.2.3')
        self.assertFalse(JournalActivite.objects.filter(description__contains='mauvais').exists())

    def test_echec_sur_compte_inconnu(self):
        self.client.post(reverse('users:login'), {'username': 'inconnu', 'password': 'x'})
        entree = JournalActivite.objects.get(action='ECHEC_CONNEXION')
        self.assertIsNone(entree.user)
        self.assertEqual(entree.identifiant, 'inconnu')

    def test_x_forwarded_for_falsifie_est_ignore(self):
        self.connecter(REMOTE_ADDR='41.1.2.3', HTTP_X_FORWARDED_FOR='9.9.9.9')
        self.assertEqual(self.visiteur.journal.first().adresse_ip, '41.1.2.3')
        autre = Client()
        self.connecter(client=autre, REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='9.9.9.9, 41.5.5.5')
        self.assertEqual(self.visiteur.journal.first().adresse_ip, '41.5.5.5')

    def test_deconnecter_les_autres_sessions(self):
        autre, tiers = Client(), Client()
        self.connecter()
        self.connecter(client=autre)
        tiers.force_login(self.admin)
        self.assertEqual(len(self.client.get(reverse('users:securite')).context['sessions']), 2)
        self.client.post(reverse('users:fermer_sessions'))
        self.assertEqual(autre.get(reverse('users:profil')).status_code, 302)
        self.assertEqual(self.client.get(reverse('users:profil')).status_code, 200)
        self.assertEqual(tiers.get(reverse('users:profil')).status_code, 200)

    def test_impossible_de_fermer_la_session_dautrui(self):
        tiers = Client()
        tiers.force_login(self.admin)
        fiche = SessionUtilisateur.objects.get(user=self.admin)
        self.connecter()
        self.client.post(reverse('users:fermer_session', args=[fiche.pk]))
        self.assertEqual(tiers.get(reverse('users:profil')).status_code, 200)

    def test_cle_de_session_jamais_affichee(self):
        self.connecter()
        Client().force_login(self.visiteur)
        reponse = self.client.get(reverse('users:securite'))
        for cle in SessionUtilisateur.objects.values_list('session_key', flat=True):
            self.assertNotContains(reponse, cle)

    def test_ip_de_ladministrateur_masquee_a_lutilisateur(self):
        self.client.force_login(self.admin)
        self.client.post(url_action(self.visiteur), {'action': 'role', 'role': 'RESIDENT'}, REMOTE_ADDR='41.7.7.7')
        self.client.force_login(self.visiteur)
        reponse = self.client.get(reverse('users:securite'))
        self.assertContains(reponse, 'Rôle modifié')
        self.assertNotContains(reponse, '41.7.7.7')

    def test_moderation_journalisee(self):
        avis = Avis.objects.create(lieu=self.creer_lieu(), user=self.visiteur, note=1, commentaire='x')
        self.client.force_login(self.moderateur)
        self.client.post(reverse('dashboard:moderer_avis', args=[avis.pk, 'rejeter']))
        entree = JournalActivite.objects.get(action='MODERATION')
        self.assertEqual((entree.acteur, entree.user), (self.moderateur, self.visiteur))

    def test_journal_reserve(self):
        self.client.force_login(self.moderateur)
        self.assertEqual(self.client.get(reverse('dashboard:admin_journal')).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('dashboard:admin_journal'), {'q': 'a', 'action': 'CONNEXION'}).status_code, 200)


class CycleDeVieTests(Base):
    def test_suspension_bloque_et_explique(self):
        victime = Client()
        self.connecter(client=victime)
        self.client.force_login(self.admin)
        self.client.post(url_action(self.visiteur), {'action': 'suspendre', 'motif': 'Spam répété', 'fin': '2099-01-01T10:00'})
        self.assertEqual(self.statut(self.visiteur), 'SUSPENDU')
        self.assertFalse(self.visiteur.is_active)
        self.assertEqual(victime.get(reverse('users:profil')).status_code, 302)
        self.assertContains(self.connecter(client=victime), 'Spam répété')
        self.assertNotContains(self.connecter('mauvais', client=victime), 'Spam répété')

    def test_suspension_expiree_levee_a_la_connexion(self):
        Utilisateur.objects.filter(pk=self.visiteur.pk).update(
            statut_compte='SUSPENDU', is_active=False, suspension_fin=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.connecter().status_code, 302)
        self.assertEqual(self.statut(self.visiteur), 'ACTIF')
        self.assertIsNone(self.visiteur.journal.get(action='REACTIVATION').acteur)

    def test_motif_obligatoire_et_fin_future(self):
        self.client.force_login(self.admin)
        for donnees in ({'motif': ' '}, {'motif': 'x', 'fin': '2001-01-01T10:00'}, {'motif': 'x', 'fin': 'demain'}):
            self.client.post(url_action(self.visiteur), {'action': 'suspendre', **donnees})
            self.assertEqual(self.statut(self.visiteur), 'ACTIF', donnees)

    def test_hierarchie(self):
        autre_admin = Utilisateur.objects.create_user('admin2', 'a2@example.com', 'x', role='ADMIN')
        self.client.force_login(self.admin)
        for cible in (self.admin, self.superadmin, autre_admin):
            for donnees in ({'action': 'suspendre', 'motif': 'x'}, {'action': 'archiver'}, {'action': 'role', 'role': 'VISITEUR'}):
                self.client.post(url_action(cible), donnees)
            self.assertEqual((self.statut(cible), cible.role), ('ACTIF', 'ADMIN'))
        self.client.post(url_action(self.visiteur), {'action': 'role', 'role': 'ADMIN'})
        self.visiteur.refresh_from_db()
        self.assertEqual(self.visiteur.role, 'VISITEUR')
        self.client.force_login(self.superadmin)
        self.client.post(url_action(autre_admin), {'action': 'role', 'role': 'VISITEUR'})
        autre_admin.refresh_from_db()
        self.assertEqual(autre_admin.role, 'VISITEUR')

    def test_perte_du_role_admin_retire_is_staff(self):
        Utilisateur.objects.filter(pk=self.admin.pk).update(is_staff=True)
        self.admin.refresh_from_db()
        cycle_vie.changer_role(self.admin, self.superadmin, 'VISITEUR')
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_staff)

    def test_moderateur_delegue(self):
        self.client.force_login(self.moderateur)
        self.client.post(url_action(self.visiteur), {'action': 'suspendre', 'motif': 'x'})
        self.assertEqual(self.statut(self.visiteur), 'ACTIF')
        self.deleguer('suspendre_utilisateur')
        self.client.post(url_action(self.visiteur), {'action': 'suspendre', 'motif': 'x'})
        self.assertEqual(self.statut(self.visiteur), 'SUSPENDU')
        for donnees in ({'action': 'archiver'}, {'action': 'role', 'role': 'MODERATEUR'}):
            self.client.post(url_action(self.visiteur), donnees)
        self.assertEqual((self.statut(self.visiteur), self.visiteur.role), ('SUSPENDU', 'VISITEUR'))
        self.client.post(reverse('dashboard:admin_user_permissions', args=[self.moderateur.pk]), {'permissions': ['voir_journal']})
        self.assertEqual(self.client.get(reverse('dashboard:admin_journal')).status_code, 302)

    def test_changement_de_role_retire_les_permissions(self):
        self.deleguer('voir_journal')
        cycle_vie.changer_role(self.moderateur, self.superadmin, 'VISITEUR')
        self.assertFalse(self.moderateur.user_permissions.exists())

    def test_archivage_conserve_les_donnees(self):
        avis = Avis.objects.create(lieu=self.creer_lieu(), user=self.visiteur, note=4, commentaire='Très bien')
        self.client.force_login(self.admin)
        self.client.post(url_action(self.visiteur), {'action': 'archiver'})
        self.assertEqual(self.statut(self.visiteur), 'ARCHIVE')
        self.assertTrue(Avis.objects.filter(pk=avis.pk).exists())
        self.client.post(url_action(self.visiteur), {'action': 'reactiver'})
        self.assertTrue(Utilisateur.objects.get(pk=self.visiteur.pk).is_active)

    def test_historique_conserve_apres_suppression(self):
        cycle_vie.archiver(self.visiteur, self.admin)
        cycle_vie.supprimer_definitivement(self.visiteur, self.admin)
        self.assertEqual(JournalActivite.objects.get(action='ARCHIVAGE').identifiant, 'visiteur')

    def test_action_groupee_ignore_les_comptes_proteges(self):
        self.client.force_login(self.admin)
        reponse = self.client.post(reverse('dashboard:admin_users_groupe'), {
            'ids': [self.visiteur.pk, self.admin.pk, self.superadmin.pk, 'abc'],
            'action': 'suspendre', 'motif': 'Test', 'retour': 'role=VISITEUR&page=1'})
        self.assertEqual(reponse.url, reverse(LISTE) + '?role=VISITEUR&page=1')
        self.assertEqual([self.statut(u) for u in (self.visiteur, self.admin, self.superadmin)], ['SUSPENDU', 'ACTIF', 'ACTIF'])

    def test_actions_refusees_en_get_et_aux_visiteurs(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url_action(self.visiteur)).status_code, 405)
        self.client.force_login(self.visiteur)
        args = [self.admin.pk]
        for url in (reverse(LISTE), reverse('dashboard:admin_users_pdf'), reverse('dashboard:admin_user_detail', args=args),
                    reverse('dashboard:admin_user_pdf', args=args)):
            self.assertRedirects(self.client.get(url), reverse('spots:home'), fetch_redirect_response=False)
        self.client.post(reverse('dashboard:admin_risques_calculer'))
        self.assertFalse(EvaluationRisque.objects.exists())

    def test_admin_django_ne_supprime_pas_un_compte_actif(self):
        self.client.force_login(self.superadmin)
        url = reverse('admin:users_utilisateur_delete', args=[self.visiteur.pk])
        self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 403)


class RechercheTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for i in range(25):
            Utilisateur.objects.create_user(
                f'membre{i:02}', f'm{i}@example.com', None, nom=f'Nom{i:02} Famille', role='RESIDENT', points=i,
                telephone='55000111' if i == 7 else '', date_inscription=timezone.now() - timedelta(days=i))

    def noms(self, **parametres):
        self.client.force_login(self.admin)
        return [u.username for u in self.client.get(reverse(LISTE), parametres).context['users_list']]

    def test_recherche(self):
        for q in ('membre07', 'nom07 famille', 'M7@example.com', '55000111'):
            self.assertEqual(self.noms(q=q), ['membre07'], q)

    def test_filtres_tri_et_pagination_combines(self):
        debut = timezone.localdate() - timedelta(days=19)
        commun = {'q': 'famille', 'role': 'RESIDENT', 'statut': 'ACTIF', 'inscrit_du': debut.isoformat(), 'tri': '-points'}
        self.assertEqual(self.noms(**commun), [f'membre{i:02}' for i in range(19, 9, -1)])
        self.assertEqual(self.noms(**commun, page=2), [f'membre{i:02}' for i in range(9, -1, -1)])
        self.assertEqual(len(self.noms(**commun, par=25)), 20)
        page = self.client.get(reverse(LISTE), commun)
        self.assertContains(page, 'tri=-points&amp;page=2')

    def test_activite(self):
        Utilisateur.objects.filter(username='membre01').update(last_login=timezone.now() - timedelta(days=2))
        Utilisateur.objects.filter(username='membre02').update(last_login=timezone.now() - timedelta(days=60))
        self.assertEqual(self.noms(activite='7', q='membre'), ['membre01'])
        self.assertEqual(self.noms(activite='inactif30'), ['membre02'])
        self.assertNotIn('membre01', self.noms(activite='jamais', q='membre0'))

    def test_risque(self):
        for nom, score in (('membre03', 80), ('membre04', 50), ('membre05', 5)):
            EvaluationRisque.objects.create(user=Utilisateur.objects.get(username=nom), score=score)
        self.assertEqual(self.noms(risque='ELEVE'), ['membre03'])
        self.assertEqual(self.noms(tri='-risque')[:3], ['membre03', 'membre04', 'membre05'])

    def test_valeurs_invalides_ignorees(self):
        for parametres in ({'tri': 'password'}, {'role': 'X'}, {'inscrit_du': 'abc'}, {'page': '999'}, {'par': '-5'}, {'q': "'\" OR 1=1 --"}):
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(reverse(LISTE), parametres).status_code, 200, parametres)

    def test_risque_masque_sans_permission(self):
        EvaluationRisque.objects.create(user=Utilisateur.objects.get(username='membre03'), score=80)
        self.deleguer('exporter_utilisateurs')
        reponse = self.client.get(reverse(LISTE), {'risque': 'ELEVE', 'tri': '-risque'})
        self.assertNotContains(reponse, '80/100')
        self.assertEqual(reponse.context['total_count'], Utilisateur.objects.count())

    def test_pdf_respecte_les_filtres_et_les_droits(self):
        parametres = {'q': 'famille', 'tri': '-points'}
        for admin in (True, False):
            if admin:
                self.client.force_login(self.admin)
            else:
                self.deleguer('exporter_utilisateurs')
            with mock.patch.object(exports, 'liste_pdf', wraps=exports.liste_pdf) as espion:
                reponse = self.client.get(reverse('dashboard:admin_users_pdf'), parametres)
            users, criteres, _, voit_risque = espion.call_args.args
            self.assertEqual([u.username for u in users], [f'membre{i:02}' for i in range(24, -1, -1)])
            self.assertIn(('Recherche', 'famille'), criteres)
            self.assertEqual(voit_risque, admin)
            self.assertTrue(reponse.content.startswith(b'%PDF'))
        self.assertEqual(JournalActivite.objects.filter(action='EXPORT_PDF').count(), 2)


class ExportFicheTests(Base):
    def test_fiche_avec_donnees_hostiles_et_sans_secret(self):
        Utilisateur.objects.filter(pk=self.visiteur.pk).update(nom='<b>Nom & <font size=99> ' + 'x' * 100)
        self.visiteur.refresh_from_db()
        self.client.force_login(self.admin)
        textes = []
        original = exports._Document.p

        def espion(document, valeur, style=None):
            textes.append(str(valeur))
            return original(document, valeur, style)
        with mock.patch.object(exports._Document, 'p', espion):
            reponse = self.client.get(reverse('dashboard:admin_user_pdf', args=[self.visiteur.pk]))
        self.assertTrue(reponse.content.startswith(b'%PDF'))
        contenu = '\n'.join(textes)
        self.assertIn(self.visiteur.email, contenu)
        self.assertNotIn(self.visiteur.password, contenu)
        self.assertNotIn('pbkdf2', contenu)

    def test_moderateur_sans_delegation(self):
        self.client.force_login(self.moderateur)
        self.assertEqual(self.client.get(reverse('dashboard:admin_user_pdf', args=[self.visiteur.pk])).status_code, 302)


class DetecteurRisqueTests(Base):
    def peupler(self, n=20):
        return [Utilisateur.objects.create_user(f'p{i}', f'p{i}@example.com', None) for i in range(n)]

    def test_population_insuffisante(self):
        with self.assertRaises(ia_risque.AnalyseImpossible):
            ia_risque.evaluer_population()

    def test_population_saine_sans_accusation(self):
        self.peupler()
        self.assertTrue(ia_risque.evaluer_population()['indicatif'])
        self.assertFalse(EvaluationRisque.objects.exclude(score=0).exists())

    def test_spammeur_detecte_explique_et_non_sanctionne(self):
        spammeur, *autres = self.peupler()
        lieux = [self.creer_lieu(nom=f'Lieu {i}') for i in range(10)]
        for i, u in enumerate(autres):
            Avis.objects.create(lieu=lieux[i % 10], user=u, note=4, commentaire=f'Commentaire personnel numéro {i * 7919} de {u.username}')
        for lieu in lieux:
            Avis.objects.create(lieu=lieu, user=spammeur, note=1, commentaire='Arnaque totale, allez plutôt chez le concurrent !')
        self.client.force_login(self.admin)
        self.client.post(reverse('dashboard:admin_risques_calculer'))
        evaluation = spammeur.evaluation_risque
        self.assertGreaterEqual(evaluation.score, EvaluationRisque.SEUIL_ELEVE)
        self.assertEqual(EvaluationRisque.objects.order_by('-score').first(), evaluation)
        self.assertIn("Avis quasi identiques à d'autres avis", [f['libelle'] for f in evaluation.facteurs])
        self.assertTrue(evaluation.recommandations)
        self.assertEqual(self.statut(spammeur), 'ACTIF')
        self.assertContains(self.client.get(reverse('dashboard:admin_user_detail', args=[spammeur.pk])), 'Vérifications recommandées')

    def test_ecart_leger_reste_faible(self):
        cible, *_ = self.peupler()
        JournalActivite.objects.bulk_create([JournalActivite(user=cible, action='ECHEC_CONNEXION') for _ in range(6)])
        ia_risque.evaluer_population()
        self.assertEqual(cible.evaluation_risque.niveau, 'FAIBLE')

    def test_ip_locale_ignoree(self):
        for u in self.peupler():
            JournalActivite.objects.create(user=u, action='CONNEXION', adresse_ip='127.0.0.1')
        self.assertEqual({v['ip_partagee'] for v in ia_risque.extraire_comportements().values()}, {0})


class ProfilGoutsTests(Base):
    def test_qualite_du_classifieur(self):
        phrases, attendus = ia_corpus.charger(ia_corpus.EVALUATION)
        self.assertFalse(set(phrases) & set(ia_corpus.charger(ia_corpus.ENTRAINEMENT)[0]))
        predits = [set(p) for p in ia_gouts.classer(phrases)]
        justes = sum(len(p & a) for p, a in zip(predits, attendus))
        self.assertGreater(justes / sum(map(len, predits)), 0.8)
        self.assertGreater(justes / sum(map(len, attendus)), 0.8)

    def test_analyse_negation_budget_quartier(self):
        Quartier.objects.get_or_create(nom='La Marsa')
        profil = ia_gouts.analyser_texte(
            "J'adore les cafés calmes avec vue sur la mer à La Marsa, pas de rooftop. Je déteste le bruit. Maximum 40 dinars, pas trop cher")
        self.assertLessEqual({'cafes', 'calme', 'vue_mer', 'abordable'}, set(profil['aime']))
        self.assertIn('rooftops', profil['evite'])
        self.assertNotIn('anime', profil['aime'])
        self.assertEqual((profil['budget'], profil['quartiers']), (40, ['La Marsa']))

    def test_recommandations_selon_les_gouts_puis_correction(self):
        mer = self.creer_lieu(nom='Bord de mer', vue_mer=True, note_moyenne=3.5)
        self.creer_lieu(nom='Centre', note_moyenne=5)
        self.client.force_login(self.visiteur)
        self.assertFalse(self.client.get(reverse('users:recommandations')).context['resultat']['personnalise'])
        self.client.post(reverse('users:recommandations'), {'description_libre': "J'aime la mer et la plage"})
        resultat = self.client.get(reverse('users:recommandations')).context['resultat']
        self.assertEqual(resultat['lieux'][0], mer)
        self.assertIn('Vue mer', resultat['lieux'][0].raisons[0])
        self.assertContains(self.client.get(reverse('spots:home')), 'Recommandés pour vous')
        self.client.post(reverse('users:retirer_gout'), {'code': 'vue_mer'})
        self.assertNotIn('vue_mer', Preference.objects.get(user=self.visiteur).profil_ia['aime'])

    def test_categorie_demandee_prioritaire_et_lieu_evite_absent(self):
        rooftops = Categorie.objects.create(libelle='Rooftops', slug='rooftops')
        culture = Categorie.objects.create(libelle='Culture', slug='culture')
        cafe = self.creer_lieu(nom='Café')
        self.creer_lieu(nom='Ruines', categorie=culture, vue_mer=True, indice_foule='Faible')
        rooftop = self.creer_lieu(nom='Rooftop', categorie=rooftops)
        Preference.objects.create(user=self.visiteur, profil_ia=ia_gouts.analyser_texte('un café calme avec vue mer, pas de rooftop'))
        lieux = ia_gouts.recommander(self.visiteur)['lieux']
        self.assertIn(cafe, lieux)
        self.assertNotIn(rooftop, lieux)

    def test_recommandations_selon_le_comportement(self):
        aime = self.creer_lieu(nom='A', vue_mer=True, ambiance_romantique=True)
        proche = self.creer_lieu(nom='B', vue_mer=True, ambiance_romantique=True)
        self.creer_lieu(nom='C', parking=True, vegetarien=True)
        self.creer_lieu(nom='Caché', vue_mer=True, ambiance_romantique=True, statut='EN_ATTENTE')
        ListeFavoris.objects.create(user=self.visiteur).lieux.add(aime)
        resultat = ia_gouts.recommander(self.visiteur)
        self.assertEqual(resultat['lieux'][0], proche)
        self.assertNotIn(aime, resultat['lieux'])
        self.assertNotIn('Caché', [l.nom for l in resultat['lieux']])

    def test_sans_scikit_learn_les_pages_restent_accessibles(self):
        self.client.force_login(self.visiteur)
        with mock.patch.object(ia_gouts, 'recommander', side_effect=ia_gouts.IAIndisponible), \
                mock.patch.object(ia_gouts, 'analyser_texte', side_effect=ia_gouts.IAIndisponible):
            self.assertEqual(self.client.get(reverse('spots:home')).status_code, 200)
            self.assertContains(self.client.get(reverse('users:recommandations')), 'momentanément indisponibles')
            self.client.post(reverse('users:recommandations'), {'description_libre': 'la mer'})
        self.assertFalse(Preference.objects.get(user=self.visiteur).profil_ia)
