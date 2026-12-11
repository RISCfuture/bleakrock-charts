# Preview site

The chart library has two map details and three full-size terminal samples. Readers can switch charts, open a higher-resolution image or download the complete pilot ZIP. The site needs no JavaScript, external fonts or game installation.

## Build locally

From the repository root, run the following with Python 3.11 or newer.

```sh
python tools/build_site.py --output _site
python -m http.server 8000 --bind 127.0.0.1 --directory _site
```

Open [the local preview](http://127.0.0.1:8000/). The build uses the Python standard library, the template and stylesheet in `site/`, the catalog in `site/library.json` and the checked-in samples in `site/previews/`. Each page uses relative paths, so the same output works under the repository’s Pages subdirectory. Pass `--repository OWNER/REPOSITORY` to build links for a fork.

## Refresh an edition

Use the three final PDFs that will go into the ZIP. Set the tag to the upcoming **chart edition** and the build to the matching **Steam build ID**. The refresh uses PyMuPDF and Pillow, both included by the development install.

```sh
python -m pip install -e ".[dev]"
python tools/build_site.py --refresh-previews path/to/final-pdfs --edition v1.0.0 --game-build 27120041
python tools/build_site.py --check-pack path/to/final-pdfs --edition v1.0.0 --game-build 27120041
python tools/build_site.py
```

The catalog sets crop rectangles in PDF points from the top left of the single-page enroute sheets. For a terminal sample, specify the exact PDF bookmark. The renderer resolves the bookmark on each run so page insertions do not move the sample to another plate. Update the descriptive copy and selectors when the underlying chart coverage changes.

The refresh records the SHA-256 hashes of the source PDFs and rendered WebP files, the rendering selections, pixel dimensions, chart edition and Steam build in `site/previews/manifest.json`. The Pages build checks the images and selections. The release workflow checks the actual PDF bytes against the same manifest. Refresh after rebuilding a PDF, including when only its embedded metadata changes. Inspect the pages locally and include the updated images and manifest with the edition’s source changes.

## Deploy

Select **GitHub Actions** under **Settings → Pages → Build and deployment → Source** in the repository. A push to `main` builds the HTML and uploads `_site/` as the Pages artifact. To rebuild the current site manually, run **Publish chart previews** from the Actions tab on `main`. The deployment environment reports the published URL. [GitHub Pages custom workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)
