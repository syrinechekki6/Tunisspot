import csv
import io
import json
from unittest.mock import patch

from django.core import mail
from django.test import RequestFactory, TestCase
from django.urls import reverse

from spots.models import Avis, Categorie, Lieu, Photo, Plat, Quartier
from spots.services import (
    generate_spots_csv_bytes,
    generate_spots_json_bytes,
    generate_spots_pdf_bytes,
    generate_spots_qr_png_bytes,
    get_local_lan_ip,
    get_spots_qr_connection_info,
    get_spots_qr_target_url,
)
from users.models import Utilisateur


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

