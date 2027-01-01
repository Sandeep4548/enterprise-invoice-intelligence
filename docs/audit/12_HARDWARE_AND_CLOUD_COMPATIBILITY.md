# 12 — Hardware & Cloud Compatibility Audit

- **Host:** `VINCENZO` (Windows 11 64-bit, i3-1115G4 2C/4T, 7.75 GiB RAM, Intel UHD, no NVIDIA GPU).
- **Available RAM during audit:** `~737 MB` free (Windows + editor + browser + Postgres + dev servers).
- **Disk free:** `C:` `64.93 GB` · `D:` `206.30 GB`.
- **Compliance check:**
  - Zero GPU frameworks (`torch`, `cuda`, `vllm`, `transformers`) installed locally.
  - Zero 8B+ VLM weights downloaded.
  - Zero unnecessary Docker containers or Kubernetes manifests.
  - Single-worker local execution (`max_concurrent_workers: 1`).
  - Measured local peak RSS (`pypdfium2`, 2-page PDF @ 150 DPI): **`66.45 MB` peak, `49.65 MB` end (`239 ms`)**.
  - Cloud inference distinction documented: Kaggle/Colab Free are strictly offline/batch experimentation platforms — never assumed to provide continuous production APIs.
