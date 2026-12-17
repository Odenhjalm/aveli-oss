import { AutomaticMaskRuntime } from './runtime.js';

let runtime = null;
let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  queue = queue.then(async () => {
    try {
      if (data.type === 'initialize') {
        if (runtime) throw new Error('already_initialized');
        runtime = new AutomaticMaskRuntime();
        await runtime.initialize();
        self.postMessage({ requestId: data.requestId, ready: true });
      } else if (data.type === 'reset') {
        if (!runtime) throw new Error('not_initialized');
        runtime.reset();
        self.postMessage({ requestId: data.requestId });
      } else if (data.type === 'frame') {
        if (!runtime) throw new Error('not_initialized');
        const result = await runtime.frame(data.bitmap, data);
        try { self.postMessage({ requestId: data.requestId, ...result }, [result.foreground]); }
        catch(error) { result.foreground?.close(); throw error; }
      } else throw new Error('unsupported_message');
    } catch (_) {
      self.postMessage({ requestId: data.requestId, error: 'automatic_mask_processing_failed' });
    } finally { data.bitmap?.close(); data.preparedBitmap?.close(); }
  });
};
