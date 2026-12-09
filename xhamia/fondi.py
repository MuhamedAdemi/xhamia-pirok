"""
"Fletorja e Fondit" — muaj për muaj: gjendja në fillim të muajit, hyrat (donacionet e Fondit),
daljet (harxhimet me buxhet "Fondi i Xhamisë"), bilanci i muajit dhe gjendja në fund.
Për gjithë vitin: përmbledhja e 12 muajve. Faqe, PDF (për arkiv/printim) dhe Excel.
Shumat mbahen sipas monedhës (den, €, CHF, $) — si arka — dhe gjithsej në €.
"""
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from .models import Harxhimi, PagesaFondi, formato_shumen
from .raporti import MONEDHAT, MUAJT, Totali

EMRAT_E_MONEDHAVE = {'MKD': 'Denarë', 'EUR': 'Euro', 'CHF': 'Franga', 'USD': 'Dollar'}


class Gjendja:
    """Shuma sipas monedhës + gjithsej në € (mund të jetë edhe negative)."""

    def __init__(self, shumat=None, eur=Decimal('0')):
        self.shumat = {m: Decimal((shumat or {}).get(m) or 0) for m in MONEDHAT}
        self.eur = Decimal(eur or 0)

    @classmethod
    def nga(cls, hyra, dalje, fillimi=None):
        """fillimi + hyra − dalje"""
        fillimi = fillimi or cls()
        return cls({m: fillimi.shumat[m] + hyra.shumat[m] - dalje.shumat[m] for m in MONEDHAT},
                   fillimi.eur + hyra.eur - dalje.eur)


def _hyrat(**filtri):
    return PagesaFondi.objects.filter(**filtri)


def _daljet(**filtri):
    return Harxhimi.objects.filter(burimi='FONDI', **filtri)


def _totali(pagesat):
    t = Totali()
    for p in pagesat:
        t.shto(p)
    return t


def gjendja_para(data, zekati=False):
    """Gjendja e Fondit para një date (të gjitha hyrat − të gjitha daljet deri atëherë).
    zekati=True: vetëm zekati (hyrat me "Është zekat" − daljet "Paguar nga zekati")."""
    hyrat, daljet = _hyrat(data_pageses__lt=data), _daljet(data_pageses__lt=data)
    if zekati:
        hyrat, daljet = hyrat.filter(eshte_zekat=True), daljet.filter(nga_zekati=True)
    return Gjendja.nga(_totali(hyrat), _totali(daljet))


def _zekati(fillimi, hyrat, daljet):
    """Pjesa e zekatit: {'fillimi', 'hyra', 'dalje', 'fundi', 'i_lire'} — 'i_lire' llogaritet nga thirrësi."""
    hyra = _totali([p for p in hyrat if p.eshte_zekat])
    dalje = _totali([h for h in daljet if h.nga_zekati])
    return {'fillimi': fillimi, 'hyra': hyra, 'dalje': dalje, 'fundi': Gjendja.nga(hyra, dalje, fillimi)}


def _i_lire(fundi, zekati_fundi):
    """Fondi i lirë = gjendja e plotë − zekati (i dedikuar)."""
    return Gjendja({m: fundi.shumat[m] - zekati_fundi.shumat[m] for m in MONEDHAT}, fundi.eur - zekati_fundi.eur)


def _rreshti(p, i, dalje=False):
    if dalje:   # si në fletore: Firma / personi fizik · për çka
        emri = p.marresi or p.lloji
        pershkrimi = ' — '.join(x for x in ((p.lloji if p.marresi else ''), p.pershkrimi) if x)
    else:
        emri = p.shtepia.emri_i_plote if p.shtepia_id else f'{p.emri_donatorit} {p.mbiemri_donatorit}'
        pershkrimi = ' — '.join(x for x in (p.lloji, p.arsyeja) if x)
    zekat = p.nga_zekati if dalje else p.eshte_zekat
    if zekat:
        pershkrimi = f'ZEKAT — {pershkrimi}' if pershkrimi else 'ZEKAT'
    return {'nr': i, 'pagese': p, 'emri': emri, 'pershkrimi': pershkrimi, 'fatura': p.fatura_tekst, 'zekat': zekat,
            'data': p.data_pageses, 'shumat': p.shumat_sipas_monedhes(), 'eur': p.shuma_eur}


def muaji(viti, muaji_nr):
    """Fletorja e një muaji: {'fillimi', 'hyrat', 't_hyra', 'daljet', 't_dalje', 'bilanci', 'fundi', ...}."""
    nga = date(viti, muaji_nr, 1)
    deri = date(viti + (muaji_nr == 12), muaji_nr % 12 + 1, 1)
    radha = ('data_pageses', 'blloku', 'nr_fatures', 'pk')
    hyrat = list(_hyrat(data_pageses__gte=nga, data_pageses__lt=deri).select_related('shtepia').order_by(*radha))
    daljet = list(_daljet(data_pageses__gte=nga, data_pageses__lt=deri).order_by(*radha))
    t_hyra, t_dalje = _totali(hyrat), _totali(daljet)
    fillimi = gjendja_para(nga)
    bilanci, fundi = Gjendja.nga(t_hyra, t_dalje), Gjendja.nga(t_hyra, t_dalje, fillimi)
    zekati = _zekati(gjendja_para(nga, zekati=True), hyrat, daljet)
    return {
        'zekati': zekati, 'i_lire': _i_lire(fundi, zekati['fundi']),
        'rreshtat_bilanci': [('Gjendja në fillim të muajit', fillimi), ('+ Hyrat', t_hyra), ('− Daljet', t_dalje),
                             ('= Bilanci i muajit (hyra − dalje)', bilanci), ('GJENDJA NË FUND TË MUAJIT', fundi)],
        'viti': viti, 'muaji': muaji_nr, 'emri': f'{MUAJT[muaji_nr - 1]} {viti}',
        'fillimi': fillimi,
        'hyrat': [_rreshti(p, i) for i, p in enumerate(hyrat, 1)], 't_hyra': t_hyra,
        'daljet': [_rreshti(h, i, dalje=True) for i, h in enumerate(daljet, 1)], 't_dalje': t_dalje,
        'bilanci': bilanci, 'fundi': fundi,
        'monedhat': _monedhat_ne_perdorim([t_hyra, t_dalje, fillimi]),
    }


def viti_i_plote(viti):
    """Përmbledhja e vitit: për çdo muaj hyrat, daljet, bilanci dhe gjendja në fund; plus totali i vitit."""
    hyra = [Totali() for _ in range(12)]
    dalje = [Totali() for _ in range(12)]
    for p in _hyrat(data_pageses__year=viti):
        hyra[p.data_pageses.month - 1].shto(p)
    for h in _daljet(data_pageses__year=viti):
        dalje[h.data_pageses.month - 1].shto(h)
    fillimi = gjendja_para(date(viti, 1, 1))
    gjendja, muajt = fillimi, []
    k_hyra, k_dalje = Totali(), Totali()
    for i in range(12):
        gjendja = Gjendja.nga(hyra[i], dalje[i], gjendja)
        muajt.append({'muaji': i + 1, 'emri': MUAJT[i], 'hyra': hyra[i], 'dalje': dalje[i],
                      'bilanci': Gjendja.nga(hyra[i], dalje[i]), 'fundi': gjendja})
        k_hyra.bashko(hyra[i])
        k_dalje.bashko(dalje[i])
        if i in (2, 5, 8):   # pas marsit, qershorit, shtatorit: gjithsej 3 / 6 / 9 muajt e parë
            muajt.append({'kumulativ': True, 'emri': f'Gjithsej {i + 1} muajt e parë (Jan–{MUAJT[i][:3]})',
                          'hyra': k_hyra.kopje(), 'dalje': k_dalje.kopje(),
                          'bilanci': Gjendja.nga(k_hyra, k_dalje), 'fundi': gjendja})
    t_hyra, t_dalje = Totali(), Totali()
    for i in range(12):
        t_hyra.bashko(hyra[i])
        t_dalje.bashko(dalje[i])
    zekati = _zekati(gjendja_para(date(viti, 1, 1), zekati=True), list(_hyrat(data_pageses__year=viti)),
                     list(_daljet(data_pageses__year=viti)))
    return {
        'zekati': zekati, 'i_lire': _i_lire(gjendja, zekati['fundi']),
        'viti': viti, 'fillimi': fillimi, 'muajt': muajt, 't_hyra': t_hyra, 't_dalje': t_dalje,
        'bilanci': Gjendja.nga(t_hyra, t_dalje), 'fundi': gjendja,
        'monedhat': _monedhat_ne_perdorim([t_hyra, t_dalje, fillimi]),
    }


def _monedhat_ne_perdorim(lista):
    """Denarët dhe euro gjithmonë; frangat/dollarët vetëm kur ka lëvizje në to."""
    return [m for m in MONEDHAT if m in ('MKD', 'EUR') or any(x.shumat[m] for x in lista)]


def shuma(v, monedha):
    return formato_shumen(v, monedha) if v else '–'


# ─── Excel ───────────────────────────────────────────────────────────────────

def excel(viti, muaji_nr=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    koka_stil = (Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='6B4423'))
    bold = Font(bold=True)

    def koka(rreshti):
        ws.append(rreshti)
        for c in ws[ws.max_row]:
            c.font, c.fill = koka_stil
            c.alignment = Alignment(horizontal='center')

    def ngjyros(ngjyra):
        for c in ws[ws.max_row]:
            c.font = bold
            c.fill = PatternFill('solid', fgColor=ngjyra)

    def numrat(shumat, eur):
        return [float(shumat[m]) for m in MONEDHAT] + [float(eur)]

    emrat = [EMRAT_E_MONEDHAVE[m] for m in MONEDHAT] + ['Gjithsej €']
    if muaji_nr:
        d = muaji(viti, muaji_nr)
        ws.title = d['emri'][:31]
        ws.append([f'Fletorja e Fondit — {d["emri"]} — Xhamia Pirok'])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])
        ws.append(['Gjendja në fillim të muajit', '', '', ''] + numrat(d['fillimi'].shumat, d['fillimi'].eur))
        ngjyros('EDE7DC')
        ws.append([])
        ws.append(['HYRAT (donacionet e Fondit)'])
        ws.cell(ws.max_row, 1).font = Font(bold=True, color='38761D', size=12)
        koka(['Nr.', 'Paguesi', 'Lloji / arsyeja', 'Fatura', 'Data'] + emrat)
        for r in d['hyrat']:
            ws.append([r['nr'], r['emri'], r['pershkrimi'], r['fatura'], r['data']]
                      + [float(r['shumat'].get(m) or 0) or None for m in MONEDHAT] + [float(r['eur'])])
        ws.append(['', f'Totali i hyrave · {d["t_hyra"].nr}', '', '', ''] + numrat(d['t_hyra'].shumat, d['t_hyra'].eur))
        ngjyros('D9EAD3')
        ws.append([])
        ws.append(['DALJET (harxhimet nga Fondi)'])
        ws.cell(ws.max_row, 1).font = Font(bold=True, color='C00000', size=12)
        koka(['Nr.', 'Firma / personi fizik', 'Për çka', 'Nr.', 'Data'] + emrat)
        for r in d['daljet']:
            ws.append([r['nr'], r['emri'], r['pershkrimi'], r['fatura'], r['data']]
                      + [float(r['shumat'].get(m) or 0) or None for m in MONEDHAT] + [float(r['eur'])])
        ws.append(['', f'Totali i daljeve · {d["t_dalje"].nr}', '', '', ''] + numrat(d['t_dalje'].shumat, d['t_dalje'].eur))
        ngjyros('F4CCCC')
        ws.append([])
        ws.append(['Bilanci i muajit (hyra − dalje)', '', '', '', ''] + numrat(d['bilanci'].shumat, d['bilanci'].eur))
        ngjyros('C9DAF8')
        ws.append(['Gjendja në fund të muajit', '', '', '', ''] + numrat(d['fundi'].shumat, d['fundi'].eur))
        ngjyros('F6B26B')
        zk = d['zekati']
        ws.append(['   nga të cilat: Zekati (i dedikuar për mektebin)', '', '', '', ''] + numrat(zk['fundi'].shumat, zk['fundi'].eur))
        ws.append(['   Fondi i lirë', '', '', '', ''] + numrat(d['i_lire'].shumat, d['i_lire'].eur))
        ngjyros('D9EAD3')
        gjeresite = (6, 30, 30, 20, 12)
    else:
        d = viti_i_plote(viti)
        ws.title = f'Fondi {viti}'
        ws.append([f'Fletorja e Fondit — viti {viti} — Xhamia Pirok'])
        ws['A1'].font = Font(bold=True, size=14)
        ws.append([])
        koka(['Muaji'] + [f'Hyra {e}' for e in emrat] + [f'Dalje {e}' for e in emrat] + ['Bilanci €', 'Gjendja në fund €'])
        ws.append(['Gjendja në fillim të vitit'] + [''] * (2 * len(emrat) + 1) + [float(d['fillimi'].eur)])
        ngjyros('EDE7DC')
        for m in d['muajt']:
            ws.append([m['emri']] + numrat(m['hyra'].shumat, m['hyra'].eur) + numrat(m['dalje'].shumat, m['dalje'].eur)
                      + [float(m['bilanci'].eur), float(m['fundi'].eur)])
            if m.get('kumulativ'):
                ngjyros('B4C7E7')
        ws.append([f'GJITHSEJ {viti}'] + numrat(d['t_hyra'].shumat, d['t_hyra'].eur)
                  + numrat(d['t_dalje'].shumat, d['t_dalje'].eur) + [float(d['bilanci'].eur), float(d['fundi'].eur)])
        ngjyros('F6B26B')
        zk = d['zekati']
        ws.append([])
        ws.append([f'Zekati {viti}: hyra €', float(zk['hyra'].eur), 'dalje €', float(zk['dalje'].eur),
                   'gjendja e zekatit €', float(zk['fundi'].eur), 'Fondi i lirë €', float(d['i_lire'].eur)])
        ngjyros('D9EAD3')
        gjeresite = (26,)
    for rr in ws.iter_rows(min_row=3):
        for c in rr:
            if isinstance(c.value, float):
                c.number_format = '#,##0.00'
            elif hasattr(c.value, 'year'):
                c.number_format = 'DD.MM.YYYY'
    from openpyxl.utils import get_column_letter
    for i in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(i)].width = gjeresite[i - 1] if i <= len(gjeresite) else 12
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ─── PDF ─────────────────────────────────────────────────────────────────────

def pdf(viti, muaji_nr=None):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    kafe = colors.HexColor('#6B4423')
    titulli = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=14, alignment=TA_CENTER)
    nentitull = ParagraphStyle('n', fontName='Helvetica-Bold', fontSize=11, spaceBefore=6)

    def tabela(te_dhenat, gjeresite, shuma_nga, ngjyrat=()):
        stili = [
            ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5),
            ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8.5),
            ('BACKGROUND', (0, 0), (-1, 0), kafe),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (shuma_nga, 0), (-1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#AAAAAA')),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ]
        for i, ngjyra in ngjyrat:
            stili += [('BACKGROUND', (0, i), (-1, i), colors.HexColor(ngjyra)), ('FONT', (0, i), (-1, i), 'Helvetica-Bold', 8.5)]
        t = LongTable(te_dhenat, colWidths=[g * cm for g in gjeresite], repeatRows=1)
        t.setStyle(TableStyle(stili))
        return t

    pjeset = []
    if muaji_nr:
        d = muaji(viti, muaji_nr)
        mm = d['monedhat']
        emrat = [EMRAT_E_MONEDHAVE[m] for m in mm] + ['Gjithsej €']

        def shumat(sh, eur):
            return [shuma(sh.get(m), m) for m in mm] + [shuma(eur, 'EUR')]

        gj = [0.9, 5.2, 6.4, 3.2, 1.8] + [2.3] * len(emrat)
        pjeset += [Paragraph(f'FLETORJA E FONDIT — {d["emri"].upper()}', titulli), Spacer(1, 8)]
        for emri_seksionit, rreshtat, t, ngjyra in (('Hyrat — donacionet e Fondit', d['hyrat'], d['t_hyra'], '#D9EAD3'),
                                                   ('Daljet — harxhimet nga Fondi', d['daljet'], d['t_dalje'], '#F4CCCC')):
            te_dhenat = [['Nr.', 'Paguesi' if 'Hyrat' in emri_seksionit else 'Firma / personi fizik',
                          'Përshkrimi' if 'Hyrat' in emri_seksionit else 'Për çka', 'Nr.', 'Data'] + emrat]
            for r in rreshtat:
                te_dhenat.append([r['nr'], r['emri'][:32], r['pershkrimi'][:40], r['fatura'], r['data'].strftime('%d.%m.%y')]
                                 + shumat(r['shumat'], r['eur']))
            te_dhenat.append(['', f'Totali · {t.nr}', '', '', ''] + shumat(t.shumat, t.eur))
            pjeset += [Paragraph(emri_seksionit, nentitull), Spacer(1, 3),
                       tabela(te_dhenat, gj, 5, [(len(te_dhenat) - 1, ngjyra)]), Spacer(1, 6)]
        permbledhja = [['', 'Bilanci'] + emrat,
                       ['', 'Gjendja në fillim të muajit'] + shumat(d['fillimi'].shumat, d['fillimi'].eur),
                       ['+', 'Hyrat'] + shumat(d['t_hyra'].shumat, d['t_hyra'].eur),
                       ['−', 'Daljet'] + shumat(d['t_dalje'].shumat, d['t_dalje'].eur),
                       ['=', 'Bilanci i muajit (hyra − dalje)'] + shumat(d['bilanci'].shumat, d['bilanci'].eur),
                       ['', 'GJENDJA NË FUND TË MUAJIT'] + shumat(d['fundi'].shumat, d['fundi'].eur),
                       ['', '   nga të cilat: Zekati (i dedikuar)'] + shumat(d['zekati']['fundi'].shumat, d['zekati']['fundi'].eur),
                       ['', '   Fondi i lirë'] + shumat(d['i_lire'].shumat, d['i_lire'].eur)]
        pjeset += [Paragraph('Bilanci', nentitull), Spacer(1, 3),
                   tabela(permbledhja, [0.7, 7.5] + [2.6] * len(emrat), 2,
                          [(4, '#C9DAF8'), (5, '#F6B26B'), (6, '#FFF2CC'), (7, '#D9EAD3')])]
        faqja = landscape(A4)
    else:
        d = viti_i_plote(viti)
        koka = ['Muaji', 'Hyra den', 'Hyra €', 'Hyra gjithsej €', 'Dalje den', 'Dalje €', 'Dalje gjithsej €',
                'Bilanci €', 'Gjendja në fund €']
        te_dhenat = [koka, ['Gjendja në fillim të vitit', '', '', '', '', '', '', '', shuma(d['fillimi'].eur, 'EUR')]]
        ngjyrat_kum = []
        for m in d['muajt']:
            if m.get('kumulativ'):
                ngjyrat_kum.append((len(te_dhenat), '#B4C7E7'))
            te_dhenat.append([m['emri'], shuma(m['hyra'].shumat['MKD'], 'MKD'), shuma(m['hyra'].shumat['EUR'], 'EUR'),
                              shuma(m['hyra'].eur, 'EUR'), shuma(m['dalje'].shumat['MKD'], 'MKD'),
                              shuma(m['dalje'].shumat['EUR'], 'EUR'), shuma(m['dalje'].eur, 'EUR'),
                              shuma(m['bilanci'].eur, 'EUR'), shuma(m['fundi'].eur, 'EUR')])
        te_dhenat.append([f'GJITHSEJ {viti}', shuma(d['t_hyra'].shumat['MKD'], 'MKD'), shuma(d['t_hyra'].shumat['EUR'], 'EUR'),
                          shuma(d['t_hyra'].eur, 'EUR'), shuma(d['t_dalje'].shumat['MKD'], 'MKD'),
                          shuma(d['t_dalje'].shumat['EUR'], 'EUR'), shuma(d['t_dalje'].eur, 'EUR'),
                          shuma(d['bilanci'].eur, 'EUR'), shuma(d['fundi'].eur, 'EUR')])
        zk = d['zekati']
        pjeset += [Paragraph(f'FLETORJA E FONDIT — VITI {viti}', titulli), Spacer(1, 10),
                   tabela(te_dhenat, [5.4] + [2.6] * 8, 1, [(1, '#EDE7DC'), (len(te_dhenat) - 1, '#F6B26B')] + ngjyrat_kum),
                   Spacer(1, 8),
                   tabela([['Zekati (i dedikuar për mektebin)', 'Gjendja në fillim', 'Hyra', 'Dalje', 'Gjendja në fund'],
                           ['Zekati', shuma(zk['fillimi'].eur, 'EUR'), shuma(zk['hyra'].eur, 'EUR'),
                            shuma(zk['dalje'].eur, 'EUR'), shuma(zk['fundi'].eur, 'EUR')],
                           ['Fondi i lirë (gjendja − zekati)', '', '', '', shuma(d['i_lire'].eur, 'EUR')]],
                          [7.0, 3.2, 3.2, 3.2, 3.2], 1, [(1, '#FFF2CC'), (2, '#D9EAD3')])]
        faqja = landscape(A4)

    def fundi(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(colors.HexColor('#6E6E73'))
        canvas.drawRightString(doc.pagesize[0] - 1.2 * cm, 0.7 * cm, f'Xhamia Pirok — Fletorja e Fondit — faqja {doc.page}')
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=faqja, leftMargin=1.0 * cm, rightMargin=1.0 * cm,
                            topMargin=1.1 * cm, bottomMargin=1.3 * cm, title='Fletorja e Fondit')
    doc.build(pjeset, onFirstPage=fundi, onLaterPages=fundi)
    return buffer.getvalue()


# ─── Çdo periudhë: muaj · 3-mujor · 6-mujor · vit · disa vite ───────────────
# Hyrat brenda çdo muaji renditen blloku pas blloku (sipas nr. të faturës) me ndarës për bllokun; daljet sipas datës.

PERIUDHAT = [('m', 'Muaj'), ('t', '3-mujor'), ('g', '6-mujor'), ('v', 'Vit'), ('sh', 'Disa vite')]


def kufijte(lloji, viti, nr=1, viti_nga=None):
    """(nga, deri_pa_perfshire, emri) i periudhës."""
    if lloji == 'm':
        nr = min(max(nr, 1), 12)
        return date(viti, nr, 1), date(viti + (nr == 12), nr % 12 + 1, 1), f'{MUAJT[nr - 1]} {viti}'
    if lloji == 't':
        nr = min(max(nr, 1), 4)
        a = 3 * nr - 2
        return (date(viti, a, 1), date(viti + (nr == 4), (a + 2) % 12 + 1, 1),
                f'Tremujori {nr} ({MUAJT[a - 1][:3]}–{MUAJT[a + 1][:3]}) {viti}')
    if lloji == 'g':
        nr = min(max(nr, 1), 2)
        return ((date(viti, 1, 1), date(viti, 7, 1), f'Gjashtëmujori 1 (Jan–Qer) {viti}') if nr == 1 else
                (date(viti, 7, 1), date(viti + 1, 1, 1), f'Gjashtëmujori 2 (Kor–Dhj) {viti}'))
    if lloji == 'sh':
        viti_nga = min(viti_nga or viti - 2, viti)
        return date(viti_nga, 1, 1), date(viti + 1, 1, 1), f'Vitet {viti_nga}–{viti}'
    return date(viti, 1, 1), date(viti + 1, 1, 1), f'Viti {viti}'


def _sipas_llojit(objektet, emri=lambda o: o.lloji):
    grupet = {}
    for o in objektet:
        grupet.setdefault(emri(o) or '—', Totali()).shto(o)
    return sorted(grupet.items(), key=lambda x: -x[1].eur)


def periudha(lloji, viti, nr=1, viti_nga=None):
    """Fletorja e Fondit për një periudhë: bilanci, sipas bllokut, sipas llojit, muajt (me hollësi) / vitet."""
    from .renditja import sipas_bllokut
    nga, deri, emri = kufijte(lloji, viti, nr, viti_nga)
    hyrat = list(_hyrat(data_pageses__gte=nga, data_pageses__lt=deri).select_related('shtepia')
                 .order_by('data_pageses', 'blloku', 'nr_fatures', 'pk'))
    daljet = list(_daljet(data_pageses__gte=nga, data_pageses__lt=deri).order_by('data_pageses', 'pk'))
    t_hyra, t_dalje = _totali(hyrat), _totali(daljet)
    fillimi = gjendja_para(nga)
    bilanci, fundi = Gjendja.nga(t_hyra, t_dalje), Gjendja.nga(t_hyra, t_dalje, fillimi)
    zekati = _zekati(gjendja_para(nga, zekati=True), hyrat, daljet)

    # muaj për muaj, me gjendjen që mbartet
    muajt, gjendja = [], fillimi
    v, m = nga.year, nga.month
    while date(v, m, 1) < deri:
        h_m = [p for p in hyrat if (p.data_pageses.year, p.data_pageses.month) == (v, m)]
        d_m = [x for x in daljet if (x.data_pageses.year, x.data_pageses.month) == (v, m)]
        th, td = _totali(h_m), _totali(d_m)
        rr_h = sipas_bllokut([_rreshti(p, 0) for p in h_m], pagesa=lambda r: r['pagese'])
        for i, r in enumerate(rr_h, 1):
            r['nr'] = i
        fillimi_m = gjendja
        gjendja = Gjendja.nga(th, td, gjendja)
        muajt.append({'viti': v, 'muaji': m, 'emri': f'{MUAJT[m - 1]} {v}', 'fillimi': fillimi_m,
                      'hyrat': rr_h, 'daljet': [_rreshti(x, i, dalje=True) for i, x in enumerate(d_m, 1)],
                      'hyra': th, 'dalje': td, 'bilanci': Gjendja.nga(th, td), 'fundi': gjendja})
        v, m = (v + 1, 1) if m == 12 else (v, m + 1)

    # rreshtat e tabelës përmbledhëse: muajt (me 3/6/9 muajt e parë brenda vitit) — për disa vite: vitet
    permbledhja = []
    if lloji == 'sh':
        for vv in range(nga.year, deri.year):
            mm = [x for x in muajt if x['viti'] == vv]
            h, d = Totali(), Totali()
            for x in mm:
                h.bashko(x['hyra'])
                d.bashko(x['dalje'])
            permbledhja.append({'emri': str(vv), 'lidhja': f'?periudha=v&viti={vv}', 'hyra': h, 'dalje': d,
                                'bilanci': Gjendja.nga(h, d), 'fundi': mm[-1]['fundi']})
    elif len(muajt) > 1:
        k_h, k_d = Totali(), Totali()
        for i, x in enumerate(muajt):
            permbledhja.append({'emri': x['emri'], 'lidhja': f'?periudha=m&viti={x["viti"]}&nr={x["muaji"]}',
                                'hyra': x['hyra'], 'dalje': x['dalje'], 'bilanci': x['bilanci'], 'fundi': x['fundi']})
            k_h.bashko(x['hyra'])
            k_d.bashko(x['dalje'])
            if lloji == 'v' and x['muaji'] in (3, 6, 9):
                permbledhja.append({'kumulativ': True, 'emri': f'Gjithsej {x["muaji"]} muajt e parë (Jan–{MUAJT[x["muaji"] - 1][:3]})',
                                    'hyra': k_h.kopje(), 'dalje': k_d.kopje(), 'bilanci': Gjendja.nga(k_h, k_d), 'fundi': x['fundi']})

    # blloqet e hyrave në gjithë periudhën
    blloqet = [r['bllok_i_ri'] for r in sipas_bllokut([_rreshti(p, 0) for p in hyrat], pagesa=lambda r: r['pagese'])
               if r['bllok_i_ri']]
    fjala = 'periudhës' if lloji != 'm' else 'muajit'
    return {
        'lloji': lloji, 'emri': emri, 'nga': nga, 'deri': deri, 'viti': viti, 'nr': nr,
        'fillimi': fillimi, 't_hyra': t_hyra, 't_dalje': t_dalje, 'bilanci': bilanci, 'fundi': fundi,
        'zekati': zekati, 'i_lire': _i_lire(fundi, zekati['fundi']),
        'rreshtat_bilanci': [(f'Gjendja në fillim të {fjala}', fillimi), ('+ Hyrat', t_hyra), ('− Daljet', t_dalje),
                             (f'= Bilanci i {fjala} (hyra − dalje)', bilanci), (f'GJENDJA NË FUND TË {fjala.upper()}', fundi)],
        'muajt': muajt, 'permbledhja': permbledhja, 'blloqet': blloqet,
        'llojet_hyra': _sipas_llojit(hyrat, lambda p: ('🌙 ' if p.eshte_zekat else '') + (p.lloji or '')),
        'llojet_dalje': _sipas_llojit(daljet, lambda x: ('🌙 ' if x.nga_zekati else '') + (x.lloji or '')),
        'me_hollesi': lloji != 'sh',
        'monedhat': _monedhat_ne_perdorim([t_hyra, t_dalje, fillimi]),
    }


def _ndaresi_tekst(b):
    if not b['blloku']:
        return f'Pa bllok · {b["sa"]} pagesa'
    t = b['totali']
    shumat = ' · '.join(formato_shumen(t.shumat[m], m) for m in MONEDHAT if t.shumat[m])
    return f'Blloku {b["blloku"]} · nr {b["nga"]}–{b["deri"]} · {b["sa"]} pagesa · {shumat}'


def excel_periudhe(d):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    emrat = [EMRAT_E_MONEDHAVE[m] for m in MONEDHAT] + ['Gjithsej €']

    def numrat(t):
        return [float(t.shumat[m]) or None for m in MONEDHAT] + [float(t.eur)]

    def koka(ws, rreshti):
        ws.append(rreshti)
        for c in ws[ws.max_row]:
            c.font, c.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='6B4423')
            c.alignment = Alignment(horizontal='center')

    def ngjyros(ws, ngjyra, bold=True):
        for c in ws[ws.max_row]:
            c.font = Font(bold=bold)
            c.fill = PatternFill('solid', fgColor=ngjyra)

    def formati(ws, gjeresite):
        for rr in ws.iter_rows(min_row=2):
            for c in rr:
                if isinstance(c.value, float):
                    c.number_format = '#,##0.00'
                elif hasattr(c.value, 'year'):
                    c.number_format = 'DD.MM.YYYY'
        for i in range(1, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(i)].width = gjeresite[i - 1] if i <= len(gjeresite) else 12
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    ws = wb.active
    ws.title = 'Përmbledhja'
    ws.append([f'Fletorja e Fondit — {d["emri"]} — Xhamia Pirok'])
    ws['A1'].font = Font(bold=True, size=14)
    ws.append([])
    koka(ws, ['Bilanci'] + emrat)
    for i, (etiketa, g) in enumerate(d['rreshtat_bilanci']):
        ws.append([etiketa] + [float(g.shumat[m]) for m in MONEDHAT] + [float(g.eur)])
        if i >= 3:
            ngjyros(ws, 'F6B26B' if i == 4 else 'C9DAF8')
    ws.append(['   nga të cilat: Zekati (i dedikuar)'] + [float(d['zekati']['fundi'].shumat[m]) for m in MONEDHAT]
              + [float(d['zekati']['fundi'].eur)])
    ws.append(['   Fondi i lirë'] + [float(d['i_lire'].shumat[m]) for m in MONEDHAT] + [float(d['i_lire'].eur)])
    ngjyros(ws, 'D9EAD3')
    if d['permbledhja']:
        ws.append([])
        koka(ws, ['Vitet' if d['lloji'] == 'sh' else 'Muaji'] + [f'Hyra {e}' for e in emrat] + [f'Dalje {e}' for e in emrat]
             + ['Bilanci €', 'Gjendja në fund €'])
        for x in d['permbledhja']:
            ws.append([x['emri']] + numrat(x['hyra']) + numrat(x['dalje']) + [float(x['bilanci'].eur), float(x['fundi'].eur)])
            if x.get('kumulativ'):
                ngjyros(ws, 'B4C7E7')
    ws.append([])
    koka(ws, ['Hyrat sipas bllokut', 'Nr. i faturave', 'Pagesa'] + emrat)
    for b in d['blloqet']:
        ws.append([f'Blloku {b["blloku"]}' if b['blloku'] else 'Pa bllok', f'{b["nga"]}–{b["deri"]}', b['sa']] + numrat(b['totali']))
    for titulli, llojet in (('Hyrat sipas llojit', d['llojet_hyra']), ('Daljet sipas llojit (për çka)', d['llojet_dalje'])):
        ws.append([])
        koka(ws, [titulli, 'Sa', ''] + emrat)
        for emri, t in llojet:
            ws.append([emri, t.nr, ''] + numrat(t))
    formati(ws, (40, 16, 10))

    if d['me_hollesi']:
        wh = wb.create_sheet('Hyrat')
        koka(wh, ['Muaji', 'Nr.', 'Paguesi', 'Lloji / arsyeja', 'Fatura', 'Data'] + emrat)
        wd = wb.create_sheet('Daljet')
        koka(wd, ['Muaji', 'Nr.', 'Firma / personi fizik', 'Për çka', 'Nr.', 'Data'] + emrat)
        for x in d['muajt']:
            for r in x['hyrat']:
                if r.get('bllok_i_ri'):
                    wh.append([x['emri'], '', _ndaresi_tekst(r['bllok_i_ri'])])
                    ngjyros(wh, 'EEF3EA')
                wh.append([x['emri'], r['nr'], r['emri'], r['pershkrimi'], r['fatura'], r['data']]
                          + [float(r['shumat'].get(m) or 0) or None for m in MONEDHAT] + [float(r['eur'])])
            if x['hyrat']:
                wh.append([x['emri'], '', f'Totali i hyrave · {x["hyra"].nr}', '', '', ''] + numrat(x['hyra']))
                ngjyros(wh, 'D9EAD3')
            for r in x['daljet']:
                wd.append([x['emri'], r['nr'], r['emri'], r['pershkrimi'], r['fatura'], r['data']]
                          + [float(r['shumat'].get(m) or 0) or None for m in MONEDHAT] + [float(r['eur'])])
            if x['daljet']:
                wd.append([x['emri'], '', f'Totali i daljeve · {x["dalje"].nr}', '', '', ''] + numrat(x['dalje']))
                ngjyros(wd, 'F4CCCC')
        for w in (wh, wd):
            w.freeze_panes = 'A2'
            formati(w, (16, 6, 30, 32, 20, 12))
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def pdf_periudhe(d):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    kafe = colors.HexColor('#6B4423')
    titulli = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=14, leading=18, alignment=TA_CENTER)
    nen = ParagraphStyle('n', fontName='Helvetica', fontSize=9, alignment=TA_CENTER, textColor=colors.HexColor('#555555'))
    seksion = ParagraphStyle('s', fontName='Helvetica-Bold', fontSize=11, spaceBefore=6, leading=14)
    mm = d['monedhat']
    emrat = [EMRAT_E_MONEDHAVE[m] for m in mm] + ['Gjithsej €']

    def sh(t):
        sh_ = t.shumat if hasattr(t, 'shumat') else t
        return [shuma(sh_.get(m), m) for m in mm] + [shuma(t.eur, 'EUR')]

    def tabela(te_dhenat, gjeresite, shuma_nga, ngjyrat=(), ndaresit=()):
        stili = [
            ('FONT', (0, 0), (-1, -1), 'Helvetica', 8.3), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8.3),
            ('BACKGROUND', (0, 0), (-1, 0), kafe), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('ALIGN', (shuma_nga, 0), (-1, -1), 'RIGHT'),
            ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#AAAAAA')),
            ('TOPPADDING', (0, 0), (-1, -1), 2.2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.2),
        ]
        for i, ngjyra in ngjyrat:
            stili += [('BACKGROUND', (0, i), (-1, i), colors.HexColor(ngjyra)), ('FONT', (0, i), (-1, i), 'Helvetica-Bold', 8.3)]
        for i in ndaresit:   # "Blloku 1110 · nr … · N pagesa · shumat" në gjithë gjerësinë
            stili += [('SPAN', (0, i), (-1, i)), ('BACKGROUND', (0, i), (-1, i), colors.HexColor('#EEF3EA')),
                      ('TEXTCOLOR', (0, i), (-1, i), colors.HexColor('#2D5A1B')), ('FONT', (0, i), (-1, i), 'Helvetica-Bold', 8.3),
                      ('ALIGN', (0, i), (-1, i), 'LEFT'), ('LINEABOVE', (0, i), (-1, i), 1, colors.HexColor('#2D5A1B'))]
        t = LongTable(te_dhenat, colWidths=[g * cm for g in gjeresite], repeatRows=1)
        t.setStyle(TableStyle(stili))
        return t

    pjeset = [Paragraph(f'FLETORJA E FONDIT — {d["emri"].upper()}', titulli),
              Paragraph(f'Xhamia Pirok · {d["nga"].strftime("%d.%m.%Y")} – {(d["deri"] - timedelta(days=1)).strftime("%d.%m.%Y")}', nen),
              Spacer(1, 8)]
    bil = [['', 'Bilanci'] + emrat] + [['', e] + sh(g) for e, g in d['rreshtat_bilanci']]
    bil += [['', '   nga të cilat: Zekati (i dedikuar)'] + sh(d['zekati']['fundi']), ['', '   Fondi i lirë'] + sh(d['i_lire'])]
    pjeset += [tabela(bil, [0.5, 8.0] + [2.6] * len(emrat), 2, [(4, '#C9DAF8'), (5, '#F6B26B'), (6, '#FFF2CC'), (7, '#D9EAD3')]),
               Spacer(1, 8)]
    if d['permbledhja']:
        koka = ['Vitet' if d['lloji'] == 'sh' else 'Muaji', 'Hyra den', 'Hyra €', 'Hyra gjithsej €', 'Dalje den', 'Dalje €',
                'Dalje gjithsej €', 'Bilanci €', 'Gjendja në fund €']
        rr, ngj = [koka], []
        for x in d['permbledhja']:
            if x.get('kumulativ'):
                ngj.append((len(rr), '#B4C7E7'))
            rr.append([x['emri'], shuma(x['hyra'].shumat['MKD'], 'MKD'), shuma(x['hyra'].shumat['EUR'], 'EUR'),
                       shuma(x['hyra'].eur, 'EUR'), shuma(x['dalje'].shumat['MKD'], 'MKD'), shuma(x['dalje'].shumat['EUR'], 'EUR'),
                       shuma(x['dalje'].eur, 'EUR'), shuma(x['bilanci'].eur, 'EUR'), shuma(x['fundi'].eur, 'EUR')])
        pjeset += [Paragraph('Muaj për muaj' if d['lloji'] != 'sh' else 'Vit për vit', seksion),
                   tabela(rr, [6.0] + [2.6] * 8, 1, ngj), Spacer(1, 8)]
    if d['blloqet']:
        rr = [['Hyrat sipas bllokut', 'Faturat', 'Pagesa'] + emrat]
        for b in d['blloqet']:
            rr.append([f'Blloku {b["blloku"]}' if b['blloku'] else 'Pa bllok', f'{b["nga"]}–{b["deri"]}', b['sa']] + sh(b['totali']))
        pjeset += [KeepTogether([Paragraph('Hyrat sipas bllokut (blloqet e faturave)', seksion),
                                 tabela(rr, [5.0, 4.0, 1.6] + [2.6] * len(emrat), 2)]), Spacer(1, 8)]
    for titull, llojet in (('Hyrat sipas llojit', d['llojet_hyra']), ('Daljet sipas llojit (për çka)', d['llojet_dalje'])):
        if llojet:
            rr = [[titull.split(' sipas')[0], 'Sa'] + emrat] + [[e.replace('🌙 ', 'ZEKAT — ')[:50], t.nr] + sh(t) for e, t in llojet]
            pjeset += [KeepTogether([Paragraph(titull, seksion), tabela(rr, [8.6, 1.4] + [2.6] * len(emrat), 1)]), Spacer(1, 6)]
    if d['me_hollesi']:
        gj = [0.8, 5.4, 6.2, 3.0, 1.6] + [2.3] * len(emrat)
        for x in d['muajt']:
            if not x['hyrat'] and not x['daljet']:
                continue
            pjeset += [PageBreak() if len(d['muajt']) > 1 else Spacer(1, 6),
                       Paragraph(f'{x["emri"]} — gjendja në fillim {shuma(x["fillimi"].eur, "EUR")} · hyra {shuma(x["hyra"].eur, "EUR")}'
                                 f' · dalje {shuma(x["dalje"].eur, "EUR")} · gjendja në fund {shuma(x["fundi"].eur, "EUR")}', seksion)]
            rr, ndaresit = [['Nr.', 'Paguesi', 'Lloji / arsyeja', 'Fatura', 'Data'] + emrat], []
            for r in x['hyrat']:
                if r.get('bllok_i_ri'):
                    ndaresit.append(len(rr))
                    rr.append([_ndaresi_tekst(r['bllok_i_ri'])] + [''] * (len(gj) - 1))
                rr.append([r['nr'], r['emri'][:32], r['pershkrimi'][:40], r['fatura'], r['data'].strftime('%d.%m.%y')]
                          + [shuma(r['shumat'].get(m), m) for m in mm] + [shuma(r['eur'], 'EUR')])
            rr.append(['', f'Totali i hyrave · {x["hyra"].nr}', '', '', ''] + sh(x['hyra']))
            pjeset += [Paragraph('Hyrat', seksion), tabela(rr, gj, 5, [(len(rr) - 1, '#D9EAD3')], ndaresit)]
            rr = [['Nr.', 'Firma / personi fizik', 'Për çka', 'Nr.', 'Data'] + emrat]
            for r in x['daljet']:
                rr.append([r['nr'], r['emri'][:32], r['pershkrimi'][:40], r['fatura'], r['data'].strftime('%d.%m.%y')]
                          + [shuma(r['shumat'].get(m), m) for m in mm] + [shuma(r['eur'], 'EUR')])
            rr.append(['', f'Totali i daljeve · {x["dalje"].nr}', '', '', ''] + sh(x['dalje']))
            pjeset += [Paragraph('Daljet', seksion), tabela(rr, gj, 5, [(len(rr) - 1, '#F4CCCC')])]

    def fundi(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(colors.HexColor('#6E6E73'))
        canvas.drawRightString(doc.pagesize[0] - 1.2 * cm, 0.7 * cm, f'Xhamia Pirok — Fletorja e Fondit — {d["emri"]} — faqja {doc.page}')
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=1.0 * cm, rightMargin=1.0 * cm,
                            topMargin=1.1 * cm, bottomMargin=1.3 * cm, title=f'Fletorja e Fondit — {d["emri"]}')
    doc.build(pjeset, onFirstPage=fundi, onLaterPages=fundi)
    return buffer.getvalue()
