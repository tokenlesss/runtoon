// Films a cartoon, frame by frame. `svg` is only ever used as an image, so nothing in it can run.
async function filmCartoon(svg, total, progress) {
  const fps = 30, frames = Math.max(1, Math.round(total * fps));
  const moving = svg.replaceAll("prefers-reduced-motion", "runtoon-never"); // a film moves for everyone
  const still = async (t) => {
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(moving.replace("</style>", `*{animation-delay:-${t.toFixed(3)}s!important;animation-play-state:paused!important}</style>`));
    await img.decode();
    return img;
  };
  const first = await still(0), width = 1440, height = 2 * Math.round(width * first.naturalHeight / first.naturalWidth / 2);
  const canvas = Object.assign(document.createElement("canvas"), { width, height }), pen = canvas.getContext("2d");
  const draw = (img) => { pen.fillStyle = "#fff"; pen.fillRect(0, 0, width, height); pen.drawImage(img, 0, 0, width, height); };
  draw(first);

  const config = { codec: width * height > 8192 * 256 ? "avc1.640032" : "avc1.640028", width, height, bitrate: 6e6, framerate: fps, avc: { format: "avc" } };
  const exact = window.VideoEncoder && (await VideoEncoder.isConfigSupported(config).catch(() => ({}))).supported;
  if (exact) {
    try {
      const samples = [];
      let info, broke;
      const encoder = new VideoEncoder({
        output: (chunk, about) => {
          info ??= about?.decoderConfig;
          const data = new Uint8Array(chunk.byteLength);
          chunk.copyTo(data);
          samples.push({ data, key: chunk.type === "key" });
        },
        error: (e) => { broke = e; },
      });
      encoder.configure(config);
      for (let i = 0; i < frames && !broke; i++) {
        draw(await still(i / fps));
        const frame = new VideoFrame(canvas, { timestamp: Math.round(i * 1e6 / fps), duration: Math.round(1e6 / fps) });
        encoder.encode(frame, { keyFrame: i % (2 * fps) === 0 });
        frame.close();
        while (encoder.encodeQueueSize > 8 && !broke) await new Promise((ok) => setTimeout(ok, 5));
        progress(i / frames);
      }
      if (!broke) await encoder.flush();
      if (broke) throw broke;
      return new Blob(filmToMp4(width, height, fps, new Uint8Array(info.description), info.colorSpace, samples), { type: "video/mp4" });
    } catch (e) {
      console.warn("runtoon: films in real time instead,", e);
    }
  }

  const kind = window.MediaRecorder && ["video/mp4;codecs=avc1.640028", "video/mp4", "video/webm;codecs=vp9", "video/webm"].find((k) => MediaRecorder.isTypeSupported(k));
  if (!kind) throw new Error("it has no way to record one");
  draw(first);
  const parts = [], tape = new MediaRecorder(canvas.captureStream(fps), { mimeType: kind, videoBitsPerSecond: 6e6 });
  tape.ondataavailable = (e) => parts.push(e.data);
  const ended = new Promise((ok) => { tape.onstop = ok; });
  tape.start();
  const from = performance.now();
  for (let t = 0; t < total; t = (performance.now() - from) / 1000) {
    draw(await still(t));
    progress(t / total);
    await new Promise((ok) => setTimeout(ok, 5));
  }
  tape.stop();
  await ended;
  return new Blob(parts, { type: kind.split(";")[0] });
}

// An MP4 file with one H.264 track and its table of contents in front, which is what most apps and sites expect.
function filmToMp4(width, height, fps, setup, color, samples) {
  const n16 = (n) => [n >> 8 & 255, n & 255], n32 = (n) => [n >>> 24, n >> 16 & 255, n >> 8 & 255, n & 255];
  const text = (s) => [...s].map((c) => c.charCodeAt(0)), zeros = (n) => Array(n).fill(0);
  const box = (name, ...parts) => { const body = parts.flat(); return [...n32(body.length + 8), ...text(name), ...body]; };
  const full = (name, flags, ...parts) => box(name, n32(flags), ...parts);
  const square = [...n32(0x10000), ...zeros(12), ...n32(0x10000), ...zeros(12), ...n32(0x40000000)];
  const count = samples.length, bytes = samples.reduce((sum, s) => sum + s.data.length, 0);
  const codes = { bt709: 1, smpte170m: 6, bt470bg: 5, "iec61966-2-1": 13 };
  const colors = color?.matrix ? box("colr", text("nclx"), n16(codes[color.primaries] ?? 2), n16(codes[color.transfer] ?? 2), n16(codes[color.matrix] ?? 2), [color.fullRange ? 128 : 0]) : [];
  const kinds = box("ftyp", text("isom"), n32(512), text("isomiso2avc1mp41"));
  const index = (offset) => box("moov",
    full("mvhd", 0, zeros(8), n32(fps), n32(count), n32(0x10000), n16(0x100), zeros(10), square, zeros(24), n32(2)),
    box("trak",
      full("tkhd", 3, zeros(8), n32(1), zeros(4), n32(count), zeros(16), square, n16(width), n16(0), n16(height), n16(0)),
      box("mdia",
        full("mdhd", 0, zeros(8), n32(fps), n32(count), n16(0x55c4), n16(0)),
        full("hdlr", 0, zeros(4), text("vide"), zeros(12), text("runtoon"), [0]),
        box("minf",
          full("vmhd", 1, zeros(8)),
          box("dinf", full("dref", 0, n32(1), full("url ", 1))),
          box("stbl",
            full("stsd", 0, n32(1), box("avc1", zeros(6), n16(1), zeros(16), n16(width), n16(height), n32(0x480000), n32(0x480000), zeros(4), n16(1), zeros(32), n16(24), n16(65535), box("avcC", [...setup]), colors)),
            full("stts", 0, n32(1), n32(count), n32(1)),
            full("stss", 0, n32(samples.filter((s) => s.key).length), samples.flatMap((s, i) => s.key ? n32(i + 1) : [])),
            full("stsc", 0, n32(1), n32(1), n32(count), n32(1)),
            full("stsz", 0, n32(0), n32(count), samples.flatMap((s) => n32(s.data.length))),
            full("stco", 0, n32(1), n32(offset)))))));
  const offset = kinds.length + index(0).length + 8;
  return [new Uint8Array([...kinds, ...index(offset), ...n32(bytes + 8), ...text("mdat")]), ...samples.map((s) => s.data)];
}
