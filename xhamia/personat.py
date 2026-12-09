"""Evidenca e personave: sa shtëpi kanë telefon, email, llogari, kontakt sporadik… dhe listat për t'i plotësuar.

Vetëm numërime nga baza (asgjë s'ruhet). Telefoni vlerësohet njësoj si te SMS-të (`sms.normalizo_numrin`).
"""
from collections import Counter

from .fletorja import rendit_abc
from .gjendja import gjendja_e_shtepive, kategorite_gratis
from .models import ProfilShtepi, Shtepia
from .sms import normalizo_numrin

# prefikset e shteteve më të shpeshta të diasporës
SHTETET = [
    ('+389', '🇲🇰 Maqedoni'), ('+41', '🇨🇭 Zvicër'), ('+49', '🇩🇪 Gjermani'), ('+43', '🇦🇹 Austri'), ('+39', '🇮🇹 Itali'),
    ('+383', '🇽🇰 Kosovë'), ('+355', '🇦🇱 Shqipëri'), ('+33', '🇫🇷 Francë'), ('+32', '🇧🇪 Belgjikë'), ('+46', '🇸🇪 Suedi'),
    ('+44', '🇬🇧 Britani'), ('+1', '🇺🇸 SHBA / Kanada'), ('+61', '🇦🇺 Australi'), ('+90', '🇹🇷 Turqi'), ('+386', '🇸🇮 Slloveni'),
    ('+385', '🇭🇷 Kroaci'), ('+31', '🇳🇱 Holandë'), ('+45', '🇩🇰 Danimarkë'), ('+47', '🇳🇴 Norvegji'),
]

# listat që mund të hapen / shkarkohen (çelësi → titulli)
LISTAT = {
    'pa_kontakt': '🚫 Pa asnjë kontakt (as telefon, as email)',
    'pa_telefon': '📵 Pa telefon',
    'pa_email': '📭 Pa email',
    'tel_pavlefshem': '⚠️ Telefon i shkruar gabim (s\'mund të marrë SMS)',
    'tel_dyfishte': '👥 I njëjti telefon te disa shtëpi',
    'email_dyfishte': '👥 I njëjti email te disa shtëpi',
    'pa_prind': '✍️ Pa emrin e prindit',
    'pa_kategori': '🏷️ Pa kategori',
    'borxh_pa_kontakt': "💸 Me borxh 2+ vite që s'mund të marrin SMS (email ose letër)",
}


def _shteti(nr):
    for prefiksi, emri in sorted(SHTETET, key=lambda x: -len(x[0])):
        if nr.startswith(prefiksi):
            return emri
    return '🌍 Tjetër'


def _telefonat(sh):
    return [t for t in (sh.nr_telefoni_kryesor, sh.nr_telefoni_sporadik, sh.kontakt_sporadik_telefoni) if (t or '').strip()]


def _emailat(sh):
    return [e.strip().lower() for e in (sh.email, sh.kontakt_sporadik_email) if (e or '').strip()]


def analiza(aktive=True):
    shtepite = list(Shtepia.objects.filter(është_aktiv=aktive).select_related('kategoria'))
    n = len(shtepite)
    gratis = kategorite_gratis()
    me_llogari = set(ProfilShtepi.objects.values_list('shtepia_id', flat=True))
    gj = gjendja_e_shtepive(shtepite)

    tel_valid, tel_dyf, email_dyf = {}, Counter(), Counter()
    for sh in shtepite:
        nr = normalizo_numrin(sh.nr_telefoni_kryesor) or normalizo_numrin(sh.kontakt_sporadik_telefoni) \
            or normalizo_numrin(sh.nr_telefoni_sporadik)
        tel_valid[sh.id] = nr
        for t in {normalizo_numrin(t) for t in _telefonat(sh)} - {None}:
            tel_dyf[t] += 1
        for e in set(_emailat(sh)):
            email_dyf[e] += 1
    tel_te_perbashket = {t for t, k in tel_dyf.items() if k > 1}
    email_te_perbashket = {e for e, k in email_dyf.items() if k > 1}

    listat = {k: [] for k in LISTAT}
    kombinimi = Counter()
    shtetet = Counter()
    borxh_kontakt = Counter()
    for sh in shtepite:
        ka_tel, ka_email = bool(_telefonat(sh)), bool(_emailat(sh))
        kombinimi['te_dyja' if ka_tel and ka_email else 'tel' if ka_tel else 'email' if ka_email else 'asnje'] += 1
        if not ka_tel and not ka_email:
            listat['pa_kontakt'].append(sh)
        if not ka_tel:
            listat['pa_telefon'].append(sh)
        if not ka_email:
            listat['pa_email'].append(sh)
        if ka_tel and not tel_valid[sh.id]:
            listat['tel_pavlefshem'].append(sh)
        if tel_valid[sh.id]:
            shtetet[_shteti(tel_valid[sh.id])] += 1
        if {normalizo_numrin(t) for t in _telefonat(sh)} & tel_te_perbashket:
            listat['tel_dyfishte'].append(sh)
        if set(_emailat(sh)) & email_te_perbashket:
            listat['email_dyfishte'].append(sh)
        if not (sh.emri_prindit or '').strip():
            listat['pa_prind'].append(sh)
        if not sh.kategoria_id:
            listat['pa_kategori'].append(sh)
        vite = len(gj[sh.id]['papaguara'])
        if vite >= 2 and sh.kategoria_id not in gratis:
            arritja = 'sms' if tel_valid[sh.id] else 'email' if ka_email else 'asnje'
            borxh_kontakt[arritja] += 1
            if arritja != 'sms':
                listat['borxh_pa_kontakt'].append(sh)
    listat = {k: rendit_abc(v) for k, v in listat.items()}
    for sh in listat['tel_dyfishte'] + listat['tel_pavlefshem']:
        sh.telefonat = ', '.join(_telefonat(sh))

    def perqind(x):
        return round(100 * x / n) if n else 0

    me_tel = n - len(listat['pa_telefon'])
    me_email = n - len(listat['pa_email'])
    me_sms = sum(1 for v in tel_valid.values() if v)
    return {
        'n': n,
        'joaktive': Shtepia.objects.filter(është_aktiv=not aktive).count(),
        'persona': sum(sh.nr_antareve_familjes or 0 for sh in shtepite),
        'me_tel': me_tel, 'me_tel_p': perqind(me_tel),
        'me_email': me_email, 'me_email_p': perqind(me_email),
        'me_sms': me_sms, 'me_sms_p': perqind(me_sms),
        'pa_kontakt': len(listat['pa_kontakt']), 'pa_kontakt_p': perqind(len(listat['pa_kontakt'])),
        'me_llogari': sum(1 for sh in shtepite if sh.id in me_llogari),
        'me_sporadik': sum(1 for sh in shtepite if (sh.kontakt_sporadik_emri or sh.kontakt_sporadik_telefoni
                                                    or sh.kontakt_sporadik_email)),
        'gratis': sum(1 for sh in shtepite if sh.kategoria_id in gratis),
        'kombinimi': [(e, kombinimi[k], perqind(kombinimi[k]), ngj) for k, e, ngj in (
            ('te_dyja', 'Telefon + email', '#1baf7a'), ('tel', 'Vetëm telefon', '#2a78d6'),
            ('email', 'Vetëm email', '#eda100'), ('asnje', 'Asnjë kontakt', '#e34948'))],
        'shtetet': shtetet.most_common(),
        'max_shteti': max(shtetet.values(), default=1),
        'kategorite': Counter((sh.kategoria.emri if sh.kategoria_id else 'Pa kategori') for sh in shtepite).most_common(),
        'borxh_kontakt': [(e, borxh_kontakt[k], ngj) for k, e, ngj in (
            ('sms', '📱 Mund t\'u dërgohet SMS', '#1baf7a'), ('email', '📧 Vetëm me email', '#eda100'),
            ('asnje', '✉️ Vetëm me letër në dorë', '#e34948'))],
        'borxhlinj': sum(borxh_kontakt.values()),
        'listat': [(k, LISTAT[k], listat[k]) for k in LISTAT],
        'tel_dyf_numra': len(tel_te_perbashket),
    }
