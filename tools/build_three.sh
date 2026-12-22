#!/bin/sh
# Rebuilds static/vendor/three/three.bundle.min.js from npm (see SOURCE.txt).
# Run on a developer machine; the app itself never downloads anything.
set -e
V="$(cd "$(dirname "$0")/.." && pwd)/static/vendor/three"
W="$(mktemp -d)"; cd "$W"
npm init -y >/dev/null
npm i --silent three@0.187.0 esbuild@0.24.0
cat > entry.js <<'JS'
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { SMAAPass } from "three/examples/jsm/postprocessing/SMAAPass.js";
window.THREE = Object.assign({}, THREE, { OrbitControls, EffectComposer, RenderPass, ShaderPass, UnrealBloomPass, OutputPass, SMAAPass });
JS
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=inline --target=es2020 --outfile="$V/three.bundle.min.js"
cp node_modules/three/LICENSE "$V/LICENSE"
cd "$V" && sha256sum three.bundle.min.js LICENSE > SHA256SUMS
