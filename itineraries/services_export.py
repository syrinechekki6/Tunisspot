"""Services d'export PDF (ReportLab) et iCalendar (.ics) pour Gestion5."""
import datetime
import io

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .services_ia import diagnostiquer_itineraire


class NumberedCanvas(canvas.Canvas):
    """Canvas ReportLab ajoutant le numéro de page 'Page X / Y' en pied de page."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_page_number(total_pages)
            super().showPage()
        super().save()

    def _draw_page_number(self, page_count):
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748b"))
        w, _ = self._pagesize
        self.drawRightString(w - 1.5 * cm, 1.0 * cm, f"TunisSpot • Page {self._pageNumber} / {page_count}")


def _styles():
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TS_Title",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        "TS_Sub",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "TS_Cell",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#1e293b"),
    )
    return title_style, sub_style, cell_style


def generer_pdf_itineraire(itineraire, include_diag=True):
    """Génère un PDF professionnel pour un itinéraire individuel (NON-IA-1 & N5)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.8 * cm)
    title_style, sub_style, cell_style = _styles()

    now_str = timezone.localtime().strftime("%d/%m/%Y à %H:%M")
    etapes = list(itineraire.etapes.select_related("lieu", "lieu__categorie", "lieu__quartier", "evenement").order_by("ordre"))

    elements = [
        Paragraph(f"TunisSpot — Itinéraire #{itineraire.id} : {itineraire.titre}", title_style),
        Paragraph(
            f"Généré le {now_str} | Créé par : {itineraire.user.nom or itineraire.user.username} | "
            f"Date sortie : {itineraire.date.strftime('%d/%m/%Y')} | Statut : {itineraire.get_statut_display()}",
            sub_style,
        ),
    ]

    meta_data = [
        ["Budget prévu", "Durée totale", "Mode principal", "Nombre d'étapes", "Visibilité"],
        [
            f"{itineraire.budget} DT",
            f"{itineraire.duree_totale} min",
            itineraire.get_mode_transport_display(),
            str(len(etapes)),
            "Public" if itineraire.est_public else "Privé",
        ],
    ]
    meta_table = Table(meta_data, colWidths=[3.2 * cm, 3.0 * cm, 5.2 * cm, 3.3 * cm, 3.0 * cm])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0d9488")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f8fafc")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.extend([meta_table, Spacer(1, 0.5 * cm)])

    if itineraire.description:
        elements.extend([Paragraph(f"<b>Description :</b> {itineraire.description}", cell_style), Spacer(1, 0.4 * cm)])

    rows = [["#", "Horaire", "Lieu & Catégorie", "Adresse", "Visite", "Trajet"]]
    for e in etapes:
        h = e.heure_arrivee.strftime("%H:%M") if e.heure_arrivee else "--:--"
        ev_txt = f"<br/><i>Événement : {e.evenement.titre}</i>" if e.evenement else ""
        lieu_p = Paragraph(f"<b>{e.lieu.nom}</b><br/>{e.lieu.categorie.libelle}{ev_txt}", cell_style)
        adr_p = Paragraph(e.lieu.adresse or "", cell_style)
        rows.append([
            str(e.ordre),
            h,
            lieu_p,
            adr_p,
            f"{e.duree_visite} min",
            f"{e.duree_trajet} min ({e.get_mode_transport_display()}, {e.distance} km)",
        ])

    if len(rows) == 1:
        rows.append(["-", "-", Paragraph("Aucune étape enregistrée.", cell_style), "-", "-", "-"])

    step_table = Table(rows, colWidths=[0.9 * cm, 1.6 * cm, 5.5 * cm, 4.7 * cm, 1.6 * cm, 3.4 * cm], repeatRows=1)
    step_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(step_table)

    if include_diag and etapes:
        diag = diagnostiquer_itineraire(itineraire)
        elements.append(Spacer(1, 0.5 * cm))
        elements.append(Paragraph(
            f"<b>Synthèse Diagnostic IA :</b> Score de cohérence {diag['score_coherence']}/100 | "
            f"Budget réel estimé : {diag['budget_estime']} DT (Lieux : {diag['cout_lieux']} DT, Transports : {diag['cout_transport']} DT) | "
            f"Anomalies détectées : {len(diag['anomalies'])}",
            cell_style,
        ))
        for a in diag["anomalies"][:5]:
            elements.append(Paragraph(f"• [{a['severity'].upper()}] {a['message']}", cell_style))

    doc.build(elements, canvasmaker=NumberedCanvas)
    return buf.getvalue()


def generer_pdf_liste_itineraires(itineraires, filtres_actifs=None):
    """Génère un rapport PDF groupé filtré pour les administrateurs (N5)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4), leftMargin=1.2 * cm, rightMargin=1.2 * cm, topMargin=1.3 * cm, bottomMargin=1.6 * cm
    )
    title_style, sub_style, cell_style = _styles()

    itins = list(itineraires)
    now_str = timezone.localtime().strftime("%d/%m/%Y à %H:%M")
    filtres_txt = ", ".join(f"{k}: {v}" for k, v in (filtres_actifs or {}).items() if v) or "Aucun filtre (tous)"

    total = len(itins)
    avg_budget = round(sum(float(i.budget or 0) for i in itins) / total, 2) if total else 0
    avg_dur = round(sum(int(i.duree_totale or 0) for i in itins) / total) if total else 0
    total_etapes = sum(i.etapes.count() for i in itins)

    elements = [
        Paragraph("TunisSpot — Export Administrateur des Itinéraires (Gestion5)", title_style),
        Paragraph(f"Généré le {now_str} | Filtres appliqués : {filtres_txt}", sub_style),
    ]

    stats_data = [
        ["Itinéraires exportés", "Total d'étapes", "Budget moyen", "Durée moyenne"],
        [str(total), str(total_etapes), f"{avg_budget} DT", f"{avg_dur} min"],
    ]
    stats_table = Table(stats_data, colWidths=[6.5 * cm, 6.5 * cm, 6.5 * cm, 6.5 * cm])
    stats_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0d9488")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f0fdfa")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#99f6e4")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.extend([stats_table, Spacer(1, 0.5 * cm)])

    rows = [["ID", "Titre", "Utilisateur", "Date", "Statut", "Durée", "Budget", "Transport", "Étapes", "Score IA"]]
    for i in itins:
        diag = diagnostiquer_itineraire(i)
        rows.append([
            str(i.id),
            Paragraph(i.titre, cell_style),
            i.user.username,
            i.date.strftime("%d/%m/%Y"),
            i.get_statut_display(),
            f"{i.duree_totale} min",
            f"{i.budget} DT",
            i.get_mode_transport_display(),
            str(i.etapes.count()),
            f"{diag['score_coherence']}/100",
        ])

    if len(rows) == 1:
        rows.append(["-", Paragraph("Aucun itinéraire correspondant aux filtres.", cell_style), "-", "-", "-", "-", "-", "-", "-", "-"])

    table = Table(
        rows,
        colWidths=[1.1 * cm, 6.2 * cm, 2.6 * cm, 2.2 * cm, 2.0 * cm, 2.0 * cm, 2.0 * cm, 4.2 * cm, 1.5 * cm, 2.2 * cm],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(table)

    doc.build(elements, canvasmaker=NumberedCanvas)
    return buf.getvalue()


def generer_ics_itineraire(itineraire):
    """Génère un fichier iCalendar (.ics) conforme RFC 5545 pour les étapes de l'itinéraire."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TunisSpot//Gestion5//FR",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{itineraire.titre}",
    ]
    base_date = itineraire.date or timezone.localdate()
    cur_dt = datetime.datetime.combine(base_date, datetime.time(9, 30))

    for e in itineraire.etapes.select_related("lieu", "evenement").order_by("ordre"):
        if e.heure_arrivee:
            start_dt = datetime.datetime.combine(base_date, e.heure_arrivee)
        else:
            start_dt = cur_dt
        end_dt = start_dt + datetime.timedelta(minutes=e.duree_visite or 60)
        cur_dt = end_dt + datetime.timedelta(minutes=e.duree_trajet or 15)

        summary = f"[{e.ordre}] {e.lieu.nom}"
        if e.evenement:
            summary += f" ({e.evenement.titre})"
        desc = f"Itinéraire: {itineraire.titre}\\nMode: {e.get_mode_transport_display()}"
        if e.notes:
            desc += f"\\nNotes: {e.notes}"

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:tunisspot-itin-{itineraire.id}-etape-{e.id}@tunisspot.tn",
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:{summary}",
            f"LOCATION:{e.lieu.adresse or e.lieu.nom}",
            f"DESCRIPTION:{desc}",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)
