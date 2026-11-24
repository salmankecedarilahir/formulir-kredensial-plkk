// Sesi administrator selama mode pemeliharaan (hanya dimuat untuk sesi plkkmonitor; lihat templates/base.html).
// Semua keputusan akses tetap di server; skrip ini hanya membantu agar isian pengguna tidak hilang:
//   1. Jaga sesi: selama pengguna AKTIF (mengetik/klik/gulir) skrip memanggil /pemeliharaan/ping/ secara berkala sehingga jam diam
//      sesi tidak habis di tengah pengisian. Tanpa aktivitas tidak ada ping, jadi sesi yang ditinggalkan tetap berakhir.
//   2. Selamatkan isian: salinan isian formulir (tanpa berkas, token, dan nomor revisi) disimpan di sessionStorage tab ini saat form
//      dikirim atau saat sesi terdeteksi berakhir, lalu dipulihkan setelah masuk ulang ke halaman yang sama (ditandai "pulih").
//   3. Sesi berakhir: tampilkan peringatan dengan tautan Masuk yang membawa pengguna kembali ke halaman ini.
// Data hanya berada di tab/browser ini dan hilang saat tab ditutup; tidak dikirim ke server oleh skrip ini.
(function () {
  "use strict";

  var skrip = document.currentScript;
  if (!skrip) {
    return;
  }
  var URL_PING = skrip.getAttribute("data-ping");
  var URL_MASUK = skrip.getAttribute("data-masuk");
  var JEDA_PING = (parseInt(skrip.getAttribute("data-interval"), 10) || 60) * 1000;
  var KUNCI = "plkk_isian:" + location.pathname;
  var UMUR_MAKS = 8 * 3600 * 1000;
  var TIPE_ABAIKAN = { hidden: 1, file: 1, submit: 1, button: 1, reset: 1, image: 1, password: 1 };
  var NAMA_ABAIKAN = { csrfmiddlewaretoken: 1, aksi: 1, revisi: 1, otomatis: 1 };

  function baca() {
    try {
      var mentah = sessionStorage.getItem(KUNCI);
      return mentah ? JSON.parse(mentah) : null;
    } catch (e) {
      return null;
    }
  }

  function tulis(nilai) {
    try {
      sessionStorage.setItem(KUNCI, JSON.stringify(nilai));
    } catch (e) { /* penyimpanan penuh/dimatikan: abaikan */ }
  }

  function hapus() {
    try {
      sessionStorage.removeItem(KUNCI);
    } catch (e) { /* abaikan */ }
  }

  function daftarForm() {
    return Array.prototype.slice.call(document.querySelectorAll("main form")).filter(function (f) {
      return String(f.method).toLowerCase() === "post";
    });
  }

  function idForm(form, indeks) {
    return form.id || ((form.getAttribute("action") || "") + "#" + indeks);
  }

  function sinyal(el) {
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Salin isian semua form POST di halaman (termasuk kolom yang berada di luar <form> dengan atribut form=).
  function salin(tandaiPulih) {
    var hasil = [];
    daftarForm().forEach(function (form, indeks) {
      var isi = [];
      Array.prototype.forEach.call(form.elements, function (el) {
        var tipe = String(el.type || "").toLowerCase();
        if (!el.name || el.disabled || NAMA_ABAIKAN[el.name] || TIPE_ABAIKAN[tipe] || (el.tagName === "SELECT" && el.multiple)) {
          return;
        }
        if (tipe === "radio") {
          if (el.checked) {
            isi.push({ n: el.name, v: el.value, c: true });
          }
        } else if (tipe === "checkbox") {
          isi.push({ n: el.name, v: el.value, c: el.checked });
        } else {
          isi.push({ n: el.name, v: el.value });
        }
      });
      if (isi.length) {
        hasil.push({ k: idForm(form, indeks), f: isi });
      }
    });
    if (hasil.length) {
      tulis({ t: Date.now(), pulih: !!tandaiPulih, forms: hasil });
    }
  }
  // Dipakai formulir.js saat simpan otomatis gagal (mis. sesi berakhir) sebelum pengguna memilih lanjut/batal.
  window.plkkSimpanSnapshot = salin;

  function pesan(teks, tautan) {
    var main = document.querySelector("main");
    if (!main) {
      return;
    }
    var kotak = document.createElement("div");
    kotak.className = "alert alert--warning";
    kotak.setAttribute("role", "alert");
    kotak.appendChild(document.createTextNode(teks + " "));
    if (tautan) {
      var a = document.createElement("a");
      a.href = tautan.url;
      a.textContent = tautan.teks;
      kotak.appendChild(a);
    }
    main.insertBefore(kotak, main.firstChild);
  }

  // Pulihkan isian yang diselamatkan sebelum sesi berakhir (hanya bila ditandai "pulih"; selebihnya salinan dibuang).
  function pulihkan() {
    var data = baca();
    if (!data) {
      return;
    }
    hapus();
    if (!data.pulih || !data.t || Date.now() - data.t > UMUR_MAKS) {
      return;
    }
    var forms = daftarForm();
    var terubah = 0;
    (data.forms || []).forEach(function (rec) {
      var form = forms.filter(function (f, i) { return idForm(f, i) === rec.k; })[0];
      if (!form) {
        return;
      }
      rec.f.forEach(function (item) {
        Array.prototype.forEach.call(form.elements, function (el) {
          if (el.name !== item.n) {
            return;
          }
          var tipe = String(el.type || "").toLowerCase();
          if (tipe === "radio" || tipe === "checkbox") {
            if (el.value === item.v && el.checked !== item.c) {
              el.checked = item.c;
              terubah += 1;
              sinyal(el);
            }
          } else if (!TIPE_ABAIKAN[tipe] && el.value !== item.v) {
            el.value = item.v;
            terubah += 1;
            sinyal(el);
          }
        });
      });
    });
    if (terubah) {
      pesan("Isian yang belum tersimpan sebelum sesi berakhir dipulihkan dari browser ini. Periksa lalu tekan Simpan.");
    }
  }

  // Salinan sebelum form dikirim: bila server menolak karena sesi berakhir, halaman pemeliharaan menandainya "pulih".
  document.addEventListener("submit", function () { salin(false); }, true);

  // Jaga sesi selama pengguna aktif.
  var aktif = false;
  var berakhir = false;
  ["keydown", "input", "change", "pointerdown", "scroll"].forEach(function (nama) {
    document.addEventListener(nama, function () { aktif = true; }, { capture: true, passive: true });
  });

  function csrf() {
    var cocok = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return cocok ? decodeURIComponent(cocok[1]) : "";
  }

  function sesiBerakhir() {
    if (berakhir) {
      return;
    }
    berakhir = true;
    salin(true);
    pesan("Sesi administrator berakhir. Isian di halaman ini disimpan di browser ini dan dipulihkan setelah Anda masuk kembali.", {
      url: URL_MASUK + "?next=" + encodeURIComponent(location.pathname),
      teks: "Masuk kembali"
    });
  }

  function ping() {
    if (berakhir || !aktif) {
      return;
    }
    aktif = false;
    fetch(URL_PING, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "X-CSRFToken": csrf(), "Accept": "application/json" }
    }).then(function (respons) {
      if (respons.status === 401 || respons.status === 503) {
        sesiBerakhir();
      }
    }).catch(function () { /* jaringan putus: coba lagi pada ping berikutnya */ });
  }
  window.setInterval(ping, JEDA_PING);

  pulihkan();
})();
