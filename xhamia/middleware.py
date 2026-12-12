"""
Llogaritë e shtëpive (p.sh. "sh0254") shohin VETËM portalin e shtëpisë së vet.

Kontrolli bëhet këtu, për çdo kërkesë, e jo te secila faqe: kështu asnjë faqe e stafit (as ato që shtohen
më vonë) nuk hapet për familjet, pavarësisht si hyjnë — sesion i ruajtur, lidhje e kopjuar, butoni "prapa".
"""
from django.shortcuts import redirect

# Faturat lejohen, por pamja kontrollon që fatura t'i përkasë shtëpisë së përdoruesit.
FAQET_E_PORTALIT = {
    'portali_shtepi', 'ndrysho_fjalekalim_shtepi', 'logout',
    'fatura_antaresia_pdf', 'fatura_varrezat_pdf', 'fatura_fondi_pdf',
}


def eshte_llogari_shtepie(user):
    return user.is_authenticated and hasattr(user, 'profili_shtepi')


class PortaliShtepiMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not eshte_llogari_shtepie(request.user):
            return None
        match = request.resolver_match
        if match and match.view_name in FAQET_E_PORTALIT:
            return None
        return redirect('portali_shtepi')


# ─── Monitoruesit (imami, kryetari i këshillit, stafi pa kompetenca): VETËM SHIKIM ─────────────────────────
# Shohin vetëm këto faqe (Puna e përditshme: Antarësia, Pagesat hyrëse/dalëse · Dashboard: Antarësia, Fondi,
# Varrezat, Buxheti · Shtëpitë & pagesat · Blloqet e Myftinisë) dhe nuk mund të ruajnë, ndryshojnë apo fshijnë asgjë (asnjë POST).
FAQET_E_MONITORUESIT = {
    'home', 'logout',
    'puna_antaresia', 'borxhlinjte_word', 'puna_hyrese', 'puna_dalese',
    'dashboard', 'dashboard_fondi', 'dashboard_varrezat', 'dashboard_buxheti',
    'lista_shtepive', 'detaje_shtepia',
    'lista_pagesa_antaresia', 'detaje_pagesa_antaresia', 'fatura_antaresia_pdf',
    'lista_pagesa_fondi', 'detaje_pagesa_fondi', 'fatura_fondi_pdf',
    'kasafortat', 'procesverbali_kasafortes',
    'lista_pagesa_varrezave', 'detaje_pagesa_varrezat', 'fatura_varrezat_pdf',
    'lista_harxhimeve', 'detaje_harxhimi', 'fletepagesa_pdf', 'dokumenti_harxhimit',
    # Blloqet e Myftinisë (vetëm shikim): lista vjetore, pasqyra me Myftininë + dokumenti, blloku, fletorja e bllokut
    'blloqet', 'blloqet_lista', 'blloqet_arkivi', 'blloqet_statistika', 'blloku_detaje', 'fletorja_bllokut', 'dokumenti_myftinise',
}


def eshte_monitorues(user):
    if not user.is_authenticated:
        return False
    try:
        return user.profili.rol == 'MONITORUES'
    except Exception:
        return False


class MonitoruesMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not eshte_monitorues(request.user):
            return None
        from django.contrib import messages
        match = request.resolver_match
        emri = match.view_name if match else ''
        if emri == 'logout':
            return None
        if request.method not in ('GET', 'HEAD'):
            messages.warning(request, '👁️ Llogaria juaj është vetëm për shikim — nuk mund të ndryshoni asgjë.')
            return redirect(request.META.get('HTTP_REFERER') or 'puna_antaresia')
        if emri in FAQET_E_MONITORUESIT:
            return None
        messages.info(request, '👁️ Kjo faqe nuk është e hapur për llogarinë tuaj (vetëm shikim).')
        return redirect('puna_antaresia')
