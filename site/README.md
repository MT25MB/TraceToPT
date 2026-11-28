# Static site

This folder is published as-is by `.github/workflows/pages.yml`. In the
repository settings, set Pages > Build and deployment > Source to
"GitHub Actions" before the first deploy.

- `index.html`, `styles.css`, `app.js` — the page and its sample topology viewer.
- `sample_topology.json` — a copy of `../examples/sample_topology.json`. The
  browser needs a file inside the published folder, so the copy is required.
- `config.js` — the path used to load the sample, plus a raw GitHub fallback URL.
- `favicon.svg` — a flat monochrome mark.

To update the sample after changing the example data:

```sh
cp ../examples/sample_topology.json ./sample_topology.json
```

To preview locally, serve the folder over HTTP. Opening `index.html` from disk
blocks `fetch` in most browsers.

```sh
cd site
python -m http.server 8000
```

Then open `http://localhost:8000`. The raw GitHub fallback in `config.js` lets
the sample load when the local file is missing and the network is available.

Repository links in `index.html` point to
`https://github.com/MT25MB/TraceToPT`. Change them there and in `config.js` if
the repository moves.
