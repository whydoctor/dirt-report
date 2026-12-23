# Dirt Report — the website

This folder is the Dirt Report website. It runs entirely in the
visitor's browser, so it needs no server and costs nothing to host on GitHub Pages.

- It reads the same data files the daily update already saves in `data/tables/`
  (straight from GitHub), so it updates itself every day with no extra steps.
- To turn it off, go to the repository's **Settings → Pages** and set the source to **None**.

Files: `index.html` (the page), `app.js` (the logic), `app.css` (the look),
`vendor/` (two free open-source libraries: PapaParse for reading CSV files, Leaflet for the map).
The county list and source descriptions are copied from `dirt/settings.py`; if those change,
update the top of `app.js` to match.

When you change `app.css` or `app.js`, also change the `?v=...` number after their names in
`index.html`. That makes browsers fetch the new files instead of using an old saved copy.
