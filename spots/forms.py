from django import forms
from .models import Lieu, Plat, Avis, Photo, Revendication, Signalement
from .services import detecter_mots_hostiles, find_duplicate_lieux

class LieuForm(forms.ModelForm):
    image_principale = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'https://images.unsplash.com/... (URL de la photo, optionnelle)'})
    )

    def clean_image_principale(self):
        val = self.cleaned_data.get('image_principale')
        if not val or not val.strip():
            return 'https://images.unsplash.com/photo-1555396273-367ea4eb4db5?auto=format&fit=crop&w=800&q=80'
        return val.strip()

    def clean(self):
        cleaned = super().clean()
        if not self.instance.pk:
            nom = cleaned.get('nom')
            quartier = cleaned.get('quartier')
            lat = cleaned.get('latitude')
            lng = cleaned.get('longitude')
            doublons = find_duplicate_lieux(nom, quartier=quartier, latitude=lat, longitude=lng)
            if doublons:
                doublon = doublons[0]
                self.add_error(
                    'nom',
                    f"Doublon détecté : l'établissement « {doublon.nom} » existe déjà dans ce secteur. "
                    f"Vous pouvez consulter ou revendiquer la fiche existante."
                )
        return cleaned

    class Meta:
        model = Lieu
        fields = [
            'nom', 'categorie', 'quartier', 'adresse', 'latitude', 'longitude',
            'telephone', 'site_web', 'fourchette_prix', 'prix_moyen', 'horaires',
            'description', 'image_principale', 'wifi', 'terrasse', 'parking',
            'acces_pmr', 'vue_mer', 'climatisation', 'ambiance_romantique',
            'ambiance_famille', 'ambiance_amis', 'halal', 'vegetarien'
        ]
        widgets = {
            'nom': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:outline-none'}),
            'categorie': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:outline-none'}),
            'quartier': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:outline-none'}),
            'adresse': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:outline-none'}),
            'latitude': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'step': '0.0001'}),
            'longitude': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'step': '0.0001'}),
            'telephone': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'site_web': forms.URLInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'fourchette_prix': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'prix_moyen': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'horaires': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 4}),
            'image_principale': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
        }

class PlatForm(forms.ModelForm):
    class Meta:
        model = Plat
        fields = ['nom', 'categorie_plat', 'prix', 'description', 'photo', 'est_populaire']
        widgets = {
            'nom': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'categorie_plat': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'prix': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'step': '0.5', 'min': '0'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 3}),
            'photo': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'https://images.unsplash.com/... (URL photo du plat)'}),
            'est_populaire': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-amber-500 rounded border-slate-300 focus:ring-amber-400'}),
        }

class PhotoForm(forms.ModelForm):
    def clean_url(self):
        url = (self.cleaned_data.get('url') or '').strip()
        if not url.startswith(('http://', 'https://', '/')):
            raise forms.ValidationError("Veuillez fournir une URL d'image valide (http://, https:// ou chemin local).")
        return url

    def clean_legende(self):
        return (self.cleaned_data.get('legende') or '').strip()

    class Meta:
        model = Photo
        fields = ['url', 'legende']
        widgets = {
            'url': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'https://images.unsplash.com/... (URL de la photo)'}),
            'legende': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'Ex: Ambiance en terrasse, vue sur mer...'}),
        }

class AvisForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.hostile_words_detected = []

    def clean_commentaire(self):
        commentaire = self.cleaned_data.get('commentaire', '')
        mots_detectes = detecter_mots_hostiles(commentaire)
        if mots_detectes:
            self.hostile_words_detected = mots_detectes
            mots_affiches = ', '.join(f'« {mot} »' for mot in mots_detectes)
            raise forms.ValidationError(
                f"Votre commentaire contient un mot interdit ({mots_affiches}) qui ne respecte pas "
                "la charte de bonne conduite de TunisSpot. Veuillez modifier votre commentaire et réessayer."
            )
        return commentaire

    def clean(self):
        cleaned = super().clean()
        note = cleaned.get('note')
        criteres = [
            cleaned.get('note_qualite'),
            cleaned.get('note_service'),
            cleaned.get('note_prix'),
            cleaned.get('note_ambiance'),
        ]
        if note is not None and all(c is not None for c in criteres):
            moy = sum(criteres) / 4.0
            if abs(note - moy) > 2.0:
                self.add_error(
                    'note',
                    f"Incohérence de notation : votre note globale ({note}/5) s'écarte trop de la moyenne "
                    f"de vos critères détaillés ({moy:.1f}/5)."
                )
        return cleaned

    class Meta:
        model = Avis
        fields = ['note', 'note_qualite', 'note_service', 'note_prix', 'note_ambiance', 'commentaire']
        widgets = {
            'note': forms.Select(choices=[(i, f"{i} étoiles") for i in range(1, 6)], attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl font-bold'}),
            'note_qualite': forms.Select(choices=[(i, f"{i} / 5") for i in range(1, 6)], attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'note_service': forms.Select(choices=[(i, f"{i} / 5") for i in range(1, 6)], attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'note_prix': forms.Select(choices=[(i, f"{i} / 5") for i in range(1, 6)], attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'note_ambiance': forms.Select(choices=[(i, f"{i} / 5") for i in range(1, 6)], attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'commentaire': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 4, 'placeholder': 'Racontez votre expérience, les plats testés, l\'ambiance...'}),
        }

class RevendicationForm(forms.ModelForm):
    class Meta:
        model = Revendication
        fields = ['justificatif', 'telephone_contact']
        widgets = {
            'justificatif': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 4, 'placeholder': 'Indiquez votre fonction, le lien avec l\'établissement ou matricule fiscal...'}),
            'telephone_contact': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': '+216 ...'}),
        }

class SignalementForm(forms.ModelForm):
    class Meta:
        model = Signalement
        fields = ['motif', 'description']
        widgets = {
            'motif': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl font-semibold'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 4, 'placeholder': 'Expliquez en détail le problème rencontré...'}),
        }
