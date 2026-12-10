"""Exports PDF des utilisateurs (N4).
Les champs sont listés explicitement : jamais de mot de passe, de jeton ni de clé de session."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.db.models import Q
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from spots.services import _pdf_clean, _register_export_fonts

from .ia_gouts import profil_lisible
from .models import JournalActivite
from .recherche import statistiques

ENCRE, TEAL = colors.HexColor('#0F172A'), colors.HexColor('#0D9488')
BORDURE, FOND, GRIS = colors.HexColor('#CBD5E1'), colors.HexColor('#F8FAFC'), colors.HexColor('#475569')


class _CanvasNumerote(Canvas):
    """Canvas qui écrit « Page X / Y » une fois le nombre total de pages connu."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        police, _ = _register_export_fonts()
        for numero, page in enumerate(self._pages, 1):
            self.__dict__.update(page)
            self.setFont(police, 8)
            self.setFillColor(GRIS)
            self.drawString(15 * mm, 9 * mm, 'TunisSpot - Document interne confidentiel')
            self.drawRightString(self._pagesize[0] - 15 * mm, 9 * mm, f'Page {numero} / {len(self._pages)}')
            super().showPage()
        super().save()


class _Document:
    def __init__(self, titre, auteur, paysage=False):
        self.reg, self.gras = _register_export_fonts()
        self.titre, self.format = titre, landscape(A4) if paysage else A4
        self.largeur = self.format[0] - 30 * mm
        self.texte = ParagraphStyle('texte', fontName=self.reg, fontSize=8, leading=10, textColor=ENCRE, splitLongWords=1)
        self.entete = ParagraphStyle('entete', parent=self.texte, fontName=self.gras, textColor=colors.white)
        self.section = ParagraphStyle('section', parent=self.texte, fontName=self.gras, fontSize=11, leading=14,
                                      textColor=TEAL, spaceBefore=10, spaceAfter=4)
        grand = ParagraphStyle('titre', parent=self.texte, fontName=self.gras, fontSize=17, leading=22)
        self.elements = [
            self.p(titre, grand),
            self.p(f'Généré le {timezone.localtime():%d/%m/%Y à %H:%M} par {auteur.username}'),
        ]

    def p(self, valeur, style=None):
        # Les données saisies par les utilisateurs ne doivent pas être interprétées comme du balisage
        texte = '-' if valeur in (None, '') else valeur
        return Paragraph(escape(_pdf_clean(texte, self.reg)), style or self.texte)

    def titre_section(self, texte):
        self.elements.append(self.p(texte, self.section))

    def tableau(self, entetes, lignes, proportions):
        total = sum(proportions)
        donnees = [[self.p(e, self.entete) for e in entetes]] if entetes else []
        donnees += [[self.p(v) for v in ligne] for ligne in lignes]
        debut = 1 if entetes else 0
        table = Table(donnees, colWidths=[self.largeur * p / total for p in proportions], repeatRows=debut)
        style = [
            ('GRID', (0, 0), (-1, -1), 0.4, BORDURE), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ROWBACKGROUNDS', (0, debut), (-1, -1), [colors.white, FOND]),
        ]
        if entetes:
            style.append(('BACKGROUND', (0, 0), (-1, 0), ENCRE))
        table.setStyle(TableStyle(style))
        self.elements += [table, Spacer(1, 6)]

    def octets(self):
        tampon = BytesIO()
        SimpleDocTemplate(
            tampon, pagesize=self.format, title=self.titre, author='TunisSpot',
            leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
        ).build(self.elements, canvasmaker=_CanvasNumerote)
        return tampon.getvalue()


def _date(valeur):
    return f'{timezone.localtime(valeur):%d/%m/%Y %H:%M}' if valeur else '-'


def _risque(user):
    evaluation = getattr(user, 'evaluation_risque', None)
    return f'{evaluation.score}/100 ({evaluation.niveau_libelle})' if evaluation else 'Non évalué'


def liste_pdf(users, criteres, auteur, voit_risque):
    doc = _Document('Liste des utilisateurs', auteur, paysage=True)
    doc.elements += [
        doc.p(f'{len(users)} utilisateur(s) - ' + ' | '.join(f'{k} : {v}' for k, v in criteres)), Spacer(1, 8),
    ]
    entetes = ['ID', 'Identifiant', 'Nom', 'Email', 'Rôle', 'Statut', 'Inscription', 'Dernière activité', 'Avis', 'Points']
    proportions = [9, 25, 28, 44, 24, 18, 24, 24, 10, 13]
    if voit_risque:
        entetes.append('Risque IA')
        proportions.append(24)
    lignes = []
    for u in users:
        ligne = [u.pk, u.username, u.nom, u.email, u.get_role_display(), u.get_statut_compte_display(),
                 _date(u.date_inscription), _date(u.derniere_activite), u.nb_avis, u.points]
        lignes.append(ligne + [_risque(u)] if voit_risque else ligne)
    if lignes:
        doc.tableau(entetes, lignes, proportions)
    else:
        doc.elements.append(doc.p('Aucun utilisateur ne correspond aux filtres.'))
    return doc.octets()


def fiche_pdf(user, auteur, voit_risque, voit_journal):
    doc = _Document(f'Fiche utilisateur - {user.username}', auteur)
    doc.titre_section('Compte')
    compte = [
        ('ID', user.pk), ('Identifiant', user.username), ('Nom', user.nom), ('Email', user.email),
        ('Email vérifié', 'Oui' if user.email_verifie else 'Non'),
        ('Téléphone', user.telephone), ('Langue', user.get_langue_display()), ('Rôle', user.get_role_display()),
        ('Statut', user.get_statut_compte_display()),
        ('Inscription', _date(user.date_inscription)), ('Dernière connexion', _date(user.last_login)),
        ('Points', user.points), ('Titre', user.titre_explorateur),
        ('Guide local', 'Oui' if user.est_guide_local else 'Non'),
    ]
    if user.statut_compte == 'SUSPENDU':
        compte += [('Motif de suspension', user.suspension_motif),
                   ('Fin de suspension', _date(user.suspension_fin) if user.suspension_fin else 'Sans échéance')]
    doc.tableau(None, compte, [1, 2.5])

    doc.titre_section("Statistiques d'activité")
    doc.tableau(None, statistiques(user), [1, 2.5])

    preference = getattr(user, 'preference', None)
    if preference and preference.profil_ia:
        profil = profil_lisible(preference.profil_ia)
        doc.titre_section("Goûts déclarés (structurés par l'IA)")
        doc.tableau(None, [
            ('Aime', ', '.join(i['libelle'] for i in profil['aime'])),
            ('Évite', ', '.join(i['libelle'] for i in profil['evite'])),
            ('Budget', f"{profil['budget']} DT" if profil['budget'] else '-'),
            ('Quartiers', ', '.join(profil['quartiers'])),
        ], [1, 2.5])

    if voit_risque:
        doc.titre_section('Risque estimé par IA')
        evaluation = getattr(user, 'evaluation_risque', None)
        if evaluation:
            doc.elements += [doc.p(
                f'Score : {_risque(user)}, calculé le {_date(evaluation.date_calcul)} sur {evaluation.taille_population} comptes. '
                'Indication statistique à vérifier par un humain, jamais une preuve.'), Spacer(1, 4)]
            if evaluation.facteurs:
                doc.tableau(['Signal', 'Valeur', 'Part du score'],
                            [(f['libelle'], f['valeur'], f"{f['part']} %") for f in evaluation.facteurs], [4, 1, 1])
                doc.tableau(['Vérifications recommandées'], [(r,) for r in evaluation.recommandations], [1])
        else:
            doc.elements.append(doc.p('Compte non évalué.'))

    if voit_journal:
        doc.titre_section('Activité récente (20 dernières entrées)')
        journal = JournalActivite.objects.filter(Q(user=user) | Q(acteur=user)).select_related('acteur')[:20]
        if journal:
            doc.tableau(['Date', 'Action', 'Détail', 'Auteur'],
                        [(_date(j.date), j.get_action_display(), j.description, j.acteur.username if j.acteur else '-')
                         for j in journal], [2, 2.4, 5, 1.8])
        else:
            doc.elements.append(doc.p('Aucune activité enregistrée.'))
    return doc.octets()
