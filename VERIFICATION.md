# Verifikasi P0 · 18 November 2026

## Hasil end-to-end

Sumber berizin dibuat untuk proyek ini dari tiga paragraf orisinal, suara sintetis Windows dan pola gambar bergerak FFmpeg. Durasi sumber sekitar 58 detik. Pipeline memakai Python 3.10.11, FFmpeg/ffprobe 8.0.1, whisper.cpp 1.8.2, Whisper base multilingual di CPU, dan Qwen lokal `qwen3.5:4b` (ID pada `ollama list` adalah `d8b0f5e9760c`).

Job bukti dengan `--language en` menghasilkan 24 cue, tiga klip, dan nol peringatan selector. Pengujian terpisah dengan konfigurasi default mendeteksi `en` dan menghasilkan tiga klip. Ketiga klip bukti memiliki status `pending`. [Video sumber](evidence/source.mp4) · [Manifest](evidence/jobs/ebdd6ea51661195756c8248a34a544e3/manifest.json) · [Log](evidence/jobs/ebdd6ea51661195756c8248a34a544e3/process.log)

| Klip | Rentang sumber (detik) | Durasi MP4 | Skor Qwen |
|---|---:|---:|---:|
| [Detecting Hidden Water Leaks](evidence/jobs/ebdd6ea51661195756c8248a34a544e3/clip-01.mp4) | 0,040–16,860 | 16,833 detik | 95 |
| [Freezing Fresh Bread](evidence/jobs/ebdd6ea51661195756c8248a34a544e3/clip-02.mp4) | 19,560–35,900 | 16,366 detik | 90 |
| [Why Seeds Fail to Grow](evidence/jobs/ebdd6ea51661195756c8248a34a544e3/clip-03.mp4) | 38,640–54,960 | 16,333 detik | 85 |

## Pemeriksaan yang dijalankan

- FFmpeg mendekode seluruh stream pada ketiga MP4 dengan `-xerror`. ffprobe mengonfirmasi H.264/AAC, 1080×1920, dan panjang stream dalam toleransi 0,25 detik dari interval yang diminta.
- `verify_sample.py` memeriksa hash sumber dan artefak, interval tanpa irisan, SRT yang direkonstruksi dari transkrip, serta kemiripan pola amplitudo audio per 20 ms antara hasil dan interval sumber. Ketiga nilai cosine similarity membulat ke 1,0000. Pemeriksaan ini mengukur posisi potongan audio. Akurasi teks diperiksa terpisah.
- Pada waveform sumber, jeda antarparagraf berakhir pada 19,614 dan 38,659 detik. Klip kedua dan ketiga mulai sekitar 54 ms dan 19 ms sebelum ucapan itu. Satu frame dari detik kelima klip pertama diperiksa secara visual pada ukuran pratinjau 360×640. Subtitle putih berbingkai tampak utuh dalam dua baris. [Frame pratinjau](evidence/preview.png)
- Pengulangan job identik menggunakan hasil lama. Perintah CLI `review` berhasil menyimpan `accepted` lalu `rejected` pada salinan hasil. Menjalankan video hening 16 detik menghasilkan nol cue dan nol klip. Video yang hanya memiliki gambar ditolak, exit code 1, dan log kegagalan tercatat.
- **13 tes otomatis lulus.** Cakupan mencakup pemilihan kosong, skor dan JSON invalid, timestamp di luar kontrak, overlap, fallback, pemetaan subtitle, kata di akhir frasa hening, deduplikasi job, lock, review, artefak rusak, dan retry setelah simulasi kegagalan disk. Tes unit mengisolasi dependensi media dan AI. Pengujian end-to-end di atas menjalankan executable dan model sungguhan.
- Aplikasi tidak menyediakan operasi publikasi. Semua permintaan inferensi pada pipeline diarahkan ke Ollama loopback. Bukti sintetis disimpan di workspace yang berada dalam folder OneDrive milik pengguna. Lokasi job default bagi video pribadi berada di LocalAppData.

## Batas hasil uji

Whisper menulis “mark the rose” untuk narasi “mark the row”. Subtitle masih memerlukan pemeriksaan manusia. Satu contoh bahasa Inggris dengan ucapan jelas belum mengukur performa untuk percakapan Indonesia/Turki, musik, beberapa pembicara, rekaman dua jam, atau perolehan penonton. Untuk evaluasi lapangan diperlukan satu video berizin dengan gaya konten Shaqi.

