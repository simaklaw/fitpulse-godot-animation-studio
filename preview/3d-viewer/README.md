# FitPulse standalone 3D viewer

This is an isolated browser preview. It is not part of `forma`, does not publish an app asset, and does not change any FitPulse production rig or animation.

## Pilot source

The default sample points to the OpenGym3D public Pages build:

- Model: `https://assiamahs.github.io/opengym3d/assets/push_up.glb`
- Exercise spec: OpenGym3D `exercises/push_up.json`
- Embedded source motion: `cc0/mesh2motion/human-addon-animations.glb#Pushup`
- Motion license in the source asset catalog: CC0-1.0
- Character source recorded by OpenGym3D: MPFB2 / MakeHuman CC0 character.
- OpenGym3D source revision reviewed for this pilot: `ea3a60130fdcfb3c4771e44d09f84ebab4ee9bae`

This is a technical test fixture, not a FitPulse-approved exercise demonstration. Its presence does not establish that its technique, anatomy, contact points, or visual quality meet FitPulse release criteria. The viewer does not synthesize, retarget, or edit animation tracks.

## Controls

- Drag / touch-drag: orbit the camera.
- Pinch: zoom.
- Front / Side / 3/4 / Back: camera presets.
- Play / Pause, timeline seek, previous/next frame, and 0.5x / 1x / 2x.
- Keyboard: Space toggles playback; left/right arrows step one source frame.

The frame-step control uses 30 fps as the source pack's declared frame rate.

## Local smoke check

```sh
node --check preview/3d-viewer/viewer.js
python3 -m unittest discover -s preview/3d-viewer/tests -v
```

## Publish as a temporary GitHub Pages preview

The repository currently has GitHub Pages disabled. The workflow uploads a Pages artifact on each matching push/PR. To publish a live URL, an owner must enable Pages for this repository using **Settings → Pages → Build and deployment → Source: GitHub Actions**, then add repository variable `FITPULSE_PREVIEW_PAGES=true` under **Settings → Secrets and variables → Actions → Variables** and re-run `Standalone 3D viewer preview`.

The deploy job is deliberately gated by that variable. No repository setting is changed by this PR.
