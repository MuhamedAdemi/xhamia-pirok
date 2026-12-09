// Kërkim i menjëhershëm në tabelat e "Punës së përditshme" (si te Masjid Manager):
// çdo fjalë e shkruar duhet të gjendet në rresht (pa dallim ë/e, ç/c), shkronjat e kërkuara theksohen.
(function () {
  function normalizo(t) { return (t || '').toLowerCase().replace(/ë/g, 'e').replace(/ç/g, 'c'); }
  function escape(t) { return t.replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }

  function thekso(el, fjalet) {
    if (el.dataset.o === undefined) el.dataset.o = el.textContent;
    var teksti = el.dataset.o, norm = normalizo(teksti);
    if (!fjalet.length) { el.textContent = teksti; return; }
    var shenja = new Array(teksti.length).fill(false);
    fjalet.forEach(function (f) {
      for (var i = norm.indexOf(f); i !== -1; i = norm.indexOf(f, i + f.length)) {
        for (var k = i; k < i + f.length; k++) shenja[k] = true;
      }
    });
    var html = '', hapur = false;
    for (var i = 0; i < teksti.length; i++) {
      if (shenja[i] !== hapur) { html += shenja[i] ? '<mark>' : '</mark>'; hapur = shenja[i]; }
      html += escape(teksti[i]);
    }
    el.innerHTML = html + (hapur ? '</mark>' : '');
  }

  document.querySelectorAll('[data-kerko-tabela]').forEach(function (input) {
    var tabela = document.querySelector(input.dataset.kerkoTabela);
    if (!tabela) return;
    var rreshtat = Array.prototype.slice.call(tabela.tBodies[0].rows).filter(function (r) { return !r.dataset.bosh; });
    // kolona me shenjën data-pa-kerkim (p.sh. Kategoria) nuk hyn në kërkim
    rreshtat.forEach(function (r) {
      r.dataset.t = normalizo(Array.prototype.filter.call(r.cells, function (c) { return !c.hasAttribute('data-pa-kerkim'); })
        .map(function (c) { return c.textContent; }).join(' '));
    });
    var pastro = document.querySelector('[data-pastro="' + input.id + '"]');

    function filtro() {
      var fjalet = normalizo(input.value).split(/\s+/).filter(Boolean);
      var statusi = tabela.dataset.statusi || '';
      var kategoria = tabela.dataset.kategoria || '';
      var borxhMin = +(tabela.dataset.borxhMin || 0);
      var n = 0;
      rreshtat.forEach(function (r) {
        var ok = fjalet.every(function (f) { return r.dataset.t.indexOf(f) !== -1; })
          && (!statusi || r.dataset.statusi === statusi)
          && (!kategoria || r.dataset.kategoria === kategoria)
          && (!borxhMin || +(r.dataset.borxh || 0) >= borxhMin);
        r.hidden = !ok;
        if (ok) n++;
        r.querySelectorAll('[data-th]').forEach(function (td) { thekso(td, ok ? fjalet : []); });
      });
      document.querySelectorAll('[data-numri="' + tabela.id + '"]').forEach(function (e) { e.textContent = n.toLocaleString('de-DE'); });
      var bosh = tabela.querySelector('[data-asnje]');
      if (bosh) bosh.hidden = n > 0;
      tabela.querySelectorAll('[data-ndares]').forEach(function (r) { r.hidden = fjalet.length > 0; });
      if (pastro) pastro.hidden = !input.value;
    }
    input.addEventListener('input', function () {
      filtro();
      try {
        var u = new URL(location.href);
        if (input.value) u.searchParams.set('q', input.value); else u.searchParams.delete('q');
        history.replaceState(null, '', u);
      } catch (x) {}
    });
    tabela.addEventListener('filtro', filtro);
    if (pastro) pastro.addEventListener('click', function () { input.value = ''; filtro(); input.focus(); });
    filtro();
  });

  // Filtri i kategorisë (Antarësia)
  document.querySelectorAll('[data-filtro-kategorine]').forEach(function (zgjedhja) {
    var tabela = document.querySelector(zgjedhja.dataset.filtroKategorine);
    zgjedhja.addEventListener('change', function () {
      tabela.dataset.kategoria = zgjedhja.value;
      tabela.dispatchEvent(new Event('filtro'));
    });
  });

  // Filtri i borxhit (1+, 2+, 3+, 5+ vite) — edhe lidhja e Word-it të borxhlinjve ndjek filtrat
  document.querySelectorAll('[data-filtro-borxhin]').forEach(function (zgjedhja) {
    var tabela = document.querySelector(zgjedhja.dataset.filtroBorxhin);
    var word = document.getElementById('wordBorxhlinjte');
    var kategoria = document.getElementById('filtriKategorise');
    function lidhja() {
      if (!word) return;
      var u = new URL(word.href, location.href);
      u.searchParams.set('min', zgjedhja.value || '2');
      if (kategoria && kategoria.value) u.searchParams.set('kategoria', kategoria.value); else u.searchParams.delete('kategoria');
      word.href = u.pathname + u.search;
    }
    zgjedhja.addEventListener('change', function () {
      tabela.dataset.borxhMin = zgjedhja.value;
      tabela.dispatchEvent(new Event('filtro'));
      lidhja();
    });
    if (kategoria) kategoria.addEventListener('change', lidhja);
  });

  // Butonat Gjitha / Të paguar / Pa paguar
  document.querySelectorAll('[data-segment]').forEach(function (grupi) {
    var tabela = document.querySelector(grupi.dataset.segment);
    grupi.querySelectorAll('button').forEach(function (b) {
      b.addEventListener('click', function () {
        grupi.querySelectorAll('button').forEach(function (x) { x.classList.toggle('aktiv', x === b); });
        tabela.dataset.statusi = b.dataset.vlera;
        tabela.dispatchEvent(new Event('filtro'));
      });
    });
  });
})();
