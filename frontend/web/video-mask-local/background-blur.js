export class LocalBackgroundBlur {
  constructor(width, height) {
    this.width = width;
    this.height = height;
    this.smallWidth = Math.ceil(width / 4);
    this.smallHeight = Math.ceil(height / 4);
    const make = (w, h, read = false) => {
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      return { canvas, context: canvas.getContext('2d', { willReadFrequently: read }) };
    };
    this.masked = make(width, height);
    this.small = make(this.smallWidth, this.smallHeight);
    this.blurred = make(this.smallWidth, this.smallHeight, true);
    this.reserve = make(this.smallWidth, this.smallHeight, true);
    if (![this.masked, this.small, this.blurred, this.reserve].every(item => item.context) ||
        !('filter' in this.blurred.context)) {
      this.destroy();
      throw Error('local_background_blur_unsupported');
    }
  }

  draw(target, source, foreground, radius) {
    const { width, height, smallWidth, smallHeight } = this;
    const masked = this.masked.context;
    masked.clearRect(0, 0, width, height);
    masked.globalCompositeOperation = 'source-over';
    masked.drawImage(source, 0, 0, width, height);
    masked.globalCompositeOperation = 'destination-out';
    masked.drawImage(foreground, 0, 0, width, height);
    masked.globalCompositeOperation = 'source-over';

    const small = this.small.context;
    small.clearRect(0, 0, smallWidth, smallHeight);
    small.drawImage(this.masked.canvas, 0, 0, smallWidth, smallHeight);
    const blurred = this.blurred.context;
    blurred.clearRect(0, 0, smallWidth, smallHeight);
    const filter = `blur(${Math.max(0, Number(radius) || 10) / 4}px)`;
    blurred.filter = filter;
    blurred.drawImage(this.small.canvas, 0, 0);
    blurred.filter = 'none';
    const pixels = blurred.getImageData(0, 0, smallWidth, smallHeight);
    for (let i = 3; i < pixels.data.length; i += 4) {
      if (pixels.data[i] !== 0) pixels.data[i] = 255;
    }
    blurred.putImageData(pixels, 0, 0);

    small.clearRect(0, 0, smallWidth, smallHeight);
    small.drawImage(source, 0, 0, smallWidth, smallHeight);
    const reserve = this.reserve.context;
    reserve.clearRect(0, 0, smallWidth, smallHeight);
    reserve.filter = filter;
    reserve.drawImage(this.small.canvas, 0, 0);
    reserve.filter = 'none';
    const reservePixels = reserve.getImageData(0, 0, smallWidth, smallHeight);
    for (let i = 3; i < reservePixels.data.length; i += 4) reservePixels.data[i] = 255;
    reserve.putImageData(reservePixels, 0, 0);
    target.drawImage(this.reserve.canvas, 0, 0, width, height);
    target.drawImage(this.blurred.canvas, 0, 0, width, height);
  }

  destroy() {
    for (const item of [this.masked, this.small, this.blurred, this.reserve]) {
      if (item) item.canvas.width = item.canvas.height = 1;
    }
  }
}
