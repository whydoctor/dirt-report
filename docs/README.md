# Dirt Report — GitHub Pages version (trial)

This folder is a plain web page version of the Dirt Report. It runs entirely in the
visitor's browser, so it needs no server and costs nothing to host on GitHub Pages.

- It reads the same data files the daily update already saves in `data/tables/`
  (straight from GitHub), so it updates itself every day with no extra steps.
- Nothing outside this folder is used or changed. The Streamlit app keeps working as before.
- To turn it off, go to the repository's **Settings → Pages** and set the source to **None**,
  or delete this folder.

Files: `index.html` (the page), `app.js` (the logic), `app.css` (the look),
`vendor/` (two free open-source libraries: PapaParse for reading CSV files, Leaflet for the map).
The county list and source descriptions are copied from `dirt/settings.py`; if those change,
update the top of `app.js` to match.
