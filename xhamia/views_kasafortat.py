"""Faqja "Kasafortat": shënimi i parave të nxjerra, historia, procesverbali, emrat e kasafortave."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import kasafortat as logjika
from .forms import HapjaKasafortesForm, KasafortaForm
from .models import HapjaKasafortes, Kasaforta, PagesaFondi
from .views import _sukses_pagese, është_admin, mund_regjistrojë, mund_shikoje


def _mund_hape(user):
    return mund_shikoje(user) or mund_regjistrojë(user)


@login_required
def kasafortat(request):
    if not _mund_hape(request.user):
        messages.error(request, 'Nuk keni leje.')
        return redirect('puna_antaresia')
    mund, admin = mund_regjistrojë(request.user), është_admin(request.user)
    form, form_k, ndryshim, hapja = None, None, None, None
    if request.GET.get('hapja', '').isdigit():   # korrigjimi i një hapjeje
        if not admin:
            messages.error(request, 'Vetëm administratori mund ta ndryshojë një hapje.')
            return redirect('kasafortat')
        hapja = get_object_or_404(HapjaKasafortes, pk=request.GET['hapja'])
    if admin and request.GET.get('ndrysho', '').isdigit():
        ndryshim = get_object_or_404(Kasaforta, pk=request.GET['ndrysho'])
    if request.method == 'POST':
        veprimi = request.POST.get('veprimi')
        if veprimi == 'hapja' and mund:
            form = HapjaKasafortesForm(request.POST, instance=hapja)
            if form.is_valid():
                if hapja is None:
                    _sukses_pagese(request, logjika.regjistro(form, request.user))
                elif form.has_changed():
                    pagese = logjika.ndrysho(form, request.user)
                    messages.success(request, f'Hapja nr. {pagese.hapja.nr_tekst} u ndryshua: {pagese.fatura_tekst}, {pagese.shuma_origjinale}.')
                return redirect('kasafortat')
        elif veprimi == 'kasaforta' and admin:
            form_k = KasafortaForm(request.POST, instance=ndryshim)
            if form_k.is_valid():
                k = form_k.save()
                PagesaFondi.objects.filter(hapja__kasaforta=k).update(emri_donatorit=k.emri)
                messages.success(request, f'"{k.emri}" u ruajt.')
                return redirect('kasafortat')
        elif veprimi == 'fshi' and admin:
            hapja = get_object_or_404(HapjaKasafortes, pk=request.POST.get('pk'))
            emri = str(hapja)
            hapja.delete()   # edhe hyrjet e saj në fond
            messages.success(request, f'{emri} u fshi bashkë me hyrjet e saj në Fond.')
            return redirect('kasafortat')
        else:
            messages.error(request, 'Nuk keni leje.')
            return redirect('kasafortat')
    if mund and form is None:
        form = HapjaKasafortesForm(instance=hapja, initial=None if hapja else {'data': timezone.localdate()})
    if admin and form_k is None:
        form_k = KasafortaForm(instance=ndryshim)
    kartat, hapjet = logjika.pasqyra()
    return render(request, 'kasafortat/faqja.html', {
        'kartat': kartat, 'hapjet': hapjet, 'form': form, 'form_k': form_k, 'ndryshim': ndryshim, 'hapja': hapja,
        'eshte_admin': admin, 'viti': timezone.localdate().year, 'faqja_aktive': 'kasafortat',
    })


@login_required
def procesverbali(request, pk):
    if not _mund_hape(request.user):
        return redirect('puna_antaresia')
    h = get_object_or_404(HapjaKasafortes, pk=pk)
    r = HttpResponse(logjika.procesverbali_pdf(h), content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="procesverbal_kasaforta_{h.numri}_{h.data.year}.pdf"'
    return r
