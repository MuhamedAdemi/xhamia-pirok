from django.db import models
from django.contrib.auth.models import User
from decimal import Decimal

from django.utils import timezone

MONEDHA_CHOICES = [
    ('MKD', 'Denar (MKD)'), ('EUR', 'Euro (€)'), ('CHF', 'Franga (CHF)'), ('USD', 'Dollar ($)'),
]
SIMBOLET = {'MKD': 'den', 'EUR': '€', 'CHF': 'CHF', 'USD': '$'}
KURSI_PARACAKTUAR = Decimal('61.5')
KURSET_PARACAKTUARA = {'EUR': Decimal('61.5'), 'CHF': Decimal('66'), 'USD': Decimal('57')}


MONEDHAT_RENDI = ['MKD', 'EUR', 'CHF', 'USD']


def formato_shumen(vlera, monedha):
    """75000 → '75.000 den'; 1380 → '1.380 €'; 69.92 → '69,92 €' (pa ,00 kur është e plotë)."""
    if vlera is None:
        return ''
    vlera = Decimal(vlera)
    decimale = 0 if monedha == 'MKD' or vlera == vlera.to_integral() else 2
    teksti = f"{vlera:,.{decimale}f}".replace(',', ' ').replace('.', ',').replace(' ', '.')
    return f"{teksti} {SIMBOLET.get(monedha, monedha)}"


def totalet_sipas_monedhes(pagesat):
    """Shuma e pagesave (queryset) sipas monedhës në të cilën janë marrë: {'MKD': .., 'EUR': .., ...}."""
    fusha_eur = pagesat.model.FUSHA_EUR
    totali = {m: Decimal('0') for m in MONEDHAT_RENDI}
    for monedha, shuma, mkd, eur in pagesat.values_list('monedha', 'shuma_monedhe', 'shuma_mkd', fusha_eur):
        if shuma is None:
            shuma = mkd if monedha == 'MKD' else eur
        totali[monedha] = totali.get(monedha, Decimal('0')) + (shuma or 0)
    if hasattr(pagesat.model, 'shuma_monedhe_2'):
        # pjesa e dytë e pagesave me dy monedha (p.sh. 150 € + 3.700 den)
        for monedha, shuma in pagesat.exclude(shuma_monedhe_2=None).values_list('monedha_2', 'shuma_monedhe_2'):
            totali[monedha] = totali.get(monedha, Decimal('0')) + shuma
    if hasattr(pagesat.model, 'monedha_te_tjera'):   # kasaforta: disa monedha në një faturë
        for tjerat in pagesat.filter(hapja__isnull=False).values_list('monedha_te_tjera', flat=True):
            for t in tjerat or []:
                totali[t['monedha']] = totali.get(t['monedha'], Decimal('0')) + Decimal(t['shuma'])
    return totali


class MonedhaMixin:
    """Shuma ruhet në monedhën e pagesës (`shuma_monedhe`), si dhe gjithmonë në € (FUSHA_EUR)
    dhe në MKD — për totalet. `monedha` tregon në çka u pagua."""
    FUSHA_EUR = 'shuma_paguar'

    @property
    def shuma_eur(self):
        return getattr(self, self.FUSHA_EUR)

    @property
    def shuma_ne_monedhe(self):
        """Shuma në monedhën e pagesës (edhe për pagesat e vjetra pa `shuma_monedhe`)."""
        if self.shuma_monedhe is not None:
            return self.shuma_monedhe
        return self.shuma_mkd if self.monedha == 'MKD' else self.shuma_eur

    def shumat_sipas_monedhes(self):
        """{monedha: shuma} ashtu siç u pagua (te antarësia mund të jenë dy monedha, p.sh. 150 € + 3.700 den)."""
        return {self.monedha: self.shuma_ne_monedhe or Decimal('0')}

    @property
    def shuma_origjinale(self):
        return ' + '.join(formato_shumen(v, m) for m, v in self.shumat_sipas_monedhes().items())

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse(self.URL_DETAJE, args=[self.pk])

    @property
    def fatura_tekst(self):
        """Si shkruhet në bllokun e BFI-së: "Bllok 1100 nr 046386"."""
        if self.blloku:
            return f"Bllok {self.blloku} nr {self.nr_fatures}"
        return self.nr_fatures


class VitetMixin:
    """Pagesë që mbulon një ose më shumë vite: nga `viti` deri `viti_deri` (përfshirë)."""

    def save(self, *args, **kwargs):
        if not self.viti_deri or self.viti_deri < self.viti:
            self.viti_deri = self.viti
        super().save(*args, **kwargs)

    @property
    def nr_viteve(self):
        return (self.viti_deri or self.viti) - self.viti + 1

    @property
    def vitet_tekst(self):
        if self.viti_deri and self.viti_deri != self.viti:
            return f"{self.viti}–{self.viti_deri}"
        return str(self.viti)


class LlojiPageses(models.Model):
    """Llojet e pagesave që i menaxhon admini (si te Masjid Manager): hyrëse për Fondin, dalëse për harxhimet.
    Antarësia dhe Varrezat janë gjithmonë hyrëse fikse dhe nuk ruhen këtu."""
    DREJTIMI_CHOICES = [('HYRESE', 'Hyrëse'), ('DALESE', 'Dalëse')]

    emri = models.CharField(max_length=100, verbose_name='Lloji i pagesës')
    drejtimi = models.CharField(max_length=6, choices=DREJTIMI_CHOICES)
    renditja = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['drejtimi', 'renditja', 'emri']
        verbose_name = 'Lloj Pagese'
        verbose_name_plural = 'Llojet e Pagesave'
        constraints = [models.UniqueConstraint(fields=['drejtimi', 'emri'], name='lloji_pageses_unik')]

    def __str__(self):
        return self.emri

    @classmethod
    def emrat(cls, drejtimi):
        return list(cls.objects.filter(drejtimi=drejtimi).values_list('emri', flat=True))


class ProfilStafi(models.Model):
    ROL_CHOICES = [
        ('ADMIN', 'Administrator'),
        ('STAF', 'Staf'),
        ('MONITORUES', 'Monitorues (vetëm shikim)'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profili')
    nr_telefoni = models.CharField(max_length=20, blank=True)
    pozita = models.CharField(max_length=100, blank=True, verbose_name='Pozita në Xhami')
    rol = models.CharField(max_length=10, choices=ROL_CHOICES, default='MONITORUES')   # stafi i ri: vetëm shikim
    mund_regjistrojë_pagesa = models.BooleanField(default=False, verbose_name='Mund të regjistrojë pagesa')
    është_aktiv = models.BooleanField(default=True)
    shtuar_nga = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='stafi_shtuar'
    )
    data_shtimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Profil Stafi'
        verbose_name_plural = 'Stafi'

    def __str__(self):
        return f"{self.user.first_name} {self.user.last_name} ({self.get_rol_display()})"

    @property
    def është_admin(self):
        return self.rol == 'ADMIN'

    @property
    def mund_shikoje(self):
        """Admini dhe monitoruesit (p.sh. imami, kryetari i këshillit) shohin gjithçka; vetëm admini ndryshon."""
        return self.rol in ('ADMIN', 'MONITORUES')

    @property
    def vetem_shikim(self):
        return self.rol == 'MONITORUES'

    @property
    def mund_regjistroje(self):
        return self.rol == 'ADMIN' or (self.rol == 'STAF' and self.mund_regjistrojë_pagesa)


class Kategoria(models.Model):
    emri = models.CharField(max_length=100, verbose_name='Emri i Kategorisë')
    pershkrimi = models.TextField(blank=True, verbose_name='Përshkrimi')
    # Kufijtë e kategorisë: kush paguan për një vit të paktën kaq € (ose kaq den) hyn në këtë kategori.
    shuma_vjetore = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    shuma_vjetore_mkd = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, verbose_name='Shuma vjetore (den)',
    )
    shuma_6mujore = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    shuma_3mujore = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    shuma_mujore = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    është_aktiv = models.BooleanField(default=True)
    renditja = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Kategori'
        verbose_name_plural = 'Kategoritë'
        ordering = ['renditja', 'emri']

    def __str__(self):
        return self.emri


class Shtepia(models.Model):
    nr_shtepise = models.CharField(
        max_length=4, unique=True, verbose_name='Nr. Shtëpisë'
    )
    emri_kryefamiljarit = models.CharField(max_length=100, verbose_name='Emri')
    emri_prindit = models.CharField(max_length=100, blank=True, verbose_name='Emri i Prindit')
    mbiemri_kryefamiljarit = models.CharField(max_length=100, verbose_name='Mbiemri')
    nr_antareve_familjes = models.PositiveSmallIntegerField(default=1, verbose_name='Nr. Anëtarëve')
    kategoria = models.ForeignKey(
        Kategoria, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Kategoria (opsionale)'
    )
    viti_fillimit_antaresise = models.PositiveSmallIntegerField(
        default=2026, verbose_name='Antarësia Aktive nga Viti'
    )
    paguar_deri_viti = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Paguar Deri Viti (Historik)'
    )
    # Pagesa e varrezave është e detyrueshme nga viti 2027 (vendim i xhamisë).
    viti_fillimit_varrezave = models.PositiveSmallIntegerField(
        default=2027, verbose_name='Varrezat Aktive nga Viti'
    )
    varrezat_paguar_deri_viti = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Varrezat — Paguar Deri Viti (Historik)'
    )
    email = models.EmailField(blank=True, verbose_name='Email')
    nr_telefoni_kryesor = models.CharField(max_length=20, blank=True, verbose_name='Nr. Telefoni Kryesor')
    nr_telefoni_sporadik = models.CharField(max_length=20, blank=True, verbose_name='Nr. Telefoni Sporadik')
    kontakt_sporadik_emri = models.CharField(max_length=200, blank=True, verbose_name='Kontakt Sporadik (Emri)')
    kontakt_sporadik_email = models.EmailField(blank=True, verbose_name='Kontakt Sporadik (Email)')
    kontakt_sporadik_telefoni = models.CharField(max_length=20, blank=True, verbose_name='Kontakt Sporadik (Tel.)')
    shenime = models.TextField(blank=True, verbose_name='Shënime')
    është_aktiv = models.BooleanField(default=True)
    data_regjistrimit = models.DateTimeField(auto_now_add=True)
    regjistruar_nga = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='shtepite_regjistruara'
    )

    class Meta:
        verbose_name = 'Shtëpi'
        verbose_name_plural = 'Shtëpitë'
        ordering = ['nr_shtepise']

    def __str__(self):
        return f"#{self.nr_shtepise} — {self.emri_i_plote}"

    @property
    def emri_i_plote(self):
        pjeset = [self.emri_kryefamiljarit, self.emri_prindit, self.mbiemri_kryefamiljarit]
        return ' '.join(p for p in pjeset if p)


class ProfilShtepi(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profili_shtepi')
    shtepia = models.OneToOneField('Shtepia', on_delete=models.CASCADE, related_name='llogaria')
    fjalekalimi_fillestar = models.BooleanField(
        default=False, help_text='Po — familja ende përdor fjalëkalimin fillestar/të përkohshëm.',
    )
    krijuar_nga = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='llogarite_shtepive_krijuara'
    )
    data_krijimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Llogari Shtëpie'
        verbose_name_plural = 'Llogaritë e Shtëpive'

    def __str__(self):
        return f"sh{self.shtepia.nr_shtepise} — {self.shtepia.emri_i_plote}"


def gjenero_nr_shtepi():
    """Numri më i vogël i lirë — kur fshihet një shtëpi (p.sh. duplikat), numri i saj i jepet shtëpisë së re."""
    zene = set()
    for nr in Shtepia.objects.values_list('nr_shtepise', flat=True):
        try:
            zene.add(int(nr))
        except (ValueError, TypeError):
            pass
    nr = 1
    while nr in zene:
        nr += 1
    return f"{nr:04d}"


def gjenero_nr_fature_antaresi():
    viti = timezone.now().year
    prefix = f"XP-ANT-{viti}-"
    last = PagesaAntaresia.objects.filter(nr_fatures__startswith=prefix).order_by('nr_fatures').last()
    if last:
        nr = int(last.nr_fatures.split('-')[-1]) + 1
    else:
        nr = 1
    return f"{prefix}{nr:04d}"


def gjenero_nr_fature_fondi():
    viti = timezone.now().year
    prefix = f"XP-FOND-{viti}-"
    last = PagesaFondi.objects.filter(nr_fatures__startswith=prefix).order_by('nr_fatures').last()
    if last:
        nr = int(last.nr_fatures.split('-')[-1]) + 1
    else:
        nr = 1
    return f"{prefix}{nr:04d}"


class PagesaAntaresia(VitetMixin, MonedhaMixin, models.Model):
    URL_DETAJE = 'detaje_pagesa_antaresia'

    PERIUDHA_CHOICES = [
        ('VJETORE', 'Vjetore'),
        ('6MUJORE', '6-Mujore'),
        ('3MUJORE', '3-Mujore'),
        ('MUJORE', 'Mujore'),
    ]

    blloku = models.CharField(max_length=10, blank=True, verbose_name='Blloku')
    nr_fatures = models.CharField(max_length=30, verbose_name='Nr. i Faturës')
    shtepia = models.ForeignKey(
        Shtepia, on_delete=models.PROTECT, related_name='pagesat',
        verbose_name='Shtëpia'
    )
    kategoria_pageses = models.ForeignKey(
        Kategoria, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Kategoria'
    )
    shuma_paguar = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Shuma (€)')
    periudha = models.CharField(max_length=10, choices=PERIUDHA_CHOICES, default='VJETORE')
    viti = models.PositiveSmallIntegerField(verbose_name='Nga Viti', default=timezone.now().year)
    viti_deri = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Deri Viti')
    muaji_fillimit = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Muaji Fillimit')
    muaji_mbarimit = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Muaji Mbarimit')
    data_pageses = models.DateField(verbose_name='Data e Pagesës')
    arktar = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name='pagesat_antaresise',
        verbose_name='Arktar'
    )
    paguesi = models.CharField(
        max_length=150, blank=True, verbose_name='Paguar nga',
        help_text='Personi që pagoi, nëse nuk është kryefamiljari (p.sh. djali).',
    )
    shenime = models.TextField(blank=True, verbose_name='Shënime')
    shuma_mkd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma (MKD)')
    kursi_denar = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True, verbose_name='Kursi EUR/MKD')
    monedha = models.CharField(max_length=3, choices=MONEDHA_CHOICES, default='EUR', verbose_name='Paguar në')
    shuma_monedhe = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma në monedhën e pagesës'
    )
    # Pagesë me dy monedha, p.sh. 150 € + 3.700 den: pjesa e dytë (shuma_mkd dhe shuma_paguar janë totali i të dyjave).
    monedha_2 = models.CharField(max_length=3, choices=MONEDHA_CHOICES, blank=True, verbose_name='Monedha e dytë')
    shuma_monedhe_2 = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma në monedhën e dytë'
    )
    # Sa u pagua për çdo vit, kur shumat ndryshojnë: {"2024": {"EUR": "50", "MKD": "1233"}, ...}.
    # Bosh = shuma ndahet njëlloj në të gjitha vitet.
    vitet_shumat = models.JSONField(default=dict, blank=True, verbose_name='Shuma për çdo vit')
    data_regjistrimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Pagesë Antarësia'
        constraints = [
            models.UniqueConstraint(
                fields=['blloku', 'nr_fatures'], name='%(class)s_fatura_unike',
                violation_error_message='Kjo faturë (blloku + numri) është regjistruar tashmë.',
            ),
        ]
        verbose_name_plural = 'Pagesat Antarësia'
        ordering = ['-data_pageses']

    def __str__(self):
        return f"{self.fatura_tekst} — {self.shtepia} — {self.shuma_origjinale}"

    def shumat_sipas_monedhes(self):
        shumat = super().shumat_sipas_monedhes()
        if self.monedha_2 and self.shuma_monedhe_2:
            shumat[self.monedha_2] = shumat.get(self.monedha_2, Decimal('0')) + self.shuma_monedhe_2
        return shumat

    def shumat_e_viteve(self):
        """{viti: {monedha: shuma}} — sa u pagua për çdo vit. Pa ndarje të shkruar, shuma ndahet njëlloj."""
        vitet = list(range(self.viti, (self.viti_deri or self.viti) + 1))
        if self.vitet_shumat:
            return {v: {m: Decimal(str(s)) for m, s in self.vitet_shumat.get(str(v), {}).items() if s not in ('', None)}
                    for v in vitet}
        return {v: {m: s / len(vitet) for m, s in self.shumat_sipas_monedhes().items()} for v in vitet}

    @property
    def ka_ndarje_vitesh(self):
        return bool(self.vitet_shumat)

    def ndarja_e_viteve(self):
        """Për faqen e pagesës: [(viti, '50 € + 1.233 den'), ...]."""
        return [(v, ' + '.join(formato_shumen(s, m) for m, s in shumat.items() if s) or '—')
                for v, shumat in self.shumat_e_viteve().items()]


class Kasaforta(models.Model):
    """Kasafortë / kuti donacionesh në xhami (njerëzit fusin para nga lart, pa emër). Nuk është shtëpi."""
    emri = models.CharField(max_length=60, unique=True, verbose_name='Emri')
    vendndodhja = models.CharField(max_length=120, blank=True, verbose_name='Ku ndodhet')
    aktive = models.BooleanField(default=True, verbose_name='Në përdorim')

    class Meta:
        ordering = ['emri']
        verbose_name = 'Kasafortë'
        verbose_name_plural = 'Kasafortat'

    def __str__(self):
        return self.emri


class HapjaKasafortes(models.Model):
    """Një hapje e kasafortës: paratë u numëruan dhe hynë në Fond si NJË pagesë fondi = një faturë (`pagesat`),
    edhe me disa monedha. Shumat ruhen vetëm te pagesa, që totali të jetë gjithmonë një."""
    kasaforta = models.ForeignKey(Kasaforta, on_delete=models.PROTECT, related_name='hapjet')
    numri = models.PositiveIntegerField(verbose_name='Nr. i hapjes në vit')
    data = models.DateField(verbose_name='Data e hapjes')
    pranishem = models.CharField(max_length=200, verbose_name='Kush i numëroi paratë')
    shenime = models.CharField(max_length=300, blank=True, verbose_name='Shënime')
    arktar = models.ForeignKey(User, on_delete=models.PROTECT, related_name='hapjet_e_kasafortave')
    krijuar_me = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-data', '-pk']
        verbose_name = 'Hapje kasaforte'
        verbose_name_plural = 'Hapjet e kasafortave'

    @property
    def nr_tekst(self):
        return f'{self.numri}/{self.data:%y}'

    def __str__(self):
        return f'{self.kasaforta} — hapja {self.nr_tekst}'


class PagesaFondi(MonedhaMixin, models.Model):
    FUSHA_EUR = 'shuma'
    URL_DETAJE = 'detaje_pagesa_fondi'

    # Lloji është emri i një LlojiPageses hyrëse (p.sh. "Fond Xhamie", "Kurbana", "Zeqati").
    LLOJI_PARAZGJEDHUR = 'Fond Xhamie'
    LLOJI_AKTIVITET = 'Aktivitet'
    LLOJI_KASAFORTA = 'Kasaforta'

    blloku = models.CharField(max_length=10, blank=True, verbose_name='Blloku')
    nr_fatures = models.CharField(max_length=30, verbose_name='Nr. i Faturës')
    lloji = models.CharField(max_length=100, default=LLOJI_PARAZGJEDHUR, verbose_name='Lloji i Pagesës')
    shtepia = models.ForeignKey(
        'Shtepia', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pagesat_fondit', verbose_name='Shtëpia',
    )
    hapja = models.ForeignKey(   # para nga kasaforta (pa donator)
        HapjaKasafortes, on_delete=models.CASCADE, null=True, blank=True, editable=False, related_name='pagesat',
    )
    # Vetëm te kasaforta: monedhat e tjera të së njëjtës faturë [{"monedha": "EUR", "shuma": "30", "eur": "30.00"}].
    # `shuma` (€) dhe `shuma_mkd` janë gjithmonë totali i të gjitha monedhave.
    monedha_te_tjera = models.JSONField(default=list, blank=True, editable=False)
    emri_donatorit = models.CharField(max_length=100, verbose_name='Emri')
    mbiemri_donatorit = models.CharField(max_length=100, verbose_name='Mbiemri')
    email_donatorit = models.EmailField(blank=True, verbose_name='Email Donatorit')
    nr_telefoni = models.CharField(max_length=20, blank=True, verbose_name='Nr. Telefoni')
    shuma = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Shuma (€)')
    data_pageses = models.DateField(verbose_name='Data e Pagesës')
    arsyeja = models.CharField(max_length=300, blank=True, verbose_name='Arsyeja / Qëllimi')
    # Zekati: para të dedikuara (mekteb, Kur'ane për nxënësit…) — nuk janë fond i lirë për çdo harxhim
    eshte_zekat = models.BooleanField(default=False, verbose_name='Është zekat (i dedikuar për mektebin)')
    arktar = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name='pagesat_fondit',
        verbose_name='Arktar'
    )
    shenime = models.TextField(blank=True, verbose_name='Shënime')
    shuma_mkd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma (MKD)')
    kursi_denar = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True, verbose_name='Kursi EUR/MKD')
    monedha = models.CharField(max_length=3, choices=MONEDHA_CHOICES, default='EUR', verbose_name='Paguar në')
    shuma_monedhe = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma në monedhën e pagesës'
    )
    data_regjistrimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Pagesë Fondi'
        constraints = [
            models.UniqueConstraint(
                fields=['blloku', 'nr_fatures'], name='%(class)s_fatura_unike',
                violation_error_message='Kjo faturë (blloku + numri) është regjistruar tashmë.',
            ),
        ]
        verbose_name_plural = 'Pagesat Fondit'
        ordering = ['-data_pageses']

    def shumat_sipas_monedhes(self):
        shumat = super().shumat_sipas_monedhes()
        for t in self.monedha_te_tjera or []:
            shumat[t['monedha']] = shumat.get(t['monedha'], Decimal('0')) + Decimal(t['shuma'])
        return shumat

    def pjeset(self):
        """[(monedha, shuma, vlera në €)] — një për çdo monedhë të faturës."""
        tjerat = [(t['monedha'], Decimal(t['shuma']), Decimal(t['eur'])) for t in self.monedha_te_tjera or []]
        return [(self.monedha, self.shuma_ne_monedhe or Decimal('0'), (self.shuma or 0) - sum(t[2] for t in tjerat))] + tjerat

    @property
    def eshte_aktivitet(self):
        return self.lloji == self.LLOJI_AKTIVITET

    def get_lloji_display(self):
        return self.lloji

    def __str__(self):
        return f"{self.fatura_tekst} — {self.emri_donatorit} {self.mbiemri_donatorit} — {self.shuma_origjinale}"


class KonfigurimiVarrezave(models.Model):
    """Rresht i vetëm (singleton) me shumën vjetore fikse për mirëmbajtjen e varrezave."""
    shuma_vjetore = models.DecimalField(
        max_digits=8, decimal_places=2, default=0,
        verbose_name='Shuma Vjetore (€) — e njëjtë për çdo shtëpi'
    )
    pershkrimi = models.TextField(blank=True, verbose_name='Shënime / Përshkrimi i Programit')

    class Meta:
        verbose_name = 'Konfigurimi i Varrezave'
        verbose_name_plural = 'Konfigurimi i Varrezave'

    def __str__(self):
        return f"Shuma vjetore: {self.shuma_vjetore}€"

    @classmethod
    def merr(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


def gjenero_nr_fature_varrezat():
    viti = timezone.now().year
    prefix = f"XP-VARR-{viti}-"
    last = PagesaVarrezave.objects.filter(nr_fatures__startswith=prefix).order_by('nr_fatures').last()
    if last:
        nr = int(last.nr_fatures.split('-')[-1]) + 1
    else:
        nr = 1
    return f"{prefix}{nr:04d}"


class PagesaVarrezave(VitetMixin, MonedhaMixin, models.Model):
    URL_DETAJE = 'detaje_pagesa_varrezat'

    blloku = models.CharField(max_length=10, blank=True, verbose_name='Blloku')
    nr_fatures = models.CharField(max_length=30, verbose_name='Nr. i Faturës')
    shtepia = models.ForeignKey(
        Shtepia, on_delete=models.PROTECT, related_name='pagesat_varrezave',
        verbose_name='Shtëpia'
    )
    shuma_paguar = models.DecimalField(max_digits=8, decimal_places=2, verbose_name='Shuma (€)')
    viti = models.PositiveSmallIntegerField(verbose_name='Nga Viti', default=timezone.now().year)
    viti_deri = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Deri Viti')
    data_pageses = models.DateField(verbose_name='Data e Pagesës')
    arktar = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name='varrezat_regjistruara',
        verbose_name='Arktar'
    )
    paguesi = models.CharField(
        max_length=150, blank=True, verbose_name='Paguar nga',
        help_text='Personi që pagoi, nëse nuk është kryefamiljari (p.sh. djali).',
    )
    shenime = models.TextField(blank=True, verbose_name='Shënime')
    shuma_mkd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma (MKD)')
    kursi_denar = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True, verbose_name='Kursi EUR/MKD')
    monedha = models.CharField(max_length=3, choices=MONEDHA_CHOICES, default='EUR', verbose_name='Paguar në')
    shuma_monedhe = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma në monedhën e pagesës'
    )
    data_regjistrimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Pagesë Varrezash'
        constraints = [
            models.UniqueConstraint(
                fields=['blloku', 'nr_fatures'], name='%(class)s_fatura_unike',
                violation_error_message='Kjo faturë (blloku + numri) është regjistruar tashmë.',
            ),
        ]
        verbose_name_plural = 'Pagesat e Varrezave'
        ordering = ['-data_pageses']

    def __str__(self):
        return f"{self.fatura_tekst} — {self.shtepia} — {self.shuma_origjinale}"


def gjenero_nr_fature_harxhim():
    viti = timezone.now().year
    prefix = f"XP-HRX-{viti}-"
    last = Harxhimi.objects.filter(nr_fatures__startswith=prefix).order_by('nr_fatures').last()
    if last:
        nr = int(last.nr_fatures.split('-')[-1]) + 1
    else:
        nr = 1
    return f"{prefix}{nr:04d}"


def _rruga_e_fatures(harxhim, emri):
    """faturat/2026/43-26_<emri>.pdf"""
    viti = harxhim.viti or (harxhim.data_pageses.year if harxhim.data_pageses else timezone.now().year)
    nr = (harxhim.nr_fatures or 'pa-nr').replace('/', '-').replace(' ', '')
    return f'faturat/{viti}/{nr}_{emri}'


class Harxhimi(MonedhaMixin, models.Model):
    FUSHA_EUR = 'shuma_eur'
    URL_DETAJE = 'detaje_harxhimi'
    # Lloji shkruhet lirisht; këto janë vetëm sugjerime te forma.
    LLOJET_SUGJERIME = [
        'Mirëmbajtje', 'Rrymë elektrike', 'Ujë', 'Nxemje / Naftë', 'Internet', 'Pastrim',
        'Riparime', 'Material ndërtimi', 'Aktivitet', 'Mirëmbajtja e varrezave', 'Tjetër',
    ]
    BURIMI_CHOICES = [
        ('FONDI', 'Fondi i Xhamisë'),
        ('VARREZAT', 'Varrezat (Mirëmbajtja)'),
        ('ANTARESIA', 'Antarësia (e vjetër)'),
    ]
    MUAJT_MAP = {
        1: 'Janar', 2: 'Shkurt', 3: 'Mars', 4: 'Prill',
        5: 'Maj', 6: 'Qershor', 7: 'Korrik', 8: 'Gusht',
        9: 'Shtator', 10: 'Tetor', 11: 'Nëntor', 12: 'Dhjetor',
    }

    blloku = models.CharField(max_length=10, blank=True, verbose_name='Blloku')
    nr_fatures = models.CharField(max_length=30, verbose_name='Nr. i Faturës')
    lloji = models.CharField(max_length=100, verbose_name='Lloji')
    burimi = models.CharField(
        max_length=20, choices=BURIMI_CHOICES, default='FONDI',
        verbose_name='Buxheti'
    )
    stafi = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='rrogat_e_marra', verbose_name='Stafi (rroge)'
    )
    pershkrimi = models.TextField(blank=True, verbose_name='Përshkrimi')
    # Për fletëpagesën "Arka të paguajë": kujt i paguhet, nga cili vend dhe në cilën llogari (opsionale)
    marresi = models.CharField(max_length=150, blank=True, verbose_name='Marrësi (firma / personi fizik)')
    qyteti = models.CharField(max_length=80, blank=True, verbose_name='Nga qyteti / fshati')
    llogaria = models.CharField(max_length=80, blank=True, verbose_name='Për llogari (opsionale)')
    nga_zekati = models.BooleanField(default=False, verbose_name="Paguar nga zekati (mekteb, Kur'ane…)")
    # Fatura fiskale e skanuar (PDF / foto) — skedar në server, jo në bazë (shih xhamia/dokumentet.py)
    dokumenti = models.FileField(upload_to=_rruga_e_fatures, blank=True, max_length=200,
                                 verbose_name='Fatura e skanuar (PDF / foto)')
    shuma_eur = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Shuma (€)')
    shuma_mkd = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='Shuma (MKD)'
    )
    kursi_denar = models.DecimalField(
        max_digits=8, decimal_places=4, null=True, blank=True,
        verbose_name='Kursi EUR/MKD'
    )
    muaji = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Muaji')
    viti = models.PositiveSmallIntegerField(verbose_name='Viti')
    data_pageses = models.DateField(verbose_name='Data')
    arktar = models.ForeignKey(
        User, on_delete=models.PROTECT,
        related_name='harxhimet_regjistruara', verbose_name='Regjistruar nga'
    )
    monedha = models.CharField(max_length=3, choices=MONEDHA_CHOICES, default='EUR', verbose_name='Paguar në')
    shuma_monedhe = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma në monedhën e pagesës'
    )
    data_regjistrimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-data_pageses']
        verbose_name = 'Harxhim'
        verbose_name_plural = 'Harxhimet'
        constraints = [
            models.UniqueConstraint(
                fields=['blloku', 'nr_fatures'], name='harxhimi_fatura_unike',
                violation_error_message='Kjo faturë (blloku + numri) është regjistruar tashmë.',
            ),
        ]

    def get_lloji_display(self):
        return self.lloji

    def __str__(self):
        return f"{self.fatura_tekst} — {self.lloji} — {self.shuma_origjinale}"

    def delete(self, *args, **kwargs):
        dokumenti = self.dokumenti
        rezultati = super().delete(*args, **kwargs)
        if dokumenti:
            dokumenti.delete(save=False)   # mos lër skedarë jetimë në server
        return rezultati

    @classmethod
    def nr_i_radhes(cls, viti):
        """Numri i radhës i fletëpagesës për vitin: 1/26, 2/26 … (rinis nga 1 çdo vit)."""
        import re
        yy = f'{viti % 100:02d}'
        me_i_madhi = 0
        for nr in cls.objects.filter(nr_fatures__endswith=f'/{yy}').values_list('nr_fatures', flat=True):
            m = re.fullmatch(r'\s*(\d+)\s*/\s*' + yy + r'\s*', nr)
            if m:
                me_i_madhi = max(me_i_madhi, int(m.group(1)))
        return f'{me_i_madhi + 1}/{yy}'

    @property
    def emri_muajit(self):
        return self.MUAJT_MAP.get(self.muaji, '') if self.muaji else ''


class MesazhSMS(models.Model):
    LLOJI_CHOICES = [
        ('KONFIRMIM', 'Konfirmim Pagese'),
        ('KUJTESE', 'Kujtesë Borxhi'),
        ('NJOFTIM', 'Njoftim / Urim'),
    ]
    STATUSI_CHOICES = [
        ('NE_PRITJE', 'Në pritje'),
        ('DERGUAR', 'Dërguar'),
        ('DORZUAR', 'Dorëzuar'),
        ('DESHTOI', 'Dështoi'),
    ]

    nr_telefoni = models.CharField(max_length=30, verbose_name='Nr. Telefoni')
    teksti = models.TextField(verbose_name='Teksti')
    lloji = models.CharField(max_length=15, choices=LLOJI_CHOICES, verbose_name='Lloji')
    statusi = models.CharField(max_length=15, choices=STATUSI_CHOICES, default='NE_PRITJE', verbose_name='Statusi')
    gabimi = models.CharField(max_length=500, blank=True, verbose_name='Gabimi')
    id_gateway = models.CharField(max_length=100, blank=True)
    shtepia = models.ForeignKey(
        Shtepia, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='mesazhet_sms', verbose_name='Shtëpia'
    )
    dërguar_nga = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sms_te_derguara', verbose_name='Dërguar nga'
    )
    data_dergimit = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Mesazh SMS'
        verbose_name_plural = 'Mesazhet SMS'
        ordering = ['-data_dergimit']

    def __str__(self):
        return f"{self.nr_telefoni} — {self.get_lloji_display()} — {self.get_statusi_display()}"


class KonfigurimiSistemit(models.Model):
    """Rresht i vetëm (singleton) me fjalëkalimet që admini i vendos nga aplikacioni,
    në vend që t'i shkruajë në config/local_settings.py."""
    sms_username = models.CharField(max_length=100, blank=True, verbose_name='SMS Gateway — Username')
    sms_password = models.CharField(max_length=200, blank=True, verbose_name='SMS Gateway — Password')
    sms_sim_numri = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=[(1, 'SIM 1'), (2, 'SIM 2')],
        verbose_name='Nga cili SIM dërgohen SMS-të',
    )
    gmail_app_password = models.CharField(max_length=100, blank=True, verbose_name='Gmail — App Password')
    kursi_eur = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal('61.5'), verbose_name='1 € = ? den')
    kursi_chf = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal('66'), verbose_name='1 CHF = ? den')
    kursi_usd = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal('57'), verbose_name='1 $ = ? den')
    tarifa_vitet_kaluara = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal('50'), verbose_name='Antarësia — minimumi për çdo vit të kaluar (€)'
    )
    tarifa_viti_aktual = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal('70'), verbose_name='Antarësia — minimumi për vitin aktual e më tej (€)'
    )
    # Çelësi sekret i lidhjeve CSV për Power BI (faqja "📊 Power BI"); bosh = lidhjet janë të mbyllura
    celesi_powerbi = models.CharField(max_length=64, blank=True, verbose_name='Çelësi i Power BI')

    class Meta:
        verbose_name = 'Konfigurimi i Sistemit'
        verbose_name_plural = 'Konfigurimi i Sistemit'

    def __str__(self):
        return 'Konfigurimi i Sistemit'

    @classmethod
    def merr(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def tarifa_antaresise(self, viti):
        """Shuma minimale e antarësisë për një vit: vitet e kaluara më lirë, viti aktual (e më tej) me tarifën e plotë."""
        return self.tarifa_viti_aktual if viti >= timezone.now().year else self.tarifa_vitet_kaluara

    def kursi(self, monedha):
        """Sa denarë vlen 1 njësi e monedhës."""
        return {'MKD': Decimal('1'), 'EUR': self.kursi_eur, 'CHF': self.kursi_chf, 'USD': self.kursi_usd}[monedha]


class FaturaEPrishur(models.Model):
    """Faturë e bllokut të Myftinisë që u prish / u anulua (shkruar gabim, e grisur…) — nuk ka pagesë,
    por te fletorja e bllokut del si "E PRISHUR" e jo si numër që mungon."""
    LLOJI_CHOICES = [('antaresia', 'Antarësia'), ('varrezat', 'Varrezat'), ('fondi', 'Fondi')]
    lloji = models.CharField(max_length=10, choices=LLOJI_CHOICES, default='antaresia', verbose_name='Blloku i')
    blloku = models.CharField(max_length=10, verbose_name='Blloku')
    nr_fatures = models.CharField(max_length=30, verbose_name='Nr. i faturës')
    arsyeja = models.CharField(max_length=200, blank=True, verbose_name='Arsyeja')
    krijuar_me = models.DateTimeField(auto_now_add=True)
    krijuar_nga = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        verbose_name = 'Faturë e prishur'
        verbose_name_plural = 'Faturat e prishura'
        ordering = ['lloji', 'blloku', 'nr_fatures']
        constraints = [models.UniqueConstraint(fields=['lloji', 'blloku', 'nr_fatures'], name='fatura_e_prishur_unike')]

    def __str__(self):
        return f'Bllok {self.blloku} nr {self.nr_fatures} (e prishur)'


class BllokuFaturave(models.Model):
    """Një bllok faturash i Myftinisë: kur u mor, kur u dorëzua dhe shumat sipas listës që i dorëzohet Myftinisë.
    Shumat e listës (`antare`, `shuma_den`, `shuma_eur`, `totali_eur`) janë për gjithë bllokun — edhe pagesat e
    shkruara para aplikacionit; pagesat e regjistruara në aplikacion llogariten veç (shih xhamia/blloqet.py)."""
    # 'fond' = bllok fondi i marrë pa e ditur ende për çka do përdoret: bëhet vetë 'fondi' (fondi i xhamisë) ose
    # 'varrezat' (fondi i varrezave) kur regjistrohet pagesa e parë me të (shih _krijo_bllokun).
    LLOJI_CHOICES = [('antaresia', 'Antarësia'), ('varrezat', 'Varrezat'), ('fondi', 'Fondi'),
                     ('fond', 'Fond (vendoset vetë)')]
    lloji = models.CharField(max_length=10, choices=LLOJI_CHOICES, default='antaresia', verbose_name='Lloji')
    qellimi = models.CharField(max_length=100, blank=True, verbose_name='Dedikimi / qëllimi (p.sh. Mirëmbajtje)')
    # Viti i listës: bosh = sipas datës së dorëzimit (i dorëzuar deri më 31.12 → ai vit; i padorëzuar → viti aktual).
    # Listat e vjetra të importuara e kanë vitin të shkruar siç ishte në letër.
    viti = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Viti i listës (bosh = sipas dorëzimit)')
    nr_rendor = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Nr. në listë')
    blloku = models.CharField(max_length=10, verbose_name='Blloku')
    nr_nga = models.CharField(max_length=30, blank=True, verbose_name='Fatura e parë (nr)')
    nr_deri = models.CharField(max_length=30, blank=True, verbose_name='Fatura e fundit (nr)')
    data_marrjes = models.DateField(null=True, blank=True, verbose_name='Data kur u mor')
    mbyllur_me = models.DateField(null=True, blank=True, verbose_name='Mbyllur me dorë më')
    data_dorezimit = models.DateField(null=True, blank=True, verbose_name='Data kur u dorëzua')
    antare = models.PositiveIntegerField(null=True, blank=True, verbose_name='Antarë (sipas listës)')
    shuma_den = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma den (sipas listës)')
    shuma_eur = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Shuma € (sipas listës)')
    totali_eur = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Totali € (sipas listës)')
    # Dorëzimi në Myftini: eurot këmbehen në den te këmbimorja, dorëzohet gjithçka në den; Myftinia kthen 5%
    kembimi_den = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      verbose_name='Eurot u bënë (den, te këmbimorja)')
    dorezuar_den = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                       verbose_name='Gjithsej u dorëzuan (den)')
    kthyer_den = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                     verbose_name='Na u kthyen (5%, den)')
    shenime = models.CharField(max_length=300, blank=True, verbose_name='Shënime')
    krijuar_me = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Bllok faturash'
        verbose_name_plural = 'Blloqet e faturave'
        ordering = ['viti', 'nr_rendor', 'data_marrjes', 'pk']

    def __str__(self):
        return f'Blloku {self.blloku} ({self.viti})'

    @property
    def ka_liste(self):
        return any(v is not None for v in (self.antare, self.shuma_den, self.shuma_eur, self.totali_eur))

    @property
    def viti_i_listes(self):
        if self.viti:
            return self.viti
        return self.data_dorezimit.year if self.data_dorezimit else timezone.localdate().year


class Njoftim(models.Model):
    """Njoftim ose urim për gjithë xhematin (p.sh. urimi i Bajramit, iftari i përbashkët) — me SMS te të gjithë
    që kanë telefon ose me email te të gjithë që kanë email. Dërgohet me valë (Gmail lejon ~500 marrës në ditë);
    `derguar` mban mend kujt i shkoi, që vala tjetër të vazhdojë nga aty."""
    KANALI_CHOICES = [('SMS', 'SMS'), ('EMAIL', 'Email')]

    kanali = models.CharField(max_length=5, choices=KANALI_CHOICES)
    titulli = models.CharField(max_length=200, verbose_name='Titulli (subjekti i email-it)')
    teksti = models.TextField(verbose_name='Teksti')
    foto = models.BinaryField(null=True, blank=True)
    foto_lloji = models.CharField(max_length=50, blank=True)
    foto_emri = models.CharField(max_length=150, blank=True)
    derguar = models.JSONField(default=list, blank=True)     # numrat / email-et ku shkoi
    deshtuar = models.JSONField(default=dict, blank=True)    # {marrësi: arsyeja}
    krijuar_me = models.DateTimeField(auto_now_add=True)
    krijuar_nga = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='njoftimet')

    class Meta:
        ordering = ['-krijuar_me']
        verbose_name = 'Njoftim'
        verbose_name_plural = 'Njoftimet'

    def __str__(self):
        return f'{self.get_kanali_display()} — {self.titulli}'


def _rruga_e_llogarise(llogaria, emri):
    """faturat/myftinia/2026_<emri>.pdf — në dosjen e faturave (hyn te statistika e hapësirës dhe te ZIP-i)."""
    return f'faturat/myftinia/{llogaria.viti}_{emri}'


class LlogariaMyftinise(models.Model):
    """Llogaria vjetore nga Myftinia (një herë në vit, një dokument): rrogat dhe kontributet e hoxhallarëve.
    Qëndron pranë asaj që xhamia mblodhi, dorëzoi dhe iu kthye (5%) në pasqyrën vjetore të antarësisë."""
    viti = models.PositiveSmallIntegerField(unique=True, verbose_name='Viti')
    data_dokumentit = models.DateField(null=True, blank=True, verbose_name='Data e dokumentit')
    rrogat_den = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Rrogat e hoxhallarëve (den)')
    kontributet_den = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                          verbose_name='Kontributet / sigurimet (den)')
    tjera_den = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Të tjera sipas dokumentit (den)')
    pershkrimi = models.CharField(max_length=200, blank=True, verbose_name='Për kë / përshkrimi',
                                  help_text='p.sh. "Imami dhe mualimi, janar–dhjetor"')
    dokumenti = models.FileField(upload_to=_rruga_e_llogarise, blank=True, max_length=200,
                                 verbose_name='Dokumenti i Myftinisë (PDF / foto)')
    shenime = models.TextField(blank=True, verbose_name='Shënime')
    krijuar_me = models.DateTimeField(auto_now_add=True)
    krijuar_nga = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-viti']
        verbose_name = 'Llogaria vjetore e Myftinisë'
        verbose_name_plural = 'Llogaritë vjetore të Myftinisë'

    def __str__(self):
        return f'Llogaria e Myftinisë {self.viti}'

    @property
    def gjithsej_den(self):
        return (self.rrogat_den or 0) + (self.kontributet_den or 0) + (self.tjera_den or 0)

    def delete(self, *args, **kwargs):
        dokumenti = self.dokumenti
        super().delete(*args, **kwargs)
        if dokumenti:
            dokumenti.delete(save=False)


# ─── Blloku krijohet vetë kur regjistrohet pagesa e parë me një bllok të ri ────────────────────────────
from django.db.models.signals import post_save  # noqa: E402

_LLOJI_I_BLLOKUT = {'PagesaAntaresia': 'antaresia', 'PagesaVarrezave': 'varrezat', 'PagesaFondi': 'fondi'}


def _krijo_bllokun(sender, instance, created, **kwargs):
    lloji = _LLOJI_I_BLLOKUT.get(sender.__name__)
    if lloji and instance.blloku and not BllokuFaturave.objects.filter(lloji=lloji, blloku=instance.blloku).exists():
        if lloji in ('fondi', 'varrezat'):   # bllok "Fond" i marrë pa vendosur → merr llojin nga pagesa e parë
            i_pacaktuar = BllokuFaturave.objects.filter(lloji='fond', blloku=instance.blloku).first()
            if i_pacaktuar is not None:
                i_pacaktuar.lloji = lloji
                i_pacaktuar.save(update_fields=['lloji'])
                return
        BllokuFaturave.objects.create(lloji=lloji, blloku=instance.blloku, shenime='Krijuar vetë nga pagesa e parë')


for _model in (PagesaAntaresia, PagesaVarrezave, PagesaFondi):
    post_save.connect(_krijo_bllokun, sender=_model, dispatch_uid=f'blloku_{_model.__name__}')
