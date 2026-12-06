import re
from django import forms
from .models import Evenement, OffrePromotion, ReservationBillet
from .services import find_overlapping_events


class EvenementForm(forms.ModelForm):
    date_debut = forms.DateTimeField(
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local', 'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}
        ),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%d/%m/%Y %H:%M']
    )
    date_fin = forms.DateTimeField(
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local', 'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}
        ),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%d/%m/%Y %H:%M']
    )
    est_populaire = forms.BooleanField(
        required=False,
        initial=True,
        label="Mettre en avant cet événement"
    )
    signature_organisateur = forms.CharField(
        required=False,
        widget=forms.HiddenInput(attrs={'id': 'id_signature_organisateur'})
    )
    signature_nom = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl',
            'placeholder': 'Nom du signataire affiché sur les billets'
        })
    )

    class Meta:
        model = Evenement
        fields = [
            'lieu', 'titre', 'description', 'programme_details',
            'date_debut', 'date_fin', 'image', 'prix', 'capacite_max',
            'categorie', 'theme_billet', 'est_populaire',
            'signature_organisateur', 'signature_nom'
        ]
        widgets = {
            'lieu': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'titre': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'Ex: Soirée Acoustique & Jazz'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 3, 'placeholder': "Détails de l'événement..."}),
            'programme_details': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 3, 'placeholder': "Ex: 19h30 Accueil • 20h30 Concert Live • Dress code chic..."}),
            'image': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'prix': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'step': 'any', 'min': '0'}),
            'capacite_max': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'min': '1', 'max': '50000'}),
            'categorie': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'theme_billet': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'est_populaire': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-rose-500 rounded border-slate-300 focus:ring-rose-400'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            from django.utils import timezone
            now = timezone.now()
            if not self.initial.get('date_debut'):
                self.initial['date_debut'] = (now + timezone.timedelta(days=1)).strftime('%Y-%m-%dT19:00')
            if not self.initial.get('date_fin'):
                self.initial['date_fin'] = (now + timezone.timedelta(days=1, hours=4)).strftime('%Y-%m-%dT23:00')

    def clean_signature_organisateur(self):
        sig = (self.cleaned_data.get('signature_organisateur') or '').strip()
        if not sig or not sig.startswith('data:image/png;base64,'):
            raise forms.ValidationError("Veuillez apposer votre signature manuscrite sur la zone blanche avant de publier l'événement.")
        return sig

    def clean(self):
        cleaned = super().clean()
        d1 = cleaned.get('date_debut')
        d2 = cleaned.get('date_fin')
        lieu = cleaned.get('lieu')
        if d1 and d2 and d2 <= d1:
            self.add_error('date_fin', "La date de fin doit être postérieure à la date de début.")
        elif lieu and d1 and d2:
            conflits = find_overlapping_events(lieu, d1, d2, exclude_pk=self.instance.pk)
            if conflits.exists():
                premier = conflits.first()
                self.add_error(
                    'date_debut',
                    f"Conflit d'horaire : l'événement « {premier.titre} » occupe déjà ce lieu sur ce créneau."
                )
        return cleaned


class ReservationBilletForm(forms.ModelForm):
    quantite = forms.IntegerField(
        min_value=1,
        max_value=6,
        initial=1,
        widget=forms.NumberInput(attrs={
            'class': 'w-full px-3.5 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-xl font-bold',
            'min': '1',
            'max': '6',
            'id': 'id_quantite'
        })
    )

    class Meta:
        model = ReservationBillet
        fields = ['nom_complet', 'email', 'telephone', 'quantite', 'noms_participants']
        widgets = {
            'nom_complet': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:bg-white outline-none',
                'placeholder': 'Ex: Amine Ben Salah (affiché sur le billet)'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'w-full px-3.5 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:bg-white outline-none',
                'placeholder': 'exemple@email.com (code OTP + billet PDF)'
            }),
            'telephone': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:bg-white outline-none',
                'placeholder': '+216 20 123 456'
            }),
            'noms_participants': forms.Textarea(attrs={
                'class': 'w-full px-3.5 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:border-teal-500 focus:bg-white outline-none',
                'rows': 3,
                'placeholder': 'Un nom par ligne (si vous réservez plusieurs billets)',
                'id': 'id_noms_participants'
            }),
        }

    def clean_telephone(self):
        tel = (self.cleaned_data.get('telephone') or '').strip()
        digits = re.sub(r'\D', '', tel)
        if len(digits) < 8 or len(digits) > 15:
            raise forms.ValidationError("Veuillez saisir un numéro de téléphone valide (ex: +216 20 123 456).")
        # Normalisation propre pour affichage/SMS tunisien si 8 chiffres
        if len(digits) == 8:
            return f"+216 {digits[:2]} {digits[2:5]} {digits[5:]}"
        return tel


class VerificationOTPForm(forms.Form):
    code_email = forms.CharField(
        max_length=6,
        min_length=6,
        label="Code de vérification reçu par Email",
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3.5 text-center text-2xl font-mono font-black tracking-[0.5em] bg-slate-50 border-2 border-slate-200 focus:border-indigo-500 rounded-2xl outline-none',
            'placeholder': '000000',
            'maxlength': '6',
            'autocomplete': 'one-time-code'
        })
    )


class OffrePromotionForm(forms.ModelForm):
    date_debut = forms.DateField(
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date', 'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}
        ),
        input_formats=['%Y-%m-%d', '%d/%m/%Y']
    )
    date_fin = forms.DateField(
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date', 'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}
        ),
        input_formats=['%Y-%m-%d', '%d/%m/%Y']
    )
    est_active = forms.BooleanField(
        required=False,
        initial=True,
        label="Activer immédiatement cette offre"
    )

    class Meta:
        model = OffrePromotion
        fields = ['lieu', 'titre', 'description', 'code_promo', 'reduction_pourcentage', 'date_debut', 'date_fin', 'est_active']
        widgets = {
            'lieu': forms.Select(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'titre': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl'}),
            'description': forms.Textarea(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'rows': 3}),
            'code_promo': forms.TextInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'placeholder': 'Ex: TUNISSPOT10'}),
            'reduction_pourcentage': forms.NumberInput(attrs={'class': 'w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl', 'min': '5', 'max': '90'}),
            'est_active': forms.CheckboxInput(attrs={'class': 'w-4 h-4 text-amber-500 rounded border-slate-300 focus:ring-amber-400'}),
        }

    def clean_code_promo(self):
        code = (self.cleaned_data.get('code_promo') or '').strip().upper()
        return code or None

    def clean_reduction_pourcentage(self):
        val = self.cleaned_data.get('reduction_pourcentage')
        if val is None or val < 5 or val > 90:
            raise forms.ValidationError("La réduction doit être comprise entre 5% et 90%.")
        return val

    def clean(self):
        cleaned = super().clean()
        d1 = cleaned.get('date_debut')
        d2 = cleaned.get('date_fin')
        lieu = cleaned.get('lieu')
        code = cleaned.get('code_promo')
        est_active = cleaned.get('est_active')
        if d1 and d2 and d2 < d1:
            self.add_error('date_fin', "La date de fin de l'offre ne peut pas être antérieure à la date de début.")
        if code and lieu and est_active:
            dup_qs = OffrePromotion.objects.filter(
                lieu=lieu,
                code_promo__iexact=code,
                est_active=True,
            )
            if self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                self.add_error('code_promo', f"Un code promo actif « {code} » existe déjà pour cet établissement.")
        return cleaned
