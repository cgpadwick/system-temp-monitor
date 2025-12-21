from __future__ import annotations

import asyncio
import logging
import json
import os
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response, StreamingResponse

from .collectors import collect_all
from .prom import PrometheusExporter
from .store import Sample, TimeSeriesStore


HOST = os.getenv("MONITOR_HOST", "0.0.0.0")
PORT = int(os.getenv("MONITOR_PORT", "9090"))
SAMPLE_INTERVAL_S = float(os.getenv("MONITOR_SAMPLE_INTERVAL_S", "1.0"))
HISTORY_SECONDS = int(os.getenv("MONITOR_HISTORY_SECONDS", "900"))  # 15 minutes

MAX_POINTS = max(10, int(HISTORY_SECONDS / max(SAMPLE_INTERVAL_S, 0.1)))

log = logging.getLogger("monitor")


@asynccontextmanager
async def _lifespan(_: FastAPI):
  # Prime cpu_percent so first reading isn't 0.0
  try:
    import psutil

    psutil.cpu_percent(interval=None)
  except Exception:
    pass

  sampler_task = asyncio.create_task(_sampler_loop(), name="monitor-sampler")
  try:
    yield
  finally:
    sampler_task.cancel()
    try:
      await sampler_task
    except asyncio.CancelledError:
      pass


app = FastAPI(title="monitor", lifespan=_lifespan)
store = TimeSeriesStore(max_points=MAX_POINTS)
prom = PrometheusExporter()


INDEX_HTML = """<!doctype html>
<html lang=\"en\">
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>monitor</title>
  <link rel=\"stylesheet\" href=\"https://unpkg.com/uplot@1.6.30/dist/uPlot.min.css\" />
  <style>
    :root { color-scheme: dark; }
    body { margin: 16px; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }
    .row { display: grid; grid-template-columns: 1fr; gap: 16px; }
    .card { border: 1px solid #333; border-radius: 8px; padding: 12px; }
    .meta { display: flex; gap: 16px; flex-wrap: wrap; color: #bbb; font-size: 12px; }
    .title { font-weight: 600; margin-bottom: 8px; }
    .warn { color: #ffb86c; }
    a { color: inherit; }

    /*
      uPlot's default CSS uses `width: min-content`, which can cause the page to
      horizontally scroll as tick labels change. Force the plot to fill its
      container so the Y-axis remains visible.
    */
    .uplot { width: 100% !important; max-width: 100% !important; }
    .uplot .u-wrap { width: 100% !important; }
    .uplot .u-under { z-index: 1; }
    .uplot .u-over { z-index: 2; }
    .uplot .u-axis { z-index: 3; }
  </style>
</head>
<body>
  <div class=\"meta\">
    <div><b>UI</b> (live)</div>
    <div><a href=\"/metrics\">/metrics</a></div>
    <div><a href=\"/api/latest\">/api/latest</a></div>
    <div id=\"status\" class=\"warn\">connecting…</div>
  </div>

  <div class=\"row\">
    <div class=\"card\">
      <div class=\"title\">Temperatures (°C)</div>
      <div id=\"temps\"></div>
      <div class=\"meta\">If this is empty, install/configure <code>lm-sensors</code>.</div>
    </div>

    <div class=\"card\">
      <div class=\"title\">GPU (if available)</div>
      <div id=\"gpu\"></div>
      <div class=\"meta\">NVIDIA uses <code>nvidia-smi</code>; if missing, GPU stays blank.</div>
    </div>

    <div class=\"card\">
      <div class=\"title\">GPU RAM (MiB)</div>
      <div id=\"gpu_mem\"></div>
      <div class=\"meta\">On some platforms, only \"used\" is available.</div>
    </div>

    <div class=\"card\">
      <div class=\"title\">CPU %</div>
      <div id=\"cpu\"></div>
    </div>
  </div>

  <script src=\"https://unpkg.com/uplot@1.6.30/dist/uPlot.iife.min.js\"></script>
  <script>
    const historySeconds = %HISTORY_SECONDS%;

    function nowSec() { return Date.now() / 1000; }
    function clampHistory(xs, ysList) {
      const cutoff = nowSec() - historySeconds;
      let idx = 0;
      while (idx < xs.length && xs[idx] < cutoff) idx++;
      if (idx > 0) {
        xs.splice(0, idx);
        for (const ys of ysList) ys.splice(0, idx);
      }
    }

    function makePlot(el, title, series, extraOpts = null) {
      const opts = {
        width: el.clientWidth,
        height: 200,
        title,
        scales: { x: { time: true } },
        series: [ { label: 'time' }, ...series ],
        axes: [
          { stroke: '#bbb', grid: { stroke: '#222' } },
          { stroke: '#bbb', grid: { stroke: '#222' } },
          // Duplicate Y axis on the right so tick marks remain visible.
          { stroke: '#bbb', side: 1, scale: 'y', grid: { show: false } },
        ],
      };

      if (extraOpts && extraOpts.scales) {
        opts.scales = { ...opts.scales, ...extraOpts.scales };
      }

      if (extraOpts && extraOpts.axes) {
        opts.axes = extraOpts.axes;
      }
      const data = [[], ...series.map(_ => [])];
      const u = new uPlot(opts, data, el);

      new ResizeObserver(() => {
        u.setSize({ width: el.clientWidth, height: 200 });
      }).observe(el);

      return { u, data };
    }

    const cpuPlot = makePlot(document.getElementById('cpu'), 'cpu_percent', [
      { label: 'cpu_percent', stroke: '#7aa2f7' },
    ]);

    const tempsPlot = makePlot(document.getElementById('temps'), 'temps', [
      { label: 'temp_max_c', stroke: '#f7768e' },
      { label: 'temp_avg_c', stroke: '#e0af68' },
    ]);

    const gpuPlot = makePlot(document.getElementById('gpu'), 'gpu', [
      { label: 'gpu_temp_c', stroke: '#9ece6a' },
      { label: 'gpu_util_percent', stroke: '#7dcfff' },
    ]);

    const gpuMemPlot = makePlot(
      document.getElementById('gpu_mem'),
      'gpu_memory',
      [
        { label: 'gpu_mem_used_mib', stroke: '#bb9af7' },
        { label: 'gpu_mem_total_mib', stroke: '#565f89' },
      ],
      {
        axes: [
          { stroke: '#bbb', grid: { stroke: '#222' } },
          { stroke: '#bbb', grid: { stroke: '#222' }, label: 'MiB' },
          // Duplicate Y axis on the right so tick marks remain visible.
          { stroke: '#bbb', side: 1, scale: 'y', grid: { show: false }, label: 'MiB' },
        ],
      },
    );

    const statusEl = document.getElementById('status');

    function pushSample(sample) {
      const t = sample.ts;
      const v = sample.values || {};

      // CPU
      cpuPlot.data[0].push(t);
      cpuPlot.data[1].push(v.cpu_percent ?? null);
      clampHistory(cpuPlot.data[0], [cpuPlot.data[1]]);
      cpuPlot.u.setData(cpuPlot.data);

      // Temps (rollups)
      tempsPlot.data[0].push(t);
      tempsPlot.data[1].push(v.temp_max_c ?? null);
      tempsPlot.data[2].push(v.temp_avg_c ?? null);
      clampHistory(tempsPlot.data[0], [tempsPlot.data[1], tempsPlot.data[2]]);
      tempsPlot.u.setData(tempsPlot.data);

      // GPU
      gpuPlot.data[0].push(t);
      gpuPlot.data[1].push(v.gpu_temp_c ?? null);
      gpuPlot.data[2].push(v.gpu_util_percent ?? null);
      clampHistory(gpuPlot.data[0], [gpuPlot.data[1], gpuPlot.data[2]]);
      gpuPlot.u.setData(gpuPlot.data);

      // GPU memory
      gpuMemPlot.data[0].push(t);
      gpuMemPlot.data[1].push(v.gpu_mem_used_bytes != null ? (v.gpu_mem_used_bytes / 1024 / 1024) : null);
      gpuMemPlot.data[2].push(v.gpu_mem_total_bytes != null ? (v.gpu_mem_total_bytes / 1024 / 1024) : null);
      clampHistory(gpuMemPlot.data[0], [gpuMemPlot.data[1], gpuMemPlot.data[2]]);
      gpuMemPlot.u.setData(gpuMemPlot.data);
    }

    const es = new EventSource('/api/stream');
    es.onmessage = (evt) => {
      statusEl.textContent = 'connected';
      statusEl.classList.remove('warn');
      pushSample(JSON.parse(evt.data));
    };
    es.onerror = () => {
      statusEl.textContent = 'disconnected (retrying…)';
      statusEl.classList.add('warn');
    };
  </script>
</body>
</html>
""".replace("%HISTORY_SECONDS%", str(HISTORY_SECONDS))


async def _sampler_loop() -> None:
    while True:
        try:
            ts = time.time()
            values = collect_all()
            sample = Sample(ts=ts, values=values)
            store.append(sample)
            prom.set_values(values)
        except Exception:
            log.exception("sampler loop error")
        await asyncio.sleep(SAMPLE_INTERVAL_S)


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return INDEX_HTML


@app.get("/api/latest")
async def api_latest() -> Dict[str, object]:
    s = store.latest()
    if s is None:
        return {"ts": time.time(), "values": {}}
    return {"ts": s.ts, "values": s.values}


@app.get("/api/stream")
async def api_stream() -> StreamingResponse:
    async def gen() -> AsyncIterator[bytes]:
        # send latest immediately
        s = store.latest()
        if s is not None:
            yield _sse_event(s)

        last_ts = s.ts if s is not None else 0.0
        while True:
            await asyncio.sleep(SAMPLE_INTERVAL_S)
            s2 = store.latest()
            if s2 is None or s2.ts == last_ts:
                continue
            last_ts = s2.ts
            yield _sse_event(s2)

    return StreamingResponse(gen(), media_type="text/event-stream")


def _sse_event(sample: Sample) -> bytes:
    payload = json.dumps({"ts": sample.ts, "values": sample.values})
    return f"data: {payload}\n\n".encode("utf-8")


@app.get("/metrics")
async def metrics() -> Response:
    return Response(prom.render(), media_type=prom.content_type)
