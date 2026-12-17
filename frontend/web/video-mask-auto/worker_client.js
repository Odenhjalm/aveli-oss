export class MaskWorkerClient {
  constructor() {
    this.worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' });
    this.pending = new Map();
    this.sequence = 0;
    this.closed = false;
    this.worker.onmessage = ({ data }) => {
      if (Number.isSafeInteger(data?.frameSequence)) data.clientReceivedAtMs = performance.now();
      const request = this.pending.get(data?.requestId);
      if (!request) { data?.foreground?.close(); return; }
      this.pending.delete(data.requestId);
      clearTimeout(request.timer);
      if (data.error) { data.foreground?.close(); request.reject(new Error('automatic_mask_processing_failed')); }
      else request.resolve(data);
    };
    this.worker.onerror = () => this.close(new Error('automatic_mask_worker_failed'));
    this.worker.onmessageerror = () => this.close(new Error('automatic_mask_worker_failed'));
  }

  request(type, body = {}, transfer = []) {
    const releaseUnsent = () => {
      for (const item of transfer) {
        if (typeof item?.close === 'function') item.close();
      }
    };
    if (this.closed) { releaseUnsent(); return Promise.reject(new Error('automatic_mask_closed')); }
    if (this.pending.size >= 2) { releaseUnsent(); return Promise.reject(new Error('automatic_mask_busy')); }
    const requestId = ++this.sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => this.close(new Error('automatic_mask_timeout')),
        type === 'initialize' ? 120000 : 15000);
      this.pending.set(requestId, { resolve, reject, timer });
      try { this.worker.postMessage({ type, requestId, ...body }, transfer); }
      catch (error) { releaseUnsent(); this.pending.delete(requestId); clearTimeout(timer); reject(error); }
    });
  }

  close(error = new Error('automatic_mask_cancelled')) {
    if (this.closed) return;
    this.closed = true;
    this.worker.terminate();
    for (const request of this.pending.values()) {
      clearTimeout(request.timer);
      request.reject(error);
    }
    this.pending.clear();
  }
}
