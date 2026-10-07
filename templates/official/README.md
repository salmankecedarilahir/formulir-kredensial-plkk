# Template PDF resmi

Letakkan file resmi di folder ini dengan nama persis:

    Formulir_Kredensial_PLKK_Rumah_Sakit.pdf

File tersebut adalah **template resmi dan immutable**:

- jangan diedit, dikonversi, atau ditimpa;
- aplikasi hanya akan **membaca** file ini (data nantinya di-overlay ke salinan baru);
- hasil export disimpan terpisah di `storage/generated_pdf/`.

Versi resmi saat ini: PDF 1.4, 4 halaman A4, SHA-256
`483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88`
(tercatat di `OFFICIAL_PDF_TEMPLATE_SHA256`, `config/settings.py`). Bila file hilang,
`python manage.py check` memberi peringatan `documents.W001`; bila isinya berubah,
check gagal dengan error `documents.E001`.
