"""Renditja e pagesave si në bllok: blloku pas blloku (sipas radhës kur u përdor), brenda bllokut sipas nr. të faturës.

Rreshti i parë i çdo blloku merr `bllok_i_ri` (blloku, lloji, sa pagesa, nr i parë / i fundit) — shabllonet vendosin
para tij një rresht ndarës "📦 Blloku 1395 · Antarësia". Kjo është vetëm renditje për pamje; asgjë s'ndryshon në bazë.
"""

EMRAT_E_LLOJEVE = {'PagesaAntaresia': 'Antarësia', 'PagesaVarrezave': 'Varrezat', 'PagesaFondi': 'Fondi'}


def _numri(nr):
    try:
        return int(nr)
    except (TypeError, ValueError):
        return None


def _vendos(objekti, celesi, vlera):
    if isinstance(objekti, dict):
        objekti[celesi] = vlera
    else:
        setattr(objekti, celesi, vlera)


def sipas_bllokut(objektet, pagesa=lambda o: o):
    """Kthen listën e renditur. `pagesa(o)` jep pagesën e objektit (për rreshtat-fjalor të "Pagesat hyrëse")."""
    grupet = {}
    for o in objektet:
        p = pagesa(o)
        lloji = EMRAT_E_LLOJEVE.get(type(p).__name__, '')
        grupet.setdefault((lloji, (p.blloku or '').strip()), []).append(o)

    def fillimi(rreshtat):
        return min((pagesa(o).data_pageses, pagesa(o).data_regjistrimit) for o in rreshtat)

    def renditja_e_grupit(celesi):
        lloji, blloku = celesi
        return (not blloku, fillimi(grupet[celesi]), lloji, blloku)   # pa bllok në fund

    rezultati = []
    for celesi in sorted(grupet, key=renditja_e_grupit):
        lloji, blloku = celesi
        rreshtat = sorted(grupet[celesi], key=lambda o: (
            _numri(pagesa(o).nr_fatures) is None, _numri(pagesa(o).nr_fatures) or 0, pagesa(o).nr_fatures or '',
            pagesa(o).data_pageses))
        for i, o in enumerate(rreshtat):
            _vendos(o, 'bllok_i_ri', None)
        from .raporti import Totali
        totali = Totali()
        for o in rreshtat:
            totali.shto(pagesa(o))
        _vendos(rreshtat[0], 'bllok_i_ri', {
            'blloku': blloku, 'lloji': lloji, 'sa': len(rreshtat), 'totali': totali,
            'nga': pagesa(rreshtat[0]).nr_fatures, 'deri': pagesa(rreshtat[-1]).nr_fatures,
        })
        rezultati.extend(rreshtat)
    return rezultati


def rendi_nga(request):
    """'bllok' (parazgjedhur: sipas bllokut dhe nr. të faturës) ose 'data' (më e reja e para, si më parë)."""
    return 'data' if request.GET.get('rendi') == 'data' else 'bllok'
