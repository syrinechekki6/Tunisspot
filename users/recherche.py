"""Recherche, filtres et tri des utilisateurs (N3), partagés par la liste et les exports PDF (N4)."""
from datetime import timedelta

from django import forms
from django.db.models import Avg, Count, F, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce, Greatest, Lower, NullIf
from django.utils import timezone

from .cycle_vie import lever_suspensions_expirees
from .models import EvaluationRisque, SessionUtilisateur, Utilisateur
from .permissions import RISQUE, a_permission

CLASSE_CHAMP = ('w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl '
                'focus:outline-none focus:border-indigo-500')


def _champ_date(label):
    return forms.DateField(label=label, required=False, widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))


class FiltreUtilisateursForm(forms.Form):
    ACTIVITE = (
        ('', 'Toute activité'),
        ('7', 'Actifs ces 7 derniers jours'),
        ('30', 'Actifs ces 30 derniers jours'),
        ('inactif30', 'Inactifs depuis plus de 30 jours'),
        ('jamais', 'Jamais connectés'),
    )
    RISQUE_CHOIX = (
        ('', 'Tous les risques'),
        ('ELEVE', 'Risque élevé'),
        ('MOYEN', 'Risque moyen'),
        ('FAIBLE', 'Risque faible'),
        ('AUCUN', 'Non évalué'),
    )
    TRIS = {
        '-inscription': ('Inscription (récents)', F('date_inscription').desc()),
        'inscription': ('Inscription (anciens)', F('date_inscription').asc()),
        'nom': ('Nom (A-Z)', F('nom_tri').asc()),
        '-nom': ('Nom (Z-A)', F('nom_tri').desc()),
        '-points': ('Points (décroissant)', F('points').desc()),
        'points': ('Points (croissant)', F('points').asc()),
        '-activite': ('Dernière activité (récente)', F('derniere_activite').desc(nulls_last=True)),
        'activite': ('Dernière activité (ancienne)', F('derniere_activite').asc(nulls_last=True)),
        '-avis': ("Nombre d'avis", F('nb_avis').desc()),
        '-risque': ('Risque IA (décroissant)', F('evaluation_risque__score').desc(nulls_last=True)),
        'risque': ('Risque IA (croissant)', F('evaluation_risque__score').asc(nulls_last=True)),
    }
    TRI_DEFAUT = '-inscription'

    q = forms.CharField(label='Recherche', required=False, max_length=100, widget=forms.TextInput(
        attrs={'placeholder': 'Nom, identifiant, email, téléphone ou ID'}))
    role = forms.ChoiceField(label='Rôle', required=False, choices=(('', 'Tous les rôles'),) + Utilisateur.ROLE_CHOICES)
    statut = forms.ChoiceField(
        label='Statut', required=False, choices=(('', 'Tous les statuts'),) + Utilisateur.STATUT_COMPTE_CHOICES)
    activite = forms.ChoiceField(label='Activité', required=False, choices=ACTIVITE)
    inscrit_du = _champ_date('Inscrit à partir du')
    inscrit_au = _champ_date("Inscrit jusqu'au")
    risque = forms.ChoiceField(label='Risque IA', required=False, choices=RISQUE_CHOIX)
    tri = forms.ChoiceField(label='Trier par', required=False)

    def __init__(self, data, voir_risque):
        super().__init__(data)
        self.fields['tri'].choices = [
            (code, libelle) for code, (libelle, _) in self.TRIS.items() if voir_risque or 'risque' not in code
        ]
        if not voir_risque:
            del self.fields['risque']
        for champ in self.fields.values():
            champ.widget.attrs['class'] = CLASSE_CHAMP


def annoter(qs):
    derniere_session = Subquery(
        SessionUtilisateur.objects.filter(user=OuterRef('pk')).order_by().values('user')
        .annotate(m=Max('derniere_activite')).values('m')
    )
    return qs.select_related('evaluation_risque').annotate(
        nb_avis=Count('avis', distinct=True),
        nom_tri=Lower(Coalesce(NullIf('nom', Value('')), 'username')),
        _session=derniere_session,
    ).annotate(
        derniere_activite=Greatest(Coalesce('last_login', '_session'), Coalesce('_session', 'last_login')),
    )


def filtrer_utilisateurs(parametres, acteur):
    """Retourne (queryset, formulaire, critères lisibles). Une valeur invalide est ignorée et signalée par le formulaire."""
    lever_suspensions_expirees()
    form = FiltreUtilisateursForm(parametres, voir_risque=a_permission(acteur, RISQUE))
    form.is_valid()
    c = form.cleaned_data
    qs = annoter(Utilisateur.objects.all())

    for mot in (c.get('q') or '').split():
        condition = (
            Q(username__icontains=mot) | Q(nom__icontains=mot) | Q(email__icontains=mot) | Q(telephone__icontains=mot)
            | Q(first_name__icontains=mot) | Q(last_name__icontains=mot)
        )
        if mot.isascii() and mot.isdigit() and len(mot) < 10:
            condition |= Q(pk=int(mot))
        qs = qs.filter(condition)
    if c.get('role'):
        qs = qs.filter(role=c['role'])
    if c.get('statut'):
        qs = qs.filter(statut_compte=c['statut'])
    if c.get('inscrit_du'):
        qs = qs.filter(date_inscription__date__gte=c['inscrit_du'])
    if c.get('inscrit_au'):
        qs = qs.filter(date_inscription__date__lte=c['inscrit_au'])

    activite = c.get('activite')
    if activite == 'jamais':
        qs = qs.filter(derniere_activite__isnull=True)
    elif activite == 'inactif30':
        qs = qs.filter(derniere_activite__lt=timezone.now() - timedelta(days=30))
    elif activite:
        qs = qs.filter(derniere_activite__gte=timezone.now() - timedelta(days=int(activite)))

    risque = c.get('risque')
    moyen, eleve = EvaluationRisque.SEUIL_MOYEN, EvaluationRisque.SEUIL_ELEVE
    if risque == 'ELEVE':
        qs = qs.filter(evaluation_risque__score__gte=eleve)
    elif risque == 'MOYEN':
        qs = qs.filter(evaluation_risque__score__gte=moyen, evaluation_risque__score__lt=eleve)
    elif risque == 'FAIBLE':
        qs = qs.filter(evaluation_risque__score__lt=moyen)
    elif risque == 'AUCUN':
        qs = qs.filter(evaluation_risque__isnull=True)

    tri = c.get('tri') or form.TRI_DEFAUT
    return qs.order_by(form.TRIS[tri][1], 'pk'), form, _criteres(form, tri)


def _criteres(form, tri):
    lignes = []
    for nom, champ in form.fields.items():
        valeur = form.cleaned_data.get(nom)
        if not valeur or nom == 'tri':
            continue
        if isinstance(champ, forms.ChoiceField):
            valeur = dict(champ.choices)[valeur]
        elif isinstance(champ, forms.DateField):
            valeur = f'{valeur:%d/%m/%Y}'
        lignes.append((champ.label, valeur))
    return lignes + [('Tri', form.TRIS[tri][0])]


def statistiques(user):
    """Statistiques d'activité réelles d'un compte."""
    from events.models import ReservationBillet
    from itineraries.models import ListeFavoris

    avis = user.avis.aggregate(n=Count('id'), moyenne=Avg('note'))
    favoris = ListeFavoris.lieux.through.objects.filter(listefavoris__user=user)
    return [
        ('Avis publiés', avis['n']),
        ('Note moyenne donnée', f"{avis['moyenne']:.1f} / 5" if avis['n'] else '-'),
        ('Photos ajoutées', user.photos.count()),
        ('Lieux gérés ou proposés', user.etablissements_geres.count()),
        ('Lieux favoris', favoris.values('lieu').distinct().count()),
        ('Itinéraires créés', user.itineraires.count()),
        ('Réservations', ReservationBillet.objects.filter(utilisateur=user).count()),
        ('Badges obtenus', user.badges.count()),
        ('Connexions enregistrées', user.journal.filter(action='CONNEXION').count()),
        ('Échecs de connexion', user.journal.filter(action='ECHEC_CONNEXION').count()),
    ]
