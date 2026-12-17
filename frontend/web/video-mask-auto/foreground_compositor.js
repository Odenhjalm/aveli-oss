export class ForegroundCompositor {
  constructor({ width = 1280, height = 720, canvas } = {}) {
    if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1) {
      throw new Error('automatic_mask_compositor_shape');
    }
    this.width = width; this.height = height;
    this.canvas = canvas || document.createElement('canvas');
    this.canvas.width = width; this.canvas.height = height;
    this.resources = []; this.closed = false; this.lost = false;
    this.generation = null; this.sequence = 0;
    this.onContextLost = event => { event.preventDefault(); this.lost = true; };
    this.canvas.addEventListener?.('webglcontextlost', this.onContextLost);
    try {
      const gl = this.gl = this.canvas.getContext('webgl2', { alpha: true, antialias: false,
        premultipliedAlpha: false, preserveDrawingBuffer: true, depth: false, stencil: false });
      if (!gl) throw new Error('automatic_mask_compositor_unsupported');
      const shader = (kind, source) => {
        const value = gl.createShader(kind);
        if (!value) throw new Error('automatic_mask_compositor_resource');
        this.resources.push(['deleteShader', value]);
        gl.shaderSource(value, source); gl.compileShader(value);
        if (!gl.getShaderParameter(value, gl.COMPILE_STATUS)) throw new Error('automatic_mask_compositor_shader');
        return value;
      };
      const vertex = shader(gl.VERTEX_SHADER, `#version 300 es
        const vec2 position[3] = vec2[3](vec2(-1.,-1.), vec2(3.,-1.), vec2(-1.,3.));
        void main() { gl_Position = vec4(position[gl_VertexID], 0., 1.); }`);
      const fragment = shader(gl.FRAGMENT_SHADER, `#version 300 es
        precision highp float;
        uniform sampler2D rgb;
        uniform sampler2D alpha;
        uniform int imageHeight;
        out vec4 colour;
        void main() {
          ivec2 pixel = ivec2(int(gl_FragCoord.x), imageHeight - 1 - int(gl_FragCoord.y));
          colour = vec4(texelFetch(rgb, pixel, 0).rgb, texelFetch(alpha, pixel, 0).r);
        }`);
      this.program = gl.createProgram();
      if (!this.program) throw new Error('automatic_mask_compositor_resource');
      this.resources.push(['deleteProgram', this.program]);
      gl.attachShader(this.program, vertex); gl.attachShader(this.program, fragment); gl.linkProgram(this.program);
      if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) throw new Error('automatic_mask_compositor_program');
      gl.useProgram(this.program); gl.uniform1i(gl.getUniformLocation(this.program, 'rgb'), 0);
      gl.uniform1i(gl.getUniformLocation(this.program, 'alpha'), 1);
      gl.uniform1i(gl.getUniformLocation(this.program, 'imageHeight'), height);
      const texture = (unit, format) => {
        const value = gl.createTexture();
        if (!value) throw new Error('automatic_mask_compositor_resource');
        this.resources.push(['deleteTexture', value]);
        gl.activeTexture(unit); gl.bindTexture(gl.TEXTURE_2D, value);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.texStorage2D(gl.TEXTURE_2D, 1, format, width, height);
        return value;
      };
      this.rgb = texture(gl.TEXTURE0, gl.RGBA8); this.alpha = texture(gl.TEXTURE1, gl.R8);
      gl.disable(gl.BLEND); gl.disable(gl.DITHER); gl.disable(gl.DEPTH_TEST); gl.disable(gl.STENCIL_TEST);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
      if (gl.getError() !== gl.NO_ERROR) throw new Error('automatic_mask_compositor_initialize');
    } catch (error) { this.destroy(); throw error; }
  }

  render(snapshot, alpha, { generation, frameSequence } = {}) {
    if (this.closed || this.lost || this.gl.isContextLost()) throw new Error('automatic_mask_compositor_closed');
    if (snapshot?.width !== this.width || snapshot?.height !== this.height ||
        (typeof HTMLVideoElement !== 'undefined' && snapshot instanceof HTMLVideoElement) ||
        !(alpha instanceof Uint8Array) || alpha.length !== this.width * this.height) {
      throw new Error('automatic_mask_compositor_shape');
    }
    if (!Number.isSafeInteger(generation) || generation < 0 || !Number.isSafeInteger(frameSequence) || frameSequence < 1 ||
        (this.generation !== null && (generation < this.generation || (generation === this.generation && frameSequence <= this.sequence)))) {
      throw new Error('automatic_mask_compositor_identity');
    }
    const gl = this.gl;
    gl.useProgram(this.program); gl.viewport(0, 0, this.width, this.height);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.rgb);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, snapshot);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, this.alpha);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, this.width, this.height, gl.RED, gl.UNSIGNED_BYTE, alpha);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw new Error('automatic_mask_compositor_render');
    this.generation = generation; this.sequence = frameSequence;
    return { canvas: this.canvas, generation, frameSequence };
  }

  destroy() {
    if (this.closed) return;
    this.closed = true;
    this.canvas?.removeEventListener?.('webglcontextlost', this.onContextLost);
    for (const [method, resource] of this.resources || []) { try { this.gl?.[method](resource); } catch (_) {} }
    this.resources = [];
    if (this.canvas) this.canvas.width = this.canvas.height = 1;
    this.program = this.rgb = this.alpha = this.gl = null;
  }
}
