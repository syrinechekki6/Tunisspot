import json
import re

from django import forms

from spots.models import Lieu
from .models import LieuStation, Ligne, MoyenTransport, Perturbation, Station
from .reseau import BANDES_ACCESSIBILITE, PREFERENCES

CLASSE_CHAMP = 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'
OUI_NON = (('', 'Indifférent'), ('oui', 'Oui'), ('non', 'Non'))


class _Style:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for champ in self.fields.values():
            if not isinstance(champ.widget, forms.CheckboxInput):
                champ.widget.attrs['class'] = CLASSE_CHAMP


class FiltreForm(_Style, forms.Form):
    """Base des formulaires de recherche. `TRIS` associe un code à (libellé, champs de tri)."""
    TRIS = {}

    q = forms.CharField(label='Recherche', required=False, max_length=100)
    tri = forms.ChoiceField(label='Trier par', required=False)

    def __init__(self, data):
        super().__init__(data)
        self.fields['tri'].choices = [(code, libelle) for code, (libelle, _) in self.TRIS.items()]
        self.order_fields([n for n in self.fields if n != 'tri'] + ['tri'])


class FiltreStations(FiltreForm):
    TRIS = {
        'ligne': ('Ligne puis position', ('ligne__code', 'ordre')),
        'nom': ('Nom (A-Z)', ('nom',)),
        '-nom': ('Nom (Z-A)', ('-nom',)),
        'type': ('Type', ('type', 'nom')),
        '-dessertes': ('Lieux desservis (décroissant)', ('-nb_lieux', 'nom')),
    }
    type = forms.ChoiceField(label='Type', required=False, choices=(('', 'Tous les types'),) + Station.TYPE_CHOICES)
    ligne = forms.ModelChoiceField(label='Ligne', required=False, queryset=Ligne.objects.order_by('code'),
                                   empty_label='Toutes les lignes')
    sans_ligne = forms.ChoiceField(label='Sans ligne', required=False, choices=OUI_NON)


class FiltreLignes(FiltreForm):
    TRIS = {
        'code': ('Code (A-Z)', ('code',)),
        'nom': ('Nom (A-Z)', ('nom',)),
        '-stations': ('Nombre de stations (décroissant)', ('-nb_stations', 'code')),
        'stations': ('Nombre de stations (croissant)', ('nb_stations', 'code')),
        'frequence': ('Fréquence en pointe (la plus élevée)', ('frequence_pointe_min', 'code')),
        'premier': ('Premier départ (le plus tôt)', ('premier_depart', 'code')),
    }
    moyen = forms.ModelChoiceField(label='Moyen de transport', required=False,
                                   queryset=MoyenTransport.objects.order_by('nom'), empty_label='Tous les moyens')
    avec_trace = forms.ChoiceField(label='Tracé dessiné', required=False, choices=OUI_NON)


class FiltreMoyens(FiltreForm):
    TRIS = {
        'nom': ('Nom (A-Z)', ('nom',)),
        '-vitesse': ('Vitesse (décroissante)', ('-vitesse_moyenne_kmh', 'nom')),
        'tarif': ('Tarif de base (croissant)', ('tarif_base_tnd', 'nom')),
        '-tarif': ('Tarif de base (décroissant)', ('-tarif_base_tnd', 'nom')),
        'km': ('Tarif au km (croissant)', ('tarif_km_tnd', 'nom')),
    }
    ecologique = forms.ChoiceField(label='Écologique', required=False, choices=OUI_NON)
    tarif_max = forms.FloatField(label='Tarif de base maximum (DT)', required=False, min_value=0)


class FiltreDessertes(FiltreForm):
    TRIS = {
        'distance': ('Distance (croissante)', ('distance_metres', 'lieu__nom')),
        '-distance': ('Distance (décroissante)', ('-distance_metres', 'lieu__nom')),
        'lieu': ('Lieu (A-Z)', ('lieu__nom', 'distance_metres')),
        'station': ('Station (A-Z)', ('station__nom', 'distance_metres')),
    }
    station = forms.ModelChoiceField(label='Station', required=False, queryset=Station.objects.order_by('nom'),
                                     empty_label='Toutes les stations')
    distance_max = forms.IntegerField(label='Distance maximum (m)', required=False, min_value=0)


class FiltreTrajets(FiltreForm):
    TRIS = {
        '-date': ('Date (récents)', ('-date_recherche',)),
        'date': ('Date (anciens)', ('date_recherche',)),
        '-distance': ('Distance (décroissante)', ('-distance_km', '-date_recherche')),
        'distance': ('Distance (croissante)', ('distance_km', '-date_recherche')),
        'cout': ('Coût (croissant)', ('cout_estime_tnd', '-date_recherche')),
    }
    du = forms.DateField(label='Du', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    au = forms.DateField(label='Au', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    distance_min = forms.FloatField(label='Distance minimum (km)', required=False, min_value=0)
    distance_max = forms.FloatField(label='Distance maximum (km)', required=False, min_value=0)


class FiltrePerturbations(FiltreForm):
    TRIS = {
        '-debut': ('Début (récentes)', ('-debut',)),
        'debut': ('Début (anciennes)', ('debut',)),
        'fin': ('Fin prévue', ('fin', '-debut')),
        'type': ('Type', ('type', '-debut')),
        '-retard': ('Retard (décroissant)', ('-retard_minutes', '-debut')),
    }
    ETATS = (('', 'Tous les états'), ('en_cours', 'En cours'), ('a_venir', 'À venir'), ('terminee', 'Terminée'))
    type = forms.ChoiceField(label='Type', required=False, choices=(('', 'Tous les types'),) + Perturbation.TYPE_CHOICES)
    etat = forms.ChoiceField(label='État', required=False, choices=ETATS)
    ligne = forms.ModelChoiceField(label='Ligne', required=False, queryset=Ligne.objects.order_by('code'),
                                   empty_label='Toutes les lignes')


class MoyenTransportForm(_Style, forms.ModelForm):
    class Meta:
        model = MoyenTransport
        fields = ['nom', 'icone', 'vitesse_moyenne_kmh', 'tarif_base_tnd', 'tarif_km_tnd', 'confort',
                  'ecologique', 'co2_g_km', 'description']
        labels = {
            'nom': 'Nom', 'icone': 'Icône (Font Awesome)', 'vitesse_moyenne_kmh': 'Vitesse moyenne (km/h)',
            'tarif_base_tnd': 'Tarif de base (DT)', 'tarif_km_tnd': 'Tarif au km (DT)', 'confort': 'Confort',
            'ecologique': 'Écologique', 'co2_g_km': 'Émissions par voyageur (g CO2/km)', 'description': 'Description',
        }
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def clean_vitesse_moyenne_kmh(self):
        vitesse = self.cleaned_data['vitesse_moyenne_kmh']
        if not 0 < vitesse <= 350:
            raise forms.ValidationError('La vitesse doit être comprise entre 1 et 350 km/h.')
        return vitesse

    def clean(self):
        donnees = super().clean()
        for champ in ('tarif_base_tnd', 'tarif_km_tnd', 'co2_g_km'):
            if donnees.get(champ) is not None and donnees[champ] < 0:
                self.add_error(champ, 'La valeur ne peut pas être négative.')
        return donnees


class LigneForm(_Style, forms.ModelForm):
    class Meta:
        model = Ligne
        fields = ['code', 'nom', 'moyen_transport', 'couleur', 'premier_depart', 'dernier_depart',
                  'frequence_pointe_min', 'frequence_creuse_min', 'trace']
        labels = {'code': 'Code', 'nom': 'Nom', 'moyen_transport': 'Moyen de transport', 'couleur': 'Couleur',
                  'premier_depart': 'Premier départ', 'dernier_depart': 'Dernier départ',
                  'frequence_pointe_min': 'Fréquence en pointe (min)', 'frequence_creuse_min': 'Fréquence en creux (min)',
                  'trace': 'Tracé'}
        widgets = {
            'couleur': forms.TextInput(attrs={'type': 'color'}),
            'premier_depart': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'dernier_depart': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'trace': forms.HiddenInput,
        }

    def clean_code(self):
        code = self.cleaned_data['code'].strip().upper()
        if Ligne.objects.filter(code__iexact=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Une autre ligne utilise déjà ce code.')
        return code

    def clean_couleur(self):
        couleur = self.cleaned_data['couleur']
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', couleur):
            raise forms.ValidationError('Couleur attendue au format #RRGGBB.')
        return couleur

    def clean_trace(self):
        texte = (self.cleaned_data.get('trace') or '').strip()
        if not texte:
            return ''
        try:
            points = json.loads(texte)
            points = [[round(float(lat), 6), round(float(lng), 6)] for lat, lng in points]
        except (ValueError, TypeError):
            raise forms.ValidationError('Tracé illisible.')
        if len(points) < 2:
            raise forms.ValidationError('Un tracé compte au moins deux points.')
        if not all(-90 <= lat <= 90 and -180 <= lng <= 180 for lat, lng in points):
            raise forms.ValidationError('Le tracé contient des coordonnées invalides.')
        return json.dumps(points, separators=(',', ':'))

    def clean(self):
        donnees = super().clean()
        for champ in ('frequence_pointe_min', 'frequence_creuse_min'):
            valeur = donnees.get(champ)
            if valeur is not None and not 1 <= valeur <= 180:
                self.add_error(champ, 'La fréquence doit être comprise entre 1 et 180 minutes.')
        if donnees.get('premier_depart') and donnees.get('premier_depart') == donnees.get('dernier_depart'):
            self.add_error('dernier_depart', 'Le dernier départ doit différer du premier.')
        return donnees


class PerturbationForm(_Style, forms.ModelForm):
    class Meta:
        model = Perturbation
        fields = ['type', 'ligne', 'station', 'retard_minutes', 'debut', 'fin', 'motif']
        labels = {'type': 'Type', 'ligne': 'Ligne', 'station': 'Station', 'retard_minutes': 'Retard (min)',
                  'debut': 'Début', 'fin': 'Fin prévue (vide si inconnue)', 'motif': 'Motif'}
        widgets = {
            'debut': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'fin': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['ligne'].queryset = Ligne.objects.order_by('code')
        self.fields['station'].queryset = Station.objects.select_related('ligne').order_by('nom')
        self.fields['station'].label_from_instance = lambda s: f"{s.nom} ({s.ligne.code})" if s.ligne else s.nom
        self.fields['retard_minutes'].required = False

    def clean(self):
        donnees = super().clean()
        type_ = donnees.get('type')
        if type_ == 'FERMETURE':
            if not donnees.get('station'):
                self.add_error('station', 'Indiquez la station fermée.')
            donnees['ligne'] = None
        elif type_ in ('INTERRUPTION', 'RETARD'):
            if not donnees.get('ligne'):
                self.add_error('ligne', 'Indiquez la ligne concernée.')
            donnees['station'] = None
        if type_ == 'RETARD':
            if not donnees.get('retard_minutes'):
                self.add_error('retard_minutes', 'Indiquez le retard moyen constaté.')
            elif donnees['retard_minutes'] > 180:
                self.add_error('retard_minutes', 'Un retard de plus de 3 heures relève de l\'interruption.')
        else:
            donnees['retard_minutes'] = 0
        debut, fin = donnees.get('debut'), donnees.get('fin')
        if debut and fin and fin <= debut:
            self.add_error('fin', 'La fin doit être postérieure au début.')
        return donnees


class DepartsForm(_Style, forms.Form):
    station = forms.ModelChoiceField(label='Station', queryset=Station.objects.none(), empty_label='Choisir...')
    quand = forms.DateTimeField(label='À partir de', required=False,
                                widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))

    def __init__(self, data=None):
        super().__init__(data)
        self.fields['station'].queryset = (Station.objects.filter(ligne__isnull=False)
                                           .select_related('ligne').order_by('nom'))
        self.fields['station'].label_from_instance = lambda s: f"{s.nom} ({s.ligne.code})"


class DesserteForm(_Style, forms.ModelForm):
    class Meta:
        model = LieuStation
        fields = ['lieu', 'station', 'distance_metres', 'temps_marche_minutes']
        labels = {'lieu': 'Lieu', 'station': 'Station', 'distance_metres': 'Distance (m)',
                  'temps_marche_minutes': 'Temps de marche (min)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['lieu'].queryset = Lieu.objects.order_by('nom')
        self.fields['station'].queryset = Station.objects.order_by('nom')

    def clean(self):
        donnees = super().clean()
        for champ in ('distance_metres', 'temps_marche_minutes'):
            if donnees.get(champ) is not None and donnees[champ] <= 0:
                self.add_error(champ, 'La valeur doit être positive.')
        return donnees


def _choix_points():
    """Lieux actifs et stations proposés comme départ ou arrivée : (choix groupés, objets par clé)."""
    points, groupes = {}, []
    for titre, prefixe, objets in (
        ('Lieux', 'l', Lieu.objects.filter(statut='ACTIF').order_by('nom')),
        ('Stations', 's', Station.objects.order_by('nom')),
    ):
        choix = []
        for objet in objets:
            cle = f'{prefixe}{objet.pk}'
            points[cle] = objet
            choix.append((cle, objet.nom))
        groupes.append((titre, choix))
    return [('', 'Choisir...')] + groupes, points


class ItineraireForm(_Style, forms.Form):
    MODES = (('depart', 'Partir à'), ('arrivee', 'Arriver avant'))

    depart = forms.ChoiceField(label='Départ')
    arrivee = forms.ChoiceField(label='Arrivée')
    mode = forms.ChoiceField(label='Heure de', required=False, choices=MODES)
    quand = forms.DateTimeField(label='Heure (vide : partir maintenant)', required=False,
                                widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    marge = forms.IntegerField(label="Marge avant l'heure d'arrivée (min)", required=False, min_value=0, max_value=60)
    preference = forms.ChoiceField(label='Préférence', required=False)

    def __init__(self, data=None):
        super().__init__(data)
        choix, self.points = _choix_points()
        for nom in ('depart', 'arrivee'):
            self.fields[nom].choices = choix
        self.fields['preference'].choices = PREFERENCES

    def clean(self):
        donnees = super().clean()
        if donnees.get('depart') and donnees.get('depart') == donnees.get('arrivee'):
            raise forms.ValidationError("Le départ et l'arrivée doivent être différents.")
        if donnees.get('mode') == 'arrivee' and not donnees.get('quand'):
            self.add_error('quand', "Indiquez l'heure à laquelle vous devez arriver.")
        return donnees


class AccessibiliteForm(_Style, forms.Form):
    depart = forms.ChoiceField(label='Point de départ')
    quand = forms.DateTimeField(label='Partir à (vide : maintenant)', required=False,
                                widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    budget = forms.TypedChoiceField(label='Temps disponible', coerce=int, initial=30,
                                    choices=[(b, f'{b} min') for b in BANDES_ACCESSIBILITE])

    def __init__(self, data=None):
        super().__init__(data)
        self.fields['depart'].choices, self.points = _choix_points()


class SimulationForm(_Style, forms.Form):
    quand = forms.DateTimeField(label='Moment simulé', widget=forms.DateTimeInput(attrs={'type': 'datetime-local'},
                                                                                format='%Y-%m-%dT%H:%M'))
    rayon = forms.IntegerField(label='Rayon de desserte (m)', initial=1000, min_value=100, max_value=5000)
    ligne_frequence = forms.ModelChoiceField(label='Ligne dont la fréquence change', required=False,
                                             queryset=Ligne.objects.order_by('code'), empty_label='Aucune')
    frequence_pointe = forms.IntegerField(label='Nouvelle fréquence en pointe (min)', required=False,
                                          min_value=1, max_value=180)
    frequence_creuse = forms.IntegerField(label='Nouvelle fréquence en creux (min)', required=False,
                                          min_value=1, max_value=180)
    station_fermee = forms.ModelChoiceField(label='Station supprimée', required=False,
                                            queryset=Station.objects.none(), empty_label='Aucune')
    nouvelle_ligne = forms.ModelChoiceField(label='Nouvelle station sur la ligne', required=False,
                                            queryset=Ligne.objects.order_by('code'), empty_label='Aucune')
    nouvelle_nom = forms.CharField(label='Nom de la nouvelle station', required=False, max_length=150)
    nouvelle_latitude = forms.FloatField(label='Latitude', required=False, min_value=-90, max_value=90)
    nouvelle_longitude = forms.FloatField(label='Longitude', required=False, min_value=-180, max_value=180)

    def __init__(self, data=None, initial=None):
        super().__init__(data, initial=initial)
        self.fields['station_fermee'].queryset = Station.objects.select_related('ligne').order_by('nom')
        self.fields['station_fermee'].label_from_instance = (
            lambda s: f"{s.nom} ({s.ligne.code})" if s.ligne else s.nom)

    def clean(self):
        donnees = super().clean()
        if donnees.get('ligne_frequence') and not (donnees.get('frequence_pointe') or donnees.get('frequence_creuse')):
            self.add_error('frequence_pointe', 'Indiquez au moins une nouvelle fréquence.')
        nouvelle = [donnees.get(c) for c in ('nouvelle_ligne', 'nouvelle_nom', 'nouvelle_latitude', 'nouvelle_longitude')]
        if any(v not in (None, '') for v in nouvelle) and not all(v not in (None, '') for v in nouvelle):
            self.add_error('nouvelle_nom', 'Pour ajouter une station : ligne, nom et position (cliquez sur la carte).')
        if not (donnees.get('ligne_frequence') or donnees.get('station_fermee') or donnees.get('nouvelle_ligne')):
            raise forms.ValidationError('Le scénario ne contient aucune modification.')
        return donnees
