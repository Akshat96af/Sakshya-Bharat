# Noto Sans for the officer app

- Source: Google Fonts, https://github.com/google/fonts/tree/main/ofl/notosans (`NotoSans[wdth,wght].ttf`,
  sha256 bfb7bb691513f12e734dc346c03a03f784912432d7e3fa8e56efcf906fe86b3d, downloaded 21 Dec 2026).
- Licence: SIL Open Font License 1.1 (`NotoSans-OFL.txt`), which allows bundling and modifying.
- Cut once with fontTools 4.62 (not a project dependency): Latin, Latin-1, Latin Extended-A, common punctuation,
  the rupee sign and arrows; width fixed at normal; weight kept variable from 400 to 700. 2.0 MB -> 46 KB (WOFF).
- Why Noto Sans: the font of India's government design system (UX4G); it has a Devanagari sister font for Hindi
  papers later. Served by Streamlit's static serving (`[server] enableStaticServing`, `[[theme.fontFaces]]`).
