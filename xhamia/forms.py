import json
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.utils import timezone
from django.contrib.auth.models import User
from .models import BllokuFaturave  # noqa: E402
from .models import (
    ProfilStafi, Kategoria, Shtepia, PagesaAntaresia, PagesaFondi, Harxhimi, LlojiPageses,
    PagesaVarrezave, KonfigurimiVarrezave, KonfigurimiSistemit,
    MONEDHA_CHOICES, KURSI_PARACAKTUAR,
)


MUAJT = [
    (1, 'Janar'), (2, 'Shkurt'), (3, 'Mars'), (4, 'Prill'),
    (5, 'Maj'), (6, 'Qershor'), (7, 'Korrik'), (8, 'Gusht'),
    (9, 'Shtator'), (10, 'Tetor'), (11, 'Nëntor'), (12, 'Dhjetor'),
]


class LoginForm(forms.Form):
    username = forms.CharField(label='Emri i Përdoruesit', max_length=150)
    password = forms.CharField(label='Fjalëkalimi', widget=forms.PasswordInput)


class StafForm(forms.ModelForm):
    first_name = forms.CharField(label='Emri', max_length=100)
    last_name = forms.CharField(label='Mbiemri', max_length=100)
    email = forms.EmailField(label='Email')
    username = forms.CharField(label='Emri i Përdoruesit', max_length=150)
    password = forms.CharField(
        label='Fjalëkalimi', widget=forms.PasswordInput, required=False,
        help_text='Lëre bosh nëse nuk do ta ndryshosh.'
    )

    class Meta:
        model = ProfilStafi
        fields = ['nr_telefoni', 'pozita', 'rol', 'mund_regjistrojë_pagesa']
        labels = {
            'nr_telefoni': 'Nr. Telefoni',
            'pozita': 'Pozita në Xhami',
            'rol': 'Roli',
        }


class KategoriaForm(forms.ModelForm):
    class Meta:
        model = Kategoria
        fields = ['emri', 'pershkrimi', 'shuma_vjetore', 'shuma_vjetore_mkd', 'shuma_6mujore', 'shuma_3mujore',
                  'shuma_mujore', 'renditja', 'është_aktiv']
        labels = {
            'emri': 'Emri i Kategorisë',
            'pershkrimi': 'Përshkrimi',
            'shuma_vjetore': 'Shuma Vjetore (€)',
            'shuma_vjetore_mkd': 'Shuma Vjetore (den)',
            'shuma_6mujore': 'Shuma 6-Mujore (€)',
            'shuma_3mujore': 'Shuma 3-Mujore (€)',
            'shuma_mujore': 'Shuma Mujore (€)',
            'renditja': 'Renditja',
            'është_aktiv': 'Aktive',
        }
        widgets = {
            'pershkrimi': forms.Textarea(attrs={'rows': 2}),
        }


class ShtepiaForm(forms.ModelForm):
    class Meta:
        model = Shtepia
        fields = [
            'nr_shtepise', 'emri_kryefamiljarit', 'emri_prindit', 'mbiemri_kryefamiljarit',
            'nr_antareve_familjes', 'kategoria', 'viti_fillimit_antaresise',
            'paguar_deri_viti',
            'viti_fillimit_varrezave', 'varrezat_paguar_deri_viti',
            'email', 'nr_telefoni_kryesor', 'nr_telefoni_sporadik',
            'kontakt_sporadik_emri', 'kontakt_sporadik_email', 'kontakt_sporadik_telefoni',
            'shenime', 'është_aktiv',
        ]
        labels = {
            'viti_fillimit_antaresise': 'Antarësia Aktive nga Viti',
            'paguar_deri_viti': 'Paguar Deri Viti (Historik)',
            'viti_fillimit_varrezave': 'Varrezat Aktive nga Viti',
            'varrezat_paguar_deri_viti': 'Varrezat — Paguar Deri Viti (Historik)',
        }
        widgets = {
            'shenime': forms.Textarea(attrs={'rows': 2}),
        }


class ZgjedhjaShtepise(forms.Select):
    """<select> i shtëpive ku çdo opsion mban kontaktet (për t'i plotësuar vetë te forma).
    Ndërtohet direkt në Python (1150 opsione me shabllonin e Django-s zgjasin ~200 ms në çdo hapje të formës)."""

    def render(self, name, value, attrs=None, renderer=None):
        from django.forms.utils import flatatt
        from django.utils.html import escape as e
        from django.utils.safestring import mark_safe
        te_zgjedhura = {str(v) for v in (value if isinstance(value, (list, tuple)) else [value]) if v not in (None, '')}
        opsionet = []
        for vlera, etiketa in self.choices:
            sh = getattr(vlera, 'instance', None)
            v = str(getattr(vlera, 'value', vlera) if vlera != '' else '')
            shtese = ''
            if sh is not None:
                shtese = ''.join(f' {k}="{e(x or "")}"' for k, x in (
                    ('data-emri', sh.emri_kryefamiljarit), ('data-mbiemri', sh.mbiemri_kryefamiljarit),
                    ('data-tel', sh.nr_telefoni_kryesor), ('data-email', sh.email),
                    ('data-sp-emri', sh.kontakt_sporadik_emri), ('data-sp-tel', sh.kontakt_sporadik_telefoni),
                    ('data-sp-email', sh.kontakt_sporadik_email)))
            zgjedhur = ' selected' if v in te_zgjedhura else ''
            opsionet.append(f'<option value="{e(v)}"{zgjedhur}{shtese}>{e(etiketa)}</option>')   # si Django: selected pas value
        atributet = self.build_attrs(self.attrs, attrs)
        atributet['name'] = name
        return mark_safe(f'<select{flatatt(atributet)}>' + ''.join(opsionet) + '</select>')

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opsioni = super().create_option(name, value, label, selected, index, subindex, attrs)
        sh = getattr(value, 'instance', None)
        if sh is not None:
            opsioni['attrs'].update({
                'data-emri': sh.emri_kryefamiljarit, 'data-mbiemri': sh.mbiemri_kryefamiljarit,
                'data-tel': sh.nr_telefoni_kryesor, 'data-email': sh.email,
                'data-sp-emri': sh.kontakt_sporadik_emri, 'data-sp-tel': sh.kontakt_sporadik_telefoni,
                'data-sp-email': sh.kontakt_sporadik_email,
            })
        return opsioni


class _ShtepiteABC(forms.models.ModelChoiceIterator):
    """Zgjedhjet e shtëpive sipas alfabetit shqip (emri, prindi, mbiemri), jo sipas numrit."""

    def __iter__(self):
        from .fletorja import rendit_abc
        if self.field.empty_label is not None:
            yield ('', self.field.empty_label)
        for sh in rendit_abc(self.queryset):
            yield self.choice(sh)


class FushaShtepise(forms.ModelChoiceField):
    """Etiketa: "Jusuf Nuri Jashari — #0589 · Florijan · 070…" (sipas ABC) — që kërkimi të gjejë edhe sipas
    kontaktit sporadik dhe telefonit."""
    widget = ZgjedhjaShtepise
    iterator = _ShtepiteABC

    def __init__(self, **kwargs):
        kwargs.setdefault('queryset', Shtepia.objects.order_by('nr_shtepise'))
        super().__init__(**kwargs)

    def label_from_instance(self, sh):
        shtese = [x for x in (sh.kontakt_sporadik_emri, sh.nr_telefoni_kryesor) if x]
        return f"{sh.emri_i_plote} — #{sh.nr_shtepise}" + (f" · {' · '.join(shtese)}" if shtese else '')


class ShumaMonedhaMixin(forms.Form):
    """Shuma shkruhet në monedhën e pagesës (den, €, CHF, $). Ruhet ashtu siç u pagua, si dhe
    e konvertuar në den dhe € (për totalet). Kursi parazgjedhur merret nga faqja e konfigurimit."""
    FUSHA_EUR = None   # emri i fushës në model ku ruhet shuma në €

    shuma_hyrese = forms.DecimalField(
        label='Shuma', max_digits=12, decimal_places=2, min_value=Decimal('0.01'),
    )
    monedha = forms.ChoiceField(
        label='Paguar në', choices=MONEDHA_CHOICES, initial='EUR', widget=forms.RadioSelect,
    )
    kursi = forms.DecimalField(
        label='Kursi (sa denarë)', max_digits=8, decimal_places=4,
        min_value=Decimal('1'), required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.konfigurimi = KonfigurimiSistemit.merr()
        self.fields['kursi'].initial = self.konfigurimi.kursi_eur
        self.fields['monedha'].initial = 'MKD'
        self.kurset = {m: self.konfigurimi.kursi(m) for m, _ in MONEDHA_CHOICES}
        self.kurset_json = json.dumps({m: str(k) for m, k in self.kurset.items()})

    def clean(self):
        cd = super().clean()
        # Fatura e shënuar si e prishur (te Fletorja e bllokut) nuk mund të marrë pagesë
        if 'blloku' in self.fields and cd.get('nr_fatures'):
            from .models import FaturaEPrishur
            lloji = {'PagesaAntaresia': 'antaresia', 'PagesaVarrezave': 'varrezat', 'PagesaFondi': 'fondi'}.get(
                self._meta.model.__name__)
            if lloji and FaturaEPrishur.objects.filter(lloji=lloji, blloku=cd.get('blloku') or '',
                                                       nr_fatures=cd['nr_fatures']).exists():
                self.add_error('nr_fatures', 'Kjo faturë është shënuar si E PRISHUR te Fletorja e bllokut — '
                                             'përdorni numrin tjetër (ose hiqeni nga lista e të prishurave).')
        return cd

    def apliko_shumen(self, pagese):
        shuma, monedha = self.cleaned_data['shuma_hyrese'], self.cleaned_data['monedha']
        kursi_eur = self.konfigurimi.kursi_eur
        # Kursi i shkruar vlen për monedhën e pagesës; te denarët ai është kursi i euros.
        kursi = self.cleaned_data.get('kursi') or self.konfigurimi.kursi(monedha if monedha != 'MKD' else 'EUR')
        if monedha in ('EUR', 'MKD'):
            kursi_eur = kursi
        mkd = shuma if monedha == 'MKD' else shuma * kursi
        eur = shuma if monedha == 'EUR' else mkd / kursi_eur

        pagese.monedha = monedha
        pagese.shuma_monedhe = shuma
        pagese.kursi_denar = kursi
        pagese.shuma_mkd = mkd.quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        setattr(pagese, self.FUSHA_EUR, eur.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
        return pagese


def sugjero_faturen(model):
    """Faturat e bllokut të BFI-së janë njëra pas tjetrës — sugjero bllokun e fundit dhe numrin pasues.
    Kur ai bllok është mbushur (numri i fundit i regjistrit të blloqeve) ose dorëzuar: blloku i radhës në rezervë."""
    from . import blloqet
    lloji = {'PagesaAntaresia': 'antaresia', 'PagesaVarrezave': 'varrezat', 'PagesaFondi': 'fondi'}.get(model.__name__)
    for blloku, nr in model.objects.order_by('-data_regjistrimit').values_list('blloku', 'nr_fatures')[:20]:
        if nr and nr.isdigit():
            b = BllokuFaturave.objects.filter(lloji=lloji, blloku=blloku).first() if lloji else None
            if b is not None and blloqet.gjendja(b)['statusi'] in ('mbushur', 'dorezuar'):
                tjetri, nr_i_radhes = blloqet.blloku_i_radhes(lloji, blloku)
                if tjetri:
                    return tjetri.blloku, nr_i_radhes or ''
            return blloku, str(int(nr) + 1).zfill(len(nr))
    if lloji:   # pagesa e parë fare: blloku i parë në rezervë
        tjetri, nr_i_radhes = blloqet.blloku_i_radhes(lloji)
        if tjetri:
            return tjetri.blloku, nr_i_radhes or ''
    return '', ''


class VitetFormMixin(forms.Form):
    """Validon intervalin 'Nga viti — Deri viti' dhe që asnjë vit të mos jetë paguar më parë."""
    VITI_MIN, VITI_MAX = 1990, 2100
    MAX_VITE = 50

    def _vitet_e_paguara(self, shtepia, viti, viti_deri):
        raise NotImplementedError

    def clean(self):
        cd = super().clean()
        viti, viti_deri, shtepia = cd.get('viti'), cd.get('viti_deri'), cd.get('shtepia')
        if viti is None:
            return cd
        if not viti_deri:
            viti_deri = cd['viti_deri'] = viti
        if not (self.VITI_MIN <= viti <= self.VITI_MAX) or not (self.VITI_MIN <= viti_deri <= self.VITI_MAX):
            raise forms.ValidationError(f'Vitet duhet të jenë mes {self.VITI_MIN} dhe {self.VITI_MAX}.')
        if viti_deri < viti:
            self.add_error('viti_deri', '"Deri viti" nuk mund të jetë para "Nga viti".')
        elif viti_deri - viti + 1 > self.MAX_VITE:
            self.add_error('viti_deri', f'Një faturë mund të mbulojë më së shumti {self.MAX_VITE} vite.')
        elif shtepia:
            te_paguara = self._vitet_e_paguara(shtepia, viti, viti_deri)
            if te_paguara:
                self.add_error('viti', 'Këto vite janë paguar tashmë për këtë shtëpi: '
                               + ', '.join(str(v) for v in sorted(te_paguara)))
        return cd


def _vitet_e_mbuluara(pagesat, viti, viti_deri, paguar_deri):
    """Vitet në [viti, viti_deri] që janë paguar tashmë (me pagesa ose historikisht)."""
    te_paguara = {v for v in range(viti, viti_deri + 1) if paguar_deri and v <= paguar_deri}
    for nga, deri in pagesat.filter(viti__lte=viti_deri, viti_deri__gte=viti).values_list('viti', 'viti_deri'):
        te_paguara |= set(range(max(nga, viti), min(deri or nga, viti_deri) + 1))
    return te_paguara


def _decimal(vlera):
    try:
        return Decimal(str(vlera).replace(',', '.')) if str(vlera).strip() else None
    except Exception:
        return 'gabim'


def kufijte_json():
    """Kufijtë e kategorive dhe kurset për JavaScript-in e formës (që ta tregojë kategorinë e çdo viti)."""
    from .kategorite import kufijte
    k = KonfigurimiSistemit.merr()
    return json.dumps({
        'kufijte': [{'nr': x.nr, 'emri': x.kategoria.emri if x.kategoria else '', 'eur': str(x.eur), 'mkd': str(x.mkd)}
                    for x in kufijte(k.kursi_eur)],
        'kurset': {m: str(k.kursi(m)) for m, _ in MONEDHA_CHOICES},
    })


EURO_DENAR = 'EUR_MKD'


class PagesaAntaresiaForm(ShumaMonedhaMixin, VitetFormMixin, forms.ModelForm):
    FUSHA_EUR = 'shuma_paguar'
    shtepia = FushaShtepise(label='Shtëpia')
    shuma_2 = forms.DecimalField(
        label='Denarë', max_digits=12, decimal_places=2, min_value=Decimal('0.01'), required=False,
        help_text='Pjesa në denarë kur paguhet "Euro + Denar", p.sh. 150 € + 3.700 den.',
    )
    monedha_2 = forms.ChoiceField(label='Monedha e dytë', choices=MONEDHA_CHOICES, initial='MKD', required=False)
    vitet_shumat = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        k = self.konfigurimi
        self.tarifat_json = json.dumps({
            'kaluara': str(k.tarifa_vitet_kaluara), 'aktual': str(k.tarifa_viti_aktual),
            'viti': timezone.now().year, 'kursi_eur': str(k.kursi_eur),
        })
        self.kufijte_json = kufijte_json()
        # Opsioni i 5-të: pagesa me euro dhe denarë njëherësh (p.sh. 50 € + 1.300 den) — Myftinia pranon vetëm € dhe den
        self.fields['monedha'].choices = list(MONEDHA_CHOICES) + [(EURO_DENAR, 'Euro + Denar')]

    def _vitet_e_paguara(self, shtepia, viti, viti_deri):
        pagesat = shtepia.pagesat.all()
        if self.instance.pk:   # kur ndryshohet një pagesë, vitet e saj nuk llogariten si "të paguara më parë"
            pagesat = pagesat.exclude(pk=self.instance.pk)
        return _vitet_e_mbuluara(pagesat, viti, viti_deri, shtepia.paguar_deri_viti)

    @classmethod
    def per_ndryshim(cls, pagese, data=None):
        """Forma e mbushur me pagesën ekzistuese (shuma, monedhat, kursi, ndarja sipas viteve)."""
        euro_denar = pagese.monedha == 'EUR' and pagese.monedha_2 == 'MKD' and pagese.shuma_monedhe_2
        initial = {
            'shuma_hyrese': pagese.shuma_ne_monedhe, 'monedha': EURO_DENAR if euro_denar else pagese.monedha,
            'kursi': pagese.kursi_denar,
            'shuma_2': pagese.shuma_monedhe_2, 'monedha_2': pagese.monedha_2 or 'MKD',
            'vitet_shumat': json.dumps(pagese.vitet_shumat) if pagese.vitet_shumat else '',
        }
        return cls(data, instance=pagese, initial=initial)

    def clean(self):
        cd = super().clean()
        if cd.get('monedha') == EURO_DENAR:
            cd['monedha'], cd['monedha_2'] = 'EUR', 'MKD'
            if not cd.get('shuma_2'):
                self.add_error('shuma_2', 'Shkruani edhe denarët (ose zgjidhni vetëm "Euro").')
        monedha, shuma_2 = cd.get('monedha'), cd.get('shuma_2')
        if shuma_2:
            cd['monedha_2'] = cd.get('monedha_2') or 'MKD'
            if cd['monedha_2'] == monedha:
                self.add_error(None, 'Monedha e dytë duhet të jetë tjetër nga e para — për euro dhe denarë zgjidhni "Euro + Denar".')
        else:
            cd['monedha_2'] = ''
        cd['vitet_shumat'] = self._ndarja(cd)
        return cd

    def _ndarja(self, cd):
        """Ndarja sipas viteve nga JSON-i i formës: {"2024": {"EUR": "50"}, ...}. Totali i çdo monedhe
        duhet të jetë sa shuma e pagesës në atë monedhë."""
        teksti = (cd.get('vitet_shumat') or '').strip()
        viti, shuma = cd.get('viti'), cd.get('shuma_hyrese')
        if not teksti or not viti or not shuma or self.errors:
            return {}
        viti_deri = cd.get('viti_deri') or viti
        try:
            ndarja = json.loads(teksti)
            assert isinstance(ndarja, dict)
        except (ValueError, AssertionError):
            self.add_error(None, 'Shumat për çdo vit nuk u lexuan — provoni përsëri.')
            return {}
        pritet = {cd['monedha']: shuma}
        if cd.get('shuma_2'):
            pritet[cd['monedha_2']] = cd['shuma_2']
        rezultati, totalet = {}, {m: Decimal('0') for m in pritet}
        for v in range(viti, viti_deri + 1):
            vlerat = ndarja.get(str(v)) or {}
            for m, s in vlerat.items():
                if m not in pritet and _decimal(s) not in (None, 0):
                    self.add_error(None, f'Viti {v} ka shumë në {m}, por pagesa nuk ka pjesë në këtë monedhë.')
                    return {}
            rreshti = {}
            for m in pritet:
                s = _decimal(vlerat.get(m, ''))
                if s == 'gabim' or (s is not None and s < 0):
                    self.add_error(None, f'Shuma e vitit {v} nuk është numër i rregullt.')
                    return {}
                if s:
                    rreshti[m] = str(int(s)) if s == s.to_integral() else str(s)
                    totalet[m] += s
            if not rreshti:
                self.add_error(None, f'Shkruani shumën e vitit {v} (ose hiqni shenjën "Shuma ndryshon sipas viteve").')
                return {}
            rezultati[str(v)] = rreshti
        for m, total in totalet.items():
            if total != pritet[m]:
                from .models import formato_shumen
                self.add_error(None, f'Shumat e viteve japin {formato_shumen(total, m)}, por pagesa është '
                                     f'{formato_shumen(pritet[m], m)}. Ndreqni shumat që totali të përputhet.')
                return {}
        return rezultati

    def apliko_shumen(self, pagese):
        pagese = super().apliko_shumen(pagese)
        cd = self.cleaned_data
        pagese.vitet_shumat = cd.get('vitet_shumat') or {}
        shuma_2, monedha_2 = cd.get('shuma_2'), cd.get('monedha_2')
        if not shuma_2:
            pagese.monedha_2, pagese.shuma_monedhe_2 = '', None
            return pagese
        # kursi i euros: ai i shkruar te forma (kur pagesa e parë është në € ose den), ndryshe nga konfigurimi
        kursi_eur = pagese.kursi_denar if pagese.monedha in ('EUR', 'MKD') else self.konfigurimi.kursi_eur
        kursi_2 = kursi_eur if monedha_2 == 'EUR' else self.konfigurimi.kursi(monedha_2)
        mkd_2 = shuma_2 * kursi_2
        pagese.monedha_2, pagese.shuma_monedhe_2 = monedha_2, shuma_2
        pagese.shuma_mkd = (pagese.shuma_mkd + mkd_2).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        pagese.shuma_paguar = (pagese.shuma_paguar + mkd_2 / kursi_eur).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        return pagese

    class Meta:
        model = PagesaAntaresia
        fields = ['blloku', 'nr_fatures', 'shtepia', 'paguesi', 'viti', 'viti_deri', 'data_pageses', 'shenime']
        widgets = {
            'data_pageses': forms.DateInput(attrs={'type': 'date'}),
            'shenime': forms.Textarea(attrs={'rows': 2}),
        }
        labels = {
            'blloku': 'Blloku (4 shifra)',
            'nr_fatures': 'Nr. i Faturës (6 shifra)',
            'shtepia': 'Shtëpia',
            'paguesi': 'Paguar nga (opsionale)',
            'viti': 'Nga Viti',
            'viti_deri': 'Deri Viti',
            'data_pageses': 'Data e Pagesës',
            'shenime': 'Shënime',
        }


def llojet_hyrese_te_fondit(lloji_aktual=None):
    """Llojet hyrëse nga faqja "Llojet e pagesave"; lloji i një pagese të vjetër mbetet i zgjedhshëm."""
    llojet = LlojiPageses.emrat('HYRESE') or [PagesaFondi.LLOJI_PARAZGJEDHUR]
    if lloji_aktual and lloji_aktual not in llojet:
        llojet.append(lloji_aktual)
    return llojet


class PagesaFondiForm(ShumaMonedhaMixin, forms.ModelForm):
    FUSHA_EUR = 'shuma'
    shtepia = FushaShtepise(required=False, label='Shtëpia (opsionale)', empty_label='— Pa shtëpi (donator i jashtëm) —')
    lloji = forms.ChoiceField(label='Lloji i Pagesës')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        aktual = self.instance.lloji if self.instance.pk else None
        self.fields['lloji'].choices = [(e, e) for e in llojet_hyrese_te_fondit(aktual)]

    @classmethod
    def per_ndryshim(cls, pagese, data=None):
        """Forma e mbushur me donacionin ekzistues (për korrigjim gabimesh)."""
        return cls(data, instance=pagese, initial={
            'shuma_hyrese': pagese.shuma_ne_monedhe, 'monedha': pagese.monedha, 'kursi': pagese.kursi_denar,
        })

    def clean(self):
        cd = super().clean()
        lloji = (cd.get('lloji') or '').lower()
        if 'zeqat' in lloji or 'zekat' in lloji:   # lloji "Zeqati" është gjithmonë zekat
            cd['eshte_zekat'] = True
        return cd

    class Meta:
        model = PagesaFondi
        fields = [
            'blloku', 'nr_fatures', 'shtepia', 'lloji', 'eshte_zekat', 'emri_donatorit', 'mbiemri_donatorit',
            'email_donatorit', 'nr_telefoni', 'data_pageses', 'arsyeja', 'shenime',
        ]
        widgets = {
            'data_pageses': forms.DateInput(attrs={'type': 'date'}),
            'shenime': forms.Textarea(attrs={'rows': 2}),
            'arsyeja': forms.Textarea(attrs={'rows': 2}),
        }
        labels = {
            'blloku': 'Blloku (4 shifra)',
            'nr_fatures': 'Nr. i Faturës (6 shifra)',
            'lloji': 'Lloji i Pagesës',
            'emri_donatorit': 'Emri',
            'mbiemri_donatorit': 'Mbiemri',
            'email_donatorit': 'Email',
            'nr_telefoni': 'Nr. Telefoni',
            'data_pageses': 'Data e Pagesës',
            'arsyeja': 'Arsyeja / Qëllimi (p.sh. emri i aktivitetit)',
            'shenime': 'Shënime',
        }


class KasafortaForm(forms.ModelForm):
    class Meta:
        from .models import Kasaforta as _K
        model = _K
        fields = ['emri', 'vendndodhja', 'aktive']


class HapjaKasafortesForm(forms.ModelForm):
    """Paratë e numëruara nga kasaforta, sipas monedhës — të gjitha në NJË faturë. Forma e re propozon bllokun aktual
    të fondit dhe numrin e radhës (ndryshohen lirisht); pa bllok: numër i brendshëm KAS-…"""
    den = forms.DecimalField(label='Denarë', max_digits=10, decimal_places=2, min_value=0, required=False)
    eur = forms.DecimalField(label='Euro (€)', max_digits=10, decimal_places=2, min_value=0, required=False)
    chf = forms.DecimalField(label='Franga (CHF)', max_digits=10, decimal_places=2, min_value=0, required=False)
    usd = forms.DecimalField(label='Dollarë ($)', max_digits=10, decimal_places=2, min_value=0, required=False)
    blloku = forms.CharField(label='Blloku', max_length=10, required=False)
    nr_fatures = forms.CharField(label='Nr. i faturës', max_length=6, required=False)
    MONEDHAT = (('den', 'MKD'), ('eur', 'EUR'), ('chf', 'CHF'), ('usd', 'USD'))

    class Meta:
        from .models import HapjaKasafortes as _H
        model = _H
        fields = ['kasaforta', 'data', 'pranishem', 'shenime']
        widgets = {'data': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.db.models import Q
        fusha = self.fields['kasaforta']
        fusha.queryset = fusha.queryset.filter(Q(aktive=True) | Q(pk=self.instance.kasaforta_id))
        fusha.empty_label = '— Zgjidhni kasafortën —'
        self.sugjerimi = sugjero_faturen(PagesaFondi)
        if self.instance.pk:
            pagesat = list(self.instance.pagesat.order_by('pk'))
            for fusha_m, monedha in self.MONEDHAT:
                self.initial[fusha_m] = sum((p.shumat_sipas_monedhes().get(monedha, 0) for p in pagesat), Decimal('0')) or None
            if pagesat and pagesat[0].blloku:
                self.initial.update(blloku=pagesat[0].blloku, nr_fatures=pagesat[0].nr_fatures)
        else:
            self.initial.setdefault('blloku', self.sugjerimi[0])
            self.initial.setdefault('nr_fatures', self.sugjerimi[1])
            if fusha.queryset.count() == 1 and not self.initial.get('kasaforta'):
                self.initial['kasaforta'] = fusha.queryset.first().pk

    def clean_data(self):
        data = self.cleaned_data['data']
        if data > timezone.localdate():
            raise forms.ValidationError('Data nuk mund të jetë në të ardhmen.')
        return data

    def clean(self):
        from .models import FaturaEPrishur
        cd = super().clean()
        cd['shumat'] = [(m, cd[f]) for f, m in self.MONEDHAT if cd.get(f)]
        if not cd['shumat'] and not self.errors:
            raise forms.ValidationError('Shkruani së paku një shumë (denarë, euro, franga ose dollarë).')
        blloku, nr = (cd.get('blloku') or '').strip(), (cd.get('nr_fatures') or '').strip()
        cd['blloku'], cd['nr_fatures'] = blloku, nr
        if bool(blloku) != bool(nr):
            self.add_error('nr_fatures' if blloku else 'blloku', 'Shkruani edhe bllokun edhe numrin, ose lërini të dyja bosh.')
        elif nr and not nr.isdigit():
            self.add_error('nr_fatures', 'Numri i faturës shkruhet vetëm me shifra.')
        elif nr:
            te_tjerat = PagesaFondi.objects.filter(blloku=blloku, nr_fatures=nr)
            if self.instance.pk:
                te_tjerat = te_tjerat.exclude(hapja=self.instance)
            if te_tjerat.exists():
                self.add_error('nr_fatures', f'Fatura {blloku} nr {nr} është regjistruar tashmë te një donacion tjetër.')
            elif FaturaEPrishur.objects.filter(lloji='fondi', blloku=blloku, nr_fatures=nr).exists():
                self.add_error('nr_fatures', f'Fatura {blloku} nr {nr} është shënuar si E PRISHUR.')
        return cd


class PagesaVarrezaveForm(ShumaMonedhaMixin, VitetFormMixin, forms.ModelForm):
    FUSHA_EUR = 'shuma_paguar'
    shtepia = FushaShtepise(label='Shtëpia')

    def _vitet_e_paguara(self, shtepia, viti, viti_deri):
        return _vitet_e_mbuluara(shtepia.pagesat_varrezave, viti, viti_deri, shtepia.varrezat_paguar_deri_viti)

    class Meta:
        model = PagesaVarrezave
        fields = ['blloku', 'nr_fatures', 'shtepia', 'paguesi', 'viti', 'viti_deri', 'data_pageses', 'shenime']
        widgets = {
            'data_pageses': forms.DateInput(attrs={'type': 'date'}),
            'shenime': forms.Textarea(attrs={'rows': 2}),
        }
        labels = {
            'blloku': 'Blloku (4 shifra)',
            'nr_fatures': 'Nr. i Faturës (6 shifra)',
            'shtepia': 'Shtëpia',
            'paguesi': 'Paguar nga (opsionale)',
            'viti': 'Nga Viti',
            'viti_deri': 'Deri Viti',
            'data_pageses': 'Data e Pagesës',
            'shenime': 'Shënime',
        }


class KonfigurimiVarrezaveForm(forms.ModelForm):
    class Meta:
        model = KonfigurimiVarrezave
        fields = ['shuma_vjetore', 'pershkrimi']
        widgets = {
            'pershkrimi': forms.Textarea(attrs={'rows': 3}),
        }
        labels = {
            'shuma_vjetore': 'Shuma Vjetore (€) — e njëjtë për çdo shtëpi',
            'pershkrimi': 'Shënime / Përshkrimi i Programit',
        }


class HarxhimiForm(ShumaMonedhaMixin, forms.ModelForm):
    """Harxhimet mbahen vetëm për Fondin dhe Varrezat; antarësia i dorëzohet Myftinisë."""
    FUSHA_EUR = 'shuma_eur'
    burimi = forms.ChoiceField(
        label='Paguhet nga buxheti', choices=Harxhimi.BURIMI_CHOICES[:2], initial='FONDI',
    )

    class Meta:
        model = Harxhimi
        fields = ['nr_fatures', 'marresi', 'qyteti', 'llogaria', 'lloji', 'burimi', 'nga_zekati', 'data_pageses', 'pershkrimi',
                  'dokumenti']
        widgets = {
            'lloji': forms.TextInput(attrs={'list': 'llojet', 'autocomplete': 'off',
                                            'placeholder': 'p.sh. Rrymë elektrike, Riparim i çatisë…'}),
            'pershkrimi': forms.Textarea(attrs={'rows': 5}),
            'data_pageses': forms.DateInput(attrs={'type': 'date'}),
        }
        labels = {
            'nr_fatures': 'Nr. i fletëpagesës (p.sh. 43/26)',
            'marresi': 'Marrësi — firma / personi fizik',
            'qyteti': 'Nga qyteti / fshati',
            'llogaria': 'Për llogari (opsionale)',
            'lloji': 'Për (lloji i harxhimit)',
            'data_pageses': 'Data',
            'pershkrimi': 'Përshkrimi i detajuar i punës / shërbimit',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['marresi'].required = True

    def clean_dokumenti(self):
        """PDF ≤ 3 MB siç është; fotot ngjeshen (shih xhamia/dokumentet.py). Pa skedar të ri: mbetet i vjetri."""
        from .dokumentet import prano
        skedari = self.cleaned_data.get('dokumenti')
        if skedari and hasattr(skedari, 'content_type'):   # skedar i ri i ngarkuar
            return prano(skedari)
        return skedari

    def clean_nr_fatures(self):
        """Blloku nuk është më në formë, prandaj kontrolli i numrit të dyfishtë bëhet këtu (ndryshe: IntegrityError)."""
        nr = (self.cleaned_data.get('nr_fatures') or '').strip()
        te_njejta = Harxhimi.objects.filter(blloku=self.instance.blloku or '', nr_fatures=nr)
        if self.instance.pk:
            te_njejta = te_njejta.exclude(pk=self.instance.pk)
        if te_njejta.exists():
            raise forms.ValidationError(f'Fletëpagesa nr {nr} është regjistruar tashmë.')
        return nr

    def clean(self):
        cd = super().clean()
        if cd.get('nga_zekati') and cd.get('burimi') != 'FONDI':
            cd['nga_zekati'] = False   # zekati është pjesë e Fondit të Xhamisë
        return cd


class KonfigurimiSistemitForm(forms.ModelForm):
    """Fushat e fjalëkalimeve lihen bosh = mbetet vlera e ruajtur."""
    sms_password = forms.CharField(
        required=False, label='Password', widget=forms.PasswordInput(render_value=False),
    )
    gmail_app_password = forms.CharField(
        required=False, label='Gmail App Password (16 shkronja)',
        widget=forms.PasswordInput(render_value=False),
    )

    class Meta:
        model = KonfigurimiSistemit
        fields = ['sms_username', 'sms_password', 'sms_sim_numri', 'gmail_app_password',
                  'kursi_eur', 'kursi_chf', 'kursi_usd', 'tarifa_vitet_kaluara', 'tarifa_viti_aktual']
        labels = {
            'sms_username': 'Username',
            'kursi_eur': 'Kursi blerës: 1 € = ? den', 'kursi_chf': 'Kursi blerës: 1 CHF = ? den',
            'kursi_usd': 'Kursi blerës: 1 $ = ? den',
        }

    def clean_sms_password(self):
        return self.cleaned_data.get('sms_password') or self.instance.sms_password

    def clean_gmail_app_password(self):
        val = (self.cleaned_data.get('gmail_app_password') or '').replace(' ', '')
        return val or self.instance.gmail_app_password


class BllokuFaturaveForm(forms.ModelForm):
    """Një bllok i Myftinisë: kur u mor, kur u dorëzua dhe (opsionale) shifrat e listës së dorëzuar."""

    class Meta:
        model = BllokuFaturave
        fields = ['viti', 'nr_rendor', 'blloku', 'data_marrjes', 'data_dorezimit', 'antare', 'shuma_den', 'shuma_eur',
                  'totali_eur', 'shenime']
        widgets = {
            'data_marrjes': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'data_dorezimit': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        }


class BllokMarrjaForm(forms.ModelForm):
    """Bllok i ri i marrë nga Myftinia: për çka (antarësi / fond — vendoset vetë / fond xhamie / fond varrezash),
    numri, dedikimi, faturat nga–deri, data."""

    class Meta:
        model = BllokuFaturave
        fields = ['lloji', 'blloku', 'qellimi', 'nr_nga', 'nr_deri', 'data_marrjes', 'shenime']
        widgets = {'data_marrjes': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'lloji': forms.RadioSelect}
        labels = {'lloji': 'Për çka është', 'blloku': 'Nr. i bllokut'}

    def clean_blloku(self):
        return (self.cleaned_data.get('blloku') or '').strip()

    def clean(self):
        cd = super().clean()
        nga, deri = cd.get('nr_nga') or '', cd.get('nr_deri') or ''
        if (nga and not nga.isdigit()) or (deri and not deri.isdigit()):
            raise forms.ValidationError('Numrat e faturave shkruhen vetëm me shifra (p.sh. 046436).')
        if nga and deri and int(deri) < int(nga):
            self.add_error('nr_deri', 'Fatura e fundit duhet të jetë pas së parës.')
        blloku, lloji = cd.get('blloku'), cd.get('lloji')
        # blloqet e fondit (fond / fondi / varrezat) kanë të njëjtën seri numrash
        llojet = ['fond', 'fondi', 'varrezat'] if lloji in ('fond', 'fondi', 'varrezat') else [lloji]
        ekzistues = BllokuFaturave.objects.filter(lloji__in=llojet, blloku=blloku).first() if blloku else None
        if ekzistues is not None and ekzistues.pk != self.instance.pk:
            self.add_error('blloku', f'Blloku {blloku} është regjistruar tashmë ({ekzistues.get_lloji_display()}).')
        return cd


class BllokDorezimiForm(forms.ModelForm):
    """Dorëzimi në Myftini: data, sa den u bënë eurot te këmbimorja, sa u dorëzuan gjithsej, sa u kthyen (5%)."""

    class Meta:
        model = BllokuFaturave
        fields = ['data_dorezimit', 'kembimi_den', 'dorezuar_den', 'kthyer_den', 'nr_nga', 'nr_deri', 'data_marrjes', 'qellimi',
                  'shenime']
        widgets = {'data_dorezimit': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'data_marrjes': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}


class LlogariaMyftiniseForm(forms.ModelForm):
    """Dokumenti vjetor i Myftinisë: rrogat dhe kontributet e hoxhallarëve (den) + skedari (PDF ≤ 3 MB / foto)."""

    class Meta:
        from .models import LlogariaMyftinise as _M
        model = _M
        fields = ['viti', 'data_dokumentit', 'rrogat_den', 'kontributet_den', 'tjera_den', 'pershkrimi', 'dokumenti', 'shenime']
        widgets = {'data_dokumentit': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'shenime': forms.Textarea(attrs={'rows': 2})}

    def clean_dokumenti(self):
        from .dokumentet import prano
        skedari = self.cleaned_data.get('dokumenti')
        if skedari and hasattr(skedari, 'content_type'):
            return prano(skedari)
        return skedari
