import base64
import io
import json
import logging
import os
import secrets
import re
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.utils import timezone
from PIL import Image
import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

logger = logging.getLogger(__name__)

# Palettes de design uniques par thème d'événement
TICKET_THEMES = {
    'ROYAL_GOLD': {
        'label': 'Royal Medina Gold',
        'header_bg': colors.HexColor('#0F172A'),
        'header_mid': colors.HexColor('#1E293B'),
        'accent': colors.HexColor('#D4AF37'),
        'accent_bright': colors.HexColor('#F59E0B'),
        'accent_soft': colors.HexColor('#FEF3C7'),
        'paper': colors.HexColor('#FFFDF7'),
        'card_bg': colors.HexColor('#F8FAFC'),
        'ink': colors.HexColor('#0F172A'),
        'muted': colors.HexColor('#475569'),
        'badge_fg': colors.HexColor('#0F172A'),
        'stamp': colors.HexColor('#B45309'),
    },
    'CARTHAGE_NIGHT': {
        'label': 'Nuit Étoilée Carthage',
        'header_bg': colors.HexColor('#082F49'),
        'header_mid': colors.HexColor('#0F172A'),
        'accent': colors.HexColor('#0D9488'),
        'accent_bright': colors.HexColor('#2DD4BF'),
        'accent_soft': colors.HexColor('#CCFBF1'),
        'paper': colors.HexColor('#F8FFFE'),
        'card_bg': colors.HexColor('#F0FDFA'),
        'ink': colors.HexColor('#0F172A'),
        'muted': colors.HexColor('#334155'),
        'badge_fg': colors.HexColor('#FFFFFF'),
        'stamp': colors.HexColor('#0F766E'),
    },
    'MEDINA_TERRACOTTA': {
        'label': 'Médina Heritage',
        'header_bg': colors.HexColor('#450A0A'),
        'header_mid': colors.HexColor('#7C2D12'),
        'accent': colors.HexColor('#EA580C'),
        'accent_bright': colors.HexColor('#F59E0B'),
        'accent_soft': colors.HexColor('#FFEDD5'),
        'paper': colors.HexColor('#FFFBF5'),
        'card_bg': colors.HexColor('#FFF7ED'),
        'ink': colors.HexColor('#27120B'),
        'muted': colors.HexColor('#57534E'),
        'badge_fg': colors.HexColor('#FFFFFF'),
        'stamp': colors.HexColor('#9A3412'),
    },
    'SUNSET_FESTIVAL': {
        'label': 'Sunset Rooftop',
        'header_bg': colors.HexColor('#2E1065'),
        'header_mid': colors.HexColor('#4C1D95'),
        'accent': colors.HexColor('#E11D48'),
        'accent_bright': colors.HexColor('#FB7185'),
        'accent_soft': colors.HexColor('#FFE4E6'),
        'paper': colors.HexColor('#FDFBFF'),
        'card_bg': colors.HexColor('#FAF5FF'),
        'ink': colors.HexColor('#1E1B4B'),
        'muted': colors.HexColor('#475569'),
        'badge_fg': colors.HexColor('#FFFFFF'),
        'stamp': colors.HexColor('#BE123C'),
    },
}


def _register_fonts():
    """Enregistre des polices TTF propres si disponibles, sinon repli sur Helvetica."""
    regular, bold = 'Helvetica', 'Helvetica-Bold'
    arial_reg = r'C:\Windows\Fonts\arial.ttf'
    arial_bold = r'C:\Windows\Fonts\arialbd.ttf'
    try:
        if os.path.exists(arial_reg) and os.path.exists(arial_bold):
            if 'TunisSans' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('TunisSans', arial_reg))
            if 'TunisSans-Bold' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('TunisSans-Bold', arial_bold))
            return 'TunisSans', 'TunisSans-Bold'
    except Exception:
        pass
    return regular, bold


def _pdf_str(text, font_name='Helvetica'):
    if text is None:
        return ''
    s = str(text)
    if font_name == 'Helvetica' or font_name == 'Helvetica-Bold':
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
        }
        for k, v in replacements.items():
            s = s.replace(k, v)
        s = s.encode('latin-1', 'ignore').decode('latin-1')
    return s


def generate_qr_png_bytes(data: str, fill_color='#0F172A', back_color='#FFFFFF') -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color=fill_color, back_color=back_color).convert('RGB')
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def _decode_signature_image(data_url: str):
    """Décode la signature Base64 PNG transparente vers un ImageReader ReportLab."""
    if not data_url or ',' not in data_url:
        return None
    try:
        _, b64_data = data_url.split(',', 1)
        raw = base64.b64decode(b64_data)
        img = Image.open(io.BytesIO(raw)).convert('RGBA')
        # Recadrage automatique autour des pixels non transparents pour un rendu net
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        out = io.BytesIO()
        img.save(out, format='PNG')
        out.seek(0)
        return ImageReader(out), img.size
    except Exception as exc:
        logger.warning("Impossible de décoder la signature: %s", exc)
        return None


def _draw_geometric_pattern(c, x, y, w, h, stroke_color):
    """Motif géométrique subtil inspiré des zelliges tunisiens dans le bandeau du billet."""
    c.saveState()
    c.setStrokeColor(stroke_color)
    c.setStrokeAlpha(0.14)
    c.setLineWidth(0.7)
    step = 26
    for gx in range(int(x), int(x + w), step):
        for gy in range(int(y), int(y + h), step):
            cx = gx + step / 2
            cy = gy + step / 2
            r = step * 0.42
            c.line(cx, cy - r, cx + r, cy)
            c.line(cx + r, cy, cx, cy + r)
            c.line(cx, cy + r, cx - r, cy)
            c.line(cx - r, cy, cx, cy - r)
            c.circle(cx, cy, r * 0.35, stroke=1, fill=0)
    c.restoreState()


def _draw_official_stamp(c, cx, cy, theme):
    """Cachet vectoriel circulaire 'CERTIFIÉ AUTHENTIQUE'."""
    c.saveState()
    c.translate(cx, cy)
    c.rotate(12)
    c.setStrokeColor(theme['stamp'])
    c.setStrokeAlpha(0.85)
    c.setLineWidth(1.6)
    c.circle(0, 0, 26, stroke=1, fill=0)
    c.setLineWidth(0.7)
    c.circle(0, 0, 21, stroke=1, fill=0)
    c.setFillColor(theme['stamp'])
    c.setFillAlpha(0.85)
    c.setFont('Helvetica-Bold', 5.8)
    c.drawCentredString(0, 10, 'TUNISSPOT')
    c.setFont('Helvetica-Bold', 6.5)
    c.drawCentredString(0, 1.5, 'CERTIFIE')
    c.setFont('Helvetica-Bold', 5.2)
    c.drawCentredString(0, -7, 'AUTHENTIQUE')
    c.setFont('Helvetica', 4.8)
    c.drawCentredString(0, -14, '2026')
    c.restoreState()


def _draw_wrapped_lines(c, text, x, y, max_width, font_name, font_size, line_height, max_lines=6, color=colors.black):
    c.setFont(font_name, font_size)
    c.setFillColor(color)
    lines = []
    for paragraph in _pdf_str(text, font_name).splitlines():
        if not paragraph.strip():
            lines.append('')
        else:
            lines.extend(simpleSplit(paragraph, font_name, font_size, max_width))
    for line in lines[:max_lines]:
        c.drawString(x, y, line)
        y -= line_height
    return y


def _render_ticket_or_dossier_page(c, evenement, billet=None, qr_url='', base_url=''):
    """
    Dessine une page A4 complète :
    - Si `billet` est fourni : Pass VIP personnalisé (nom du détenteur) + Signature organisateur + QR Code + Dossier événement.
    - Si `billet` est None : Fiche Officielle PDF complète de l'événement (pour scan public).
    """
    font_reg, font_bold = _register_fonts()
    theme = TICKET_THEMES.get(evenement.theme_billet, TICKET_THEMES['ROYAL_GOLD'])
    page_w, page_h = A4  # 595.27 x 841.89

    # Fond général papier luxe
    c.setFillColor(theme['paper'])
    c.rect(0, 0, page_w, page_h, stroke=0, fill=1)

    margin = 24
    card_w = page_w - 2 * margin

    # =========================================================================
    # PARTIE HAUTE : CARTE PASSEPORT / BILLET LUXE (y = 435 à 818)
    # =========================================================================
    top_y = page_h - 24
    pass_bottom_y = 430
    pass_h = top_y - pass_bottom_y

    # Ombre douce
    c.saveState()
    c.setFillColor(colors.HexColor('#CBD5E1'))
    c.setFillAlpha(0.35)
    c.roundRect(margin + 3, pass_bottom_y - 3, card_w, pass_h, 16, stroke=0, fill=1)
    c.restoreState()

    # Corps blanc du Pass + bordure dorée/accent
    c.setFillColor(colors.white)
    c.setStrokeColor(theme['accent'])
    c.setLineWidth(1.8)
    c.roundRect(margin, pass_bottom_y, card_w, pass_h, 16, stroke=1, fill=1)

    # Bandeau Header Dark avec motif géométrique tunisien
    header_h = 108
    header_y = top_y - header_h
    c.saveState()
    path = c.beginPath()
    path.roundRect(margin, header_y, card_w, header_h, 14)
    c.clipPath(path, stroke=0)
    c.setFillColor(theme['header_bg'])
    c.rect(margin, header_y, card_w, header_h, stroke=0, fill=1)
    # Bande secondaire diagonale moderne
    c.setFillColor(theme['header_mid'])
    p2 = c.beginPath()
    p2.moveTo(margin + card_w * 0.45, header_y)
    p2.lineTo(margin + card_w, header_y)
    p2.lineTo(margin + card_w, header_y + header_h)
    p2.lineTo(margin + card_w * 0.62, header_y + header_h)
    p2.close()
    c.drawPath(p2, stroke=0, fill=1)
    _draw_geometric_pattern(c, margin, header_y, card_w, header_h, theme['accent_bright'])
    c.restoreState()

    # Filet fin doré sous le header
    c.setStrokeColor(theme['accent'])
    c.setLineWidth(2.2)
    c.line(margin, header_y, margin + card_w, header_y)

    # Texte du header
    c.setFillColor(theme['accent_bright'])
    c.setFont(font_bold, 8.5)
    tag_header = "TUNISSPOT  |  BILLET OFFICIEL CERTIFIE" if billet else "TUNISSPOT  |  DOSSIER OFFICIEL D'EVENEMENT"
    c.drawString(margin + 20, top_y - 24, _pdf_str(tag_header, font_bold))

    # Pill catégorie à droite
    cat_label = _pdf_str(evenement.categorie.upper(), font_bold)
    pill_w = min(170, max(100, len(cat_label) * 5.8 + 20))
    c.setFillColor(theme['accent'])
    c.roundRect(margin + card_w - pill_w - 18, top_y - 31, pill_w, 18, 9, stroke=0, fill=1)
    c.setFillColor(theme['badge_fg'])
    c.setFont(font_bold, 7.5)
    c.drawCentredString(margin + card_w - pill_w / 2 - 18, top_y - 25, cat_label)

    # Titre de l'événement (blanc sur bandeau sombre)
    title_lines = simpleSplit(_pdf_str(evenement.titre, font_bold), font_bold, 18, card_w - 40)
    ty = top_y - 54
    c.setFillColor(colors.white)
    c.setFont(font_bold, 18)
    for tline in title_lines[:2]:
        c.drawString(margin + 20, ty, tline)
        ty -= 21

    # Sous-titre lieu
    c.setFillColor(colors.HexColor('#E2E8F0'))
    c.setFont(font_reg, 9.5)
    quartier_txt = f" - {evenement.lieu.quartier.nom}" if getattr(evenement.lieu, 'quartier', None) else ""
    c.drawString(margin + 20, header_y + 12, _pdf_str(f"{evenement.lieu.nom}{quartier_txt}  |  {evenement.lieu.adresse}", font_reg))

    # Grille 4 mini-cartes d'informations clés
    info_y = header_y - 56
    box_gap = 8
    box_w = (card_w - 40 - 3 * box_gap) / 4
    dt_debut = timezone.localtime(evenement.date_debut)
    dt_fin = timezone.localtime(evenement.date_fin)
    tarif_str = "GRATUIT" if evenement.prix == 0 else f"{evenement.prix:g} DT"
    statut_info = "VERIFIE PAR EMAIL" if billet else f"{evenement.places_restantes}/{evenement.capacite_max} PLACES"

    cards_data = [
        ("DATE DE L'EVENEMENT", dt_debut.strftime('%d/%m/%Y'), f"{dt_debut.strftime('%H:%M')} - {dt_fin.strftime('%H:%M')}"),
        ("LIEU D'ACCUEIL", evenement.lieu.nom[:20], (evenement.lieu.quartier.nom if getattr(evenement.lieu, 'quartier', None) else 'Grand Tunis')[:20]),
        ("TARIF D'ENTREE", tarif_str, "Pass Nominatif" if billet else "Tarif officiel"),
        ("AUTHENTIFICATION", statut_info, billet.numero_billet if billet else f"Theme: {theme['label'][:15]}"),
    ]
    for idx, (k_lbl, v_main, v_sub) in enumerate(cards_data):
        bx = margin + 20 + idx * (box_w + box_gap)
        c.setFillColor(theme['card_bg'])
        c.setStrokeColor(colors.HexColor('#E2E8F0'))
        c.setLineWidth(0.8)
        c.roundRect(bx, info_y, box_w, 46, 8, stroke=1, fill=1)
        c.setFillColor(theme['muted'])
        c.setFont(font_bold, 6.3)
        c.drawString(bx + 8, info_y + 34, _pdf_str(k_lbl, font_bold))
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 9.2)
        c.drawString(bx + 8, info_y + 20, _pdf_str(v_main, font_bold))
        c.setFillColor(theme['accent'])
        c.setFont(font_bold, 7.0)
        c.drawString(bx + 8, info_y + 8, _pdf_str(v_sub, font_bold))

    # =========================================================================
    # RUBAN PERSONNALISÉ DU DÉTENTEUR (UNIQUE PARTIE QUI CHANGE PAR RÉSERVATION)
    # =========================================================================
    holder_y = info_y - 58
    c.setFillColor(theme['accent_soft'])
    c.setStrokeColor(theme['accent'])
    c.setLineWidth(1.2)
    c.roundRect(margin + 20, holder_y, card_w - 40, 48, 10, stroke=1, fill=1)

    if billet:
        c.setFillColor(theme['stamp'])
        c.setFont(font_bold, 7.5)
        c.drawString(margin + 32, holder_y + 33, _pdf_str("TITULAIRE DU BILLET (RESERVATION VERIFIEE)", font_bold))
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 15.5)
        c.drawString(margin + 32, holder_y + 12, _pdf_str(billet.nom_detenteur.upper(), font_bold))

        # Numéro billet & Ref à droite du ruban
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 9.5)
        c.drawRightString(margin + card_w - 32, holder_y + 27, _pdf_str(billet.numero_billet, font_bold))
        c.setFillColor(theme['muted'])
        c.setFont(font_reg, 7.5)
        c.drawRightString(margin + card_w - 32, holder_y + 13, _pdf_str(f"Ref: {billet.reservation.reference} | Sceau {billet.sceau_court}", font_reg))
    else:
        c.setFillColor(theme['stamp'])
        c.setFont(font_bold, 7.5)
        c.drawString(margin + 32, holder_y + 33, _pdf_str("FICHE D'INFORMATION & BILLETTERIE OFFICIELLE", font_bold))
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 12.5)
        c.drawString(margin + 32, holder_y + 13, _pdf_str("EVENEMENT CERTIFIE & SIGNE PAR L'ORGANISATEUR", font_bold))

    # =========================================================================
    # LIGNE PERFORÉE + SIGNATURE MANUSCRITE + QR CODE HAUTE RÉSOLUTION
    # =========================================================================
    perf_y = holder_y - 12
    c.saveState()
    c.setStrokeColor(colors.HexColor('#CBD5E1'))
    c.setDash(4, 4)
    c.setLineWidth(1)
    c.line(margin + 12, perf_y, margin + card_w - 12, perf_y)
    c.restoreState()
    # Encoches semi-circulaires effet billet détachable
    c.setFillColor(theme['paper'])
    c.setStrokeColor(theme['accent'])
    c.setLineWidth(1.2)
    c.circle(margin, perf_y, 9, stroke=1, fill=1)
    c.circle(margin + card_w, perf_y, 9, stroke=1, fill=1)
    c.setFillColor(theme['paper'])
    c.rect(margin - 11, perf_y - 11, 11, 22, stroke=0, fill=1)
    c.rect(margin + card_w, perf_y - 11, 11, 22, stroke=0, fill=1)

    # Zone Basse du Pass : Signature Organisateur (Gauche) + QR Code (Droite)
    sig_box_y = pass_bottom_y + 14
    sig_box_h = perf_y - sig_box_y - 10
    sig_box_w = card_w * 0.56

    c.setFillColor(theme['card_bg'])
    c.setStrokeColor(colors.HexColor('#CBD5E1'))
    c.setLineWidth(0.9)
    c.roundRect(margin + 20, sig_box_y, sig_box_w, sig_box_h, 10, stroke=1, fill=1)

    c.setFillColor(theme['muted'])
    c.setFont(font_bold, 7.2)
    c.drawString(margin + 30, sig_box_y + sig_box_h - 15, _pdf_str("SIGNATURE OFFICIELLE DE L'ORGANISATEUR", font_bold))

    sig_decoded = _decode_signature_image(evenement.signature_organisateur)
    if sig_decoded:
        img_reader, (sw, sh) = sig_decoded
        max_sw = sig_box_w - 95
        max_sh = sig_box_h - 42
        scale = min(max_sw / max(sw, 1), max_sh / max(sh, 1))
        dw, dh = sw * scale, sh * scale
        c.drawImage(
            img_reader,
            margin + 32,
            sig_box_y + 22 + (max_sh - dh) / 2,
            width=dw,
            height=dh,
            mask='auto'
        )
    else:
        c.setFillColor(theme['muted'])
        c.setFont(font_reg, 8.5)
        c.drawString(margin + 32, sig_box_y + sig_box_h / 2, _pdf_str("Signature en attente", font_reg))

    sign_author = evenement.signature_nom or (evenement.cree_par.nom or evenement.cree_par.username if evenement.cree_par else "Organisateur TunisSpot")
    sign_dt = timezone.localtime(evenement.signature_date).strftime('%d/%m/%Y %H:%M') if evenement.signature_date else ""
    c.setFillColor(theme['ink'])
    c.setFont(font_bold, 8.0)
    c.drawString(margin + 30, sig_box_y + 12, _pdf_str(f"{sign_author}", font_bold))
    c.setFillColor(theme['muted'])
    c.setFont(font_reg, 7.0)
    c.drawString(margin + 30, sig_box_y + 4, _pdf_str(f"Apposee le {sign_dt}" if sign_dt else "Document certifie", font_reg))

    # Cachet officiel sur le coin de la zone signature
    _draw_official_stamp(c, margin + 20 + sig_box_w - 36, sig_box_y + 38, theme)

    # Bloc QR Code à droite
    qr_box_x = margin + 28 + sig_box_w
    qr_box_w = card_w - 48 - sig_box_w
    c.setFillColor(colors.white)
    c.setStrokeColor(theme['accent'])
    c.setLineWidth(1.3)
    c.roundRect(qr_box_x, sig_box_y, qr_box_w, sig_box_h, 10, stroke=1, fill=1)

    qr_bytes = generate_qr_png_bytes(qr_url)
    qr_reader = ImageReader(io.BytesIO(qr_bytes))
    qr_size = min(qr_box_w - 22, sig_box_h - 32)
    qr_img_x = qr_box_x + (qr_box_w - qr_size) / 2
    qr_img_y = sig_box_y + 22
    c.drawImage(qr_reader, qr_img_x, qr_img_y, width=qr_size, height=qr_size)

    c.setFillColor(theme['ink'])
    c.setFont(font_bold, 6.8)
    c.drawCentredString(qr_box_x + qr_box_w / 2, sig_box_y + 13, _pdf_str("SCANNEZ LE QR CODE", font_bold))
    c.setFillColor(theme['muted'])
    c.setFont(font_reg, 6.0)
    c.drawCentredString(qr_box_x + qr_box_w / 2, sig_box_y + 5, _pdf_str("PDF Details & Controle Entree", font_reg))

    # =========================================================================
    # PARTIE BASSE : DOSSIER COMPLET DE L'ÉVÉNEMENT (y = 28 à 412)
    # =========================================================================
    dossier_top = 410
    dossier_bottom = 30
    dossier_h = dossier_top - dossier_bottom

    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor('#E2E8F0'))
    c.setLineWidth(1.0)
    c.roundRect(margin, dossier_bottom, card_w, dossier_h, 14, stroke=1, fill=1)

    # Bandeau titre Dossier Complet
    c.setFillColor(theme['header_bg'])
    c.roundRect(margin, dossier_top - 34, card_w, 34, 12, stroke=0, fill=1)
    c.rect(margin, dossier_top - 34, card_w, 16, stroke=0, fill=1)
    c.setFillColor(theme['accent_bright'])
    c.setFont(font_bold, 10)
    c.drawString(margin + 18, dossier_top - 22, _pdf_str("DOSSIER COMPLET & DETAILS DE L'EVENEMENT", font_bold))
    c.setFillColor(colors.HexColor('#CBD5E1'))
    c.setFont(font_reg, 7.5)
    c.drawRightString(margin + card_w - 18, dossier_top - 21, _pdf_str("TunisSpot - Guide Officiel Grand Tunis", font_reg))

    col_left_x = margin + 18
    col_w = (card_w - 52) * 0.56
    col_right_x = col_left_x + col_w + 16
    col_right_w = (card_w - 52) * 0.44

    # Colonne gauche : Description + Programme
    cy = dossier_top - 54
    c.setFillColor(theme['accent'])
    c.setFont(font_bold, 8.5)
    c.drawString(col_left_x, cy, _pdf_str("A PROPOS DE L'EVENEMENT", font_bold))
    cy -= 14
    cy = _draw_wrapped_lines(
        c, evenement.description, col_left_x, cy, col_w,
        font_reg, 8.7, 12.5, max_lines=9, color=theme['ink']
    )

    cy -= 10
    c.setFillColor(theme['accent'])
    c.setFont(font_bold, 8.5)
    c.drawString(col_left_x, cy, _pdf_str("PROGRAMME & CONDITIONS D'ACCES", font_bold))
    cy -= 14
    prog_text = evenement.programme_details or (
        f"Ouverture des portes 30 minutes avant le debut ({dt_debut.strftime('%H:%M')}). "
        "Presentez ce billet PDF (sur smartphone ou imprime) muni du QR code pour la validation instantanee a l'entree."
    )
    _draw_wrapped_lines(
        c, prog_text, col_left_x, cy, col_w,
        font_reg, 8.4, 12.2, max_lines=8, color=theme['muted']
    )

    # Colonne droite : Localisation + Lien Google Maps cliquable + Offre partenaire associée
    ry = dossier_top - 54
    c.setFillColor(theme['card_bg'])
    c.setStrokeColor(colors.HexColor('#CBD5E1'))
    c.setLineWidth(0.8)
    c.roundRect(col_right_x, ry - 115, col_right_w, 126, 10, stroke=1, fill=1)

    c.setFillColor(theme['accent'])
    c.setFont(font_bold, 8.5)
    c.drawString(col_right_x + 12, ry - 4, _pdf_str("LOCALISATION & ITINERAIRE", font_bold))
    c.setFillColor(theme['ink'])
    c.setFont(font_bold, 9.5)
    c.drawString(col_right_x + 12, ry - 20, _pdf_str(evenement.lieu.nom[:34], font_bold))
    _draw_wrapped_lines(
        c,
        f"Adresse : {evenement.lieu.adresse}\n"
        f"GPS : {evenement.lieu.latitude:.4f}, {evenement.lieu.longitude:.4f}\n"
        f"Capacite totale : {evenement.capacite_max} places",
        col_right_x + 12, ry - 35, col_right_w - 24,
        font_reg, 8.0, 11.5, max_lines=5, color=theme['muted']
    )

    # Bouton cliquable Google Maps dans le PDF !
    maps_url = f"https://www.google.com/maps/search/?api=1&query={evenement.lieu.latitude},{evenement.lieu.longitude}"
    btn_x, btn_y, btn_w, btn_h = col_right_x + 12, ry - 104, col_right_w - 24, 22
    c.setFillColor(theme['header_bg'])
    c.roundRect(btn_x, btn_y, btn_w, btn_h, 6, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont(font_bold, 7.8)
    c.drawCentredString(btn_x + btn_w / 2, btn_y + 7.5, _pdf_str("OUVRIR DANS GOOGLE MAPS ->", font_bold))
    c.linkURL(maps_url, (btn_x, btn_y, btn_x + btn_w, btn_y + btn_h), relative=0)

    # Offre promotionnelle associée sur ce lieu (Cross-selling automatique !)
    offre_y = ry - 130
    active_offres = list(evenement.lieu.offres.filter(est_active=True)[:2])
    if active_offres:
        off = active_offres[0]
        c.setFillColor(theme['accent_soft'])
        c.setStrokeColor(theme['accent'])
        c.setLineWidth(1.0)
        c.roundRect(col_right_x, offre_y - 88, col_right_w, 92, 10, stroke=1, fill=1)
        c.setFillColor(theme['stamp'])
        c.setFont(font_bold, 8.0)
        c.drawString(col_right_x + 12, offre_y - 12, _pdf_str(f"BONUS PARTENAIRE (-{off.reduction_pourcentage}%)", font_bold))
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 8.8)
        c.drawString(col_right_x + 12, offre_y - 26, _pdf_str(off.titre[:32], font_bold))
        _draw_wrapped_lines(
            c,
            f"{off.description}\nCode promo : {off.code_promo or 'SUR PRESENTATION DU BILLET'}",
            col_right_x + 12, offre_y - 40, col_right_w - 24,
            font_reg, 7.6, 10.5, max_lines=4, color=theme['muted']
        )
    else:
        c.setFillColor(theme['card_bg'])
        c.setStrokeColor(colors.HexColor('#E2E8F0'))
        c.roundRect(col_right_x, offre_y - 88, col_right_w, 92, 10, stroke=1, fill=1)
        c.setFillColor(theme['ink'])
        c.setFont(font_bold, 8.0)
        c.drawString(col_right_x + 12, offre_y - 14, _pdf_str("GARANTIE D'AUTHENTICITE", font_bold))
        _draw_wrapped_lines(
            c,
            "Ce document est protege par une signature numerique SHA-256 et une verification OTP par Email TunisSpot.",
            col_right_x + 12, offre_y - 30, col_right_w - 24,
            font_reg, 7.6, 11, max_lines=5, color=theme['muted']
        )

    # Pied de page sécurité
    c.setStrokeColor(colors.HexColor('#E2E8F0'))
    c.line(margin + 18, dossier_bottom + 24, margin + card_w - 18, dossier_bottom + 24)
    c.setFillColor(theme['muted'])
    c.setFont(font_reg, 6.8)
    hash_short = (evenement.signature_hash or 'NON-SIGNE')[:20].upper()
    c.drawString(margin + 18, dossier_bottom + 10, _pdf_str(f"Empreinte integrite SHA-256 : {hash_short}...", font_reg))
    c.drawRightString(margin + card_w - 18, dossier_bottom + 10, _pdf_str(f"Lien verification : {qr_url[:58]}", font_reg))


def build_ticket_pdf(billets, request=None, base_url='') -> bytes:
    """Génère un PDF A4 haute qualité contenant un ou plusieurs billets personnalisés (1 page par billet)."""
    if not isinstance(billets, (list, tuple)):
        billets = [billets]

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for idx, billet in enumerate(billets):
        ev = billet.evenement
        c.setTitle(_pdf_str(f"Billet {billet.numero_billet} - {ev.titre}"))
        path = reverse('events:qr_landing', kwargs={'token': billet.token_qr})
        if request is not None:
            qr_url = request.build_absolute_uri(path)
        elif base_url:
            qr_url = f"{base_url.rstrip('/')}{path}"
        else:
            qr_url = path
        _render_ticket_or_dossier_page(c, ev, billet=billet, qr_url=qr_url, base_url=base_url)
        if idx < len(billets) - 1:
            c.showPage()
    c.save()
    return buf.getvalue()


def build_event_details_pdf(evenement, request=None, base_url='') -> bytes:
    """Génère le PDF public complet de l'événement (utilisé quand on scanne le QR public de l'événement)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(_pdf_str(f"Details Officiels - {evenement.titre}"))
    path = reverse('events:event_detail', kwargs={'pk': evenement.pk})
    if request is not None:
        qr_url = request.build_absolute_uri(path)
    elif base_url:
        qr_url = f"{base_url.rstrip('/')}{path}"
    else:
        qr_url = path
    _render_ticket_or_dossier_page(c, evenement, billet=None, qr_url=qr_url, base_url=base_url)
    c.save()
    return buf.getvalue()


# =============================================================================
# SERVICES OTP EMAIL & ENVOI DU BILLET PDF PAR EMAIL
# =============================================================================

def generate_otp_code() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


def send_otp_email(reservation) -> dict:
    """Envoie le code de vérification OTP par Email (HTML + Texte)."""
    ev = reservation.evenement
    subject = f"[TunisSpot] Code de vérification réservation : {reservation.otp_email_code}"
    text_body = (
        f"Bonjour {reservation.nom_complet},\n\n"
        f"Voici votre code de vérification Email pour confirmer votre réservation à l'événement '{ev.titre}' :\n\n"
        f"CODE EMAIL : {reservation.otp_email_code}\n\n"
        f"Référence : {reservation.reference}\n"
        f"Ce code expire dans 15 minutes.\n\n"
        f"L'équipe TunisSpot"
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;background:#0f172a;color:#f8fafc;border-radius:16px;padding:28px;border:2px solid #d4af37;">
        <p style="color:#fbbf24;font-size:11px;font-weight:bold;letter-spacing:2px;margin:0;">TUNISSPOT • BILLETTERIE CERTIFIÉE</p>
        <h2 style="margin:10px 0 6px;color:#ffffff;">Vérification de votre réservation</h2>
        <p style="color:#cbd5e1;font-size:14px;">Bonjour <strong>{reservation.nom_complet}</strong>, saisissez ce code pour valider votre adresse email et recevoir vos billets pour <strong>{ev.titre}</strong> :</p>
        <div style="background:#1e293b;border:1px dashed #d4af37;border-radius:12px;padding:18px;text-align:center;margin:20px 0;">
            <span style="font-size:32px;font-weight:900;letter-spacing:8px;color:#fbbf24;font-family:monospace;">{reservation.otp_email_code}</span>
        </div>
        <p style="color:#94a3b8;font-size:12px;">Référence : {reservation.reference} • Valable 15 minutes.</p>
    </div>
    """
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[reservation.email],
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send(fail_silently=False)
        return {'ok': True, 'mode': 'smtp' if getattr(settings, 'EMAIL_IS_REAL_SMTP', False) else 'filebased'}
    except Exception as exc:
        logger.error("Erreur envoi Email OTP: %s", exc)
        return {'ok': False, 'error': str(exc)}


def send_tickets_by_email(reservation, request=None) -> dict:
    """Génère le PDF officiel de tous les billets de la réservation et l'envoie en pièce jointe par email."""
    billets = list(reservation.billets.select_related('evenement', 'evenement__lieu', 'evenement__lieu__quartier').all())
    if not billets:
        return {'ok': False, 'error': 'Aucun billet généré.'}

    ev = reservation.evenement
    pdf_bytes = build_ticket_pdf(billets, request=request)
    noms_str = ", ".join(b.nom_detenteur for b in billets)
    dt_str = timezone.localtime(ev.date_debut).strftime('%d/%m/%Y à %H:%M')

    subject = f"🎫 Votre Billet Officiel — {ev.titre} ({reservation.reference})"
    text_body = (
        f"Bonjour {reservation.nom_complet},\n\n"
        f"Votre réservation {reservation.reference} est confirmée !\n"
        f"Événement : {ev.titre}\n"
        f"Lieu : {ev.lieu.nom} ({ev.lieu.adresse})\n"
        f"Date : {dt_str}\n"
        f"Titulaire(s) : {noms_str}\n\n"
        f"Vous trouverez en pièce jointe votre Billet PDF Officiel certifié et signé par l'organisateur, "
        f"contenant votre QR Code unique d'accès ainsi que le dossier complet de l'événement.\n\n"
        f"À très bientôt sur TunisSpot !"
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;background:#ffffff;border-radius:18px;overflow:hidden;border:1px solid #e2e8f0;">
        <div style="background:#0f172a;padding:24px 28px;border-bottom:3px solid #d4af37;">
            <p style="color:#fbbf24;font-size:11px;font-weight:bold;letter-spacing:2px;margin:0;">TUNISSPOT • PASS OFFICIEL CONFIRMÉ</p>
            <h1 style="color:#ffffff;font-size:22px;margin:8px 0 4px;">{ev.titre}</h1>
            <p style="color:#cbd5e1;font-size:13px;margin:0;">📍 {ev.lieu.nom} — {dt_str}</p>
        </div>
        <div style="padding:24px 28px;color:#1e293b;">
            <p>Bonjour <strong>{reservation.nom_complet}</strong>,</p>
            <p>Votre adresse email a été vérifiée avec succès. Votre réservation <strong>{reservation.reference}</strong> est officiellement validée.</p>
            <div style="background:#fffbeb;border:1px solid #f59e0b;border-radius:12px;padding:16px;margin:18px 0;">
                <p style="margin:0 0 6px;font-size:12px;color:#92400e;font-weight:bold;">BILLETS ÉMIS ({len(billets)}) :</p>
                <p style="margin:0;font-size:14px;font-weight:bold;color:#0f172a;">{noms_str}</p>
            </div>
            <p style="font-size:13px;color:#475569;">📎 <strong>Pièce jointe :</strong> Votre Billet PDF Officiel (design exclusif signé par l'organisateur + QR Code + Dossier complet de l'événement).</p>
        </div>
    </div>
    """

    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[reservation.email],
        )
        msg.attach_alternative(html_body, "text/html")
        filename = f"Billet_TunisSpot_{reservation.reference}.pdf"
        msg.attach(filename, pdf_bytes, 'application/pdf')
        msg.send(fail_silently=False)
        reservation.email_billet_envoye = True
        reservation.save(update_fields=['email_billet_envoye'])
        return {'ok': True, 'mode': 'smtp' if getattr(settings, 'EMAIL_IS_REAL_SMTP', False) else 'filebased'}
    except Exception as exc:
        logger.error("Erreur envoi Billet PDF par Email: %s", exc)
        return {'ok': False, 'error': str(exc)}


# =============================================================================
# MÉTIERS MODULE 6 : EXPIRATION OFFRES, CODE PROMO, CONFLITS, RAPPELS & STATS
# =============================================================================

def sync_expired_offres() -> int:
    """Désactive automatiquement les offres dont la date de fin est dépassée."""
    from .models import OffrePromotion

    today = timezone.localdate()
    return OffrePromotion.objects.filter(est_active=True, date_fin__lt=today).update(est_active=False)


def find_overlapping_events(lieu, date_debut, date_fin, exclude_pk=None):
    """Retourne les événements du même lieu dont le créneau horaire chevauche [date_debut, date_fin]."""
    from .models import Evenement

    if not lieu or not date_debut or not date_fin:
        return Evenement.objects.none()
    qs = Evenement.objects.filter(
        lieu=lieu,
        date_debut__lt=date_fin,
        date_fin__gt=date_debut,
    )
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs


def valider_et_appliquer_code_promo(lieu, code_promo: str, prix_unitaire: float, quantite: int = 1) -> dict:
    """Valide un code promo actif sur un lieu et calcule le tarif remisé."""
    from .models import OffrePromotion

    code_norm = (code_promo or '').strip().upper()
    prix_init = round(float(prix_unitaire or 0) * max(1, int(quantite or 1)), 2)
    if not code_norm:
        return {
            'ok': False,
            'offre': None,
            'prix_initial': prix_init,
            'prix_final': prix_init,
            'economie': 0.0,
            'reduction': 0,
            'message': "Veuillez saisir un code promo.",
        }

    today = timezone.localdate()
    offre = (
        OffrePromotion.objects.filter(
            lieu=lieu,
            code_promo__iexact=code_norm,
            est_active=True,
            date_debut__lte=today,
            date_fin__gte=today,
        )
        .order_by('-reduction_pourcentage')
        .first()
    )
    if not offre:
        return {
            'ok': False,
            'offre': None,
            'prix_initial': prix_init,
            'prix_final': prix_init,
            'economie': 0.0,
            'reduction': 0,
            'message': f"Code promo « {code_norm} » invalide, expiré ou non applicable à cet établissement.",
        }

    reduction = max(0, min(95, int(offre.reduction_pourcentage or 0)))
    prix_final = round(prix_init * (1.0 - reduction / 100.0), 2)
    economie = round(prix_init - prix_final, 2)
    return {
        'ok': True,
        'offre': offre,
        'prix_initial': prix_init,
        'prix_final': prix_final,
        'economie': economie,
        'reduction': reduction,
        'message': f"Code « {code_norm} » appliqué (-{reduction}%) : économie de {economie:.2f} DT.",
    }


def compute_event_engagement_score(evenement) -> float:
    """Calcule un score d'attractivité (engagement fiche + niveau partenaire + taux de remplissage)."""
    from django.db.models import Sum
    from .models import Partenaire, StatistiqueFiche

    agg = StatistiqueFiche.objects.filter(lieu=evenement.lieu).aggregate(
        vues=Sum('nombre_vues'),
        itin=Sum('nombre_clics_itineraire'),
        favs=Sum('nombre_ajouts_favoris'),
        menus=Sum('nombre_clics_menu'),
    )
    vues = agg['vues'] or 0
    actions = (agg['itin'] or 0) + (agg['favs'] or 0) + (agg['menus'] or 0)
    taux_engagement = (actions / vues) * 100.0 if vues > 0 else 0.0

    partenaire_bonus = 0.0
    partenaire = Partenaire.objects.filter(nom__iexact=evenement.lieu.nom).first()
    if partenaire:
        tier_map = {'VIP': 30.0, 'PREMIUM': 15.0, 'STANDARD': 5.0}
        partenaire_bonus = tier_map.get(partenaire.type_abonnement, 0.0)

    score = taux_engagement + partenaire_bonus + (evenement.taux_remplissage * 0.5)
    if evenement.est_populaire:
        score += 10.0
    return round(score, 1)


def get_events_and_offers_analytics(events_qs=None, offres_qs=None) -> dict:
    """Calcule les KPIs de billetterie, engagement et offres promotionnelles."""
    from django.db.models import Count
    from .models import Billet, Evenement, OffrePromotion, ReservationBillet

    now = timezone.now()
    today = timezone.localdate()

    if events_qs is None:
        events_qs = Evenement.objects.all()
    if offres_qs is None:
        offres_qs = OffrePromotion.objects.all()

    events_list = list(events_qs.select_related('lieu'))
    total_events = len(events_list)
    events_a_venir = sum(1 for ev in events_list if ev.date_fin >= now)
    events_presque_complets = sum(1 for ev in events_list if ev.presque_complet)

    event_ids = [ev.id for ev in events_list]
    reservations_confirmees = ReservationBillet.objects.filter(
        evenement_id__in=event_ids,
        statut='CONFIRMEE',
    ).count() if event_ids else 0

    billets_qs = Billet.objects.filter(evenement_id__in=event_ids) if event_ids else Billet.objects.none()
    billets_emis = billets_qs.filter(statut__in=['VALIDE', 'UTILISE']).count()
    billets_scannes = billets_qs.filter(statut='UTILISE').count()
    taux_presence = round((billets_scannes / billets_emis) * 100, 1) if billets_emis else 0.0

    ca_estime = round(
        sum(ev.places_reservees * float(ev.prix or 0) for ev in events_list),
        2,
    )
    remplissage_moyen = (
        round(sum(ev.taux_remplissage for ev in events_list) / total_events, 1)
        if total_events
        else 0.0
    )

    offres_actives = offres_qs.filter(est_active=True, date_debut__lte=today, date_fin__gte=today).count()
    offres_expirent_bientot = offres_qs.filter(
        est_active=True,
        date_fin__gte=today,
        date_fin__lte=today + timezone.timedelta(days=3),
    ).count()

    repartition_categories = list(
        events_qs.values('categorie').annotate(total=Count('id')).order_by('-total')
    )

    return {
        'total_events': total_events,
        'events_a_venir': events_a_venir,
        'events_presque_complets': events_presque_complets,
        'reservations_confirmees': reservations_confirmees,
        'billets_emis': billets_emis,
        'billets_scannes': billets_scannes,
        'taux_presence': taux_presence,
        'ca_estime': ca_estime,
        'remplissage_moyen': remplissage_moyen,
        'offres_actives': offres_actives,
        'offres_expirent_bientot': offres_expirent_bientot,
        'repartition_categories': repartition_categories,
    }


def send_j_minus_1_reminders(evenement=None) -> dict:
    """
    Envoie un rappel (Email + Notification interne) aux participants ayant une réservation
    CONFIRMEE pour un événement ciblé ou pour tous les événements démarrant dans les prochaines 24h.
    """
    from .models import Evenement, ReservationBillet
    from users.models import Notification

    now = timezone.now()
    if evenement is not None:
        target_events = [evenement]
    else:
        target_events = list(
            Evenement.objects.filter(
                date_debut__gte=now,
                date_debut__lte=now + timezone.timedelta(hours=24),
            ).select_related('lieu')
        )

    sent_emails = 0
    sent_notifs = 0
    skipped = 0

    for ev in target_events:
        dt_str = timezone.localtime(ev.date_debut).strftime('%d/%m/%Y à %H:%M')
        reservations = ReservationBillet.objects.filter(
            evenement=ev,
            statut='CONFIRMEE',
        ).select_related('utilisateur')

        for res in reservations:
            titre_notif = f"Rappel J-1 : {ev.titre}"
            if res.utilisateur_id and Notification.objects.filter(
                user_id=res.utilisateur_id,
                titre=titre_notif,
                lien=f"/evenements/{ev.id}/",
            ).exists():
                skipped += 1
                continue

            subject = f"⏰ Rappel J-1 : {ev.titre} ({dt_str})"
            text_body = (
                f"Bonjour {res.nom_complet},\n\n"
                f"Votre événement « {ev.titre} » approche !\n"
                f"Date & Heure : {dt_str}\n"
                f"Lieu : {ev.lieu.nom} ({ev.lieu.adresse})\n"
                f"Référence réservation : {res.reference} ({res.quantite} billet(s))\n\n"
                f"Présentez votre QR Code à l'entrée. À très vite sur TunisSpot !"
            )
            try:
                msg = EmailMultiAlternatives(
                    subject=subject,
                    body=text_body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[res.email],
                )
                msg.send(fail_silently=False)
                sent_emails += 1
            except Exception as exc:
                logger.warning("Rappel J-1 email échoué pour %s: %s", res.reference, exc)

            if res.utilisateur_id:
                Notification.objects.create(
                    user_id=res.utilisateur_id,
                    titre=titre_notif,
                    message=f"N'oubliez pas : {ev.titre} a lieu le {dt_str} à {ev.lieu.nom} (Réf: {res.reference}).",
                    lien=f"/evenements/{ev.id}/",
                )
                sent_notifs += 1

    return {
        'events_count': len(target_events),
        'sent_emails': sent_emails,
        'sent_notifs': sent_notifs,
        'skipped': skipped,
    }
