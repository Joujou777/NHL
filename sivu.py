name: Paivita tilastot
on:
  workflow_dispatch:
  schedule:
    - cron: "0 8 * * *"
    - cron: "7,37 17-23,0-6 * * *"
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: paivita-tilastot
jobs:
  sivu:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
    steps:
      - uses: actions/checkout@v4
      - run: python3 sivu.py && mkdir public && mv index.html public/
      - uses: actions/upload-pages-artifact@v3
        with:
          path: public
      - uses: actions/deploy-pages@v4
