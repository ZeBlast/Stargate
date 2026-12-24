# Stargate website

This branch is the site at https://zeblast.github.io/Stargate/:

- `index.html`, `landing.css`, `landing.js`, `images/`, `fonts/`: the landing page
- `hero.js`: the moving starmap behind the headline. It runs the preview's own `demo/starmap.js`, so rebuilding the preview updates it too; `images/hero.webp` and `images/hero-phone.webp` are the stills shown first
- `images/social.jpg`: the picture shown when the site's link is shared
- `privacy.html`: the privacy policy (also served at `/privacy`)
- `demo/`: a view-only preview that runs the real Stargate interface on example pictures
- `tools/`: how the preview is made

## Rebuilding the preview

You need Python 3.11+, Node and Chrome. From this folder:

```
cd tools && npm install && cd ..
py tools/build_demo.py <path to a Stargate checkout> [--smart-from <a hub folder with smart search on>]
```

It starts a demo hub with generated pictures, records what the app asks it for, copies the app's web files into `demo/`, and checks that nothing is missing and nothing private got in. Then check the result:

```
py tools/serve.py          # http://127.0.0.1:8099/Stargate/
node tools/check_demo.js
node tools/check_site.js
```

`tools/DESIGN.md` explains how the preview works.
