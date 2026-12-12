from django import forms
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.core.mail import send_mail
from django.conf import settings
from django.db.models import Sum, Count, Q
from django.utils import timezone
from django.core.cache import cache
from datetime import timedelta
from django.template.loader import render_to_string
from django.urls import reverse
from io import BytesIO
from xhtml2pdf import pisa
from openpyxl import Workbook
import json
import random
import string
from decimal import Decimal

from .models import (
    ProfilStafi, ProfilShtepi, Kategoria, Shtepia, PagesaAntaresia, PagesaFondi, Harxhimi,
    PagesaVarrezave, KonfigurimiVarrezave, MesazhSMS, KonfigurimiSistemit, gjenero_nr_shtepi,
    totalet_sipas_monedhes, LlojiPageses, formato_shumen,
)
from .forms import (
    LoginForm, StafForm, KategoriaForm, ShtepiaForm,
    PagesaAntaresiaForm, PagesaFondiForm, HarxhimiForm,
    PagesaVarrezaveForm, KonfigurimiVarrezaveForm, KonfigurimiSistemitForm,
    sugjero_faturen, FushaShtepise, llojet_hyrese_te_fondit,
)
from .utils import dërgo_email_antaresia, dërgo_email_fondi, dërgo_email_varrezat, njofto_stafin
from .kategorite import caktoje_nga_pagesa
from . import renditja, sms
from .importi_pdf import importo
from .importi_excel import importo_excel
from . import raporti, backup, letrat, llogarite
from django.core.mail import EmailMessage
from pathlib import Path
from .gjendja import gjendja_e_shtepive, vitet_tekst
from . import kerkimi as kerkimi_mod
from . import duplikatet


def _gjenero_kod():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=9))


def _fshirje_3hap(request, çelësi, fshi_fn, redirect_sukses, info, mesazh_sukses='Të dhënat u fshinë me sukses.'):
    s_kod  = f'fshirje_{çelësi}_kod'
    s_ver  = f'fshirje_{çelësi}_ver'
    s_hapi = f'fshirje_{çelësi}_hapi'
    gabim_kodi = None

    if request.method == 'POST':
        veprimi = request.POST.get('veprimi')
        if veprimi == 'hapi1':
            request.session[s_kod]  = _gjenero_kod()
            request.session[s_hapi] = 2
            return redirect(request.path)
        elif veprimi == 'hapi2':
            kod_sakt  = request.session.get(s_kod, '')
            kod_hyres = request.POST.get('kodi', '').strip().upper()
            if kod_hyres == kod_sakt:
                request.session[s_ver]  = True
                request.session[s_hapi] = 3
                return redirect(request.path)
            gabim_kodi = 'Kodi i shënuar është i gabuar. Provoni përsëri.'
        elif veprimi == 'hapi3':
            if request.session.get(s_ver):
                for k in (s_kod, s_ver, s_hapi):
                    request.session.pop(k, None)
                fshi_fn()
                messages.success(request, mesazh_sukses)
                return redirect(redirect_sukses)

    hapi = int(request.session.get(s_hapi, 1))
    kod  = request.session.get(s_kod)
    return render(request, 'fshirje/konfirmo.html', {
        'hapi': hapi, 'kodi': kod, 'info': info,
        'gabim_kodi': gabim_kodi, 'step_list': [1, 2, 3],
    })


def është_admin(user):
    try:
        return user.profili.rol == 'ADMIN'
    except Exception:
        return False


def mund_shikoje(user):
    """Admini + monitoruesit: shohin faqet e administratës, por nuk ndryshojnë asgjë."""
    try:
        return user.profili.mund_shikoje
    except Exception:
        return False


def mund_regjistrojë(user):
    try:
        p = user.profili
        return p.rol == 'ADMIN' or (p.rol == 'STAF' and p.mund_regjistrojë_pagesa)
    except Exception:
        return False


def _fatura_e_lejuar(request, model, pk):
    """Pagesa për faturën PDF; llogaria e një shtëpie merr vetëm pagesat e shtëpisë së vet."""
    pagese = get_object_or_404(model, pk=pk)
    profil = getattr(request.user, 'profili_shtepi', None)
    if profil is not None and pagese.shtepia_id != profil.shtepia_id:
        raise Http404
    return pagese


def _ids_qe_mbulojne(model, viti):
    """ID-të e shtëpive që kanë një pagesë që e mbulon vitin (një faturë mund të mbulojë shumë vite)."""
    return set(model.objects.filter(viti__lte=viti, viti_deri__gte=viti).values_list('shtepia_id', flat=True))


def _tabela_vjetore(pagesat, viti_fillimit, paguar_deri, shuma_vjetore):
    """Gjendja vit për vit e një shtëpie (antarësi ose varreza).

    Një vit është i paguar nëse e mbulon një pagesë ose është ≤ paguar_deri (historik).
    Borxhi llogaritet vetëm për vitet deri te ky vit; `shuma_vjetore` është shumë fikse ose
    funksion viti → shuma (tarifa e antarësisë). Kthen (tabela, borxhi_total, vitet_papaguara)."""
    viti_aktual = timezone.now().year
    pagesat = list(pagesat.values('viti', 'viti_deri', 'shuma_paguar'))
    for pg in pagesat:
        pg['viti_deri'] = pg['viti_deri'] or pg['viti']
    viti_nga = min([viti_fillimit] + [pg['viti'] for pg in pagesat])
    viti_deri = max([viti_aktual] + [pg['viti_deri'] for pg in pagesat])
    tarifa = shuma_vjetore if callable(shuma_vjetore) else (lambda v, s=shuma_vjetore or Decimal('0'): s)

    tabela, borxhi_total, papaguara = {}, Decimal('0'), []
    for v in range(viti_nga, viti_deri + 1):
        mbulojne = [pg for pg in pagesat if pg['viti'] <= v <= pg['viti_deri']]
        if paguar_deri and v <= paguar_deri:
            tabela[v] = {'shuma_paguar': tarifa(v), 'ka_paguar': True, 'borxhi': Decimal('0'), 'historike': True}
        elif mbulojne:
            shuma = sum(pg['shuma_paguar'] / (pg['viti_deri'] - pg['viti'] + 1) for pg in mbulojne)
            tabela[v] = {'shuma_paguar': shuma.quantize(Decimal('0.01')), 'ka_paguar': True,
                         'borxhi': Decimal('0'), 'historike': False}
        elif viti_fillimit <= v <= viti_aktual:
            tabela[v] = {'shuma_paguar': Decimal('0'), 'ka_paguar': False, 'borxhi': tarifa(v), 'historike': False}
            borxhi_total += tarifa(v)
            papaguara.append(v)
    return tabela, borxhi_total, papaguara


def _shtepite_paguara_ids(viti):
    """ID-të e shtëpive që e kanë paguar antarësinë e vitit — pagesa reale + shënimi historik (paguar_deri_viti)."""
    actual = _ids_qe_mbulojne(PagesaAntaresia, viti)
    historike = set(Shtepia.objects.filter(
        paguar_deri_viti__gte=viti, është_aktiv=True
    ).values_list('id', flat=True))
    return actual | historike


def _shtepite_paguara_varrezat_ids(viti):
    """ID-të e shtëpive që e kanë paguar varrezat e vitit — pagesa reale + shënimi historik."""
    actual = _ids_qe_mbulojne(PagesaVarrezave, viti)
    historike = set(Shtepia.objects.filter(
        varrezat_paguar_deri_viti__gte=viti, është_aktiv=True
    ).values_list('id', flat=True))
    return actual | historike


def _pergjigje_excel(emri_skedarit, koka, rreshtat):
    wb = Workbook()
    ws = wb.active
    ws.append(koka)
    for r in rreshtat:
        ws.append(r)
    buffer = BytesIO()
    wb.save(buffer)
    resp = HttpResponse(
        buffer.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    resp['Content-Disposition'] = f'attachment; filename="{emri_skedarit}"'
    return resp


# ─── Auth ───────────────────────────────────────────────────────────────────

def login_view(request):
    if request.user.is_authenticated:
        return redirect('portali_shtepi' if hasattr(request.user, 'profili_shtepi') else 'dashboard')
    form = LoginForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        emri = form.cleaned_data['username'].strip()
        ekziston = User.objects.filter(username__iexact=emri).values_list('username', flat=True).first()
        user = authenticate(
            request,
            username=ekziston or emri,
            password=form.cleaned_data['password']
        )
        if user:
            try:
                if not user.profili.është_aktiv:
                    messages.error(request, 'Llogaria juaj është çaktivizuar.')
                    return render(request, 'auth/login.html', {'form': form})
            except Exception:
                pass
            login(request, user)
            if hasattr(user, 'profili_shtepi'):
                return redirect('portali_shtepi')
            return redirect('dashboard')
        messages.error(request, 'Emri i përdoruesit ose fjalëkalimi është i gabuar.')
    return render(request, 'auth/login.html', {'form': form})


def harruar_fjalekalimin(request):
    """Fjalëkalimi i harruar i portalit të shtëpisë: dërgohet një fjalëkalim i përkohshëm me SMS te numri
    i regjistruar i shtëpisë (e merr vetëm pronari i telefonit). Pa numër → kontaktoni arkëtarin."""
    if request.method == 'POST':
        teksti = request.POST.get('shtepia', '').strip().lower()
        shifrat = ''.join(c for c in teksti if c.isdigit())
        shtepi = Shtepia.objects.filter(nr_shtepise=shifrat.zfill(4), është_aktiv=True).first() if shifrat else None
        if shtepi and shtepi.nr_telefoni_kryesor and cache.add(f'harruar_fjalekalimin_{shtepi.pk}', True, 15 * 60):
            profil = llogarite.siguro_llogarine(shtepi)
            fjalekalimi = llogarite.fjalekalim_i_perkohshem()
            mesazh = sms.dergo_sms(
                shtepi.nr_telefoni_kryesor,
                f'Xhamia Pirok: Fjalekalimi juaj i ri per portalin eshte {fjalekalimi} '
                f'(perdoruesi {profil.user.username}). Ndryshojeni pasi te hyni.',
                'KONFIRMIM', None, shtepia=shtepi, ttl=sms.AFATI_PERGJIGJES, prioriteti=100,
            )
            if mesazh.statusi != 'DESHTOI':
                llogarite.rivendos(profil, fjalekalimi)
        messages.info(request, 'Nëse kjo shtëpi ka numër telefoni të regjistruar, fjalëkalimi i ri u dërgua me SMS '
                               'brenda pak minutash. Nëse nuk ju vjen, kontaktoni arkëtarin e xhamisë.')
        return redirect('harruar_fjalekalimin')
    return render(request, 'auth/harruar.html')


@login_required
def logout_view(request):
    logout(request)
    return redirect('login')


def redirect_dashboard(request):
    return redirect('dashboard')


# ─── Dashboard ──────────────────────────────────────────────────────────────

@login_required
def dashboard_antaresia(request):
    """Dashboard i Antarësisë si Power BI: treguesit, kurba mujore, sezonaliteti, mbulimi vit për vit… (xhamia/analiza.py)."""
    from . import analiza as analiza_mod
    viti_zgjedhur = int(request.GET.get('viti', timezone.now().year))
    vitit_lista = list(range(2020, timezone.now().year + 2))
    paguar_ids = _shtepite_paguara_ids(viti_zgjedhur)
    a = analiza_mod.antaresia(viti_zgjedhur)
    konteksti = {
        'viti_zgjedhur': viti_zgjedhur,
        'vitit_lista': vitit_lista,
        'total_mbledhur_m': totalet_sipas_monedhes(PagesaAntaresia.objects.filter(data_pageses__year=viti_zgjedhur)),
        'pagesat_e_fundit': PagesaAntaresia.objects.select_related('shtepia', 'arktar').order_by('-data_regjistrimit')[:10],
        'shtepite_pa_pagese': Shtepia.objects.filter(është_aktiv=True).exclude(id__in=paguar_ids)
                                             .exclude(kategoria__shuma_vjetore=0).select_related('kategoria')[:20],
        'a': a,
        'te_dhenat_bi': analiza_mod.faktet_antaresia(),
        'faqja_aktive': 'dashboard',
    }
    return render(request, 'dashboard/antaresia.html', konteksti)


@login_required
def dashboard_fondi(request):
    """Dashboard interaktiv i Fondit (si Power BI): filtrat dhe grafiket llogariten në shfletues nga faktet."""
    from . import analiza as analiza_mod
    return render(request, 'dashboard/fondi.html', {
        'te_dhenat_bi': analiza_mod.faktet_fondi(),
        'pagesat_e_fundit': PagesaFondi.objects.order_by('-data_pageses', '-pk')[:10],
        'faqja_aktive': 'dashboard_fondi',
    })


@login_required
def dashboard_varrezat(request):
    viti_zgjedhur = int(request.GET.get('viti', timezone.now().year))
    vitit_lista = list(range(2020, timezone.now().year + 2))

    # Vetëm shtëpitë që e kanë detyrim varrezat këtë vit (nga viti_fillimit_varrezave)
    me_detyrim = Shtepia.objects.filter(është_aktiv=True, viti_fillimit_varrezave__lte=viti_zgjedhur)
    total_shtepite = me_detyrim.count()

    paguar_ids = _shtepite_paguara_varrezat_ids(viti_zgjedhur)
    kane_paguar = me_detyrim.filter(id__in=paguar_ids).count()
    nuk_kane_paguar = total_shtepite - kane_paguar

    total_mbledhur = PagesaVarrezave.objects.filter(data_pageses__year=viti_zgjedhur).aggregate(
        s=Sum('shuma_paguar')
    )['s'] or 0

    total_harxhime = Harxhimi.objects.filter(
        viti=viti_zgjedhur, burimi='VARREZAT'
    ).aggregate(s=Sum('shuma_eur'))['s'] or 0
    bilanci = total_mbledhur - total_harxhime
    harxhimet_e_fundit = Harxhimi.objects.select_related('stafi').filter(
        viti=viti_zgjedhur, burimi='VARREZAT'
    ).order_by('-data_pageses')[:6]

    pagesat_e_fundit = PagesaVarrezave.objects.select_related('shtepia', 'arktar').order_by('-data_regjistrimit')[:10]

    shtepite_pa_pagese = me_detyrim.exclude(
        id__in=paguar_ids
    ).select_related('kategoria')[:20]

    konfigurimi = KonfigurimiVarrezave.merr()

    konteksti = {
        'viti_zgjedhur': viti_zgjedhur,
        'vitit_lista': vitit_lista,
        'total_shtepite': total_shtepite,
        'kane_paguar': kane_paguar,
        'nuk_kane_paguar': nuk_kane_paguar,
        'total_mbledhur': total_mbledhur,
        'total_mbledhur_m': totalet_sipas_monedhes(PagesaVarrezave.objects.filter(data_pageses__year=viti_zgjedhur)),
        'total_harxhime': total_harxhime,
        'total_harxhime_m': totalet_sipas_monedhes(Harxhimi.objects.filter(data_pageses__year=viti_zgjedhur, burimi='VARREZAT')),
        'bilanci': bilanci,
        'harxhimet_e_fundit': harxhimet_e_fundit,
        'pagesat_e_fundit': pagesat_e_fundit,
        'shtepite_pa_pagese': shtepite_pa_pagese,
        'konfigurimi': konfigurimi,
        'faqja_aktive': 'dashboard_varrezat',
    }
    return render(request, 'dashboard/varrezat.html', konteksti)


@login_required
def regjistri(request):
    """Regjistri i pagesave si fletorja: sipas radhës, me totale për bllok, muaj, 3/6 muaj dhe vit."""
    lloji = request.GET.get('lloji', 'antaresia')
    if lloji not in raporti.LLOJET:
        lloji = 'antaresia'
    periudha = request.GET.get('periudha', 'vit')
    if periudha not in dict(raporti.PERIUDHAT):
        periudha = 'vit'
    try:
        viti = int(request.GET.get('viti', timezone.now().year))
    except ValueError:
        viti = timezone.now().year

    if request.GET.get('eksporto') == 'excel':
        resp = HttpResponse(
            raporti.regjistri_excel(lloji, viti, periudha),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="regjistri_{lloji}_{viti}_{periudha}.xlsx"'
        return resp
    if request.GET.get('eksporto') == 'pdf':
        resp = HttpResponse(raporti.regjistri_pdf(lloji, viti, periudha), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="regjistri_{lloji}_{viti}_{periudha}.pdf"'
        return resp

    rreshtat, gjithsej = raporti.ndertoj_regjistrin(lloji, viti, periudha)
    return render(request, 'dashboard/regjistri.html', {
        'rreshtat': rreshtat, 'gjithsej': gjithsej,
        'lloji': lloji, 'llojet': [(k, v[0]) for k, v in raporti.LLOJET.items()],
        'periudha': periudha, 'periudhat': raporti.PERIUDHAT,
        'viti': viti, 'vitit_lista': list(range(2020, timezone.now().year + 2)),
        'me_vite': lloji != 'fondi',
        'statistika': raporti.statistika_vjetore(lloji, viti) if periudha == 'vit' else None,
        'faqja_aktive': 'regjistri',
    })


@login_required
def fletorja_fondit(request):
    """Fondi për çdo periudhë (muaj · 3-mujor · 6-mujor · vit · disa vite): gjendja në fillim, hyrat të ndara sipas
    bllokut, daljet, bilanci dhe gjendja në fund; sipas bllokut dhe sipas llojit ("për çka"). Faqe, PDF, Excel."""
    from . import fondi
    sot = timezone.localdate()

    def numri(emri, parazgjedhur):
        try:
            return int(request.GET.get(emri) or parazgjedhur)
        except ValueError:
            return parazgjedhur

    viti = numri('viti', sot.year)
    lloji = request.GET.get('periudha', '')
    if lloji not in dict(fondi.PERIUDHAT):          # lidhjet e vjetra: ?muaji=10 (muaj) / ?muaji=0 (vit)
        muaji_vjeter = numri('muaji', sot.month)
        lloji = 'm' if 1 <= muaji_vjeter <= 12 else 'v'
        nr = muaji_vjeter if lloji == 'm' else 1
    else:
        nr = numri('nr', {'m': sot.month, 't': (sot.month - 1) // 3 + 1, 'g': 1 if sot.month <= 6 else 2}.get(lloji, 1))
    viti_nga = numri('viti_nga', viti - 2)
    d = fondi.periudha(lloji, viti, nr, viti_nga)
    emri = 'fondi_' + d['emri'].lower().replace(' ', '_').replace('(', '').replace(')', '').replace('–', '-')
    if request.GET.get('eksporto') == 'pdf':
        resp = HttpResponse(fondi.pdf_periudhe(d), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{emri}.pdf"'
        return resp
    if request.GET.get('eksporto') == 'excel':
        resp = HttpResponse(fondi.excel_periudhe(d),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="{emri}.xlsx"'
        return resp
    return render(request, 'dashboard/fondi_mujor.html', {
        'd': d, 'viti': viti, 'nr': nr, 'periudha': lloji, 'viti_nga': viti_nga, 'periudhat': fondi.PERIUDHAT,
        'muajt': list(enumerate(raporti.MUAJT, 1)),
        'tremujoret': [(1, 'T1 (Jan–Mar)'), (2, 'T2 (Pri–Qer)'), (3, 'T3 (Kor–Sht)'), (4, 'T4 (Tet–Dhj)')],
        'gjashtemujoret': [(1, 'G1 (Jan–Qer)'), (2, 'G2 (Kor–Dhj)')],
        'vitit_lista': list(range(2020, sot.year + 2)), 'faqja_aktive': 'fondi_mujor',
    })


@login_required
def fletorja_bllokut(request):
    """Fletorja e një blloku faturash: të gjitha pagesat nga fatura e parë te e fundit, me totalin në den dhe €."""
    lloji = request.GET.get('lloji') if request.GET.get('lloji') in dict(raporti.LLOJET_E_BLLOQEVE) else 'antaresia'
    if request.method == 'POST' and mund_regjistrojë(request.user):
        return _faturat_e_prishura(request, lloji)
    blloqet = raporti.blloqet(lloji)
    blloku = request.GET.get('blloku', '')
    if blloku not in dict(blloqet):
        blloku = blloqet[0][0] if blloqet else ''
    if request.GET.get('eksporto') in ('pdf', 'excel') and blloku:
        if request.GET['eksporto'] == 'pdf':
            resp = HttpResponse(raporti.blloku_pdf(blloku, lloji), content_type='application/pdf')
            resp['Content-Disposition'] = f'attachment; filename="{lloji}_blloku_{blloku}.pdf"'
        else:
            resp = HttpResponse(raporti.blloku_excel(blloku, lloji),
                                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            resp['Content-Disposition'] = f'attachment; filename="{lloji}_blloku_{blloku}.xlsx"'
        return resp
    rreshtat, totali, mungojne = raporti.fletorja_e_bllokut(blloku, lloji) if blloku else ([], raporti.Totali(), [])
    return render(request, 'dashboard/blloku.html', {
        'lloji': lloji, 'llojet': raporti.LLOJET_E_BLLOQEVE,
        'blloqet': blloqet, 'blloku': blloku, 'rreshtat': rreshtat, 'totali': totali, 'mungojne': mungojne,
        'mund_shenoje': mund_regjistrojë(request.user), 'faqja_aktive': 'blloku',
    })


def _faturat_e_prishura(request, lloji):
    """Shënon (ose heq shënimin) e faturave të prishura të një blloku — një numër ose një varg numrash."""
    from urllib.parse import urlencode
    from django.urls import reverse
    from .models import FaturaEPrishur

    def kthimi(lloji, blloku):
        return redirect(f"{reverse('fletorja_bllokut')}?{urlencode({'lloji': lloji, 'blloku': blloku})}")

    if request.POST.get('hiq_prishur', '').isdigit():
        f = FaturaEPrishur.objects.filter(pk=request.POST['hiq_prishur']).first()
        if not f:
            return redirect('fletorja_bllokut')
        f.delete()
        messages.success(request, f'U hoq shënimi "e prishur" për bllok {f.blloku} nr {f.nr_fatures}.')
        return kthimi(f.lloji, f.blloku)
    if request.POST.get('lloji_prishur') in dict(raporti.LLOJET_E_BLLOQEVE):
        lloji = request.POST['lloji_prishur']
    blloku = request.POST.get('blloku_prishur', '').strip()
    nga, deri = request.POST.get('nr_nga', '').strip(), request.POST.get('nr_deri', '').strip() or None
    arsyeja = request.POST.get('arsyeja', '').strip()[:200]
    if not blloku or not nga.isdigit() or (deri and not deri.isdigit()):
        messages.error(request, 'Shkruani bllokun dhe numrin e faturës (vetëm shifra).')
        return kthimi(lloji, blloku)
    deri = deri or nga
    if int(deri) < int(nga) or int(deri) - int(nga) >= 100:
        messages.error(request, '"Deri nr" duhet të jetë pas numrit të parë (më së shumti 100 fatura njëherësh).')
        return kthimi(lloji, blloku)
    model = raporti.LLOJET[lloji][1]
    gjatesia = max(len(nga), 6)
    shtuar, me_pagese = [], []
    for n in range(int(nga), int(deri) + 1):
        nr = str(n).zfill(gjatesia)
        if model.objects.filter(blloku=blloku, nr_fatures=nr).exists():
            me_pagese.append(nr)
            continue
        _, krijuar = FaturaEPrishur.objects.get_or_create(
            lloji=lloji, blloku=blloku, nr_fatures=nr, defaults={'arsyeja': arsyeja, 'krijuar_nga': request.user})
        if krijuar:
            shtuar.append(nr)
    if shtuar:
        messages.success(request, f'U shënuan si të prishura: bllok {blloku} nr ' + ', '.join(shtuar) + '.')
    if me_pagese:
        messages.warning(request, 'Këto kanë pagesë të regjistruar, nuk u shënuan: ' + ', '.join(me_pagese)
                         + ' — nëse pagesa është gabim, ndryshojeni ose fshijeni më parë.')
    if not shtuar and not me_pagese:
        messages.info(request, 'Këto fatura ishin shënuar tashmë si të prishura.')
    return kthimi(lloji, blloku)


# Faqet e blloqeve: (emri i url-së, pamja, titulli i skedës, vetëm për ata që regjistrojnë)
FAQET_E_BLLOQEVE = [
    ('blloqet', 'dore', '📦 Në dorë', False),
    ('blloqet_i_ri', 'i_ri', '➕ Bllok i ri', True),
    ('blloqet_lista', 'lista', '📄 Lista vjetore', False),
    ('blloqet_arkivi', 'arkivi', '🗂️ Arkivi & pagesat', False),
    ('blloqet_statistika', 'statistika', '📈 Statistikat', False),
    ('blloqet_plotesimi', 'plotesimi', '✍️ Nga letra / Excel', True),
]


@login_required
def blloqet_faqja(request, pamja='dore'):
    """Blloqet e Myftinisë, të ndara në faqe: në dorë (rezervë / në përdorim / të mbushura), bllok i ri (nga telefoni),
    lista vjetore (si ajo që dorëzohet), arkivi me pagesat e çdo blloku, statistikat, plotësimi nga letra / Excel.
    Veprimet POST dhe eksportet PDF / Excel pranohen nga çdo faqe."""
    from . import blloqet
    from .forms import BllokMarrjaForm, BllokuFaturaveForm
    from .models import BllokuFaturave
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    mund = mund_regjistrojë(request.user)
    if pamja in ('i_ri', 'plotesimi') and not mund:
        return redirect('blloqet')
    llojet_e_listes = dict(blloqet.LLOJET_E_LISTES)
    lloji = request.GET.get('lloji') if request.GET.get('lloji') in llojet_e_listes else 'antaresia'
    viti = int(request.GET['viti']) if request.GET.get('viti', '').isdigit() else timezone.localdate().year
    url_faqes = {p: reverse(emri) for emri, p, _, _ in FAQET_E_BLLOQEVE}
    kthimi = f"{url_faqes['lista' if pamja == 'dore' else pamja]}?lloji={lloji}&viti={viti}"

    if request.GET.get('eksporto') == 'pdf':
        resp = HttpResponse(blloqet.pdf(viti, lloji, me_pagesat=bool(request.GET.get('me_pagesat'))), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="blloqet_{lloji}_{viti}.pdf"'
        return resp
    if request.GET.get('eksporto') == 'excel':
        resp = HttpResponse(blloqet.excel(viti, lloji), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="blloqet_{lloji}_{viti}.xlsx"'
        return resp

    form, parapamja, gabimet_importit = None, request.session.get('importi_blloqeve'), []
    form_marrja = None
    if mund:
        form_marrja = BllokMarrjaForm(initial={'lloji': request.GET.get('si') if request.GET.get('si') in dict(
            BllokuFaturave.LLOJI_CHOICES) else 'antaresia', 'data_marrjes': timezone.localdate()})
    instanca = None
    if request.GET.get('ndrysho', '').isdigit():
        instanca = get_object_or_404(BllokuFaturave, pk=request.GET['ndrysho'])
    if request.method == 'POST':
        if not mund:
            messages.error(request, 'Nuk keni leje.')
            return redirect(kthimi)
        veprimi = request.POST.get('veprimi')
        if veprimi == 'merr':
            form_marrja = BllokMarrjaForm(request.POST)
            if form_marrja.is_valid():
                b = form_marrja.save()
                messages.success(request, f'📦 Blloku {b.blloku} ({blloqet.EMRI_I_LLOJIT.get(b.lloji)}'
                                          f'{" · " + b.qellimi if b.qellimi else ""}) u shënua në rezervë.')
                if request.POST.get('edhe_nje'):   # "Ruaj dhe shëno edhe një" — mbetet te forma me të njëjtin lloj
                    return redirect(f"{url_faqes['i_ri']}?si={b.lloji}")
                return redirect(url_faqes['dore'])
            pamja = 'i_ri'
        elif veprimi == 'ruaj':
            instanca = get_object_or_404(BllokuFaturave, pk=request.POST['pk']) if request.POST.get('pk', '').isdigit() else None
            form = BllokuFaturaveForm(request.POST, instance=instanca)
            if form.is_valid():
                b = form.save()
                messages.success(request, f'Blloku {b.blloku} u ruajt.')
                lloji_i_listes = b.lloji if b.lloji in llojet_e_listes else 'antaresia'
                return redirect(f"{url_faqes['lista']}?lloji={lloji_i_listes}&viti={b.viti_i_listes}")
            pamja = 'plotesimi'
        elif veprimi == 'fshi' and është_admin(request.user):
            b = get_object_or_404(BllokuFaturave, pk=request.POST.get('pk'))
            b.delete()
            messages.success(request, f'Blloku {b.blloku} u hoq nga lista (pagesat e tij nuk preken).')
            return redirect(request.POST.get('kthehu') if request.POST.get('kthehu', '').startswith('/blloqet/') else kthimi)
        elif veprimi == 'importo' and request.FILES.get('skedari'):
            try:
                lexuar, gabimet_importit = blloqet.lexo_excel(request.FILES['skedari'])
            except Exception as e:   # noqa: BLE001
                lexuar, gabimet_importit = [], [f'Skedari nuk u lexua: {e}']
            request.session['importi_blloqeve'] = blloqet.serializo(lexuar) if lexuar else None
            parapamja = request.session['importi_blloqeve']
            pamja = 'plotesimi'
        elif veprimi == 'konfirmo' and parapamja:
            reja, perditesuara = blloqet.ruaj_importin(blloqet.deserializo(parapamja), lloji)
            request.session.pop('importi_blloqeve', None)
            messages.success(request, f'Importi u krye: {reja} blloqe të reja, {perditesuara} të përditësuara.')
            return redirect(f"{url_faqes['lista']}?lloji={lloji}&viti={viti}")
        elif veprimi == 'anulo':
            request.session.pop('importi_blloqeve', None)
            return redirect(f"{url_faqes['plotesimi']}?lloji={lloji}&viti={viti}")
        elif veprimi == 'llogaria' and është_admin(request.user):
            from .forms import LlogariaMyftiniseForm
            from .models import LlogariaMyftinise
            ekzistuese = LlogariaMyftinise.objects.filter(viti=request.POST.get('viti') or 0).first()
            dokumenti_vjeter = ekzistuese.dokumenti.name if ekzistuese and ekzistuese.dokumenti else ''
            form_llogaria = LlogariaMyftiniseForm(request.POST, request.FILES, instance=ekzistuese)
            if form_llogaria.is_valid():
                ll = form_llogaria.save(commit=False)
                ll.krijuar_nga = ll.krijuar_nga or request.user
                ll.save()
                if dokumenti_vjeter and ll.dokumenti.name != dokumenti_vjeter:
                    ll.dokumenti.storage.delete(dokumenti_vjeter)   # dokumenti i zëvendësuar
                messages.success(request, f'Llogaria e Myftinisë për {ll.viti} u ruajt.')
                return redirect(f"{url_faqes['lista']}?lloji=antaresia&viti={ll.viti}#llogaria")
            messages.error(request, 'Llogaria nuk u ruajt: ' + '; '.join(e for v in form_llogaria.errors.values() for e in v))
            return redirect(f"{url_faqes['lista']}?lloji=antaresia&viti={viti}#llogaria")

    vitet = sorted({b.viti_i_listes for b in BllokuFaturave.objects.filter(lloji=lloji)} | {timezone.localdate().year}, reverse=True)
    ctx = {
        'pamja': pamja, 'viti': viti, 'vitet': vitet, 'lloji': lloji, 'llojet': blloqet.LLOJET_E_LISTES,
        'emri_llojit': llojet_e_listes[lloji], 'mund': mund, 'eshte_admin': është_admin(request.user),
        'skedat': [(url_faqes[p], p, titulli) for _, p, titulli, vetem_mund in FAQET_E_BLLOQEVE if mund or not vetem_mund],
        'url_faqes': url_faqes, 'emrat_e_llojeve': blloqet.EMRI_I_LLOJIT,
        'faqja_aktive': f'blloqet_{pamja}',
    }
    if pamja in ('dore', 'i_ri'):
        regjistri = blloqet.regjistri()
        ctx.update({
            'regjistri': regjistri, 'statuset': blloqet.STATUSET, 'form_marrja': form_marrja,
            'grupet_e_regjistrit': [('mbushur', '✅ Të mbushura — për dorëzim', '#1baf7a',
                                     'Printoni evidencën dhe dorëzojini në Myftini.'),
                                    ('perdorim', '✍️ Në përdorim tani', '#2a78d6', 'Pagesat e reja shkojnë këtu.'),
                                    ('rezerve', '📦 Në rezervë', '#94A3B8', 'Të marrë nga Myftinia, ende pa pagesa.')],
            'te_fundit': BllokuFaturave.objects.filter(data_dorezimit__isnull=True).order_by('-krijuar_me')[:6],
            'dorezuar_se_fundmi': BllokuFaturave.objects.filter(data_dorezimit__isnull=False).order_by('-data_dorezimit', '-pk')[:5],
            'sa_ne_dore': sum(len(v) for v in regjistri.values()),
        })
    elif pamja == 'lista':
        lista, pa_regjister = blloqet.rreshtat(viti, lloji)
        stat = blloqet.statistika(lista)
        ctx.update({'lista': lista, 'pa_regjister': pa_regjister, 's': stat,
                    'titulli_listes': blloqet.titulli_i_listes(lloji, viti),
                    'etiketa_totalit': blloqet.etiketa_e_totalit(lloji, viti),
                    **_pasqyra_me_myftinine(viti, stat, lloji, request.user)})
    elif pamja == 'arkivi':
        ctx['arkivi'] = blloqet.arkivi()
        ctx['statuset'] = {'rezerve': 'Në rezervë', 'perdorim': 'Në përdorim', 'mbushur': 'E mbushur — për dorëzim',
                           'dorezuar': 'I dorëzuar'}
        ctx['vitet_arkivit'] = sorted({r['viti'] for r in ctx['arkivi']}, reverse=True)
    elif pamja == 'statistika':
        from . import analiza
        lista, _ = blloqet.rreshtat(viti, lloji)
        stat = blloqet.statistika(lista)
        krahasimi = blloqet.krahasimi_i_viteve(lloji)
        ctx.update({
            's': stat, 'krahasimi': krahasimi,
            'grafiket': {
                'blloqet': [{'blloku': r['b'].blloku, 'totali': float(r['totali']), 'app': float(r['app_totali']),
                             'antare': r['antare'],
                             'dorezuar': r['b'].data_dorezimit.strftime('%d.%m.%Y') if r['b'].data_dorezimit else ''}
                            for r in lista],
                'mujore': stat['mujore'], 'krahasimi': krahasimi, 'viti': viti},
            'mbulimi': list(reversed(analiza.antaresia(timezone.localdate().year)['mbulimi'])) if lloji == 'antaresia' else [],
        })
    elif pamja == 'plotesimi':
        if form is None:
            initial = {'viti': viti}
            if request.GET.get('shto'):
                initial['blloku'] = request.GET['shto']
            form = BllokuFaturaveForm(instance=instanca, initial=initial if instanca is None else None)
        lista, pa_regjister = blloqet.rreshtat(viti, lloji)
        ctx.update({'form': form, 'ndryshim': instanca, 'lista': lista, 'pa_regjister': pa_regjister,
                    'parapamja': blloqet.deserializo(parapamja) if parapamja else None,
                    'gabimet_importit': gabimet_importit})
    return render(request, f'dashboard/blloqet/{pamja}.html', ctx)


def _pasqyra_me_myftinine(viti, stat, lloji, user):
    """Antarësia e vitit: mbledhur → dorëzuar (den) → 5% e kthyer → rrogat e kontributet nga dokumenti i Myftinisë."""
    if lloji != 'antaresia':
        return {}
    from .forms import LlogariaMyftiniseForm
    from .models import LlogariaMyftinise
    llogaria = LlogariaMyftinise.objects.filter(viti=viti).first()
    dorezuar = stat.get('dorezuar_den') or 0
    return {
        'llogaria': llogaria,
        'pjesa_e_rrogave': round(100 * llogaria.gjithsej_den / dorezuar) if llogaria and dorezuar else None,
        'form_llogaria': (LlogariaMyftiniseForm(instance=llogaria, initial=None if llogaria else {'viti': viti})
                          if është_admin(user) else None),
    }


@login_required
def dokumenti_myftinise(request, pk):
    """Dokumenti i skanuar i llogarisë vjetore të Myftinisë — vetëm për stafin që sheh blloqet."""
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    from django.http import FileResponse, Http404
    from .models import LlogariaMyftinise
    ll = get_object_or_404(LlogariaMyftinise, pk=pk)
    if not ll.dokumenti or not ll.dokumenti.storage.exists(ll.dokumenti.name):
        raise Http404('Dokumenti nuk gjendet.')
    return FileResponse(ll.dokumenti.open('rb'), filename=Path(ll.dokumenti.name).name)


@login_required
def blloku_detaje(request, pk):
    """Një bllok: gjendja (numrat e përdorur / që mungojnë), pagesat, totalet € dhe den, dorëzimi në Myftini
    (data, këmbimi i eurove, den të dorëzuar, 5% e kthyer) dhe printimi i evidencës."""
    from . import blloqet
    from .forms import BllokDorezimiForm
    from .models import BllokuFaturave
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    b = get_object_or_404(BllokuFaturave, pk=pk)
    mund = mund_regjistrojë(request.user)
    form = BllokDorezimiForm(instance=b) if mund else None
    if request.method == 'POST' and mund:
        veprimi = request.POST.get('veprimi')
        if veprimi == 'mbyll':
            b.mbyllur_me = timezone.localdate()
            b.save(update_fields=['mbyllur_me'])
            messages.success(request, f'Blloku {b.blloku} u shënua si i mbushur.')
            return redirect('blloku_detaje', pk=b.pk)
        if veprimi == 'hap':
            b.mbyllur_me = None
            b.save(update_fields=['mbyllur_me'])
            return redirect('blloku_detaje', pk=b.pk)
        form = BllokDorezimiForm(request.POST, instance=b)
        if form.is_valid():
            b = form.save()
            messages.success(request, f'Blloku {b.blloku} u ruajt' + (f' — i dorëzuar më {b.data_dorezimit:%d.%m.%Y}, hyn te lista e {b.data_dorezimit.year}.' if b.data_dorezimit else '.'))
            return redirect('blloku_detaje', pk=b.pk)
    g = blloqet.gjendja(b)
    pagesat, _, _ = raporti.fletorja_e_bllokut(b.blloku, b.lloji) if g['pagesa'] or g['prishura'] else ([], None, None)
    sugjerimi_den = g['den'] + (b.kembimi_den or 0)
    # sa vite antarësie / varrezash u paguan në këtë bllok (2025–2026 = 2 vite)
    vite = sum(r['pagese'].nr_viteve for r in pagesat if r.get('pagese') is not None and hasattr(r['pagese'], 'nr_viteve'))
    return render(request, 'dashboard/blloku_detaje.html', {
        'emri_llojit': blloqet.EMRI_I_LLOJIT.get(b.lloji, b.get_lloji_display()), 'b': b, 'g': g, 'pagesat': pagesat, 'vite': vite, 'i_brendshem': b.lloji != 'antaresia',
        'gjithsej_den': (g['den'] + b.kembimi_den) if b.kembimi_den else None, 'form': form, 'mund': mund, 'statusi': blloqet.STATUSET[g['statusi']],
        'sugjerimi_den': sugjerimi_den, 'kursi': (b.kembimi_den / g['eur']) if b.kembimi_den and g['eur'] else None,
        'neto_den': (b.dorezuar_den - (b.kthyer_den or 0)) if b.dorezuar_den else None,
        'faqja_aktive': 'blloqet_arkivi' if b.data_dorezimit else 'blloqet_dore',
    })


@login_required
def powerbi_faqja(request):
    """Lidhjet CSV për Power BI: krijo / ndrysho / mbyll çelësin sekret dhe udhëzimet."""
    import secrets
    from . import powerbi
    if not është_admin(request.user):
        messages.error(request, 'Vetëm administratori.')
        return redirect('dashboard')
    konfigurimi = KonfigurimiSistemit.merr()
    if request.method == 'POST':
        if request.POST.get('veprimi') == 'mbyll':
            konfigurimi.celesi_powerbi = ''
            messages.success(request, 'Lidhjet për Power BI u mbyllën — askush nuk i hap më.')
        else:
            konfigurimi.celesi_powerbi = secrets.token_urlsafe(24)
            messages.success(request, 'U krijua çelës i ri. Lidhjet e vjetra nuk punojnë më — vendosni të rejat në Power BI.')
        konfigurimi.save(update_fields=['celesi_powerbi'])
        return redirect('powerbi')
    baza = request.build_absolute_uri('/')[:-1]
    lidhjet = [(emri, pershkrimi, f'{baza}{reverse("powerbi_csv", args=[emri])}?celesi={konfigurimi.celesi_powerbi}')
               for emri, (pershkrimi, _) in powerbi.TABELAT.items()] if konfigurimi.celesi_powerbi else []
    return render(request, 'backup/powerbi.html', {'lidhjet': lidhjet, 'faqja_aktive': 'powerbi'})


def powerbi_csv(request, emri):
    """Një tabelë CSV për Power BI — pa hyrje, por vetëm me çelësin sekret."""
    import secrets
    from django.http import Http404
    from . import powerbi
    celesi = KonfigurimiSistemit.merr().celesi_powerbi
    if emri not in powerbi.TABELAT or not celesi or not secrets.compare_digest(request.GET.get('celesi', ''), celesi):
        raise Http404()
    resp = HttpResponse(powerbi.csv_i_tabeles(emri), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'inline; filename="{emri}.csv"'
    resp['Cache-Control'] = 'no-store'
    return resp


@login_required
def backup_faqja(request):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')
    if request.GET.get('shkarko') == 'tani':
        emri, te_dhenat = backup.krijo_zip()
        resp = HttpResponse(te_dhenat, content_type='application/zip')
        resp['Content-Disposition'] = f'attachment; filename="{emri}"'
        return resp
    if request.GET.get('shkarko') == 'excel':
        resp = HttpResponse(
            backup.excel_i_plote(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="{backup.emri_backup()}.xlsx"'
        return resp
    from . import dokumentet
    if request.GET.get('faturat'):
        viti = int(request.GET['faturat']) if request.GET['faturat'].isdigit() else 0
        resp = HttpResponse(dokumentet.zip_i_vitit(viti), content_type='application/zip')
        resp['Content-Disposition'] = f'attachment; filename="faturat_e_skanuara_{viti}.zip"'
        return resp
    if request.method == 'POST' and request.POST.get('hiq_faturat', '').isdigit():
        viti = int(request.POST['hiq_faturat'])
        n = dokumentet.hiq_te_vitit(viti)
        messages.success(request, f'U hoqën nga serveri {n} fatura të skanuara të vitit {viti}. '
                                  'Harxhimet mbeten; faturat i keni te ZIP-i i shkarkuar.')
        return redirect('backup')
    skedari = request.GET.get('skedari')
    if skedari:
        rruga = backup.dosja_backup() / Path(skedari).name
        if not rruga.exists() or rruga.suffix != '.zip':
            messages.error(request, 'Backup-i nuk u gjet.')
            return redirect('backup')
        resp = HttpResponse(rruga.read_bytes(), content_type='application/zip')
        resp['Content-Disposition'] = f'attachment; filename="{rruga.name}"'
        return resp
    return render(request, 'backup/faqja.html', {
        'faturat': dokumentet.statistika(),
        'backupet': backup.lista_backup(),
        'dosja': backup.dosja_backup(),
        'faqja_aktive': 'backup',
    })


@login_required
def fillo_nga_zero(request):
    """Fshin të gjitha të dhënat e testimit (shtëpi, pagesa, harxhime, SMS) — me 3 hapa konfirmimi."""
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')
    numrat = backup.numrat_per_fshirje()
    return _fshirje_3hap(
        request,
        çelësi='fillo_nga_zero',
        fshi_fn=backup.fillo_nga_zero,
        redirect_sukses=reverse('importo_shtepite'),
        info={
            'lloji':     'TË GJITHA të dhënat e regjistruara',
            'emri':      'Fillo nga zero',
            'detaje':    ' · '.join(f'{k}: {v}' for k, v in numrat.items()) + '. '
                         'Ruhen: stafi, fjalëkalimet, kategoritë dhe konfigurimi. '
                         'Para fshirjes ruhet automatikisht një backup në server.',
            'url_anulo': reverse('backup'),
        },
        mesazh_sukses='Të dhënat e testimit u fshinë. Tani importoni shtëpitë nga Excel-i.',
    )


@login_required
def letrat_borxh(request):
    """Letrat "Informim" për anëtarët me borxh: PDF për postë (të gjitha ose një shtëpi) dhe dërgim me email."""
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')
    params = request.POST if request.method == 'POST' else request.GET
    o = letrat.opsionet_nga(params)
    shtepite = Shtepia.objects.filter(është_aktiv=True).order_by('nr_shtepise')
    shtepi_id = request.GET.get('shtepi', '')
    if shtepi_id.isdigit():
        shtepite = Shtepia.objects.filter(pk=shtepi_id)
        o['min_vite'] = 1
        o['vite_sakte'] = []
    # të gjitha me borxh një herë (edhe për numrin te secila kuti), pastaj zgjedhja
    te_gjitha = letrat.letrat_per(shtepite, o['viti_deri'], 1)
    if o['vite_sakte']:
        lista = [l for l in te_gjitha if letrat.perputhet(len(l['vitet']), set(o['vite_sakte']))]
    else:
        lista = [l for l in te_gjitha if len(l['vitet']) >= o['min_vite']]
    sipas_viteve = {}
    for l in te_gjitha:
        n = min(len(l['vitet']), 10)
        sipas_viteve[n] = sipas_viteve.get(n, 0) + 1
    veprimi = params.get('veprimi') or params.get('shkarko')

    if veprimi in ('pdf', 'word') and not lista and shtepi_id.isdigit():   # nga faqja e shtëpisë
        messages.warning(request, f'Kjo shtëpi nuk ka borxh deri në vitin {o["viti_deri"]} — letra nuk u krijua.')
        return redirect('detaje_shtepia', pk=int(shtepi_id))

    if veprimi == 'pdf':
        if not lista:
            messages.warning(request, 'Nuk ka asnjë shtëpi me borxh sipas këtyre kritereve.')
            return redirect('letrat_borxh')
        emri = f'letra_{lista[0]["shtepi"].nr_shtepise}.pdf' if len(lista) == 1 else f'letrat_borxh_{o["viti_deri"]}.pdf'
        resp = HttpResponse(letrat.pdf(lista, o), content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="{emri}"'
        return resp

    if veprimi == 'word':
        if not lista:
            messages.warning(request, 'Nuk ka asnjë shtëpi me borxh sipas këtyre kritereve.')
            return redirect('letrat_borxh')
        from .word import letrat_word
        resp = HttpResponse(letrat_word(lista, o),
                            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        pjesa = ('vetem_' + '-'.join(map(str, o['vite_sakte']))) if o['vite_sakte'] else f'{o["min_vite"]}'
        emri = (f'letra_informim_{lista[0]["shtepi"].nr_shtepise}.docx' if shtepi_id.isdigit() else
                f'letrat_informim_{o["viti_deri"]}_{pjesa}vite.docx')
        resp['Content-Disposition'] = f'attachment; filename="{emri}"'
        return resp

    if veprimi == 'email' and request.method == 'POST' and not është_admin(request.user):
        messages.error(request, 'Vetëm administratori mund të dërgojë letra.')
    elif veprimi == 'email' and request.method == 'POST':
        te_derguara, deshtuara = 0, []
        for l in lista:
            sh = l['shtepi']
            adresa = sh.email or sh.kontakt_sporadik_email
            if not adresa:
                continue
            try:
                msg = EmailMessage(
                    subject='Informim — anëtarësia e Xhamisë Pirok',
                    body=letrat.teksti_email(l, o),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[adresa],
                )
                msg.attach(f'Informim_{sh.nr_shtepise}.pdf', letrat.pdf([l], o), 'application/pdf')
                msg.send()
                te_derguara += 1
            except Exception as e:
                deshtuara.append(f'{l["emri"]} ({e})')
        if te_derguara:
            messages.success(request, f'Letra u dërgua me email te {te_derguara} shtëpi.')
        if deshtuara:
            messages.error(request, 'Nuk u dërgua te: ' + '; '.join(deshtuara[:10]))
        if not te_derguara and not deshtuara:
            messages.warning(request, 'Asnjë nga këto shtëpi nuk ka email të regjistruar.')

    return render(request, 'letrat/faqja.html', {
        'letrat': lista, 'o': o,
        'me_email': sum(1 for l in lista if l['shtepi'].email or l['shtepi'].kontakt_sporadik_email),
        'gjithsej_vite': sum(len(l['vitet']) for l in lista),
        'kutite_viteve': [(n, f'{n}+' if n == 10 else str(n), sipas_viteve.get(n, 0), n in o['vite_sakte'])
                          for n in range(1, 11)],
        'vitit_lista': list(range(timezone.localdate().year - 2, timezone.localdate().year + 1)),
        'faqja_aktive': 'letrat',
    })


# ─── Shtëpitë ───────────────────────────────────────────────────────────────

@login_required
def lista_shtepive(request):
    kerkimi = request.GET.get('kerkimi', '')
    kategoria_id = request.GET.get('kategoria', '')
    statusi = request.GET.get('statusi', 'aktive')
    viti = request.GET.get('viti', '')
    pagesa_statusi = request.GET.get('pagesa_statusi', '')
    borxhi_filter = request.GET.get('borxhi', '')

    shtepite = Shtepia.objects.select_related('kategoria', 'regjistruar_nga')

    if statusi == 'aktive':
        shtepite = shtepite.filter(është_aktiv=True)
    elif statusi == 'joaktive':
        shtepite = shtepite.filter(është_aktiv=False)

    if kategoria_id:
        shtepite = shtepite.filter(kategoria_id=kategoria_id)

    viti_status = int(viti) if viti else timezone.now().year
    paguar_ids = _shtepite_paguara_ids(viti_status)

    if pagesa_statusi == 'papaguar':
        shtepite = shtepite.exclude(id__in=paguar_ids)
    elif pagesa_statusi == 'paguar':
        shtepite = shtepite.filter(id__in=paguar_ids)

    shtepite = kerkimi_mod.filtro(shtepite, kerkimi, kerkimi_mod.fushat_e_shtepise)
    from .fletorja import rendit_abc
    shtepite = rendit_abc(shtepite)   # sipas alfabetit (emri, prindi, mbiemri), jo sipas numrit
    gjendja = gjendja_e_shtepive(shtepite)
    for sh in shtepite:
        g = gjendja[sh.id]
        sh.nr_papaguara, sh.vitet_papaguara, sh.borxhi_minimal = len(g['papaguara']), vitet_tekst(g['papaguara']), g['borxhi']
    if borxhi_filter == 'pa':
        shtepite = [sh for sh in shtepite if not sh.nr_papaguara]
    elif borxhi_filter == '1':
        shtepite = [sh for sh in shtepite if sh.nr_papaguara == 1]
    elif borxhi_filter == '2':
        shtepite = [sh for sh in shtepite if sh.nr_papaguara >= 2]
    elif borxhi_filter == '5':
        shtepite = [sh for sh in shtepite if sh.nr_papaguara >= 5]
    elif borxhi_filter == '10':
        shtepite = [sh for sh in shtepite if sh.nr_papaguara >= 10]

    if request.GET.get('eksporto') == 'excel':
        koka = [
            'Nr.', 'Emri', 'Emri i Prindit', 'Mbiemri', 'Telefoni', 'Email', 'Statusi',
            f'Ka Paguar ({viti_status})', 'Vite pa paguar', 'Vitet pa paguar', 'Borxhi minimal (€)',
        ]
        rreshtat = [
            [
                sh.nr_shtepise, sh.emri_kryefamiljarit, sh.emri_prindit, sh.mbiemri_kryefamiljarit,
                sh.nr_telefoni_kryesor, sh.email, 'Aktive' if sh.është_aktiv else 'Joaktive',
                'Po' if sh.id in paguar_ids else 'Jo', sh.nr_papaguara, sh.vitet_papaguara, float(sh.borxhi_minimal),
            ]
            for sh in shtepite
        ]
        return _pergjigje_excel(f'shtepite_{timezone.now().date()}.xlsx', koka, rreshtat)

    total_ne_liste = len(shtepite)
    kane_paguar_ne_liste = sum(1 for sh in shtepite if sh.id in paguar_ids)
    borxhi_ne_liste = sum((sh.borxhi_minimal for sh in shtepite), Decimal('0'))
    vite_ne_liste = sum(sh.nr_papaguara for sh in shtepite)

    konteksti = {
        'shtepite': shtepite,
        'kategoritë': Kategoria.objects.filter(është_aktiv=True),
        'kerkimi': kerkimi,
        'kategoria_id': kategoria_id,
        'statusi': statusi,
        'viti': viti,
        'viti_status': viti_status,
        'paguar_ids': paguar_ids,
        'total_ne_liste': total_ne_liste,
        'kane_paguar_ne_liste': kane_paguar_ne_liste,
        'nuk_kane_paguar_ne_liste': total_ne_liste - kane_paguar_ne_liste,
        'pagesa_statusi': pagesa_statusi,
        'borxhi_filter': borxhi_filter,
        'borxhi_ne_liste': borxhi_ne_liste,
        'vite_ne_liste': vite_ne_liste,
        'vitit_lista': list(range(2020, timezone.now().year + 2)),
        'faqja_aktive': 'shtepite',
    }
    return render(request, 'shtepite/lista.html', konteksti)


@login_required
def shto_shtepi(request):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje për këtë veprim.')
        return redirect('lista_shtepive')
    nr_i_ri = gjenero_nr_shtepi()
    if request.method == 'POST':
        form = ShtepiaForm(request.POST)
    else:
        form = ShtepiaForm(initial={'nr_shtepise': nr_i_ri})
    if request.method == 'POST' and form.is_valid():
        shtepi = form.save(commit=False)
        shtepi.regjistruar_nga = request.user
        shtepi.save()
        messages.success(request, f'Shtëpia #{shtepi.nr_shtepise} u regjistrua me sukses.')
        return redirect('detaje_shtepia', pk=shtepi.pk)
    return render(request, 'shtepite/forma.html', {
        'form': form, 'titulli': 'Shto Shtëpi të Re',
        'nr_i_ri': nr_i_ri, 'faqja_aktive': 'shtepite',
    })


@login_required
def importo_shtepite(request):
    """Regjistron shtëpitë nga eksporti PDF i "Masjid Manager" (lista e të gjithave + lista e të paguarave)."""
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')

    raporti, vetem_prove = None, False
    viti_paguar = timezone.now().year
    if request.method == 'POST' and request.POST.get('burimi') == 'excel':
        vetem_prove = request.POST.get('veprimi') != 'importo'
        skedari = request.FILES.get('xlsx_shtepite')
        if not skedari:
            messages.error(request, 'Zgjidhni skedarin Excel.')
        else:
            try:
                raporti_excel = importo_excel(skedari, request.user, vetem_prove)
            except Exception as e:
                messages.error(request, f'Excel-i nuk u lexua: {e}')
            else:
                if raporti_excel['gabime']:
                    messages.error(request, 'Excel-i ka gabime — asgjë nuk u ruajt. Korrigjojini dhe provoni sërish.')
                elif not vetem_prove:
                    messages.success(request, f"U regjistruan {raporti_excel['te_reja']} shtëpi të reja dhe u "
                                              f"përditësuan {raporti_excel['perditesuara']} ekzistuese.")
                return render(request, 'shtepite/importo.html', {
                    'raporti_excel': raporti_excel, 'vetem_prove': vetem_prove,
                    'viti_paguar': viti_paguar, 'faqja_aktive': 'shtepite',
                })
    elif request.method == 'POST':
        vetem_prove = request.POST.get('veprimi') != 'importo'
        try:
            viti_paguar = int(request.POST.get('viti_paguar') or viti_paguar)
        except ValueError:
            pass
        pdf_shtepite = request.FILES.get('pdf_shtepite')
        if not pdf_shtepite:
            messages.error(request, 'Zgjidhni PDF-në me të gjitha shtëpitë.')
        else:
            try:
                raporti = importo(
                    pdf_shtepite, request.FILES.get('pdf_paguara'), viti_paguar, request.user, vetem_prove,
                    skedari_borxhlinjte=request.FILES.get('csv_borxhlinjte'),
                    perditeso_ekzistuese=bool(request.POST.get('perditeso_ekzistuese')),
                    skedari_paguara_para=request.FILES.get('pdf_paguara_para'),
                )
            except Exception as e:
                messages.error(request, f'PDF-ja nuk u lexua: {e}')
            else:
                if not vetem_prove:
                    messages.success(request, f"U regjistruan {raporti['te_reja']} shtëpi të reja "
                                              f"dhe u përditësua gjendja e {raporti['perditesuara']} ekzistuese.")

    return render(request, 'shtepite/importo.html', {
        'raporti': raporti, 'vetem_prove': vetem_prove, 'viti_paguar': viti_paguar,
        'faqja_aktive': 'shtepite',
    })


@login_required
def detaje_shtepia(request, pk):
    shtepi = get_object_or_404(Shtepia, pk=pk)
    pagesat = shtepi.pagesat.select_related('arktar').order_by('-viti', '-data_pageses')
    pagesat_varrezave = shtepi.pagesat_varrezave.select_related('arktar').order_by('-viti', '-data_pageses')
    pagesat_fondit = shtepi.pagesat_fondit.select_related('arktar').order_by('-data_pageses')

    viti_aktual = timezone.now().year
    pagesat_per_vit, borxhi_total, papaguara = _tabela_vjetore(
        shtepi.pagesat, shtepi.viti_fillimit_antaresise, shtepi.paguar_deri_viti,
        KonfigurimiSistemit.merr().tarifa_antaresise,
    )
    pagesat_per_vit_varrezat, borxhi_total_varrezat, papaguara_varrezat = _tabela_vjetore(
        shtepi.pagesat_varrezave, shtepi.viti_fillimit_varrezave, shtepi.varrezat_paguar_deri_viti,
        KonfigurimiVarrezave.merr().shuma_vjetore,
    )

    vitit_lista = list(range(2000, viti_aktual + 2))

    return render(request, 'shtepite/detaje.html', {
        'shtepi': shtepi,
        # nga Antarësia: "← Kthehu" shkon te lista me kërkimin; çdo veprim kthehet te kjo faqe
        'kthimi': _kthimi(request), 'kjo_faqe': request.get_full_path(),
        'pagesa_e_fundit': request.session.pop('pagesa_e_fundit', None),
        'pagesat': pagesat,
        'pagesat_per_vit': pagesat_per_vit,
        'borxhi_total': borxhi_total,
        'pagesat_varrezave': pagesat_varrezave,
        'pagesat_fondit': pagesat_fondit,
        'pagesat_fondit_m': totalet_sipas_monedhes(pagesat_fondit),
        'pagesat_per_vit_varrezat': pagesat_per_vit_varrezat,
        'borxhi_total_varrezat': borxhi_total_varrezat,
        'nr_papaguara': len(papaguara),
        'nr_papaguara_varrezat': len(papaguara_varrezat),
        'vitet_e_letres': list(range(timezone.localdate().year, timezone.localdate().year - 3, -1)),
        'data_e_letres': letrat.data_e_sotme(),
        'viti_aktual': viti_aktual,
        'vitit_lista': vitit_lista,
        'faqja_aktive': 'shtepite',
    })


@login_required
def permbyll_antaresia(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    if request.method == 'POST':
        try:
            viti_i_ri = int(request.POST.get('viti_i_ri', timezone.now().year))
            shtepi.paguar_deri_viti = viti_i_ri
            shtepi.save()
            messages.success(request, f'Shtëpia #{shtepi.nr_shtepise}: shënuar si e paguar deri viti {viti_i_ri}.')
        except (ValueError, TypeError):
            messages.error(request, 'Viti i zgjedhur nuk është i vlefshëm.')
    return redirect('detaje_shtepia', pk=pk)


@login_required
def permbyll_varrezat(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    if request.method == 'POST':
        try:
            viti_i_ri = int(request.POST.get('viti_i_ri', timezone.now().year))
            shtepi.varrezat_paguar_deri_viti = viti_i_ri
            shtepi.save()
            messages.success(request, f'Shtëpia #{shtepi.nr_shtepise}: varrezat shënuar si të paguara deri viti {viti_i_ri}.')
        except (ValueError, TypeError):
            messages.error(request, 'Viti i zgjedhur nuk është i vlefshëm.')
    return redirect('detaje_shtepia', pk=pk)


@login_required
def edito_shtepi(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje për këtë veprim.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    form = ShtepiaForm(request.POST or None, instance=shtepi)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Shtëpia #{shtepi.nr_shtepise} u përditësua me sukses.')
        return redirect(_kthimi(request) or reverse('detaje_shtepia', args=[shtepi.pk]))
    return render(request, 'shtepite/forma.html', {
        'form': form, 'titulli': f'Edito Shtëpinë #{shtepi.nr_shtepise}',
        'shtepi': shtepi, 'faqja_aktive': 'shtepite', 'kthimi': _kthimi(request),
    })


# ─── Pagesat Antarësia ───────────────────────────────────────────────────────

@login_required
def lista_pagesa_antaresia(request):
    viti = request.GET.get('viti', str(timezone.now().year))
    kerkimi = request.GET.get('kerkimi', '')

    pagesat = PagesaAntaresia.objects.select_related('shtepia', 'arktar')
    if viti:
        pagesat = pagesat.filter(viti__lte=viti, viti_deri__gte=viti)
    if kerkimi:
        pagesat = kerkimi_mod.filtro(
            pagesat, kerkimi, lambda p: (p.blloku, p.nr_fatures, p.paguesi) + kerkimi_mod.fushat_e_shtepise(p.shtepia),
        )
    rendi = renditja.rendi_nga(request)
    if rendi == 'bllok':
        pagesat = renditja.sipas_bllokut(pagesat)

    if request.GET.get('eksporto') == 'excel':
        koka = ['Nr. Faturës', 'Shtëpia', 'Shuma (€)', 'Shuma (MKD)', 'Paguar në', 'Vitet', 'Data', 'Arktar']
        rreshtat = [
            [
                p.fatura_tekst, f'#{p.shtepia.nr_shtepise} {p.shtepia.emri_i_plote}',
                float(p.shuma_paguar), float(p.shuma_mkd or 0), p.monedha,
                p.vitet_tekst, p.data_pageses.strftime('%d.%m.%Y'), p.arktar.get_full_name(),
            ]
            for p in pagesat
        ]
        return _pergjigje_excel(f'pagesat_antaresia_{timezone.now().date()}.xlsx', koka, rreshtat)

    return render(request, 'pagesat/antaresia/lista.html', {
        'pagesat': pagesat, 'viti': viti, 'kerkimi': kerkimi, 'rendi': rendi,
        'vitit_lista': list(range(2000, timezone.now().year + 3)),
        'faqja_aktive': 'pagesat_antaresia',
    })


# Shumat e zakonshme vjetore të antarësisë, në € dhe në den (shpesh pranohet edhe vlera më e rrumbullakët)
VLERAT_SHPEJTA_ANTARESIA = [
    (70, 'EUR'), (4300, 'MKD'), (4000, 'MKD'),
    (80, 'EUR'), (5000, 'MKD'),
    (100, 'EUR'), (6000, 'MKD'),
    (120, 'EUR'), (7300, 'MKD'), (7000, 'MKD'),
]


def _kthimi(request):
    """Faqja ku kthehemi pas ruajtjes (p.sh. lista e Antarësisë me kërkimin e njëjtë), vetëm adresë e brendshme."""
    from django.utils.http import url_has_allowed_host_and_scheme
    url = request.POST.get('next') or request.GET.get('next') or ''
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return url
    return ''


def _vetem_shtepia_e_zgjedhur(request, form):
    """Kur forma hapet nga lista/shtëpia (me next) për një shtëpi të caktuar, mos i ngarko të 1155 shtëpitë
    në listën e zgjedhjes — faqja hapet shumë më shpejt. Pas dërgimit (POST) vlen sërish lista e plotë."""
    shtepia = form.initial.get('shtepia')
    if not form.is_bound and shtepia and _kthimi(request) and 'shtepia' in form.fields:
        form.fields['shtepia'].queryset = Shtepia.objects.filter(pk=shtepia.pk)
    return form


def _pas_ruajtjes(request, pagese, faqja_e_pageses):
    """Kur pagesa u regjistrua nga lista e Antarësisë, kthehu atje (me lidhjen për SMS/Email/Faturë);
    ndryshe hap faqen e pagesës si më parë."""
    kthimi = _kthimi(request)
    if kthimi:
        request.session['pagesa_e_fundit'] = {
            'teksti': f'{pagese.fatura_tekst} — {pagese.shtepia.emri_i_plote if pagese.shtepia_id else ""} — '
                      f'{pagese.shuma_origjinale}',
            'url': pagese.get_absolute_url(),
        }
        return redirect(kthimi)
    return redirect(faqja_e_pageses, pk=pagese.pk)


def _sukses_pagese(request, pagese):
    """Mesazhi pas regjistrimit + email-i automatik te stafi."""
    gabimi = njofto_stafin(pagese, request)
    messages.success(request, f'Pagesa {pagese.fatura_tekst} u regjistrua me sukses'
                              + ('.' if gabimi else ' dhe stafi u njoftua me email.'))
    if gabimi:
        messages.warning(request, f'Email-i te stafi nuk shkoi: {gabimi}')
    _njoftimi_i_bllokut(request, pagese)


def _njoftimi_i_bllokut(request, pagese):
    """Kur pagesa mbush bllokun (numri i fundit): njoftim me totalin dhe bllokun e radhës."""
    from . import blloqet
    from .models import BllokuFaturave
    lloji = {'PagesaAntaresia': 'antaresia', 'PagesaVarrezave': 'varrezat', 'PagesaFondi': 'fondi'}.get(type(pagese).__name__)
    b = BllokuFaturave.objects.filter(lloji=lloji, blloku=pagese.blloku).first() if lloji and pagese.blloku else None
    if b is None:
        return
    g = blloqet.gjendja(b)
    if g['statusi'] != 'mbushur':
        return
    tjetri, nr = blloqet.blloku_i_radhes(lloji, b.blloku)
    messages.info(request, f'✅ Blloku {b.blloku} u mbush: {g["pagesa"]} pagesa · {formato_shumen(g["den"], "MKD")} · '
                           f'{formato_shumen(g["eur"], "EUR")}. '
                           + (f'Pagesa e radhës: blloku {tjetri.blloku}{" nr " + nr if nr else ""}. ' if tjetri else
                              'Nuk ka bllok tjetër në rezervë — shënojeni te "Blloqet e Myftinisë". ')
                           + 'Printoni listën dhe shënoni dorëzimin te "Blloqet e Myftinisë".')


def _initial_pagese(request, model, te_dhenat_e_shtepise=None):
    """Vlerat fillestare: nr. i radhës nga blloku dhe — kur vjen nga faqja e shtëpisë —
    vitet e papaguara (nga viti i parë i papaguar deri sot)."""
    blloku, nr = sugjero_faturen(model)
    initial = {'blloku': blloku, 'nr_fatures': nr, 'data_pageses': timezone.now().date()}
    shtepi_id = request.GET.get('shtepi')
    shtepi = Shtepia.objects.filter(pk=shtepi_id).first() if shtepi_id and shtepi_id.isdigit() else None
    if shtepi:
        initial['shtepia'] = shtepi
        if te_dhenat_e_shtepise:
            _, _, papaguara = _tabela_vjetore(*te_dhenat_e_shtepise(shtepi), None)
            if papaguara:
                initial['viti'], initial['viti_deri'] = papaguara[0], papaguara[-1]
        if model is PagesaFondi:
            initial.update(emri_donatorit=shtepi.emri_kryefamiljarit, mbiemri_donatorit=shtepi.mbiemri_kryefamiljarit,
                           nr_telefoni=shtepi.nr_telefoni_kryesor, email_donatorit=shtepi.email)
    return initial


@login_required
def shto_pagese_antaresia(request):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje për të regjistruar pagesa.')
        return redirect('lista_pagesa_antaresia')
    form = PagesaAntaresiaForm(request.POST or None, initial=_initial_pagese(
        request, PagesaAntaresia, lambda sh: (sh.pagesat, sh.viti_fillimit_antaresise, sh.paguar_deri_viti),
    ))
    if request.method == 'POST' and form.is_valid():
        pagese = form.apliko_shumen(form.save(commit=False))
        pagese.arktar = request.user
        pagese.save()
        caktoje_nga_pagesa(pagese)
        _sukses_pagese(request, pagese)
        return _pas_ruajtjes(request, pagese, 'detaje_pagesa_antaresia')
    _vetem_shtepia_e_zgjedhur(request, form)
    return render(request, 'pagesat/antaresia/forma.html', {
        'form': form, 'titulli': 'Regjistro Pagesë Antarësia', 'faqja_aktive': 'pagesat_antaresia',
        'vlerat_shpejta': VLERAT_SHPEJTA_ANTARESIA, 'kthimi': _kthimi(request),
        'shtepia_e_zgjedhur': form.initial.get('shtepia') if not form.is_bound else None,
    })


@login_required
def ndrysho_pagese_antaresia(request, pk):
    """Korrigjim i një pagese (p.sh. "4300 den" që në të vërtetë ishte 50 € + 1300 den). Vetëm admini;
    nuk dërgohet email i ri, kategoria e shtëpisë rillogaritet."""
    if not është_admin(request.user):
        messages.error(request, 'Vetëm administratori mund ta ndryshojë një pagesë.')
        return redirect('detaje_pagesa_antaresia', pk=pk)
    pagese = get_object_or_404(PagesaAntaresia, pk=pk)
    para = f'{pagese.shuma_origjinale} ({pagese.vitet_tekst})'
    form = PagesaAntaresiaForm.per_ndryshim(pagese, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        pagese = form.apliko_shumen(form.save(commit=False))
        shenimi = f'Ndryshuar më {timezone.localdate().strftime("%d.%m.%Y")} nga {request.user.get_full_name() or request.user.username}: ishte {para}.'
        pagese.shenime = f'{pagese.shenime}\n{shenimi}'.strip()
        pagese.save()
        caktoje_nga_pagesa(pagese)
        messages.success(request, f'Pagesa {pagese.fatura_tekst} u ndryshua: {pagese.shuma_origjinale} ({pagese.vitet_tekst}).')
        return redirect('detaje_pagesa_antaresia', pk=pagese.pk)
    return render(request, 'pagesat/antaresia/forma.html', {
        'form': form, 'titulli': f'Ndrysho pagesën {pagese.fatura_tekst}', 'faqja_aktive': 'pagesat_antaresia',
        'vlerat_shpejta': VLERAT_SHPEJTA_ANTARESIA, 'ndryshim': pagese,
    })


@login_required
def detaje_pagesa_antaresia(request, pk):
    pagese = get_object_or_404(PagesaAntaresia, pk=pk)
    return render(request, 'pagesat/antaresia/detaje.html', {
        'pagese': pagese, 'faqja_aktive': 'pagesat_antaresia'
    })


@login_required
def fatura_antaresia_pdf(request, pk):
    pagese = _fatura_e_lejuar(request, PagesaAntaresia, pk)
    html = render_to_string('pagesat/antaresia/fatura_pdf.html', {'pagese': pagese})
    buffer = BytesIO()
    pisa.CreatePDF(html, dest=buffer)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="fatura-{pagese.nr_fatures}.pdf"'
    return response


# ─── Pagesat Fondi ───────────────────────────────────────────────────────────

@login_required
def lista_pagesa_fondi(request):
    viti = request.GET.get('viti', timezone.now().year)
    kerkimi = request.GET.get('kerkimi', '')
    lloji = request.GET.get('lloji', '')
    pagesat = PagesaFondi.objects.select_related('arktar')
    if viti:
        pagesat = pagesat.filter(data_pageses__year=viti)
    if lloji:
        pagesat = pagesat.filter(lloji=lloji)
    if kerkimi:
        pagesat = kerkimi_mod.filtro(
            pagesat.select_related('shtepia'), kerkimi,
            lambda p: (p.blloku, p.nr_fatures, p.emri_donatorit, p.mbiemri_donatorit, p.arsyeja, p.nr_telefoni,
                       p.email_donatorit) + (kerkimi_mod.fushat_e_shtepise(p.shtepia) if p.shtepia else ()),
        )
    rendi = renditja.rendi_nga(request)
    if rendi == 'bllok':
        pagesat = renditja.sipas_bllokut(pagesat)

    if request.GET.get('eksporto') == 'excel':
        koka = ['Nr. Faturës', 'Lloji', 'Emri', 'Mbiemri', 'Arsyeja', 'Shuma (€)', 'Data', 'Arktar']
        rreshtat = [
            [
                p.fatura_tekst, p.get_lloji_display(), p.emri_donatorit, p.mbiemri_donatorit,
                p.arsyeja, float(p.shuma), p.data_pageses.strftime('%d.%m.%Y'), p.arktar.get_full_name(),
            ]
            for p in pagesat
        ]
        return _pergjigje_excel(f'pagesat_fondi_{timezone.now().date()}.xlsx', koka, rreshtat)

    return render(request, 'pagesat/fondi/lista.html', {
        'pagesat': pagesat, 'viti': viti, 'kerkimi': kerkimi, 'lloji': lloji, 'rendi': rendi,
        'lloji_choices': [(e, e) for e in llojet_hyrese_te_fondit()],
        'vitit_lista': list(range(2020, timezone.now().year + 2)),
        'faqja_aktive': 'pagesat_fondi',
    })


@login_required
def shto_pagese_fondi(request):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje për të regjistruar pagesa.')
        return redirect('lista_pagesa_fondi')
    form = PagesaFondiForm(request.POST or None, initial=_initial_pagese(request, PagesaFondi))
    if request.method == 'POST' and form.is_valid():
        pagese = form.apliko_shumen(form.save(commit=False))
        pagese.arktar = request.user
        pagese.save()
        _sukses_pagese(request, pagese)
        return _pas_ruajtjes(request, pagese, 'detaje_pagesa_fondi')
    _vetem_shtepia_e_zgjedhur(request, form)
    return render(request, 'pagesat/fondi/forma.html', {
        'form': form, 'titulli': 'Regjistro Pagesë Fondi', 'faqja_aktive': 'pagesat_fondi', 'kthimi': _kthimi(request),
    })


@login_required
def ndrysho_pagese_fondi(request, pk):
    """Korrigjim i një donacioni (blloku/nr, shtëpia, lloji, zekati, emri, telefoni, shuma, data…). Vetëm admini;
    nuk dërgohet email i ri, e vjetra shënohet te Shënime."""
    if not është_admin(request.user):
        messages.error(request, 'Vetëm administratori mund ta ndryshojë një donacion.')
        return redirect('detaje_pagesa_fondi', pk=pk)
    pagese = get_object_or_404(PagesaFondi, pk=pk)
    if pagese.hapja_id:   # para nga kasaforta (disa monedha në një faturë): korrigjohet te Kasafortat
        return redirect(f"{reverse('kasafortat')}?hapja={pagese.hapja_id}#forma")
    para = f'{pagese.fatura_tekst}, {pagese.shuma_origjinale}, {pagese.data_pageses:%d.%m.%Y}'
    form = PagesaFondiForm.per_ndryshim(pagese, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if form.has_changed():
            pagese = form.apliko_shumen(form.save(commit=False))
            shenimi = (f'Ndryshuar më {timezone.localdate():%d.%m.%Y} nga '
                       f'{request.user.get_full_name() or request.user.username}: ishte {para}.')
            pagese.shenime = f'{pagese.shenime}\n{shenimi}'.strip()
            pagese.save()
            messages.success(request, f'Donacioni {pagese.fatura_tekst} u ndryshua.')
        return redirect('detaje_pagesa_fondi', pk=pagese.pk)
    return render(request, 'pagesat/fondi/forma.html', {
        'form': form, 'titulli': f'Ndrysho donacionin {pagese.fatura_tekst}', 'faqja_aktive': 'pagesat_fondi',
        'ndryshim': pagese,
    })


@login_required
def detaje_pagesa_fondi(request, pk):
    pagese = get_object_or_404(PagesaFondi, pk=pk)
    return render(request, 'pagesat/fondi/detaje.html', {
        'pagese': pagese, 'faqja_aktive': 'pagesat_fondi'
    })


@login_required
def fatura_fondi_pdf(request, pk):
    pagese = _fatura_e_lejuar(request, PagesaFondi, pk)
    html = render_to_string('pagesat/fondi/fatura_pdf.html', {'pagese': pagese})
    buffer = BytesIO()
    pisa.CreatePDF(html, dest=buffer)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="fatura-{pagese.nr_fatures}.pdf"'
    return response


# ─── Pagesat Varrezave ───────────────────────────────────────────────────────

@login_required
def lista_pagesa_varrezave(request):
    viti = request.GET.get('viti', str(timezone.now().year))
    kerkimi = request.GET.get('kerkimi', '')

    pagesat = PagesaVarrezave.objects.select_related('shtepia', 'arktar')
    if viti:
        pagesat = pagesat.filter(viti__lte=viti, viti_deri__gte=viti)
    if kerkimi:
        pagesat = kerkimi_mod.filtro(
            pagesat, kerkimi, lambda p: (p.blloku, p.nr_fatures, p.paguesi) + kerkimi_mod.fushat_e_shtepise(p.shtepia),
        )
    rendi = renditja.rendi_nga(request)
    if rendi == 'bllok':
        pagesat = renditja.sipas_bllokut(pagesat)

    if request.GET.get('eksporto') == 'excel':
        koka = ['Nr. Faturës', 'Shtëpia', 'Shuma (€)', 'Shuma (MKD)', 'Paguar në', 'Vitet', 'Data', 'Arktar']
        rreshtat = [
            [
                p.fatura_tekst, f'#{p.shtepia.nr_shtepise} {p.shtepia.emri_i_plote}',
                float(p.shuma_paguar), float(p.shuma_mkd or 0), p.monedha, p.vitet_tekst,
                p.data_pageses.strftime('%d.%m.%Y'), p.arktar.get_full_name(),
            ]
            for p in pagesat
        ]
        return _pergjigje_excel(f'pagesat_varrezave_{timezone.now().date()}.xlsx', koka, rreshtat)

    return render(request, 'pagesat/varrezat/lista.html', {
        'pagesat': pagesat, 'viti': viti, 'kerkimi': kerkimi, 'rendi': rendi,
        'vitit_lista': list(range(2000, timezone.now().year + 3)),
        'faqja_aktive': 'pagesat_varrezat',
    })


@login_required
def shto_pagese_varrezat(request):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje për të regjistruar pagesa.')
        return redirect('lista_pagesa_varrezave')
    shuma_paracaktuar = KonfigurimiVarrezave.merr().shuma_vjetore
    initial = _initial_pagese(
        request, PagesaVarrezave,
        lambda sh: (sh.pagesat_varrezave, sh.viti_fillimit_varrezave, sh.varrezat_paguar_deri_viti),
    )
    if shuma_paracaktuar:
        initial['shuma_hyrese'] = shuma_paracaktuar
    form = PagesaVarrezaveForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        pagese = form.apliko_shumen(form.save(commit=False))
        pagese.arktar = request.user
        pagese.save()
        _sukses_pagese(request, pagese)
        return _pas_ruajtjes(request, pagese, 'detaje_pagesa_varrezat')
    _vetem_shtepia_e_zgjedhur(request, form)
    return render(request, 'pagesat/varrezat/forma.html', {
        'form': form, 'titulli': 'Regjistro Pagesë Varrezash', 'kthimi': _kthimi(request),
        'shuma_paracaktuar': shuma_paracaktuar, 'faqja_aktive': 'pagesat_varrezat',
    })


@login_required
def detaje_pagesa_varrezat(request, pk):
    pagese = get_object_or_404(PagesaVarrezave, pk=pk)
    return render(request, 'pagesat/varrezat/detaje.html', {
        'pagese': pagese, 'faqja_aktive': 'pagesat_varrezat'
    })


@login_required
def fatura_varrezat_pdf(request, pk):
    pagese = _fatura_e_lejuar(request, PagesaVarrezave, pk)
    html = render_to_string('pagesat/varrezat/fatura_pdf.html', {'pagese': pagese})
    buffer = BytesIO()
    pisa.CreatePDF(html, dest=buffer)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="fatura-{pagese.nr_fatures}.pdf"'
    return response


@login_required
def fshi_pagese_varrezat(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_varrezave')
    pagese = get_object_or_404(PagesaVarrezave, pk=pk)
    nr = pagese.fatura_tekst

    return _fshirje_3hap(
        request,
        çelësi=f'varr_{pk}',
        fshi_fn=lambda: pagese.delete(),
        redirect_sukses=reverse('lista_pagesa_varrezave'),
        info={
            'lloji':     'Pagesë Varrezash',
            'emri':      pagese.fatura_tekst,
            'detaje':    f'{pagese.shtepia} — {pagese.shuma_origjinale} ({pagese.vitet_tekst})',
            'url_anulo': reverse('detaje_pagesa_varrezat', args=[pk]),
        },
        mesazh_sukses=f'Pagesa {nr} u fshi me sukses.',
    )


@login_required
def konfigurimi_varrezave(request):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard_varrezat')
    konfigurimi = KonfigurimiVarrezave.merr()
    form = KonfigurimiVarrezaveForm(request.POST or None, instance=konfigurimi)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Konfigurimi i varrezave u përditësua me sukses.')
        return redirect('dashboard_varrezat')
    return render(request, 'varrezat/konfigurimi.html', {
        'form': form, 'konfigurimi': konfigurimi, 'faqja_aktive': 'dashboard_varrezat',
    })


# ─── Email manual dërgim ────────────────────────────────────────────────────

@login_required
def dergo_email_antaresia(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_antaresia')
    pagese = get_object_or_404(PagesaAntaresia, pk=pk)
    if request.method == 'POST':
        try:
            marrësit = dërgo_email_antaresia(pagese, request)
            if marrësit:
                messages.success(request, 'Emaili u dërgua te paguesi: ' + ', '.join(marrësit))
            else:
                messages.error(request, 'Paguesi nuk ka email të regjistruar.')
        except Exception as e:
            messages.error(request, f'Emaili nuk u dërgua: {e}')
    return redirect('detaje_pagesa_antaresia', pk=pk)


@login_required
def dergo_email_fondi_view(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_fondi')
    pagese = get_object_or_404(PagesaFondi, pk=pk)
    if request.method == 'POST':
        try:
            marrësit = dërgo_email_fondi(pagese, request)
            if marrësit:
                messages.success(request, 'Emaili u dërgua te paguesi: ' + ', '.join(marrësit))
            else:
                messages.error(request, 'Paguesi nuk ka email të regjistruar.')
        except Exception as e:
            messages.error(request, f'Emaili nuk u dërgua: {e}')
    return redirect('detaje_pagesa_fondi', pk=pk)


@login_required
def dergo_email_varrezat_view(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_varrezave')
    pagese = get_object_or_404(PagesaVarrezave, pk=pk)
    if request.method == 'POST':
        try:
            marrësit = dërgo_email_varrezat(pagese, request)
            if marrësit:
                messages.success(request, 'Emaili u dërgua te paguesi: ' + ', '.join(marrësit))
            else:
                messages.error(request, 'Paguesi nuk ka email të regjistruar.')
        except Exception as e:
            messages.error(request, f'Emaili nuk u dërgua: {e}')
    return redirect('detaje_pagesa_varrezat', pk=pk)


# ─── SMS ────────────────────────────────────────────────────────────────────

def _dergo_sms_pagese(request, nr_telefoni, teksti, shtepia, url_kthimi):
    """Dërgon një SMS konfirmimi me kontrolle:
    1. vetëm një SMS në një kohë — i radhës lejohet vetëm pasi i mëparshmi ka marrë përgjigje
       (ose është anuluar sepse telefoni nuk u përgjigj brenda afatit);
    2. klikimet e njëkohshme (p.sh. 30 klikime) dërgojnë vetëm një SMS;
    3. ridërgimi i të njëjtit SMS kërkon konfirmim.
    Kthen faqen e konfirmimit (HttpResponse) ose None."""
    if not nr_telefoni:
        messages.warning(request, 'Nuk ka numër telefoni të regjistruar.')
        return None
    if not cache.add('sms_dergim_ne_proces', True, 60):
        messages.warning(request, 'Një SMS po dërgohet në këtë moment. Prisni pak dhe shikoni rezultatin.')
        return None
    try:
        ne_pritje = sms.sms_ne_pritje()
        if ne_pritje:
            m = ne_pritje[0]
            sekonda = int((timezone.now() - m.data_dergimit).total_seconds())
            messages.warning(request, (
                f'SMS-i i mëparshëm te {m.nr_telefoni} (para {sekonda} sekondash) ende pret përgjigje nga telefoni. '
                f'SMS i ri lejohet pasi ai të dërgohet — ose anulohet vetë pas {sms.AFATI_PERGJIGJES // 60} minutash '
                f'nëse telefoni nuk përgjigjet. Kontrolloni që telefoni me SMS Gateway të jetë i ndezur dhe me internet.'
            ))
            return None

        numri = sms.normalizo_numrin(nr_telefoni)
        i_meparshmi = MesazhSMS.objects.filter(
            nr_telefoni=numri, teksti=sms.pastro_tekstin(teksti),
        ).exclude(statusi='DESHTOI').order_by('-data_dergimit').first()
        if i_meparshmi and request.POST.get('ridergo') != 'po':
            return render(request, 'sms/konfirmo_ridergim.html', {
                'i_meparshmi': i_meparshmi, 'url_kthimi': url_kthimi,
                'nr_prove': request.POST.get('nr_prove', ''), 'veprimi': request.POST.get('veprimi', ''),
            })

        mesazh = sms.dergo_sms(nr_telefoni, teksti, 'KONFIRMIM', request.user, shtepia=shtepia,
                               ttl=sms.AFATI_PERGJIGJES, prioriteti=100)
        sms.prit_pergjigjen(mesazh)
    finally:
        cache.delete('sms_dergim_ne_proces')

    if mesazh.statusi == 'DESHTOI':
        messages.error(request, f'SMS-i nuk u dërgua: {mesazh.gabimi}')
    elif mesazh.statusi in ('DERGUAR', 'DORZUAR'):
        messages.success(request, f'✅ SMS-i u dërgua te {mesazh.nr_telefoni}.')
    else:
        messages.warning(request, (
            f'SMS-i te {mesazh.nr_telefoni} iu dha telefonit, por ende pa përgjigje. Nëse telefoni nuk e dërgon '
            f'brenda {sms.AFATI_PERGJIGJES // 60} minutash, anulohet vetë dhe mund ta dërgoni sërish. '
            f'Statusin e shihni te Historiku SMS.'
        ))
    return None


@login_required
def dergo_sms_antaresia(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_antaresia')
    pagese = get_object_or_404(PagesaAntaresia, pk=pk)
    if request.method == 'POST':
        url = reverse('detaje_pagesa_antaresia', args=[pk])
        return _dergo_sms_pagese(request, pagese.shtepia.nr_telefoni_kryesor,
                                 sms.teksti_antaresia(pagese) + llogarite.rreshti_sms(pagese.shtepia, request.user),
                                 pagese.shtepia, url) or redirect(url)
    return redirect('detaje_pagesa_antaresia', pk=pk)


@login_required
def dergo_sms_fondi(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_fondi')
    pagese = get_object_or_404(PagesaFondi, pk=pk)
    if request.method == 'POST':
        url = reverse('detaje_pagesa_fondi', args=[pk])
        teksti = sms.teksti_fondi(pagese)
        if pagese.shtepia:
            teksti += llogarite.rreshti_sms(pagese.shtepia, request.user)
        return _dergo_sms_pagese(request, pagese.nr_telefoni, teksti, pagese.shtepia, url) or redirect(url)
    return redirect('detaje_pagesa_fondi', pk=pk)


@login_required
def dergo_sms_varrezat(request, pk):
    if not mund_regjistrojë(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_varrezave')
    pagese = get_object_or_404(PagesaVarrezave, pk=pk)
    if request.method == 'POST':
        url = reverse('detaje_pagesa_varrezat', args=[pk])
        return _dergo_sms_pagese(request, pagese.shtepia.nr_telefoni_kryesor,
                                 sms.teksti_varrezat(pagese) + llogarite.rreshti_sms(pagese.shtepia, request.user),
                                 pagese.shtepia, url) or redirect(url)
    return redirect('detaje_pagesa_varrezat', pk=pk)


def _borxhet_antaresise(shtepite):
    """Për çdo shtëpi: vitet e papaguara të antarësisë dhe borxhi minimal (sipas tarifës)."""
    gj = gjendja_e_shtepive(shtepite)
    return [{'shtepi': sh, 'vitet': gj[sh.id]['papaguara'], 'borxhi': gj[sh.id]['borxhi']} for sh in shtepite]


@login_required
def borxhlinjte_sms(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')

    try:
        min_vite = max(1, int(request.GET.get('min_vite', 2)))
    except ValueError:
        min_vite = 2

    shtepite = Shtepia.objects.filter(është_aktiv=True).select_related('kategoria')
    borxhlinjte = [b for b in _borxhet_antaresise(shtepite) if len(b['vitet']) >= min_vite]
    for b in borxhlinjte:
        b['numri'] = sms.normalizo_numrin(b['shtepi'].nr_telefoni_kryesor)

    teksti = sms.TEKSTI_KUJTESES_PARACAKTUAR
    if request.method == 'POST' and not është_admin(request.user):
        messages.error(request, 'Vetëm administratori mund të dërgojë SMS.')
        return redirect('borxhlinjte_sms')
    if request.method == 'POST':
        teksti = request.POST.get('teksti', '').strip() or sms.TEKSTI_KUJTESES_PARACAKTUAR
        zgjedhura = set(request.POST.getlist('shtepite'))
        te_derguara, deshtuara = 0, 0
        for b in borxhlinjte:
            sh = b['shtepi']
            if str(sh.pk) not in zgjedhura or not b['numri']:
                continue
            try:
                personal = teksti.format(
                    emri=sh.emri_i_plote,
                    vitet=', '.join(str(v) for v in b['vitet']),
                    borxhi=b['borxhi'],
                    nr=sh.nr_shtepise,
                )
            except (KeyError, IndexError, ValueError):
                messages.error(request, 'Teksti ka një {fushë} të panjohur. Përdorni vetëm {emri}, {vitet}, {borxhi}, {nr}.')
                break
            mesazh = sms.dergo_sms(sh.nr_telefoni_kryesor, personal, 'KUJTESE', request.user, shtepia=sh,
                                   ttl=sms.AFATI_KUJTESAVE, prioriteti=-10)
            if mesazh.statusi == 'DESHTOI':
                deshtuara += 1
            else:
                te_derguara += 1
        else:
            if te_derguara:
                messages.success(request, f'{te_derguara} SMS iu dërguan telefonit për dërgim.')
            if deshtuara:
                messages.error(request, f'{deshtuara} SMS dështuan — shihni Historikun e SMS-ve.')
            if not te_derguara and not deshtuara:
                messages.warning(request, 'Nuk u zgjodh asnjë shtëpi me numër të vlefshëm.')
            return redirect(f"{reverse('borxhlinjte_sms')}?min_vite={min_vite}")

    return render(request, 'sms/borxhlinjte.html', {
        'borxhlinjte': borxhlinjte,
        'min_vite': min_vite,
        'teksti': teksti,
        'pa_numer': sum(1 for b in borxhlinjte if not b['numri']),
        'gateway_gati': sms.eshte_konfiguruar(),
        'faqja_aktive': 'sms_borxhlinjte',
    })


@login_required
def njoftimet_faqja(request):
    """Njoftime / urime për gjithë xhematin: krijimi (SMS ose email me foto) dhe historiku."""
    from . import njoftimet
    from .models import Njoftim
    if not është_admin(request.user):
        messages.error(request, 'Vetëm administratori mund të dërgojë njoftime.')
        return redirect('dashboard')
    kanali = request.POST.get('kanali') or request.GET.get('kanali') or 'SMS'
    kanali = kanali if kanali in ('SMS', 'EMAIL') else 'SMS'
    if request.method == 'POST':
        titulli = request.POST.get('titulli', '').strip()
        teksti = request.POST.get('teksti', '').strip()
        foto = request.FILES.get('foto') if kanali == 'EMAIL' else None
        if not teksti or (kanali == 'EMAIL' and not titulli):
            messages.error(request, 'Shkruani tekstin' + (' dhe titullin (subjektin) e email-it.' if kanali == 'EMAIL' else '.'))
        elif foto and (not (foto.content_type or '').startswith('image/') or foto.size > 3 * 1024 * 1024):
            messages.error(request, 'Fotoja duhet të jetë imazh (JPG/PNG) deri në 3 MB.')
        else:
            n = Njoftim.objects.create(
                kanali=kanali, titulli=titulli or teksti[:60], teksti=teksti, krijuar_nga=request.user,
                foto=foto.read() if foto else None, foto_lloji=foto.content_type if foto else '',
                foto_emri=foto.name[:150] if foto else '',
            )
            return redirect('njoftimi', pk=n.pk)
    return render(request, 'sms/njoftimet.html', {
        'kanali': kanali, 'nr_sms': len(njoftimet.marresit('SMS')), 'nr_email': len(njoftimet.marresit('EMAIL')),
        'historiku': Njoftim.objects.defer('foto')[:30], 'titulli': request.POST.get('titulli', ''),
        'teksti': request.POST.get('teksti', ''), 'gateway_gati': sms.eshte_konfiguruar(),
        'faqja_aktive': 'njoftimet',
    })


@login_required
def njoftimi(request, pk):
    """Një njoftim: provë te një numër/email, dërgimi me valë te të gjithë, rezultati."""
    from . import njoftimet
    from .models import Njoftim
    if not është_admin(request.user):
        return redirect('dashboard')
    n = get_object_or_404(Njoftim, pk=pk)
    if request.GET.get('foto') and n.foto:
        return HttpResponse(bytes(n.foto), content_type=n.foto_lloji or 'image/jpeg')
    if request.method == 'POST':
        if request.POST.get('veprimi') == 'prove':
            gabimi = njoftimet.dergo_prove(n, request.POST.get('marresi', '').strip(), request.user)
            if gabimi:
                messages.error(request, f'Prova nuk shkoi: {gabimi}')
            else:
                messages.success(request, 'Prova u dërgua — kontrolloni telefonin / email-in.')
        elif request.POST.get('veprimi') == 'dergo':
            ok, deshtuar, mbetur = njoftimet.dergo_valen(n, request.user)
            if ok:
                messages.success(request, f'{ok} ' + ('SMS iu dhanë telefonit për dërgim.' if n.kanali == 'SMS' else 'email-e u dërguan.'))
            if deshtuar:
                messages.error(request, f'{deshtuar} nuk shkuan — shihni listën poshtë.')
            if mbetur:
                messages.warning(request, f'Mbeten edhe {mbetur} — klikoni "Vazhdo dërgimin"'
                                          + (' (Gmail lejon ~450 email në ditë: vazhdoni nesër nëse dështon).' if n.kanali == 'EMAIL' else '.'))
        return redirect('njoftimi', pk=n.pk)
    gjithsej = len(njoftimet.marresit(n.kanali))
    mbetur = len(njoftimet.te_mbetur(n))
    return render(request, 'sms/njoftimi.html', {
        'n': n, 'gjithsej': gjithsej, 'mbetur': mbetur, 'derguar': len(n.derguar),
        'perqindja': int(100 * len(n.derguar) / gjithsej) if gjithsej else 0,
        'vala': njoftimet.VALA_SMS if n.kanali == 'SMS' else njoftimet.VALA_EMAIL,
        'prove_parazgjedhur': (request.user.email if n.kanali == 'EMAIL' else getattr(getattr(request.user, 'profili', None), 'nr_telefoni', '')) or '',
        'faqja_aktive': 'njoftimet',
    })


@login_required
def historiku_sms(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')

    if request.method == 'POST':
        for m in MesazhSMS.objects.filter(statusi__in=['NE_PRITJE', 'DERGUAR']).exclude(id_gateway='')[:50]:
            sms.perditeso_statusin(m)
        messages.success(request, 'Statuset u përditësuan.')
        return redirect('historiku_sms')

    mesazhet = MesazhSMS.objects.select_related('shtepia', 'dërguar_nga')[:200]
    return render(request, 'sms/historiku.html', {
        'mesazhet': mesazhet,
        'faqja_aktive': 'sms_historiku',
    })


@login_required
def konfigurimi_sistemit(request):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')
    konfigurimi = KonfigurimiSistemit.merr()
    form = KonfigurimiSistemitForm(instance=konfigurimi)

    if request.method == 'POST':
        veprimi = request.POST.get('veprimi')
        if veprimi == 'ruaj':
            form = KonfigurimiSistemitForm(request.POST, instance=konfigurimi)
            if form.is_valid():
                form.save()
                messages.success(request, 'Konfigurimi u ruajt.')
                return redirect('konfigurimi_sistemit')
        elif veprimi == 'prove_sms':
            url = reverse('konfigurimi_sistemit')
            return _dergo_sms_pagese(
                request, request.POST.get('nr_prove', ''),
                'Xhamia Pirok: SMS prove nga sistemi. Nese e merrni kete, SMS-te punojne!', None, url,
            ) or redirect(url)
        elif veprimi == 'prove_email':
            try:
                send_mail(
                    'Email provë — Xhamia Pirok',
                    'Nëse e merrni këtë email, dërgimi i faturave me email punon.',
                    settings.DEFAULT_FROM_EMAIL, [settings.EMAIL_HOST_USER],
                )
                messages.success(request, f'Email prova u dërgua te {settings.EMAIL_HOST_USER}.')
            except Exception as e:
                messages.error(request, f'Email prova dështoi: {e}')
            return redirect('konfigurimi_sistemit')

    return render(request, 'sms/konfigurimi.html', {
        'form': form,
        'sms_gati': sms.eshte_konfiguruar(),
        'gmail_gati': bool(konfigurimi.gmail_app_password or settings.EMAIL_HOST_PASSWORD),
        'email_adresa': settings.EMAIL_HOST_USER,
        'nr_im': getattr(getattr(request.user, 'profili', None), 'nr_telefoni', ''),
        'faqja_aktive': 'konfigurimi_sistemit',
    })


# ─── Harxhimet ───────────────────────────────────────────────────────────────

def _llojet_e_harxhimeve():
    """Llojet dalëse nga faqja "Llojet e pagesave" (sipas renditjes), pastaj të tjerat e përdorura më parë."""
    llojet = LlojiPageses.emrat('DALESE')
    ekzistuese = Harxhimi.objects.order_by().values_list('lloji', flat=True).distinct()
    return llojet + sorted(set(ekzistuese) - set(llojet), key=str.lower)


@login_required
def lista_harxhimeve(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    try:
        viti = int(request.GET.get('viti', timezone.now().year))
    except ValueError:
        viti = timezone.now().year
    lloji = request.GET.get('lloji', '')
    burimi = request.GET.get('burimi', '')
    harxhimet = Harxhimi.objects.select_related('arktar').filter(data_pageses__year=viti)
    if lloji:
        harxhimet = harxhimet.filter(lloji=lloji)
    if burimi:
        harxhimet = harxhimet.filter(burimi=burimi)
    return render(request, 'harxhimet/lista.html', {
        'harxhimet': harxhimet, 'viti': viti, 'lloji': lloji, 'burimi': burimi,
        'total': harxhimet.aggregate(s=Sum('shuma_eur'))['s'] or 0,
        'total_m': totalet_sipas_monedhes(harxhimet),
        'vitit_lista': list(range(2015, timezone.now().year + 2)),
        'llojet': _llojet_e_harxhimeve(),
        'burimet': Harxhimi.BURIMI_CHOICES[:2],
        'faqja_aktive': 'harxhimet',
    })


@login_required
def shto_harxhim(request):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_harxhimeve')
    form = HarxhimiForm(request.POST or None, request.FILES or None, initial={
        'nr_fatures': Harxhimi.nr_i_radhes(timezone.localdate().year), 'qyteti': 'Tetovë',
        'data_pageses': timezone.now().date(), 'burimi': request.GET.get('burimi', 'FONDI'),
    })
    if request.method == 'POST' and form.is_valid():
        harxhim = form.apliko_shumen(form.save(commit=False))
        harxhim.viti = harxhim.data_pageses.year
        harxhim.arktar = request.user
        harxhim.save()
        messages.success(request, f'Harxhimi {harxhim.fatura_tekst} u regjistrua me sukses.')
        return redirect('detaje_harxhimi', pk=harxhim.pk)
    return render(request, 'harxhimet/forma.html', {
        'form': form, 'titulli': 'Regjistro Harxhim', 'llojet': _llojet_e_harxhimeve(),
        'faqja_aktive': 'harxhimet',
    })


@login_required
def ndrysho_harxhimin(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('detaje_harxhimi', pk=pk)
    harxhim = get_object_or_404(Harxhimi, pk=pk)
    dokumenti_i_vjeter = harxhim.dokumenti.name
    form = HarxhimiForm(request.POST or None, request.FILES or None, instance=harxhim, initial={
        'shuma_hyrese': harxhim.shuma_ne_monedhe, 'monedha': harxhim.monedha, 'kursi': harxhim.kursi_denar,
    })
    if request.method == 'POST' and form.is_valid():
        harxhim = form.apliko_shumen(form.save(commit=False))
        harxhim.viti = harxhim.data_pageses.year
        harxhim.save()
        if dokumenti_i_vjeter and dokumenti_i_vjeter != harxhim.dokumenti.name:
            harxhim.dokumenti.storage.delete(dokumenti_i_vjeter)   # u zëvendësua ose u hoq
        messages.success(request, f'Harxhimi {harxhim.fatura_tekst} u ndryshua.')
        return redirect('detaje_harxhimi', pk=harxhim.pk)
    return render(request, 'harxhimet/forma.html', {
        'form': form, 'titulli': f'Ndrysho harxhimin {harxhim.fatura_tekst}', 'llojet': _llojet_e_harxhimeve(),
        'faqja_aktive': 'harxhimet', 'ndryshim': harxhim,
    })


@login_required
def fletepagesa_pdf(request, pk):
    """Fletëpagesa A4 "Arka të paguajë" për një dalje — për nënshkrim, vulë dhe arkiv (me faturën fiskale)."""
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    from .fletepagesa import fletepagesa_pdf as ndertoje
    harxhim = get_object_or_404(Harxhimi, pk=pk)
    resp = HttpResponse(ndertoje(harxhim), content_type='application/pdf')
    resp['Content-Disposition'] = f'inline; filename="fletepagesa_{harxhim.nr_fatures.replace("/", "-")}.pdf"'
    return resp


@login_required
def dokumenti_harxhimit(request, pk):
    """Fatura e skanuar e një harxhimi — vetëm për stafin (nuk është publike si /media/)."""
    if not mund_shikoje(request.user):
        return redirect('dashboard')
    from django.http import FileResponse, Http404
    harxhim = get_object_or_404(Harxhimi, pk=pk)
    if not harxhim.dokumenti or not harxhim.dokumenti.storage.exists(harxhim.dokumenti.name):
        raise Http404('Fatura e skanuar nuk gjendet.')
    return FileResponse(harxhim.dokumenti.open('rb'), filename=Path(harxhim.dokumenti.name).name)


@login_required
def detaje_harxhimi(request, pk):
    if not mund_shikoje(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    harxhim = get_object_or_404(Harxhimi, pk=pk)
    return render(request, 'harxhimet/detaje.html', {
        'harxhim': harxhim, 'faqja_aktive': 'harxhimet',
    })


@login_required
def fshi_harxhimin(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_harxhimeve')
    harxhim = get_object_or_404(Harxhimi, pk=pk)
    info = f'{harxhim.fatura_tekst} — {harxhim.lloji} — {harxhim.shuma_origjinale}'
    return _fshirje_3hap(
        request,
        çelësi=f'hrx_{pk}',
        fshi_fn=harxhim.delete,
        redirect_sukses='lista_harxhimeve',
        info=info,
        mesazh_sukses=f'Harxhimi {harxhim.fatura_tekst} u fshi me sukses.',
    )


# ─── Dashboard Buxheti ───────────────────────────────────────────────────────

@login_required
def dashboard_buxheti(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    viti_aktual = timezone.now().year
    viti_zgjedhur = int(request.GET.get('viti', viti_aktual))
    vitit_lista = list(range(2015, viti_aktual + 2))

    # ── Antarësia ──
    hyra_ant = PagesaAntaresia.objects.filter(
        data_pageses__year=viti_zgjedhur
    ).aggregate(s=Sum('shuma_paguar'))['s'] or Decimal('0')
    sh_ant = Harxhimi.objects.filter(
        viti=viti_zgjedhur, burimi='ANTARESIA'
    ).aggregate(s=Sum('shuma_eur'))['s'] or Decimal('0')
    balanca_ant = hyra_ant - sh_ant

    rrogat_e_fundit = Harxhimi.objects.select_related('stafi').filter(
        viti=viti_zgjedhur, burimi='ANTARESIA'
    ).order_by('-data_pageses')[:6]

    data_10_ant = []
    for v in range(viti_aktual - 9, viti_aktual + 1):
        h = float(PagesaAntaresia.objects.filter(data_pageses__year=v).aggregate(s=Sum('shuma_paguar'))['s'] or 0)
        sh = float(Harxhimi.objects.filter(viti=v, burimi='ANTARESIA').aggregate(s=Sum('shuma_eur'))['s'] or 0)
        data_10_ant.append({'viti': v, 'hyra': h, 'shpenzime': sh})

    # ── Fondi ──
    hyra_fond = PagesaFondi.objects.filter(
        data_pageses__year=viti_zgjedhur
    ).aggregate(s=Sum('shuma'))['s'] or Decimal('0')
    sh_fond = Harxhimi.objects.filter(
        viti=viti_zgjedhur, burimi='FONDI'
    ).aggregate(s=Sum('shuma_eur'))['s'] or Decimal('0')
    balanca_fond = hyra_fond - sh_fond

    shpenzimet_e_fundit = Harxhimi.objects.filter(
        viti=viti_zgjedhur, burimi='FONDI'
    ).order_by('-data_pageses')[:6]

    sipas_llojit_fond = [
        {'lloji': r['lloji'], 'shuma': float(r['s'])}
        for r in Harxhimi.objects.filter(data_pageses__year=viti_zgjedhur, burimi='FONDI')
        .values('lloji').annotate(s=Sum('shuma_eur')).order_by('-s') if r['s']
    ]

    data_10_fond = []
    for v in range(viti_aktual - 9, viti_aktual + 1):
        h = float(PagesaFondi.objects.filter(data_pageses__year=v).aggregate(s=Sum('shuma'))['s'] or 0)
        sh = float(Harxhimi.objects.filter(viti=v, burimi='FONDI').aggregate(s=Sum('shuma_eur'))['s'] or 0)
        data_10_fond.append({'viti': v, 'hyra': h, 'shpenzime': sh})

    return render(request, 'dashboard/buxheti.html', {
        'viti_zgjedhur': viti_zgjedhur,
        'vitit_lista': vitit_lista,
        # Antarësia
        'hyra_ant': hyra_ant,
        'hyra_ant_m': totalet_sipas_monedhes(PagesaAntaresia.objects.filter(data_pageses__year=viti_zgjedhur)),
        'sh_ant': sh_ant,
        'balanca_ant': balanca_ant,
        'rrogat_e_fundit': rrogat_e_fundit,
        'data_10_ant_json': json.dumps(data_10_ant),
        # Fondi
        'hyra_fond': hyra_fond,
        'hyra_fond_m': totalet_sipas_monedhes(PagesaFondi.objects.filter(data_pageses__year=viti_zgjedhur)),
        'sh_fond': sh_fond,
        'sh_fond_m': totalet_sipas_monedhes(Harxhimi.objects.filter(data_pageses__year=viti_zgjedhur, burimi='FONDI')),
        'balanca_fond': balanca_fond,
        'shpenzimet_e_fundit': shpenzimet_e_fundit,
        'sipas_llojit_fond_json': json.dumps(sipas_llojit_fond),
        'data_10_fond_json': json.dumps(data_10_fond),
        'faqja_aktive': 'buxheti',
    })


# ─── Stafi ──────────────────────────────────────────────────────────────────

@login_required
def lista_stafit(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    stafi = ProfilStafi.objects.select_related('user', 'shtuar_nga').order_by('user__last_name')
    return render(request, 'stafi/lista.html', {'stafi': stafi, 'faqja_aktive': 'stafi'})


@login_required
def shto_staf(request):
    if not është_admin(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    form = StafForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        cd['username'] = cd['username'].strip().lower()
        if User.objects.filter(username__iexact=cd['username']).exists():
            form.add_error('username', 'Ky emër përdoruesi ekziston tashmë.')
        elif len(cd.get('password') or '') < 6:
            form.add_error('password', 'Shkruani një fjalëkalim me së paku 6 karaktere.')
        else:
            user = User.objects.create_user(
                username=cd['username'],
                email=cd['email'],
                password=cd['password'],
                first_name=cd['first_name'],
                last_name=cd['last_name'],
            )
            profil = form.save(commit=False)
            profil.user = user
            profil.shtuar_nga = request.user
            profil.save()
            messages.success(request, f'Stafi {user.get_full_name()} u shtua me sukses.')
            return redirect('lista_stafit')
    return render(request, 'stafi/forma.html', {'form': form, 'titulli': 'Shto Staf të Ri', 'faqja_aktive': 'stafi'})


@login_required
def edito_staf(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    profil = get_object_or_404(ProfilStafi, pk=pk)
    form = StafForm(request.POST or None, instance=profil, initial={
        'first_name': profil.user.first_name,
        'last_name': profil.user.last_name,
        'email': profil.user.email,
        'username': profil.user.username,
    })
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        profil.user.first_name = cd['first_name']
        profil.user.last_name = cd['last_name']
        profil.user.email = cd['email']
        if cd['password']:
            profil.user.set_password(cd['password'])
        profil.user.save()
        form.save()
        messages.success(request, 'Të dhënat u përditësuan.')
        return redirect('lista_stafit')
    return render(request, 'stafi/forma.html', {
        'form': form, 'titulli': f'Edito {profil.user.get_full_name()}',
        'profil': profil, 'faqja_aktive': 'stafi'
    })


@login_required
def fshi_staf(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    profil = get_object_or_404(ProfilStafi, pk=pk)
    if profil.user == request.user:
        messages.error(request, 'Nuk mund ta çaktivizoni llogarinë tuaj.')
        return redirect('lista_stafit')
    emri = profil.user.get_full_name()

    def çaktivizo():
        profil.user.is_active = False
        profil.user.save()
        profil.është_aktiv = False
        profil.save()

    return _fshirje_3hap(
        request,
        çelësi=f'staf_{pk}',
        fshi_fn=çaktivizo,
        redirect_sukses=reverse('lista_stafit'),
        info={
            'lloji':     'Staf',
            'emri':      emri,
            'detaje':    profil.pozita or f'@{profil.user.username}',
            'url_anulo': reverse('lista_stafit'),
        },
        mesazh_sukses=f'{emri} u çaktivizua me sukses.',
    )


@login_required
def duplikatet_shtepive(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    te_njejta, te_ngjashme = duplikatet.gjej_duplikatet()
    return render(request, 'shtepite/duplikatet.html', {
        'te_njejta': te_njejta, 'te_ngjashme': te_ngjashme, 'faqja_aktive': 'shtepite',
    })


@login_required
def fshi_perfundimisht_shtepi(request, pk):
    """Fshirje përfundimtare e një shtëpie të dyfishtë; pagesat e saj kalohen te shtëpia që mbetet."""
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    ka = duplikatet.cfare_ka(shtepi)

    class FormaMbetet(forms.Form):
        mbetet = FushaShtepise(required=False, label='Kaloji pagesat dhe kontaktet te shtëpia',
                               queryset=Shtepia.objects.exclude(pk=pk).order_by('nr_shtepise'),
                               empty_label='— Asnjë (shtëpia nuk ka pagesa) —')

    mbetet_id = request.POST.get('mbetet') or request.GET.get('mbetet') or ''
    forma = FormaMbetet(initial={'mbetet': mbetet_id or None})
    if request.method == 'POST':
        if request.POST.get('konfirmo', '').strip().lstrip('#') != shtepi.nr_shtepise:
            messages.error(request, f'Për konfirmim shkruani numrin e shtëpisë: {shtepi.nr_shtepise}')
        else:
            mbetet = Shtepia.objects.filter(pk=mbetet_id).exclude(pk=pk).first() if mbetet_id.isdigit() else None
            try:
                duplikatet.fshi_duplikatin(shtepi, mbetet)
            except ValueError as e:
                messages.error(request, str(e))
            else:
                messages.success(request, f'Shtëpia #{shtepi.nr_shtepise} ({shtepi.emri_i_plote}) u fshi përfundimisht'
                                          + (f'; gjithçka e saj kaloi te #{mbetet.nr_shtepise}.' if mbetet else '.')
                                          + f' Numri {shtepi.nr_shtepise} do t\'i jepet shtëpisë së re.')
                return redirect(f"{reverse('detaje_shtepia', args=[mbetet.pk])}" if mbetet else reverse('duplikatet_shtepive'))
    return render(request, 'shtepite/fshi_perfundimisht.html', {
        'shtepi': shtepi, 'ka': ka, 'ka_pagesa': any(v for k, v in ka.items() if k.startswith('Pagesa')),
        'forma': forma,
        'faqja_aktive': 'shtepite',
    })


@login_required
def fshi_shtepi(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)

    def çaktivizo():
        shtepi.është_aktiv = False
        shtepi.save()

    return _fshirje_3hap(
        request,
        çelësi=f'shtepi_{pk}',
        fshi_fn=çaktivizo,
        redirect_sukses=reverse('lista_shtepive'),
        info={
            'lloji':     'Shtëpi',
            'emri':      f'Shtëpia #{shtepi.nr_shtepise}',
            'detaje':    shtepi.emri_i_plote,
            'url_anulo': reverse('detaje_shtepia', args=[pk]),
        },
        mesazh_sukses=f'Shtëpia #{shtepi.nr_shtepise} u çaktivizua me sukses.',
    )


@login_required
def fshi_pagese_antaresia(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_antaresia')
    pagese = get_object_or_404(PagesaAntaresia, pk=pk)
    nr = pagese.fatura_tekst

    return _fshirje_3hap(
        request,
        çelësi=f'ant_{pk}',
        fshi_fn=lambda: pagese.delete(),
        redirect_sukses=reverse('lista_pagesa_antaresia'),
        info={
            'lloji':     'Pagesë Antarësia',
            'emri':      pagese.fatura_tekst,
            'detaje':    f'{pagese.shtepia} — {pagese.shuma_origjinale} ({pagese.vitet_tekst})',
            'url_anulo': reverse('detaje_pagesa_antaresia', args=[pk]),
        },
        mesazh_sukses=f'Pagesa {nr} u fshi me sukses.',
    )


@login_required
def fshi_pagese_fondi(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_pagesa_fondi')
    pagese = get_object_or_404(PagesaFondi, pk=pk)
    nr = pagese.fatura_tekst

    return _fshirje_3hap(
        request,
        çelësi=f'fond_{pk}',
        fshi_fn=lambda: pagese.hapja.delete() if pagese.hapja_id else pagese.delete(),
        redirect_sukses=reverse('lista_pagesa_fondi'),
        info={
            'lloji':     'Donacion Fondi',
            'emri':      pagese.fatura_tekst,
            'detaje':    f'{pagese.emri_donatorit} {pagese.mbiemri_donatorit} — {pagese.shuma_origjinale}',
            'url_anulo': reverse('detaje_pagesa_fondi', args=[pk]),
        },
        mesazh_sukses=f'Donacioni {nr} u fshi me sukses.',
    )


# ─── Kategoritë ─────────────────────────────────────────────────────────────

@login_required
def lista_kategorive(request):
    if not mund_shikoje(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    from .kategorite import numrat_e_kategorive
    numrat = numrat_e_kategorive()
    kategoritë = list(Kategoria.objects.annotate(nr_shtepive=Count('shtepia')))
    for k in kategoritë:
        k.nr = numrat.get(k.pk, '')
    kategoritë.sort(key=lambda k: (k.nr == '', k.nr == 'G', k.nr, k.renditja, k.emri))
    return render(request, 'kategoritë/lista.html', {'kategoritë': kategoritë, 'faqja_aktive': 'kategoritë'})


@login_required
def shto_kategori(request):
    if not është_admin(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    form = KategoriaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Kategoria u shtua me sukses.')
        return redirect('lista_kategorive')
    return render(request, 'kategoritë/forma.html', {'form': form, 'titulli': 'Shto Kategori', 'faqja_aktive': 'kategoritë'})


@login_required
def edito_kategori(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Aksesi i refuzuar.')
        return redirect('dashboard')
    kat = get_object_or_404(Kategoria, pk=pk)
    form = KategoriaForm(request.POST or None, instance=kat)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Kategoria u përditësua.')
        return redirect('lista_kategorive')
    return render(request, 'kategoritë/forma.html', {
        'form': form, 'titulli': f'Edito: {kat.emri}', 'faqja_aktive': 'kategoritë'
    })


# ─── Portali i Shtëpive ─────────────────────────────────────────────────────

@login_required
def portali_shtepi(request):
    try:
        profili = request.user.profili_shtepi
    except Exception:
        return redirect('dashboard')

    shtepi = profili.shtepia
    viti = int(request.GET.get('viti', timezone.now().year))
    vitit_lista = list(range(2020, timezone.now().year + 2))

    pagesat_te_gjitha = shtepi.pagesat.select_related('arktar').order_by('-viti', '-data_pageses')

    viti_aktual = timezone.now().year
    pagesat_per_vit, borxhi_total, papaguara = _tabela_vjetore(
        shtepi.pagesat, shtepi.viti_fillimit_antaresise, shtepi.paguar_deri_viti,
        KonfigurimiSistemit.merr().tarifa_antaresise,
    )

    pagesa_e_fundit = pagesat_te_gjitha.first()

    pagesat_varrezave = shtepi.pagesat_varrezave.order_by('-viti', '-data_pageses')
    pagesat_per_vit_varrezat, borxhi_total_varrezat, papaguara_varrezat = _tabela_vjetore(
        shtepi.pagesat_varrezave, shtepi.viti_fillimit_varrezave, shtepi.varrezat_paguar_deri_viti,
        KonfigurimiVarrezave.merr().shuma_vjetore,
    )
    pagesat_fondit = shtepi.pagesat_fondit.order_by('-data_pageses')

    return render(request, 'portali_shtepi/dashboard.html', {
        'shtepi': shtepi,
        'viti': viti,
        'vitit_lista': vitit_lista,
        'pagesat_per_vit': pagesat_per_vit,
        'pagesat_te_gjitha': pagesat_te_gjitha,
        'borxhi_total': borxhi_total,
        'nr_papaguara': len(papaguara),
        'viti_aktual': viti_aktual,
        'total_gjithsej': totalet_sipas_monedhes(pagesat_te_gjitha),
        'pagesa_e_fundit': pagesa_e_fundit,
        'pagesat_varrezave': pagesat_varrezave,
        'total_varrezat': totalet_sipas_monedhes(pagesat_varrezave),
        'pagesat_per_vit_varrezat': pagesat_per_vit_varrezat,
        'borxhi_total_varrezat': borxhi_total_varrezat,
        'nr_papaguara_varrezat': len(papaguara_varrezat),
        'pagesat_fondit': pagesat_fondit,
        'total_fondi': totalet_sipas_monedhes(pagesat_fondit),
        'portali_shtepi': True,
        'fjalekalimi_fillestar': profili.fjalekalimi_fillestar,
    })


@login_required
def ndrysho_fjalekalim_shtepi(request):
    if not hasattr(request.user, 'profili_shtepi'):
        return redirect('dashboard')

    if request.method == 'POST':
        fjalëkalim_vjetër = request.POST.get('fjalëkalim_vjetër', '')
        fjalëkalim_ri     = request.POST.get('fjalëkalim_ri', '').strip()
        konfirmimi        = request.POST.get('konfirmimi', '').strip()

        if not request.user.check_password(fjalëkalim_vjetër):
            messages.error(request, 'Fjalëkalimi aktual është i gabuar.')
        elif fjalëkalim_ri != konfirmimi:
            messages.error(request, 'Fjalëkalimet e reja nuk përputhen.')
        elif len(fjalëkalim_ri) < 6:
            messages.error(request, 'Fjalëkalimi duhet të ketë të paktën 6 karaktere.')
        else:
            request.user.set_password(fjalëkalim_ri)
            request.user.save()
            ProfilShtepi.objects.filter(user=request.user).update(fjalekalimi_fillestar=False)
            from django.contrib.auth import update_session_auth_hash
            update_session_auth_hash(request, request.user)
            messages.success(request, 'Fjalëkalimi u ndryshua me sukses.')
            return redirect('portali_shtepi')

    return render(request, 'portali_shtepi/ndrysho_fjalekalim.html', {'portali_shtepi': True})


@login_required
def shto_llogari_shtepi(request, pk):
    """Krijon llogarinë e portalit (sh0254 / 123456) ose ia rivendos fjalëkalimin në 123456."""
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    if request.method == 'POST':
        if hasattr(shtepi, 'llogaria'):
            llogarite.rivendos(shtepi.llogaria)
            messages.success(request, f'Fjalëkalimi i {shtepi.llogaria.user.username} u rivendos në '
                                      f'{llogarite.FJALEKALIMI_FILLESTAR}.')
        else:
            profil = llogarite.siguro_llogarine(shtepi, request.user)
            messages.success(request, f'Llogaria u krijua — përdoruesi: {profil.user.username}, '
                                      f'fjalëkalimi: {llogarite.FJALEKALIMI_FILLESTAR}')
    return redirect('detaje_shtepia', pk=pk)


@login_required
def fshi_llogari_shtepi(request, pk):
    if not është_admin(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('lista_shtepive')
    shtepi = get_object_or_404(Shtepia, pk=pk)
    if request.method == 'POST' and hasattr(shtepi, 'llogaria'):
        username = shtepi.llogaria.user.username
        shtepi.llogaria.user.delete()
        messages.success(request, f'Llogaria "{username}" u fshi.')
    return redirect('detaje_shtepia', pk=pk)


# ─── Dashboard: Evidenca e personave ─────────────────────────────────────────

@login_required
def dashboard_personat(request):
    """Sa shtëpi kanë telefon / email / llogari…, cilat të dhëna mungojnë, dhe listat për t'i plotësuar (+ Excel)."""
    if not mund_shikoje(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('dashboard')
    from . import personat
    aktive = request.GET.get('aktive', '1') != '0'
    a = personat.analiza(aktive)
    lista = request.GET.get('lista', '')
    if request.GET.get('eksporto') == 'excel' and lista in personat.LISTAT:
        shtepite = dict((k, v) for k, _, v in a['listat'])[lista]
        koka = ['Nr.', 'Emri', 'Emri i prindit', 'Mbiemri', 'Telefoni', 'Telefoni sporadik', 'Email',
                'Kontakt sporadik', 'Tel. sporadik', 'Email sporadik', 'Kategoria']
        rreshtat = [[sh.nr_shtepise, sh.emri_kryefamiljarit, sh.emri_prindit, sh.mbiemri_kryefamiljarit,
                     sh.nr_telefoni_kryesor, sh.nr_telefoni_sporadik, sh.email, sh.kontakt_sporadik_emri,
                     sh.kontakt_sporadik_telefoni, sh.kontakt_sporadik_email,
                     sh.kategoria.emri if sh.kategoria_id else ''] for sh in shtepite]
        return _pergjigje_excel(f'evidenca_{lista}_{timezone.now().date()}.xlsx', koka, rreshtat)
    return render(request, 'dashboard/personat.html', {
        'a': a, 'aktive': aktive, 'lista_hapur': lista, 'eshte_admin': është_admin(request.user),
        'faqja_aktive': 'dashboard_personat',
    })
