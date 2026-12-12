from datetime import date
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import sms
from .models import Kategoria, KonfigurimiSistemit, MesazhSMS, PagesaAntaresia, PagesaFondi, PagesaVarrezave, ProfilStafi, Shtepia


class NormalizoNumrinTest(TestCase):
    def test_formatet(self):
        self.assertEqual(sms.normalizo_numrin('070 123 456'), '+38970123456')
        self.assertEqual(sms.normalizo_numrin('+389 70/123-456'), '+38970123456')
        self.assertEqual(sms.normalizo_numrin('0038970123456'), '+38970123456')
        self.assertEqual(sms.normalizo_numrin('38970123456'), '+38970123456')
        self.assertEqual(sms.normalizo_numrin('70123456'), '+38970123456')
        self.assertEqual(sms.normalizo_numrin('+49 151 23456789'), '+4915123456789')

    def test_te_pavlefshme(self):
        self.assertIsNone(sms.normalizo_numrin(''))
        self.assertIsNone(sms.normalizo_numrin(None))
        self.assertIsNone(sms.normalizo_numrin('abc'))
        self.assertIsNone(sms.normalizo_numrin('123'))

    def test_pastro_tekstin(self):
        self.assertEqual(sms.pastro_tekstin('Shpërbleftë — çdo'), 'Shperblefte - cdo')


def _pergjigje(json_data, status_code=200):
    r = mock.Mock()
    r.status_code = status_code
    r.json.return_value = json_data
    r.raise_for_status.return_value = None
    return r


@override_settings(SMS_GATEWAY_USER='u', SMS_GATEWAY_PASSWORD='p', SMS_PRIT_SEKONDA=0)
class SmsViewsTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.kat = Kategoria.objects.create(emri='Normale', shuma_vjetore=Decimal('60'))
        viti = timezone.now().year
        self.borxhli = Shtepia.objects.create(
            nr_shtepise='0001', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
            mbiemri_kryefamiljarit='Ademi', kategoria=self.kat,
            viti_fillimit_antaresise=viti - 2, nr_telefoni_kryesor='070 123 456',
        )
        self.pa_numer = Shtepia.objects.create(
            nr_shtepise='0002', emri_kryefamiljarit='Ali', mbiemri_kryefamiljarit='X',
            kategoria=self.kat, viti_fillimit_antaresise=viti - 2,
        )
        self.i_rregullt = Shtepia.objects.create(
            nr_shtepise='0003', emri_kryefamiljarit='Ibrahim', mbiemri_kryefamiljarit='Y',
            kategoria=self.kat, viti_fillimit_antaresise=viti - 1, paguar_deri_viti=viti,
            nr_telefoni_kryesor='070999888',
        )

    def test_borxhlinjte_lista(self):
        r = self.client.get(reverse('borxhlinjte_sms'))
        self.assertEqual(r.status_code, 200)
        nr = [b['shtepi'].nr_shtepise for b in r.context['borxhlinjte']]
        self.assertEqual(nr, ['0001', '0002'])
        self.assertEqual(r.context['borxhlinjte'][0]['borxhi'], Decimal('170'))  # 50 + 50 + 70
        self.assertEqual(r.context['pa_numer'], 1)

    @mock.patch('xhamia.sms.requests.post')
    def test_dergo_kujtese(self, post):
        post.return_value = _pergjigje({'id': 'abc', 'state': 'Pending'})
        r = self.client.post(reverse('borxhlinjte_sms') + '?min_vite=2', {
            'teksti': 'I nderuar {emri}, vitet {vitet}, {borxhi} EUR, shtëpia {nr}',
            'shtepite': [self.borxhli.pk, self.pa_numer.pk],
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(post.call_count, 1)
        body = post.call_args.kwargs['json']
        self.assertEqual(body['phoneNumbers'], ['+38970123456'])
        self.assertIn('Muhamed Mesud Ademi', body['textMessage']['text'])
        self.assertIn('shtepia 0001', body['textMessage']['text'])
        m = MesazhSMS.objects.get()
        self.assertEqual((m.lloji, m.statusi, m.id_gateway), ('KUJTESE', 'NE_PRITJE', 'abc'))

    @mock.patch('xhamia.sms.requests.post')
    def test_konfirmim_pagese(self, post):
        post.return_value = _pergjigje({'id': 'z1', 'state': 'Pending'})
        pagese = PagesaAntaresia.objects.create(
            shtepia=self.borxhli, kategoria_pageses=self.kat, shuma_paguar=Decimal('60'),
            viti=timezone.now().year, data_pageses=date.today(), arktar=self.admin,
        )
        detaje = self.client.get(reverse('detaje_pagesa_antaresia', args=[pagese.pk]))
        self.assertContains(detaje, reverse('dergo_sms_antaresia', args=[pagese.pk]))
        r = self.client.post(reverse('dergo_sms_antaresia', args=[pagese.pk]))
        self.assertRedirects(r, reverse('detaje_pagesa_antaresia', args=[pagese.pk]))
        self.assertIn(pagese.nr_fatures, post.call_args.kwargs['json']['textMessage']['text'])
        self.assertEqual(MesazhSMS.objects.get().lloji, 'KONFIRMIM')

    @mock.patch('xhamia.sms.requests.get')
    def test_historiku_perditeso(self, get):
        MesazhSMS.objects.create(nr_telefoni='+38970123456', teksti='t', lloji='KUJTESE', id_gateway='abc')
        get.return_value = _pergjigje({'id': 'abc', 'state': 'Delivered'})
        self.client.post(reverse('historiku_sms'))
        self.assertEqual(MesazhSMS.objects.get().statusi, 'DORZUAR')
        self.assertEqual(self.client.get(reverse('historiku_sms')).status_code, 200)

    @override_settings(SMS_GATEWAY_USER='', SMS_GATEWAY_PASSWORD='')
    def test_pa_konfigurim_deshton_qarte(self):
        m = sms.dergo_sms('070123456', 'test', 'KUJTESE', self.admin)
        self.assertEqual(m.statusi, 'DESHTOI')
        self.assertIn('nuk është konfiguruar', m.gabimi)


@override_settings(SMS_PRIT_SEKONDA=0)
class KonfigurimiSistemitTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_ruaj_dhe_mbaj_fjalekalimin(self):
        url = reverse('konfigurimi_sistemit')
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {'veprimi': 'ruaj', 'sms_username': 'ABC', 'sms_password': 'sekret',
                               'sms_sim_numri': '1', 'gmail_app_password': 'abcd efgh ijkl mnop',
                               'kursi_eur': '61.5', 'kursi_chf': '66', 'kursi_usd': '57',
                               'tarifa_vitet_kaluara': '50', 'tarifa_viti_aktual': '70'})
        self.assertEqual(KonfigurimiSistemit.merr().sms_sim_numri, 1)
        k = KonfigurimiSistemit.merr()
        self.assertEqual((k.sms_username, k.sms_password, k.gmail_app_password),
                         ('ABC', 'sekret', 'abcdefghijklmnop'))
        # Fjalëkalimet bosh = mbeten të vjetrat
        self.client.post(url, {'veprimi': 'ruaj', 'sms_username': 'ABC2', 'sms_password': '', 'gmail_app_password': '',
                               'kursi_eur': '61.5', 'kursi_chf': '66', 'kursi_usd': '57',
                               'tarifa_vitet_kaluara': '50', 'tarifa_viti_aktual': '70'})
        k.refresh_from_db()
        self.assertEqual((k.sms_username, k.sms_password, k.gmail_app_password),
                         ('ABC2', 'sekret', 'abcdefghijklmnop'))

    @mock.patch('xhamia.sms.requests.post')
    def test_sms_prove_perdor_kredencialet_nga_db(self, post):
        KonfigurimiSistemit.objects.create(pk=1, sms_username='ABC', sms_password='sekret', sms_sim_numri=1)
        post.return_value = _pergjigje({'id': 'p1', 'state': 'Pending'})
        self.client.post(reverse('konfigurimi_sistemit'), {'veprimi': 'prove_sms', 'nr_prove': '070123456'})
        self.assertEqual(post.call_args.kwargs['auth'], ('ABC', 'sekret'))
        self.assertEqual(post.call_args.kwargs['json']['simNumber'], 1)

    def test_email_backend_merr_fjalekalimin_nga_db(self):
        from .email_backend import GmailBackend
        KonfigurimiSistemit.objects.create(pk=1, gmail_app_password='nga-db')
        self.assertEqual(GmailBackend().password, 'nga-db')


class PagesatShumeViteTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(
            nr_shtepise='0001', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
            mbiemri_kryefamiljarit='Ademi', viti_fillimit_antaresise=2000,
        )

    def _paguaj(self, **te_dhenat):
        data = {
            'blloku': '1100', 'nr_fatures': '004512', 'shtepia': self.sh.pk, 'viti': 2000, 'viti_deri': '',
            'data_pageses': '2026-10-24', 'shuma_hyrese': '70', 'monedha': 'EUR', 'kursi': '61.5',
        }
        data.update(te_dhenat)
        return self.client.post(reverse('shto_pagese_antaresia'), data)

    def test_denar_konvertohet_ne_euro(self):
        self._paguaj(shuma_hyrese='4300', monedha='MKD', viti=2026)
        p = PagesaAntaresia.objects.get()
        self.assertEqual((p.monedha, p.shuma_mkd, p.shuma_paguar), ('MKD', Decimal('4300'), Decimal('69.92')))
        self.assertEqual(p.shuma_origjinale, '4.300 den')
        self.assertIsNone(p.kategoria_pageses)

    def test_euro_konvertohet_ne_denar(self):
        self._paguaj(shuma_hyrese='70', monedha='EUR', viti=2026)
        p = PagesaAntaresia.objects.get()
        self.assertEqual((p.shuma_paguar, p.shuma_mkd), (Decimal('70'), Decimal('4305')))

    def test_nje_fature_per_shume_vite_dhe_vite_te_ardhshme(self):
        r = self._paguaj(viti=2000, viti_deri=2027, shuma_hyrese='1960')
        self.assertEqual(r.status_code, 302)
        p = PagesaAntaresia.objects.get()
        self.assertEqual((p.nr_viteve, p.vitet_tekst), (28, '2000–2027'))
        detaje = self.client.get(reverse('detaje_shtepia', args=[self.sh.pk]))
        self.assertEqual(detaje.context['nr_papaguara'], 0)
        self.assertTrue(detaje.context['pagesat_per_vit'][2027]['ka_paguar'])
        self.assertEqual(detaje.context['pagesat_per_vit'][2000]['shuma_paguar'], Decimal('70.00'))
        lista = self.client.get(reverse('lista_pagesa_antaresia') + '?viti=2013')
        self.assertEqual(list(lista.context['pagesat']), [p])

    def test_vitet_e_paguara_nuk_paguhen_dy_here(self):
        self._paguaj(viti=2020, viti_deri=2022)
        r = self._paguaj(nr_fatures='004513', viti=2022, viti_deri=2024)
        self.assertEqual(r.status_code, 200)
        self.assertIn('2022', r.context['form'].errors['viti'][0])
        self.assertEqual(PagesaAntaresia.objects.count(), 1)

    def test_nr_fatures_detyrueshem_unik_dhe_sugjerohet(self):
        self._paguaj(viti=2026)
        r = self._paguaj(viti=2025)
        self.assertIn('regjistruar tashmë', r.context['form'].non_field_errors()[0])
        self.assertEqual(self._paguaj(viti=2025, blloku='1101').status_code, 302)  # tjetër bllok, i njëjti nr
        forma = self.client.get(reverse('shto_pagese_antaresia') + f'?shtepi={self.sh.pk}')
        self.assertEqual(forma.context['form'].initial['blloku'], '1101')
        self.assertEqual(forma.context['form'].initial['nr_fatures'], '004513')
        self.assertEqual(forma.context['form'].initial['viti'], 2000)

    def test_borxhi_pa_kategori_numeron_vitet(self):
        detaje = self.client.get(reverse('detaje_shtepia', args=[self.sh.pk]))
        self.assertEqual(detaje.context['nr_papaguara'], timezone.now().year - 2000 + 1)
        vite = timezone.now().year - 2000 + 1
        self.assertEqual(detaje.context['borxhi_total'], Decimal('50') * (vite - 1) + Decimal('70'))

    def test_varrezat_dhe_fondi_me_denar(self):
        r = self.client.post(reverse('shto_pagese_varrezat'), {
            'nr_fatures': '900001', 'shtepia': self.sh.pk, 'viti': 2024, 'viti_deri': 2026,
            'data_pageses': '2026-10-24', 'shuma_hyrese': '3000', 'monedha': 'MKD', 'kursi': '61.5',
        })
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse('shto_pagese_fondi'), {
            'nr_fatures': '700001', 'lloji': 'Fond Xhamie', 'emri_donatorit': 'A', 'mbiemri_donatorit': 'B',
            'data_pageses': '2026-10-24', 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5',
        })
        self.assertEqual(r.status_code, 302)

    def test_faqet_hapen(self):
        self._paguaj(viti=2000, viti_deri=2026, shuma_hyrese='4300', monedha='MKD')
        p = PagesaAntaresia.objects.get()
        for url in [
            reverse('dashboard'), reverse('dashboard_varrezat'), reverse('dashboard_buxheti'),
            reverse('lista_shtepive'), reverse('detaje_shtepia', args=[self.sh.pk]),
            reverse('lista_pagesa_antaresia'), reverse('lista_pagesa_varrezave'), reverse('lista_pagesa_fondi'),
            reverse('shto_pagese_antaresia'), reverse('shto_pagese_varrezat'), reverse('shto_pagese_fondi'),
            reverse('detaje_pagesa_antaresia', args=[p.pk]), reverse('fatura_antaresia_pdf', args=[p.pk]),
            reverse('importo_shtepite'), reverse('borxhlinjte_sms'),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_kerkimi_i_shtepise_ne_format_e_pagesave(self):
        for url in [reverse('shto_pagese_antaresia'), reverse('shto_pagese_varrezat'), reverse('shto_pagese_fondi')]:
            html = self.client.get(url).content.decode()
            self.assertIn('class="kerko-shtepine" data-fusha="shtepia"', html, url)
            self.assertIn('DOMContentLoaded', html, url)
            self.assertIn(f'#{self.sh.nr_shtepise}', html, url)


@override_settings(SMS_PRIT_SEKONDA=0)
class BllokuMonedhatRegjistriTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(
            nr_shtepise='0001', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
            mbiemri_kryefamiljarit='Ademi', viti_fillimit_antaresise=2024,
        )

    def _paguaj(self, **te_dhenat):
        data = {
            'blloku': '1100', 'nr_fatures': '046386', 'shtepia': self.sh.pk, 'viti': 2024, 'viti_deri': 2026,
            'data_pageses': '2026-10-24', 'shuma_hyrese': '10000', 'monedha': 'MKD', 'kursi': '61.5',
        }
        data.update(te_dhenat)
        return self.client.post(reverse('shto_pagese_antaresia'), data)

    def test_fatura_me_bllok_dhe_tre_vite(self):
        self.assertEqual(self._paguaj().status_code, 302)
        p = PagesaAntaresia.objects.get()
        self.assertEqual(p.fatura_tekst, 'Bllok 1100 nr 046386')
        self.assertEqual((p.nr_viteve, p.shuma_origjinale), (3, '10.000 den'))
        self.assertIn('Bllok 1100 nr 046386', sms.teksti_antaresia(p))
        self.assertContains(self.client.get(reverse('detaje_pagesa_antaresia', args=[p.pk])), 'Bllok 1100 nr 046386')

    def test_franga_konvertohen_me_kursin_e_vet(self):
        self._paguaj(monedha='CHF', shuma_hyrese='100', kursi='66')
        p = PagesaAntaresia.objects.get()
        self.assertEqual((p.monedha, p.shuma_monedhe, p.shuma_mkd), ('CHF', Decimal('100'), Decimal('6600')))
        self.assertEqual(p.shuma_paguar, Decimal('107.32'))  # 6600 / 61.5
        self.assertEqual(p.shuma_origjinale, '100 CHF')

    def test_regjistri_me_totale_per_bllok_dhe_muaj(self):
        from . import raporti
        self._paguaj(nr_fatures='046386', data_pageses='2026-01-05', viti=2024, viti_deri=2024)
        self._paguaj(nr_fatures='046387', data_pageses='2026-01-06', viti=2025, viti_deri=2025, monedha='EUR', shuma_hyrese='70')
        self._paguaj(blloku='1262', nr_fatures='026351', data_pageses='2026-02-01', viti=2026, viti_deri=2027)
        rreshtat, gjithsej = raporti.ndertoj_regjistrin('antaresia', 2026, 'vit')
        tipet = [r['tip'] for r in rreshtat]
        self.assertEqual(tipet, ['titull', 'pagese', 'pagese', 'bllok', 'muaj', 'titull', 'pagese', 'bllok', 'muaj',
                                 'tremujor', 'gjithsej'])
        self.assertEqual(rreshtat[3]['totali'].shumat['MKD'], Decimal('10000'))
        self.assertEqual(rreshtat[3]['totali'].shumat['EUR'], Decimal('70'))
        self.assertEqual((gjithsej.nr, gjithsej.vite), (3, 4))
        self.assertTrue(raporti.regjistri_excel('antaresia', 2026, 'q1').startswith(b'PK'))
        r = self.client.get(reverse('regjistri') + '?lloji=antaresia&viti=2026&periudha=vit')
        self.assertContains(r, 'Bllok 1262')
        r = self.client.get(reverse('regjistri') + '?lloji=fondi&viti=2026&eksporto=excel')
        self.assertEqual(r.status_code, 200)

    def test_regjistri_3_6_9_muaj_statistika_dhe_pdf(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from . import raporti
        self._paguaj(nr_fatures='000001', data_pageses='2026-02-10', viti=2024, viti_deri=2024)                       # 10000 den
        self._paguaj(nr_fatures='000002', data_pageses='2026-05-10', viti=2025, viti_deri=2025, monedha='EUR', shuma_hyrese='70')
        self._paguaj(nr_fatures='000003', data_pageses='2026-08-10', viti=2026, viti_deri=2026, monedha='EUR', shuma_hyrese='100')
        self._paguaj(nr_fatures='000004', data_pageses='2026-11-10', viti=2027, viti_deri=2027, monedha='EUR', shuma_hyrese='120')
        rreshtat, gjithsej = raporti.ndertoj_regjistrin('antaresia', 2026, 'vit')
        kum = [(r['etiketa'], r['totali'].nr, r['totali'].shumat['EUR']) for r in rreshtat if r['tip'] == 'kumulativ']
        self.assertEqual(kum, [('GJITHSEJ — 3 muajt e parë (Jan–Mar)', 1, Decimal('0')),
                               ('GJITHSEJ — 6 muajt e parë (Jan–Qer)', 2, Decimal('70')),
                               ('GJITHSEJ — 9 muajt e parë (Jan–Sht)', 3, Decimal('170'))])
        self.assertEqual([r['tip'] for r in rreshtat][-4:], ['bllok', 'muaj', 'tremujor', 'gjithsej'])
        stat = {r['etiketa']: r['totali'] for r in raporti.statistika_vjetore('antaresia', 2026)}
        self.assertEqual(stat['Shkurt'].shumat['MKD'], Decimal('10000'))
        self.assertEqual(stat['Tremujori II (Pri–Qer)'].shumat['EUR'], Decimal('70'))
        self.assertEqual(stat['Gjithsej 9 muajt e parë (Jan–Sht)'].nr, 3)
        self.assertEqual((stat['GJITHSEJ VITI 2026'].nr, stat['GJITHSEJ VITI 2026'].shumat['EUR']), (4, Decimal('290')))
        r = self.client.get(reverse('regjistri') + '?lloji=antaresia&viti=2026&periudha=vit')
        self.assertContains(r, 'Statistika 2026')
        self.assertContains(r, 'GJITHSEJ — 6 muajt e parë')
        r = self.client.get(reverse('regjistri') + '?lloji=antaresia&viti=2026&periudha=vit&eksporto=pdf')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        r = self.client.get(reverse('regjistri') + '?lloji=fondi&viti=2026&periudha=vit&eksporto=pdf')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        wb = load_workbook(BytesIO(raporti.regjistri_excel('antaresia', 2026, 'vit')))
        self.assertEqual(wb.sheetnames[1], 'Statistika')
        self.assertEqual(wb['Statistika'].cell(row=4, column=1).value, 'Janar')

    def test_fletorja_e_bllokut(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from . import raporti
        # blloku 1394: 046434 (100 €), 046436 (6000 den), 046435 (100 €) — numri 046437 mungon, 046438 (80 €)
        self._paguaj(blloku='1394', nr_fatures='046434', data_pageses='2026-10-23', viti=2026, viti_deri=2026, monedha='EUR', shuma_hyrese='100')
        self._paguaj(blloku='1394', nr_fatures='046436', data_pageses='2026-10-23', viti=2025, viti_deri=2025, shuma_hyrese='6000')
        self._paguaj(blloku='1394', nr_fatures='046435', data_pageses='2026-10-23', viti=2027, viti_deri=2027, monedha='EUR', shuma_hyrese='100')
        self._paguaj(blloku='1394', nr_fatures='046438', data_pageses='2026-10-24', viti=2028, viti_deri=2028, monedha='EUR', shuma_hyrese='80')
        self._paguaj(blloku='1100', nr_fatures='000001', data_pageses='2026-10-24', viti=2029, viti_deri=2029, monedha='EUR', shuma_hyrese='70')
        PagesaFondi.objects.create(blloku='1394', nr_fatures='046439', lloji='Kurbana', emri_donatorit='Donator',
                                   mbiemri_donatorit='I Jashtëm', shuma=Decimal('20'), monedha='EUR', shuma_monedhe=Decimal('20'),
                                   data_pageses=date(2026, 10, 25), arktar=self.admin)
        rreshtat, totali, mungojne = raporti.fletorja_e_bllokut('1394')
        self.assertEqual([r['nr_fatures'] for r in rreshtat], ['046434', '046435', '046436', '046438'])
        self.assertEqual((totali.nr, totali.shumat['EUR'], totali.shumat['MKD']), (4, Decimal('280'), Decimal('6000')))
        self.assertEqual(mungojne, ['046437'])
        self.assertIn(('1394', 4), raporti.blloqet())
        self.assertEqual(raporti.blloqet('varrezat'), [])                     # antarësia dhe varrezat veç e veç
        r = self.client.get(reverse('fletorja_bllokut'), {'blloku': '1394'})
        self.assertContains(r, 'TOTALI I BLLOKUT 1394')
        self.assertContains(r, '6.000 den')
        self.assertContains(r, '046437')
        self.assertNotIn('000001', [x['nr_fatures'] for x in r.context['rreshtat']])   # blloku tjetër nuk përzihet
        r = self.client.get(reverse('fletorja_bllokut'), {'blloku': '1394', 'eksporto': 'pdf'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        r = self.client.get(reverse('fletorja_bllokut'), {'blloku': '1394', 'eksporto': 'excel'})
        ws = load_workbook(BytesIO(r.content)).active
        self.assertEqual([ws.cell(row=i, column=3).value for i in range(4, 8)], ['046434', '046435', '046436', '046438'])
        self.assertEqual((ws.cell(row=8, column=5).value, ws.cell(row=8, column=6).value), (6000, 280))
        r = self.client.get(reverse('fletorja_bllokut'), {'lloji': 'varrezat'})
        self.assertContains(r, 'Asnjë pagesë me bllok')

    def test_ndryshimi_i_pageses_ne_dy_monedha(self):
        self._paguaj(blloku='1394', nr_fatures='046440', data_pageses='2026-10-23', viti=2026, viti_deri=2026, shuma_hyrese='4300')
        p = PagesaAntaresia.objects.get()
        self.assertEqual(p.shuma_origjinale, '4.300 den')
        r = self.client.get(reverse('ndrysho_pagese_antaresia', args=[p.pk]))
        self.assertContains(r, 'Po ndryshoni pagesën')
        self.assertEqual(r.context['form'].initial['shuma_hyrese'], Decimal('4300'))
        r = self.client.post(reverse('ndrysho_pagese_antaresia', args=[p.pk]), {
            'blloku': '1394', 'nr_fatures': '046440', 'shtepia': self.sh.pk, 'viti': 2026, 'viti_deri': 2026,
            'data_pageses': '2026-10-23', 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5',
            'shuma_2': '1300', 'monedha_2': 'MKD'})
        self.assertRedirects(r, reverse('detaje_pagesa_antaresia', args=[p.pk]), fetch_redirect_response=False)
        p.refresh_from_db()
        self.assertEqual(PagesaAntaresia.objects.count(), 1)
        self.assertEqual((p.shuma_origjinale, p.shuma_mkd), ('50 € + 1.300 den', Decimal('4375')))
        self.assertIn('ishte 4.300 den (2026)', p.shenime)
        from . import raporti
        _, totali, _ = raporti.fletorja_e_bllokut('1394')
        self.assertEqual((totali.shumat['EUR'], totali.shumat['MKD']), (Decimal('50'), Decimal('1300')))
        # stafi jo-admin nuk mund ta ndryshojë
        staf = User.objects.create_user('staf', password='x')
        ProfilStafi.objects.create(user=staf, rol='STAF', mund_regjistrojë_pagesa=True)
        self.client.force_login(staf)
        self.client.post(reverse('ndrysho_pagese_antaresia', args=[p.pk]), {
            'blloku': '1394', 'nr_fatures': '046440', 'shtepia': self.sh.pk, 'viti': 2026, 'viti_deri': 2026,
            'data_pageses': '2026-10-23', 'shuma_hyrese': '1', 'monedha': 'EUR', 'kursi': '61.5'})
        p.refresh_from_db()
        self.assertEqual(p.shuma_origjinale, '50 € + 1.300 den')

    def test_euro_plus_denar_si_opsion_i_peste(self):
        r = self.client.get(reverse('shto_pagese_antaresia'))
        self.assertContains(r, 'value="EUR_MKD"')
        self.assertContains(r, 'Kursi blerës')
        # 3700 den + 150 € për 3 vite, me opsionin "Euro + Denar"
        r = self._paguaj(blloku='1395', nr_fatures='046467', viti=2024, viti_deri=2026, data_pageses='2026-11-12',
                         monedha='EUR_MKD', shuma_hyrese='150', shuma_2='3700', monedha_2='MKD', kursi='61')
        p = PagesaAntaresia.objects.get()
        self.assertEqual(r.status_code, 302)
        self.assertEqual((p.monedha, p.monedha_2, p.shuma_origjinale), ('EUR', 'MKD', '150 € + 3.700 den'))
        self.assertEqual(p.shuma_mkd, Decimal('12850'))    # 150 × 61 (kursi blerës) + 3700
        # forma e ndryshimit e hap me "Euro + Denar" të zgjedhur
        r = self.client.get(reverse('ndrysho_pagese_antaresia', args=[p.pk]))
        self.assertEqual(r.context['form'].initial['monedha'], 'EUR_MKD')
        # "Euro + Denar" pa denarë → gabim
        r = self._paguaj(blloku='1395', nr_fatures='046468', viti=2027, viti_deri=2027, monedha='EUR_MKD', shuma_hyrese='50')
        self.assertContains(r, 'Shkruani edhe denarët')
        self.assertEqual(PagesaAntaresia.objects.count(), 1)

    def test_fletorja_e_fondit_mujore(self):
        from datetime import date as d
        from .models import Harxhimi
        from . import fondi
        def dhurate(nr, data, shuma, monedha='EUR'):
            PagesaFondi.objects.create(blloku='1110', nr_fatures=nr, lloji='Fond Xhamie', emri_donatorit='Agim',
                                       mbiemri_donatorit='Gashi', shuma=Decimal(shuma) if monedha == 'EUR' else Decimal(shuma) / Decimal('61.5'),
                                       monedha=monedha, shuma_monedhe=Decimal(shuma), data_pageses=data, arktar=self.admin)
        dhurate('1', d(2026, 9, 5), '100')                 # shtator: gjendja e mbartur
        dhurate('2', d(2026, 10, 3), '200')
        dhurate('3', d(2026, 10, 9), '6150', 'MKD')         # 100 €
        Harxhimi.objects.create(nr_fatures='H1', lloji='Rrymë elektrike', burimi='FONDI', shuma_eur=Decimal('80'),
                                monedha='EUR', shuma_monedhe=Decimal('80'), viti=2026, data_pageses=d(2026, 10, 20), arktar=self.admin)
        Harxhimi.objects.create(nr_fatures='H2', lloji='Varrezat', burimi='VARREZAT', shuma_eur=Decimal('500'),
                                monedha='EUR', shuma_monedhe=Decimal('500'), viti=2026, data_pageses=d(2026, 10, 21), arktar=self.admin)
        m = fondi.muaji(2026, 10)
        self.assertEqual(m['fillimi'].eur, Decimal('100'))
        self.assertEqual((m['t_hyra'].nr, m['t_hyra'].shumat['EUR'], m['t_hyra'].shumat['MKD']), (2, Decimal('200'), Decimal('6150')))
        self.assertEqual((m['t_dalje'].nr, m['t_dalje'].eur), (1, Decimal('80')))          # harxhimi i varrezave nuk hyn
        self.assertEqual(m['bilanci'].shumat['EUR'], Decimal('120'))
        self.assertEqual(m['fundi'].shumat['EUR'], Decimal('220'))
        self.assertEqual(m['fundi'].shumat['MKD'], Decimal('6150'))
        v = fondi.viti_i_plote(2026)
        muajt = {m['emri']: m for m in v['muajt']}
        self.assertEqual(muajt['Shtator']['fundi'].eur, Decimal('100'))
        self.assertEqual(muajt['Gjithsej 9 muajt e parë (Jan–Sht)']['hyra'].eur, Decimal('100'))
        self.assertEqual(muajt['Gjithsej 6 muajt e parë (Jan–Qer)']['hyra'].nr, 0)
        self.assertEqual(v['fundi'].eur, Decimal('320'))
        r = self.client.get(reverse('fletorja_fondit'), {'viti': 2026, 'muaji': 10})
        self.assertContains(r, 'GJENDJA NË FUND TË MUAJIT')
        self.assertContains(r, 'Rrymë elektrike')
        self.assertNotContains(r, 'lloji=varrezat')   # fletorja e fondit nuk ka skeda për varrezat
        r = self.client.get(reverse('fletorja_fondit'), {'viti': 2026, 'muaji': 0})
        self.assertContains(r, 'GJITHSEJ 2026')
        for muaji in (10, 0):
            for formati, lloji in (('pdf', 'application/pdf'), ('excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')):
                r = self.client.get(reverse('fletorja_fondit'), {'viti': 2026, 'muaji': muaji, 'eksporto': formati})
                self.assertEqual(r['Content-Type'], lloji, (muaji, formati))

    def test_csv_borxhlinjte(self):
        from io import BytesIO
        from .importi_pdf import lexo_borxhlinjte_csv, celesi
        csv_ = 'emri;prindi;mbiemri;viti_nga;viti_deri\nAbduraman;Belul;Ademi;2016;2026\n'.encode('utf-8-sig')
        self.assertEqual(lexo_borxhlinjte_csv(BytesIO(csv_)), {celesi('Abduraman', 'Belul', 'Ademi'): 2016})


class ImportiExcelBackupTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def _excel(self, rreshtat):
        from io import BytesIO
        from openpyxl import Workbook
        from .backup import KOLONAT_SHTEPITE, shkruaj_shtepite, _fleta
        wb = Workbook()
        shkruaj_shtepite(_fleta(wb, 'Shtëpitë', KOLONAT_SHTEPITE, e_para=True), rreshtat)
        b = BytesIO()
        wb.save(b)
        b.seek(0)
        b.name = 'shtepite.xlsx'
        return b

    def test_importi_gjendja_dhe_borxhi(self):
        viti = timezone.now().year
        Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Gajur', emri_prindit='Shemsedin',
                               mbiemri_kryefamiljarit='Aliu', viti_fillimit_antaresise=viti)
        excel = self._excel([
            {'Nr.': '0001', 'Emri': 'Gajur', 'Emri i Prindit': 'Shemsedin', 'Mbiemri': 'Aliu', 'Paguar deri viti': viti},
            {'Nr.': '0002', 'Emri': 'Gajur', 'Emri i Prindit': 'Shemsedin', 'Mbiemri': 'Aliu', 'Paguar deri viti': viti},
            {'Nr.': '0003', 'Emri': 'Abduraman', 'Emri i Prindit': 'Belul', 'Mbiemri': 'Ademi', 'Borxh nga viti': 2016},
            {'Nr.': '', 'Emri': 'Agim', 'Emri i Prindit': '', 'Mbiemri': 'Rakipi', 'Borxh nga viti': viti},
        ])
        r = self.client.post(reverse('importo_shtepite'), {'burimi': 'excel', 'veprimi': 'importo', 'xlsx_shtepite': excel})
        rap = r.context['raporti_excel']
        self.assertEqual((rap['te_reja'], rap['perditesuara'], rap['paguar'], rap['borxh_shume_vite'],
                          rap['borxh_vetem_aktual']), (3, 1, 2, 1, 1))
        self.assertEqual(Shtepia.objects.filter(emri_kryefamiljarit='Gajur').count(), 2)

        lista = self.client.get(reverse('lista_shtepive') + '?borxhi=2')
        borxhliu = list(lista.context['shtepite'])
        self.assertEqual([sh.mbiemri_kryefamiljarit for sh in borxhliu], ['Ademi'])
        vite = viti - 2016 + 1
        self.assertEqual(borxhliu[0].nr_papaguara, vite)
        self.assertEqual(borxhliu[0].borxhi_minimal, Decimal('50') * (vite - 1) + Decimal('70'))

        detaje = self.client.get(reverse('detaje_shtepia', args=[borxhliu[0].pk]))
        self.assertEqual(detaje.context['nr_papaguara'], vite)

    def test_importi_me_gabime_nuk_ruan(self):
        excel = self._excel([{'Emri': 'A', 'Mbiemri': 'B', 'Borxh nga viti': 'abc'}])
        r = self.client.post(reverse('importo_shtepite'), {'burimi': 'excel', 'veprimi': 'importo', 'xlsx_shtepite': excel})
        self.assertTrue(r.context['raporti_excel']['gabime'])
        self.assertFalse(Shtepia.objects.exists())

    def test_backup_dhe_rikthimi(self):
        import tempfile, zipfile
        from pathlib import Path
        from django.core import management
        sh = Shtepia.objects.create(nr_shtepise='0007', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
                                    mbiemri_kryefamiljarit='Ademi', viti_fillimit_antaresise=2024)
        PagesaAntaresia.objects.create(blloku='1100', nr_fatures='046386', shtepia=sh, shuma_paguar=Decimal('70'),
                                       viti=2024, viti_deri=2026, data_pageses=date.today(), arktar=self.admin)
        r = self.client.get(reverse('backup') + '?shkarko=tani')
        self.assertEqual(r['Content-Type'], 'application/zip')
        with tempfile.TemporaryDirectory() as d:
            zip_rruga = Path(d) / 'b.zip'
            zip_rruga.write_bytes(r.content)
            self.assertEqual(len(zipfile.ZipFile(zip_rruga).namelist()), 3)
            PagesaAntaresia.objects.all().delete()
            Shtepia.objects.all().delete()
            with override_settings(BACKUP_DIR=d):
                management.call_command('rikthe_backup', str(zip_rruga), po=True, verbosity=0)
        p = PagesaAntaresia.objects.get()
        self.assertEqual((p.fatura_tekst, p.shtepia.emri_i_plote, p.arktar.username),
                         ('Bllok 1100 nr 046386', 'Muhamed Mesud Ademi', 'admin'))
        self.assertEqual(self.client.get(reverse('backup')).status_code, 302)  # sesioni u fshi me flush

    def test_backup_automatik_dhe_pastrimi(self):
        import tempfile
        from pathlib import Path
        from django.core import mail, management
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d):
            for emri in ['xhamia_2020-01-05_0300.zip', 'xhamia_2020-01-20_0300.zip', 'xhamia_2020-02-03_0300.zip']:
                (Path(d) / emri).write_bytes(b'x')
            management.call_command('backup_automatik', email=True, stdout=__import__('io').StringIO())
            mbetur = sorted(f.name for f in Path(d).glob('*.zip'))
        self.assertIn('xhamia_2020-01-05_0300.zip', mbetur)      # i pari i muajit mbahet
        self.assertNotIn('xhamia_2020-01-20_0300.zip', mbetur)   # i vjetër, jo i pari i muajit
        self.assertEqual(len(mbetur), 3)
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(mail.outbox[0].attachments)


class FilloNgaZeroTest(TestCase):
    def test_fshin_te_dhenat_por_ruan_stafin_dhe_konfigurimin(self):
        import tempfile
        from pathlib import Path
        from .models import ProfilShtepi
        admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=admin, rol='ADMIN')
        self.client.force_login(admin)
        KonfigurimiSistemit.objects.create(pk=1, sms_username='DC75HC', sms_password='p')
        sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Test', mbiemri_kryefamiljarit='T',
                                    viti_fillimit_antaresise=2026)
        PagesaAntaresia.objects.create(blloku='1', nr_fatures='1', shtepia=sh, shuma_paguar=Decimal('70'),
                                       viti=2026, data_pageses=date.today(), arktar=admin)
        u_shtepi = User.objects.create_user('sh0001', password='x')
        ProfilShtepi.objects.create(user=u_shtepi, shtepia=sh)

        url = reverse('fillo_nga_zero')
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d):
            self.assertContains(self.client.get(url), 'Shtëpi: 1')
            self.client.post(url, {'veprimi': 'hapi1'})
            kodi = self.client.session['fshirje_fillo_nga_zero_kod']
            self.client.post(url, {'veprimi': 'hapi2', 'kodi': kodi})
            r = self.client.post(url, {'veprimi': 'hapi3'})
            self.assertRedirects(r, reverse('importo_shtepite'))
            self.assertEqual(len(list(Path(d).glob('para-fshirjes_*.zip'))), 1)

        self.assertFalse(Shtepia.objects.exists())
        self.assertFalse(PagesaAntaresia.objects.exists())
        self.assertFalse(User.objects.filter(username='sh0001').exists())
        self.assertTrue(User.objects.filter(username='admin').exists())
        self.assertEqual(KonfigurimiSistemit.merr().sms_username, 'DC75HC')


@override_settings(SMS_GATEWAY_USER='u', SMS_GATEWAY_PASSWORD='p', SMS_PRIT_SEKONDA=0)
class SmsNjeNeKoheTest(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=admin, rol='ADMIN')
        self.client.force_login(admin)
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B',
                                         viti_fillimit_antaresise=2026, nr_telefoni_kryesor='070123456')
        self.p1 = PagesaAntaresia.objects.create(blloku='1', nr_fatures='1', shtepia=self.sh, shuma_paguar=Decimal('70'),
                                                 viti=2026, data_pageses=date.today(), arktar=admin)
        self.p2 = PagesaAntaresia.objects.create(blloku='1', nr_fatures='2', shtepia=self.sh, shuma_paguar=Decimal('70'),
                                                 viti=2025, data_pageses=date.today(), arktar=admin)

    @mock.patch('xhamia.sms.requests.delete')
    @mock.patch('xhamia.sms.requests.get')
    @mock.patch('xhamia.sms.requests.post')
    def test_sms_i_ri_pret_pergjigjen_e_te_mëparshmit(self, post, get, delete):
        post.return_value = _pergjigje({'id': 'a', 'state': 'Pending'})
        get.return_value = _pergjigje({'id': 'a', 'state': 'Pending'})
        self.client.post(reverse('dergo_sms_antaresia', args=[self.p1.pk]))
        body = post.call_args.kwargs['json']
        self.assertEqual((body['ttl'], body['priority']), (120, 100))

        # 30 klikime te një pagesë tjetër, ndërsa i pari pret ende → asnjë SMS i ri
        for _ in range(30):
            r = self.client.post(reverse('dergo_sms_antaresia', args=[self.p2.pk]), follow=True)
        self.assertEqual(post.call_count, 1)
        self.assertContains(r, 'ende pret përgjigje')

        # Pas 2 minutash pa përgjigje: i pari anulohet dhe lejohet SMS i ri
        MesazhSMS.objects.update(data_dergimit=timezone.now() - timezone.timedelta(minutes=3))
        self.client.post(reverse('dergo_sms_antaresia', args=[self.p2.pk]))
        self.assertEqual(delete.call_count, 1)
        self.assertEqual(post.call_count, 2)
        i_pari = MesazhSMS.objects.order_by('data_dergimit').first()
        self.assertEqual(i_pari.statusi, 'DESHTOI')
        self.assertIn('Anuluar', i_pari.gabimi)

    @mock.patch('xhamia.sms.requests.get')
    @mock.patch('xhamia.sms.requests.post')
    def test_ridergimi_kerkon_konfirmim(self, post, get):
        post.return_value = _pergjigje({'id': 'a', 'state': 'Sent'})
        url = reverse('dergo_sms_antaresia', args=[self.p1.pk])
        r = self.client.post(url, follow=True)
        self.assertContains(r, 'SMS-i u dërgua')
        r = self.client.post(url)
        self.assertTemplateUsed(r, 'sms/konfirmo_ridergim.html')
        self.assertEqual(post.call_count, 1)
        self.client.post(url, {'ridergo': 'po'})
        self.assertEqual(post.call_count, 2)

    @mock.patch('xhamia.sms.time', create=True)
    @mock.patch('xhamia.sms.requests.get')
    @mock.patch('xhamia.sms.requests.post')
    def test_pret_pergjigjen_e_telefonit(self, post, get, _):
        from . import sms as sms_modul
        post.return_value = _pergjigje({'id': 'a', 'state': 'Pending'})
        get.return_value = _pergjigje({'id': 'a', 'state': 'Sent'})
        m = sms_modul.dergo_sms('070123456', 't', 'KONFIRMIM', None, ttl=120)
        with mock.patch('time.sleep'):
            sms_modul.prit_pergjigjen(m, sekonda=10)
        self.assertEqual(m.statusi, 'DERGUAR')


class FondiShtepiaKerkimiMonedhatTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(
            nr_shtepise='0589', emri_kryefamiljarit='Jusuf', emri_prindit='Nuri', mbiemri_kryefamiljarit='Jashari',
            viti_fillimit_antaresise=2026, nr_telefoni_kryesor='070111222',
            kontakt_sporadik_emri='Florijan Jashari', kontakt_sporadik_telefoni='070333444',
        )
        Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', emri_prindit='Bexhet',
                               mbiemri_kryefamiljarit='Asipi', viti_fillimit_antaresise=2026)

    def test_kerkimi_gjen_me_pjese_emri_prindi_dhe_kontakt_sporadik(self):
        for q in ['nuri', 'jusu', 'flor', 'JASH flor', '0589', '333444', 'jashari nuri']:
            r = self.client.get(reverse('lista_shtepive') + f'?kerkimi={q}&statusi=te_gjitha')
            self.assertEqual([sh.nr_shtepise for sh in r.context['shtepite']], ['0589'], q)
        r = self.client.get(reverse('lista_shtepive') + '?kerkimi=xyz&statusi=te_gjitha')
        self.assertEqual(list(r.context['shtepite']), [])

    def test_pagesa_e_fondit_lidhet_me_shtepine(self):
        forma = self.client.get(reverse('shto_pagese_fondi') + f'?shtepi={self.sh.pk}')
        self.assertEqual(forma.context['form'].initial['nr_telefoni'], '070111222')
        self.assertContains(forma, 'data-sp-emri="Florijan Jashari"')
        self.assertContains(forma, 'Jusuf Nuri Jashari — #0589 · Florijan Jashari')   # emri i pari (ABC)
        r = self.client.post(reverse('shto_pagese_fondi'), {
            'blloku': '1100', 'nr_fatures': '000001', 'shtepia': self.sh.pk, 'lloji': 'Fond Xhamie',
            'emri_donatorit': 'Florijan', 'mbiemri_donatorit': 'Jashari', 'nr_telefoni': '070333444',
            'data_pageses': '2026-10-26', 'arsyeja': 'Rryma', 'shuma_hyrese': '100', 'monedha': 'EUR', 'kursi': '61.5',
        })
        self.assertEqual(r.status_code, 302)
        detaje = self.client.get(reverse('detaje_shtepia', args=[self.sh.pk]))
        self.assertContains(detaje, 'Florijan Jashari')
        self.assertContains(detaje, 'Rryma')
        fondi = self.client.get(reverse('lista_pagesa_fondi') + '?viti=2026&kerkimi=nuri')
        self.assertEqual(len(fondi.context['pagesat']), 1)

    def test_totalet_sipas_monedhes(self):
        from .models import PagesaFondi, formato_shumen, totalet_sipas_monedhes
        for nr, (shuma, monedha) in enumerate([('1380', 'EUR'), ('75000', 'MKD'), ('200', 'CHF')], 1):
            self.client.post(reverse('shto_pagese_fondi'), {
                'blloku': '1', 'nr_fatures': str(nr), 'lloji': 'Fond Xhamie', 'emri_donatorit': 'A',
                'mbiemri_donatorit': 'B', 'data_pageses': f'{timezone.now().year}-01-0{nr}',
                'shuma_hyrese': shuma, 'monedha': monedha, 'kursi': '',
            })
        tot = totalet_sipas_monedhes(PagesaFondi.objects.all())
        self.assertEqual((tot['EUR'], tot['MKD'], tot['CHF'], tot['USD']),
                         (Decimal('1380'), Decimal('75000'), Decimal('200'), Decimal('0')))
        from . import analiza
        hyrjet = analiza.faktet_fondi()['hyrjet']   # dashboardi (JS) i mbledh sipas monedhës: "75.000 den · 1.380 € · 200 CHF"
        totalet = {}
        for h in hyrjet:
            totalet[h[6]] = totalet.get(h[6], 0) + h[7]
        self.assertEqual({k: v for k, v in totalet.items() if v}, {'MKD': 75000.0, 'EUR': 1380.0, 'CHF': 200.0})
        self.assertEqual(formato_shumen(Decimal('69.92'), 'EUR'), '69,92 €')


class LetratPaguesiTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        viti = timezone.now().year
        self.inis = Shtepia.objects.create(nr_shtepise='0499', emri_kryefamiljarit='Inis', emri_prindit='',
                                           mbiemri_kryefamiljarit='Arifi', viti_fillimit_antaresise=2014,
                                           email='inis@example.com')
        Shtepia.objects.create(nr_shtepise='0500', emri_kryefamiljarit='Pa', mbiemri_kryefamiljarit='Borxh',
                               viti_fillimit_antaresise=viti, paguar_deri_viti=viti)
        Shtepia.objects.create(nr_shtepise='0501', emri_kryefamiljarit='Vetem', mbiemri_kryefamiljarit='Sivjet',
                               viti_fillimit_antaresise=viti)

    def test_periudha(self):
        from .letrat import periudha_tekst
        self.assertEqual(periudha_tekst(list(range(2014, 2026))), 'Prej 2014 deri 2025 = 12 vite')
        self.assertEqual(periudha_tekst([2025]), 'Për vitin 2025 = 1 vit')
        self.assertEqual(periudha_tekst([2019, 2021, 2022]), 'Për vitet 2019, 2021–2022 = 3 vite')

    def test_faqja_pdf_dhe_email(self):
        from django.core import mail
        viti = timezone.now().year
        r = self.client.get(reverse('letrat_borxh') + f'?viti_deri={viti - 1}')
        self.assertEqual([l['emri'] for l in r.context['letrat']], ['Inis Arifi'])
        self.assertEqual(r.context['letrat'][0]['periudha'], f'Prej 2014 deri {viti - 1} = {viti - 2014} vite')

        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'pdf', 'viti_deri': viti, 'min_vite': 1})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        from io import BytesIO
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(BytesIO(r.content)).pages), 2)   # Inis + "Vetem Sivjet"

        r = self.client.get(reverse('letrat_borxh') + f'?shtepi={self.inis.pk}&shkarko=pdf')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertIn('Inis Arifi', PdfReader(BytesIO(r.content)).pages[0].extract_text().replace('INIS ARIFI', 'Inis Arifi'))

        self.client.post(reverse('letrat_borxh'), {'veprimi': 'email', 'viti_deri': viti, 'min_vite': 2,
                                                   'afati': '31/01/2027'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['inis@example.com'])
        self.assertIn('Afati i pagesës deri më 31/01/2027', mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].attachments[0][2], 'application/pdf')

    def test_vetem_me_keto_vite(self):
        """Zgjedhja e saktë: vetëm 1 vit borxh, ose p.sh. 2 + 3 + 4 — jo 'së paku'."""
        viti = timezone.now().year
        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'shfaq', 'viti_deri': viti, 'vite': ['1']})
        self.assertEqual([l['emri'] for l in r.context['letrat']], ['Vetem Sivjet'])
        self.assertIn((1, '1', 1, True), r.context['kutite_viteve'])
        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'shfaq', 'viti_deri': viti, 'vite': ['10']})
        self.assertEqual([l['emri'] for l in r.context['letrat']], ['Inis Arifi'])     # 10+ vite
        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'word', 'viti_deri': viti, 'vite': ['2', '3']})
        self.assertEqual(r.status_code, 302)    # askush me 2 ose 3 vite
        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'word', 'viti_deri': viti, 'vite': ['1', '10']})
        self.assertIn('vetem_1-10', r['Content-Disposition'])

    def test_paguar_nga(self):
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '046390', 'shtepia': self.inis.pk, 'paguesi': 'Florijan Jashari',
            'viti': 2014, 'viti_deri': 2014, 'data_pageses': '2026-10-27', 'shuma_hyrese': '50',
            'monedha': 'EUR', 'kursi': '61.5',
        })
        self.assertEqual(r.status_code, 302)
        p = PagesaAntaresia.objects.get()
        self.assertEqual(p.paguesi, 'Florijan Jashari')
        self.assertContains(self.client.get(reverse('detaje_pagesa_antaresia', args=[p.pk])), 'Florijan Jashari')
        lista = self.client.get(reverse('lista_pagesa_antaresia') + '?viti=2014&kerkimi=flor')
        self.assertEqual(len(lista.context['pagesat']), 1)


class MonitoruesEmailStafiTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('arketari', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.imami = User.objects.create_user('imami', password='x')
        ProfilStafi.objects.create(user=self.imami, rol='MONITORUES', mund_regjistrojë_pagesa=True)
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
                                         mbiemri_kryefamiljarit='Ademi', viti_fillimit_antaresise=2024)
        self.p = PagesaAntaresia.objects.create(blloku='1100', nr_fatures='046386', shtepia=self.sh,
                                                shuma_paguar=Decimal('70'), viti=2024, viti_deri=2026,
                                                data_pageses=date.today(), arktar=self.admin)

    def test_monitoruesi_sheh_por_nuk_ndryshon(self):
        self.client.force_login(self.imami)
        for url in [reverse('dashboard'), reverse('dashboard_fondi'), reverse('dashboard_varrezat'),
                    reverse('dashboard_buxheti'), reverse('lista_harxhimeve'), reverse('puna_antaresia'),
                    reverse('puna_hyrese'), reverse('puna_dalese'), reverse('lista_pagesa_fondi'),
                    reverse('lista_pagesa_varrezave'), reverse('fatura_antaresia_pdf', args=[self.p.pk]),
                    reverse('lista_shtepive'), reverse('detaje_shtepia', args=[self.sh.pk]),
                    reverse('lista_pagesa_antaresia'), reverse('detaje_pagesa_antaresia', args=[self.p.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # faqet jashtë listës (fletoret, blloqet, SMS, letrat, administrata) nuk hapen
        self.assertEqual(self.client.get(reverse('blloqet')).status_code, 200)        # blloqet: vetëm shikim
        for url in [reverse('regjistri'), reverse('letrat_borxh'), reverse('borxhlinjte_sms'), reverse('historiku_sms'),
                    reverse('lista_stafit'), reverse('puna_fletorja'), reverse('shto_pagese_antaresia')]:
            r = self.client.get(url)
            self.assertRedirects(r, reverse('puna_antaresia'), fetch_redirect_response=False, msg_prefix=url)
        menyja = self.client.get(reverse('puna_antaresia'))
        self.assertContains(menyja, 'Blloqet në dorë')
        self.assertNotContains(menyja, 'Letrat për borxh')
        self.assertContains(menyja, 'Pagesat dalëse')
        self.assertContains(menyja, 'Buxheti')
        faqja = self.client.get(reverse('detaje_pagesa_antaresia', args=[self.p.pk]))
        self.assertNotContains(faqja, 'Dërgo SMS')
        self.assertNotContains(faqja, '>Fshi<')

        # asgjë nuk ndryshon
        self.client.post(reverse('shto_pagese_antaresia'), {'blloku': '1', 'nr_fatures': '2', 'shtepia': self.sh.pk,
                                                           'viti': 2023, 'data_pageses': '2026-10-27',
                                                           'shuma_hyrese': '50', 'monedha': 'EUR'})
        self.client.post(reverse('fshi_shtepi', args=[self.sh.pk]), {'veprimi': 'hapi1'})
        self.client.post(reverse('edito_shtepi', args=[self.sh.pk]), {'emri_kryefamiljarit': 'X'})
        self.client.post(reverse('letrat_borxh'), {'veprimi': 'email'})
        self.assertEqual(PagesaAntaresia.objects.count(), 1)
        self.sh.refresh_from_db()
        self.assertEqual((self.sh.emri_kryefamiljarit, self.sh.është_aktiv), ('Muhamed', True))
        for url in [reverse('backup'), reverse('konfigurimi_sistemit'), reverse('importo_shtepite'),
                    reverse('shto_harxhim'), reverse('fillo_nga_zero')]:
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_stafi_njoftohet_automatikisht_paguesi_me_buton(self):
        from django.core import mail
        self.admin.email = 'arketari@example.com'
        self.admin.save()
        self.client.force_login(self.admin)
        # pa email te paguesi: s'ka buton email
        self.assertNotContains(self.client.get(reverse('detaje_pagesa_antaresia', args=[self.p.pk])), 'Dërgo Email')
        # regjistrimi i pagesës → email automatik vetëm te emailat zyrtarë (jo te emaili personal i stafit)
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '046387', 'shtepia': self.sh.pk, 'viti': 2027, 'viti_deri': 2027,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '70', 'monedha': 'EUR'}, follow=True)
        self.assertContains(r, 'stafi u njoftua me email')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(sorted(mail.outbox[0].to), sorted(settings.EMAILET_ZYRTARE))
        self.assertEqual(mail.outbox[0].subject, 'Muhamed Mesud Ademi — Bl 1100 Nr 046387 — Antarësia 2027 — Xhamia Pirok')
        # butoni i dërgon vetëm paguesit
        self.sh.email = 'familja@example.com'
        self.sh.save()
        self.assertContains(self.client.get(reverse('detaje_pagesa_antaresia', args=[self.p.pk])), 'Dërgo Email te paguesi')
        self.client.post(reverse('dergo_email_antaresia', args=[self.p.pk]))
        self.assertEqual(mail.outbox[1].to, ['familja@example.com'])


@override_settings(SMS_GATEWAY_USER='u', SMS_GATEWAY_PASSWORD='p', SMS_PRIT_SEKONDA=0)
class HyrjaLlogaritePortaliTest(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.admin = User.objects.create_user('arketari', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.sh = Shtepia.objects.create(nr_shtepise='0254', emri_kryefamiljarit='Muhamed', emri_prindit='Mesud',
                                         mbiemri_kryefamiljarit='Ademi', viti_fillimit_antaresise=2026,
                                         nr_telefoni_kryesor='070123456')

    def test_stafi_krijohet_dhe_hyn_pa_dallim_shkronjash(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse('shto_staf'), {
            'first_name': 'Imami', 'last_name': 'Xhamise', 'email': 'imami.xhamispirok@gmail.com',
            'username': ' Imami ', 'password': 'Imami1977$', 'rol': 'MONITORUES', 'nr_telefoni': '', 'pozita': 'Imam',
        })
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        r = self.client.post(reverse('login'), {'username': 'IMAMI', 'password': 'Imami1977$'})
        self.assertRedirects(r, reverse('dashboard'))
        self.assertNotContains(self.client.get(reverse('dashboard')), 'vetëm shikim')

    def test_stafi_pa_fjalekalim_nuk_krijohet(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse('shto_staf'), {
            'first_name': 'K', 'last_name': 'K', 'email': 'k@example.com', 'username': 'kryetari',
            'password': '', 'rol': 'MONITORUES',
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username='kryetari').exists())

    def test_llogaria_e_shtepise_123456_rivendosja_dhe_ndryshimi(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('shto_llogari_shtepi', args=[self.sh.pk]))
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.llogaria.user.username, 'sh0254')
        self.assertTrue(self.sh.llogaria.fjalekalimi_fillestar)
        self.client.logout()
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'sh0254', 'password': '123456'}),
                             reverse('portali_shtepi'))
        self.assertContains(self.client.get(reverse('portali_shtepi')), 'fjalëkalimin fillestar')
        self.client.post(reverse('ndrysho_fjalekalim_shtepi'), {'fjalëkalim_vjetër': '123456',
                                                                'fjalëkalim_ri': 'ime1234', 'konfirmimi': 'ime1234'})
        self.sh.llogaria.refresh_from_db()
        self.assertFalse(self.sh.llogaria.fjalekalimi_fillestar)
        self.assertNotContains(self.client.get(reverse('portali_shtepi')), 'fjalëkalimin fillestar')
        # arkëtari e rivendos në 123456
        self.client.force_login(self.admin)
        self.client.post(reverse('shto_llogari_shtepi', args=[self.sh.pk]))
        self.client.logout()
        self.assertTrue(self.client.login(username='sh0254', password='123456'))

    def test_llogaria_e_shtepise_sheh_vetem_portalin_e_vet(self):
        from .llogarite import siguro_llogarine
        tjetra = Shtepia.objects.create(nr_shtepise='0300', emri_kryefamiljarit='Afrim', emri_prindit='Hashim',
                                        mbiemri_kryefamiljarit='Elezi', viti_fillimit_antaresise=2026)
        ime = PagesaAntaresia.objects.create(blloku='1100', nr_fatures='000001', shtepia=self.sh,
                                             shuma_paguar=Decimal('70'), viti=2026, data_pageses=date.today(),
                                             arktar=self.admin)
        e_huaj = PagesaAntaresia.objects.create(blloku='1100', nr_fatures='000002', shtepia=tjetra,
                                                shuma_paguar=Decimal('70'), viti=2026, data_pageses=date.today(),
                                                arktar=self.admin)
        PagesaVarrezave.objects.create(blloku='2200', nr_fatures='000003', shtepia=self.sh,
                                       shuma_paguar=Decimal('20'), viti=2026, data_pageses=date.today(),
                                       arktar=self.admin)
        fondi = PagesaFondi.objects.create(blloku='3300', nr_fatures='000004', shtepia=self.sh,
                                           emri_donatorit='Florijan', mbiemri_donatorit='Ademi',
                                           shuma=Decimal('100'), data_pageses=date.today(),
                                           arktar=self.admin)
        siguro_llogarine(self.sh)
        self.assertRedirects(self.client.post(reverse('login'), {'username': 'sh0254', 'password': '123456'}),
                             reverse('portali_shtepi'))
        # sesioni i ruajtur: hyrja e dytë / çdo faqe e stafit → portali
        for url in [reverse('login'), reverse('dashboard'), reverse('lista_shtepive'),
                    reverse('detaje_shtepia', args=[tjetra.pk]), reverse('lista_pagesa_antaresia'),
                    reverse('lista_pagesa_fondi'), reverse('lista_pagesa_varrezave'), reverse('shto_pagese_fondi'),
                    reverse('detaje_pagesa_antaresia', args=[e_huaj.pk])]:
            self.assertRedirects(self.client.get(url), reverse('portali_shtepi'), msg_prefix=url,
                                 fetch_redirect_response=False)
        # faturat: vetëm të shtëpisë së vet
        self.assertEqual(self.client.get(reverse('fatura_antaresia_pdf', args=[ime.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('fatura_fondi_pdf', args=[fondi.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('fatura_antaresia_pdf', args=[e_huaj.pk])).status_code, 404)
        # portali: antarësia, varrezat dhe donacionet e fondit
        r = self.client.get(reverse('portali_shtepi'))
        self.assertContains(r, 'Bllok 2200 nr 000003')
        self.assertContains(r, 'Florijan Ademi')
        self.assertContains(r, 'Donacionet për Fondin')
        self.assertNotContains(r, 'Afrim')
        # stafi vazhdon normalisht
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('lista_shtepive')).status_code, 200)

    @mock.patch('xhamia.sms.requests.post')
    def test_sms_dhe_emaili_kane_te_dhenat_e_portalit(self, post):
        from django.core import mail
        post.return_value = _pergjigje({'id': 'a', 'state': 'Sent'})
        self.sh.email = 'familja@example.com'
        self.sh.save()
        p = PagesaAntaresia.objects.create(blloku='1100', nr_fatures='046386', shtepia=self.sh,
                                           shuma_paguar=Decimal('70'), viti=2026, data_pageses=date.today(),
                                           arktar=self.admin)
        self.client.force_login(self.admin)
        self.client.post(reverse('dergo_sms_antaresia', args=[p.pk]))
        teksti = post.call_args.kwargs['json']['textMessage']['text']
        self.assertIn('xhamiapirok.pythonanywhere.com perdoruesi sh0254 fjalekalimi 123456', teksti)
        self.client.post(reverse('dergo_email_antaresia', args=[p.pk]))
        self.assertIn('sh0254', mail.outbox[0].body)
        self.assertIn('123456', mail.outbox[0].body)

    @mock.patch('xhamia.sms.requests.post')
    def test_harruar_fjalekalimin_me_sms(self, post):
        post.return_value = _pergjigje({'id': 'a', 'state': 'Pending'})
        self.assertContains(self.client.get(reverse('login')), 'Kam harruar fjalëkalimin')
        self.client.post(reverse('harruar_fjalekalimin'), {'shtepia': 'sh0254'})
        teksti = post.call_args.kwargs['json']['textMessage']['text']
        kodi = teksti.split('eshte ')[1].split(' ')[0]
        self.assertEqual(len(kodi), 6)
        self.assertTrue(self.client.login(username='sh0254', password=kodi))
        # brenda 15 minutave: pa SMS të dytë
        self.client.post(reverse('harruar_fjalekalimin'), {'shtepia': '254'})
        self.assertEqual(post.call_count, 1)
        # shtëpi pa telefon / e panjohur: asnjë SMS, i njëjti mesazh
        r = self.client.post(reverse('harruar_fjalekalimin'), {'shtepia': '9999'}, follow=True)
        self.assertContains(r, 'kontaktoni arkëtarin')
        self.assertEqual(post.call_count, 1)


class HarxhimetMonedhaTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_harxhim_ne_denar_me_lloj_te_lire(self):
        from .models import Harxhimi
        forma = self.client.get(reverse('shto_harxhim'))
        self.assertContains(forma, '<datalist id="llojet">')
        self.assertNotContains(forma, 'Antarësia (e vjetër)')    # antarësia nuk ka harxhime
        yy = timezone.localdate().year % 100
        r = self.client.post(reverse('shto_harxhim'), {
            'nr_fatures': f'1/{yy}', 'marresi': 'Mjeshtri', 'qyteti': 'Tetovë',
            'lloji': 'Riparimi i çatisë', 'burimi': 'FONDI', 'data_pageses': '2026-10-28',
            'pershkrimi': 'Mjeshtri', 'shuma_hyrese': '12300', 'monedha': 'MKD', 'kursi': '61.5',
        })
        self.assertEqual(r.status_code, 302)
        h = Harxhimi.objects.get()
        self.assertEqual((h.lloji, h.monedha, h.shuma_origjinale, h.shuma_eur, h.viti),
                         ('Riparimi i çatisë', 'MKD', '12.300 den', Decimal('200.00'), 2026))
        self.assertEqual(h.fatura_tekst, f'1/{yy}')
        self.assertContains(self.client.get(reverse('detaje_harxhimi', args=[h.pk])), f'1/{yy}')
        self.assertEqual(self.client.get(reverse('shto_harxhim')).context['form'].initial['nr_fatures'], f'2/{yy}')
        dyfish = self.client.post(reverse('shto_harxhim'), {
            'nr_fatures': f'1/{yy}', 'marresi': 'X', 'lloji': 'X', 'burimi': 'FONDI',
            'data_pageses': '2026-10-28', 'shuma_hyrese': '1', 'monedha': 'EUR', 'kursi': '61.5',
        })
        self.assertContains(dyfish, 'regjistruar tashmë')
        self.client.post(reverse('shto_harxhim'), {
            'nr_fatures': f'2/{yy}', 'marresi': 'EVN Maqedoni',
            'lloji': 'Rrymë elektrike', 'burimi': 'VARREZAT', 'data_pageses': '2026-10-28',
            'shuma_hyrese': '50', 'monedha': 'CHF', 'kursi': '66',
        })
        lista = self.client.get(reverse('lista_harxhimeve') + '?viti=2026')
        self.assertContains(lista, '12.300 den · 50 CHF')
        self.assertContains(lista, 'Riparimi i çatisë')
        self.assertEqual(len(self.client.get(reverse('lista_harxhimeve') + '?viti=2026&burimi=VARREZAT').context['harxhimet']), 1)
        self.assertEqual(self.client.get(reverse('dashboard_buxheti') + '?viti=2026').status_code, 200)
        self.assertNotContains(self.client.get(reverse('dashboard')), 'Harxhimet e Fundit')

    def test_regjistri_9_muaj(self):
        from . import raporti
        self.assertEqual(raporti.muajt_e_periudhes('n9'), (1, 9))
        r = self.client.get(reverse('regjistri') + '?lloji=antaresia&viti=2026&periudha=n9')
        self.assertContains(r, '9 muajt e parë')


class DuplikatetNumratTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        mk = lambda nr, prindi, tel='': Shtepia.objects.create(
            nr_shtepise=nr, emri_kryefamiljarit='Gajur', emri_prindit=prindi, mbiemri_kryefamiljarit='Aliu',
            viti_fillimit_antaresise=2026, nr_telefoni_kryesor=tel)
        self.origj = mk('0373', 'Shemsedin')
        self.dup = mk('0377', 'Shemsedin', '070999888')
        self.pa_prind = mk('0400', '')
        Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B',
                               viti_fillimit_antaresise=2026)

    def test_gjen_duplikatet(self):
        r = self.client.get(reverse('duplikatet_shtepive'))
        self.assertEqual([[s.nr_shtepise for s in g] for g in r.context['te_njejta']], [['0373', '0377']])
        self.assertEqual([[s.nr_shtepise for s in g] for g in r.context['te_ngjashme']], [['0373', '0377', '0400']])

    def test_fshirja_kalon_pagesat_dhe_numri_ripercdoret(self):
        import tempfile
        from .models import gjenero_nr_shtepi, ProfilShtepi
        PagesaAntaresia.objects.create(blloku='1', nr_fatures='1', shtepia=self.dup, shuma_paguar=Decimal('70'),
                                       viti=2026, data_pageses=date.today(), arktar=self.admin)
        u = User.objects.create_user('sh0377', password='x')
        ProfilShtepi.objects.create(user=u, shtepia=self.dup)
        url = reverse('fshi_perfundimisht_shtepi', args=[self.dup.pk])
        faqja = self.client.get(url + f'?mbetet={self.origj.pk}')
        self.assertContains(faqja, 'Pagesa antarësie: <strong>1</strong>')
        self.assertContains(faqja, f'value="{self.origj.pk}" selected')
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d):
            # pa shtëpi ku të kalohen pagesat → refuzohet
            self.client.post(url, {'konfirmo': '0377'})
            self.assertTrue(Shtepia.objects.filter(pk=self.dup.pk).exists())
            # konfirmim i gabuar → refuzohet
            self.client.post(url, {'konfirmo': '0373', 'mbetet': self.origj.pk})
            self.assertTrue(Shtepia.objects.filter(pk=self.dup.pk).exists())
            r = self.client.post(url, {'konfirmo': '0377', 'mbetet': self.origj.pk})
            self.assertRedirects(r, reverse('detaje_shtepia', args=[self.origj.pk]))
        self.assertFalse(Shtepia.objects.filter(pk=self.dup.pk).exists())
        self.assertFalse(User.objects.filter(username='sh0377').exists())
        self.assertEqual(PagesaAntaresia.objects.get().shtepia, self.origj)
        self.origj.refresh_from_db()
        self.assertEqual(self.origj.nr_telefoni_kryesor, '070999888')
        # numri i parë i lirë është 0002 (0001 i zënë); pas fshirjes së 0001 do të ishte 0001
        self.assertEqual(gjenero_nr_shtepi(), '0002')
        Shtepia.objects.filter(nr_shtepise='0001').delete()
        self.assertEqual(gjenero_nr_shtepi(), '0001')


class PunaEPerditshmeTest(TestCase):
    """Faqet si te Masjid Manager: Antarësia me ⊕, Pagesat hyrëse/dalëse, Llojet e pagesave."""

    def setUp(self):
        from .models import LlojiPageses
        self.LlojiPageses = LlojiPageses
        self.admin = User.objects.create_user('arketari', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(nr_shtepise='0300', emri_kryefamiljarit='Afrim', emri_prindit='Hashim',
                                         mbiemri_kryefamiljarit='Elezi', viti_fillimit_antaresise=2025)

    def test_faqet_hapen_dhe_shtepia_pa_paguar_eshte_e_kuqe(self):
        for emri in ('puna_antaresia', 'puna_hyrese', 'puna_dalese', 'puna_llojet'):
            self.assertEqual(self.client.get(reverse(emri)).status_code, 200, emri)
        r = self.client.get(reverse('puna_antaresia'))
        self.assertContains(r, 'data-statusi="papaguar" class="pa-paguar"')
        self.assertContains(r, 'Afrim')
        self.assertContains(r, f'data-hap="{self.sh.pk}"')   # + → dritarja me veprimet
        for butoni in ('Edito shtëpinë', 'Paguaj antarësinë', 'Donacion për Fondin', 'Paguaj varrezat'):
            self.assertContains(r, butoni)
        self.assertContains(r, '<td class="puna-gjendja me-borxh">2024</td>')   # viti i fundit i paguar, me të kuqe

    def test_pagesa_nga_lista_kthehet_te_lista(self):
        lista = reverse('puna_antaresia') + '?viti=2026&aktive=1&q=afrim'
        # + hap formën me shtëpinë, vitet e papaguara dhe lidhjet për varrezat/fondin
        r = self.client.get(reverse('shto_pagese_antaresia'), {'shtepi': self.sh.pk, 'next': lista})
        self.assertEqual(r.context['form'].initial['shtepia'], self.sh)
        self.assertEqual((r.context['form'].initial['viti'], r.context['form'].initial['viti_deri']), (2025, timezone.now().year))
        self.assertContains(r, 'name="next"')
        self.assertContains(r, '⚰️ Varrezat')
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '000001', 'shtepia': self.sh.pk, 'viti': 2025, 'viti_deri': timezone.now().year,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '7300', 'monedha': 'MKD', 'kursi': '61.5', 'next': lista})
        self.assertRedirects(r, lista, fetch_redirect_response=False)
        r = self.client.get(lista)
        self.assertContains(r, 'U regjistrua: <strong>Bllok 1100 nr 000001')
        self.assertContains(r, PagesaAntaresia.objects.get().get_absolute_url())
        self.assertContains(r, f'<td class="puna-gjendja">{timezone.now().year}</td>')
        self.assertNotContains(self.client.get(lista), 'U regjistrua:')   # njoftimi del vetëm një herë
        # e njëjta faturë → gabim, jo pagesë e dytë
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '000001', 'shtepia': self.sh.pk, 'viti': 2030,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '70', 'monedha': 'EUR', 'kursi': '61.5', 'next': lista})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PagesaAntaresia.objects.count(), 1)
        # F → Fondi me paguesin nga shtëpia, kthehet te lista
        r = self.client.get(reverse('shto_pagese_fondi'), {'shtepi': self.sh.pk, 'next': lista})
        self.assertEqual(r.context['form'].initial['emri_donatorit'], 'Afrim')
        r = self.client.post(reverse('shto_pagese_fondi'), {
            'blloku': '2000', 'nr_fatures': '000010', 'lloji': 'Kurbana', 'shtepia': self.sh.pk,
            'emri_donatorit': 'Afrim', 'mbiemri_donatorit': 'Elezi', 'data_pageses': date.today().isoformat(),
            'shuma_hyrese': '100', 'monedha': 'EUR', 'kursi': '61.5', 'arsyeja': 'kurbani i bajramit', 'next': lista})
        self.assertRedirects(r, lista, fetch_redirect_response=False)
        fondi = PagesaFondi.objects.get()
        self.assertEqual((fondi.lloji, fondi.emri_donatorit, fondi.shtepia), ('Kurbana', 'Afrim', self.sh))
        # Pagesat hyrëse: të dyja, filtri sipas llojit dhe totali në den (€)
        r = self.client.get(reverse('puna_hyrese'))
        self.assertContains(r, 'Antarësia 2025')
        self.assertContains(r, 'Bllok 2000 nr 000010')
        self.assertContains(r, '13.450 den')
        r = self.client.get(reverse('puna_hyrese'), {'per': 'Kurbana'})
        self.assertNotContains(r, 'Antarësia 2025')

    def test_shtepia_si_qender_pune(self):
        from urllib.parse import quote
        lista = reverse('puna_antaresia') + '?viti=2026&aktive=1&q=afrim'
        shtepia = reverse('detaje_shtepia', args=[self.sh.pk]) + '?next=' + quote(lista, safe='')
        r = self.client.get(shtepia)
        self.assertContains(r, '← Kthehu te lista')
        self.assertContains(r, f'href="{lista}"'.replace('&', '&amp;'))
        kthimi = quote(shtepia, safe='/')
        for veprimi in ('edito_shtepi', 'shto_pagese_antaresia', 'shto_pagese_fondi', 'shto_pagese_varrezat'):
            self.assertContains(r, f'next={kthimi}', msg_prefix=veprimi)
        # pagesa e antarësisë → kthehet te shtëpia me njoftimin; prej andej lista
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '000005', 'shtepia': self.sh.pk, 'viti': 2025,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5',
            'next': shtepia})
        self.assertRedirects(r, shtepia, fetch_redirect_response=False)
        r = self.client.get(shtepia)
        self.assertContains(r, 'U regjistrua: <strong>Bllok 1100 nr 000005')
        self.assertContains(r, '← Kthehu te lista')
        # donacion për fondin nga e njëjta faqe → përsëri te shtëpia
        r = self.client.post(reverse('shto_pagese_fondi'), {
            'blloku': '2000', 'nr_fatures': '000011', 'lloji': 'Kurbana', 'shtepia': self.sh.pk,
            'emri_donatorit': 'Afrim', 'mbiemri_donatorit': 'Elezi', 'data_pageses': date.today().isoformat(),
            'shuma_hyrese': '20', 'monedha': 'EUR', 'kursi': '61.5', 'next': shtepia})
        self.assertRedirects(r, shtepia, fetch_redirect_response=False)

    def test_dritarja_rihapet_dhe_forma_e_shpejte(self):
        tjeter = Shtepia.objects.create(nr_shtepise='0301', emri_kryefamiljarit='Besim', mbiemri_kryefamiljarit='X')
        lista = reverse('puna_antaresia') + f'?viti=2026&aktive=1&q=afrim&hap={self.sh.pk}'
        # forma e hapur nga dritarja ngarkon vetëm shtëpinë e zgjedhur (më shpejt)
        r = self.client.get(reverse('shto_pagese_antaresia'), {'shtepi': self.sh.pk, 'next': lista})
        self.assertEqual(list(r.context['form'].fields['shtepia'].queryset), [self.sh])
        self.assertNotContains(r, 'Besim')
        # pa next (nga menyja) — lista e plotë
        r = self.client.get(reverse('shto_pagese_antaresia'), {'shtepi': self.sh.pk})
        self.assertEqual(r.context['form'].fields['shtepia'].queryset.count(), 2)
        # pas ruajtjes: lista me ?hap= dhe njoftimin brenda dritares
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '000007', 'shtepia': self.sh.pk, 'viti': 2025,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5', 'next': lista})
        self.assertRedirects(r, lista, fetch_redirect_response=False)
        r = self.client.get(lista)
        self.assertContains(r, 'id="dsPagesaFundit"')
        self.assertContains(r, 'Bllok 1100 nr 000007')
        # gzip: faqja e madhe udhëton e ngjeshur
        r = self.client.get(reverse('puna_antaresia'), HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(r.get('Content-Encoding'), 'gzip')
        self.assertEqual(tjeter.nr_shtepise, '0301')

    def test_kthimi_vetem_brenda_aplikacionit_dhe_edito_shtepine(self):
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '000002', 'shtepia': self.sh.pk, 'viti': 2025,
            'data_pageses': date.today().isoformat(), 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5',
            'next': 'https://keq.example.com/'})
        self.assertRedirects(r, PagesaAntaresia.objects.get().get_absolute_url(), fetch_redirect_response=False)
        lista = reverse('puna_antaresia') + '?q=elezi'
        r = self.client.get(reverse('edito_shtepi', args=[self.sh.pk]), {'next': lista})
        self.assertContains(r, 'name="next"')
        data = {k: (v if v is not None else '') for k, v in r.context['form'].initial.items()}
        data.update(emri_prindit='Hashim B', next=lista, kategoria='', paguar_deri_viti='', varrezat_paguar_deri_viti='')
        data['është_aktiv'] = 'on'
        r = self.client.post(reverse('edito_shtepi', args=[self.sh.pk]), data)
        self.assertRedirects(r, lista, fetch_redirect_response=False)
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.emri_prindit, 'Hashim B')

    def test_llojet_shto_riemerto_fshi(self):
        url = reverse('ndrysho_llojin')
        self.client.post(url, {'veprimi': 'shto', 'drejtimi': 'HYRESE', 'emri': 'Iftar'})
        self.assertTrue(self.LlojiPageses.objects.filter(drejtimi='HYRESE', emri='Iftar').exists())
        PagesaFondi.objects.create(nr_fatures='1', lloji='Iftar', emri_donatorit='A', mbiemri_donatorit='B',
                                   shuma=Decimal('10'), data_pageses=date.today(), arktar=self.admin)
        lloji = self.LlojiPageses.objects.get(emri='Iftar')
        self.client.post(url, {'veprimi': 'riemerto', 'pk': lloji.pk, 'emri': 'Iftari i përbashkët'})
        self.assertEqual(PagesaFondi.objects.get().lloji, 'Iftari i përbashkët')
        self.client.post(url, {'veprimi': 'fshi', 'pk': lloji.pk})
        self.assertFalse(self.LlojiPageses.objects.filter(pk=lloji.pk).exists())
        self.assertEqual(PagesaFondi.objects.get().lloji, 'Iftari i përbashkët')
        # monitoruesi nuk mund t'i ndryshojë
        mon = User.objects.create_user('imami', password='x')
        ProfilStafi.objects.create(user=mon, rol='MONITORUES')
        self.client.force_login(mon)
        self.client.post(url, {'veprimi': 'shto', 'drejtimi': 'HYRESE', 'emri': 'Tjetër X'})
        self.assertFalse(self.LlojiPageses.objects.filter(emri='Tjetër X').exists())
        r = self.client.get(reverse('detaje_shtepia', args=[self.sh.pk]))
        self.assertNotContains(r, 'Paguaj antarësinë')   # monitoruesi vetëm shikon
        self.assertNotContains(r, 'Edito shtëpinë')


@override_settings(SMS_GATEWAY_USER='u', SMS_GATEWAY_PASSWORD='p', SMS_PRIT_SEKONDA=0)
class VarrezatNga2027DheGabimetSmsTest(TestCase):
    def test_varrezat_pa_borxh_para_2027(self):
        from .views import _tabela_vjetore
        sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B',
                                    viti_fillimit_antaresise=2024)
        self.assertEqual(sh.viti_fillimit_varrezave, 2027)
        _, borxhi, papaguara = _tabela_vjetore(sh.pagesat_varrezave, sh.viti_fillimit_varrezave,
                                               sh.varrezat_paguar_deri_viti, Decimal('20'))
        if timezone.now().year < 2027:
            self.assertEqual((borxhi, papaguara), (0, []))

    @mock.patch('xhamia.sms.requests.post')
    def test_refuzimi_tregon_arsyen(self, post):
        post.return_value = _pergjigje({'message': 'invalid phone number'}, status_code=400)
        m = sms.dergo_sms('070123456', 'Test', 'KONFIRMIM', None)
        self.assertEqual(m.statusi, 'DESHTOI')
        self.assertIn('+38970123456', m.gabimi)
        self.assertIn('invalid phone number', m.gabimi)


class FletorjaEAntaresiseTest(TestCase):
    """Fletorja: shkarkimi PDF/Excel dhe krahasimi i një fletoreje PDF me aplikacionin."""

    def setUp(self):
        self.V = timezone.now().year
        self.admin = User.objects.create_user('arketari', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        V = self.V

        def sh(nr, emri, fillimi, paguar):
            return Shtepia.objects.create(nr_shtepise=nr, emri_kryefamiljarit=emri, emri_prindit='Baba',
                                          mbiemri_kryefamiljarit='Gashi', viti_fillimit_antaresise=fillimi,
                                          paguar_deri_viti=paguar)
        self.vetem_viti = sh('0001', 'Agim', V, V - 1)        # app: borxh vetëm viti aktual
        self.paguar = sh('0002', 'Besim', V + 1, V)           # app: e paguar
        self.e_vjeter = sh('0003', 'Driton', V - 4, None)     # app: borxh i vjetër
        self.me_pagese = sh('0004', 'Ermal', V - 1, None)     # app: pagesë e regjistruar për V-1
        self.i_ri = sh('0005', 'Fatos', V, None)              # antar i ri — viti i kaluar "-"
        PagesaAntaresia.objects.create(shtepia=self.me_pagese, nr_fatures='1', shuma_paguar=50, viti=V - 1,
                                       data_pageses=date.today(), arktar=self.admin)

    def _rreshti(self, emri, *statuset):
        return {'nr': 1, 'emri': emri, 'statuset': {self.V - 1 + j: s for j, s in enumerate(statuset)}}

    def test_krahasimi_gjen_borxhin_e_vitit_te_kaluar(self):
        from . import fletorja
        V = self.V
        r = fletorja.krahaso([
            self._rreshti('Agim Baba Gashi', 'Borxh', 'Borxh'),       # app thotë V-1 i paguar → korrigjim
            self._rreshti('Besim Baba Gashi', 'Paguar', 'Paguar'),    # njëlloj
            self._rreshti('Driton Baba Gashi', 'Paguar', 'Borxh'),    # do fshinte borxhin e vjetër → konflikt
            self._rreshti('Ermal Baba Gashi', 'Borxh', 'Borxh'),      # ka pagesë në app → nuk preket
            self._rreshti('Askush Nuk Ekziston', 'Borxh', 'Borxh'),
        ], V - 1)
        self.assertEqual([x['shtepia'] for x in r['korrigjime']], [self.vetem_viti])
        self.assertEqual(r['korrigjime'][0]['propozimi'], (V - 1, V - 2))
        self.assertEqual([x['shtepia'] for x in r['konflikte']], [self.e_vjeter])
        self.assertEqual([x['shtepia'] for x in r['me_pagese']], [self.me_pagese])
        self.assertEqual((r['njejte'], [x['emri'] for x in r['pa_gjetur']]), (1, ['Askush Nuk Ekziston']))
        # emri i prindit i ndryshuar/shkurtuar → sugjerohet shtëpia e duhur
        r2 = fletorja.krahaso([self._rreshti('Agim Bajram Gashi', 'Borxh', 'Borxh')], V - 1)
        self.assertEqual(r2['pa_gjetur'][0]['kandidatet'][0]['shtepia'], self.vetem_viti)

        # ruajtja vetëm nga admini dhe vetëm e të zgjedhurave
        self.client.post(reverse('puna_fletorja'), {'veprimi': 'apliko', 'ndrysho': [f'{self.vetem_viti.pk}:{V - 1}:{V - 2}']})
        self.vetem_viti.refresh_from_db()
        self.assertEqual((self.vetem_viti.viti_fillimit_antaresise, self.vetem_viti.paguar_deri_viti), (V - 1, V - 2))
        self.assertIn('korrigjuar sipas fletores', self.vetem_viti.shenime)
        self.e_vjeter.refresh_from_db()
        self.assertEqual(self.e_vjeter.viti_fillimit_antaresise, V - 4)

    def test_fletorja_shkarkohet_dhe_lexohet_perseri_pa_ndryshime(self):
        from io import BytesIO
        from . import fletorja
        self.assertContains(self.client.get(reverse('puna_fletorja')), 'Word për printim')
        # PDF-ja e re për printim (Nr · Emri · Kat. · Borxh · vitet)
        r = self.client.get(reverse('fletorja_shkarko', args=['pdf']))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        # PDF-ja "për krahasim" (Paguar/Borxh) lexohet përsëri pa ndryshime
        r = self.client.get(reverse('fletorja_shkarko', args=['krahasim']))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        viti_i_pare, rreshtat = fletorja.lexo_fletoren(BytesIO(r.content))
        self.assertEqual((viti_i_pare, len(rreshtat)), (self.V - 1, 5))
        raporti = fletorja.krahaso(rreshtat, viti_i_pare)
        self.assertEqual((raporti['njejte'], raporti['korrigjime'], raporti['konflikte']), (5, [], []))
        # krahasimi përmes faqes, me PDF-në e ngarkuar
        from django.core.files.uploadedfile import SimpleUploadedFile
        faqja = self.client.post(reverse('puna_fletorja'),
                                 {'pdf_fletorja': SimpleUploadedFile('f.pdf', r.content, 'application/pdf')})
        self.assertContains(faqja, 'Rezultati i krahasimit')

        r = self.client.get(reverse('fletorja_shkarko', args=['excel']), {'filtri': 'borxh'})
        from openpyxl import load_workbook
        ws = load_workbook(BytesIO(r.content)).active
        emrat = [ws.cell(row=i, column=3).value for i in range(3, ws.max_row + 1)]
        self.assertEqual(emrat, ['Agim', 'Driton', 'Ermal', 'Fatos'])
        self.assertEqual([c.value for c in ws[2]][:8], ['Nr.', 'Nr. Sh.', 'Emri', 'Prindi', 'Mbiemri', 'Kat.', 'Borxh', str(self.V - 1)])
        self.assertEqual(ws.cell(row=6, column=8).value, '–')    # Fatos s'ishte antar vitin e kaluar

    def test_stafi_jo_admin_shkarkon_por_nuk_korrigjon(self):
        staf = User.objects.create_user('staf', password='x')
        ProfilStafi.objects.create(user=staf, rol='STAF')
        self.client.force_login(staf)
        self.assertEqual(self.client.get(reverse('fletorja_shkarko', args=['excel'])).status_code, 200)
        self.client.post(reverse('puna_fletorja'), {'veprimi': 'apliko', 'ndrysho': [f'{self.vetem_viti.pk}:2000:2000']})
        self.vetem_viti.refresh_from_db()
        self.assertEqual(self.vetem_viti.paguar_deri_viti, self.V - 1)

    def test_word_kategorite_evidenca_dhe_letrat(self):
        from io import BytesIO
        from docx import Document
        from . import evidenca
        V = self.V
        # pagesë 4300 den për V → kategoria 4; 240 € për 2 vite → 120 €/vit → kategoria 1
        PagesaAntaresia.objects.create(shtepia=self.vetem_viti, nr_fatures='2', shuma_paguar=70, viti=V,
                                       monedha='MKD', shuma_monedhe=4300, data_pageses=date.today(), arktar=self.admin)
        PagesaAntaresia.objects.create(shtepia=self.paguar, nr_fatures='3', shuma_paguar=240, viti=V + 1, viti_deri=V + 2,
                                       data_pageses=date.today(), arktar=self.admin)
        gratis = Kategoria.objects.create(emri='E Liruar', shuma_vjetore=0)
        self.e_vjeter.kategoria = gratis
        self.e_vjeter.save()

        r = self.client.get(reverse('fletorja_shkarko', args=['word']), {'nga': V - 1, 'deri': V + 1})
        tabela = Document(BytesIO(r.content)).tables[0]
        rreshtat = {row.cells[1].text: [c.text for c in row.cells] for row in tabela.rows[1:]}
        self.assertEqual(rreshtat['Agim'][4:], ['', '/', '+', '4', ''])     # pa kategori: V-1 historik +, V me 4300 den
        self.assertEqual(rreshtat['Besim'][6:], ['+', '+', '1'])
        self.assertEqual(rreshtat['Driton'][4:], ['G', 'G', 'G', 'G', 'G'])  # i liruar: pa borxh
        # me kategori të shtëpisë: viti i paguar pa shumë merr kategorinë e shtëpisë; borxhi i vjetër si numër
        k2 = Kategoria.objects.create(emri='Mesatare', shuma_vjetore=100, shuma_vjetore_mkd=6000)
        Kategoria.objects.create(emri='E Larta', shuma_vjetore=120, shuma_vjetore_mkd=7000)
        self.vetem_viti.kategoria = k2
        self.vetem_viti.save()
        Shtepia.objects.create(nr_shtepise='0006', emri_kryefamiljarit='Gëzim', mbiemri_kryefamiljarit='Gashi',
                               viti_fillimit_antaresise=V - 8, paguar_deri_viti=V - 5)
        r = self.client.get(reverse('fletorja_shkarko', args=['word']), {'nga': V - 1, 'deri': V + 1})
        tabela = Document(BytesIO(r.content)).tables[0]
        rreshtat = {row.cells[1].text: [c.text for c in row.cells] for row in tabela.rows[1:]}
        self.assertEqual(rreshtat['Agim'][4:], ['2', '/', '2', '2', ''])   # me 2 kategori, 4300 den = më e ulëta (2)
        self.assertEqual(rreshtat['Gëzim'][5], '3')    # paguar deri V-5 → borxh V-4, V-3, V-2 = 3 vite
        Shtepia.objects.filter(nr_shtepise='0006').delete()
        self.vetem_viti.kategoria = None
        self.vetem_viti.save()
        self.assertEqual(rreshtat['Fatos'][6:], ['–', '', ''])

        grupet, totali = evidenca.evidenca([V])
        self.assertEqual([g['grupi'] for g in grupet], ['A', 'B', 'D', 'E', 'F'])
        self.assertEqual(totali[0], {'antar': 5, 'paguar': 2, 'papaguar': 2, 'gratis': 1})
        self.assertEqual(evidenca.grupi('Shpend'), 'SH')
        self.assertEqual(evidenca.grupi('Llokman'), 'L-LL')
        self.assertEqual(evidenca.grupi('Ylber'), 'I-Y')
        r = self.client.get(reverse('evidenca_antaresise'), {'vitet': [V - 1, V], 'shkarko': 'pdf'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertContains(self.client.get(reverse('evidenca_antaresise')), 'Kanë paguar')

        # letrat Word: 2 në faqe; Driton (i liruar) nuk merr letër
        r = self.client.post(reverse('letrat_borxh'), {'veprimi': 'word', 'viti_deri': V, 'min_vite': 1})
        doc = Document(BytesIO(r.content))
        teksti = '\n'.join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        self.assertIn('Ermal Baba Gashi', teksti)
        self.assertNotIn('Driton', teksti)
        self.assertTrue(all(len(t.rows) <= 2 for t in doc.tables))


class KategoriteDheShumatSipasViteveTest(TestCase):
    """Kategoria 1–4 sipas shumës së vitit, pagesa me dy monedha dhe shumat e ndryshme për çdo vit."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        KonfigurimiSistemit.objects.create(pk=1, kursi_eur=Decimal('61.5'))
        self.gratis = Kategoria.objects.create(emri='E Liruar', shuma_vjetore=0)
        self.k4 = Kategoria.objects.create(emri='E Ulet', shuma_vjetore=70, shuma_vjetore_mkd=4000)
        self.k3 = Kategoria.objects.create(emri='Mesatare e ulet', shuma_vjetore=80, shuma_vjetore_mkd=5000)
        self.k2 = Kategoria.objects.create(emri='Mesatare e Lart', shuma_vjetore=100, shuma_vjetore_mkd=6000)
        self.k1 = Kategoria.objects.create(emri='E Larta', shuma_vjetore=120, shuma_vjetore_mkd=7000)
        self.V = timezone.now().year
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', emri_prindit='Besim',
                                         mbiemri_kryefamiljarit='Gashi', viti_fillimit_antaresise=self.V - 5)

    def _paguaj(self, url='shto_pagese_antaresia', **te_dhenat):
        data = {'blloku': '1100', 'nr_fatures': '000100', 'shtepia': self.sh.pk, 'viti': self.V, 'viti_deri': '',
                'data_pageses': date.today().isoformat(), 'shuma_hyrese': '70', 'monedha': 'EUR', 'kursi': '61.5'}
        data.update(te_dhenat)
        return self.client.post(reverse(url), data)

    def test_kufijte_e_kategorive(self):
        from .kategorite import kufiri_i_shumes

        def nr(**shumat):
            return kufiri_i_shumes({m: Decimal(str(v)) for m, v in shumat.items()}).nr
        self.assertEqual(nr(EUR=120), 1)
        self.assertEqual(nr(MKD=7000), 1)
        self.assertEqual(nr(MKD=6999), 2)
        self.assertEqual(nr(EUR=100), 2)
        self.assertEqual(nr(MKD=4999), 4)   # nuk e arrin 5000 den → kategoria 4
        self.assertEqual(nr(EUR=79), 4)
        self.assertEqual(nr(EUR=80), 3)
        self.assertEqual(nr(MKD=4300), 4)
        self.assertEqual(nr(EUR=50), 4)
        self.assertEqual(nr(EUR=50, MKD=2500), 3)   # 50/80 + 2500/5000 ≥ 1
        self.assertIsNone(kufiri_i_shumes({}))

    def test_dy_monedha_dhe_ndarja_sipas_viteve(self):
        import json
        V = self.V
        ndarja = {str(V - 2): {'EUR': '50', 'MKD': '1233'}, str(V - 1): {'EUR': '50', 'MKD': '1233'},
                  str(V): {'EUR': '50', 'MKD': '1234'}}
        r = self._paguaj(viti=V - 2, viti_deri=V, shuma_hyrese='150', shuma_2='3700', monedha_2='MKD',
                         vitet_shumat=json.dumps(ndarja))
        p = PagesaAntaresia.objects.get()
        self.assertRedirects(r, reverse('detaje_pagesa_antaresia', args=[p.pk]))
        self.assertEqual(p.shuma_origjinale, '150 € + 3.700 den')
        self.assertEqual((p.shuma_mkd, p.shuma_paguar), (Decimal('12925'), Decimal('210.16')))
        self.assertEqual(p.shumat_e_viteve()[V], {'EUR': Decimal('50'), 'MKD': Decimal('1234')})
        self.sh.refresh_from_db()
        self.assertEqual((self.sh.kategoria, p.kategoria_pageses), (self.k4, self.k4))
        self.assertContains(self.client.get(reverse('detaje_pagesa_antaresia', args=[p.pk])), '50 € + 1.234 den')

        from .models import totalet_sipas_monedhes
        tot = totalet_sipas_monedhes(PagesaAntaresia.objects.all())
        self.assertEqual((tot['EUR'], tot['MKD']), (Decimal('150'), Decimal('3700')))

    def test_ndarja_me_shuma_te_ndryshme(self):
        import json
        V = self.V
        # 200 € për 3 vite: 50 + 50 + 100 → viti i fundit me 100 € = kategoria 2
        ndarja = {str(V - 2): {'EUR': '50'}, str(V - 1): {'EUR': '50'}, str(V): {'EUR': '100'}}
        self._paguaj(viti=V - 2, viti_deri=V, shuma_hyrese='200', vitet_shumat=json.dumps(ndarja))
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k2)
        from .kategorite import kategorite_e_pagesave
        self.assertEqual(kategorite_e_pagesave()[self.sh.id], {V - 2: 4, V - 1: 4, V: 2})

    def test_totali_i_ndarjes_duhet_te_perputhet(self):
        import json
        V = self.V
        ndarja = {str(V - 1): {'EUR': '50'}, str(V): {'EUR': '70'}}
        r = self._paguaj(viti=V - 1, viti_deri=V, shuma_hyrese='200', vitet_shumat=json.dumps(ndarja))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Shumat e viteve japin 120 €')
        self.assertFalse(PagesaAntaresia.objects.exists())

    def test_monedha_e_dyte_jo_e_njejte(self):
        r = self._paguaj(shuma_hyrese='70', shuma_2='10', monedha_2='EUR')
        self.assertContains(r, 'Monedha e dytë duhet të jetë tjetër')
        self.assertFalse(PagesaAntaresia.objects.exists())

    def test_borxhi_i_vjeter_nuk_e_ul_kategorine(self):
        self._paguaj(viti=self.V, shuma_hyrese='120')
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k1)
        # më vonë paguan borxhin e vjetër me 50 € — kategoria mbetet 1 (viti i fundit i paguar është V)
        self._paguaj(viti=self.V - 3, shuma_hyrese='50', nr_fatures='000101')
        self.assertEqual(PagesaAntaresia.objects.count(), 2)
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k1)
        self.assertEqual(PagesaAntaresia.objects.get(viti=self.V - 3).kategoria_pageses, self.k4)

    def test_pagesa_e_re_e_ndryshon_kategorine_edhe_te_e_liruar(self):
        self.sh.kategoria = self.gratis
        self.sh.save()
        self._paguaj(shuma_hyrese='7000', monedha='MKD')
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k1)

    def test_tarifat_dhe_den_te_viti_i_fundit(self):
        import json
        V = self.V
        # 2020–2025 nga 50 € (300 €) dhe viti i fundit 5000 den — si në formë
        ndarja = {str(v): {'EUR': '50'} for v in range(V - 6, V)}
        ndarja[str(V)] = {'MKD': '5000'}
        r = self._paguaj(viti=V - 6, viti_deri=V, shuma_hyrese='300', shuma_2='5000', monedha_2='MKD',
                         vitet_shumat=json.dumps(ndarja))
        p = PagesaAntaresia.objects.get()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(p.shuma_origjinale, '300 € + 5.000 den')
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k3)   # 5000 den për vitin e fundit → kategoria 3

    def test_ndarja_me_monedhe_qe_nuk_eshte_te_pagesa(self):
        import json
        r = self._paguaj(shuma_hyrese='70', vitet_shumat=json.dumps({str(self.V): {'EUR': '70', 'MKD': '100'}}))
        self.assertContains(r, 'por pagesa nuk ka pjesë në këtë monedhë')
        self.assertFalse(PagesaAntaresia.objects.exists())

    def test_kolona_dhe_ndryshimi_i_kategorise(self):
        r = self.client.get(reverse('puna_antaresia'))
        self.assertContains(r, 'data-kat-shtepia')
        self.assertContains(r, 'Pa kategori (1)')
        r = self.client.post(reverse('ndrysho_kategorine'), {'shtepia': self.sh.pk, 'kategoria': self.k3.pk})
        self.assertTrue(r.json()['ok'])
        self.sh.refresh_from_db()
        self.assertEqual(self.sh.kategoria, self.k3)
        self.client.post(reverse('ndrysho_kategorine'), {'shtepia': self.sh.pk, 'kategoria': ''})
        self.sh.refresh_from_db()
        self.assertIsNone(self.sh.kategoria)

        staf = User.objects.create_user('staf', password='x')
        ProfilStafi.objects.create(user=staf, rol='STAF', mund_regjistrojë_pagesa=True)
        self.client.force_login(staf)
        r = self.client.post(reverse('ndrysho_kategorine'), {'shtepia': self.sh.pk, 'kategoria': self.k1.pk})
        self.assertEqual(r.status_code, 403)

    def test_vendos_per_te_gjitha(self):
        from .kategorite import vendos_per_te_gjitha
        PagesaAntaresia.objects.create(shtepia=self.sh, nr_fatures='1', viti=self.V, monedha='MKD', shuma_monedhe=6000,
                                       shuma_paguar=Decimal('97.56'), data_pageses=date.today(), arktar=self.admin)
        vetem_historik = Shtepia.objects.create(nr_shtepise='0002', emri_kryefamiljarit='X', mbiemri_kryefamiljarit='Y',
                                                paguar_deri_viti=self.V)
        PagesaAntaresia.objects.create(shtepia=vetem_historik, nr_fatures='2', viti=self.V - 6, shuma_paguar=50,
                                       data_pageses=date.today(), arktar=self.admin)
        ndryshimet = vendos_per_te_gjitha()
        self.assertEqual([(sh.pk, k.nr) for sh, _, k in ndryshimet], [(self.sh.pk, 2)])
        vetem_historik.refresh_from_db()
        self.assertIsNone(vetem_historik.kategoria)
        self.assertContains(self.client.get(reverse('lista_kategorive')), '6.000 den')

    def test_evidenca_me_kategorite(self):
        from . import evidenca
        self.sh.kategoria = self.k2
        self.sh.save()
        Shtepia.objects.create(nr_shtepise='0002', emri_kryefamiljarit='Arben', mbiemri_kryefamiljarit='Y')
        Shtepia.objects.create(nr_shtepise='0003', emri_kryefamiljarit='Besnik', mbiemri_kryefamiljarit='Z',
                               kategoria=self.gratis)
        kolonat, sipas_grupit, totali = evidenca.kategorite_sipas_grupit()
        self.assertEqual(kolonat, ['1', '2', '3', '4', 'G', 'Pa'])
        self.assertEqual(sipas_grupit['A'], [0, 1, 0, 0, 0, 1])
        self.assertEqual(sipas_grupit['B'], [0, 0, 0, 0, 1, 0])
        self.assertEqual(totali, [0, 1, 0, 0, 1, 1])
        r = self.client.get(reverse('evidenca_antaresise'))
        self.assertContains(r, 'Kategoritë (sot)')
        self.assertContains(r, 'Kat. 4')
        r = self.client.get(reverse('evidenca_antaresise'), {'vitet': [self.V]})
        self.assertNotContains(r, 'class="ev-kat"')   # forma pa shenjën "Me kategoritë"
        r = self.client.get(reverse('evidenca_antaresise'), {'vitet': [self.V - 1, self.V], 'kategorite': '1', 'shkarko': 'pdf'})
        self.assertEqual(r['Content-Type'], 'application/pdf')


class RenditjaShqipTest(TestCase):
    def test_alfabeti_shqip(self):
        from .fletorja import celesi_shqip
        emrat = ['Zenel', 'Shaban', 'Sylejman', 'Xhevat', 'Xhemajl', 'Ymer', 'Çerkin', 'Dhurata', 'Driton', 'Ali Beqiri', 'Alim']
        self.assertEqual(sorted(emrat, key=celesi_shqip),
                         ['Ali Beqiri', 'Alim', 'Çerkin', 'Driton', 'Dhurata', 'Sylejman', 'Shaban', 'Xhemajl', 'Xhevat', 'Ymer', 'Zenel'])


class DaljetFletepagesaTest(TestCase):
    """Daljet e Fondit: fletëpagesa A4 "Arka të paguajë", numri i radhës sipas vitit, shuma me fjalë."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='Muhamed', last_name='Ademi')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        KonfigurimiSistemit.objects.create(pk=1, kursi_eur=Decimal('61'))

    def test_shuma_me_fjale(self):
        from .fjalet import shuma_me_fjale
        self.assertEqual(shuma_me_fjale(5960, 'MKD'), 'pesë mijë e nëntëqind e gjashtëdhjetë denarë')
        self.assertEqual(shuma_me_fjale(7929, 'MKD'), 'shtatë mijë e nëntëqind e njëzet e nëntë denarë')
        self.assertEqual(shuma_me_fjale(246350, 'MKD'), 'dyqind e dyzet e gjashtë mijë e treqind e pesëdhjetë denarë')
        self.assertEqual(shuma_me_fjale(200, 'EUR'), 'dyqind euro')
        self.assertEqual(shuma_me_fjale(20000, 'MKD'), 'njëzet mijë denarë')
        self.assertEqual(shuma_me_fjale(1, 'MKD'), 'një denar')
        self.assertEqual(shuma_me_fjale(Decimal('12.50'), 'EUR'), 'dymbëdhjetë euro e 50 cent')
        self.assertEqual(shuma_me_fjale(1000000, 'MKD'), 'një milion denarë')

    def _dalje(self, **te_dhenat):
        data = {'nr_fatures': '', 'marresi': 'Setek SE Teknika', 'qyteti': 'Tetovë', 'lloji': 'Vendosja e radiatorëve',
                'burimi': 'FONDI', 'data_pageses': '2026-11-12', 'pershkrimi': 'Radiatorët në sallë dhe puna e dorës',
                'shuma_hyrese': '770', 'monedha': 'EUR', 'kursi': '61'}
        data.update(te_dhenat)
        return self.client.post(reverse('shto_harxhim'), data)

    def test_numri_i_radhes_fletepagesa_dhe_ndryshimi(self):
        from .models import Harxhimi
        r = self.client.get(reverse('shto_harxhim'))
        yy = timezone.localdate().year % 100
        self.assertEqual(r.context['form'].initial['nr_fatures'], f'1/{yy}')
        self._dalje(nr_fatures='43/26')
        self._dalje(nr_fatures='44/26', shuma_hyrese='1880', monedha='MKD', marresi='Market', lloji='Qese')
        self._dalje(nr_fatures='3/27', data_pageses='2027-01-05', shuma_hyrese='2500', monedha='MKD')
        self.assertEqual(Harxhimi.nr_i_radhes(2026), '45/26')
        self.assertEqual(Harxhimi.nr_i_radhes(2027), '4/27')
        self.assertEqual(Harxhimi.nr_i_radhes(2028), '1/28')
        # marrësi është i detyrueshëm
        r = self._dalje(nr_fatures='45/26', marresi='')
        self.assertEqual(Harxhimi.objects.count(), 3)
        h = Harxhimi.objects.get(nr_fatures='43/26')
        r = self.client.get(reverse('detaje_harxhimi', args=[h.pk]))
        self.assertContains(r, 'Fletëpagesa A4')
        self.assertContains(r, 'Setek SE Teknika')
        r = self.client.get(reverse('fletepagesa_pdf', args=[h.pk]))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF'))
        # ndryshimi
        r = self.client.post(reverse('ndrysho_harxhimin', args=[h.pk]), {
            'nr_fatures': '43/26', 'marresi': 'Setek SE Teknika', 'qyteti': 'Tetovë', 'lloji': 'Vendosja e radiatorëve',
            'burimi': 'FONDI', 'data_pageses': '2026-11-12', 'pershkrimi': '6 radiatorë', 'shuma_hyrese': '780',
            'monedha': 'EUR', 'kursi': '61'})
        self.assertRedirects(r, reverse('detaje_harxhimi', args=[h.pk]), fetch_redirect_response=False)
        h.refresh_from_db()
        self.assertEqual((h.shuma_eur, h.pershkrimi), (Decimal('780'), '6 radiatorë'))
        # në Fletoren e Fondit (nëntor 2026): marrësi si "Firma / personi fizik"
        from . import fondi
        m = fondi.muaji(2026, 11)
        self.assertEqual([r['emri'] for r in m['daljet']], ['Setek SE Teknika', 'Market'])
        self.assertEqual((m['t_dalje'].shumat['EUR'], m['t_dalje'].shumat['MKD']), (Decimal('780'), Decimal('1880')))


class ZekatiTest(TestCase):
    """Zekati: donacione të dedikuara (mekteb, Kur'ane…) — mbahen veç nga fondi i lirë."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_zekati_ndahet_nga_fondi_i_lire(self):
        from datetime import date as d
        from .models import Harxhimi
        from . import fondi
        r = self.client.get(reverse('shto_pagese_fondi'))
        self.assertContains(r, 'name="eshte_zekat"')
        r = self.client.post(reverse('shto_pagese_fondi'), {
            'blloku': '1110', 'nr_fatures': '000001', 'lloji': 'Fond Xhamie', 'eshte_zekat': 'on',
            'emri_donatorit': 'Agim', 'mbiemri_donatorit': 'Gashi', 'data_pageses': '2026-11-02',
            'shuma_hyrese': '300', 'monedha': 'EUR', 'kursi': '61'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(PagesaFondi.objects.get().eshte_zekat)
        PagesaFondi.objects.create(nr_fatures='2', lloji='Fond Xhamie', emri_donatorit='B', mbiemri_donatorit='C',
                                   shuma=Decimal('500'), monedha='EUR', shuma_monedhe=Decimal('500'),
                                   data_pageses=d(2026, 11, 3), arktar=self.admin)
        Harxhimi.objects.create(nr_fatures='1/26', marresi='Libraria', lloji="Kur'ane për mektebin", burimi='FONDI',
                                nga_zekati=True, shuma_eur=Decimal('120'), monedha='EUR', shuma_monedhe=Decimal('120'),
                                viti=2026, data_pageses=d(2026, 11, 10), arktar=self.admin)
        Harxhimi.objects.create(nr_fatures='2/26', marresi='EVN', lloji='Rrymë', burimi='FONDI',
                                shuma_eur=Decimal('50'), monedha='EUR', shuma_monedhe=Decimal('50'),
                                viti=2026, data_pageses=d(2026, 11, 11), arktar=self.admin)
        m = fondi.muaji(2026, 11)
        self.assertEqual(m['fundi'].eur, Decimal('630'))                 # 300 + 500 − 120 − 50
        self.assertEqual(m['zekati']['fundi'].eur, Decimal('180'))       # 300 − 120
        self.assertEqual(m['i_lire'].eur, Decimal('450'))                # 630 − 180
        self.assertTrue(m['hyrat'][0]['zekat'])
        r = self.client.get(reverse('fletorja_fondit'), {'viti': 2026, 'muaji': 11})
        self.assertContains(r, 'Fondi i lirë')
        self.assertContains(r, '🌙 ZEKAT')
        v = fondi.viti_i_plote(2026)
        self.assertEqual((v['zekati']['fundi'].eur, v['i_lire'].eur), (Decimal('180'), Decimal('450')))
        for muaji in (11, 0):
            for formati in ('pdf', 'excel'):
                r = self.client.get(reverse('fletorja_fondit'), {'viti': 2026, 'muaji': muaji, 'eksporto': formati})
                self.assertEqual(r.status_code, 200)


@override_settings(SMS_GATEWAY_USER='u', SMS_GATEWAY_PASSWORD='p', SMS_PRIT_SEKONDA=0)
class NjoftimetTest(TestCase):
    """Njoftime / urime për gjithë xhematin me SMS ose email (me valë, pa përsëritje)."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B',
                                              email='admin@example.com')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        for i, (tel, email) in enumerate([('070 111 111', 'a@example.com'), ('070111111', 'A@example.com'),
                                          ('071 222 333', ''), ('', 'b@example.com'), ('abc', 'jo-email')], 1):
            Shtepia.objects.create(nr_shtepise=f'{i:04d}', emri_kryefamiljarit=f'E{i}', mbiemri_kryefamiljarit='M',
                                   nr_telefoni_kryesor=tel, email=email)
        Shtepia.objects.create(nr_shtepise='0099', emri_kryefamiljarit='Joaktiv', mbiemri_kryefamiljarit='M',
                               nr_telefoni_kryesor='072 999 999', email='c@example.com', është_aktiv=False)

    def test_marresit_pa_perseritje(self):
        from . import njoftimet
        self.assertEqual([m for m, _ in njoftimet.marresit('SMS')], ['+38970111111', '+38971222333'])
        self.assertEqual([m for m, _ in njoftimet.marresit('EMAIL')], ['a@example.com', 'b@example.com'])
        r = self.client.get(reverse('njoftimet'))
        self.assertContains(r, '2 numra telefoni')
        self.assertContains(r, '2 adresa email')

    def test_sms_te_te_gjithe(self):
        from .models import MesazhSMS, Njoftim
        r = self.client.post(reverse('njoftimet'), {'kanali': 'SMS', 'teksti': 'Xhamia Pirok ju uron Bajramin!'})
        n = Njoftim.objects.get()
        self.assertRedirects(r, reverse('njoftimi', args=[n.pk]))
        with mock.patch('xhamia.sms.requests.post', return_value=_pergjigje({'id': 'g1', 'state': 'Pending'})) as post:
            self.client.post(reverse('njoftimi', args=[n.pk]), {'veprimi': 'dergo'})
            self.assertEqual(post.call_count, 1)                                     # një kërkesë për të dy numrat
            self.assertEqual(post.call_args.kwargs['json']['phoneNumbers'], ['+38970111111', '+38971222333'])
            self.client.post(reverse('njoftimi', args=[n.pk]), {'veprimi': 'dergo'})   # asgjë më — askush dy herë
            self.assertEqual(post.call_count, 1)
        n.refresh_from_db()
        self.assertEqual(len(n.derguar), 2)
        self.assertEqual(MesazhSMS.objects.filter(lloji='NJOFTIM').count(), 2)
        self.assertContains(self.client.get(reverse('njoftimi', args=[n.pk])), 'U dërgua te të gjithë')
        # statusi i secilit numër lexohet nga lista e marrësve
        from . import sms as sms_mod
        m = MesazhSMS.objects.get(nr_telefoni='+38971222333')
        pergjigja = _pergjigje({'state': 'Pending', 'recipients': [
            {'phoneNumber': '+38970111111', 'state': 'Delivered'},
            {'phoneNumber': '+38971222333', 'state': 'Failed', 'error': 'RESULT_ERROR_GENERIC_FAILURE'}]})
        with mock.patch('xhamia.sms.requests.get', return_value=pergjigja):
            sms_mod.perditeso_statusin(m)
        self.assertEqual((m.statusi, m.gabimi), ('DESHTOI', 'RESULT_ERROR_GENERIC_FAILURE'))

    def test_email_me_foto_dhe_prove(self):
        from django.core import mail
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Njoftim
        foto = SimpleUploadedFile('bajrami.png', b'\x89PNG\r\n\x1a\n' + b'0' * 100, content_type='image/png')
        self.client.post(reverse('njoftimet'), {'kanali': 'EMAIL', 'titulli': 'Urime Bajrami', 'teksti': 'Bajrami mubarek!',
                                                'foto': foto})
        n = Njoftim.objects.get()
        self.assertEqual(n.foto_lloji, 'image/png')
        self.client.post(reverse('njoftimi', args=[n.pk]), {'veprimi': 'prove', 'marresi': 'admin@example.com'})
        self.assertEqual(mail.outbox[0].bcc, ['admin@example.com'])
        self.assertEqual(n.derguar, [])
        self.client.post(reverse('njoftimi', args=[n.pk]), {'veprimi': 'dergo'})
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(sorted(mail.outbox[1].bcc), ['a@example.com', 'b@example.com'])   # marrësit nuk e shohin njëri-tjetrin
        self.assertEqual(mail.outbox[1].subject, 'Urime Bajrami')
        self.assertIn('cid:foto', mail.outbox[1].alternatives[0][0])
        self.assertEqual(self.client.get(reverse('njoftimi', args=[n.pk]), {'foto': 1})['Content-Type'], 'image/png')

    def test_vetem_admini(self):
        staf = User.objects.create_user('staf', password='x')
        ProfilStafi.objects.create(user=staf, rol='STAF', mund_regjistrojë_pagesa=True)
        self.client.force_login(staf)
        self.assertEqual(self.client.get(reverse('njoftimet')).status_code, 302)
        self.client.post(reverse('njoftimet'), {'kanali': 'SMS', 'teksti': 'x'})
        from .models import Njoftim
        self.assertFalse(Njoftim.objects.exists())


class FaturatESkanuaraTest(TestCase):
    """Fatura e skanuar te harxhimi: PDF ≤ 3 MB, foto e ngjeshur, skedar në server (jo në bazë), arkiv ZIP sipas vitit."""

    def setUp(self):
        import tempfile
        self.dosja = tempfile.mkdtemp()
        self.media = override_settings(MEDIA_ROOT=self.dosja)
        self.media.enable()
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def tearDown(self):
        import shutil
        self.media.disable()
        shutil.rmtree(self.dosja, ignore_errors=True)

    def _dalje(self, nr, skedari=None, **te_dhenat):
        data = {'nr_fatures': nr, 'marresi': 'EVN Maqedoni', 'qyteti': 'Tetovë', 'lloji': 'Rrymë', 'burimi': 'FONDI',
                'data_pageses': '2026-11-20', 'pershkrimi': 'Fatura e tetorit', 'shuma_hyrese': '5960',
                'monedha': 'MKD', 'kursi': '61'}
        data.update(te_dhenat)
        if skedari:
            data['dokumenti'] = skedari
        return self.client.post(reverse('shto_harxhim'), data)

    def test_pdf_foto_kufiri_dhe_arkivi(self):
        import io
        from pathlib import Path
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Harxhimi
        from . import dokumentet
        pdf = SimpleUploadedFile('skanimi.pdf', b'%PDF-1.4\n' + b'x' * 2000, content_type='application/pdf')
        r = self._dalje('60/26', pdf)
        self.assertEqual(r.status_code, 302)
        h = Harxhimi.objects.get(nr_fatures='60/26')
        self.assertTrue(h.dokumenti.name.startswith('faturat/2026/60-26_'))
        self.assertTrue(Path(self.dosja, h.dokumenti.name).exists())
        self.assertContains(self.client.get(reverse('detaje_harxhimi', args=[h.pk])), 'Fatura e skanuar')
        r = self.client.get(reverse('dokumenti_harxhimit', args=[h.pk]))
        self.assertEqual(b''.join(r.streaming_content)[:4], b'%PDF')
        # foto e madhe nga telefoni → JPG i ngjeshur (≤ 1800 px)
        buffer = io.BytesIO()
        Image.new('RGB', (4000, 3000), (200, 120, 50)).save(buffer, 'PNG')
        foto = SimpleUploadedFile('foto.png', buffer.getvalue(), content_type='image/png')
        self._dalje('61/26', foto)
        h2 = Harxhimi.objects.get(nr_fatures='61/26')
        self.assertTrue(h2.dokumenti.name.endswith('.jpg'))
        self.assertLessEqual(max(Image.open(Path(self.dosja, h2.dokumenti.name)).size), 1800)
        # PDF > 3 MB ose skedar tjetër → refuzohet
        e_madhe = SimpleUploadedFile('e_madhe.pdf', b'%PDF' + b'x' * (3 * 1024 * 1024 + 1), content_type='application/pdf')
        r = self._dalje('62/26', e_madhe)
        self.assertContains(r, 'më e madhe se 3 MB')
        r = self._dalje('62/26', SimpleUploadedFile('a.exe', b'MZ', content_type='application/octet-stream'))
        self.assertContains(r, 'Lejohen vetëm PDF, JPG ose PNG')
        self.assertEqual(Harxhimi.objects.count(), 2)
        # zëvendësimi fshin skedarin e vjetër
        i_vjetri = Path(self.dosja, h.dokumenti.name)
        r = self.client.post(reverse('ndrysho_harxhimin', args=[h.pk]), {
            'nr_fatures': '60/26', 'marresi': 'EVN Maqedoni', 'qyteti': 'Tetovë', 'lloji': 'Rrymë', 'burimi': 'FONDI',
            'data_pageses': '2026-11-20', 'pershkrimi': 'x', 'shuma_hyrese': '5960', 'monedha': 'MKD', 'kursi': '61',
            'dokumenti': SimpleUploadedFile('i_ri.pdf', b'%PDF-1.4 i ri', content_type='application/pdf')})
        self.assertEqual(r.status_code, 302)
        h.refresh_from_db()
        self.assertFalse(i_vjetri.exists())
        self.assertTrue(Path(self.dosja, h.dokumenti.name).exists())
        # statistika, ZIP-i i vitit, heqja nga serveri
        stat = dokumentet.statistika()
        self.assertEqual((stat['nr'], stat['vitet'][0][0]), (2, 2026))
        self.assertContains(self.client.get(reverse('backup')), 'Faturat e skanuara')
        import zipfile
        r = self.client.get(reverse('backup'), {'faturat': 2026})
        emrat = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        self.assertEqual(sorted(emrat), ['faturat_2026/60-26_EVN Maqedoni.pdf', 'faturat_2026/61-26_EVN Maqedoni.jpg'])
        self.client.post(reverse('backup'), {'hiq_faturat': '2026'})
        self.assertEqual(Harxhimi.objects.exclude(dokumenti='').count(), 0)
        self.assertEqual(Harxhimi.objects.count(), 2)
        self.assertEqual(list(Path(self.dosja, 'faturat', '2026').iterdir()), [])
        # fshirja e harxhimit fshin edhe skedarin
        self._dalje('63/26', SimpleUploadedFile('f.pdf', b'%PDF-1.4', content_type='application/pdf'))
        h3 = Harxhimi.objects.get(nr_fatures='63/26')
        rruga = Path(self.dosja, h3.dokumenti.name)
        h3.delete()
        self.assertFalse(rruga.exists())

    def test_vetem_stafi_e_sheh_faturen(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Harxhimi
        self._dalje('70/26', SimpleUploadedFile('f.pdf', b'%PDF-1.4', content_type='application/pdf'))
        h = Harxhimi.objects.get()
        self.client.logout()
        r = self.client.get(reverse('dokumenti_harxhimit', args=[h.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/login', r['Location'])


class NdryshimiFonditFaturatEPrishuraPowerBITest(TestCase):
    """Ndryshimi i donacionit, faturat e prishura te fletorja e bllokut, dashboardi i ri dhe lidhjet e Power BI."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', mbiemri_kryefamiljarit='Gashi',
                                         viti_fillimit_antaresise=2024, paguar_deri_viti=2024)

    def test_ndrysho_donacionin(self):
        from .models import LlojiPageses
        for emri in ('Fond Xhamie', 'Zeqati'):
            LlojiPageses.objects.get_or_create(emri=emri, drejtimi='HYRESE')
        p = PagesaFondi.objects.create(blloku='1110', nr_fatures='000010', lloji='Fond Xhamie', emri_donatorit='Agim',
                                       mbiemri_donatorit='Gashi', shuma=Decimal('100'), monedha='EUR',
                                       shuma_monedhe=Decimal('100'), data_pageses=date(2026, 3, 5), arktar=self.admin)
        self.assertContains(self.client.get(reverse('detaje_pagesa_fondi', args=[p.pk])),
                            reverse('ndrysho_pagese_fondi', args=[p.pk]))
        forma = {'blloku': '1110', 'nr_fatures': '000011', 'lloji': 'Fond Xhamie', 'eshte_zekat': 'on',
                 'emri_donatorit': 'Agim', 'mbiemri_donatorit': 'Gashi', 'nr_telefoni': '070 111 222',
                 'data_pageses': '2026-03-06', 'shuma_hyrese': '6150', 'monedha': 'MKD', 'kursi': '61.5'}
        r = self.client.post(reverse('ndrysho_pagese_fondi', args=[p.pk]), forma)
        self.assertRedirects(r, reverse('detaje_pagesa_fondi', args=[p.pk]))
        p.refresh_from_db()
        self.assertEqual((p.nr_fatures, p.nr_telefoni, p.monedha, p.shuma, p.data_pageses, p.eshte_zekat),
                         ('000011', '070 111 222', 'MKD', Decimal('100.00'), date(2026, 3, 6), True))
        self.assertIn('Ndryshuar', p.shenime)
        # lloji "Zeqati" e shënon vetë si zekat, edhe pa kutizën
        forma.update(lloji='Zeqati', eshte_zekat='')
        p.eshte_zekat = False
        p.save()
        self.client.post(reverse('ndrysho_pagese_fondi', args=[p.pk]), forma)
        p.refresh_from_db()
        self.assertTrue(p.eshte_zekat)
        # stafi nuk mund ta ndryshojë
        staf = User.objects.create_user('staf', password='x')
        ProfilStafi.objects.create(user=staf, rol='STAF', mund_regjistrojë_pagesa=True)
        self.client.force_login(staf)
        self.assertRedirects(self.client.get(reverse('ndrysho_pagese_fondi', args=[p.pk])),
                             reverse('detaje_pagesa_fondi', args=[p.pk]))

    def test_fatura_e_prishur(self):
        from . import raporti
        from .models import FaturaEPrishur
        for nr in ('046386', '046389'):
            PagesaAntaresia.objects.create(blloku='1100', nr_fatures=nr, shtepia=self.sh, shuma_paguar=Decimal('70'),
                                           viti=2026, data_pageses=date(2026, 3, 1), arktar=self.admin)
        self.assertEqual(raporti.fletorja_e_bllokut('1100')[2], ['046387', '046388'])
        url = reverse('fletorja_bllokut') + '?lloji=antaresia&blloku=1100'
        self.assertContains(self.client.get(url), 'Shëno faturë të prishur')
        # varg numrash; 046389 ka pagesë, nuk shënohet
        self.client.post(url, {'shto_prishur': '1', 'lloji_prishur': 'antaresia', 'blloku_prishur': '1100',
                               'nr_nga': '046387', 'nr_deri': '046389', 'arsyeja': 'shkruar gabim'})
        self.assertEqual(sorted(FaturaEPrishur.objects.values_list('nr_fatures', flat=True)), ['046387', '046388'])
        rreshtat, totali, mungojne = raporti.fletorja_e_bllokut('1100')
        self.assertEqual(mungojne, [])
        self.assertEqual([r['nr_fatures'] for r in rreshtat], ['046386', '046387', '046388', '046389'])
        self.assertEqual(totali.nr, 2)
        self.assertContains(self.client.get(url), 'E PRISHUR')
        for formati in ('pdf', 'excel'):
            self.assertEqual(self.client.get(url + '&eksporto=' + formati).status_code, 200)
        # me numrin e prishur nuk regjistrohet pagesë
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1100', 'nr_fatures': '046387', 'shtepia': self.sh.pk, 'viti': 2025, 'viti_deri': 2025,
            'data_pageses': '2026-03-02', 'shuma_hyrese': '50', 'monedha': 'EUR', 'kursi': '61.5'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'E PRISHUR')
        # bllok vetëm me fatura të prishura del në listë; heqja e shënimit
        self.client.post(url, {'shto_prishur': '1', 'lloji_prishur': 'varrezat', 'blloku_prishur': '2200', 'nr_nga': '000001'})
        self.assertIn('2200', dict(raporti.blloqet('varrezat')))
        f = FaturaEPrishur.objects.get(nr_fatures='046387')
        self.client.post(url, {'hiq_prishur': f.pk})
        self.assertFalse(FaturaEPrishur.objects.filter(pk=f.pk).exists())

    def test_dashboardi_i_antaresise(self):
        from . import analiza
        PagesaAntaresia.objects.create(shtepia=self.sh, shuma_paguar=Decimal('120'), monedha='EUR', shuma_monedhe=Decimal('120'),
                                       viti=2025, viti_deri=2026, data_pageses=date(2026, 3, 10), arktar=self.admin)
        a = analiza.antaresia(2026)
        self.assertEqual(a['mujore']['tani'][2], 120.0)
        self.assertEqual(a['sezoni']['i_forti'], 'Mars')
        self.assertEqual([p['viti'] for p in a['per_vitet']], [2025, 2026])
        self.assertEqual(a['kpi']['borxh_i_vjeter'], 60.0)
        mb = {m['viti']: m for m in a['mbulimi']}
        self.assertEqual((mb[2024]['paguar'], mb[2025]['paguar'], mb[2026]['paguar']), (1, 1, 1))   # 2024 nga historia
        r = self.client.get(reverse('dashboard') + '?viti=2026')
        self.assertContains(r, 'id="gKryesor"')
        self.assertContains(r, 'id="te-dhenat-bi"')
        f = analiza.faktet_antaresia()
        self.assertEqual(f['pagesat'][0][:2], ['2026-03-10', 120.0])
        self.assertEqual(f['pagesat'][0][4], [[2025, 60.0], [2026, 60.0]])
        self.assertNotIn('Agim', str(f))   # pa emra
        # Fondi
        PagesaFondi.objects.create(nr_fatures='1', lloji='Zeqati', eshte_zekat=True, emri_donatorit='Besnik', mbiemri_donatorit='M',
                                   shuma=Decimal('50'), monedha='EUR', shuma_monedhe=Decimal('50'), data_pageses=date(2026, 3, 13),
                                   arktar=self.admin)
        ff = analiza.faktet_fondi()
        self.assertEqual(ff['hyrjet'][0][:4], ['2026-03-13', 50.0, 0, 1])
        self.assertEqual(ff['llojet'], ['Zeqati'])
        r = self.client.get(reverse('dashboard_fondi'))
        self.assertContains(r, 'id="gUra"')
        self.assertContains(r, 'dashboard_fondi.js')

    def test_powerbi(self):
        self.sh.nr_telefoni_kryesor = '070 999 888'
        self.sh.save()
        PagesaAntaresia.objects.create(shtepia=self.sh, shuma_paguar=Decimal('70'), viti=2026,
                                       data_pageses=date(2026, 3, 10), arktar=self.admin)
        url = reverse('powerbi_csv', args=['antaresia'])
        self.assertEqual(self.client.get(url + '?celesi=').status_code, 404)        # të mbyllura
        self.client.post(reverse('powerbi'), {'veprimi': 'ri'})
        celesi = KonfigurimiSistemit.merr().celesi_powerbi
        self.assertTrue(celesi)
        self.assertContains(self.client.get(reverse('powerbi')), celesi)
        self.client.logout()
        r = self.client.get(url + '?celesi=' + celesi)
        self.assertEqual(r.status_code, 200)
        teksti = r.content.decode('utf-8-sig')
        self.assertTrue(teksti.startswith('pagesa_id,data,viti,muaji'))
        self.assertIn('2026-03-10', teksti)
        self.assertEqual(self.client.get(url + '?celesi=gabim').status_code, 404)
        for emri in ('shtepite', 'antaresia_vitet', 'fondi', 'varrezat', 'harxhimet'):
            self.assertEqual(self.client.get(reverse('powerbi_csv', args=[emri]) + '?celesi=' + celesi).status_code, 200)
        shtepite = self.client.get(reverse('powerbi_csv', args=['shtepite']) + '?celesi=' + celesi).content.decode('utf-8-sig')
        self.assertIn('Agim', shtepite)
        self.assertNotIn('999', shtepite)    # pa telefona


class BlloqetEMyftiniseBorxhlinjteTest(TestCase):
    """Lista e blloqeve të Myftinisë (importi, datat, lista vs aplikacioni) dhe lista Word e borxhlinjve."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', emri_prindit='Besim',
                                         mbiemri_kryefamiljarit='Gashi', viti_fillimit_antaresise=2020)

    def _excel(self, rreshtat):
        from io import BytesIO
        from openpyxl import Workbook
        from django.core.files.uploadedfile import SimpleUploadedFile
        from . import blloqet
        wb = Workbook()
        ws = wb.active
        ws.append(blloqet.KOKA_EXCEL)
        for r in rreshtat:
            ws.append(r)
        b = BytesIO()
        wb.save(b)
        return SimpleUploadedFile('blloqet.xlsx', b.getvalue())

    def test_importi_dhe_lista(self):
        from .models import BllokuFaturave
        PagesaAntaresia.objects.create(blloku='1394', nr_fatures='046436', shtepia=self.sh, shuma_paguar=Decimal('100'),
                                       monedha='EUR', shuma_monedhe=Decimal('100'), viti=2026, data_pageses=date(2026, 10, 23),
                                       arktar=self.admin)
        skedari = self._excel([
            [2026, 1, '3297', date(2026, 1, 1), date(2026, 1, 1), 65, 63000, 3040, 4067, ''],
            [2026, 2, '1394', date(2026, 5, 4), None, 59, 68700, 3160, 4280, ''],
            [2026, 3, '1395', '04.05.2026', None, None, None, None, None, 'Po mbushet'],
            [2026, 4, '9999', '31.02.2026', None, None, None, None, None, ''],     # data e gabuar → gabim
        ])
        r = self.client.post(reverse('blloqet') + '?viti=2026', {'veprimi': 'importo', 'skedari': skedari})
        self.assertContains(r, 'Parapamja: 3 blloqe')
        self.assertContains(r, 'Rreshti 5')
        self.assertEqual(BllokuFaturave.objects.count(), 1)    # vetëm 1394, i krijuar vetë nga pagesa
        self.client.post(reverse('blloqet') + '?viti=2026', {'veprimi': 'konfirmo'})
        self.assertEqual(BllokuFaturave.objects.count(), 3)    # 1394 u përditësua, s'u dyfishua
        from . import blloqet
        lista, pa_regjister = blloqet.rreshtat(2026)
        r1394 = next(x for x in lista if x['b'].blloku == '1394')
        self.assertEqual((r1394['totali'], r1394['app_nr'], r1394['app_totali'], r1394['para_totali']),
                         (Decimal('4280'), 1, Decimal('100'), Decimal('4180')))
        self.assertNotIn('1395', [x['b'].blloku for x in lista])        # pa pagesa e pa shifra → te regjistri (rezervë)
        self.assertIn('1395', [x['b'].blloku for x in blloqet.regjistri()['rezerve']])
        s = blloqet.statistika(lista)
        self.assertEqual((s['antare'], s['totali'], s['blloqe'], s['dorezuar']), (124, Decimal('8347'), 2, 1))
        # data e dorëzimit shtohet më vonë
        b = BllokuFaturave.objects.get(blloku='1394')
        r = self.client.post(reverse('blloqet'), {'veprimi': 'ruaj', 'pk': b.pk, 'viti': 2026, 'nr_rendor': 2, 'blloku': '1394',
                                                  'data_marrjes': '2026-05-04', 'data_dorezimit': '2026-11-28', 'antare': 59,
                                                  'shuma_den': '68700', 'shuma_eur': '3160', 'totali_eur': '4280', 'shenime': ''})
        self.assertEqual(r.status_code, 302)
        b.refresh_from_db()
        self.assertEqual(b.data_dorezimit, date(2026, 11, 28))
        r = self.client.get(reverse('blloqet_lista') + '?viti=2026')
        self.assertContains(r, 'Totali antarësi për 2026')
        self.assertContains(self.client.get(reverse('blloqet_statistika') + '?viti=2026'), 'sa shtëpi e kanë paguar çdo vit')
        for formati in ('pdf', 'excel'):
            self.assertEqual(self.client.get(reverse('blloqet') + f'?viti=2026&eksporto={formati}').status_code, 200)
        self.assertEqual(self.client.get(reverse('blloqet') + '?viti=2026&eksporto=pdf&me_pagesat=1').status_code, 200)
        # monitoruesi shikon, por nuk ndryshon
        m = User.objects.create_user('mon', password='x')
        ProfilStafi.objects.create(user=m, rol='MONITORUES')
        self.client.force_login(m)
        r = self.client.get(reverse('blloqet'))
        self.assertEqual(r.status_code, 200)                       # e sheh listën…
        self.assertNotContains(r, 'Ruaj në rezervë')               # …por pa forma ndryshimi
        self.assertNotContains(r, 'Shëno dokumentin vjetor')
        self.client.post(reverse('blloqet'), {'veprimi': 'fshi', 'pk': b.pk})
        self.assertTrue(BllokuFaturave.objects.filter(pk=b.pk).exists())

    def test_borxhlinjte_word_dhe_kolona(self):
        from io import BytesIO
        from docx import Document
        Shtepia.objects.create(nr_shtepise='0002', emri_kryefamiljarit='Dritan', mbiemri_kryefamiljarit='Hoxha',
                               viti_fillimit_antaresise=timezone.now().year)   # vetëm 1 vit borxh
        r = self.client.get(reverse('puna_antaresia'))
        self.assertContains(r, 'data-borxh=')
        self.assertContains(r, 'Word: borxhlinjtë')
        r = self.client.get(reverse('borxhlinjte_word') + '?min=2')
        self.assertEqual(r.status_code, 200)
        teksti = '\n'.join(c.text for t in Document(BytesIO(r.content)).tables for row in t.rows for c in row.cells)
        self.assertIn('Agim Besim Gashi', teksti)       # emri i plotë
        self.assertNotIn('Dritan', teksti)              # ka vetëm 1 vit borxh


class CikliIBllokutTest(TestCase):
    """Blloku merret (rezervë) → mbushet me pagesa → mbyllet te nr i fundit → sugjerohet blloku i radhës → dorëzohet."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', mbiemri_kryefamiljarit='Gashi',
                                         viti_fillimit_antaresise=2026)

    def _paguaj(self, nr, shuma='50', monedha='EUR', blloku='1395'):
        return self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': blloku, 'nr_fatures': nr, 'shtepia': self.sh.pk, 'viti': 2026, 'viti_deri': 2026,
            'data_pageses': '2026-11-20', 'shuma_hyrese': shuma, 'monedha': monedha, 'kursi': '61.5'}, follow=True)

    def test_cikli(self):
        from . import blloqet
        from .models import BllokuFaturave
        for blloku, nga, deri in (('1395', '046501', '046503'), ('1435', '046551', '046600')):
            self.client.post(reverse('blloqet'), {'veprimi': 'merr', 'lloji': 'antaresia', 'blloku': blloku, 'nr_nga': nga,
                                                  'nr_deri': deri, 'data_marrjes': '2026-11-01', 'shenime': ''})
        b = BllokuFaturave.objects.get(blloku='1395')
        self.assertEqual(blloqet.gjendja(b)['statusi'], 'rezerve')
        self.assertContains(self.client.get(reverse('blloqet')), 'Në rezervë')
        # forma sugjeron bllokun e parë në rezervë
        r = self.client.get(reverse('shto_pagese_antaresia'))
        self.assertEqual((r.context['form'].initial['blloku'], r.context['form'].initial['nr_fatures']), ('1395', '046501'))
        self._paguaj('046501')
        self.assertEqual(blloqet.gjendja(b)['statusi'], 'perdorim')
        self.sh.viti_fillimit_antaresise = 2025
        self.sh.save()
        self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1395', 'nr_fatures': '046502', 'shtepia': self.sh.pk, 'viti': 2025, 'viti_deri': 2025,
            'data_pageses': '2026-11-21', 'shuma_hyrese': '3075', 'monedha': 'MKD', 'kursi': '61.5'})
        Shtepia.objects.create(nr_shtepise='0002', emri_kryefamiljarit='Besim', mbiemri_kryefamiljarit='Hoxha')
        sh2 = Shtepia.objects.get(nr_shtepise='0002')
        r = self.client.post(reverse('shto_pagese_antaresia'), {
            'blloku': '1395', 'nr_fatures': '046503', 'shtepia': sh2.pk, 'viti': 2026, 'viti_deri': 2026,
            'data_pageses': '2026-11-22', 'shuma_hyrese': '70', 'monedha': 'EUR', 'kursi': '61.5'}, follow=True)
        self.assertContains(r, 'Blloku 1395 u mbush')
        self.assertContains(r, 'Pagesa e radhës: blloku 1435 nr 046551')
        g = blloqet.gjendja(b)
        self.assertEqual((g['statusi'], g['pagesa'], g['den'], g['eur']), ('mbushur', 3, Decimal('3075'), Decimal('120')))
        r = self.client.get(reverse('shto_pagese_antaresia'))
        self.assertEqual((r.context['form'].initial['blloku'], r.context['form'].initial['nr_fatures']), ('1435', '046551'))
        # faqja e bllokut dhe evidenca PDF
        r = self.client.get(reverse('blloku_detaje', args=[b.pk]))
        self.assertContains(r, 'Dorëzimi në Myftini')
        self.assertEqual(self.client.get(reverse('fletorja_bllokut') + '?lloji=antaresia&blloku=1395&eksporto=pdf').status_code, 200)
        # dorëzimi: eurot u këmbyen, gjithsej den, 5%
        self.client.post(reverse('blloku_detaje', args=[b.pk]), {
            'veprimi': 'dorezo', 'data_dorezimit': '2026-12-02', 'kembimi_den': '7350', 'dorezuar_den': '10425',
            'kthyer_den': '521', 'nr_nga': '046501', 'nr_deri': '046503', 'data_marrjes': '2026-11-01', 'shenime': ''})
        b.refresh_from_db()
        self.assertEqual((b.viti_i_listes, b.dorezuar_den, b.kthyer_den), (2026, Decimal('10425'), Decimal('521')))
        lista, _ = blloqet.rreshtat(2026)
        self.assertEqual([r['b'].blloku for r in lista], ['1395'])     # 1435 është ende në rezervë
        self.assertEqual(blloqet.statistika(lista)['kthyer_den'], Decimal('521'))
        # i dorëzuar në janar → lista e vitit tjetër
        b.data_dorezimit = date(2027, 1, 5)
        b.save()
        self.assertEqual(b.viti_i_listes, 2027)
        self.assertEqual(blloqet.rreshtat(2026)[0], [])


class RenditjaABCTest(TestCase):
    """Shtëpitë shfaqen sipas alfabetit shqip (emri, prindi, mbiemri), jo sipas numrit."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        for nr, emri in (('0001', 'Xhevat'), ('0002', 'Shaban'), ('0003', 'Agim'), ('0004', 'Sylejman'), ('0005', 'Çlirim')):
            Shtepia.objects.create(nr_shtepise=nr, emri_kryefamiljarit=emri, mbiemri_kryefamiljarit='Test')

    def test_listat_dhe_zgjedhja(self):
        pritet = ['Agim', 'Çlirim', 'Sylejman', 'Shaban', 'Xhevat']
        r = self.client.get(reverse('puna_antaresia'))
        self.assertEqual([sh.emri_kryefamiljarit for sh in r.context['shtepite']], pritet)
        r = self.client.get(reverse('lista_shtepive'))
        self.assertEqual([sh.emri_kryefamiljarit for sh in r.context['shtepite']], pritet)
        r = self.client.get(reverse('shto_pagese_antaresia'))
        etiketat = [str(e[1]) for e in r.context['form'].fields['shtepia'].choices][1:]
        self.assertEqual([e.split()[0] for e in etiketat], pritet)
        self.assertContains(r, 'Agim Test — #0003')



class StafiIRiVetemShikimTest(TestCase):
    def test_roli_i_paracaktuar(self):
        from .forms import StafForm
        self.assertEqual(StafForm().fields['rol'].initial or StafForm().initial.get('rol') or
                         ProfilStafi._meta.get_field('rol').default, 'MONITORUES')


class RenditjaSipasBllokutDheEvidencaPersonaveTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def _pagese(self, sh, blloku, nr, dita):
        return PagesaAntaresia.objects.create(blloku=blloku, nr_fatures=nr, shtepia=sh, shuma_paguar=Decimal('70'),
                                              viti=2026, viti_deri=2026, data_pageses=date(2026, 11, dita), arktar=self.admin)

    def test_renditja_sipas_bllokut(self):
        sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B',
                                    nr_telefoni_kryesor='070111222')
        # blloku 1395 u përdor i pari, pastaj 1435; numrat jo me radhë sipas datës
        self._pagese(sh, '1395', '046500', 20)
        self._pagese(sh, '1395', '046467', 9)
        self._pagese(sh, '1435', '046551', 29)
        r = self.client.get(reverse('lista_pagesa_antaresia') + '?viti=2026')
        self.assertEqual([p.nr_fatures for p in r.context['pagesat']], ['046467', '046500', '046551'])
        self.assertContains(r, 'Blloku <strong>1395</strong>')
        self.assertContains(r, 'Blloku <strong>1435</strong>')
        r = self.client.get(reverse('puna_hyrese') + '?prej=2026-01-01&deri=2026-12-31')
        self.assertEqual([x['p'].nr_fatures for x in r.context['rreshtat']], ['046467', '046500', '046551'])
        self.assertContains(r, 'Blloku <strong>1395</strong> · Antarësia')
        r = self.client.get(reverse('lista_pagesa_antaresia') + '?viti=2026&rendi=data')   # si më parë
        self.assertEqual([p.nr_fatures for p in r.context['pagesat']], ['046551', '046500', '046467'])
        self.assertNotContains(r, 'rresht-blloku')

    def test_evidenca_e_personave(self):
        Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='Agim', mbiemri_kryefamiljarit='Gashi',
                               emri_prindit='Ali', nr_telefoni_kryesor='070111222', email='a@example.com')
        Shtepia.objects.create(nr_shtepise='0002', emri_kryefamiljarit='Besim', mbiemri_kryefamiljarit='Hoxha',
                               nr_telefoni_kryesor='0041791234567')
        Shtepia.objects.create(nr_shtepise='0003', emri_kryefamiljarit='Dritan', mbiemri_kryefamiljarit='Shala',
                               nr_telefoni_kryesor='12')                    # i shkruar gabim
        Shtepia.objects.create(nr_shtepise='0004', emri_kryefamiljarit='Ermal', mbiemri_kryefamiljarit='Krasniqi')
        r = self.client.get(reverse('dashboard_personat'))
        a = r.context['a']
        self.assertEqual((a['n'], a['me_tel'], a['me_sms'], a['me_email'], a['pa_kontakt']), (4, 3, 2, 1, 1))
        listat = {k: [sh.nr_shtepise for sh in v] for k, _, v in a['listat']}
        self.assertEqual(listat['tel_pavlefshem'], ['0003'])
        self.assertEqual(listat['pa_kontakt'], ['0004'])
        self.assertEqual(listat['pa_prind'], ['0002', '0003', '0004'])
        self.assertIn(('🇨🇭 Zvicër', 1), a['shtetet'])
        r = self.client.get(reverse('dashboard_personat') + '?lista=pa_kontakt&eksporto=excel')
        self.assertIn('evidenca_pa_kontakt', r['Content-Disposition'])
        # monitoruesi nuk e hap
        m = User.objects.create_user('mon', password='x')
        ProfilStafi.objects.create(user=m, rol='MONITORUES')
        self.client.force_login(m)
        self.assertEqual(self.client.get(reverse('dashboard_personat')).status_code, 302)


class FondiSipasPeriudhesDheLlogariaMyftiniseTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def _dhurate(self, blloku, nr, data, shuma='100'):
        return PagesaFondi.objects.create(blloku=blloku, nr_fatures=nr, lloji='Fond Xhamie', emri_donatorit='Agim',
                                          mbiemri_donatorit='Gashi', shuma=Decimal(shuma), monedha='EUR',
                                          shuma_monedhe=Decimal(shuma), data_pageses=data, arktar=self.admin)

    def test_periudhat_dhe_blloqet(self):
        from .models import Harxhimi
        from . import fondi
        self._dhurate('1110', '000002', date(2026, 2, 10))
        self._dhurate('1110', '000001', date(2026, 2, 3))
        self._dhurate('1111', '000051', date(2026, 2, 20), '50')
        self._dhurate('1111', '000052', date(2026, 5, 2), '30')
        Harxhimi.objects.create(nr_fatures='1/26', marresi='EVN', lloji='Rrymë', burimi='FONDI', shuma_eur=Decimal('40'),
                                monedha='EUR', shuma_monedhe=Decimal('40'), viti=2026, data_pageses=date(2026, 2, 25), arktar=self.admin)
        t1 = fondi.periudha('t', 2026, 1)
        self.assertEqual((t1['t_hyra'].eur, t1['t_dalje'].eur, t1['fundi'].eur), (Decimal('250'), Decimal('40'), Decimal('210')))
        shkurti = t1['muajt'][1]
        self.assertEqual([r['fatura'].split()[-1] for r in shkurti['hyrat']], ['000001', '000002', '000051'])
        self.assertEqual([r['bllok_i_ri']['blloku'] for r in shkurti['hyrat'] if r['bllok_i_ri']], ['1110', '1111'])
        self.assertEqual([(b['blloku'], b['sa'], b['totali'].eur) for b in t1['blloqet']],
                         [('1110', 2, Decimal('200')), ('1111', 1, Decimal('50'))])
        self.assertEqual(t1['llojet_dalje'][0][0], 'Rrymë')
        g1 = fondi.periudha('g', 2026, 1)
        self.assertEqual((len(g1['permbledhja']), g1['t_hyra'].eur), (6, Decimal('280')))
        sh = fondi.periudha('sh', 2026, viti_nga=2025)
        self.assertEqual([x['emri'] for x in sh['permbledhja']], ['2025', '2026'])
        self.assertFalse(sh['me_hollesi'])
        r = self.client.get(reverse('fletorja_fondit'), {'periudha': 't', 'viti': 2026, 'nr': 1})
        self.assertContains(r, 'Tremujori 1 (Jan–Mar) 2026')
        self.assertContains(r, 'Blloku <strong>1110</strong>')
        self.assertContains(r, 'GJENDJA NË FUND TË PERIUDHËS')
        for periudha in ('m', 't', 'g', 'v', 'sh'):
            for formati in ('pdf', 'excel'):
                r = self.client.get(reverse('fletorja_fondit'), {'periudha': periudha, 'viti': 2026, 'nr': 1,
                                                                 'viti_nga': 2025, 'eksporto': formati})
                self.assertEqual(r.status_code, 200, (periudha, formati))

    def test_llogaria_vjetore_e_myftinise(self):
        import shutil
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import LlogariaMyftinise
        media = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media):
                dok = SimpleUploadedFile('llogaria.pdf', b'%PDF-1.4 prove', content_type='application/pdf')
                r = self.client.post(reverse('blloqet') + '?lloji=antaresia&viti=2026', {
                    'veprimi': 'llogaria', 'viti': 2026, 'data_dokumentit': '2026-12-20', 'rrogat_den': '540000',
                    'kontributet_den': '210000', 'tjera_den': '0', 'pershkrimi': 'Imami dhe mualimi', 'shenime': '',
                    'dokumenti': dok})
                self.assertEqual(r.status_code, 302)
                ll = LlogariaMyftinise.objects.get(viti=2026)
                self.assertEqual(ll.gjithsej_den, Decimal('750000'))
                r = self.client.get(reverse('blloqet_lista') + '?lloji=antaresia&viti=2026')
                self.assertContains(r, 'Pasqyra e vitit 2026 me Myftininë')
                self.assertContains(r, 'Rrogat e hoxhallarëve')
                self.assertContains(r, '750.000 den')
                r = self.client.get(reverse('dokumenti_myftinise', args=[ll.pk]))
                self.assertEqual(b''.join(r.streaming_content), b'%PDF-1.4 prove')
                r.close()
                self.assertEqual(self.client.get(reverse('blloqet') + '?viti=2026&eksporto=pdf').status_code, 200)
                # monitoruesi e sheh pasqyrën dhe dokumentin, por nuk ndryshon
                m = User.objects.create_user('mon', password='x')
                ProfilStafi.objects.create(user=m, rol='MONITORUES')
                self.client.force_login(m)
                r = self.client.get(reverse('dokumenti_myftinise', args=[ll.pk]))
                self.assertEqual(r.status_code, 200)
                r.close()
                r = self.client.get(reverse('blloqet_lista') + '?lloji=antaresia&viti=2026')
                self.assertContains(r, 'Rrogat e hoxhallarëve')
                self.assertNotContains(r, 'Ruaj llogarinë')
                self.client.post(reverse('blloqet'), {'veprimi': 'llogaria', 'viti': 2026, 'rrogat_den': '1'})
                self.assertEqual(LlogariaMyftinise.objects.get(viti=2026).rrogat_den, Decimal('540000'))
                ll.delete()
        finally:
            shutil.rmtree(media, ignore_errors=True)



class BlloqetEBrendshmeDheVitetTest(TestCase):
    """Fondi / varrezat: blloku dorëzohet, paratë mbeten në xhami (pa këmbim, pa 5%); antarësia: vitet dhe totali në den."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_blloku_i_fondit_dhe_i_antaresise(self):
        from io import BytesIO
        from pypdf import PdfReader
        from .models import BllokuFaturave
        PagesaFondi.objects.create(blloku='1110', nr_fatures='000001', lloji='Fond Xhamie', emri_donatorit='Agim',
                                   mbiemri_donatorit='Gashi', shuma=Decimal('100'), monedha='EUR', shuma_monedhe=Decimal('100'),
                                   data_pageses=date(2026, 11, 2), arktar=self.admin)
        bf = BllokuFaturave.objects.get(lloji='fondi', blloku='1110')
        r = self.client.get(reverse('blloku_detaje', args=[bf.pk]))
        self.assertContains(r, 'paratë mbeten në arkën e xhamisë')
        self.assertNotContains(r, 'Na u kthyen (5%)')
        self.assertContains(r, 'Evidenca e brendshme (PDF)')
        pdf = self.client.get(reverse('fletorja_bllokut') + '?lloji=fondi&blloku=1110&eksporto=pdf').content
        teksti = PdfReader(BytesIO(pdf)).pages[0].extract_text()
        self.assertIn('Evidencë e brendshme', teksti)
        self.assertIn('Kryetari i Këshillit', teksti)
        self.assertNotIn('për këmbim', teksti)
        # antarësia: vitet e paguara dhe totali në den pas këmbimit
        sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B')
        PagesaAntaresia.objects.create(blloku='1395', nr_fatures='046501', shtepia=sh, shuma_paguar=Decimal('120'), monedha='EUR',
                                       shuma_monedhe=Decimal('120'), viti=2025, viti_deri=2026, data_pageses=date(2026, 11, 3),
                                       arktar=self.admin)
        PagesaAntaresia.objects.create(blloku='1395', nr_fatures='046502', shtepia=sh, shuma_paguar=Decimal('65'), monedha='MKD',
                                       shuma_monedhe=Decimal('4000'), shuma_mkd=Decimal('4000'), viti=2027, viti_deri=2027,
                                       data_pageses=date(2026, 11, 4), arktar=self.admin)
        ba = BllokuFaturave.objects.get(lloji='antaresia', blloku='1395')
        ba.kembimi_den = Decimal('7380')
        ba.save()
        r = self.client.get(reverse('blloku_detaje', args=[ba.pk]))
        self.assertEqual(r.context['vite'], 3)
        self.assertEqual(r.context['gjithsej_den'], Decimal('11380'))
        self.assertContains(r, 'Gjithsej në den (pas këmbimit)')


class VarrezatTekstiDheListaShpejteTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_varrezat_pa_nga_2027_deri_2026(self):
        viti = timezone.now().year
        sh = Shtepia.objects.create(nr_shtepise='0001', emri_kryefamiljarit='A', mbiemri_kryefamiljarit='B',
                                    viti_fillimit_varrezave=viti + 1)
        r = self.client.get(reverse('detaje_shtepia', args=[sh.pk]))
        self.assertContains(r, f'Detyrimi për varrezat fillon nga viti {viti + 1}')
        self.assertNotContains(r, f'nga {viti + 1} deri {viti}')

    def test_lista_e_antaresise(self):
        Shtepia.objects.create(nr_shtepise='0007', emri_kryefamiljarit='Agim', emri_prindit='Ali & <b>',
                               mbiemri_kryefamiljarit='Gashi', viti_fillimit_antaresise=timezone.now().year - 1)
        r = self.client.get(reverse('puna_antaresia'))
        self.assertContains(r, 'data-hap=')
        self.assertContains(r, 'Ali &amp; &lt;b&gt;')        # emrat escapohen
        self.assertContains(r, '<span class="borxh-vite shume">2 vite</span>')
        self.assertContains(r, 'href="/shtepite/')


class BlloqetEReTest(TestCase):
    """Blloqet e ndara në faqe; bllok "Fond" i pavendosur që merr llojin nga pagesa e parë; arkivi; monitoruesi."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)

    def test_fondi_i_pavendosur_dhe_faqet(self):
        from . import blloqet
        from .models import BllokuFaturave
        r = self.client.post(reverse('blloqet_i_ri'), {'veprimi': 'merr', 'lloji': 'fond', 'blloku': '3503', 'qellimi': 'Mirëmbajtje',
                                                        'nr_nga': '350101', 'nr_deri': '350150', 'data_marrjes': '2026-12-01',
                                                        'shenime': '', 'edhe_nje': '1'})
        self.assertRedirects(r, reverse('blloqet_i_ri') + '?si=fond', fetch_redirect_response=False)
        b = BllokuFaturave.objects.get(blloku='3503')
        self.assertEqual((b.lloji, b.qellimi), ('fond', 'Mirëmbajtje'))
        # i njëjti nr te fondi i xhamisë refuzohet (e njëjta seri)
        r = self.client.post(reverse('blloqet_i_ri'), {'veprimi': 'merr', 'lloji': 'fondi', 'blloku': '3503', 'data_marrjes': '2026-12-01'})
        self.assertContains(r, 'është regjistruar tashmë')
        self.assertEqual(BllokuFaturave.objects.count(), 1)
        # faqet hapen
        for emri in ('blloqet', 'blloqet_i_ri', 'blloqet_lista', 'blloqet_arkivi', 'blloqet_statistika', 'blloqet_plotesimi'):
            self.assertEqual(self.client.get(reverse(emri)).status_code, 200, emri)
        self.assertContains(self.client.get(reverse('blloqet')), 'Mirëmbajtje')
        self.assertEqual(self.client.get(reverse('blloku_detaje', args=[b.pk])).status_code, 200)
        # blloku "Fond" sugjerohet te dhurimet e fondit dhe bëhet "fondi" me pagesën e parë
        r = self.client.get(reverse('shto_pagese_fondi'))
        self.assertEqual((r.context['form'].initial['blloku'], r.context['form'].initial['nr_fatures']), ('3503', '350101'))
        PagesaFondi.objects.create(blloku='3503', nr_fatures='350101', lloji='Fond Xhamie', emri_donatorit='Agim',
                                   mbiemri_donatorit='Gashi', shuma=Decimal('50'), monedha='EUR', shuma_monedhe=Decimal('50'),
                                   data_pageses=date(2026, 12, 2), arktar=self.admin)
        self.assertEqual(BllokuFaturave.objects.count(), 1)              # s'u krijua bllok i dytë
        b.refresh_from_db()
        self.assertEqual(b.lloji, 'fondi')
        self.assertEqual(blloqet.gjendja(b)['statusi'], 'perdorim')
        self.assertIn('3503', [r['b'].blloku for r in blloqet.arkivi()])
        r = self.client.get(reverse('blloqet_lista') + '?lloji=fondi&viti=2026')
        self.assertContains(r, 'evidencë e brendshme')
        self.assertContains(r, 'Totali pagesa për 2026')

    def test_monitoruesi(self):
        m = User.objects.create_user('mon', password='x')
        ProfilStafi.objects.create(user=m, rol='MONITORUES')
        self.client.force_login(m)
        for emri in ('blloqet', 'blloqet_lista', 'blloqet_arkivi', 'blloqet_statistika'):
            self.assertEqual(self.client.get(reverse(emri)).status_code, 200, emri)
        for emri in ('blloqet_i_ri', 'blloqet_plotesimi'):
            self.assertEqual(self.client.get(reverse(emri)).status_code, 302, emri)
        r = self.client.get(reverse('blloqet'))
        self.assertNotContains(r, 'Shëno bllok të marrë')


class LetraPerNjeShtepiTest(TestCase):
    """Te faqja e shtëpisë: letra "Informim" për borxhin vetëm për atë shtëpi (Word / PDF)."""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        viti = timezone.localdate().year
        self.sh = Shtepia.objects.create(nr_shtepise='0589', emri_kryefamiljarit='Jusuf', emri_prindit='Nuri',
                                         mbiemri_kryefamiljarit='Jashari', viti_fillimit_antaresise=viti - 2)
        self.pa_borxh = Shtepia.objects.create(nr_shtepise='0590', emri_kryefamiljarit='Besim', mbiemri_kryefamiljarit='Hoxha',
                                               viti_fillimit_antaresise=viti, paguar_deri_viti=viti)

    def test_letra(self):
        from io import BytesIO
        from docx import Document
        r = self.client.get(reverse('detaje_shtepia', args=[self.sh.pk]))
        self.assertContains(r, 'Letër për borxh (3 vite)')
        self.assertContains(r, 'id="dialogLetra"')
        r = self.client.get(reverse('letrat_borxh') + f'?shtepi={self.sh.pk}&veprimi=word&afati=31.01.2027')
        self.assertEqual(r.status_code, 200)
        self.assertIn('letra_informim_0589.docx', r['Content-Disposition'])
        teksti = '\n'.join(c.text for t in Document(BytesIO(r.content)).tables for row in t.rows for c in row.cells)
        self.assertIn('Jusuf', teksti)
        self.assertEqual(teksti.count('Informim'), 1)            # vetëm një letër
        r = self.client.get(reverse('letrat_borxh') + f'?shtepi={self.sh.pk}&veprimi=pdf')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        # shtëpia pa borxh: kthehet te faqja e saj me paralajmërim, pa buton
        self.assertNotContains(self.client.get(reverse('detaje_shtepia', args=[self.pa_borxh.pk])), 'id="dialogLetra"')
        r = self.client.get(reverse('letrat_borxh') + f'?shtepi={self.pa_borxh.pk}&veprimi=word')
        self.assertRedirects(r, reverse('detaje_shtepia', args=[self.pa_borxh.pk]), fetch_redirect_response=False)


class KasafortatTest(TestCase):
    """Paratë e kasafortave hyjnë në Fond si një faturë (edhe me disa monedha), pa shtëpi dhe pa donator."""

    def setUp(self):
        from .models import Kasaforta
        self.admin = User.objects.create_user('admin', password='x', first_name='A', last_name='B')
        ProfilStafi.objects.create(user=self.admin, rol='ADMIN')
        self.client.force_login(self.admin)
        self.k = Kasaforta.objects.get()      # një profil i vetëm, nga migrimi

    def _hap(self, url='', **ndryshime):
        te_dhenat = {'veprimi': 'hapja', 'kasaforta': self.k.pk, 'data': '2026-12-11', 'pranishem': 'Arketari, Kryetari',
                     'den': '10050', 'eur': '30'}
        te_dhenat.update(ndryshime)
        return self.client.post(reverse('kasafortat') + url, te_dhenat, follow=True)

    def _dhurim(self, nr, blloku='3502'):
        return PagesaFondi.objects.create(
            blloku=blloku, nr_fatures=nr, lloji='Fond Xhamie', emri_donatorit='Agim', mbiemri_donatorit='Gashi',
            shuma=Decimal('50'), monedha='EUR', shuma_monedhe=Decimal('50'), data_pageses=date(2026, 12, 2), arktar=self.admin)

    def test_nje_fature_me_dy_monedha(self):
        from io import BytesIO
        from pypdf import PdfReader
        from . import analiza, blloqet, fondi
        from .models import BllokuFaturave, HapjaKasafortes, totalet_sipas_monedhes
        self._dhurim('116720')
        form = self.client.get(reverse('kasafortat')).context['form']          # blloku aktual dhe numri i radhës
        self.assertEqual((form.initial['blloku'], form.initial['nr_fatures'], form.initial['kasaforta']), ('3502', '116721', self.k.pk))
        r = self._hap(blloku='3502', nr_fatures='116721')
        self.assertContains(r, '10.050 den + 30 €')
        h = HapjaKasafortes.objects.get()
        p = h.pagesat.get()
        self.assertEqual((h.nr_tekst, p.fatura_tekst, p.lloji, p.shtepia), ('1/26', 'Bllok 3502 nr 116721', 'Kasaforta', None))
        self.assertEqual(p.shuma, sum(x[2] for x in p.pjeset()))
        self.assertEqual(p.shuma_origjinale, '10.050 den + 30 €')
        # totalet kudo: fletorja e fondit, blloku, dashboardi
        m = fondi.muaji(2026, 12)
        self.assertEqual((m['t_hyra'].shumat['MKD'], m['t_hyra'].shumat['EUR']), (Decimal('10050'), Decimal('80')))
        t = totalet_sipas_monedhes(PagesaFondi.objects.all())
        self.assertEqual((t['MKD'], t['EUR']), (Decimal('10050'), Decimal('80')))
        g = blloqet.gjendja(BllokuFaturave.objects.get(blloku='3502'))
        self.assertEqual((g['pagesa'], g['den'], g['eur'], g['i_radhes']), (2, Decimal('10050'), Decimal('80'), '116722'))
        self.assertEqual(sorted(x[7] for x in analiza.faktet_fondi()['hyrjet']), [30, 50, 10050])
        teksti = PdfReader(BytesIO(self.client.get(reverse('procesverbali_kasafortes', args=[h.pk])).content)).pages[0].extract_text()
        self.assertIn('10.050 den', teksti)
        self.assertIn('30 €', teksti)
        self.assertIn('116721', teksti)
        for url in (reverse('lista_pagesa_fondi'), p.get_absolute_url(), reverse('fatura_fondi_pdf', args=[p.pk]),
                    reverse('dashboard_fondi'), reverse('puna_hyrese'), reverse('fletorja_fondit') + '?periudha=v&viti=2026',
                    reverse('fletorja_bllokut') + '?lloji=fondi&blloku=3502'):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_ndryshimi(self):
        from .models import HapjaKasafortes
        self._dhurim('116720')
        self._hap(blloku='', nr_fatures='')                                     # u regjistrua pa bllok
        h = HapjaKasafortes.objects.get()
        p = h.pagesat.get()
        self.assertEqual(p.nr_fatures, 'KAS-26-01')
        r = self.client.get(reverse('ndrysho_pagese_fondi', args=[p.pk]))        # te Kasafortat, jo te forma e donacionit
        self.assertRedirects(r, reverse('kasafortat') + f'?hapja={h.pk}#forma', fetch_redirect_response=False)
        r = self.client.get(reverse('kasafortat') + f'?hapja={h.pk}')
        self.assertContains(r, 'Vendos të radhës: 3502 nr 116721')
        PagesaFondi.objects.filter(pk=p.pk).update(shuma=Decimal('199'))         # kursi i atëhershëm
        self._hap(f'?hapja={h.pk}', blloku='3502', nr_fatures='116721')          # shuma e njëjtë → vlera në € nuk preket
        p.refresh_from_db()
        self.assertEqual((p.fatura_tekst, p.shuma, HapjaKasafortes.objects.count()), ('Bllok 3502 nr 116721', Decimal('199'), 1))
        self.assertIn('ishte KAS-26-01, 10.050 den + 30 €', p.shenime)
        self.assertContains(self._hap(f'?hapja={h.pk}', blloku='3502', nr_fatures='116720'), 'regjistruar tashmë')
        self._hap(f'?hapja={h.pk}', blloku='3502', nr_fatures='116721', eur='35')
        p.refresh_from_db()
        self.assertEqual(p.shuma_origjinale, '10.050 den + 35 €')
        # emri i kasafortës ndryshon edhe te fondi; fshirja heq edhe hyrjen
        self.client.post(reverse('kasafortat') + f'?ndrysho={self.k.pk}', {'veprimi': 'kasaforta', 'emri': 'Kutia', 'vendndodhja': '', 'aktive': 'on'})
        p.refresh_from_db()
        self.assertEqual(p.emri_donatorit, 'Kutia')
        self.client.post(reverse('kasafortat'), {'veprimi': 'fshi', 'pk': h.pk})
        self.assertEqual(PagesaFondi.objects.count(), 1)

    def test_kontrollet(self):
        self.assertContains(self._hap(den='', eur=''), 'së paku një shumë')
        self.assertContains(self._hap(blloku='3503'), 'ose lërini të dyja bosh')
        self.assertContains(self._hap(data='2099-01-01'), 'në të ardhmen')
        self.assertEqual(PagesaFondi.objects.count(), 0)

    def test_migrimi_bashkon_monedhat(self):
        from importlib import import_module
        from django.apps import apps
        from .models import HapjaKasafortes
        h = HapjaKasafortes.objects.create(kasaforta=self.k, numri=1, data=date(2026, 12, 12), pranishem='A', arktar=self.admin)
        for nr, mon, sh, mkd, eur in (('DEN', 'MKD', '10050', '10050', '163.41'), ('EUR', 'EUR', '30', '1845', '30')):
            PagesaFondi.objects.create(hapja=h, nr_fatures=f'KAS-26-01-{nr}', lloji='Kasaforta', emri_donatorit='K', monedha=mon,
                                       shuma_monedhe=Decimal(sh), shuma_mkd=Decimal(mkd), shuma=Decimal(eur),
                                       data_pageses=h.data, arktar=self.admin)
        import_module('xhamia.migrations.0037_kasaforta_nje_fature').nje_fature_per_hapje(apps, None)
        p = PagesaFondi.objects.get()
        self.assertEqual((p.nr_fatures, p.shuma, p.shuma_mkd, p.shuma_origjinale),
                         ('KAS-26-01', Decimal('193.41'), Decimal('11895'), '10.050 den + 30 €'))

    def test_lejet(self):
        from .models import HapjaKasafortes
        self._hap()
        h = HapjaKasafortes.objects.get()
        for rol, sheh in (('MONITORUES', True), ('STAF', False)):
            u = User.objects.create_user(rol, password='x')
            ProfilStafi.objects.create(user=u, rol=rol)
            self.client.force_login(u)
            r = self.client.get(reverse('kasafortat'))
            self.assertEqual(r.status_code, 200 if sheh else 302)
            if sheh:
                self.assertNotContains(r, 'Regjistro në Fond')
            self._hap()
            self._hap(f'?hapja={h.pk}', den='1')
            self.assertEqual(PagesaFondi.objects.get().shuma_monedhe, Decimal('10050'))
