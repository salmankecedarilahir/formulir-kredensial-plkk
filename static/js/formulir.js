// Bantuan isian formulir di sisi browser (semua aturan tetap ditegakkan di server):
//   - [data-pilih-semua]  : tombol "Ya semua" / "Tidak semua" bila semua butir di dalamnya berpilihan sama
//   - [data-bukti-untuk]  : blok upload bukti tampil hanya saat butir terkait dijawab Ya (NPWP/BPJS/sertifikat tetap
//                          tampil bila file sudah ada; [data-bukti-ikut-jawaban] mengikuti jawaban saja)
//   - form[data-simpan-otomatis] : pilihan yang belum disimpan disimpan dulu (draft) sebelum form lain
//                          (upload/konfirmasi dokumen, form.js-form-lain) dikirim, agar tidak hilang
//   - .js-jenis-dokter    : isian "spesialisasi lain" hanya untuk pilihan Spesialis lain
(function () {
  "use strict";

  function teksLabel(radio) {
    var label = radio.closest("label");
    return label ? label.textContent.trim() : radio.value;
  }

  function pilihan(grup) {
    return Array.prototype.slice.call(grup.querySelectorAll("input[type=radio]"));
  }

  // ---- Ya semua / Tidak semua ----
  document.querySelectorAll("[data-pilih-semua]").forEach(function (wadah) {
    var grup = Array.prototype.slice.call(wadah.querySelectorAll("[role=radiogroup]"));
    if (grup.length < 2) {
      return;
    }
    var label = pilihan(grup[0]).map(teksLabel);
    var seragam = grup.every(function (g) {
      var l = pilihan(g).map(teksLabel);
      return l.length === label.length && l.every(function (t, i) { return t === label[i]; });
    });
    if (!seragam || label.length !== 2) {
      return;
    }
    var bar = document.createElement("div");
    bar.className = "pilih-semua";
    label.forEach(function (teks, indeks) {
      var tombol = document.createElement("button");
      tombol.type = "button";
      tombol.className = "btn btn--ghost btn--sm";
      tombol.textContent = teks + " semua";
      tombol.addEventListener("click", function () {
        grup.forEach(function (g) {
          var radio = pilihan(g)[indeks];
          if (radio && !radio.disabled && !radio.checked) {
            radio.checked = true;
            radio.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
      });
      bar.appendChild(tombol);
    });
    wadah.insertBefore(bar, wadah.firstChild);
  });

  // ---- Blok upload bukti: tampil bila Ya ----
  function aturBukti(nama) {
    document.querySelectorAll('[data-bukti-untuk="' + nama + '"]').forEach(function (blok) {
      var ya = document.querySelector('input[type=radio][name="' + nama + '"][value="YA"]');
      var ada = blok.querySelector(".bukti__file a");
      blok.hidden = !((ya && ya.checked) || (ada && !blok.hasAttribute("data-bukti-ikut-jawaban")));
      var galat = blok.querySelector("[data-bukti-galat]");
      if (galat && (blok.hidden || ada)) { galat.hidden = true; }
    });
  }
  document.querySelectorAll("[data-bukti-untuk]").forEach(function (blok) {
    aturBukti(blok.getAttribute("data-bukti-untuk"));
  });
  document.addEventListener("change", function (event) {
    var t = event.target;
    if (t.type === "radio" && document.querySelector('[data-bukti-untuk="' + t.name + '"]')) {
      aturBukti(t.name);
    }
    if (t.classList && t.classList.contains("js-jenis-dokter")) {
      aturJenis(t);
    }
  });

  // ---- Rekap SIP: spesialisasi lain ----
  function aturJenis(select) {
    var lain = select.parentElement.querySelector(".js-spesialisasi-lainnya");
    if (lain) {
      lain.hidden = select.value !== "SP:LAINNYA";
    }
  }
  document.querySelectorAll(".js-jenis-dokter").forEach(aturJenis);

  // ---- Simpan otomatis sebelum form lain dikirim ----
  var formUtama = document.querySelector("form[data-simpan-otomatis]");
  var berubah = false;
  if (formUtama) {
    formUtama.addEventListener("submit", function (event) {
      var aksi = event.submitter && event.submitter.value;
      if (aksi !== "simpan" && aksi !== "simpan_lanjut") { return; }
      var blok = document.querySelector("[data-bukti-wajib]:not([hidden])");
      if (blok && !blok.querySelector(".bukti__file a")) {
        event.preventDefault();
        blok.querySelector("[data-bukti-galat]").hidden = false;
        blok.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
    document.addEventListener("change", function (event) {
      if (event.target.form === formUtama) {
        berubah = true;
      }
    });
    formUtama.addEventListener("submit", function (event) {
      if (!event.defaultPrevented) { berubah = false; }
    });
  }

  function tandaiSibuk(form, tombol) {
    tombol = tombol || form.querySelector("button.js-sibuk") ||
      (form.id && document.querySelector('button.js-sibuk[form="' + form.id + '"]'));
    if (tombol && tombol.classList.contains("js-sibuk")) {
      window.setTimeout(function () {
        tombol.disabled = true;
        tombol.textContent = "Memproses...";
      }, 0);
    }
  }

  // Kirim ulang form beserta tombol yang ditekan (name/value tombol, mis. aksi=konfirmasi, ikut terkirim).
  function kirimUlang(form, tombol) {
    if (form.requestSubmit) {
      form.requestSubmit(tombol && tombol.form === form ? tombol : undefined);
      return;
    }
    if (tombol && tombol.name) {
      var tersembunyi = document.createElement("input");
      tersembunyi.type = "hidden";
      tersembunyi.name = tombol.name;
      tersembunyi.value = tombol.value;
      form.appendChild(tersembunyi);
    }
    HTMLFormElement.prototype.submit.call(form);
  }

  function simpanLalu(form, tombol) {
    var data = new FormData(formUtama);
    data.set("aksi", formUtama.getAttribute("data-simpan-otomatis"));
    data.set("otomatis", "1");
    fetch(formUtama.getAttribute("action") || window.location.pathname, {
      method: "POST", body: data, credentials: "same-origin",
    }).then(function (respons) {
      if (respons.ok && respons.redirected) {
        berubah = false;  // pengiriman ulang tidak lagi memicu simpan otomatis
        kirimUlang(form, tombol);
        return;
      }
      throw new Error("tidak tersimpan");
    }).catch(function () {
      if (window.plkkSimpanSnapshot) {
        window.plkkSimpanSnapshot(true);  // sesi administrator berakhir/jaringan putus: salin isian agar dapat dipulihkan
      }
      if (window.confirm("Pilihan yang belum disimpan tidak dapat disimpan otomatis dan akan hilang.\n" +
          "Pilih Batal lalu tekan Simpan, atau OK untuk melanjutkan.")) {
        berubah = false;
        kirimUlang(form, tombol);
      } else {
        window.location.reload();
      }
    });
  }

  document.querySelectorAll("form.js-form-lain").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) {
        return;
      }
      if (formUtama && berubah && form !== formUtama) {
        event.preventDefault();
        simpanLalu(form, event.submitter);
        return;
      }
      tandaiSibuk(form, event.submitter);
    });
  });

})();
