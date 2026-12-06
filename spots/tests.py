import csv
import io
import json
from unittest.mock import patch

from django.core import mail
from django.test import RequestFactory, TestCase
from django.urls import reverse

from spots.models import Avis, AvisVersion, Categorie, Lieu, Photo, Plat, Quartier
from spots.services import (
    detecter_mots_hostiles,
    generate_spots_csv_bytes,
    generate_spots_json_bytes,
    generate_spots_pdf_bytes,
    generate_spots_qr_png_bytes,
    get_local_lan_ip,
    get_spots_qr_connection_info,
    get_spots_qr_target_url,
)
from users.models import Notification, Utilisateur


class SpotCreationEmailTests(TestCase):
    def setUp(self):
        self.categorie = Categorie.objects.create(libelle='Café & Salon de thé')
        self.quartier = Quartier.objects.create(nom='La Marsa')
        self.user = Utilisateur.objects.create_user(
            username='syrine_test',
            email='syrine.test@tunisspot.tn',
            password='password123',
            nom='Syrine Chekki',
            role='VISITEUR',
        )
        self.admin_user = Utilisateur.objects.create_user(
            username='admin_spot_test',
            email='admin.spot@tunisspot.tn',
            password='password123',
            nom='Admin TunisSpot',
            role='ADMIN',
            is_staff=True,
        )

    def _valid_spot_payload(self, nom='Café des Délices'):
        return {
            'nom': nom,
            'categorie': self.categorie.id,
            'quartier': self.quartier.id,
            'adresse': '14 Avenue Habib Bourguiba',
            'latitude': 36.8850,
            'longitude': 10.3300,
            'fourchette_prix': '€€',
            'prix_moyen': 20.0,
            'horaires': '08:00 - 23:00',
            'description': 'Un superbe endroit vue mer.',
        }

    def test_spot_create_sends_confirmation_email_with_user_nom_and_spot_name(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('spots:spot_create'),
            self._valid_spot_payload('Café Sidi Bou'),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        lieu = Lieu.objects.filter(nom='Café Sidi Bou').first()
        self.assertIsNotNone(lieu)
        self.assertEqual(lieu.statut, 'EN_ATTENTE')

        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.subject, "TunisSpot - Confirmation de l'ajout de votre lieu")
        self.assertEqual(sent.to, ['syrine.test@tunisspot.tn'])
        self.assertIn('Syrine Chekki', sent.body)
        self.assertIn('Merci', sent.body)
        self.assertIn('Café Sidi Bou', sent.body)

        html_alternatives = [content for content, mimetype in sent.alternatives if mimetype == 'text/html']
        self.assertEqual(len(html_alternatives), 1)
        html = html_alternatives[0]
        self.assertIn('Syrine Chekki', html)
        self.assertIn('Merci', html)
        self.assertIn('Café Sidi Bou', html)
        self.assertIn('en cours de vérification', html)

    def test_spot_create_by_admin_sends_active_confirmation_email(self):
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse('spots:spot_create'),
            self._valid_spot_payload('Dar El Medina'),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        lieu = Lieu.objects.filter(nom='Dar El Medina').first()
        self.assertIsNotNone(lieu)
        self.assertEqual(lieu.statut, 'ACTIF')

        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.subject, "TunisSpot - Confirmation de l'ajout de votre lieu")
        self.assertEqual(sent.to, ['admin.spot@tunisspot.tn'])
        self.assertIn('Admin TunisSpot', sent.body)
        self.assertIn('Dar El Medina', sent.body)
        html = sent.alternatives[0][0]
        self.assertIn('publié immédiatement', html)

    def test_spot_create_without_user_email_does_not_crash(self):
        no_email_user = Utilisateur.objects.create_user(
            username='sans_email',
            email='',
            password='password123',
            nom='Sans Email',
            role='VISITEUR',
        )
        self.client.force_login(no_email_user)
        response = self.client.post(
            reverse('spots:spot_create'),
            self._valid_spot_payload('Spot Sans Email'),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Lieu.objects.filter(nom='Spot Sans Email').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_spot_create_handles_email_send_failure_gracefully(self):
        self.client.force_login(self.user)
        with patch('spots.services.EmailMultiAlternatives.send', side_effect=RuntimeError('SMTP down')):
            response = self.client.post(
                reverse('spots:spot_create'),
                self._valid_spot_payload('Spot Erreur SMTP'),
                follow=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Lieu.objects.filter(nom='Spot Erreur SMTP').exists())
        self.assertEqual(len(mail.outbox), 0)


class SpotExportTests(TestCase):
    def setUp(self):
        self.cat_cafe = Categorie.objects.create(libelle='Café', icone='fa-coffee')
        self.cat_resto = Categorie.objects.create(libelle='Restaurant', icone='fa-utensils')
        self.quartier = Quartier.objects.create(nom='Sidi Bou Said')

        self.owner_user = Utilisateur.objects.create_user(
            username='owner_export',
            email='owner_export@tunisspot.tn',
            password='password123',
            role='VISITEUR',
        )
        self.admin_user = Utilisateur.objects.create_user(
            username='admin_export',
            email='admin_export@tunisspot.tn',
            password='password123',
            role='ADMIN',
            is_staff=True,
        )

        self.spot_actif_1 = Lieu.objects.create(
            nom='Café des Nattes',
            categorie=self.cat_cafe,
            quartier=self.quartier,
            adresse='Rue Habib Thameur, Sidi Bou Said',
            latitude=36.8705,
            longitude=10.3471,
            telephone='+216 71 740 000',
            site_web='https://cafedesnattes.tn',
            fourchette_prix='€',
            prix_moyen=12.0,
            horaires='07:00 - 00:00',
            description='Café traditionnel mythique avec vue panoramique.',
            statut='ACTIF',
            est_pepite_locale=True,
            terrasse=True,
            vue_mer=True,
        )
        Plat.objects.create(
            lieu=self.spot_actif_1,
            nom='Thé aux pignons',
            prix=8.5,
            categorie_plat='Boisson',
        )

        self.spot_actif_2 = Lieu.objects.create(
            nom='Dar Zarrouk',
            categorie=self.cat_resto,
            quartier=self.quartier,
            adresse='Rue Hédi Zarrouk, Sidi Bou Said',
            latitude=36.8712,
            longitude=10.3490,
            fourchette_prix='€€€',
            prix_moyen=75.0,
            horaires='12:00 - 23:30',
            description='Gastronomie tunisienne face au golfe de Tunis.',
            statut='ACTIF',
        )

        self.spot_en_attente = Lieu.objects.create(
            nom='Spot Secret En Attente',
            categorie=self.cat_cafe,
            quartier=self.quartier,
            adresse='Adresse cachée',
            statut='EN_ATTENTE',
            proprietaire=self.owner_user,
        )

    def test_generate_spots_pdf_bytes_returns_valid_pdf(self):
        pdf_bytes = generate_spots_pdf_bytes([self.spot_actif_1, self.spot_actif_2])
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))

    def test_generate_spots_csv_bytes_contains_utf8_bom_and_spots(self):
        csv_bytes = generate_spots_csv_bytes([self.spot_actif_1, self.spot_actif_2])
        self.assertTrue(csv_bytes.startswith(b'\xef\xbb\xbf'))
        text = csv_bytes.decode('utf-8-sig')
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][1], 'Café des Nattes')
        self.assertIn('Thé aux pignons (8.5 DT)', rows[1][18])
        self.assertEqual(rows[2][1], 'Dar Zarrouk')

    def test_generate_spots_json_bytes_contains_structured_spots(self):
        json_bytes = generate_spots_json_bytes([self.spot_actif_1, self.spot_actif_2])
        payload = json.loads(json_bytes.decode('utf-8'))
        self.assertEqual(payload['total_spots'], 2)
        names = [s['nom'] for s in payload['spots']]
        self.assertEqual(names, ['Café des Nattes', 'Dar Zarrouk'])
        self.assertEqual(payload['spots'][0]['plats'][0]['nom'], 'Thé aux pignons')

    def test_export_spots_endpoint_pdf_default_and_explicit(self):
        for url in (
            reverse('spots:export_spots'),
            f"{reverse('spots:export_spots')}?format=pdf",
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp['Content-Type'], 'application/pdf')
            self.assertIn('attachment; filename="tunisspot_spots.pdf"', resp['Content-Disposition'])
            self.assertTrue(resp.content.startswith(b'%PDF-'))

    def test_export_spots_endpoint_csv_public_excludes_pending(self):
        resp = self.client.get(f"{reverse('spots:export_spots')}?format=csv")
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/csv', resp['Content-Type'])
        self.assertIn('attachment; filename="tunisspot_spots.csv"', resp['Content-Disposition'])
        body = resp.content.decode('utf-8-sig')
        self.assertIn('Café des Nattes', body)
        self.assertIn('Dar Zarrouk', body)
        self.assertNotIn('Spot Secret En Attente', body)

    def test_export_spots_endpoint_json_for_admin_includes_all_spots(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(f"{reverse('spots:export_spots')}?format=json")
        self.assertEqual(resp.status_code, 200)
        self.assertIn('application/json', resp['Content-Type'])
        payload = json.loads(resp.content.decode('utf-8'))
        names = {s['nom'] for s in payload['spots']}
        self.assertEqual(names, {'Café des Nattes', 'Dar Zarrouk', 'Spot Secret En Attente'})

    def test_export_spots_endpoint_includes_owner_pending_spot(self):
        self.client.force_login(self.owner_user)
        resp = self.client.get(f"{reverse('spots:export_spots')}?format=json")
        self.assertEqual(resp.status_code, 200)
        payload = json.loads(resp.content.decode('utf-8'))
        names = {s['nom'] for s in payload['spots']}
        self.assertIn('Spot Secret En Attente', names)
        self.assertEqual(len(names), 3)

    def test_home_and_spot_list_include_both_qr_code_and_export_spot_buttons(self):
        export_url = reverse('spots:export_spots')
        qr_img_url = reverse('spots:spots_qr_image')
        for page_url in (reverse('spots:home'), reverse('spots:spot_list')):
            resp = self.client.get(page_url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'Export Spot')
            self.assertContains(resp, 'exportSpotsModal')
            self.assertContains(resp, export_url)
            self.assertContains(resp, 'QR Code Spots')
            self.assertContains(resp, 'spotsQrModal')
            self.assertContains(resp, qr_img_url)


class SpotQRCodeTests(TestCase):
    def setUp(self):
        self.cat_cafe = Categorie.objects.create(libelle='Café', icone='fa-coffee')
        self.cat_resto = Categorie.objects.create(libelle='Restaurant', icone='fa-utensils')
        self.quartier = Quartier.objects.create(nom='Sidi Bou Said')

        self.spot_actif_1 = Lieu.objects.create(
            nom='Café des Nattes',
            categorie=self.cat_cafe,
            quartier=self.quartier,
            adresse='Rue Habib Thameur, Sidi Bou Said',
            latitude=36.8705,
            longitude=10.3471,
            telephone='+216 71 740 000',
            site_web='https://cafedesnattes.tn',
            fourchette_prix='€',
            prix_moyen=12.0,
            horaires='07:00 - 00:00',
            description='Café traditionnel mythique avec vue panoramique.',
            statut='ACTIF',
            est_pepite_locale=True,
            terrasse=True,
            vue_mer=True,
        )
        Plat.objects.create(
            lieu=self.spot_actif_1,
            nom='Thé aux pignons',
            prix=8.5,
            categorie_plat='Boisson',
        )

        self.spot_actif_2 = Lieu.objects.create(
            nom='Dar Zarrouk',
            categorie=self.cat_resto,
            quartier=self.quartier,
            adresse='Rue Hédi Zarrouk, Sidi Bou Said',
            latitude=36.8712,
            longitude=10.3490,
            fourchette_prix='€€€',
            prix_moyen=75.0,
            horaires='12:00 - 23:30',
            description='Gastronomie tunisienne face au golfe de Tunis.',
            statut='ACTIF',
        )

        self.spot_en_attente = Lieu.objects.create(
            nom='Spot Secret En Attente',
            categorie=self.cat_cafe,
            quartier=self.quartier,
            adresse='Adresse cachée',
            statut='EN_ATTENTE',
        )

    def test_generate_spots_qr_png_bytes_returns_valid_png(self):
        png_bytes = generate_spots_qr_png_bytes('https://demo.lhr.life/spots/catalogue-qr/')
        self.assertTrue(png_bytes.startswith(b'\x89PNG\r\n\x1a\n'))

    def test_spots_qr_image_endpoint_serves_uncached_png(self):
        resp = self.client.get(reverse('spots:spots_qr_image'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'image/png')
        self.assertIn('no-store', resp.get('Cache-Control', ''))
        self.assertTrue(resp.content.startswith(b'\x89PNG\r\n\x1a\n'))

    def test_spots_qr_page_renders_qr_and_active_count(self):
        resp = self.client.get(reverse('spots:spots_qr_page'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'data:image/png;base64,')
        self.assertContains(resp, '2')

    def test_get_spots_qr_target_url_prefers_public_tunnel_over_lan(self):
        rf = RequestFactory()
        req = rf.get('/spots/qr-code/', HTTP_HOST='127.0.0.1:8000')
        with patch('spots.services.get_public_tunnel_url', return_value='https://abc123.app.lhr.life'), \
             patch('spots.services.get_local_lan_ip', return_value='192.168.1.157'):
            info = get_spots_qr_connection_info(req)
        self.assertEqual(info['mode'], 'tunnel')
        self.assertEqual(info['url'], 'https://abc123.app.lhr.life/spots/catalogue-qr/')

    def test_get_spots_qr_target_url_falls_back_to_lan_ip_when_no_tunnel(self):
        rf = RequestFactory()
        req = rf.get('/spots/qr-code/', HTTP_HOST='127.0.0.1:8000')
        with patch('spots.services.get_public_tunnel_url', return_value=''), \
             patch('spots.services.get_local_lan_ip', return_value='192.168.1.157'):
            info = get_spots_qr_connection_info(req)
        self.assertEqual(info['mode'], 'lan')
        self.assertEqual(info['url'], 'http://192.168.1.157:8000/spots/catalogue-qr/')

    def test_get_spots_qr_target_url_uses_public_base_url_when_configured(self):
        rf = RequestFactory()
        req = rf.get('/spots/qr-code/', HTTP_HOST='127.0.0.1:8000')
        with patch.dict('os.environ', {'PUBLIC_BASE_URL': 'https://tunisspot.example.com/'}):
            url = get_spots_qr_target_url(req)
        self.assertEqual(url, 'https://tunisspot.example.com/spots/catalogue-qr/')

    def test_spots_qr_catalogue_lists_all_active_spots_with_full_details(self):
        resp = self.client.get(reverse('spots:spots_qr_catalogue'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Café des Nattes')
        self.assertContains(resp, 'Rue Habib Thameur, Sidi Bou Said')
        self.assertContains(resp, '+216 71 740 000')
        self.assertContains(resp, 'https://cafedesnattes.tn')
        self.assertContains(resp, '07:00 - 00:00')
        self.assertContains(resp, 'Thé aux pignons')
        self.assertContains(resp, 'Dar Zarrouk')
        self.assertNotContains(resp, 'Spot Secret En Attente')

    def test_spots_qr_catalogue_displays_only_approved_reviews_and_photos(self):
        reviewer = Utilisateur.objects.create_user(
            username='qr_reviewer',
            email='qr_rev@tunisspot.tn',
            password='password123',
        )
        Avis.objects.create(
            lieu=self.spot_actif_1,
            user=reviewer,
            note=5,
            commentaire='Vue exceptionnelle sur Sidi Bou Saïd.',
            statut_moderation='APPROUVE',
        )
        Avis.objects.create(
            lieu=self.spot_actif_1,
            user=reviewer,
            note=1,
            commentaire='Avis caché en attente.',
            statut_moderation='EN_ATTENTE',
        )
        Photo.objects.create(
            lieu=self.spot_actif_1,
            user=reviewer,
            url='https://example.com/approved.jpg',
            legende='Terrasse approuvée',
            statut_moderation='APPROUVE',
        )
        Photo.objects.create(
            lieu=self.spot_actif_1,
            user=reviewer,
            url='https://example.com/pending.jpg',
            legende='Photo en attente',
            statut_moderation='EN_ATTENTE',
        )

        resp = self.client.get(reverse('spots:spots_qr_catalogue'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Vue exceptionnelle sur Sidi Bou Saïd.')
        self.assertNotContains(resp, 'Avis caché en attente.')
        self.assertContains(resp, 'https://example.com/approved.jpg')
        self.assertNotContains(resp, 'https://example.com/pending.jpg')

    def test_get_local_lan_ip_prefers_primary_lan_subnet_on_offline_fallback(self):
        with patch('spots.services.socket.socket') as mock_sock, \
             patch('spots.services.socket.gethostname', return_value='TEST-PC'), \
             patch(
                 'spots.services.socket.gethostbyname_ex',
                 return_value=('TEST-PC', [], ['127.0.0.1', '192.168.146.1', '192.168.1.157']),
             ):
            mock_sock.return_value.connect.side_effect = OSError('offline')
            ip = get_local_lan_ip()
        self.assertEqual(ip, '192.168.1.157')


class GuidePratiqueTests(TestCase):
    def test_navigation_contains_guide_pratique_link(self):
        resp = self.client.get(reverse('spots:home'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, reverse('spots:guide_pratique'))
        self.assertContains(resp, '🧭 Guide Pratique')

    def test_guide_pratique_page_renders_all_five_sections(self):
        resp = self.client.get(reverse('spots:guide_pratique'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Les numéros d'urgence")
        self.assertContains(resp, 'Les usages locaux à Tunis')
        self.assertContains(resp, 'Les arnaques à éviter')
        self.assertContains(resp, 'Les phrases utiles en arabe')
        self.assertContains(resp, 'Les pharmacies de garde')
        self.assertContains(resp, '197')
        self.assertContains(resp, '190')
        self.assertContains(resp, '198')
        self.assertContains(resp, '193')


class AvisHostileWordsAndLowRatingNotificationTests(TestCase):
    def setUp(self):
        self.categorie = Categorie.objects.create(libelle='Restaurant')
        self.quartier = Quartier.objects.create(nom='La Marsa')
        self.visiteur = Utilisateur.objects.create_user(
            username='visiteur_avis',
            email='visiteur_avis@tunisspot.tn',
            password='password123',
            role='VISITEUR',
            points=50,
        )
        self.owner = Utilisateur.objects.create_user(
            username='owner_avis',
            email='owner_avis@tunisspot.tn',
            password='password123',
            role='PROPRIETAIRE',
        )
        self.admin_user = Utilisateur.objects.create_user(
            username='admin_avis',
            email='admin_avis@tunisspot.tn',
            password='password123',
            role='ADMIN',
            is_staff=True,
        )
        self.moderator = Utilisateur.objects.create_user(
            username='modo_avis',
            email='modo_avis@tunisspot.tn',
            password='password123',
            role='MODERATEUR',
        )
        self.lieu = Lieu.objects.create(
            nom='Dar Marsa',
            categorie=self.categorie,
            quartier=self.quartier,
            adresse='Corniche de La Marsa',
            statut='ACTIF',
            proprietaire=self.owner,
        )

    def _avis_payload(self, note=5, commentaire='Excellent accueil et cuisine.'):
        return {
            'note': note,
            'note_qualite': note,
            'note_service': note,
            'note_prix': note,
            'note_ambiance': note,
            'commentaire': commentaire,
        }

    def test_detecter_mots_hostiles_case_insensitive_whole_words_only(self):
        for mot in ('bhim', 'BHIM', 'Kalb', 'DeBiLe', 'vache', 'STUPID'):
            self.assertEqual(detecter_mots_hostiles(f'Service vraiment {mot}!'), [mot.lower()])

        self.assertEqual(detecter_mots_hostiles('bhim et STUPID'), ['bhim', 'stupid'])

        # Aucun faux positif sur les parties d'autres mots
        safe_phrases = [
            'Quelle cravache magnifique dans la décoration !',
            'Un fromage de vaches ou vacherie artisanale.',
            'Une erreur stupide, sans stupidité ni stupidement.',
            'Encre indebile et commentaires debiles.',
            'Le mot bhima ou kalboun ne doit pas être bloqué.',
        ]
        for phrase in safe_phrases:
            self.assertEqual(detecter_mots_hostiles(phrase), [], msg=f'Faux positif sur: {phrase}')

    def test_avis_create_blocks_hostile_word_and_allows_retry_after_edit(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})

        resp_blocked = self.client.post(
            url,
            self._avis_payload(note=1, commentaire='Le serveur est vraiment BhIm et Stupid.'),
        )
        self.assertEqual(resp_blocked.status_code, 200)
        self.assertEqual(Avis.objects.filter(lieu=self.lieu).count(), 0)
        self.visiteur.refresh_from_db()
        self.assertEqual(self.visiteur.points, 50)
        self.assertEqual(Notification.objects.count(), 0)
        self.assertContains(resp_blocked, 'Oups ! Un petit ajustement est nécessaire')
        self.assertContains(resp_blocked, 'Mots interdits détectés')
        self.assertContains(resp_blocked, 'bhim')
        self.assertContains(resp_blocked, 'stupid')
        self.assertContains(resp_blocked, 'Modifier mon avis')
        # Le commentaire saisi reste présent pour permettre la modification
        self.assertContains(resp_blocked, 'Le serveur est vraiment BhIm et Stupid.')

        # L'utilisateur modifie son commentaire (sans mot hostile) et réessaie
        resp_ok = self.client.post(
            url,
            self._avis_payload(note=4, commentaire='Service un peu lent mais cadre très agréable.'),
            follow=True,
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertEqual(Avis.objects.filter(lieu=self.lieu).count(), 1)
        self.visiteur.refresh_from_db()
        self.assertEqual(self.visiteur.points, 65)

    def test_avis_create_allows_false_positive_substrings(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})
        resp = self.client.post(
            url,
            self._avis_payload(
                note=5,
                commentaire='Décoration avec cravache et fromage de vaches, zéro stupidité.',
            ),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Avis.objects.filter(lieu=self.lieu).count(), 1)

    def test_avis_edit_blocks_hostile_word(self):
        avis = Avis.objects.create(
            lieu=self.lieu,
            user=self.visiteur,
            note=4,
            commentaire='Très bon moment.',
        )
        self.client.force_login(self.visiteur)
        resp = self.client.post(
            reverse('spots:avis_edit', kwargs={'pk': avis.id}),
            self._avis_payload(note=2, commentaire='En fait quel kalb.'),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Oups ! Un petit ajustement est nécessaire')
        self.assertContains(resp, 'Mot interdit détecté')
        self.assertContains(resp, 'kalb')
        avis.refresh_from_db()
        self.assertEqual(avis.commentaire, 'Très bon moment.')
        self.assertEqual(avis.note, 4)

    def test_low_rating_below_2_triggers_site_notifications_for_staff_and_owner(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})

        resp = self.client.post(
            url,
            self._avis_payload(note=1, commentaire='Plats froids et attente interminable.'),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Avis.objects.filter(lieu=self.lieu, note=1).count(), 1)

        # Admin, modérateur et propriétaire reçoivent chacun une notification d'alerte
        for recipient in (self.admin_user, self.moderator, self.owner):
            alert = Notification.objects.filter(
                user=recipient,
                titre__icontains='Avis très faible (1/5)',
            )
            self.assertEqual(alert.count(), 1, msg=f'Notification manquante pour {recipient.username}')
            notif = alert.first()
            self.assertIn(self.lieu.nom, notif.message)
            self.assertIn(self.visiteur.username, notif.message)
            self.assertEqual(notif.lien, f'/spot/{self.lieu.slug}/')
            self.assertFalse(notif.est_lue)

        # Le visiteur reçoit uniquement sa notification de publication (+15 pts)
        self.assertEqual(Notification.objects.filter(user=self.visiteur).count(), 1)
        self.assertEqual(
            Notification.objects.filter(user=self.visiteur, titre__icontains='Avis très faible').count(),
            0,
        )

    def test_rating_equal_or_above_2_does_not_trigger_low_rating_notification(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})

        resp = self.client.post(
            url,
            self._avis_payload(note=2, commentaire='Moyen mais correct.'),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Notification.objects.filter(titre__icontains='Avis très faible').count(), 0)

    def test_avis_edit_lowering_note_below_2_triggers_notification_once(self):
        avis = Avis.objects.create(
            lieu=self.lieu,
            user=self.visiteur,
            note=4,
            commentaire='Bien au début.',
        )
        self.client.force_login(self.visiteur)
        edit_url = reverse('spots:avis_edit', kwargs={'pk': avis.id})

        self.client.post(
            edit_url,
            self._avis_payload(note=1, commentaire='Finalement très déçu.'),
            follow=True,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.admin_user, titre__icontains='Avis très faible').count(),
            1,
        )

        # Une deuxième modification qui reste à 1/5 ne duplique pas l'alerte
        self.client.post(
            edit_url,
            self._avis_payload(note=1, commentaire='Précision supplémentaire sur ma déception.'),
            follow=True,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.admin_user, titre__icontains='Avis très faible').count(),
            1,
        )

    def test_five_star_review_displays_special_pastel_green_notification_once(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})

        resp = self.client.post(
            url,
            self._avis_payload(note=5, commentaire='Un endroit exceptionnel à La Marsa !'),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'bg-emerald-50')
        self.assertContains(resp, 'animate-five-star-fade-in')
        self.assertContains(resp, 'Wow ! 5 étoiles !')
        self.assertContains(resp, 'Votre avis a été publié avec succès !')
        self.assertContains(
            resp,
            'Merci pour votre excellente évaluation ! Votre expérience positive aide les autres utilisateurs à découvrir les meilleurs endroits de Tunisie.',
        )
        self.assertContains(resp, 'Votre contribution compte !')
        self.assertContains(
            resp,
            'Continuez à partager vos bonnes expériences avec la communauté TunisSpot ❤️',
        )

        # Lors d'un rafraîchissement ultérieur, la bannière spéciale ne réapparaît plus
        resp_reload = self.client.get(reverse('spots:spot_detail', kwargs={'slug': self.lieu.slug}))
        self.assertEqual(resp_reload.status_code, 200)
        self.assertNotContains(resp_reload, 'Wow ! 5 étoiles !')

    def test_non_five_star_review_does_not_display_five_star_card(self):
        self.client.force_login(self.visiteur)
        url = reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id})

        resp = self.client.post(
            url,
            self._avis_payload(note=4, commentaire='Très bien mais sans plus.'),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Wow ! 5 étoiles !')

    def test_spot_detail_sorts_reviews_correctly(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        a_old_low = Avis.objects.create(
            lieu=self.lieu,
            user=self.visiteur,
            note=2,
            commentaire='AVIS_OLD_LOW',
            date_publication=now - timedelta(days=3),
        )
        a_mid_high = Avis.objects.create(
            lieu=self.lieu,
            user=self.owner,
            note=5,
            commentaire='AVIS_MID_HIGH_LONG_' + ('x' * 60),
            date_publication=now - timedelta(days=1),
        )
        a_recent_mid = Avis.objects.create(
            lieu=self.lieu,
            user=self.moderator,
            note=3,
            commentaire='AVIS_RECENT_MID',
            date_publication=now,
        )
        # Force distinct score_confiance for deterministic sorting check
        Avis.objects.filter(pk=a_old_low.pk).update(score_confiance=0.6)
        Avis.objects.filter(pk=a_mid_high.pk).update(score_confiance=0.9)
        Avis.objects.filter(pk=a_recent_mid.pk).update(score_confiance=0.5)

        detail_url = reverse('spots:spot_detail', kwargs={'slug': self.lieu.slug})

        # Plus récents (défaut)
        resp_recent = self.client.get(detail_url, {'tri_avis': 'recent'})
        self.assertEqual(
            [a.pk for a in resp_recent.context['avis_list']],
            [a_recent_mid.pk, a_mid_high.pk, a_old_low.pk],
        )

        # Plus anciens
        resp_old = self.client.get(detail_url, {'tri_avis': 'ancien'})
        self.assertEqual(
            [a.pk for a in resp_old.context['avis_list']],
            [a_old_low.pk, a_mid_high.pk, a_recent_mid.pk],
        )

        # Meilleures notes
        resp_desc = self.client.get(detail_url, {'tri_avis': 'note_desc'})
        self.assertEqual(
            [a.pk for a in resp_desc.context['avis_list']],
            [a_mid_high.pk, a_recent_mid.pk, a_old_low.pk],
        )

        # Notes les plus basses
        resp_asc = self.client.get(detail_url, {'tri_avis': 'note_asc'})
        self.assertEqual(
            [a.pk for a in resp_asc.context['avis_list']],
            [a_old_low.pk, a_recent_mid.pk, a_mid_high.pk],
        )

        # Score de confiance
        resp_conf = self.client.get(detail_url, {'tri_avis': 'confiance'})
        self.assertEqual(
            [a.pk for a in resp_conf.context['avis_list']],
            [a_mid_high.pk, a_old_low.pk, a_recent_mid.pk],
        )


class AvisHistoryTests(TestCase):
    def setUp(self):
        self.categorie = Categorie.objects.create(libelle='Café')
        self.quartier = Quartier.objects.create(nom='Sidi Bou Said')
        self.user = Utilisateur.objects.create_user(
            username='sirine_hist',
            email='sirine.hist@tunisspot.tn',
            password='password123',
            nom='Sirine Torkhani',
            role='VISITEUR',
        )
        self.other_user = Utilisateur.objects.create_user(
            username='autre_hist',
            email='autre.hist@tunisspot.tn',
            password='password123',
            role='VISITEUR',
        )
        self.lieu_1 = Lieu.objects.create(
            nom='Café des Nattes',
            categorie=self.categorie,
            quartier=self.quartier,
            adresse='Sidi Bou Said',
            image_principale='https://example.com/nattes.jpg',
            statut='ACTIF',
        )
        self.lieu_2 = Lieu.objects.create(
            nom='Bistro La Marsa',
            categorie=self.categorie,
            quartier=self.quartier,
            adresse='La Marsa',
            image_principale='https://example.com/bistro.jpg',
            statut='ACTIF',
        )

    def test_avis_history_requires_login_and_shows_link_in_navbar_when_authenticated(self):
        history_url = reverse('spots:avis_history')
        resp_anon = self.client.get(history_url)
        self.assertEqual(resp_anon.status_code, 302)
        self.assertIn('/users/login/', resp_anon.url)

        self.client.force_login(self.user)
        resp_home = self.client.get(reverse('spots:home'))
        self.assertEqual(resp_home.status_code, 200)
        self.assertContains(resp_home, history_url)
        self.assertContains(resp_home, 'Historique des avis')

    def test_avis_history_displays_only_user_reviews_with_cards_and_stats(self):
        Avis.objects.create(
            lieu=self.lieu_1,
            user=self.user,
            note=5,
            commentaire='Vue sublime et thé aux pignons délicieux.',
            statut_moderation='APPROUVE',
        )
        Avis.objects.create(
            lieu=self.lieu_2,
            user=self.user,
            note=3,
            commentaire='Ambiance sympa mais un peu bruyant.',
            statut_moderation='EN_ATTENTE',
        )
        Avis.objects.create(
            lieu=self.lieu_1,
            user=self.other_user,
            note=1,
            commentaire='AVIS_AUTRE_UTILISATEUR_NE_DOIT_PAS_APPARAITRE',
            statut_moderation='APPROUVE',
        )

        self.client.force_login(self.user)
        resp = self.client.get(reverse('spots:avis_history'))
        self.assertEqual(resp.status_code, 200)

        # Stats globales : 2 avis, moyenne 4.0, 1 avis 5 étoiles
        self.assertEqual(resp.context['total_avis'], 2)
        self.assertEqual(resp.context['note_moyenne'], 4.0)
        self.assertEqual(resp.context['total_cinq_etoiles'], 1)

        # Cartes attendues
        self.assertContains(resp, 'https://example.com/nattes.jpg')
        self.assertContains(resp, 'Café des Nattes')
        self.assertContains(resp, 'Vue sublime et thé aux pignons délicieux.')
        self.assertContains(resp, 'Approuvé')
        self.assertContains(resp, 'https://example.com/bistro.jpg')
        self.assertContains(resp, 'Bistro La Marsa')
        self.assertContains(resp, 'En attente')
        self.assertNotContains(resp, 'AVIS_AUTRE_UTILISATEUR_NE_DOIT_PAS_APPARAITRE')

    def test_avis_history_filters_by_note_and_search_by_establishment_name(self):
        Avis.objects.create(
            lieu=self.lieu_1,
            user=self.user,
            note=5,
            commentaire='Parfait 5 étoiles',
        )
        Avis.objects.create(
            lieu=self.lieu_2,
            user=self.user,
            note=2,
            commentaire='Décevant 2 étoiles',
        )

        self.client.force_login(self.user)
        history_url = reverse('spots:avis_history')

        resp_note = self.client.get(history_url, {'note': '5'})
        self.assertContains(resp_note, 'Parfait 5 étoiles')
        self.assertNotContains(resp_note, 'Décevant 2 étoiles')
        # Les stats en haut restent calculées sur tous les avis de l'utilisateur
        self.assertEqual(resp_note.context['total_avis'], 2)

        resp_search = self.client.get(history_url, {'q': 'Marsa'})
        self.assertContains(resp_search, 'Décevant 2 étoiles')
        self.assertNotContains(resp_search, 'Parfait 5 étoiles')

    def test_avis_history_pagination(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        for idx in range(1, 9):
            Avis.objects.create(
                lieu=self.lieu_1,
                user=self.user,
                note=5 if idx % 2 == 0 else 4,
                commentaire=f'COMMENTAIRE_PAGINE_{idx}',
                date_publication=now - timedelta(minutes=idx),
            )

        self.client.force_login(self.user)
        history_url = reverse('spots:avis_history')

        resp_p1 = self.client.get(history_url)
        self.assertEqual(resp_p1.status_code, 200)
        self.assertEqual(len(resp_p1.context['avis_list']), 6)
        self.assertTrue(resp_p1.context['page_obj'].has_next())
        self.assertContains(resp_p1, 'COMMENTAIRE_PAGINE_1')
        self.assertNotContains(resp_p1, 'COMMENTAIRE_PAGINE_8')

        resp_p2 = self.client.get(history_url, {'page': 2})
        self.assertEqual(resp_p2.status_code, 200)
        self.assertEqual(len(resp_p2.context['avis_list']), 2)
        self.assertContains(resp_p2, 'COMMENTAIRE_PAGINE_7')
        self.assertContains(resp_p2, 'COMMENTAIRE_PAGINE_8')

    def test_avis_edit_creates_version_history_and_edit_delete_return_to_history(self):
        avis = Avis.objects.create(
            lieu=self.lieu_1,
            user=self.user,
            note=3,
            commentaire='Première version du commentaire.',
        )
        self.client.force_login(self.user)
        history_url = reverse('spots:avis_history')

        # Première modification depuis l'historique -> v1 archivée
        resp_edit_1 = self.client.post(
            f"{reverse('spots:avis_edit', kwargs={'pk': avis.id})}?next={history_url}",
            {
                'note': 4,
                'note_qualite': 4,
                'note_service': 4,
                'note_prix': 4,
                'note_ambiance': 4,
                'commentaire': 'Deuxième version améliorée.',
                'next': history_url,
            },
            follow=True,
        )
        self.assertEqual(resp_edit_1.status_code, 200)
        self.assertEqual(resp_edit_1.redirect_chain[-1][0], history_url)

        # Deuxième modification -> v2 archivée
        self.client.post(
            f"{reverse('spots:avis_edit', kwargs={'pk': avis.id})}?next={history_url}",
            {
                'note': 5,
                'note_qualite': 5,
                'note_service': 5,
                'note_prix': 5,
                'note_ambiance': 5,
                'commentaire': 'Troisième version finale.',
                'next': history_url,
            },
        )

        versions = list(AvisVersion.objects.filter(avis=avis).order_by('numero_version'))
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[0].numero_version, 1)
        self.assertEqual(versions[0].note, 3)
        self.assertEqual(versions[0].commentaire, 'Première version du commentaire.')
        self.assertEqual(versions[1].numero_version, 2)
        self.assertEqual(versions[1].note, 4)
        self.assertEqual(versions[1].commentaire, 'Deuxième version améliorée.')

        resp_hist = self.client.get(history_url)
        self.assertContains(resp_hist, 'Anciennes versions (2)')
        self.assertContains(resp_hist, 'Première version du commentaire.')
        self.assertContains(resp_hist, 'Deuxième version améliorée.')
        self.assertContains(resp_hist, 'Troisième version finale.')

        # Suppression depuis l'historique -> redirige vers l'historique
        resp_del = self.client.post(
            f"{reverse('spots:avis_delete', kwargs={'pk': avis.id})}?next={history_url}",
            {'next': history_url},
            follow=True,
        )
        self.assertEqual(resp_del.status_code, 200)
        self.assertEqual(resp_del.redirect_chain[-1][0], history_url)
        self.assertFalse(Avis.objects.filter(pk=avis.id).exists())


class Module2And3MetiersTests(TestCase):
    def setUp(self):
        self.cat = Categorie.objects.create(libelle='Restaurant Gastronomique')
        self.quartier = Quartier.objects.create(nom='Sidi Bou Said')
        self.owner = Utilisateur.objects.create_user(
            username='owner_m23',
            email='owner.m23@tunisspot.tn',
            password='password123',
            role='PROPRIETAIRE',
        )
        self.guide = Utilisateur.objects.create_user(
            username='guide_m23',
            email='guide.m23@tunisspot.tn',
            password='password123',
            role='RESIDENT',
            est_guide_local=True,
        )
        self.visiteur = Utilisateur.objects.create_user(
            username='vis_m23',
            email='vis.m23@tunisspot.tn',
            password='password123',
            role='VISITEUR',
        )
        self.lieu = Lieu.objects.create(
            nom='Dar Zarrouk',
            categorie=self.cat,
            quartier=self.quartier,
            adresse='Rue Hédi Zarrouk',
            latitude=36.8700,
            longitude=10.3450,
            horaires='08:00 - 23:00',
            telephone='+216 71 740 591',
            description='Magnifique restaurant gastronomique face au golfe de Tunis.',
            statut='ACTIF',
            proprietaire=self.owner,
        )

    def test_menu_sync_budget_and_menu_search_sort(self):
        self.client.force_login(self.owner)
        self.client.post(reverse('spots:plat_create', kwargs={'lieu_id': self.lieu.id}), {
            'nom': 'Couscous Royal',
            'categorie_plat': 'Plat principal',
            'prix': 45.0,
            'description': 'Couscous au mérou',
            'est_populaire': True,
        }, follow=True)
        self.client.post(reverse('spots:plat_create', kwargs={'lieu_id': self.lieu.id}), {
            'nom': 'Brik à l\'oeuf',
            'categorie_plat': 'Entrée',
            'prix': 12.0,
            'description': 'Croustillant',
            'est_populaire': False,
        }, follow=True)
        self.lieu.refresh_from_db()
        self.assertEqual(self.lieu.prix_moyen, 28.5)
        self.assertEqual(self.lieu.fourchette_prix, '€€')

        resp = self.client.get(reverse('spots:spot_menu', kwargs={'slug': self.lieu.slug}), {
            'q_plat': 'Couscous',
            'populaire': '1',
            'tri_plat': 'prix_desc',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Couscous Royal')
        self.assertNotContains(resp, 'Brik')

    def test_avis_anti_duplicate_coherence_and_signalement_quarantine(self):
        from spots.forms import AvisForm

        # Inconsistent global note vs sub-notes is rejected
        bad_form = AvisForm(data={
            'note': 5,
            'note_qualite': 1,
            'note_service': 1,
            'note_prix': 1,
            'note_ambiance': 1,
            'commentaire': 'Note totalement incohérente.',
        })
        self.assertFalse(bad_form.is_valid())
        self.assertIn('note', bad_form.errors)

        # First review succeeds, second review by same user redirects to edit
        self.client.force_login(self.visiteur)
        self.client.post(reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id}), {
            'note': 4,
            'note_qualite': 4,
            'note_service': 4,
            'note_prix': 4,
            'note_ambiance': 4,
            'commentaire': 'Très bel endroit pour déjeuner.',
        })
        avis = Avis.objects.get(lieu=self.lieu, user=self.visiteur)
        resp_dup = self.client.get(reverse('spots:avis_create', kwargs={'lieu_id': self.lieu.id}))
        self.assertEqual(resp_dup.status_code, 302)
        self.assertIn(reverse('spots:avis_edit', kwargs={'pk': avis.pk}), resp_dup.url)

        # 3 signalements trigger automatic quarantine
        for idx in range(3):
            self.client.post(
                f"{reverse('spots:signalement_create', kwargs={'lieu_id': self.lieu.id})}?avis_id={avis.id}",
                {'motif': 'SPAM_AVIS', 'description': f'Signalement #{idx + 1}', 'avis_id': avis.id},
            )
        avis.refresh_from_db()
        self.assertEqual(avis.nombre_signalements, 3)
        self.assertEqual(avis.statut_moderation, 'EN_ATTENTE')

    def test_photo_smart_moderation_owner_vs_visitor(self):
        self.client.force_login(self.visiteur)
        self.client.post(reverse('spots:photo_create', kwargs={'lieu_id': self.lieu.id}), {
            'url': 'https://images.unsplash.com/photo-1544025162-d76694265947',
            'legende': 'Vue visiteur',
        })
        photo_vis = Photo.objects.get(user=self.visiteur, lieu=self.lieu)
        self.assertEqual(photo_vis.statut_moderation, 'EN_ATTENTE')

        self.client.force_login(self.guide)
        self.client.post(reverse('spots:photo_create', kwargs={'lieu_id': self.lieu.id}), {
            'url': 'https://images.unsplash.com/photo-1555396273-367ea4eb4db5',
            'legende': 'Vue guide local',
        })
        photo_guide = Photo.objects.get(user=self.guide, lieu=self.lieu)
        self.assertEqual(photo_guide.statut_moderation, 'APPROUVE')

    def test_duplicate_lieu_opening_hours_completeness_and_claim_workflow(self):
        from datetime import datetime
        from spots.forms import LieuForm
        from spots.models import Revendication
        from spots.services import compute_lieu_completeness, evaluate_lieu_opening_status

        # Duplicate detection
        dup_form = LieuForm(data={
            'nom': 'dar zarrouk',
            'categorie': self.cat.id,
            'quartier': self.quartier.id,
            'adresse': 'Autre rue',
            'latitude': 36.8701,
            'longitude': 10.3451,
            'fourchette_prix': '€€',
            'prix_moyen': 25.0,
            'horaires': '08:00 - 23:00',
        })
        self.assertFalse(dup_form.is_valid())
        self.assertIn('nom', dup_form.errors)

        # Real-time opening hours parser
        open_res = evaluate_lieu_opening_status('08:00 - 23:00', now_dt=datetime(2026, 6, 10, 14, 0))
        self.assertTrue(open_res['is_open'])
        self.assertEqual(open_res['code'], 'OPEN')

        soon_res = evaluate_lieu_opening_status('08:00 - 23:00', now_dt=datetime(2026, 6, 10, 22, 45))
        self.assertTrue(soon_res['is_open'])
        self.assertTrue(soon_res['closing_soon'])

        closed_res = evaluate_lieu_opening_status('08:00 - 23:00', now_dt=datetime(2026, 6, 10, 2, 0))
        self.assertFalse(closed_res['is_open'])

        # Completeness score
        comp = compute_lieu_completeness(self.lieu)
        self.assertEqual(comp['score'], 60)

        # Competing claims: validating one rejects the other automatically
        admin_user = Utilisateur.objects.create_user(
            username='admin_m23',
            email='admin.m23@tunisspot.tn',
            password='password123',
            role='ADMIN',
            is_staff=True,
        )
        rev1 = Revendication.objects.create(lieu=self.lieu, user=self.guide, justificatif='Gérant 1', telephone_contact='20111222')
        rev2 = Revendication.objects.create(lieu=self.lieu, user=self.visiteur, justificatif='Gérant 2', telephone_contact='20333444')
        self.client.force_login(admin_user)
        self.client.post(reverse('dashboard:traiter_revendication', kwargs={'rev_id': rev1.id, 'action': 'valider'}))
        rev1.refresh_from_db()
        rev2.refresh_from_db()
        self.lieu.refresh_from_db()
        self.assertEqual(rev1.statut, 'APPROUVEE')
        self.assertEqual(rev2.statut, 'REJETEE')
        self.assertEqual(self.lieu.proprietaire, self.guide)

    def test_spot_list_gps_distance_and_catalogue_stats(self):
        resp = self.client.get(reverse('spots:spot_list'), {
            'lat': '36.8700',
            'lng': '10.3450',
            'tri': 'proximite',
            'ouvert': '1',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['catalogue_stats']['total'], 1)





