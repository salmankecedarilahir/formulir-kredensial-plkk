// Halaman Aspek Legalitas: bantuan kecil di sisi browser (aturan tetap ditegakkan di server).
(function () {
  "use strict";
  var formUtama = document.getElementById("form-legalitas");
  if (!formUtama) {
    return;
  }

  // Jawaban Ya/Tidak berada di form utama (atribut form=). Upload/konfirmasi dokumen adalah
  // form terpisah, sehingga pilihan yang belum disimpan akan hilang bila form lain dikirim.
  var berubah = false;
  document.querySelectorAll('input[form="form-legalitas"]').forEach(function (input) {
    input.addEventListener("change", function () {
      berubah = true;
    });
  });
  formUtama.addEventListener("submit", function () {
    berubah = false;
  });

  // Saran tanggal berakhir (hasil perhitungan durasi) hanya diisikan ke kolom bila admin
  // menekan tombolnya; tetap harus dikonfirmasi dengan tombol Konfirmasi.
  document.querySelectorAll("button.js-pakai-saran").forEach(function (tombol) {
    tombol.addEventListener("click", function () {
      var input = document.getElementById(tombol.dataset.target);
      if (input) {
        input.value = tombol.dataset.nilai;
        input.focus();
      }
    });
  });

  document.querySelectorAll("form.js-form-lain").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (
        berubah &&
        !window.confirm(
          "Ada pilihan Ya/Tidak yang belum disimpan dan akan hilang.\n" +
            "Pilih Batal lalu tekan Simpan Draft untuk menyimpannya, atau OK untuk melanjutkan."
        )
      ) {
        event.preventDefault();
        return;
      }
      // Ekstraksi/OCR lokal bisa memakan waktu: cegah klik ganda.
      var tombol = form.querySelector("button.js-sibuk");
      if (tombol) {
        window.setTimeout(function () {
          tombol.disabled = true;
          tombol.textContent = "Memproses...";
        }, 0);
      }
    });
  });
})();
