import atexit
import base64
import csv
import io
import json
import logging
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import qrcode
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

logger = logging.getLogger(__name__)


AMENITY_FIELDS = (
    ('wifi', 'Wi-Fi'),
    ('terrasse', 'Terrasse'),
    ('vue_mer', 'Vue mer'),
    ('parking', 'Parking'),
    ('acces_pmr', 'Accès PMR'),
    ('climatisation', 'Climatisation'),
    ('ambiance_romantique', 'Romantique'),
    ('ambiance_famille', 'Famille'),
    ('ambiance_amis', 'Entre amis'),
    ('halal', '100% Halal'),
    ('vegetarien', 'Options végétariennes'),
)


def get_spot_amenities_labels(spot) -> list[str]:
    """Retourne la liste des équipements et ambiances actifs pour un spot."""
    return [label for field, label in AMENITY_FIELDS if getattr(spot, field, False)]


def _spot_to_export_dict(spot) -> dict:
    """Sérialise un spot et ses relations associées dans un dictionnaire uniforme."""
    plats = [
        {
            'nom': p.nom,
            'categorie_plat': p.categorie_plat,
            'prix': p.prix,
            'est_populaire': p.est_populaire,
            'description': p.description or '',
        }
        for p in spot.plats.all()
    ]
    transports = [
        {
            'station': d.station.nom,
            'type': d.station.type,
            'distance_metres': d.distance_metres,
            'temps_marche_minutes': d.temps_marche_minutes,
        }
        for d in spot.dessertes.all()
    ]
    offres = [
        {
            'titre': o.titre,
            'reduction_pourcentage': o.reduction_pourcentage,
            'code_promo': o.code_promo or '',
            'description': o.description or '',
        }
        for o in getattr(spot, 'offres_actives', [])
    ]
    return {
        'id': spot.id,
        'nom': spot.nom,
        'slug': spot.slug,
        'categorie': spot.categorie.libelle if spot.categorie else '',
        'quartier': spot.quartier.nom if spot.quartier else 'Grand Tunis',
        'adresse': spot.adresse,
        'latitude': spot.latitude,
        'longitude': spot.longitude,
        'telephone': spot.telephone or '',
        'site_web': spot.site_web or '',
        'fourchette_prix': spot.fourchette_prix,
        'prix_moyen': spot.prix_moyen,
        'horaires': spot.horaires,
        'note_moyenne': spot.note_moyenne,
        'nombre_avis': spot.nombre_avis,
        'est_pepite_locale': spot.est_pepite_locale,
        'affluence': spot.get_indice_foule_display(),
        'statut': spot.get_statut_display(),
        'equipements': get_spot_amenities_labels(spot),
        'description': spot.description or '',
        'plats': plats,
        'transports': transports,
        'offres_actives': offres,
    }


def generate_spots_csv_bytes(spots) -> bytes:
    """Génère un export CSV (UTF-8 BOM) de tous les spots fournis."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'ID',
        'Nom',
        'Catégorie',
        'Quartier',
        'Adresse',
        'Téléphone',
        'Site Web',
        'Fourchette Prix',
        'Prix Moyen (DT)',
        'Horaires',
        'Note Moyenne',
        'Nombre Avis',
        'Pépite Locale',
        'Affluence',
        'Statut',
        'Latitude',
        'Longitude',
        'Équipements',
        'Menu / Plats',
        'Transports',
        'Description',
    ])

    for spot in spots:
        data = _spot_to_export_dict(spot)
        plats_str = ' | '.join(
            f"{p['nom']} ({p['prix']} DT)" for p in data['plats']
        )
        transports_str = ' | '.join(
            f"{t['station']} ({t['type']}, {t['distance_metres']}m)" for t in data['transports']
        )
        writer.writerow([
            data['id'],
            data['nom'],
            data['categorie'],
            data['quartier'],
            data['adresse'],
            data['telephone'],
            data['site_web'],
            data['fourchette_prix'],
            data['prix_moyen'],
            data['horaires'],
            data['note_moyenne'],
            data['nombre_avis'],
            'Oui' if data['est_pepite_locale'] else 'Non',
            data['affluence'],
            data['statut'],
            data['latitude'],
            data['longitude'],
            ', '.join(data['equipements']),
            plats_str,
            transports_str,
            data['description'],
        ])

    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def generate_spots_json_bytes(spots) -> bytes:
    """Génère un export JSON structuré de tous les spots fournis."""
    items = [_spot_to_export_dict(spot) for spot in spots]
    payload = {
        'exported_at': timezone.now().isoformat(),
        'total_spots': len(items),
        'spots': items,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')


def _register_export_fonts() -> tuple[str, str]:
    """Enregistre des polices TTF propres si disponibles, sinon repli sur Helvetica."""
    arial_reg = r'C:\Windows\Fonts\arial.ttf'
    arial_bold = r'C:\Windows\Fonts\arialbd.ttf'
    try:
        if os.path.exists(arial_reg) and os.path.exists(arial_bold):
            if 'TunisSpotSans' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('TunisSpotSans', arial_reg))
            if 'TunisSpotSans-Bold' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('TunisSpotSans-Bold', arial_bold))
            return 'TunisSpotSans', 'TunisSpotSans-Bold'
    except Exception:
        pass
    return 'Helvetica', 'Helvetica-Bold'


def _pdf_clean(text, font_name: str = 'Helvetica') -> str:
    """Nettoie les caractères spéciaux pour un rendu PDF propre sans glyphes manquants."""
    if text is None:
        return ''
    s = str(text)
    replacements = {
        '✓': 'OK',
        '✔': 'OK',
        '✗': 'X',
        '•': '-',
        '→': '->',
        '★': '*',
        '’': "'",
        '‘': "'",
        '“': '"',
        '”': '"',
        '–': '-',
        '—': '-',
        '…': '...',
        '💎': '[Pepite]',
        '📍': '',
    }
    for old, new in replacements.items():
        s = s.replace(old, new)
    if font_name in ('Helvetica', 'Helvetica-Bold'):
        s = s.encode('cp1252', errors='replace').decode('cp1252')
    else:
        # Remove astral emojis unsupported by standard Arial TTF
        s = ''.join(ch if ord(ch) <= 0xFFFF else '' for ch in s)
    return s.strip()


def generate_spots_pdf_bytes(spots) -> bytes:
    """Génère un catalogue PDF A4 complet listant tous les spots fournis et leurs détails."""
    spots_list = list(spots)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    page_w, page_h = A4
    margin = 36
    content_w = page_w - 2 * margin
    font_reg, font_bold = _register_export_fonts()

    ink = colors.HexColor('#0F172A')
    muted = colors.HexColor('#475569')
    teal = colors.HexColor('#0D9488')
    teal_soft = colors.HexColor('#F0FDFA')
    amber = colors.HexColor('#D97706')
    border = colors.HexColor('#CBD5E1')
    card_bg = colors.HexColor('#F8FAFC')

    page_num = 1

    def draw_header(is_first_page: bool) -> float:
        banner_h = 84 if is_first_page else 46
        c.setFillColor(ink)
        c.rect(0, page_h - banner_h, page_w, banner_h, stroke=0, fill=1)
        c.setFillColor(teal)
        c.rect(0, page_h - banner_h, page_w, 4, stroke=0, fill=1)

        c.setFillColor(colors.white)
        if is_first_page:
            c.setFont(font_bold, 18)
            c.drawString(margin, page_h - 34, _pdf_clean('TunisSpot - Export Complet des Spots', font_bold))
            c.setFont(font_reg, 10)
            c.setFillColor(colors.HexColor('#CBD5E1'))
            export_date = timezone.localtime(timezone.now()).strftime('%d/%m/%Y %H:%M')
            c.drawString(
                margin,
                page_h - 54,
                _pdf_clean(f"{len(spots_list)} spot(s) exporte(s) - Genere le {export_date}", font_reg),
            )
            c.drawString(
                margin,
                page_h - 69,
                _pdf_clean('Catalogue complet : adresses, horaires, tarifs, equipements, menus et transports', font_reg),
            )
            return page_h - banner_h - 20
        c.setFont(font_bold, 12)
        c.drawString(margin, page_h - 28, _pdf_clean('TunisSpot - Liste des Spots (suite)', font_bold))
        return page_h - banner_h - 18

    def draw_footer(current_page: int):
        c.setStrokeColor(border)
        c.setLineWidth(0.5)
        c.line(margin, 32, page_w - margin, 32)
        c.setFont(font_reg, 8)
        c.setFillColor(muted)
        c.drawString(margin, 20, _pdf_clean('TunisSpot - Guide de loisirs & bons plans du Grand Tunis', font_reg))
        c.drawRightString(page_w - margin, 20, _pdf_clean(f'Page {current_page}', font_reg))

    def ensure_space(needed_height: float, current_y: float) -> float:
        nonlocal page_num
        if current_y - needed_height < 46:
            draw_footer(page_num)
            c.showPage()
            page_num += 1
            return draw_header(False)
        return current_y

    y = draw_header(True)

    # Récapitulatif par catégorie
    if spots_list:
        cat_counts: dict[str, int] = {}
        for s in spots_list:
            cat_name = s.categorie.libelle if s.categorie else 'Autre'
            cat_counts[cat_name] = cat_counts.get(cat_name, 0) + 1

        summary_line = ' | '.join(f'{cat}: {cnt}' for cat, cnt in sorted(cat_counts.items()))
        summary_lines = simpleSplit(_pdf_clean(summary_line, font_reg), font_reg, 8.5, content_w - 20)
        box_h = 24 + len(summary_lines) * 11
        c.setFillColor(teal_soft)
        c.setStrokeColor(teal)
        c.setLineWidth(0.7)
        c.roundRect(margin, y - box_h, content_w, box_h, 6, stroke=1, fill=1)
        c.setFillColor(teal)
        c.setFont(font_bold, 9)
        c.drawString(margin + 10, y - 14, _pdf_clean('Repartition par categorie', font_bold))
        c.setFillColor(ink)
        c.setFont(font_reg, 8.5)
        sy = y - 26
        for line in summary_lines:
            c.drawString(margin + 10, sy, line)
            sy -= 11
        y -= box_h + 14
    else:
        c.setFont(font_reg, 11)
        c.setFillColor(muted)
        c.drawString(margin, y - 20, _pdf_clean('Aucun spot disponible pour le moment.', font_reg))

    for idx, spot in enumerate(spots_list, start=1):
        data = _spot_to_export_dict(spot)

        detail_lines: list[tuple[str, str, colors.Color]] = []
        loc_line = f"{data['quartier']} - {data['adresse']}"
        detail_lines.append((font_reg, loc_line, muted))

        meta_parts = [
            f"Horaires: {data['horaires']}",
            f"Tarif: {data['fourchette_prix']} (~{data['prix_moyen']} DT)",
            f"Note: {data['note_moyenne']}/5 ({data['nombre_avis']} avis)",
            f"Affluence: {data['affluence']}",
        ]
        if data['statut'] and spot.statut != 'ACTIF':
            meta_parts.append(f"Statut: {data['statut']}")
        detail_lines.append((font_reg, ' | '.join(meta_parts), ink))

        contact_parts = []
        if data['telephone']:
            contact_parts.append(f"Tel: {data['telephone']}")
        if data['site_web']:
            contact_parts.append(f"Web: {data['site_web']}")
        contact_parts.append(f"GPS: {data['latitude']:.4f}, {data['longitude']:.4f}")
        detail_lines.append((font_reg, ' | '.join(contact_parts), muted))

        if data['equipements']:
            detail_lines.append((font_reg, 'Equipements: ' + ', '.join(data['equipements']), teal))

        if data['description']:
            detail_lines.append((font_reg, data['description'], ink))

        if data['plats']:
            plats_txt = ', '.join(f"{p['nom']} ({p['prix']} DT)" for p in data['plats'][:10])
            if len(data['plats']) > 10:
                plats_txt += f" ... (+{len(data['plats']) - 10})"
            detail_lines.append((font_reg, f"Menu ({len(data['plats'])}): {plats_txt}", muted))

        if data['transports']:
            tr_txt = ', '.join(
                f"{t['station']} ({t['type']}, {t['distance_metres']}m)" for t in data['transports'][:5]
            )
            detail_lines.append((font_reg, f"Transports: {tr_txt}", muted))

        wrapped_rows: list[tuple[str, str, colors.Color]] = []
        for f_name, raw_text, col in detail_lines:
            cleaned = _pdf_clean(raw_text, f_name)
            if not cleaned:
                continue
            for line in simpleSplit(cleaned, f_name, 8.5, content_w - 22):
                wrapped_rows.append((f_name, line, col))

        card_h = 30 + len(wrapped_rows) * 11 + 10
        y = ensure_space(card_h + 10, y)

        # Card container
        c.setFillColor(card_bg)
        c.setStrokeColor(border)
        c.setLineWidth(0.7)
        c.roundRect(margin, y - card_h, content_w, card_h, 6, stroke=1, fill=1)

        # Left accent bar
        c.setFillColor(amber if data['est_pepite_locale'] else teal)
        c.rect(margin, y - card_h, 4, card_h, stroke=0, fill=1)

        # Card title
        title_str = f"{idx}. {data['nom']} [{data['categorie']}]"
        if data['est_pepite_locale']:
            title_str += ' - Pepite Locale'
        c.setFillColor(ink)
        c.setFont(font_bold, 10.5)
        c.drawString(margin + 12, y - 18, _pdf_clean(title_str, font_bold)[:95])

        row_y = y - 32
        for f_name, line, col in wrapped_rows:
            c.setFont(f_name, 8.5)
            c.setFillColor(col)
            c.drawString(margin + 12, row_y, line)
            row_y -= 11

        y -= card_h + 10

    draw_footer(page_num)
    c.save()
    return buf.getvalue()

SPOT_CREATION_EMAIL_SUBJECT = "TunisSpot - Confirmation de l'ajout de votre lieu"


def get_user_display_name(user) -> str:
    """Retourne le nom affiché de l'utilisateur pour personnaliser les emails."""
    full_name = user.get_full_name() if hasattr(user, 'get_full_name') else ''
    return (getattr(user, 'nom', None) or full_name or getattr(user, 'username', '') or 'Explorateur').strip()


def _get_spot_from_email() -> str:
    """Utilise l'adresse SMTP configurée avec le nom d'expéditeur TunisSpot."""
    smtp_user = (getattr(settings, 'EMAIL_HOST_USER', '') or '').strip()
    if smtp_user:
        return f"TunisSpot <{smtp_user}>"
    return getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@tunisspot.tn')


def send_spot_creation_confirmation_email(user, lieu) -> dict:
    """
    Envoie automatiquement un email de confirmation à l'adresse email de
    l'utilisateur connecté lors de la création d'un nouveau lieu (Spot).
    """
    recipient = (getattr(user, 'email', '') or '').strip()
    if not recipient:
        msg = "Aucune adresse email n'est associée à votre compte."
        logger.warning(
            "Aucun email associé à l'utilisateur '%s' lors de la création du spot '%s'.",
            getattr(user, 'username', user),
            lieu.nom,
        )
        print(f"[TunisSpot Email] {msg}")
        return {
            'ok': False,
            'recipient': '',
            'mode': None,
            'error': msg,
        }

    user_name = get_user_display_name(user)
    is_active = getattr(lieu, 'statut', '') == 'ACTIF'
    quartier_nom = lieu.quartier.nom if getattr(lieu, 'quartier', None) else ''

    context = {
        'user_name': user_name,
        'spot_name': lieu.nom,
        'spot_adresse': getattr(lieu, 'adresse', ''),
        'spot_quartier': quartier_nom,
        'spot_statut': getattr(lieu, 'statut', 'EN_ATTENTE'),
        'is_active': is_active,
    }

    status_text = (
        "Votre lieu est dès à présent publié et visible sur TunisSpot."
        if is_active
        else "Votre lieu est actuellement en cours de vérification par notre équipe de modération. Dès qu'il sera approuvé, il sera visible par tous les utilisateurs."
    )

    text_body = (
        f"Bonjour {user_name},\n\n"
        f"Merci beaucoup {user_name} pour votre confiance et votre contribution à la communauté TunisSpot !\n\n"
        f"Nous vous confirmons l'ajout de votre nouveau lieu (spot) : \"{lieu.nom}\".\n"
        f"{status_text}\n\n"
        f"L'équipe TunisSpot"
    )

    try:
        html_content = render_to_string('emails/confirmation_ajout.html', context)
        email = EmailMultiAlternatives(
            subject=SPOT_CREATION_EMAIL_SUBJECT,
            body=text_body,
            from_email=_get_spot_from_email(),
            to=[recipient],
        )
        email.attach_alternative(html_content, "text/html")
        sent_count = email.send(fail_silently=False)
        if not sent_count:
            raise RuntimeError("Le backend email n'a envoyé aucun message (sent_count=0).")
        mode = 'smtp' if getattr(settings, 'EMAIL_IS_REAL_SMTP', False) else 'filebased'
        logger.info("Email de confirmation envoyé à %s pour le spot '%s' (mode=%s).", recipient, lieu.nom, mode)
        print(f"[TunisSpot Email] Confirmation envoyée à {recipient} pour '{lieu.nom}' (mode={mode}).")
        return {'ok': True, 'recipient': recipient, 'mode': mode, 'error': None}
    except Exception as exc:
        logger.exception("Erreur lors de l'envoi de l'email de confirmation à %s : %s", recipient, exc)
        print(f"[TunisSpot Email] ERREUR envoi à {recipient} : {exc}")
        return {'ok': False, 'recipient': recipient, 'mode': None, 'error': str(exc)}


# =====================================================================
# QR CODE UNIVERSEL SPOTS + TUNNEL HTTPS AUTOMATIQUE
# =====================================================================

_LOCAL_HOSTNAMES = ('127.0.0.1', 'localhost', '0.0.0.0', '::1')
_LHR_URL_RE = re.compile(r'https://[a-z0-9-]+\.(?:app\.)?lhr\.life\b', re.IGNORECASE)
_TRYCF_URL_RE = re.compile(r'https://[a-z0-9-]+\.trycloudflare\.com\b', re.IGNORECASE)
_PINGGY_URL_RE = re.compile(r'https://[a-z0-9-]+\.[a-z0-9.-]*pinggy\.link\b', re.IGNORECASE)


def _is_test_process() -> bool:
    """Évite de lancer un tunnel réseau externe pendant les suites de tests."""
    return (
        'test' in sys.argv
        or 'pytest' in sys.modules
        or os.environ.get('DJANGO_TEST', '') == '1'
    )


def get_local_lan_ip() -> str:
    """Détecte l'adresse IPv4 locale réelle de la machine sur le réseau Wi-Fi/LAN."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(('8.8.8.8', 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith(('127.', '169.254.')):
            return ip
    except OSError:
        pass
    finally:
        sock.close()

    try:
        _, _, ips = socket.gethostbyname_ex(socket.gethostname())
        candidates = [ip for ip in ips if ip and not ip.startswith(('127.', '169.254.'))]
        for prefix in ('192.168.1.', '192.168.0.', '10.', '172.'):
            for ip in candidates:
                if ip.startswith(prefix):
                    return ip
        if candidates:
            return candidates[0]
    except OSError:
        pass
    return ''


def _drain_stream(stream) -> None:
    """Consomme stdout/stderr du processus tunnel en arrière-plan pour éviter tout blocage."""
    try:
        for _ in iter(stream.readline, ''):
            pass
    except Exception:
        pass


class _PublicTunnelManager:
    """Gère un tunnel HTTPS persistant pour exposer le serveur local à n'importe quel téléphone."""

    def __init__(self):
        self._lock = threading.Lock()
        self._process = None
        self._url = ''
        self._port = None
        self._last_fail_ts = 0.0

    def _is_alive(self) -> bool:
        return self._process is not None and self._process.poll() is None and bool(self._url)

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        proc = self._process
        self._process = None
        self._url = ''
        self._port = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _build_candidates(self, port: int) -> list[tuple[str, list[str], re.Pattern]]:
        candidates = []
        cloudflared_bin = shutil.which('cloudflared')
        if cloudflared_bin:
            candidates.append((
                'cloudflared',
                [cloudflared_bin, 'tunnel', '--url', f'http://127.0.0.1:{port}', '--no-autoupdate'],
                _TRYCF_URL_RE,
            ))

        ssh_bin = shutil.which('ssh')
        if ssh_bin:
            common_ssh = [
                ssh_bin, '-T',
                '-o', 'StrictHostKeyChecking=no',
                '-o', f'UserKnownHostsFile={os.devnull}',
                '-o', 'BatchMode=yes',
                '-o', 'ConnectTimeout=6',
                '-o', 'ServerAliveInterval=30',
                '-o', 'ServerAliveCountMax=3',
                '-o', 'ExitOnForwardFailure=yes',
            ]
            candidates.append((
                'localhost.run',
                common_ssh + ['-R', f'80:127.0.0.1:{port}', 'nokey@localhost.run'],
                _LHR_URL_RE,
            ))
            candidates.append((
                'pinggy.io',
                common_ssh + ['-p', '443', '-R', f'0:127.0.0.1:{port}', 'a.pinggy.io'],
                _PINGGY_URL_RE,
            ))
        return candidates

    def _launch_candidate(self, name: str, cmd: list[str], pattern: re.Pattern, timeout: float):
        creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                creationflags=creation_flags,
            )
        except OSError as exc:
            logger.debug("Impossible de lancer le tunnel %s : %s", name, exc)
            return None, ''

        line_queue: queue.Queue[str | None] = queue.Queue()

        def reader():
            try:
                assert proc.stdout is not None
                for line in iter(proc.stdout.readline, ''):
                    line_queue.put(line)
            except Exception:
                pass
            finally:
                line_queue.put(None)

        threading.Thread(target=reader, daemon=True).start()

        deadline = time.monotonic() + timeout
        found_url = ''
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                line = line_queue.get(timeout=min(0.3, remaining))
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            match = pattern.search(line)
            if match:
                found_url = match.group(0).rstrip('/')
                break

        if found_url and proc.poll() is None:
            def drain_queue_and_stream():
                while not line_queue.empty():
                    try:
                        line_queue.get_nowait()
                    except queue.Empty:
                        break
                if proc.stdout is not None:
                    _drain_stream(proc.stdout)

            threading.Thread(target=drain_queue_and_stream, daemon=True).start()
            return proc, found_url

        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return None, ''

    def get_or_start(self, port: int = 8000, wait_seconds: float = 6.5) -> str:
        with self._lock:
            if self._is_alive() and self._port == port:
                return self._url

            if self._process is not None:
                self._stop_locked()

            if time.monotonic() - self._last_fail_ts < 25.0:
                return ''

            for name, cmd, pattern in self._build_candidates(port):
                proc, url = self._launch_candidate(name, cmd, pattern, wait_seconds)
                if proc and url:
                    self._process = proc
                    self._url = url
                    self._port = port
                    logger.info("Tunnel public QR actif (%s) : %s", name, url)
                    return url

            self._last_fail_ts = time.monotonic()
            return ''


_tunnel_manager = _PublicTunnelManager()
atexit.register(_tunnel_manager.stop)


def get_public_tunnel_url(port: int = 8000) -> str:
    """Retourne l'URL publique du tunnel HTTPS actif (ou tente d'en ouvrir un)."""
    if _is_test_process():
        return ''
    if os.environ.get('DISABLE_AUTO_TUNNEL', '').lower() in ('1', 'true', 'yes'):
        return ''
    return _tunnel_manager.get_or_start(port=port)


def get_active_tunnel_url() -> str:
    """URL du tunnel déjà ouvert, sans jamais en ouvrir un."""
    return _tunnel_manager._url.rstrip('/') if _tunnel_manager._is_alive() else ''


def warm_up_public_tunnel(port: int = 8000) -> str:
    """Pré-initialise le tunnel HTTPS au démarrage de runserver."""
    if _is_test_process():
        return ''
    if (os.environ.get('PUBLIC_BASE_URL', '') or '').strip():
        return ''
    if os.environ.get('DISABLE_AUTO_TUNNEL', '').lower() in ('1', 'true', 'yes'):
        return ''
    url = get_public_tunnel_url(port=port)
    if url:
        print(f"[TunisSpot QR] Tunnel public pret pour scan telephone : {url}/spots/catalogue-qr/")
    return url


def get_spots_qr_connection_info(request) -> dict:
    """
    Construit l'URL cible du QR Code joignable depuis n'importe quel téléphone :
    1. PUBLIC_BASE_URL (si configuré)
    2. Hôte déjà public/LAN de la requête (ex: tunnel ou domaine)
    3. Tunnel HTTPS automatique (4G / Wi-Fi / n'importe quel réseau)
    4. Repli sur l'IP LAN Wi-Fi locale
    """
    catalogue_path = reverse('spots:spots_qr_catalogue')
    public_base = (os.environ.get('PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    if public_base:
        return {'url': f"{public_base}{catalogue_path}", 'mode': 'public_env'}

    raw_url = request.build_absolute_uri(catalogue_path)
    parts = urlsplit(raw_url)
    if parts.hostname not in _LOCAL_HOSTNAMES:
        return {'url': raw_url, 'mode': 'direct'}

    port = parts.port or (443 if parts.scheme == 'https' else 8000)
    tunnel_base = get_public_tunnel_url(port=port)
    if tunnel_base:
        return {'url': f"{tunnel_base.rstrip('/')}{catalogue_path}", 'mode': 'tunnel'}

    lan_ip = get_local_lan_ip()
    if lan_ip:
        netloc = f"{lan_ip}:{parts.port}" if parts.port else lan_ip
        return {
            'url': urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment)),
            'mode': 'lan',
        }

    return {'url': raw_url, 'mode': 'local'}


def get_spots_qr_target_url(request) -> str:
    """Retourne l'URL cible finale encodée dans le QR Code des spots."""
    return get_spots_qr_connection_info(request)['url']


def generate_spots_qr_png_bytes(target_url: str, fill_color: str = '#0F172A', back_color: str = '#FFFFFF') -> bytes:
    """Génère l'image PNG d'un QR Code haute lisibilité pointant vers `target_url`."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color=fill_color, back_color=back_color).convert('RGB')
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def generate_spots_qr_base64(target_url: str) -> str:
    """Retourne le QR Code encodé en Base64 prêt pour l'affichage dans un tag <img>."""
    return base64.b64encode(generate_spots_qr_png_bytes(target_url)).decode('ascii')


# =====================================================================
# MODÉRATION DES AVIS : MOTS HOSTILES & NOTIFICATION NOTE < 2/5
# =====================================================================

MOTS_HOSTILES = ["bhim", "kalb", "debile", "vache", "stupid"]
_MOTS_HOSTILES_RE = re.compile(
    r'\b(?:' + '|'.join(re.escape(mot) for mot in MOTS_HOSTILES) + r')\b',
    re.IGNORECASE,
)


def detecter_mots_hostiles(texte: str | None) -> list[str]:
    """
    Détecte les mots hostiles complets dans `texte` (insensible à la casse),
    sans faux positifs sur les sous-chaînes d'autres mots.
    """
    if not texte:
        return []
    trouves: list[str] = []
    vus: set[str] = set()
    for match in _MOTS_HOSTILES_RE.finditer(str(texte)):
        mot_norm = match.group(0).lower()
        if mot_norm not in vus:
            vus.add(mot_norm)
            trouves.append(mot_norm)
    return trouves


def notify_low_rating_review(avis) -> list:
    """
    Crée automatiquement une notification au niveau du site pour les avis
    ayant une note strictement inférieure à 2/5 (note < 2).
    Notifie les administrateurs/modérateurs ainsi que le propriétaire du lieu.
    """
    if avis is None or avis.note is None or avis.note >= 2:
        return []

    from django.db.models import Q
    from users.models import Notification, Utilisateur

    lieu = avis.lieu
    destinataires = list(
        Utilisateur.objects.filter(
            Q(is_staff=True) | Q(role__in=['ADMIN', 'MODERATEUR'])
        ).distinct()
    )
    if lieu.proprietaire_id and all(u.pk != lieu.proprietaire_id for u in destinataires):
        destinataires.append(lieu.proprietaire)

    extrait = (avis.commentaire or '').strip()
    if len(extrait) > 120:
        extrait = extrait[:117] + '...'

    titre = f"⚠️ Avis très faible ({avis.note}/5) : {lieu.nom}"
    message = (
        f"{avis.user.username} a publié un avis avec une note de {avis.note}/5 "
        f"sur « {lieu.nom} » : « {extrait} »"
    )
    lien = f"/spot/{lieu.slug}/"

    notifications = []
    for dest in destinataires:
        notifications.append(
            Notification.objects.create(
                user=dest,
                titre=titre,
                message=message,
                lien=lien,
            )
        )
    return notifications


# =====================================================================
# MÉTIERS MODULE 2 : AVIS, PHOTOS, MENU & QUARANTAINE SIGNALEMENTS
# =====================================================================

def sync_lieu_budget_from_menu(lieu) -> dict:
    """
    Synchronise automatiquement `prix_moyen` et `fourchette_prix` d'un lieu
    à partir des plats actuellement enregistrés dans son menu.
    """
    plats = list(lieu.plats.all())
    if not plats:
        return {'updated': False, 'prix_moyen': lieu.prix_moyen, 'fourchette_prix': lieu.fourchette_prix}

    principaux = [p.prix for p in plats if p.categorie_plat != 'Boisson']
    tarifs = principaux if principaux else [p.prix for p in plats]
    moyenne = round(sum(tarifs) / len(tarifs), 1)

    if moyenne < 15.0:
        fourchette = '€'
    elif moyenne <= 40.0:
        fourchette = '€€'
    else:
        fourchette = '€€€'

    lieu.prix_moyen = moyenne
    lieu.fourchette_prix = fourchette
    lieu.save(update_fields=['prix_moyen', 'fourchette_prix'])
    return {'updated': True, 'prix_moyen': moyenne, 'fourchette_prix': fourchette}


def get_avis_photos_menu_stats(lieu) -> dict:
    """
    Calcule les statistiques détaillées d'un établissement pour Avis, Photos et Menu :
    moyennes des 4 critères, répartition étoiles, ratio résidents/touristes,
    point fort, alerte critère faible, stats photos et stats menu.
    """
    from django.db.models import Avg, Count, Max, Min

    avis_approuves = lieu.avis.filter(statut_moderation='APPROUVE')
    total_avis = avis_approuves.count()

    if total_avis > 0:
        aggs = avis_approuves.aggregate(
            qualite=Avg('note_qualite'),
            service=Avg('note_service'),
            prix=Avg('note_prix'),
            ambiance=Avg('note_ambiance'),
        )
        criteres = {
            'qualite': round(aggs['qualite'] or 0, 1),
            'service': round(aggs['service'] or 0, 1),
            'prix': round(aggs['prix'] or 0, 1),
            'ambiance': round(aggs['ambiance'] or 0, 1),
        }
        labels_criteres = {
            'qualite': 'Qualité',
            'service': 'Service',
            'prix': 'Rapport Prix',
            'ambiance': 'Ambiance',
        }
        best_key = max(criteres, key=criteres.get)
        worst_key = min(criteres, key=criteres.get)
        point_fort = f"{labels_criteres[best_key]} ({criteres[best_key]}/5)"
        alerte_critere = (
            f"{labels_criteres[worst_key]} faible ({criteres[worst_key]}/5)"
            if criteres[worst_key] < 3.0
            else None
        )
        residents_count = avis_approuves.filter(type_visiteur='RESIDENT').count()
        touristes_count = avis_approuves.filter(type_visiteur='TOURISTE').count()
        distribution = {
            star: avis_approuves.filter(note=star).count()
            for star in range(5, 0, -1)
        }
    else:
        criteres = {'qualite': 0.0, 'service': 0.0, 'prix': 0.0, 'ambiance': 0.0}
        point_fort = None
        alerte_critere = None
        residents_count = 0
        touristes_count = 0
        distribution = {star: 0 for star in range(5, 0, -1)}

    photos_approuvees = lieu.photos.filter(statut_moderation='APPROUVE')
    photos_par_source = {
        row['source']: row['total']
        for row in photos_approuvees.values('source').annotate(total=Count('id'))
    }

    plats_qs = lieu.plats.all()
    menu_agg = plats_qs.aggregate(
        total=Count('id'),
        prix_min=Min('prix'),
        prix_max=Max('prix'),
        prix_avg=Avg('prix'),
    )
    plats_phares = list(plats_qs.filter(est_populaire=True)[:3])
    if not plats_phares:
        plats_phares = list(plats_qs[:3])

    return {
        'total_avis': total_avis,
        'criteres': criteres,
        'point_fort': point_fort,
        'alerte_critere': alerte_critere,
        'residents_count': residents_count,
        'touristes_count': touristes_count,
        'distribution': distribution,
        'total_photos_approuvees': photos_approuvees.count(),
        'photos_par_source': photos_par_source,
        'menu_total': menu_agg['total'] or 0,
        'menu_prix_min': round(menu_agg['prix_min'], 1) if menu_agg['prix_min'] is not None else None,
        'menu_prix_max': round(menu_agg['prix_max'], 1) if menu_agg['prix_max'] is not None else None,
        'menu_prix_avg': round(menu_agg['prix_avg'], 1) if menu_agg['prix_avg'] is not None else None,
        'plats_phares': plats_phares,
    }


QUARANTINE_SIGNALEMENT_THRESHOLD = 3


def process_signalement_quarantine(signalement) -> bool:
    """
    Si le signalement cible un avis, incrémente `nombre_signalements` et passe
    automatiquement l'avis en quarantaine (`EN_ATTENTE`) dès que le seuil (>= 3) est atteint.
    Retourne True si l'avis vient d'être mis en quarantaine.
    """
    if not signalement or not signalement.avis_id:
        return False

    from django.db.models import Q
    from users.models import Notification, Utilisateur

    avis = signalement.avis
    avis.nombre_signalements = (avis.nombre_signalements or 0) + 1
    quarantined = False

    if avis.nombre_signalements >= QUARANTINE_SIGNALEMENT_THRESHOLD and avis.statut_moderation == 'APPROUVE':
        avis.statut_moderation = 'EN_ATTENTE'
        avis.save(update_fields=['nombre_signalements', 'statut_moderation'])
        avis.lieu.calculer_note_moyenne()
        quarantined = True

        admins = Utilisateur.objects.filter(Q(is_staff=True) | Q(role__in=['ADMIN', 'MODERATEUR'])).distinct()
        for adm in admins:
            Notification.objects.create(
                user=adm,
                titre=f"Avis mis en quarantaine ({avis.lieu.nom})",
                message=(
                    f"L'avis de {avis.user.username} a atteint {avis.nombre_signalements} signalements "
                    f"et a été suspendu automatiquement pour modération."
                ),
                lien="/dashboard/admin/",
            )
    else:
        avis.save(update_fields=['nombre_signalements'])

    return quarantined


# =====================================================================
# MÉTIERS MODULE 3 : LIEUX, DOUBLONS, HORAIRES TEMPS RÉEL, COMPLÉTUDE & GPS
# =====================================================================

import math
import unicodedata


def _normalize_text(value: str | None) -> str:
    if not value:
        return ''
    nfkd = unicodedata.normalize('NFKD', str(value))
    without_accents = ''.join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r'\s+', ' ', without_accents).strip().lower()


def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcule la distance orthodromique en kilomètres entre deux coordonnées GPS."""
    r = 6371.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lon2) - float(lon1))
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(r * c, 2)


def find_duplicate_lieux(nom: str, quartier=None, latitude: float | None = None, longitude: float | None = None, exclude_pk=None):
    """
    Détecte un doublon probable lors de la création d'un lieu :
    même nom normalisé dans le même quartier, ou même nom normalisé à moins de 150 m.
    """
    from .models import Lieu

    norm_nom = _normalize_text(nom)
    if not norm_nom:
        return []

    qs = Lieu.objects.select_related('quartier')
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)

    matches = []
    for candidate in qs:
        cand_norm = _normalize_text(candidate.nom)
        same_name = (cand_norm == norm_nom)
        if not same_name:
            continue
        same_quartier = bool(quartier and candidate.quartier_id == getattr(quartier, 'id', quartier))
        close_gps = False
        if latitude is not None and longitude is not None:
            close_gps = haversine_distance_km(latitude, longitude, candidate.latitude, candidate.longitude) <= 0.15
        if same_quartier or close_gps:
            matches.append(candidate)
    return matches


_HOUR_RANGE_RE = re.compile(r'(\d{1,2})\s*[h:]\s*(\d{2})?\s*(?:-|à|au|a|->)\s*(\d{1,2})\s*[h:]\s*(\d{2})?', re.IGNORECASE)


def evaluate_lieu_opening_status(horaires: str | None, now_dt=None) -> dict:
    """
    Évalue en temps réel si un lieu est ouvert, ferme bientôt (< 30 min) ou fermé
    à partir du texte `horaires` (ex: '08:00 à 23:00', '09h00 - 01h00', '24h/24').
    """
    text = (horaires or '').strip()
    if now_dt is None:
        now_dt = timezone.localtime()

    low = text.lower()
    if not text:
        return {'is_open': True, 'closing_soon': False, 'label': 'Horaires non précisés', 'code': 'UNKNOWN'}
    if '24/24' in low or '24h/24' in low:
        return {'is_open': True, 'closing_soon': False, 'label': 'Ouvert 24h/24', 'code': 'OPEN'}

    jours_fr = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
    today_name = jours_fr[now_dt.weekday()]
    if f'fermé le {today_name}' in low or f'ferme le {today_name}' in low:
        return {'is_open': False, 'closing_soon': False, 'label': f'Fermé le {today_name}', 'code': 'CLOSED'}

    match = _HOUR_RANGE_RE.search(text)
    if not match:
        return {'is_open': True, 'closing_soon': False, 'label': 'Ouvert', 'code': 'OPEN'}

    oh = int(match.group(1))
    om = int(match.group(2) or 0)
    ch = int(match.group(3))
    cm = int(match.group(4) or 0)

    if oh > 23 or om > 59 or ch > 24 or cm > 59:
        return {'is_open': True, 'closing_soon': False, 'label': 'Ouvert', 'code': 'OPEN'}

    now_min = now_dt.hour * 60 + now_dt.minute
    open_min = oh * 60 + om
    close_min = ch * 60 + cm

    if close_min <= open_min:
        # Plage traversant minuit (ex: 18:00 - 02:00)
        is_open = now_min >= open_min or now_min < close_min
        mins_to_close = (close_min - now_min) if now_min < close_min else (1440 - now_min + close_min)
    else:
        is_open = open_min <= now_min < close_min
        mins_to_close = close_min - now_min

    if not is_open:
        return {'is_open': False, 'closing_soon': False, 'label': 'Fermé actuellement', 'code': 'CLOSED'}
    if 0 < mins_to_close <= 30:
        return {'is_open': True, 'closing_soon': True, 'label': f'Ferme dans {mins_to_close} min', 'code': 'CLOSING_SOON'}
    return {'is_open': True, 'closing_soon': False, 'label': 'Ouvert maintenant', 'code': 'OPEN'}


def compute_lieu_completeness(lieu) -> dict:
    """
    Calcule le score de complétude (0 à 100%) d'une fiche établissement
    et génère des recommandations concrètes d'amélioration.
    """
    checks = [
        ('Description détaillée', bool(lieu.description and len(lieu.description.strip()) >= 20), 20),
        ('Numéro de téléphone', bool(lieu.telephone and lieu.telephone.strip()), 15),
        ('Horaires renseignés', bool(lieu.horaires and lieu.horaires.strip()), 15),
        ('Photo de couverture personnalisée', bool(lieu.image_principale and 'photo-1555396273-367ea4eb4db5' not in lieu.image_principale), 10),
        ('Au moins 3 plats au menu', lieu.plats.count() >= 3, 20),
        ('Au moins 2 photos approuvées', lieu.photos.filter(statut_moderation='APPROUVE').count() >= 2, 10),
        ('Coordonnées GPS renseignées', bool(lieu.latitude and lieu.longitude), 10),
    ]
    score = sum(weight for _, ok, weight in checks if ok)
    manquants = [label for label, ok, _ in checks if not ok]
    return {
        'score': score,
        'manquants': manquants,
        'is_complete': score >= 80,
    }


def suggest_dynamic_crowd_level(lieu) -> str:
    """Suggère un indice d'affluence dynamique selon l'activité du jour et les événements actifs."""
    from events.models import Evenement, StatistiqueFiche

    today = timezone.localdate()
    now = timezone.now()
    stat = StatistiqueFiche.objects.filter(lieu=lieu, date_stat=today).first()
    activity = ((stat.nombre_vues if stat else 0) + 2 * (stat.nombre_clics_itineraire if stat else 0))
    has_live_event = Evenement.objects.filter(lieu=lieu, date_debut__lte=now, date_fin__gte=now).exists()

    if has_live_event or activity >= 25:
        return 'Élevé'
    if activity >= 8:
        return 'Moyen'
    return lieu.indice_foule or 'Faible'


def get_catalogue_stats(spots_qs=None) -> dict:
    """Statistiques globales du catalogue de lieux pour l'exploration et le back-office."""
    from django.db.models import Avg, Count
    from .models import Lieu, Revendication

    if spots_qs is None:
        spots_qs = Lieu.objects.filter(statut='ACTIF')

    total = spots_qs.count()
    pepites = spots_qs.filter(est_pepite_locale=True).count()
    revendiques = spots_qs.filter(proprietaire__isnull=False).count()
    avg_note = spots_qs.aggregate(avg=Avg('note_moyenne'))['avg']

    par_categorie = list(
        spots_qs.values('categorie__libelle').annotate(total=Count('id')).order_by('-total')[:6]
    )
    par_quartier = list(
        spots_qs.values('quartier__nom').annotate(total=Count('id')).order_by('-total')[:6]
    )
    par_prix = list(
        spots_qs.values('fourchette_prix').annotate(total=Count('id')).order_by('fourchette_prix')
    )
    revendications_en_attente = Revendication.objects.filter(statut='EN_ATTENTE').count()

    return {
        'total': total,
        'pepites': pepites,
        'revendiques': revendiques,
        'taux_revendication': round((revendiques / total) * 100, 1) if total else 0.0,
        'note_moyenne_globale': round(avg_note, 2) if avg_note is not None else 0.0,
        'par_categorie': par_categorie,
        'par_quartier': par_quartier,
        'par_prix': par_prix,
        'revendications_en_attente': revendications_en_attente,
    }
