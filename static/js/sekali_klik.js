// Cegah klik ganda pada form yang membuat data baru (Generate PDF resmi, upload PDF bertanda tangan, Buat Kredensial).
// Server tetap aman bila terkirim dua kali; ini hanya agar tidak terbentuk dua versi/arsip karena klik ganda.
(function () {
  "use strict";
  document.querySelectorAll("form[data-sekali]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.terkirim === "1") {
        event.preventDefault();
        return;
      }
      form.dataset.terkirim = "1";
      window.setTimeout(function () {
        form.querySelectorAll("button[type=submit]").forEach(function (tombol) {
          tombol.disabled = true;
        });
      }, 0);
    });
  });
  // Kembali dari cache browser (tombol Back): izinkan kirim lagi.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) {
      document.querySelectorAll("form[data-sekali]").forEach(function (form) {
        form.dataset.terkirim = "";
        form.querySelectorAll("button[type=submit]").forEach(function (tombol) {
          tombol.disabled = false;
        });
      });
    }
  });
})();
