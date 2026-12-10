"""
Regjistri i blloqeve të Myftinisë (si lista "Raporti i Fondit të Antarësisë … (HYRJET) e vitit"):
për çdo bllok — kur u mor, kur u dorëzua, sa antarë, sa den, sa € dhe totali.

Dy burime, gjithmonë veç e veç:
  - "sipas listës": shifrat e shkruara / importuara të listës së dorëzuar (gjithë blloku, edhe para aplikacionit);
  - "në aplikacion": pagesat e regjistruara në këtë aplikacion me atë bllok (llogariten vetë).
Për statistikat përdoret lista kur ekziston, përndryshe aplikacioni. "Para aplikacionit" = lista − aplikacioni.
"""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from .models import BllokuFaturave, FaturaEPrishur, formato_shumen
from .raporti import LLOJET, Totali

ZERO = Decimal('0')
# Llojet që kanë listë vjetore (blloqet 'fond' pa vendosur s'kanë pagesa — dalin vetëm te "Në dorë")
LLOJET_E_LISTES = [('antaresia', 'Antarësia'), ('fondi', 'Fondi i xhamisë'), ('varrezat', 'Fondi i varrezave')]
EMRI_I_LLOJIT = {'antaresia': 'Antarësi', 'fondi': 'Fond i xhamisë', 'varrezat': 'Fond i varrezave',
                 'fond': 'Fond — vendoset vetë'}


def titulli_i_listes(lloji, viti):
    """Titulli i listës vjetore — antarësia si letra e Myftinisë; fondi / varrezat evidencë e brendshme."""
    if lloji == 'fondi':
        return f'Blloqet e Fondit të Xhamisë Pirok (evidencë e brendshme) e vitit {viti}'
    if lloji == 'varrezat':
        return f'Blloqet e Fondit të Varrezave Xhamia Pirok (evidencë e brendshme) e vitit {viti}'
    return f'Raporti i Fondit të Antarësisë Xhamia Pirok (HYRJET) e vitit {viti}'


def etiketa_e_totalit(lloji, viti):
    return f'Totali antarësi për {viti}' if lloji == 'antaresia' else f'Totali pagesa për {viti}'


KOKA_EXCEL = ['Viti', 'Nr', 'Blloku', 'Data e marrjes', 'Data e dorëzimit', 'Antarë', 'Shuma den', 'Shuma €', 'Totali €', 'Shënime']


def _app_sipas_bllokut(lloji):
    """{blloku: Totali} i pagesave të regjistruara në aplikacion (me numrat dhe datat e faturave)."""
    totalet = defaultdict(Totali)
    if lloji not in LLOJET:   # 'fond' i pavendosur: ende pa pagesa
        return totalet
    for p in LLOJET[lloji][1].objects.exclude(blloku=''):
        t = totalet[p.blloku]
        t.shto(p)
        if not hasattr(t, 'numrat'):
            t.numrat, t.datat = set(), []
        if str(p.nr_fatures).isdigit():
            t.numrat.add(int(p.nr_fatures))
        t.datat.append(p.data_pageses)
    return totalet


def _numri(nr):
    return int(nr) if str(nr or '').strip().isdigit() else None


def gjendja(b, app=None, prishura=None):
    """Gjendja e një blloku: 'rezerve' (i marrë, pa pagesa) → 'perdorim' → 'mbushur' (te numri i fundit,
    ose mbyllur me dorë) → 'dorezuar'. Kthen dict me numrat e përdorur / që mungojnë dhe numrin e radhës."""
    a = app if app is not None else (_app_sipas_bllokut(b.lloji).get(b.blloku) or Totali())
    numrat = set(getattr(a, 'numrat', set()))
    if prishura is None:
        prishura = {int(n) for n in FaturaEPrishur.objects.filter(lloji=b.lloji, blloku=b.blloku)
                    .values_list('nr_fatures', flat=True) if str(n).isdigit()}
    nga, deri = _numri(b.nr_nga), _numri(b.nr_deri)
    te_zena = numrat | prishura
    mungojne, gjithsej = [], None
    if nga is not None and deri is not None and deri >= nga:
        gjithsej = deri - nga + 1
        mungojne = [n for n in range(nga, deri + 1) if n not in te_zena]
    elif te_zena:
        mungojne = [n for n in range(min(te_zena), max(te_zena) + 1) if n not in te_zena]
    i_mbushur = bool(b.mbyllur_me) or (gjithsej is not None and not mungojne)
    if b.data_dorezimit:
        statusi = 'dorezuar'
    elif i_mbushur:
        statusi = 'mbushur'
    elif a.nr:
        statusi = 'perdorim'
    else:
        statusi = 'rezerve'
    gjatesia = max(len(b.nr_nga or ''), len(b.nr_deri or ''), 6)
    i_radhes = None
    if statusi in ('rezerve', 'perdorim'):
        kandidat = (max(te_zena) + 1) if te_zena else nga
        if kandidat is not None and (deri is None or kandidat <= deri):
            i_radhes = str(kandidat).zfill(gjatesia)
    datat = getattr(a, 'datat', [])
    return {
        'statusi': statusi, 'pagesa': a.nr, 'gjithsej': gjithsej, 'te_zena': len(te_zena), 'prishura': len(prishura),
        'mungojne': [str(n).zfill(gjatesia) for n in mungojne], 'i_radhes': i_radhes,
        'e_para': min(datat) if datat else None, 'e_fundit': max(datat) if datat else None,
        'den': a.shumat.get('MKD', ZERO), 'eur': a.shumat.get('EUR', ZERO), 'chf': a.shumat.get('CHF', ZERO),
        'usd': a.shumat.get('USD', ZERO), 'totali': a.eur,
    }


STATUSET = {'rezerve': '📦 Në rezervë', 'perdorim': '✍️ Në përdorim', 'mbushur': '✅ I mbushur — për dorëzim',
            'dorezuar': '📤 I dorëzuar'}


def regjistri(lloji=None):
    """Blloqet e padorëzuara (rezervë / në përdorim / të mbushura), për krye të faqes — të gjitha llojet."""
    filtri = {'data_dorezimit__isnull': True}
    if lloji:
        filtri['lloji'] = lloji
    app = {l: _app_sipas_bllokut(l) for l in ('antaresia', 'varrezat', 'fondi')}
    grupet = {k: [] for k in ('rezerve', 'perdorim', 'mbushur')}
    for b in BllokuFaturave.objects.filter(**filtri).order_by('data_marrjes', 'pk'):
        a = app.get(b.lloji, {}).get(b.blloku)
        if b.ka_liste and not a:
            continue   # bllok i vjetër nga lista në letër (pa pagesa në aplikacion) — s'është në rezervë
        g = gjendja(b, a or Totali())
        grupet[g['statusi']].append({'b': b, 'g': g})
    return grupet


def blloku_i_radhes(lloji, blloku_aktual=None):
    """Kur blloku aktual mbushet: blloku tjetër në rezervë i atij lloji (më i hershmi i marrë) dhe nr i parë.
    Për fondin / varrezat vlejnë edhe blloqet "Fond (vendoset vetë)" — pas llojit të saktë."""
    llojet = [lloji, 'fond'] if lloji in ('fondi', 'varrezat') else [lloji]
    kandidatet = BllokuFaturave.objects.filter(lloji__in=llojet, data_dorezimit__isnull=True, mbyllur_me__isnull=True).exclude(
        blloku=blloku_aktual or '')
    for b in sorted(kandidatet, key=lambda b: (b.lloji != lloji, b.data_marrjes or date.max, b.pk)):
        g = gjendja(b)
        if g['statusi'] in ('rezerve', 'perdorim') and not b.ka_liste:
            return b, g['i_radhes'] or b.nr_nga
    return None, None


def rreshtat(viti, lloji='antaresia'):
    """Rreshtat e listës së një viti (viti i shkruar, ose sipas dorëzimit) + blloqet me pagesa pa rresht (`pa_regjister`)."""
    app = _app_sipas_bllokut(lloji)
    blloqet = [b for b in BllokuFaturave.objects.filter(lloji=lloji) if b.viti_i_listes == viti]
    blloqet.sort(key=lambda b: (b.nr_rendor is None, b.nr_rendor or 0, b.data_dorezimit or date.max, b.data_marrjes or date.max, b.pk))
    te_gjitha_ne_liste = set(BllokuFaturave.objects.filter(lloji=lloji).values_list('blloku', flat=True))
    prishura = defaultdict(int)
    for b in FaturaEPrishur.objects.filter(lloji=lloji).values_list('blloku', flat=True):
        prishura[b] += 1
    lista = []
    for i, b in enumerate(blloqet, 1):
        a = app.get(b.blloku) or Totali()
        if not b.ka_liste and not a.nr and not b.data_dorezimit:
            continue   # bllok në rezervë — del te regjistri, jo te lista e vitit
        app_den, app_eur, app_tot = a.shumat.get('MKD', ZERO), a.shumat.get('EUR', ZERO), a.eur
        if b.ka_liste:
            antare, den, eur = b.antare or 0, b.shuma_den or ZERO, b.shuma_eur or ZERO
            totali = b.totali_eur if b.totali_eur is not None else app_tot
        else:
            antare, den, eur, totali = a.nr, app_den, app_eur, app_tot
        lista.append({
            'b': b, 'nr': b.nr_rendor or len(lista) + 1, 'antare': antare, 'den': den, 'eur': eur, 'totali': totali,
            'app_nr': a.nr, 'app_den': app_den, 'app_eur': app_eur, 'app_totali': app_tot,
            'para_nr': max(0, antare - a.nr) if b.ka_liste else 0,
            'para_totali': (totali - app_tot) if b.ka_liste else ZERO,
            'burimi': ('liste_app' if a.nr else 'liste') if b.ka_liste else ('app' if a.nr else 'bosh'),
            'dite': (b.data_dorezimit - b.data_marrjes).days if b.data_marrjes and b.data_dorezimit else None,
            'prishura': prishura.get(b.blloku, 0), 'g': gjendja(b, a),
        })
    pa_regjister = sorted(
        ({'blloku': k, 'nr': t.nr, 'totali': t.eur} for k, t in app.items() if k not in te_gjitha_ne_liste),
        key=lambda r: r['blloku'])
    return lista, pa_regjister


def statistika(lista):
    """Totalet dhe treguesit e një viti."""
    antare = sum(r['antare'] for r in lista)
    totali = sum((r['totali'] for r in lista), ZERO)
    dite = [r['dite'] for r in lista if r['dite'] is not None]
    mujore = [ZERO] * 12
    for r in lista:
        if r['b'].data_dorezimit:
            mujore[r['b'].data_dorezimit.month - 1] += r['totali']
    return {
        'blloqe': len(lista), 'dorezuar': sum(1 for r in lista if r['b'].data_dorezimit),
        'antare': antare, 'den': sum((r['den'] for r in lista), ZERO), 'eur': sum((r['eur'] for r in lista), ZERO),
        'totali': totali, 'mesatarja': (totali / antare) if antare else ZERO,
        'mesatarja_bllok': (totali / len(lista)) if lista else ZERO,
        'dite_mesatare': round(sum(dite) / len(dite)) if dite else None,
        'app_nr': sum(r['app_nr'] for r in lista), 'app_totali': sum((r['app_totali'] for r in lista), ZERO),
        'para_totali': sum((r['para_totali'] for r in lista), ZERO),
        'mujore': [float(m) for m in mujore],
        'dorezuar_den': sum((r['b'].dorezuar_den or ZERO for r in lista), ZERO),
        'kthyer_den': sum((r['b'].kthyer_den or ZERO for r in lista), ZERO),
        'kembimi_den': sum((r['b'].kembimi_den or ZERO for r in lista), ZERO),
    }


def krahasimi_i_viteve(lloji='antaresia'):
    """[{'viti', 'totali', 'antare', 'blloqe'}] për të gjitha vitet që kanë listë."""
    vitet = sorted({b.viti_i_listes for b in BllokuFaturave.objects.filter(lloji=lloji)})
    dalje = []
    for v in vitet:
        s = statistika(rreshtat(v, lloji)[0])
        dalje.append({'viti': v, 'totali': float(s['totali']), 'antare': s['antare'], 'blloqe': s['blloqe'],
                      'mesatarja': float(s['mesatarja']), 'den': float(s['den']), 'eur': float(s['eur'])})
    return dalje


def arkivi():
    """Të gjitha blloqet (çdo lloj, çdo vit) me gjendjen, pagesat dhe totalin — për kërkim të shpejtë.
    Totali: sipas listës kur ka, përndryshe nga aplikacioni."""
    app = {l: _app_sipas_bllokut(l) for l, _ in LLOJET_E_LISTES}
    prishura = defaultdict(set)
    for l, bl, nr in FaturaEPrishur.objects.values_list('lloji', 'blloku', 'nr_fatures'):
        if str(nr).isdigit():
            prishura[(l, bl)].add(int(nr))
    dalje = []
    for b in BllokuFaturave.objects.all():
        a = app.get(b.lloji, {}).get(b.blloku) or Totali()
        g = gjendja(b, a, prishura.get((b.lloji, b.blloku), set()))
        dalje.append({
            'b': b, 'g': g, 'viti': b.viti_i_listes, 'lloji_emri': EMRI_I_LLOJIT.get(b.lloji, b.lloji),
            'antare': (b.antare or 0) if b.ka_liste else g['pagesa'],
            'totali': b.totali_eur if b.ka_liste and b.totali_eur is not None else g['totali'],
            'den': b.shuma_den if b.ka_liste and b.shuma_den is not None else g['den'],
            'eur': b.shuma_eur if b.ka_liste and b.shuma_eur is not None else g['eur'],
            'vetem_liste': b.ka_liste and not g['pagesa'],
        })
    dalje.sort(key=lambda r: (-r['viti'], r['b'].data_dorezimit is not None,
                              -(r['b'].data_dorezimit or r['b'].data_marrjes or date.min).toordinal(), -r['b'].pk))
    return dalje


def sqarimi(b):
    """"Blloku Nr. 3297 data 01.01.2026 (01.01.26)" — si në listën e Myftinisë."""
    marrja = b.data_marrjes.strftime('%d.%m.%Y') if b.data_marrjes else '__.__.____'
    dorezimi = b.data_dorezimit.strftime('%d.%m.%y') if b.data_dorezimit else '__.__.__'
    return f'Blloku Nr. {b.blloku} data {marrja} ({dorezimi})'


# ─── Importi nga Excel (lista e dorëzuar) ────────────────────────────────────

def _data(v):
    if v in (None, ''):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for f in ('%d.%m.%Y', '%d.%m.%y', '%Y-%m-%d'):
        try:
            return datetime.strptime(str(v).strip(), f).date()
        except ValueError:
            pass
    raise ValueError(f'data "{v}" nuk lexohet (shkruani p.sh. 08.01.2026)')


def _numer(v, i_plote=False):
    if v in (None, ''):
        return None
    t = str(v).strip().replace(' ', '').replace('€', '').replace('(', '').replace(')', '')
    if isinstance(v, (int, float)):
        n = Decimal(str(v))
    else:
        if ',' in t and '.' in t:   # 2,110,400.00 ose 2.110.400,00
            t = t.replace(',', '') if t.rfind('.') > t.rfind(',') else t.replace('.', '').replace(',', '.')
        elif ',' in t:
            t = t.replace(',', '.') if len(t.split(',')[-1]) <= 2 else t.replace(',', '')
        n = Decimal(t)
    return int(n) if i_plote else n


def lexo_excel(skedari):
    """Kthen (rreshtat, gabimet). Kolonat: Viti, Nr, Blloku, Data e marrjes, Data e dorëzimit, Antarë, Shuma den,
    Shuma €, Totali €, Shënime (rreshti i parë është koka)."""
    from openpyxl import load_workbook
    ws = load_workbook(skedari, data_only=True).active
    rreshtat, gabimet = [], []
    for i, rr in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        rr = list(rr) + [None] * (10 - len(rr))
        if not any(rr[:10]) or not rr[2]:
            continue
        try:
            blloku = str(rr[2]).strip()
            if isinstance(rr[2], (int, float)):
                blloku = str(int(rr[2])).zfill(4)
            r = {
                'viti': _numer(rr[0], True), 'nr_rendor': _numer(rr[1], True), 'blloku': blloku,
                'data_marrjes': _data(rr[3]), 'data_dorezimit': _data(rr[4]), 'antare': _numer(rr[5], True),
                'shuma_den': _numer(rr[6]), 'shuma_eur': _numer(rr[7]), 'totali_eur': _numer(rr[8]),
                'shenime': str(rr[9] or '').strip()[:300],
            }
            if not r['viti'] or not 2000 <= r['viti'] <= 2100:
                raise ValueError('viti mungon ose është gabim')
            rreshtat.append(r)
        except Exception as e:   # noqa: BLE001 — çdo gabim i një rreshti tregohet te parapamja
            gabimet.append(f'Rreshti {i}: {e}')
    return rreshtat, gabimet


def ruaj_importin(rreshtat_e_lexuar, lloji='antaresia'):
    """Shton ose përditëson (sipas vitit + nr në listë, ose vitit + bllokut). Kthen (të_reja, të_përditësuara)."""
    reja = perditesuara = 0
    for r in rreshtat_e_lexuar:
        kerkimi = {'lloji': lloji, 'viti': r['viti']}
        if r['nr_rendor']:
            kerkimi['nr_rendor'] = r['nr_rendor']
        else:
            kerkimi['blloku'] = r['blloku']
        b = BllokuFaturave.objects.filter(**kerkimi).first()
        if b is None:   # blloku që u krijua vetë nga pagesat (pa vit) merr të dhënat e listës
            b = BllokuFaturave.objects.filter(lloji=lloji, blloku=r['blloku'], viti__isnull=True).first()
        if b is None:
            BllokuFaturave.objects.create(lloji=lloji, **r)
            reja += 1
        else:
            for k, v in r.items():
                setattr(b, k, v)
            b.save()
            perditesuara += 1
    return reja, perditesuara


def serializo(rreshtat_e_lexuar):
    """Për ta ruajtur parapamjen në sesion (JSON)."""
    return [{k: (v.isoformat() if isinstance(v, date) else (str(v) if isinstance(v, Decimal) else v)) for k, v in r.items()}
            for r in rreshtat_e_lexuar]


def deserializo(lista):
    dalje = []
    for r in lista:
        r = dict(r)
        for k in ('data_marrjes', 'data_dorezimit'):
            r[k] = date.fromisoformat(r[k]) if r[k] else None
        for k in ('shuma_den', 'shuma_eur', 'totali_eur'):
            r[k] = Decimal(r[k]) if r[k] not in (None, '') else None
        dalje.append(r)
    return dalje


# ─── Eksportet: Excel dhe PDF (si lista e Myftinisë, me pagesat e çdo blloku) ──

def _n(v, monedha):
    return formato_shumen(v, monedha) if v else ''


def excel(viti, lloji='antaresia'):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    lista, _ = rreshtat(viti, lloji)
    s = statistika(lista)
    wb = Workbook()
    ws = wb.active
    ws.title = f'Blloqet {viti}'
    ws.append([titulli_i_listes(lloji, viti)])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append([f'Periudha 01.01.{viti} deri 31.12.{viti}'])
    ws.append([])
    ws.append(['Nr', 'Sqarim', 'Antarë', 'Shuma den', 'Shuma €', 'Totali €', 'Në aplikacion (pagesa)', 'Në aplikacion €',
               'Para aplikacionit €', 'Ditë', 'Shënime'])
    for c in ws[4]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='2D5A1B')
    for r in lista:
        ws.append([r['nr'], sqarimi(r['b']), r['antare'] or None, float(r['den']) or None, float(r['eur']) or None,
                   float(r['totali']) or None, r['app_nr'] or None, float(r['app_totali']) or None,
                   float(r['para_totali']) or None, r['dite'], r['b'].shenime])
    ws.append(['', etiketa_e_totalit(lloji, viti), s['antare'], float(s['den']), float(s['eur']), float(s['totali']),
               s['app_nr'], float(s['app_totali']), float(s['para_totali'])])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for rr in ws.iter_rows(min_row=5, min_col=4, max_col=9):
        for c in rr:
            c.number_format = '#,##0.00'
    for kol, gj in zip('ABCDEFGHIJK', (5, 46, 9, 14, 12, 13, 12, 14, 15, 7, 30)):
        ws.column_dimensions[kol].width = gj
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def pdf(viti, lloji='antaresia', me_pagesat=False):
    """Lista e blloqeve të vitit (A4) si ajo që i dorëzohet Myftinisë; me_pagesat: pas saj, pagesat e çdo blloku."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from .raporti import fletorja_e_bllokut

    lista, _ = rreshtat(viti, lloji)
    s = statistika(lista)
    titulli = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=14, alignment=TA_CENTER, leading=18)
    nen = ParagraphStyle('n', fontName='Helvetica-Bold', fontSize=12, alignment=TA_CENTER, leading=16)
    te_dhenat = [['Nr', 'Sqarim', 'antar', 'Shuma den', 'Shuma Euro', 'Totali']]
    for r in lista:
        te_dhenat.append([r['nr'], sqarimi(r['b']), r['antare'] or '', _n(r['den'], 'MKD'), _n(r['eur'], 'EUR'), _n(r['totali'], 'EUR')])
    te_dhenat.append(['', etiketa_e_totalit(lloji, viti), s['antare'], _n(s['den'], 'MKD'), _n(s['eur'], 'EUR'), ''])
    te_dhenat.append(['', 'Gjithsejt', '', '', '', _n(s['totali'], 'EUR')])
    tabela = LongTable(te_dhenat, colWidths=[1.0 * cm, 7.6 * cm, 1.4 * cm, 2.9 * cm, 2.5 * cm, 2.8 * cm], repeatRows=1)
    tabela.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
        ('FONT', (0, -2), (-1, -1), 'Helvetica-Bold', 9.5),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E8E8E8')),
        ('ALIGN', (2, 0), (-1, -1), 'RIGHT'), ('ALIGN', (0, 0), (0, -1), 'CENTER'), ('ALIGN', (2, 0), (2, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#555555')),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    pjeset = [Paragraph(titulli_i_listes(lloji, viti), titulli), Spacer(1, 4),
              Paragraph(f'Periudha 01/01/{viti} deri 31/12/{viti}', nen), Spacer(1, 12), tabela]
    if lloji == 'antaresia':   # pasqyra me Myftininë: dorëzuar, 5%, rrogat dhe kontributet (dokumenti vjetor)
        from .models import LlogariaMyftinise
        ll = LlogariaMyftinise.objects.filter(viti=viti).first()
        rr = [['Pasqyra me Myftininë', 'den'],
              ['Dorëzuar në Myftini', _n(s['dorezuar_den'], 'MKD') or '–'],
              ['Na u kthye (5%)', _n(s['kthyer_den'], 'MKD') or '–']]
        if ll:
            rr += [['Rrogat e hoxhallarëve (dokumenti i Myftinisë)', _n(ll.rrogat_den, 'MKD') or '–'],
                   ['Kontributet / sigurimet', _n(ll.kontributet_den, 'MKD') or '–']]
            if ll.tjera_den:
                rr.append(['Të tjera', _n(ll.tjera_den, 'MKD')])
            rr.append(['Gjithsej rroga + kontribute', _n(ll.gjithsej_den, 'MKD')])
        t = Table(rr, colWidths=[10 * cm, 4 * cm])
        t.setStyle(TableStyle([
            ('FONT', (0, 0), (-1, -1), 'Helvetica', 9), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E8E8E8')), ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#888888')),
            ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]
            + ([('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 9)] if ll else [])))
        pjeset += [Spacer(1, 14), KeepTogether([t])]
    if me_pagesat:
        for r in lista:
            pagesat, totali, mungojne = fletorja_e_bllokut(r['b'].blloku, lloji)
            if not pagesat:
                continue
            pjeset += [PageBreak(), Paragraph(f'Blloku {r["b"].blloku} — pagesat e regjistruara në aplikacion', nen), Spacer(1, 8)]
            rr = [['Nr', 'Emri Prindi Mbiemri', 'Nr. fat.', 'Data', 'Denarë', 'Euro', 'Për (vitet)']]
            for p in pagesat:
                rr.append([p['nr'], p['emri'][:38], p['nr_fatures'], p['data'].strftime('%d.%m.%y'),
                           _n(p['shumat'].get('MKD'), 'MKD'), _n(p['shumat'].get('EUR'), 'EUR'), (p['pershkrimi'] or '')[:22]])
            rr.append(['', f'Totali · {totali.nr} pagesa', '', '', _n(totali.shumat['MKD'], 'MKD'), _n(totali.shumat['EUR'], 'EUR'),
                       _n(totali.eur, 'EUR')])
            t = LongTable(rr, colWidths=[1.0 * cm, 6.4 * cm, 1.7 * cm, 1.7 * cm, 2.4 * cm, 2.1 * cm, 2.9 * cm], repeatRows=1)
            t.setStyle(TableStyle([
                ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8.5),
                ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 9), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E8E8E8')),
                ('ALIGN', (4, 0), (5, -1), 'RIGHT'), ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#888888')),
                ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ]))
            pjeset.append(t)
            if mungojne:
                pjeset += [Spacer(1, 6), Paragraph('Numrat që mungojnë: ' + ', '.join(mungojne),
                                                   ParagraphStyle('m', fontName='Helvetica', fontSize=8))]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.2 * cm, rightMargin=1.2 * cm, topMargin=1.5 * cm,
                      bottomMargin=1.3 * cm, title=f'Blloqet {viti}').build(pjeset)
    return buffer.getvalue()

