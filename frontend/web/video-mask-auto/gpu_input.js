export class GpuInput {
  constructor(ort, { sizes = [1024, 384], willReadFrequently = true } = {}) {
    this.ort = ort;
    this.sizes = sizes.slice();
    this.willReadFrequently = willReadFrequently;
    this.entries = new Map();
    this.state = 'starting';
    this.closePromise = null;
  }

  static async create(ort, { sizes = [1024, 384], willReadFrequently = true } = {}) {
    if (typeof ort?.Tensor?.fromGpuBuffer !== 'function') throw new Error('automatic_mask_gpu_input_unsupported');
    if (!Array.isArray(sizes) || !sizes.length || new Set(sizes).size !== sizes.length ||
        sizes.some(side => ![1024, 384].includes(side)) || typeof willReadFrequently !== 'boolean') {
      throw new Error('automatic_mask_gpu_input_shape');
    }
    const input = new GpuInput(ort, { sizes, willReadFrequently });
    try { await input.initialize(); return input; }
    catch (error) { await input.destroy(); throw error; }
  }

  async initialize() {
    this.device = await this.ort.env.webgpu.device;
    if (this.state !== 'starting') throw new Error('automatic_mask_gpu_input_closed');
    const normalized = new Float32Array(256 * 3), means = [0.485, 0.456, 0.406], deviations = [0.229, 0.224, 0.225];
    for (let channel = 0; channel < 3; channel++) for (let byte = 0; byte < 256; byte++) {
      normalized[channel * 256 + byte] = (byte / 255 - means[channel]) / deviations[channel];
    }
    this.normalization = this.device.createBuffer({ size: normalized.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST });
    this.device.queue.writeBuffer(this.normalization, 0, normalized);
    for (const side of this.sizes) {
      if (this.state !== 'starting') throw new Error('automatic_mask_gpu_input_closed');
      const entry = { side, busy: false };
      this.entries.set(side, entry);
      entry.canvas = new OffscreenCanvas(side, side);
      entry.context = entry.canvas.getContext('2d', { willReadFrequently: this.willReadFrequently });
      if (!entry.context) throw new Error('automatic_mask_gpu_input_context');
      entry.texture = this.device.createTexture({ size: [side, side], format: 'rgba8unorm',
        usage: GPUTextureUsage.COPY_DST | GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.RENDER_ATTACHMENT });
      entry.buffer = this.device.createBuffer({ size: side * side * 3 * 4,
        usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC });
      const module = this.device.createShaderModule({ code: `
        @group(0) @binding(0) var image: texture_2d<f32>;
        @group(0) @binding(1) var<storage, read_write> values: array<f32>;
        @group(0) @binding(2) var<storage, read> normalized: array<f32>;
        @compute @workgroup_size(16, 16)
        fn main(@builtin(global_invocation_id) p: vec3<u32>) {
          if (p.x >= ${side}u || p.y >= ${side}u) { return; }
          let rgb = textureLoad(image, vec2<i32>(p.xy), 0).rgb;
          let i = p.y * ${side}u + p.x;
          let bytes = vec3<u32>(round(rgb * 255.0));
          values[i] = normalized[bytes.r];
          values[i + ${side * side}u] = normalized[256u + bytes.g];
          values[i + ${side * side * 2}u] = normalized[512u + bytes.b];
        }` });
      entry.pipeline = await this.device.createComputePipelineAsync({ layout: 'auto', compute: { module, entryPoint: 'main' } });
      if (this.state !== 'starting') throw new Error('automatic_mask_gpu_input_closed');
      entry.group = this.device.createBindGroup({ layout: entry.pipeline.getBindGroupLayout(0),
        entries: [{ binding: 0, resource: entry.texture.createView() }, { binding: 1, resource: { buffer: entry.buffer } },
          { binding: 2, resource: { buffer: this.normalization } }] });
    }
    this.state = 'ready';
  }

  tensor(bitmap, side = 1024, { prepared = false } = {}) {
    if (this.state !== 'ready') throw new Error('automatic_mask_gpu_input_closed');
    const entry = this.entries.get(side);
    if (!entry) throw new Error('automatic_mask_gpu_input_shape');
    if (prepared && (side !== 1024 || bitmap?.width !== side || bitmap?.height !== side)) throw new Error('automatic_mask_prepared_shape');
    if (entry.busy) throw new Error('automatic_mask_gpu_input_busy');
    entry.busy = true;
    const lease = {};
    entry.lease = lease;
    let released;
    entry.released = new Promise(resolve => { released = resolve; });
    const release = () => {
      if (entry.lease !== lease) return;
      entry.lease = null; entry.busy = false; released();
    };
    try {
      if (!prepared) {
        entry.context.imageSmoothingEnabled = true;
        entry.context.imageSmoothingQuality = 'high';
        entry.context.drawImage(bitmap, 0, 0, side, side);
      }
      this.device.queue.copyExternalImageToTexture({ source: prepared ? bitmap : entry.canvas }, { texture: entry.texture }, [side, side]);
      const encoder = this.device.createCommandEncoder();
      const pass = encoder.beginComputePass();
      pass.setPipeline(entry.pipeline); pass.setBindGroup(0, entry.group);
      pass.dispatchWorkgroups(Math.ceil(side / 16), Math.ceil(side / 16)); pass.end();
      this.device.queue.submit([encoder.finish()]);
      return this.ort.Tensor.fromGpuBuffer(entry.buffer,
        { dataType: 'float32', dims: [1, 3, side, side], dispose: release });
    } catch (error) { release(); throw error; }
  }

  destroy() {
    if (this.closePromise) return this.closePromise;
    this.state = 'closed';
    const entries = [...this.entries.values()];
    this.closePromise = (async () => {
      await Promise.all(entries.map(entry => entry.released));
      try { await this.device?.queue.onSubmittedWorkDone(); } catch (_) {}
      for (const entry of entries) {
        try { entry.buffer?.destroy(); } catch (_) {}
        try { entry.texture?.destroy(); } catch (_) {}
        if (entry.canvas) entry.canvas.width = entry.canvas.height = 1;
        entry.context = entry.pipeline = entry.group = entry.buffer = entry.texture = entry.canvas = null;
      }
      try { this.normalization?.destroy(); } catch (_) {}
      this.normalization = null;
      this.entries.clear();
    })();
    return this.closePromise;
  }
}
