# Licensed fonts (optional)

The app is designed around four fonts that are not free for websites:

| File name to use | Font | Role |
|---|---|---|
| `sd-dystopian.woff2` | SD Dystopian (Sudezine) | big titles |
| `aquire.woff2` | Aquire (Sesohq) | subheadings and big numbers |
| `technix.woff2` | Technix (Pekotype) | subtitles and labels |
| `quicking.woff2` | Quicking (Brandsemut) | the smallest words |

Until a file is here, the app uses a free, open-licensed look-alike from Google Fonts (Tektur, Orbitron,
Michroma and Sora). `.woff`, `.otf` and `.ttf` also work; use exactly the file names above. Extra weights
can be added as `<name>-light.<ext>` and `<name>-bold.<ext>`.

**Licensing.** Showing a font on a website sends the font file to every visitor, so you need a license that
allows web embedding. The free downloads of these fonts are for personal use only. Font files in this folder are
gitignored so they can't be published by accident. If your license allows web use, publish them with
`git add -f app/static/fonts/<file>`.
