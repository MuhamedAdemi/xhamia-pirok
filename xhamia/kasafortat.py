"""
Kasafortat e donacioneve: hapja, numërimi dhe hyrja e parave në Fond (një PagesaFondi për çdo monedhë),
statistikat për çdo kasafortë dhe procesverbali A4 për nënshkrim.
"""
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .fjalet import shuma_me_fjale
from .models import HapjaKasafortes, Kasaforta, KonfigurimiSistemit, PagesaFondi, formato_shumen
from .raporti import Totali


@transaction.atomic
def regjistro(form, perdoruesi):
    """Ruan hapjen dhe pagesat e fondit. Kthen hapjen."""
    cd = form.cleaned_data
    hapja = form.save(commit=False)
    hapja.arktar = perdoruesi
    hapja.numri = (HapjaKasafortes.objects.filter(data__year=hapja.data.year).aggregate(m=Max('numri'))['m'] or 0) + 1
    hapja.save()
    konf = KonfigurimiSistemit.merr()
    for i, (monedha, shuma) in enumerate(cd['shumat']):
        kursi = konf.kursi_eur if monedha == 'MKD' else konf.kursi(monedha)
        mkd = shuma if monedha == 'MKD' else shuma * kursi
        eur = shuma if monedha == 'EUR' else mkd / konf.kursi_eur
        nr = cd['numrat'][i] if cd['numrat'] else (
            f'KAS-{hapja.data:%y}-{hapja.numri:02d}-{"DEN" if monedha == "MKD" else monedha}')
        PagesaFondi.objects.create(
            hapja=hapja, blloku=cd['blloku'], nr_fatures=nr, lloji=PagesaFondi.LLOJI_KASAFORTA,
            emri_donatorit=hapja.kasaforta.emri, mbiemri_donatorit='', data_pageses=hapja.data,
            arsyeja=f'Hapja e kasafortës nr. {hapja.nr_tekst}', shenime=hapja.shenime, arktar=perdoruesi,
            monedha=monedha, shuma_monedhe=shuma, kursi_denar=kursi,
            shuma_mkd=mkd.quantize(Decimal('1'), rounding=ROUND_HALF_UP),
            shuma=eur.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
    return hapja


def _totali(pagesat):
    t = Totali()
    for p in pagesat:
        t.shto(p)
    return t


def shuma_tekst(pagesat):
    return ' + '.join(p.shuma_origjinale for p in pagesat) or '—'


def pasqyra():
    """(kasafortat me totalet, hapjet) për faqen."""
    sot = timezone.localdate()
    hapjet = list(HapjaKasafortes.objects.select_related('kasaforta', 'arktar').prefetch_related('pagesat'))
    for h in hapjet:
        h.lista = sorted(h.pagesat.all(), key=lambda p: p.pk)
        h.teksti, h.eur = shuma_tekst(h.lista), _totali(h.lista).eur
    kartat = []
    for k in Kasaforta.objects.all():
        te_sajat = [h for h in hapjet if h.kasaforta_id == k.pk]
        kartat.append({
            'k': k, 'hapje': len(te_sajat), 'e_fundit': te_sajat[0] if te_sajat else None,
            'dite': (sot - te_sajat[0].data).days if te_sajat else None,
            'viti': _totali(p for h in te_sajat if h.data.year == sot.year for p in h.lista).eur,
            'gjithsej': _totali(p for h in te_sajat for p in h.lista).eur,
        })
    return kartat, hapjet


def procesverbali_pdf(h):
    """Procesverbali A4 i hapjes: shumat me numra dhe me fjalë, kush i numëroi, nënshkrimet."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def esc(t):
        return (t or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    teksti = ParagraphStyle('p', fontName='Helvetica', fontSize=11, leading=17)
    titulli = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=17, leading=24, alignment=TA_CENTER)
    qender = ParagraphStyle('q', parent=teksti, fontSize=10, alignment=TA_CENTER)
    pagesat = sorted(h.pagesat.all(), key=lambda p: p.pk)
    ku = f' ({esc(h.kasaforta.vendndodhja)})' if h.kasaforta.vendndodhja else ''
    rreshtat = [['Monedha', 'Shuma', 'Me fjalë', 'Dokumenti']]
    for p in pagesat:
        rreshtat.append(['Denarë' if p.monedha == 'MKD' else p.monedha, formato_shumen(p.shuma_ne_monedhe, p.monedha),
                         Paragraph(esc(shuma_me_fjale(p.shuma_ne_monedhe, p.monedha)), teksti),
                         Paragraph(esc(p.fatura_tekst), ParagraphStyle('d', parent=teksti, fontSize=9, leading=12))])
    tabela = Table(rreshtat, colWidths=[2.4 * cm, 3.4 * cm, 7.8 * cm, 4.0 * cm])
    tabela.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 10), ('FONT', (0, 1), (-1, -1), 'Helvetica', 11),
        ('FONT', (1, 1), (1, -1), 'Helvetica-Bold', 12), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#E8E8E8')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#777777')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    nenshkrimet = Table([['', '', '', '', ''],
                         [Paragraph('Arkëtari', qender), '', Paragraph('Dëshmitari', qender), '', Paragraph('Kryetari i Këshillit', qender)]],
                        colWidths=[5.2 * cm, 1 * cm, 5.2 * cm, 1 * cm, 5.2 * cm], rowHeights=[2.2 * cm, None])
    nenshkrimet.setStyle(TableStyle([('LINEABOVE', (k, 1), (k, 1), 0.7, colors.black) for k in (0, 2, 4)]))
    pjeset = [
        Paragraph('KËSHILLI I XHAMISË PIROK', titulli), Paragraph(f'Procesverbal për hapjen e kasafortës nr. {h.nr_tekst}', titulli),
        Spacer(1, 16),
        Paragraph(f'Më datën <b>{h.data:%d.%m.%Y}</b> u hap <b>{esc(h.kasaforta.emri)}</b>{ku} dhe u numëruan donacionet '
                  'e vendosura në të nga xhemati, pa emër. U gjetën:', teksti),
        Spacer(1, 10), tabela, Spacer(1, 10),
        Paragraph(f'Gjithsej e shprehur në euro: <b>{formato_shumen(_totali(pagesat).eur, "EUR")}</b>. '
                  'Paratë u dorëzuan në arkë dhe u regjistruan si hyrje në Fondin e Xhamisë.', teksti),
        Paragraph(f'Paratë i numëruan: <b>{esc(h.pranishem)}</b>', teksti)]
    if h.shenime:
        pjeset.append(Paragraph(f'Shënime: {esc(h.shenime)}', teksti))
    pjeset += [Spacer(1, 24), nenshkrimet, Spacer(1, 24),
               Paragraph(f'Regjistruar në aplikacion nga {esc(h.arktar.get_full_name() or h.arktar.username)}.',
                         ParagraphStyle('f', parent=teksti, fontSize=8, textColor=colors.HexColor('#666666')))]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm, topMargin=2 * cm, bottomMargin=1.5 * cm,
                      title=f'Procesverbal kasaforta {h.nr_tekst}', author='Xhamia Pirok').build(pjeset)
    return buffer.getvalue()
