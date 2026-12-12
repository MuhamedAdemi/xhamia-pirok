from django.urls import path
from django.contrib.auth import views as auth_views
from . import views, views_puna, views_kasafortat

urlpatterns = [
    # Puna e përditshme (si Masjid Manager)
    path('puna/antaresia/', views_puna.puna_antaresia, name='puna_antaresia'),
    path('puna/antaresia/kategoria/', views_puna.ndrysho_kategorine, name='ndrysho_kategorine'),
    path('puna/antaresia/borxhlinjte.docx', views_puna.borxhlinjte_word, name='borxhlinjte_word'),
    path('puna/hyrese/', views_puna.puna_hyrese, name='puna_hyrese'),
    path('puna/dalese/', views_puna.puna_dalese, name='puna_dalese'),
    path('puna/llojet/', views_puna.puna_llojet, name='puna_llojet'),
    path('puna/llojet/ndrysho/', views_puna.ndrysho_llojin, name='ndrysho_llojin'),
    path('puna/fletorja/', views_puna.puna_fletorja, name='puna_fletorja'),
    path('puna/fletorja/<str:formati>/', views_puna.fletorja_shkarko, name='fletorja_shkarko'),
    path('puna/evidenca/', views_puna.evidenca_antaresise, name='evidenca_antaresise'),

    # Auth
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('fjalekalimi/harruar/', views.harruar_fjalekalimin, name='harruar_fjalekalimin'),

    # Rikuperimi i fjalëkalimit (me email)
    path('fjalekalimi/rivendos/', auth_views.PasswordResetView.as_view(
        template_name='auth/password_reset.html',
        email_template_name='email/password_reset_email.txt',
        html_email_template_name='email/password_reset_email.html',
        subject_template_name='email/password_reset_subject.txt',
        success_url='/fjalekalimi/rivendos/dergu/',
    ), name='password_reset'),
    path('fjalekalimi/rivendos/dergu/', auth_views.PasswordResetDoneView.as_view(
        template_name='auth/password_reset_done.html',
    ), name='password_reset_done'),
    path('fjalekalimi/rivendos/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='auth/password_reset_confirm.html',
        success_url='/fjalekalimi/rivendos/perfundoi/',
    ), name='password_reset_confirm'),
    path('fjalekalimi/rivendos/perfundoi/', auth_views.PasswordResetCompleteView.as_view(
        template_name='auth/password_reset_complete.html',
    ), name='password_reset_complete'),

    # Dashboard
    path('', views.redirect_dashboard, name='home'),
    path('dashboard/', views.dashboard_antaresia, name='dashboard'),
    path('dashboard/fondi/', views.dashboard_fondi, name='dashboard_fondi'),
    path('dashboard/varrezat/', views.dashboard_varrezat, name='dashboard_varrezat'),
    path('dashboard/buxheti/', views.dashboard_buxheti, name='dashboard_buxheti'),
    path('dashboard/personat/', views.dashboard_personat, name='dashboard_personat'),
    path('regjistri/', views.regjistri, name='regjistri'),
    path('backup/', views.backup_faqja, name='backup'),
    path('regjistri/blloku/', views.fletorja_bllokut, name='fletorja_bllokut'),
    path('regjistri/fondi/', views.fletorja_fondit, name='fletorja_fondit'),
    path('backup/fillo-nga-zero/', views.fillo_nga_zero, name='fillo_nga_zero'),

    # Shtepite
    path('shtepite/', views.lista_shtepive, name='lista_shtepive'),
    path('shtepite/shto/', views.shto_shtepi, name='shto_shtepi'),
    path('shtepite/importo/', views.importo_shtepite, name='importo_shtepite'),
    path('shtepite/<int:pk>/', views.detaje_shtepia, name='detaje_shtepia'),
    path('shtepite/<int:pk>/edito/', views.edito_shtepi, name='edito_shtepi'),
    path('shtepite/<int:pk>/fshi/', views.fshi_shtepi, name='fshi_shtepi'),
    path('shtepite/<int:pk>/fshi-perfundimisht/', views.fshi_perfundimisht_shtepi, name='fshi_perfundimisht_shtepi'),
    path('shtepite/duplikatet/', views.duplikatet_shtepive, name='duplikatet_shtepive'),
    path('shtepite/<int:pk>/permbyll/', views.permbyll_antaresia, name='permbyll_antaresia'),
    path('shtepite/<int:pk>/permbyll-varrezat/', views.permbyll_varrezat, name='permbyll_varrezat'),

    # Pagesat Antaresia
    path('pagesat/antaresia/', views.lista_pagesa_antaresia, name='lista_pagesa_antaresia'),
    path('pagesat/antaresia/shto/', views.shto_pagese_antaresia, name='shto_pagese_antaresia'),
    path('pagesat/antaresia/<int:pk>/', views.detaje_pagesa_antaresia, name='detaje_pagesa_antaresia'),
    path('pagesat/antaresia/<int:pk>/fatura/', views.fatura_antaresia_pdf, name='fatura_antaresia_pdf'),
    path('pagesat/antaresia/<int:pk>/fshi/', views.fshi_pagese_antaresia, name='fshi_pagese_antaresia'),
    path('pagesat/antaresia/<int:pk>/ndrysho/', views.ndrysho_pagese_antaresia, name='ndrysho_pagese_antaresia'),
    path('pagesat/antaresia/<int:pk>/email/', views.dergo_email_antaresia, name='dergo_email_antaresia'),
    path('pagesat/antaresia/<int:pk>/sms/', views.dergo_sms_antaresia, name='dergo_sms_antaresia'),

    # Pagesat Fondi
    path('kasafortat/', views_kasafortat.kasafortat, name='kasafortat'),
    path('kasafortat/hapja/<int:pk>/procesverbali/', views_kasafortat.procesverbali, name='procesverbali_kasafortes'),
    path('pagesat/fondi/', views.lista_pagesa_fondi, name='lista_pagesa_fondi'),
    path('pagesat/fondi/shto/', views.shto_pagese_fondi, name='shto_pagese_fondi'),
    path('pagesat/fondi/<int:pk>/ndrysho/', views.ndrysho_pagese_fondi, name='ndrysho_pagese_fondi'),
    path('pagesat/fondi/<int:pk>/', views.detaje_pagesa_fondi, name='detaje_pagesa_fondi'),
    path('pagesat/fondi/<int:pk>/fatura/', views.fatura_fondi_pdf, name='fatura_fondi_pdf'),
    path('pagesat/fondi/<int:pk>/fshi/', views.fshi_pagese_fondi, name='fshi_pagese_fondi'),
    path('pagesat/fondi/<int:pk>/email/', views.dergo_email_fondi_view, name='dergo_email_fondi'),
    path('pagesat/fondi/<int:pk>/sms/', views.dergo_sms_fondi, name='dergo_sms_fondi'),

    # Pagesat Varrezave
    path('pagesat/varrezat/', views.lista_pagesa_varrezave, name='lista_pagesa_varrezave'),
    path('pagesat/varrezat/shto/', views.shto_pagese_varrezat, name='shto_pagese_varrezat'),
    path('pagesat/varrezat/<int:pk>/', views.detaje_pagesa_varrezat, name='detaje_pagesa_varrezat'),
    path('pagesat/varrezat/<int:pk>/fatura/', views.fatura_varrezat_pdf, name='fatura_varrezat_pdf'),
    path('pagesat/varrezat/<int:pk>/fshi/', views.fshi_pagese_varrezat, name='fshi_pagese_varrezat'),
    path('pagesat/varrezat/<int:pk>/email/', views.dergo_email_varrezat_view, name='dergo_email_varrezat'),
    path('pagesat/varrezat/<int:pk>/sms/', views.dergo_sms_varrezat, name='dergo_sms_varrezat'),
    path('varrezat/konfigurimi/', views.konfigurimi_varrezave, name='konfigurimi_varrezave'),

    # SMS
    path('sms/borxhlinjte/', views.borxhlinjte_sms, name='borxhlinjte_sms'),
    path('njoftime/', views.njoftimet_faqja, name='njoftimet'),
    path('powerbi/', views.powerbi_faqja, name='powerbi'),
    path('blloqet/', views.blloqet_faqja, name='blloqet'),
    path('blloqet/i-ri/', views.blloqet_faqja, {'pamja': 'i_ri'}, name='blloqet_i_ri'),
    path('blloqet/lista/', views.blloqet_faqja, {'pamja': 'lista'}, name='blloqet_lista'),
    path('blloqet/arkivi/', views.blloqet_faqja, {'pamja': 'arkivi'}, name='blloqet_arkivi'),
    path('blloqet/statistika/', views.blloqet_faqja, {'pamja': 'statistika'}, name='blloqet_statistika'),
    path('blloqet/plotesimi/', views.blloqet_faqja, {'pamja': 'plotesimi'}, name='blloqet_plotesimi'),
    path('blloqet/<int:pk>/', views.blloku_detaje, name='blloku_detaje'),
    path('blloqet/myftinia/<int:pk>/dokumenti/', views.dokumenti_myftinise, name='dokumenti_myftinise'),
    path('powerbi/<str:emri>.csv', views.powerbi_csv, name='powerbi_csv'),
    path('njoftime/<int:pk>/', views.njoftimi, name='njoftimi'),
    path('letrat/', views.letrat_borxh, name='letrat_borxh'),
    path('sms/historiku/', views.historiku_sms, name='historiku_sms'),
    path('sms/konfigurimi/', views.konfigurimi_sistemit, name='konfigurimi_sistemit'),

    # Harxhimet
    path('harxhimet/', views.lista_harxhimeve, name='lista_harxhimeve'),
    path('harxhimet/shto/', views.shto_harxhim, name='shto_harxhim'),
    path('harxhimet/<int:pk>/', views.detaje_harxhimi, name='detaje_harxhimi'),
    path('harxhimet/<int:pk>/fshi/', views.fshi_harxhimin, name='fshi_harxhimin'),
    path('harxhimet/<int:pk>/ndrysho/', views.ndrysho_harxhimin, name='ndrysho_harxhimin'),
    path('harxhimet/<int:pk>/fletepagesa/', views.fletepagesa_pdf, name='fletepagesa_pdf'),
    path('harxhimet/<int:pk>/fatura/', views.dokumenti_harxhimit, name='dokumenti_harxhimit'),

    # Stafi
    path('stafi/', views.lista_stafit, name='lista_stafit'),
    path('stafi/shto/', views.shto_staf, name='shto_staf'),
    path('stafi/<int:pk>/edito/', views.edito_staf, name='edito_staf'),
    path('stafi/<int:pk>/fshi/', views.fshi_staf, name='fshi_staf'),

    # Kategoritë
    path('kategoritë/', views.lista_kategorive, name='lista_kategorive'),
    path('kategoritë/shto/', views.shto_kategori, name='shto_kategori'),
    path('kategoritë/<int:pk>/edito/', views.edito_kategori, name='edito_kategori'),

    # Portali i Shtëpive
    path('portali/', views.portali_shtepi, name='portali_shtepi'),
    path('portali/ndrysho-fjalekalim/', views.ndrysho_fjalekalim_shtepi, name='ndrysho_fjalekalim_shtepi'),

    # Admin: menaxhim llogarive të shtëpive
    path('shtepite/<int:pk>/llogaria/', views.shto_llogari_shtepi, name='shto_llogari_shtepi'),
    path('shtepite/<int:pk>/llogaria/fshi/', views.fshi_llogari_shtepi, name='fshi_llogari_shtepi'),
]
