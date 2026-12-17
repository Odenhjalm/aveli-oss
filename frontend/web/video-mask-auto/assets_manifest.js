export const CANDIDATE_VERSION = "rf-memory-web-v1";
export const ASSET_MANIFEST = {
  "schema": "aveli-automatic-mask-assets/1",
  "candidateVersion": "rf-memory-web-v1",
  "runtime": "onnxruntime-web/1.30.0",
  "status": "OWNER_TRIAL_DEFAULT_OFF",
  "files": {
    "runtime": {
      "url": "/vendor/automatic-mask/rf-memory-web-v1/ort.webgpu.bundle.min.mjs",
      "bytes": 117732,
      "sha256": "0730816731ce2cdfb06f273da065d4a1c7091eb9d1756a83b2916c8a89d015e2"
    },
    "wasmLoader": {
      "url": "/vendor/automatic-mask/rf-memory-web-v1/ort-wasm-simd-threaded.asyncify.mjs",
      "bytes": 53057,
      "sha256": "3d1c85995364bb643302fc6fd877a0c3ba5ae72401815e0f24828a53d9191e28"
    },
    "wasm": {
      "url": "/vendor/automatic-mask/rf-memory-web-v1/ort-wasm-simd-threaded.asyncify.wasm",
      "bytes": 26781914,
      "sha256": "39f9f0894d478800487ed9f7dbe92618498db320cf55c8e3d89adff8dce658da"
    },
    "detector": {
      "url": "/vendor/automatic-mask/rf-memory-web-v1/rfdetr-seg-small.onnx",
      "bytes": 123372466,
      "sha256": "b7acfdcf158c53113e8a7843bd579ad9a4619c869968dcaf352dde85fca9120f"
    }
  }
};
