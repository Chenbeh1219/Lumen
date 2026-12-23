// Passes the microphone's sound to the page in small blocks.
class Tap extends AudioWorkletProcessor {
  process(inputs) {
    const samples = inputs[0][0];
    if (samples) this.port.postMessage(samples.slice());
    return true;
  }
}
registerProcessor("tap", Tap);
