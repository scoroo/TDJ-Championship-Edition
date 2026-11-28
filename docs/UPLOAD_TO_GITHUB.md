# Upload to a NEW PRIVATE GitHub repository

Proposed repository: `scoroo/TDJ-Championship-Edition` (Private)

1. Open https://github.com/new
2. Owner: `scoroo`, Repository name: `TDJ-Championship-Edition`, visibility: **Private**. Do not initialize with a README (this package includes one).
3. Create the repository.
4. Extract `TDJ_Championship_GitHub_Ready_v2.5.6_WITH_IMAGES.zip` locally.
5. On the new repository page, use **uploading an existing file**, then upload the extracted project files/folders, preserving paths (`src`, `releases`, `docs`, `README.md`, `SHA256SUMS.txt`, `.gitignore`). GitHub Web supports files smaller than 25 MiB; here the largest file is the 12 MB engine.
6. Commit to `main` and verify that the README renders the images.

Alternative for Git users:

```sh
git init
git add .
git commit -m "Initial TDJ Championship Edition v2.5.6"
git branch -M main
git remote add origin https://github.com/scoroo/TDJ-Championship-Edition.git
git push -u origin main
```

**Do not switch the repo to public**: `releases` contains the private organizer build.
