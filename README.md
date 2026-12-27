# LazyClip Engine

LazyClip memantau kanal YouTube dari laptop, memasukkan unggahan baru ke antrean, lalu membuat 0–3 klip vertikal ketika master berizin tersedia.

**P2 · Setup klip otomatis.** Gunakan tombol ini di panel untuk menghubungkan kanal, folder master berizin, dan tujuan sekali. P2 memilih satu video lama yang memenuhi syarat, lalu membuat maksimal satu klip per unggahan dan menyimpannya di antrean publikasi. Panduan mencakup dry-run, OAuth tujuan, uji privat, dan opt-in publik. [Jalankan P2 dan lihat hasil demo](P2.md)

**Mulai dari kanal.** Buka **LazyClip Monitor.cmd**, tempel URL kanal dan klik **Pantau kanal**. Pilih kanal untuk melihat unggahan terbaru. Untuk kanal milikmu, sambungkan folder yang dipasok uploader kreator agar video berikutnya diproses otomatis. Panel juga dapat dibuka dengan `python -m lazyclip monitor`. [Panduan monitor, integrasi uploader, dan batas uji P1](MONITOR.md)

Bagian berikut mendokumentasikan pipeline P0 yang juga bisa dijalankan langsung terhadap satu master MP4, MOV, M4V, MKV atau WebM.

## Contoh lokal

Folder evidence/ (media dan keluaran uji lokal) tidak disertakan dalam salinan ini. Gunakan video sumber yang Anda berhak gunakan untuk mencoba pipeline.

## Instalasi Windows x64

Pada laptop Shaqi, dependensi di bawah sudah dipasang dan diuji. Untuk menyiapkan mesin lain, gunakan Python **3.10–3.12** dan Ollama untuk Windows. Implementasi menggunakan pustaka standar Python, termasuk `audioop` yang tersedia pada rentang versi tersebut. Buka PowerShell di folder yang berisi `setup_tools.py`.

```powershell
python --version
python setup_tools.py
ollama list
```

Installer mengunduh build FFmpeg 8.0.1, whisper.cpp 1.8.2 CPU dan bobot Whisper base multilingual yang revisinya dikunci. SHA-256 setiap aset diperiksa sebelum pemasangan ke `%LOCALAPPDATA%\LazyClipEngine\tools-v1`. Paket tersebut dipakai bersama semua job di mesin ini. Installer hanya perlu dijalankan sekali. [Build Windows FFmpeg](https://ffmpeg.org/download.html) · [whisper.cpp](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.2)

Jalankan aplikasi Ollama. Jika mesin baru belum memiliki model default, jalankan `ollama pull qwen3.5:4b` sekali. Laptop ini sudah memiliki model tersebut. Untuk memilih bobot lokal lain, gunakan `--model qwen3:8b`. Unduhan dependensi memerlukan internet. Saat memproses video, teks kandidat dikirim ke Ollama di `127.0.0.1:11434`. [Ollama](https://ollama.com/download/windows)

Untuk memakai instalasi media sendiri, atur `LAZYCLIP_FFMPEG`, `LAZYCLIP_FFPROBE`, `LAZYCLIP_WHISPER_CLI` ke path executable dan gunakan `--whisper-model` untuk berkas GGML. Build FFmpeg harus menyediakan `libass/subtitles`, `libx264`, AAC, serta opsi filter `scale reset_sar`. Paket installer adalah kombinasi yang diuji.

## Proses dan review video sendiri

Ganti path contoh dengan video yang kamu miliki atau berhak gunakan. `--authorized` mencatat konfirmasi operator melalui perintah. Bahasa dideteksi otomatis. Untuk rekaman Indonesia, `--language id` bisa ditambahkan.

```powershell
$job = python -m lazyclip run "D:\Videos\rekaman-saya.mp4" --authorized
if ($LASTEXITCODE -ne 0) { throw "Pemrosesan gagal. Lihat pesan error di atas." }
python -m lazyclip review "$job"
```

CLI menampilkan progres di stderr dan mengembalikan lokasi job di stdout. Buka klip yang tersedia, lalu simpan keputusan. Setiap perubahan bersifat lokal.

```powershell
Invoke-Item "$job\clip-01.mp4"
python -m lazyclip review "$job" --clip 1 --decision accepted
```

Gunakan `rejected` untuk menolak atau `pending` untuk mengembalikan klip ke daftar review. Perintah `review` tanpa opsi menampilkan keputusan dan path pemutar. Jika seluruh klip sudah diputuskan, job berubah menjadi `reviewed`.

| Parameter | Default | Pengaruh |
|---|---|---|
| `--min-seconds` / `--max-seconds` | 12 / 35 | Rentang panjang klip, batas atas 120 detik |
| `--max-clips` | 3 | Jumlah maksimal, bisa diatur 1–3 |
| `--threshold` | 65 | Skor editorial minimum dari 100 |
| `--height` | 1920 | Tinggi 640, 1280 atau 1920 dengan rasio 9:16 |
| `--max-input-seconds` | 7200 | Batas durasi sumber |
| `--ai-timeout` | 150 | Batas waktu per batch Ollama dalam detik |
| `--out` | `%LOCALAPPDATA%\LazyClipEngine\jobs` | Folder hasil, staging dan log kegagalan |

Gunakan `python -m lazyclip run --help` untuk semua opsi. Ulangi perintah dengan sumber dan konfigurasi yang sama untuk membuka kembali hasil yang sudah selesai. Aplikasi memeriksa hash artefak sebelum menggunakan cache. Untuk menilai ulang dengan model yang tag-nya sudah diperbarui atau setelah Ollama pulih dari gangguan, gunakan direktori `--out` baru agar hasil review terdahulu tetap tersedia.

## Isi folder hasil

- `manifest.json` memuat SHA-256 sumber dan model Whisper, versi engine, konfigurasi, indeks stream, rentang sumber, teks tiap klip, skor, alasan, judul, deskripsi, hashtag, asal pemilihan dan keputusan review. Satuan waktu adalah detik dari awal pemutaran sumber. ID kandidat dan nomor klip memiliki fungsi berbeda. Gunakan `number` untuk review.
- `transcript.json` berisi bahasa dan cue pada timeline sumber. `clip-NN.srt` memakai timeline relatif terhadap awal klip. Subtitle juga tertanam pada gambar MP4 sehingga tetap terlihat saat dibuka di pemutar.
- `process.log` mencatat tahap dengan waktu UTC. Job yang gagal saat pemrosesan memiliki log terpisah di `failures`. Input atau perintah yang ditolak sebelum job terbentuk menampilkan error di terminal.
- `status=no_highlights` berarti job selesai tanpa pilihan yang memenuhi syarat. Baca `warnings` dan `selector` untuk membedakan pilihan Qwen dari fallback heuristik.

## Batas P0

Whisper mengenali ucapan pada stream audio pertama. Model base dapat salah menulis nama atau kata serupa. Waktu subtitle diperkirakan per frasa. Pemilihan berbasis transkrip lebih cocok untuk penjelasan, cerita, atau wawancara daripada highlight visual tanpa dialog. Framing mempertahankan seluruh gambar dan menambah ruang kosong untuk sumber lanskap. Pelacakan wajah serta pengeditan subtitle belum tersedia.

Skor adalah penilaian editorial untuk membantu review. Nilainya belum dikalibrasi terhadap retensi penonton. Beban CPU, durasi, kualitas rekaman dan model Ollama memengaruhi waktu proses. Hasil AI bisa berubah antarversi model. Identitas cache memakai tag Ollama dan hash bobot Whisper. Berkas staging yang tertinggal setelah penghentian paksa diabaikan pada percobaan selanjutnya.

## Jalankan verifikasi

```powershell
python -m unittest discover -s tests -v
python verify_sample.py evidence/source.mp4 evidence/jobs/ebdd6ea51661195756c8248a34a544e3
```

Untuk mengulang proses dari sumber demo melalui inferensi dan render baru, jalankan perintah berikut sekali dengan direktori keluaran yang baru.

```powershell
$trial = Join-Path $env:TEMP ("lazyclip-trial-" + [guid]::NewGuid())
python -m lazyclip run evidence/source.mp4 --authorized --language en --out "$trial"
```

`make_demo.ps1` merekam narasi orisinal dengan Windows Speech dan memasangkannya ke gambar uji bergerak. Untuk membuat sumber baru, jalankan `powershell -NoProfile -File .\make_demo.ps1 -Destination "$env:TEMP\lazyclip-new.mp4"` dengan path yang belum terisi. Generator memerlukan suara Microsoft David Desktop. Pipeline video pengguna tidak memerlukan suara Windows.

