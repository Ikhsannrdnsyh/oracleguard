# OracleGuard

Deteksi dan penguatan test oracle lemah pada pull request buatan agen koding AI, memakai mutation testing dan LLM.

| | |
|---|---|
| Mata kuliah | Rekayasa Perangkat Lunak Lanjut (SE Advanced), S2, Telkom University |
| Anggota | Mochamad Ikhsan Nurdiansyah (203012520002) dan Regy Renanda Rahman (203012520024) |
| Repo | https://github.com/Ikhsannrdnsyh/oracleguard |
| Laporan | https://docs.google.com/document/d/1q5QI0IZq4PlT7eA6E9xp19C8WCGVn6xhC27VTrS06Bs/edit |
| Status | Selesai, 19 Desember 2026, diperbarui 22 Desember 2026 |

---

## 1. Ringkasan

Agen koding AI (Codex, Copilot, Jules, dan lainnya) kini membuka pull request sungguhan di GitHub, lengkap dengan test. Test semacam itu bisa lulus tetapi lemah: assertion-nya hanya memeriksa sebagian keluaran, atau bug sudah tertangkap karena program crash, bukan karena assertion. OracleGuard adalah alat Python yang memeriksa test yang diubah sebuah PR lewat tiga langkah:

1. **scan** memberi label statis dari bentuk assertion (AST).
2. **verify** mengukur kekuatan oracle dengan mutation testing (mutmut), setelah mengeluarkan mutant yang sudah terbunuh oleh prefix.
3. **strengthen** meminta Claude memperkuat assertion test yang lemah, dengan 4 validasi dan dua mode (single dan loop).

Hasil utama dari 36 test pada 4 PR nyata dari dataset AIDev:

- 27 dari 36 test (75%) lemah menurut verify.
- **RQ1:** label scan tidak mampu memprediksi test lemah. AUC 0,444, setara tebakan acak, dan tidak lebih baik dari menghitung jumlah assertion (AUC 0,461).
- Dari 787 bunuhan mutant, 444 (56,4%) sudah terjadi pada prefix saja.
- **RQ2:** mode loop menaikkan median mutation score dari 0,067 ke 0,269. Sebanyak 17 dari 27 test membaik dan 10 mencapai 0,5 atau lebih (Wilcoxon p = 1,5e-5, Cliff's delta 0,465). Mode single hanya naik ke 0,150.
- Demo GitHub Actions berhasil: PR dengan test lemah gagal, lalu lulus setelah assertion diperkuat.

---

## 2. Latar belakang dan pertanyaan riset

### 2.1 Masalah
Sebuah test terdiri dari **prefix** (langkah yang menyiapkan dan memanggil kode) dan **oracle** (assertion yang memeriksa hasil). Penelitian test oracle (TOGA, Hossain dkk. 2023, TOGLL) menunjukkan bahwa mutation score biasa terlalu tinggi, karena banyak mutant sudah terbunuh oleh prefix (crash atau exception) sebelum assertion berperan. Belum ada alat yang memeriksa kekuatan oracle pada test buatan agen AI di PR nyata, lalu memperkuat test yang lemah tanpa mengubah perilaku yang diuji.

### 2.2 Pertanyaan riset
- **RQ1:** Seberapa baik label statis dari scan memprediksi test yang lemah menurut mutation score, dibandingkan dengan baseline sederhana berupa jumlah assertion?
- **RQ2:** Seberapa besar strengthen menaikkan mutation score test yang lemah, dan apakah loop dengan umpan balik lebih baik daripada satu kali prompt?

### 2.3 Kontribusi
1. OracleGuard, alat Python dengan tiga modul yang bisa dijalankan pada PR dan dipasang di GitHub Actions.
2. Pengukuran kekuatan oracle pada test buatan agen AI dari repositori nyata, dengan kontribusi prefix dipisahkan sesuai Hossain dkk. [2] dan TOGLL [4].
3. Perbandingan penguatan assertion oleh LLM dalam mode single dan loop berumpan balik, pada test yang sudah ada dengan prefix dikunci, mengikuti arah lanjutan yang disarankan TOGLL [4].

### 2.4 Posisi dan kebaruan
Umpan balik ke LLM bukan gagasan baru. TestPilot [11] memperbaiki test yang gagal dengan mengirim ulang pesan error, dan MuTAP [12] memasukkan mutant yang selamat ke prompt. Keduanya membuat test baru.

| | TestPilot [11] | MuTAP [12] | OracleGuard |
|---|---|---|---|
| Yang dikerjakan | Membuat test baru | Membuat test baru | Memperkuat assertion test yang sudah ada |
| Data | Paket npm (JavaScript) | HumanEval dan Refactory | PR nyata buatan agen AI (AIDev) |
| Umpan balik | Pesan error test | Mutant yang selamat | Pesan error, prefix berubah, mutant selamat |
| Prefix | Bebas diubah | Bebas diubah | Dikunci dengan validasi AST |
| Skor | Coverage dan test lulus | Mutation score | Mutation score tanpa bunuhan prefix |

Kebaruan OracleGuard ada pada kombinasinya, bukan pada umpan baliknya.

---

## 3. Konsep kunci

| Istilah | Arti dalam proyek ini |
|---|---|
| Prefix | Isi test tanpa assertion. Dibuat otomatis oleh `prefix.py` (`strip_oracles`). |
| Oracle | Assertion: `assert`, `self.assertX`, `pytest.raises`, `mock.assert_*`, dan `check.*` (pytest-check). |
| Mutant terbunuh oleh prefix | Mutant yang sudah gagal saat hanya prefix yang dijalankan. Bunuhan ini bukan jasa assertion. |
| Mutation score (definisi kami) | Mutant terbunuh oleh test lengkap tetapi tidak oleh prefix, dibagi mutant yang tidak terbunuh oleh prefix. |
| Test lemah (ground truth) | Mutation score di bawah 0,5. Sensitivitas diuji pada ambang 0,3 dan 0,7. |

---

## 4. Arsitektur dan kode

### 4.1 Modul
Jumlah baris dihitung dengan `wc -l` pada 19 Desember 2026.

| File | Baris | Fungsi |
|---|---|---|
| `oracleguard/scan.py` | 231 | Label statis per test dari AST |
| `oracleguard/verify.py` | 365 | Mutation testing per test, prefix dikeluarkan |
| `oracleguard/strengthen.py` | 270 | Penguatan assertion oleh Claude dengan 4 validasi |
| `oracleguard/dataset.py` | 298 | Memilih PR dari AIDev, clone, venv, batch |
| `oracleguard/cli.py` | 203 | Antarmuka baris perintah |
| `oracleguard/trace_plugin.py` | 61 | Plugin pytest untuk coverage per test |
| `oracleguard/diff.py` | 43 | Membaca baris yang diubah PR dari git |
| `oracleguard/prefix.py` | 40 | Membuat versi prefix dari sebuah test |
| `oracleguard/__main__.py`, `__init__.py` | 2 | Titik masuk `python -m oracleguard` |
| **Total paket** | **1.513** | |
| `analysis/analisis.py` | 300 | Statistik RQ1 dan RQ2 |
| `analysis/gambar_analisis.py` | 436 | 8 gambar analisis |
| `action.yml` | 33 | GitHub Action composite |
| `examples/` | 72 | Contoh test dan contoh workflow |

Total kode Python sekitar 2.250 baris. Semua statistik ditulis dengan pustaka standar Python, lalu dicocokkan dengan scipy dan hasilnya identik.

### 4.2 scan
Setiap assertion diberi label, lalu label test adalah **label assertion terkuat** di dalamnya.

| Label | Kekuatan | Contoh |
|---|---|---|
| NO_ORACLE | 0 | Tidak ada assertion, hanya memanggil fungsi |
| TRIVIAL | 0 | `assert True` |
| EXISTENCE_ONLY | 1 | `assert x`, `assert x is not None`, `assert a != b` |
| MOCK_ONLY | 1 | `m.assert_called_once()` tanpa cek argumen |
| BROAD_EXCEPTION | 1 | `pytest.raises(Exception)` |
| TYPE_ONLY | 2 | `isinstance(x, dict)`, `len(x) > 0` |
| STRONG | 3 | Memeriksa nilai atau exception yang spesifik |

Test dianggap lemah oleh scan bila labelnya di bawah STRONG. Pemanggilan pytest-check (`check.equal` dan sejenisnya) diubah dulu menjadi ekspresi `assert` yang setara.

### 4.3 verify
1. Mencari modul yang diuji (focal) dari coverage per test (`trace_plugin.py`, semua thread lewat `threading.settrace_all_threads`).
2. Membuat mutant dengan mutmut 3.10 dalam mode generate-only, dengan konfigurasi di `setup.cfg [mutmut]`.
3. Mengambil nomor baris absolut dari file `.meta` mutmut, lalu memilih mutant yang berada di baris yang dieksekusi test. Maksimal 150 mutant per file test, diambil acak dengan seed 42.
4. Menjalankan setiap mutant dua kali: test lengkap dan prefix saja. Mutant aktif lewat `MUTANT_UNDER_TEST`.
5. Menghitung `raw_score`, `prefix_score`, dan `mutation_score`, lalu memberi peringatan bila test lengkap tidak membunuh satu mutant pun.

Field per test: `excluded`, `n_reached`, `n_mutants`, `killed_full`, `killed_prefix`, `killed_by_oracle`, `warning`, `raw_score`, `prefix_score`, `mutation_score`.

### 4.4 strengthen
Claude dipanggil lewat `claude -p --model sonnet --output-format json --json-schema ... --tools "" --no-session-persistence` dengan login langganan. Setelan lain bawaan Claude Code. Alat hanya mencatat alias `sonnet`. Pemeriksaan pada 22 Desember 2026 dengan Claude Code 2.1.352 menunjukkan alias itu mengarah ke `claude-sonnet-5-5` (Claude Sonnet 5.5). Eksperimen dijalankan 19 Desember 2026, jadi model dan versi CLI ini ditulis sebagai versi saat pelaporan. Versi saat eksperimen tidak tercatat dan bisa berbeda karena pembaruan otomatis. Prompt berisi kode yang diuji dan test yang akan diperkuat. Prefix tidak boleh diubah, dan assertion harus memeriksa nilai konkret.

Empat validasi untuk setiap kandidat:
1. Kode bisa di-parse dan nama fungsinya sama.
2. Prefix tidak berubah (tanda tangan prefix dibandingkan lewat AST).
3. Test lulus pada kode PR.
4. Mutation score dihitung ulang dengan set mutant yang sama.

| Mode | Cara kerja |
|---|---|
| single | Satu kali prompt tanpa umpan balik |
| loop | Maksimal 3 putaran. Kegagalan validasi, baris error pytest, dan mutant yang selamat dikirim balik sebagai umpan balik |

Kode kandidat dan umpan balik setiap putaran tersimpan di `data/results/*__strengthen_{single,loop}.json` (field `rounds`, total 98 putaran).

Jenis hasil per putaran:

| Hasil putaran | Single (27) | Loop (71) |
|---|---|---|
| Skor di bawah 0,5, umpan balik mutant selamat | 18 | 48 |
| Prefix berubah | 5 | 10 |
| Gagal pada kode PR | 1 | 2 |
| Tidak dapat di-parse | 1 | 1 |
| Berhasil (0,5 atau lebih) | 2 | 10 |

Skor akhir adalah skor sesudah bila lebih baik, selain itu test asli dipertahankan. Status: `berhasil` (mencapai 0,5), `membaik`, atau `gagal`. Token dicatat terpisah: `tokens_in_raw`, `tokens_cache_read`, `tokens_cache_creation`, dan `n_calls`.

### 4.5 dataset
Subperintah `schema`, `candidates`, `prepare`, dan `batch`. Prepare melakukan clone, mencari commit base PR, membuat venv per repo (`--prefer-binary`, `--no-cache-dir`), memastikan test lulus di baseline, lalu menyimpan per PR sehingga bisa dilanjutkan bila terputus. Prepare berhenti saat target tercapai atau saat ruang disk kurang dari 4 GB.

---

## 5. Instalasi dan cara menjalankan

```bash
python -m venv .venv && source .venv/bin/activate
pip install mutmut==3.10 pytest pyarrow matplotlib
# strengthen butuh Claude Code CLI yang sudah login: claude -p
```

```bash
# scan PR (dipakai juga oleh GitHub Action)
python -m oracleguard scan --repo <repo> --base <base> --head <head> --json hasil.json --fail-on-weak

# verify
python -m oracleguard verify --repo <repo> --base <base> --head <head> --json verify.json

# strengthen pada test yang lemah menurut verify
python -m oracleguard strengthen --repo <repo> --base <base> --head <head> \
    --mode loop --select verify --verify-json verify.json --min-mutants 5 --json strengthen.json

# pipeline dataset
python -m oracleguard dataset candidates
python -m oracleguard dataset prepare
python -m oracleguard dataset batch

# analisis dan gambar (dari root proyek)
python analysis/analisis.py
python analysis/gambar_analisis.py
```

`gambar_analisis.py` otomatis menjalankan `analisis.py` lebih dulu bila `analysis/hasil` belum ada.

---

## 6. Desain eksperimen

### 6.1 Dataset dan filter
- Sumber: AIDev (`hao-li/AIDev`) [8]. PR berstatus merged, bahasa Python.
- Repo dengan 100 sampai 5.000 stars. Repo daftar link (nama mengandung awesome, books, list) dibuang.
- Repo dengan dependensi berat (torch, tensorflow, jax, vllm, triton, deepspeed, cuda) dilewati.
- Maksimal 3 PR per repo, urutan acak seed 42, target 40 test.

### 6.2 Corong sampel

| Tahap | Jumlah |
|---|---|
| Kandidat PR | 150 dari 113 repo |
| PR diproses | 101 dari 66 repo |
| Gugur: tidak mengubah test | 65 |
| Gugur: instalasi gagal | 10 |
| Gugur: dependensi berat | 7 |
| Gugur: baseline gagal | 7 |
| Gugur: clone gagal | 7 |
| Gugur: base tidak ditemukan | 1 |
| **PR siap** | **4 PR, 44 test** |

| Repo | PR | Agen | Test |
|---|---|---|---|
| f1_sensor | #80 | Codex | 23 |
| msticpy | #870 | Copilot | 1 |
| iPhotron | #435 | Jules | 5 |
| neural-memory | #108 | Codex | 15 |

### 6.3 Aturan yang dikunci sebelum analisis
- Ambang lemah 0,5, dengan sensitivitas 0,3 dan 0,7.
- Maksimal 150 mutant per file test (seed 42), karena keterbatasan waktu komputasi.
- Test dengan kurang dari 5 mutant dikeluarkan. Dengan 2 mutant, skor hanya bisa 0, 0,5, atau 1. Aturan ini buatan kami sendiri, bukan dari paper.
- Test yang gagal di baseline karena dependensi yang tidak dideklarasikan repo dikeluarkan. Tidak ada pemasangan paket khusus per repo.
- Strengthen dijalankan pada test yang lemah menurut verify, bukan menurut scan, karena scan hanya melabeli 1 test sebagai lemah.
- Statistik: Wilcoxon signed-rank (eksak untuk n sampai 20), Cliff's delta [9], AUC, dan Spearman.

### 6.4 Tujuh perbaikan saat pilot
Semua ditemukan dan diperbaiki sebelum analisis utama. Angka dari run sebelum perbaikan dibuang.

1. scan belum mengenali pytest-check.
2. Coverage per test tidak merekam thread lain (`run_in_executor`).
3. Mutant tidak aktif pada repo yang di-install editable. Sisa paket kini disalin ke `mutants/` dan diletakkan paling depan di PYTHONPATH.
4. Nomor baris dari `mutmut show` relatif terhadap fungsi. Sekarang diambil dari file `.meta`.
5. Modul yang dimuat lewat `spec_from_file_location` kini dikenali.
6. `pytest.ini` dan `conftest.py` ikut disalin ke `mutants/`, dan pytest memakai `--rootdir` eksplisit.
7. Cache `.pyc` diizinkan di `mutants/` agar paket besar tidak timeout.

Validasi: hasil demo tetap sama. Hasil f1_sensor dan file test_embedding_provider di neural-memory identik pada dua run terpisah.

---

## 7. Hasil

### 7.1 verify
- 44 test, 36 dianalisis.
- 8 dikeluarkan: 2 baseline gagal (`async_timeout` tidak ada), 3 tanpa mutant pada kode yang dieksekusi, 3 dengan kurang dari 5 mutant.
- 27 dari 36 lemah (75%).

### 7.2 RQ1: scan sebagai prediktor

| Ambang | TP | FP | FN | TN | AUC label scan | AUC jumlah assertion |
|---|---|---|---|---|---|---|
| 0,5 | 0 | 1 | 27 | 8 | 0,444 | 0,461 |
| 0,3 | | | | | 0,462 | 0,512 |
| 0,7 | | | | | 0,515 | 0,529 |

- Precision, recall, dan F1 scan pada ambang 0,5 semuanya 0.
- Spearman(label, skor) = minus 0,19. Spearman(jumlah assertion, skor) = 0,03.
- 35 dari 36 test berlabel STRONG. Satu-satunya test berlabel lemah (test_safety_car_binary_sensor, EXISTENCE_ONLY) justru kuat menurut verify (0,562).

**Peran prefix:** dari 787 bunuhan mutant, 444 (56,4%) sudah terjadi pada prefix saja. Ada 9 test yang tampak kuat menurut mutation score biasa (0,5 atau lebih), tetapi lemah setelah bunuhan prefix dikeluarkan.

### 7.3 RQ2: strengthen pada 27 test lemah

| Mode | Median sebelum ke akhir | Membaik | Mencapai 0,5 | Tanpa kandidat valid | Wilcoxon p | Cliff's delta |
|---|---|---|---|---|---|---|
| Single | 0,067 ke 0,150 | 7 | 2 | 7 | 0,0156 | 0,147 (kecil) |
| Loop | 0,067 ke 0,269 | 17 | 10 | 0 | 1,5e-5 | 0,465 (sedang) |

- Loop dibanding single: loop lebih baik pada 13 test dan tidak pernah lebih buruk (p = 2,4e-4, delta 0,359).
- Per PR dengan loop: f1_sensor 10 dari 12 mencapai 0,5 (median 0,788). iPhotron 0 dari 4, msticpy 0 dari 1, neural-memory 0 dari 10 (5 membaik).
- Test dalam satu repo tidak independen (12 dari 27 berasal dari f1_sensor), jadi p-value dibaca bersama hasil per PR.

### 7.4 Biaya

| | Single | Loop |
|---|---|---|
| Rata-rata panggilan per test | 1 | 2,63 |
| Median token output per test | 565 | 2.111 |
| Total biaya setara API (27 test) | USD 1,69 | USD 4,35 |

Biaya nyata dibayar lewat langganan Claude. Angka USD adalah setara harga API yang dilaporkan CLI.

---

## 8. Pembahasan singkat

1. **Bentuk assertion tidak sama dengan kekuatan oracle.** Agen AI hampir selalu menulis assertion nilai konkret (STRONG), tetapi assertion itu hanya memeriksa sebagian perilaku. Karena itu analisis statis gagal, dan verifikasi berbasis mutasi diperlukan.
2. **Mengeluarkan bunuhan prefix itu penting.** Tanpa koreksi ini, 9 test akan tampak kuat padahal tidak.
3. **Umpan balik membuat LLM jauh lebih efektif.** Mode loop selalu menghasilkan kandidat valid dan mengungguli single pada 13 test, dengan biaya sekitar 2,6 kali lipat.
4. **Batas penguatan ditentukan oleh prefix.** Di iPhotron dan neural-memory, prefix tidak menjangkau perilaku yang dimutasi. Assertion saja tidak bisa membunuh mutant itu, jadi yang diperlukan adalah prefix baru, dan itu di luar cakupan strengthen.

---

## 9. Ancaman validitas
- **Sampel kecil:** 4 PR dan 36 test, didominasi f1_sensor. Corong sampel menunjukkan sebagian besar PR agen tidak mengubah test atau tidak bisa dijalankan.
- **Ground truth:** mutation score bergantung pada operator mutmut dan batas 150 mutant. Ambang 0,5 diuji sensitivitasnya.
- **Aturan minimal 5 mutant** adalah keputusan kami sendiri.
- **Waktu:** beberapa test f1_sensor memakai `datetime.now()`, sehingga hasilnya bisa bergantung pada hari dijalankan. Verify dan strengthen dijalankan pada hari yang sama.
- **LLM tidak deterministik:** setiap mode hanya dijalankan sekali per test.
- **Proses LLM tidak terlihat:** ID model (`claude-sonnet-5-5`) baru dicek setelah eksperimen, temperature tidak bisa diatur lewat `claude -p`, dan prompt sistem Claude Code tidak terlihat.
- **Data latih:** repositori AIDev publik, jadi mungkin sudah ada di data latih Claude.
- **Ketergantungan antar test** dalam satu repo, sehingga p-value harus dibaca bersama hasil per PR.

---

## 10. GitHub Actions

- `action.yml` (composite) di root repo: setup-python, lalu `python -m oracleguard scan --repo . --base origin/<base_ref> --head HEAD --json oracleguard-scan.json --fail-on-weak`, dengan `PYTHONPATH` diarahkan ke `github.action_path`.
- Workflow repo: `.github/workflows/oracleguard.yml` dengan `uses: ./`, `fetch-depth: 0`, dan upload artefak `oracleguard-scan`.
- Contoh untuk repo lain: `examples/github-workflow-oracleguard.yml`.

**Demo (PR #1, branch `demo-test-lemah`):**

| Commit | Isi test | Hasil job |
|---|---|---|
| Pertama | `assert hasil is not None` | Gagal setelah 8 detik. `[LEMAH] ... EXISTENCE_ONLY`, n_weak 1, exit code 1 |
| 880a839 | `assert hasil == 80` | Lulus dalam 7 detik. `[kuat] ... STRONG`, n_weak 0, artefak 380 bytes |

Catatan jujur: berdasarkan RQ1, Action ini hanya cocok sebagai pemeriksaan cepat untuk pola yang jelas lemah (misalnya `is not None`), bukan pengganti verify.

---

## 11. Gambar analisis
Dibuat oleh `analysis/gambar_analisis.py` ke `analysis/gambar/` dalam format PNG 300 dpi dan PDF.

| File | Isi |
|---|---|
| g0_sampel | Corong sampel dan alasan PR gugur |
| g1_rq1_skor_per_label | Mutation score per label scan |
| g2_rq1_matriks_konfusi | Matriks konfusi scan dibanding verify |
| g3_rq1_roc | Kurva ROC label scan dan jumlah assertion |
| g4_prefix | Skor mentah dibanding skor setelah koreksi prefix |
| g6_rq2_per_test | Skor tiap test sebelum, single, dan loop |
| g7_rq2_ringkas | Ringkasan per mode dan per PR |
| g8_rq2_biaya | Panggilan, token, dan biaya |

Angka corong sampel di g0 ditulis tangan di skrip karena berasal dari log `dataset prepare`. Gunakan `--tanpa-sampel` untuk melewatinya.

---

## 12. Struktur folder

```
oracleguard-project/
  oracleguard/            paket utama (scan, verify, strengthen, dataset, cli, ...)
  analysis/
    analisis.py           statistik
    gambar_analisis.py    gambar
    hasil/                ringkasan.md, rq1_per_test.csv, rq2_per_test.csv
    gambar/               g0 sampai g8 tanpa g5 (png dan pdf)
  data/
    candidates.csv, sample.csv
    results/              *__scan.json, *__verify.json, *__strengthen_{single,loop}.json
    *.log                 log batch
    aidev/                dataset mentah (tidak di-git)
  examples/               test contoh dan contoh workflow
  .github/workflows/      workflow OracleGuard
  action.yml              GitHub Action
  workspace/              clone repo dan venv per PR (tidak di-git, 3,6 GB)
  backup_verify_lama/     versi sebelum 7 perbaikan pilot (tidak di-git)
```

`.gitignore` mengecualikan `.venv/`, `workspace/`, `mutants/`, `.env`, `__pycache__/`, `data/aidev/`, `backup_verify_lama/`, `*.pptx`, dan `.DS_Store`.

---

## 13. Deliverable

| Item | Lokasi |
|---|---|
| Laporan (12 referensi IEEE) | Google Docs, link di bagian atas |
| Slide akademik (24 slide, termasuk demo GitHub Actions, kebaruan, dan prompt) | `OracleGuard_Presentasi_Akademik.pptx`, siap diimpor ke Canva |
| Kode dan hasil | Repo GitHub, branch `main` (commit 59d278e) |
| Bukti demo CI | PR #1 di repo, branch `demo-test-lemah` |
| Gambar analisis | `analysis/gambar/` |

Laporan dan slide sudah diperiksa otomatis, dan bebas dari titik koma, titik tengah, em dash, en dash, serta tanda hubung ganda.

---

## 14. Kendala selama pengerjaan dan solusinya

| Kendala | Solusi |
|---|---|
| Prepare kehabisan memori pada repo raksasa (vllm) | Filter stars, nama repo, dan dependensi berat |
| Disk penuh saat prepare | Membersihkan sisa folder pip di `$TMPDIR`, `--no-cache-dir`, berhenti bila disk di bawah 4 GB |
| Clone gagal karena jaringan | Folder clone yang gagal dihapus, prepare bisa dilanjutkan per PR |
| `_run` mengembalikan None | Fungsi diganti utuh |
| verify memberi skor 0 atau None pada repo nyata | Tujuh perbaikan pilot (bagian 6.4) |
| msticpy tidak terbaca scan | Dukungan pytest-check |
| `.github/` tidak bisa ditulis lewat jembatan perangkat | Dibuat manual lewat terminal |
| `gambar_analisis.py` error karena `analysis/hasil` belum ada | Skrip kini menjalankan `analisis.py` otomatis |
| Klaim reprodusibilitas terlalu luas di draf | Dipersempit menjadi f1_sensor dan file test_embedding_provider |

---

## 15. Perawatan
- Cache Python, pytest, `mutants/`, dan pip sudah dibersihkan.
- `data/aidev` (347 MB) aman dihapus kapan saja.
- `workspace` (3,6 GB) sebaiknya disimpan sampai presentasi selesai, karena dibutuhkan bila diminta demo verify atau strengthen pada repo asli. Setelah itu boleh dihapus dengan `rm -rf workspace`.
- Jangan hapus `.venv`, `data/results`, atau `analysis`.

---

## 16. Persiapan tanya jawab

**Berapa total kode dan test-nya?** Paket OracleGuard 1.513 baris Python, ditambah skrip analisis 736 baris (total sekitar 2.250). Eksperimen memakai 44 fungsi test dari 4 PR nyata, dan 36 di antaranya dianalisis.

**Kenapa hanya 4 PR?** Dari 101 PR yang diproses, 65 tidak mengubah test sama sekali. Sisanya gugur karena tidak bisa di-install, dependensi berat, atau baseline gagal. Aturan sampel dikunci sejak awal dan tidak dilonggarkan demi menambah data.

**Kenapa scan gagal?** Agen AI hampir selalu menulis assertion nilai konkret, jadi labelnya STRONG. Masalahnya ada pada cakupan perilaku yang diperiksa, bukan bentuk assertion. Temuan ini justru menjadi hasil penting RQ1.

**Kenapa prefix dikeluarkan?** Mengikuti Hossain dkk. [2] dan TOGLL [4]. Bunuhan karena crash bukan jasa assertion. Pada data kami, porsinya 56,4%.

**Kenapa neural-memory dan iPhotron tidak naik ke 0,5?** Prefix test-nya tidak menjangkau perilaku yang dimutasi, sehingga assertion tambahan tidak berpengaruh. Strengthen sengaja tidak mengubah prefix.

**Apakah hasilnya bisa diulang?** verify deterministik (seed 42) dan sudah dicek identik pada dua run untuk f1_sensor dan file test_embedding_provider. strengthen memakai LLM, jadi hasilnya bisa sedikit berbeda.

**Apa bedanya dengan TestPilot dan MuTAP?** Keduanya membuat test baru. Kami memperkuat assertion test buatan agen AI yang sudah ada, prefix dikunci, pada PR nyata, dan skornya mengeluarkan bunuhan prefix. Umpan balik dari error maupun mutant selamat memang bukan gagasan kami.

**Berapa biayanya?** Setara API USD 1,69 untuk single dan USD 4,35 untuk loop pada 27 test. Dibayar lewat langganan Claude.

---

## 17. Referensi

[1] E. Dinella, G. Ryan, T. Mytkowicz, and S. K. Lahiri, "TOGA: A neural method for test oracle generation," in Proc. ICSE '22, 2022, pp. 2130-2141, doi: 10.1145/3510003.3510141.

[2] S. B. Hossain, A. Filieri, M. B. Dwyer, S. Elbaum, and W. Visser, "Neural-based test oracle generation: A large-scale evaluation and lessons learned," in Proc. ESEC/FSE '23, 2023, pp. 120-132, doi: 10.1145/3611643.3616265.

[3] Z. Liu, K. Liu, X. Xia, and X. Yang, "Towards more realistic evaluation for neural test oracle generation," in Proc. ISSTA '23, 2023, pp. 589-600, doi: 10.1145/3597926.3598080.

[4] S. B. Hossain and M. B. Dwyer, "TOGLL: Correct and strong test oracle generation with LLMs," in Proc. ICSE 2025, pp. 1475-1487, doi: 10.1109/ICSE55347.2025.00098.

[5] S. B. Hossain, R. Taylor, and M. Dwyer, "Doc2OracLL: Investigating the impact of documentation on LLM-based test oracle generation," Proc. ACM Softw. Eng., vol. 2, no. FSE, Art. FSE084, 2025, doi: 10.1145/3729354.

[6] I. Hayet, A. Scott, and M. d'Amorim, "ChatAssert: LLM-based test oracle generation with external tools assistance," IEEE Trans. Softw. Eng., vol. 51, no. 1, pp. 305-319, 2025, doi: 10.1109/TSE.2024.3519159.

[7] Y. Ji, J. Wang, Y. Zhou, F. Chen, and H. Yang, "An exploratory study on LLM-generated code and comments in code repositories," J. Syst. Softw., vol. 242, Art. 113026, 2026, doi: 10.1016/j.jss.2026.113026.

[8] H. Li, H. Zhang, and A. E. Hassan, "The rise of AI teammates in software engineering (SE) 3.0: How autonomous coding agents are reshaping software engineering," arXiv:2507.15003, 2025. Dataset: https://huggingface.co/datasets/hao-li/AIDev

[9] J. Romano, J. D. Kromrey, J. Coraggio, J. Skowronek, and L. Devine, "Exploring methods for evaluating group differences on the NSSE and other surveys," in Annual Meeting of the Southern Association for Institutional Research, 2006.

[10] A. Hovmöller, "mutmut: Python mutation tester," versi 3.10. https://github.com/boxed/mutmut

[11] M. Schäfer, S. Nadi, A. Eghbali, and F. Tip, "An empirical evaluation of using large language models for automated unit test generation," IEEE Trans. Softw. Eng., vol. 50, no. 1, pp. 85-105, 2024. arXiv:2302.06527.

[12] A. M. Dakhel, A. Nikanjam, V. Majdinasab, F. Khomh, and M. C. Desmarais, "Effective test generation using pre-trained large language models and mutation testing," Inf. Softw. Technol., vol. 171, Art. 107468, 2024, doi: 10.1016/j.infsof.2024.107468.
