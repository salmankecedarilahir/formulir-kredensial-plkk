/* Halaman pemeliharaan: tandai salinan isian di penyimpanan sesi browser ini agar dipulihkan setelah masuk ulang
   (lihat static/js/pemeliharaan_sesi.js). Dipindah dari script inline agar Content-Security-Policy `script-src 'self'`
   dapat diterapkan tanpa 'unsafe-inline'. Salinan hanya ada bila halaman formulir dibuka sebagai administrator di tab ini. */
(function () {
  try {
    var info = document.getElementById("info-pulih");
    if (!info) { return; }
    var awalan = info.getAttribute("data-kunci-awalan") || "plkk_isian:";
    var jalur = [location.pathname];
    if (document.referrer) {
      var asal = new URL(document.referrer);
      if (asal.origin === location.origin) { jalur.push(asal.pathname); }
    }
    var ada = false;
    jalur.forEach(function (p) {
      var kunci = awalan + p, mentah = sessionStorage.getItem(kunci);
      if (mentah) {
        var data = JSON.parse(mentah);
        data.pulih = true;
        sessionStorage.setItem(kunci, JSON.stringify(data));
        ada = true;
      }
    });
    if (ada) { info.hidden = false; }
  } catch (e) { /* penyimpanan sesi tidak tersedia: abaikan */ }
})();
