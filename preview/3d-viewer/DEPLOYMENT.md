# Temporary GitHub Pages deployment

The repository owner has enabled GitHub Pages with the GitHub Actions source.

The workflow `.github/workflows/preview-3d-viewer.yml` deploys the static viewer from a branch push only when the repository Actions variable `FITPULSE_PREVIEW_PAGES` is set to the string `true`. Pull-request runs validate and package the viewer but never deploy it.

The deploy job publishes the artifact to the repository's configured Pages site. The deployed URL is taken from the GitHub Actions deployment output; do not infer it from the repository name.
