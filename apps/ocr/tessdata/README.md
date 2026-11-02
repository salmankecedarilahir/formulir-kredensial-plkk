# Data bahasa Tesseract (engine `tesserocr`)

Folder ini dibaca oleh engine OCR `tesserocr` (`OCR_ENGINE=tesserocr`, default di Vercel) lewat `OCR_TESSDATA_DIR`.
Program Tesseract lokal (`OCR_ENGINE=tesseract-cli`, default localhost) memakai folder `tessdata` instalasinya sendiri.

Kedua file **identik byte-per-byte** dengan data bahasa pada instalasi Tesseract lokal yang dipakai pengembangan
(Tesseract 5.4.0 Windows), sehingga hasil OCR lokal dan Vercel memakai model yang sama. Jangan diedit; perbarui
hanya dengan mengganti file dari sumber resmi lalu perbarui hash di bawah dan test `test_tessdata_terdaftar`.

| File | Sumber resmi (lisensi Apache-2.0) | SHA-256 |
| --- | --- | --- |
| `ind.traineddata` | https://github.com/tesseract-ocr/tessdata (`main/ind.traineddata`) | `45adaade8715f553c108334f603f24e4bc902fc6763892b5a9245afe230c82b4` |
| `eng.traineddata` | https://github.com/tesseract-ocr/tessdata_fast (`main/eng.traineddata`) | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |

Folder ini ikut ke fungsi Vercel lewat `functions."config/wsgi.py".includeFiles` di `vercel.json`.
Lisensi model: Apache License 2.0 (https://github.com/tesseract-ocr/tessdata/blob/main/LICENSE).
