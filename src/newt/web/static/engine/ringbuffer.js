// The live display's memory (ringbuffer.py): the newest samples of every channel, without
// copying. Each sample is written twice, at i and at i + capacity, so the newest samples are
// always one contiguous stretch of the storage: reading them is a view, not a copy, and
// adding a chunk only touches the new samples.

export class RingBuffer {
  /** Samples are Float32Array unless `Type` says otherwise (times are always Float64Array:
   * float32 times stop telling 20 kHz samples apart after about 20 minutes of streaming). */
  constructor(n_channels, capacity, Type = Float32Array) {
    this.n = Math.trunc(n_channels);
    this.Type = Type;
    this.generation = -1;
    this._alloc(Math.max(2, Math.trunc(capacity)));
  }

  _alloc(cap) {
    this.cap = cap;
    this._t = new Float64Array(2 * cap);
    this._y = Array.from({ length: this.n }, () => new this.Type(2 * cap));
    this._w = 0;              // where the next sample goes (0..cap-1)
    this._count = 0;          // how many samples are held (≤ cap)
    this._restart();
  }

  _restart() {
    // Each sample's number in the stream: the oldest held is first(). They count on until the
    // buffer is cleared or resized; generation changes then.
    this.total = 0;
    this.generation += 1;
  }

  get length() { return this._count; }

  clear() {
    this._w = this._count = 0;
    this._restart();
  }

  /** The stream number of the oldest sample held. */
  first() { return this.total - this._count; }

  /** Add samples t (m) and rows (one array of m per channel); only the newest `cap` are kept. */
  append(t, rows) {
    let m = t.length, from = 0;
    if (m === 0) return;
    this.total += m;
    if (m > this.cap) { from = m - this.cap; m = this.cap; }
    const cap = this.cap, w = this._w, head = Math.min(m, cap - w);
    const put = (dst, src) => {
      dst.set(src.subarray(from, from + head), w);
      dst.set(src.subarray(from, from + head), w + cap);
      if (head < m) {
        dst.set(src.subarray(from + head, from + m), 0);
        dst.set(src.subarray(from + head, from + m), cap);
      }
    };
    put(this._t, t);
    for (let i = 0; i < this.n; i++) put(this._y[i], rows[i]);
    this._w = (w + m) % cap;
    this._count = Math.min(cap, this._count + m);
  }

  _start() { return (this._w - this._count + this.cap) % this.cap; }

  /** Times of the samples held, oldest first (a view). */
  get t() { const s = this._start(); return this._t.subarray(s, s + this._count); }

  /** Channel i's samples held, oldest first (a view). */
  row(i) { const s = this._start(); return this._y[i].subarray(s, s + this._count); }

  /** Every channel's samples held (views). */
  get y() { const s = this._start(); return this._y.map((r) => r.subarray(s, s + this._count)); }

  /** A new capacity, keeping the newest samples that fit. */
  resize(capacity) {
    capacity = Math.max(2, Math.trunc(capacity));
    if (capacity === this.cap) return;
    const t = this.t.slice(), y = this.y.map((r) => r.slice());
    this._alloc(capacity);
    this.append(t, y);
  }
}
