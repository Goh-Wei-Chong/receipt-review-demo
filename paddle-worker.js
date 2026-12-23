// Only the already resized pixels cross this worker boundary.
import { createReader } from "./paddle-runtime.js";

let reader;
self.onmessage = async ({ data }) => {
  try {
    if (data === null) {
      reader = await createReader();
      self.postMessage({ ready: true });
    } else {
      self.postMessage({ items: await reader.read(data) });
    }
  } catch {
    self.postMessage({ failed: true });
  }
};
