"""
"Puna e përditshme" — faqet e thjeshta si te Masjid Manager, me të cilin stafi është mësuar:
Antarësia (lista e shtëpive me ⊕ për pagesë të shpejtë), Pagesat hyrëse, Pagesat dalëse, Llojet e pagesave.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import evidenca, fletorja, word
from .kategorite import kufijte, numrat_e_kategorive

WORD = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

from .forms import llojet_hyrese_te_fondit
from .gjendja import gjendja_e_shtepive, kategorite_gratis
from .models import (
    Harxhimi, KonfigurimiSistemit, LlojiPageses, PagesaAntaresia, PagesaFondi,
    PagesaVarrezave, Shtepia, formato_shumen,
)
from .views import (
    _shtepite_paguara_ids, mund_regjistrojë, mund_shikoje, është_admin,
)

ANTARESIA, VARREZAT = 'ANTARESIA', 'VARREZAT'


def _viti(teksti, parazgjedhur):
    try:
        return int(teksti)
    except (TypeError, ValueError):
        return parazgjedhur


def _data(teksti, parazgjedhur):
    try:
        return date.fromisoformat(teksti)
    except (TypeError, ValueError):
        return parazgjedhur


def _totali(pagesat):
    """'770.322 den (12.525,56 €)' — çdo pagesë e kthyer në den dhe €, si te Masjid Manager."""
    kursi = KonfigurimiSistemit.merr().kursi_eur
    mkd = eur = Decimal('0')
    for p in pagesat:
        eur += p.shuma_eur or 0
        mkd += p.shuma_mkd if p.shuma_mkd is not None else (p.shuma_eur or 0) * (p.kursi_denar or kursi)
    return f"{formato_shumen(mkd, 'MKD')} ({formato_shumen(eur.quantize(Decimal('0.01')), 'EUR')})"


# ─── Antarësia ───────────────────────────────────────────────────────────────

@login_required
def puna_antaresia(request):
    sot = timezone.now()
    viti = _viti(request.GET.get('viti'), sot.year)
    aktive = request.GET.get('aktive', '1') != '0'
    shtepite = fletorja.rendit_abc(Shtepia.objects.filter(është_aktiv=aktive))   # ABC, jo sipas numrit
    paguar = _shtepite_paguara_ids(viti)
    gjendja = gjendja_e_shtepive(shtepite)
    gratis = kategorite_gratis()
    kategorite = _kategorite_per_zgjedhje()
    emrat = {k['id']: k for k in kategorite}
    for sh in shtepite:
        sh.ka_paguar = sh.id in paguar
        sh.gjendja = _gjendja_tekst(gjendja[sh.id], sh.kategoria_id in gratis, sot.year)
        sh.kat = emrat.get(sh.kategoria_id)
        sh.borxh_vite = len(gjendja[sh.id]['papaguara'])
        sh.borxhi = gjendja[sh.id]['borxhi']
    eshte_adm = është_admin(request.user)
    return render(request, 'puna/antaresia.html', {
        'shtepite': shtepite, 'rreshtat_html': _rreshtat_e_listes(shtepite, eshte_adm),
        'viti': viti, 'aktive': aktive, 'kerkimi': request.GET.get('q', ''),
        'kategorite': kategorite, 'pa_kategori': sum(1 for sh in shtepite if not sh.kat),
        'pagesa_e_fundit': request.session.pop('pagesa_e_fundit', None),
        'vitet': list(range(sot.year + 1, 2009, -1)),
        'totali': _totali(PagesaAntaresia.objects.filter(data_pageses__year=viti)),
        'mund_regjistroje': mund_regjistrojë(request.user), 'eshte_admin': është_admin(request.user),
        'faqja_aktive': 'puna_antaresia',
    })


def _kategorite_per_zgjedhje():
    """[{'id', 'nr', 'emri', 'pershkrimi'}] — 1–4 sipas shumës (nga më e larta), pastaj G (gratis) dhe të tjerat."""
    from .models import Kategoria
    numrat = numrat_e_kategorive()
    pershkrimet = {k.kategoria.id: f"{formato_shumen(k.eur, 'EUR')} / {formato_shumen(k.mkd, 'MKD')} e më shumë"
                   for k in kufijte() if k.kategoria}
    lista = [{'id': k.pk, 'nr': numrat.get(k.pk, ''), 'emri': k.emri, 'pershkrimi': pershkrimet.get(k.pk, '')}
             for k in Kategoria.objects.filter(është_aktiv=True)]
    lista.sort(key=lambda k: (k['nr'] == '', k['nr'] == 'G', k['nr'], k['emri']))
    for k in lista:
        if k['nr'] == 'G':
            k['pershkrimi'] = 'gratis — pa borxh antarësie'
    return lista


@login_required
@require_POST
def ndrysho_kategorine(request):
    """Kolona "Kategoria" te Antarësia: admini e zgjedh kategorinë e një shtëpie pa hapur formën."""
    from .models import Kategoria
    if not është_admin(request.user):
        return JsonResponse({'ok': False, 'gabim': 'Vetëm admini mund ta ndryshojë kategorinë.'}, status=403)
    shtepia = get_object_or_404(Shtepia, pk=_viti(request.POST.get('shtepia'), 0))
    kategoria_id = _viti(request.POST.get('kategoria'), None)
    shtepia.kategoria = get_object_or_404(Kategoria, pk=kategoria_id) if kategoria_id else None
    shtepia.save(update_fields=['kategoria'])
    return JsonResponse({'ok': True, 'kategoria': shtepia.kategoria_id or ''})


def _rreshtat_e_listes(shtepite, eshte_adm):
    """Rreshtat e tabelës së Antarësisë (1150+) ndërtohen këtu e jo me {% for %} në shabllon: i njëjti HTML,
    por ~5–10× më shpejt — kjo është faqja kryesore e punës dhe hapet pas çdo pagese."""
    from decimal import ROUND_HALF_UP
    from django.utils.html import escape as e
    from django.utils.safestring import mark_safe
    pjeset = []
    for sh in shtepite:
        pk = sh.pk
        kat = sh.kat
        if kat:
            kat_tekst = e(kat['nr'] if kat.get('nr') not in ('', None) else kat['emri'])
        if eshte_adm:
            kategoria = (f'<button type="button" class="kat-zgjidh{"" if kat else " bosh"}" data-kat-shtepia="{pk}" '
                         f'data-kat="{sh.kategoria_id or ""}" title="{(e(kat["emri"]) + " — ") if kat else ""}kliko për ta ndryshuar">'
                         f'{f"<b>{kat_tekst}</b>" if kat else "+"}</button>')
        else:
            kategoria = f'<b title="{e(kat["emri"])}">{kat_tekst}</b>' if kat else ''
        if sh.borxh_vite:
            fjala = 'vit' if sh.borxh_vite == 1 else 'vite'
            borxhi = int(Decimal(sh.borxhi or 0).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
            borxh = (f'<span class="borxh-vite{" shume" if sh.borxh_vite >= 2 else ""}">{sh.borxh_vite} {fjala}</span> '
                     f'<small>{borxhi} €</small>')
        else:
            borxh = '<span class="tekst-dytësor">—</span>'
        if eshte_adm:
            edito = (f'<a class="btn-ikon" data-me-kthim data-pk="{pk}" href="/shtepite/{pk}/edito/" '
                     f'title="Ndrysho të dhënat e shtëpisë">✏️</a>')
            fshi = f'<td class="ikon"><a class="btn-ikon" href="/shtepite/{pk}/fshi/" title="Çaktivizo">🗑️</a></td>'
        else:
            edito, fshi = f'<a class="btn-ikon" href="/shtepite/{pk}/" title="Hap">✏️</a>', ''
        # Kujdes: serveri ka Python 3.10 — pa '\' brenda {} të f-string.
        klasa = '' if sh.ka_paguar else ' class="pa-paguar"'
        pjeset.append(
            f'<tr data-statusi="{"paguar" if sh.ka_paguar else "papaguar"}"{klasa} '
            f'data-kategoria="{sh.kategoria_id or "asnje"}" data-borxh="{sh.borxh_vite}">'
            f'<td data-th>{e(sh.nr_shtepise)}</td>'
            f'<td class="ikon"><button type="button" class="btn-ikon btn-plus" data-hap="{pk}" '
            f'title="Veprimet: edito, antarësia, fondi, varrezat">+</button></td>'
            f'<td><a href="/shtepite/{pk}/" data-me-kthim data-th>{e(sh.emri_kryefamiljarit)}</a></td>'
            f'<td data-th>{e(sh.emri_prindit)}</td><td data-th>{e(sh.mbiemri_kryefamiljarit)}</td>'
            f'<td data-th>{e(sh.nr_telefoni_kryesor)}</td>'
            f'<td class="puna-kategoria" data-pa-kerkim>{kategoria}</td>'
            f'<td class="puna-gjendja{" me-borxh" if sh.gjendja[1] else ""}">{e(sh.gjendja[0])}</td>'
            f'<td class="puna-borxh" data-pa-kerkim>{borxh}</td>'
            f'<td class="ikon">{edito}</td>{fshi}</tr>')
    return mark_safe('\n'.join(pjeset))


def _gjendja_tekst(g, gratis, viti_aktual):
    """Viti i fundit i paguar për listën: (teksti, ka_borxh). Kur s'dihet asnjë pagesë, viti para borxhit
    (p.sh. borxh nga 2018 → 2017); antar i ri që s'ka paguar ende → "—"."""
    if gratis:
        return 'Gratis', False
    ka_borxh = bool(g['papaguara'])
    viti = g['paguar_deri']
    if not viti and ka_borxh and g['borxh_nga'] < viti_aktual:
        viti = g['borxh_nga'] - 1
    return (str(viti) if viti else '—'), ka_borxh


# ─── Pagesat hyrëse ──────────────────────────────────────────────────────────

def _rresht(p, per, paguesi, shenim, url_fshi):
    return {'p': p, 'per': per, 'paguesi': paguesi, 'shenim': shenim, 'shtepia': getattr(p, 'shtepia', None),
            'url_fshi': url_fshi}


@login_required
def puna_hyrese(request):
    sot = timezone.now().date()
    prej = _data(request.GET.get('prej'), date(sot.year, 1, 1))
    deri = _data(request.GET.get('deri'), sot)
    per = request.GET.get('per', '')
    afati = {'data_pageses__gte': prej, 'data_pageses__lte': deri}
    pagesat, rreshtat = [], []
    if per in ('', ANTARESIA):
        for p in PagesaAntaresia.objects.filter(**afati).select_related('shtepia'):
            pagesat.append(p)
            rreshtat.append(_rresht(p, f'Antarësia {p.vitet_tekst}', p.paguesi or p.shtepia.emri_i_plote, p.shenime,
                                    reverse('fshi_pagese_antaresia', args=[p.pk])))
    if per in ('', VARREZAT):
        for p in PagesaVarrezave.objects.filter(**afati).select_related('shtepia'):
            pagesat.append(p)
            rreshtat.append(_rresht(p, f'Varrezat {p.vitet_tekst}', p.paguesi or p.shtepia.emri_i_plote, p.shenime,
                                    reverse('fshi_pagese_varrezat', args=[p.pk])))
    if per not in (ANTARESIA, VARREZAT):
        fondi = PagesaFondi.objects.filter(**afati).select_related('shtepia')
        if per:
            fondi = fondi.filter(lloji=per)
        for p in fondi:
            pagesat.append(p)
            rreshtat.append(_rresht(p, p.lloji, f'{p.emri_donatorit} {p.mbiemri_donatorit}',
                                    ' — '.join(x for x in (p.arsyeja, p.shenime) if x),
                                    reverse('fshi_pagese_fondi', args=[p.pk])))
    from .renditja import rendi_nga, sipas_bllokut
    rendi = rendi_nga(request)
    if rendi == 'bllok':
        rreshtat = sipas_bllokut(rreshtat, pagesa=lambda r: r['p'])   # blloku pas blloku, sipas nr. të faturës
    else:
        rreshtat.sort(key=lambda r: (r['p'].data_pageses, r['p'].data_regjistrimit), reverse=True)
    return render(request, 'puna/hyrese.html', {
        'rreshtat': rreshtat, 'rendi': rendi, 'totali': _totali(pagesat), 'prej': prej, 'deri': deri, 'per': per,
        'llojet': [(ANTARESIA, 'Antarësia'), (VARREZAT, 'Varrezat')] + [(e, e) for e in llojet_hyrese_te_fondit()],
        'mund_regjistroje': mund_regjistrojë(request.user), 'eshte_admin': është_admin(request.user),
        'faqja_aktive': 'puna_hyrese',
    })


# ─── Pagesat dalëse ──────────────────────────────────────────────────────────

@login_required
def puna_dalese(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('puna_antaresia')
    sot = timezone.now().date()
    prej = _data(request.GET.get('prej'), date(sot.year, 1, 1))
    deri = _data(request.GET.get('deri'), sot)
    per = request.GET.get('per', '')
    harxhimet = Harxhimi.objects.filter(data_pageses__gte=prej, data_pageses__lte=deri).order_by(
        '-data_pageses', '-data_regjistrimit')
    if per:
        harxhimet = harxhimet.filter(lloji=per)
    harxhimet = list(harxhimet)
    llojet = LlojiPageses.emrat('DALESE')
    llojet += sorted(set(Harxhimi.objects.order_by().values_list('lloji', flat=True).distinct()) - set(llojet))
    return render(request, 'puna/dalese.html', {
        'harxhimet': harxhimet, 'totali': _totali(harxhimet), 'prej': prej, 'deri': deri, 'per': per,
        'llojet': llojet, 'eshte_admin': është_admin(request.user), 'faqja_aktive': 'puna_dalese',
    })


# ─── Llojet e pagesave ───────────────────────────────────────────────────────

@login_required
def puna_llojet(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('puna_antaresia')
    return render(request, 'puna/llojet.html', {
        'seksionet': [
            ('Hyrëse', 'HYRESE', LlojiPageses.objects.filter(drejtimi='HYRESE')),
            ('Dalëse', 'DALESE', LlojiPageses.objects.filter(drejtimi='DALESE')),
        ],
        'eshte_admin': është_admin(request.user), 'faqja_aktive': 'puna_llojet',
    })


@login_required
@require_POST
def ndrysho_llojin(request):
    """Shto / riemërto / fshi një lloj. Riemërtimi ndryshon edhe pagesat ekzistuese me atë lloj."""
    if not është_admin(request.user):
        messages.error(request, 'Vetëm admini mund t\'i ndryshojë llojet.')
        return redirect('puna_llojet')
    veprimi = request.POST.get('veprimi')
    emri = ' '.join(request.POST.get('emri', '').split())[:100]
    try:
        with transaction.atomic():
            if veprimi == 'shto' and emri:
                drejtimi = 'DALESE' if request.POST.get('drejtimi') == 'DALESE' else 'HYRESE'
                renditja = LlojiPageses.objects.filter(drejtimi=drejtimi).count()
                LlojiPageses.objects.create(drejtimi=drejtimi, emri=emri, renditja=renditja)
                messages.success(request, f'U shtua lloji «{emri}».')
            elif veprimi == 'riemerto' and emri:
                lloji = get_object_or_404(LlojiPageses, pk=request.POST.get('pk'))
                i_vjetri, lloji.emri = lloji.emri, emri
                lloji.save()
                model = PagesaFondi if lloji.drejtimi == 'HYRESE' else Harxhimi
                n = model.objects.filter(lloji=i_vjetri).update(lloji=emri)
                messages.success(request, f'«{i_vjetri}» u bë «{emri}»' + (f' (edhe te {n} pagesa).' if n else '.'))
            elif veprimi == 'fshi':
                lloji = get_object_or_404(LlojiPageses, pk=request.POST.get('pk'))
                lloji.delete()
                messages.success(request, f'Lloji «{lloji.emri}» u hoq nga lista. Pagesat e vjetra me këtë lloj mbeten.')
    except IntegrityError:
        messages.error(request, f'Lloji «{emri}» ekziston tashmë.')
    return redirect('puna_llojet')


# ─── Fletorja e antarësisë ───────────────────────────────────────────────────

@login_required
def puna_fletorja(request):
    """Shkarkimi i fletores (PDF/Excel) dhe krahasimi i një fletoreje PDF me aplikacionin."""
    raporti = None
    if request.method == 'POST':
        if not është_admin(request.user):
            messages.error(request, 'Vetëm administratori mund ta korrigjojë gjendjen.')
            return redirect('puna_fletorja')
        if request.POST.get('veprimi') == 'apliko':
            n = fletorja.apliko(request.POST.getlist('ndrysho'), request.user)
            messages.success(request, f'U korrigjua gjendja e {n} shtëpive sipas fletores.')
            return redirect('puna_fletorja')
        skedari = request.FILES.get('pdf_fletorja')
        if not skedari:
            messages.error(request, 'Zgjidhni fletoren PDF.')
        else:
            try:
                viti_i_pare, rreshtat = fletorja.lexo_fletoren(skedari)
            except Exception as e:
                messages.error(request, f'PDF-ja nuk u lexua: {e}')
            else:
                if not rreshtat:
                    messages.error(request, 'Në PDF nuk u gjet asnjë rresht me Paguar/Borxh.')
                else:
                    raporti = fletorja.krahaso(rreshtat, viti_i_pare)
    viti = timezone.localdate().year
    return render(request, 'puna/fletorja.html', {
        'raporti': raporti, 'eshte_admin': është_admin(request.user),
        'vitet': fletorja.vitet_e_fletores(), 'te_gjitha_vitet': list(range(2015, viti + 6)),
        'nga': viti - 1, 'deri': viti + 1, 'faqja_aktive': 'puna_fletorja',
    })


@login_required
def evidenca_antaresise(request):
    """Evidenca sipas shkronjave: anëtarë / kanë paguar / s'kanë paguar / gratis për vitet e zgjedhura."""
    vitet = evidenca.vitet_nga(request.GET)
    grupet, totali = evidenca.evidenca(vitet)
    # kategoritë shfaqen parazgjedhur; pasi dërgohet forma, vetëm kur shenja "Me kategoritë" është e vënë
    me_kategori = request.GET.get('kategorite', '0' if 'vitet' in request.GET else '1') == '1'
    kategorite = evidenca.kategorite_sipas_grupit() if me_kategori else None
    if kategorite:
        for g in grupet:
            g['kategorite'] = kategorite[1].get(g['grupi'], [0] * len(kategorite[0]))
    if request.GET.get('shkarko') == 'pdf':
        data = timezone.localdate()
        resp = HttpResponse(evidenca.pdf(vitet, grupet, totali, data, kategorite), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="evidenca_antaresise_{data.isoformat()}.pdf"'
        return resp
    viti = timezone.localdate().year
    return render(request, 'puna/evidenca.html', {
        'vitet': vitet, 'grupet': grupet, 'totali': totali, 'me_kategori': me_kategori,
        'kolonat_kat': kategorite[0] if kategorite else [], 'totali_kat': kategorite[2] if kategorite else [],
        'te_gjitha_vitet': list(range(2015, viti + 2)), 'faqja_aktive': 'evidenca',
    })


def borxhlinjte(min_vite=2, kategoria=''):
    """Shtëpitë aktive me të paktën `min_vite` vite antarësie pa paguar, sipas alfabetit shqip."""
    shtepite = Shtepia.objects.filter(është_aktiv=True).select_related('kategoria')
    if kategoria.isdigit():
        shtepite = shtepite.filter(kategoria_id=int(kategoria))
    elif kategoria == 'asnje':
        shtepite = shtepite.filter(kategoria__isnull=True)
    shtepite = list(shtepite)
    gjendja = gjendja_e_shtepive(shtepite)
    gratis = kategorite_gratis()
    numrat = numrat_e_kategorive()
    viti_aktual = timezone.localdate().year
    rreshtat = []
    for sh in shtepite:
        g = gjendja[sh.id]
        if sh.kategoria_id in gratis or len(g['papaguara']) < min_vite:
            continue
        rreshtat.append({'shtepia': sh, 'vite': len(g['papaguara']), 'borxhi': g['borxhi'],
                         'paguar_deri': _gjendja_tekst(g, False, viti_aktual)[0], 'kat': numrat.get(sh.kategoria_id, ''),
                         'vitet': g['papaguara']})
    rreshtat.sort(key=lambda r: (fletorja.celesi_shqip(r['shtepia'].emri_kryefamiljarit),
                                 fletorja.celesi_shqip(r['shtepia'].emri_prindit),
                                 fletorja.celesi_shqip(r['shtepia'].mbiemri_kryefamiljarit)))
    return rreshtat


@login_required
def borxhlinjte_word(request):
    """Lista Word e borxhlinjve (p.sh. 2 e më shumë vite pa paguar) — me emrin e plotë: "Adem Nexhmi Ademi"."""
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    min_vite = max(1, _viti(request.GET.get('min'), 2))
    rreshtat = borxhlinjte(min_vite, request.GET.get('kategoria', ''))
    data = timezone.localdate()
    resp = HttpResponse(word.borxhlinjte_word(rreshtat, min_vite, data), content_type=WORD)
    resp['Content-Disposition'] = f'attachment; filename="borxhlinjte_{min_vite}_vite_{data.isoformat()}.docx"'
    return resp


@login_required
def fletorja_shkarko(request, formati):
    filtri = request.GET.get('filtri', '')
    parazgjedhur = fletorja.vitet_e_fletores()
    nga = _viti(request.GET.get('nga'), parazgjedhur[0])
    deri = max(nga, min(_viti(request.GET.get('deri'), parazgjedhur[-1]), nga + 9))
    vitet, rreshtat = fletorja.rreshtat_e_fletores(filtri=filtri, vitet=list(range(nga, deri + 1)))
    data = timezone.localdate()
    emri = f'fletorja_antaresise_{data.isoformat()}'
    if formati == 'excel':
        return _fletorja_excel(emri, vitet, rreshtat, data)
    if formati == 'word':
        resp = HttpResponse(word.fletorja_word(vitet, rreshtat, data, filtri), content_type=WORD)
        resp['Content-Disposition'] = f'attachment; filename="{emri}.docx"'
        return resp
    if formati == 'krahasim':   # formati i vjetër Paguar/Borxh — e lexon "Krahaso një fletore me aplikacionin"
        resp = HttpResponse(fletorja.fletorja_pdf(vitet, rreshtat, data, filtri), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{emri}_krahasim.pdf"'
        return resp
    resp = HttpResponse(fletorja.fletorja_shtepive_pdf(vitet, rreshtat, data, filtri), content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="{emri}.pdf"'
    return resp


def _fletorja_excel(emri, vitet, rreshtat, data):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = 'Fletorja'
    fletorja.plotëso_qelizat(vitet, rreshtat)
    ws.append([f'FLETORJA E SHTËPIVE — ANTARËSIA — {data.strftime("%d.%m.%Y")}'])
    ws['A1'].font = Font(bold=True, size=14, color='1F4E79')
    koka = ['Nr.', 'Nr. Sh.', 'Emri', 'Prindi', 'Mbiemri', 'Kat.', 'Borxh'] + [str(v) for v in vitet] \
        + ['Vitet e borxhit të vjetër', 'Shënime']
    ws.append(koka)
    for c in ws[2]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F4E79')
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    qender, bold, kuq = Alignment(horizontal='center'), Font(bold=True), Font(bold=True, color='CC0000')
    for r in rreshtat:
        sh = r['shtepia']
        ws.append([r['nr'], sh.nr_shtepise, sh.emri_kryefamiljarit, sh.emri_prindit, sh.mbiemri_kryefamiljarit,
                   r['kat'], r['borxh']] + r['vlerat'] + [r['borxh_te_vjetra'], r['shenime']])
        rr = ws.max_row
        for kol in range(6, 8 + len(vitet)):
            ws.cell(row=rr, column=kol).alignment = qender
            ws.cell(row=rr, column=kol).font = bold
        if r['borxh'] not in ('/', 'G'):
            ws.cell(row=rr, column=7).font = kuq
    for kol, gjeresia in zip('ABCDEFG', (6, 8, 16, 14, 18, 6, 7)):
        ws.column_dimensions[kol].width = gjeresia
    ws.column_dimensions[ws.cell(row=2, column=len(koka) - 1).column_letter].width = 20
    ws.column_dimensions[ws.cell(row=2, column=len(koka)).column_letter].width = 26
    ws.freeze_panes = 'C3'
    ws.print_title_rows = '2:2'
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buffer = BytesIO()
    wb.save(buffer)
    resp = HttpResponse(buffer.getvalue(),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{emri}.xlsx"'
    return resp
