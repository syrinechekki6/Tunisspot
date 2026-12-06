from datetime import timedelta

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.forms import EvenementForm, OffrePromotionForm
from events.models import Billet, Evenement, OffrePromotion, Partenaire, ReservationBillet, StatistiqueFiche
from events.services import (
    compute_event_engagement_score,
    get_events_and_offers_analytics,
    send_j_minus_1_reminders,
    sync_expired_offres,
    valider_et_appliquer_code_promo,
)
from spots.models import Categorie, Lieu, Quartier
from users.models import Notification, Utilisateur


class EventsMetiersTests(TestCase):
    def setUp(self):
        self.cat = Categorie.objects.create(libelle='Culture & Concerts')
        self.quartier = Quartier.objects.create(nom='Carthage')
        self.lieu = Lieu.objects.create(
            nom='Amphithéâtre Carthage',
            categorie=self.cat,
            quartier=self.quartier,
            adresse='Carthage',
            statut='ACTIF',
        )
        self.user = Utilisateur.objects.create_user(
            username='org_ev',
            email='org@tunisspot.tn',
            password='password123',
            nom='Organisateur Tunis',
            role='PROPRIETAIRE',
        )
        self.participant = Utilisateur.objects.create_user(
            username='vis_ev',
            email='vis@tunisspot.tn',
            password='password123',
            nom='Amine',
            role='VISITEUR',
        )
        self.now = timezone.now()
        self.ev1 = Evenement.objects.create(
            lieu=self.lieu,
            titre='Jazz sous les Étoiles',
            description='Concert jazz acoustique.',
            date_debut=self.now + timedelta(hours=12),
            date_fin=self.now + timedelta(hours=15),
            prix=40.0,
            capacite_max=10,
            categorie='Concert & Musique',
            cree_par=self.user,
            est_populaire=True,
        )
        self.ev2 = Evenement.objects.create(
            lieu=self.lieu,
            titre='Atelier Céramique Gratuit',
            description='Découverte artisanale.',
            date_debut=self.now + timedelta(days=4),
            date_fin=self.now + timedelta(days=4, hours=3),
            prix=0.0,
            capacite_max=20,
            categorie='Art & Exposition',
            cree_par=self.user,
            est_populaire=False,
        )

    def test_sync_expired_offres_and_promo_code_calculation(self):
        today = timezone.localdate()
        expired = OffrePromotion.objects.create(
            lieu=self.lieu,
            titre='Ancienne Offre',
            description='Expirée',
            code_promo='OLD10',
            reduction_pourcentage=10,
            date_debut=today - timedelta(days=10),
            date_fin=today - timedelta(days=1),
            est_active=True,
        )
        active = OffrePromotion.objects.create(
            lieu=self.lieu,
            titre='Promo Jazz',
            description='25% de réduction',
            code_promo='JAZZ25',
            reduction_pourcentage=25,
            date_debut=today - timedelta(days=1),
            date_fin=today + timedelta(days=2),
            est_active=True,
        )
        updated = sync_expired_offres()
        self.assertEqual(updated, 1)
        expired.refresh_from_db()
        self.assertFalse(expired.est_active)
        self.assertTrue(active.expire_bientot)

        res_ok = valider_et_appliquer_code_promo(self.lieu, ' jazz25 ', 40.0, quantite=2)
        self.assertTrue(res_ok['ok'])
        self.assertEqual(res_ok['prix_initial'], 80.0)
        self.assertEqual(res_ok['prix_final'], 60.0)
        self.assertEqual(res_ok['economie'], 20.0)

        res_bad = valider_et_appliquer_code_promo(self.lieu, 'OLD10', 40.0)
        self.assertFalse(res_bad['ok'])

    def test_event_overlap_validation_blocks_conflicting_slot(self):
        form = EvenementForm(data={
            'lieu': self.lieu.id,
            'titre': 'Autre Concert Conflit',
            'description': 'Chevauche Jazz sous les Étoiles',
            'date_debut': (self.now + timedelta(hours=13)).strftime('%Y-%m-%dT%H:%M'),
            'date_fin': (self.now + timedelta(hours=16)).strftime('%Y-%m-%dT%H:%M'),
            'image': 'https://example.com/ev.jpg',
            'prix': 25,
            'capacite_max': 50,
            'categorie': 'Concert & Musique',
            'theme_billet': 'ROYAL_GOLD',
            'signature_organisateur': 'data:image/png;base64,iVBORw0KGgo=',
            'signature_nom': 'Org',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('date_debut', form.errors)

    def test_offre_form_validation_dates_and_duplicate_code(self):
        today = timezone.localdate()
        OffrePromotion.objects.create(
            lieu=self.lieu,
            titre='Existante',
            description='Active',
            code_promo='TUNIS20',
            reduction_pourcentage=20,
            date_debut=today,
            date_fin=today + timedelta(days=5),
            est_active=True,
        )
        form = OffrePromotionForm(data={
            'lieu': self.lieu.id,
            'titre': 'Doublon',
            'description': 'Test',
            'code_promo': 'tunis20',
            'reduction_pourcentage': 95,
            'date_debut': (today + timedelta(days=3)).strftime('%Y-%m-%d'),
            'date_fin': today.strftime('%Y-%m-%d'),
            'est_active': True,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('reduction_pourcentage', form.errors)
        self.assertIn('date_fin', form.errors)
        self.assertIn('code_promo', form.errors)

    def test_event_list_search_sort_and_analytics(self):
        StatistiqueFiche.objects.create(
            lieu=self.lieu,
            nombre_vues=100,
            nombre_clics_itineraire=20,
            nombre_ajouts_favoris=10,
            nombre_clics_menu=10,
        )
        Partenaire.objects.create(
            nom=self.lieu.nom,
            contact_nom='Dir',
            email='dir@carthage.tn',
            telephone='71000000',
            type_abonnement='VIP',
        )
        self.assertGreater(compute_event_engagement_score(self.ev1), 50.0)

        resp = self.client.get(reverse('events:event_list'), {
            'q': 'Jazz',
            'filtre': 'a_venir',
            'tri': 'prix_asc',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([e.id for e in resp.context['events']], [self.ev1.id])

        resp_free = self.client.get(reverse('events:event_list'), {'filtre': 'gratuits'})
        self.assertEqual([e.id for e in resp_free.context['events']], [self.ev2.id])

        analytics = get_events_and_offers_analytics()
        self.assertEqual(analytics['total_events'], 2)
        self.assertEqual(analytics['events_a_venir'], 2)

    def test_j_minus_1_reminders_and_presque_complet(self):
        res = ReservationBillet.objects.create(
            evenement=self.ev1,
            utilisateur=self.participant,
            nom_complet='Amine Ben Salah',
            email='amine@tunisspot.tn',
            telephone='+216 20 123 456',
            quantite=8,
            otp_email_code='123456',
            otp_expire_at=self.now + timedelta(minutes=15),
            statut='CONFIRMEE',
        )
        for idx in range(8):
            Billet.objects.create(reservation=res, evenement=self.ev1, nom_detenteur=f'Guest {idx}')

        self.assertTrue(self.ev1.presque_complet)

        result = send_j_minus_1_reminders(evenement=self.ev1)
        self.assertEqual(result['sent_emails'], 1)
        self.assertEqual(result['sent_notifs'], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(Notification.objects.filter(user=self.participant, titre__icontains='Rappel J-1').exists())

        # Second run skips already notified
        result2 = send_j_minus_1_reminders(evenement=self.ev1)
        self.assertEqual(result2['skipped'], 1)
        self.assertEqual(result2['sent_emails'], 0)
