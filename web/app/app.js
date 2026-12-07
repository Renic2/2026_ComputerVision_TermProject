// 사진 등록 팝업
//  - 사진 업로드: 서버가 EXIF에서 GPS를 읽음 (lat/lon 안 보냄)
//  - 사진 촬영: 페이지 안 카메라가 열리고, 촬영하는 동안 GPS를 3~5회 측정
//               → 정확도 가중 평균으로 보정 → 사진과 함께 전송
//    (기본 카메라 앱을 쓰면 브라우저가 백그라운드로 가서 GPS가 멈추므로 페이지 안 카메라를 쓴다)
//  - 전송 실패(네트워크·서버 오류) 시 IndexedDB에 보관했다가 다시 보냄
//  - 등록이 끝나면 지도(map.js)를 새로 그린다
"use strict";
(() => {
  // ---- GPS 보정 설정
  const GPS_MAX_SAMPLES = 5;          // 보정에 쓰는 최대 측정 수 (셔터 시각에 가까운 것부터)
  const GPS_MIN_SAMPLES = 3;          // 최소 측정 수
  const GPS_POST_DEADLINE_MS = 10000; // 셔터 후 측정이 최소 수보다 모자라면 최대 이만큼 더 기다림
  const GPS_INTERVAL_MS = 1000;       // 측정 간격
  const OUTLIER_FACTOR = 2;           // 중앙값에서 (중앙 정확도 × 이 값)보다 먼 측정은 버림

  const $ = (id) => document.getElementById(id);
  const add = (parent, tag, props = {}) => parent.appendChild(Object.assign(document.createElement(tag), props));
  const geoOk = window.isSecureContext && !!navigator.geolocation;
  const camOk = window.isSecureContext && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

  // ------------------------------------------------------------------ 팝업
  let lastFocus = null;       // 등록 결과 → '지도에서 보기'로 이동할 곳

  function openSheet() {
    $("stepChoose").hidden = false;
    $("stepResult").hidden = true;
    $("sheet").hidden = false;
    document.body.classList.add("no-scroll");
  }
  function closeSheet() {
    $("sheet").hidden = true;
    document.body.classList.remove("no-scroll");
  }
  function showStepResult() {
    $("stepChoose").hidden = true;
    $("stepResult").hidden = false;
    $("sheet").hidden = false;
    document.body.classList.add("no-scroll");
    ["samples", "fix", "result"].forEach((id) => ($(id).innerHTML = ""));
    $("resend").hidden = $("nativeLabel").hidden = true;
    setActions(false);
  }
  function setActions(ready) {   // 분석이 끝나야 아래 버튼을 누를 수 있게
    $("again").disabled = $("done").disabled = !ready;
  }

  $("register").onclick = openSheet;
  $("sheetClose").onclick = () => { stopGps(); closeSheet(); };
  $("sheet").addEventListener("click", (e) => { if (e.target === $("sheet") && !$("done").disabled) closeSheet(); });
  $("again").onclick = openSheet;
  $("done").onclick = () => {
    closeSheet();
    if (lastFocus && window.drainMap) window.drainMap.reload(lastFocus);
  };
  if (!geoOk) {
    $("insecure").hidden = false;
    $("shoot").disabled = true;
  }

  // ------------------------------------------------------------------ GPS 세션 ('사진 촬영'부터 업로드 직전까지)
  const gps = { samples: [], watchId: null, timer: null, error: null, onSample: null };

  function addSample(p) {
    const s = { lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy, t: p.timestamp || Date.now() };
    if (gps.samples.some((o) => o.t === s.t && o.lat === s.lat && o.lon === s.lon)) return;   // 같은 측정 중복 방지
    gps.samples.push(s);
    if (gps.onSample) gps.onSample();
  }
  function onGpsError(e) {
    gps.error = e;
    if (gps.onSample) gps.onSample();
  }
  function startGps() {
    stopGps();
    Object.assign(gps, { samples: [], error: null });
    const opt = { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 };
    gps.watchId = navigator.geolocation.watchPosition(addSample, onGpsError, opt);
    // watchPosition은 위치가 안 바뀌면 잘 안 불리는 기기가 있어 1초마다 직접도 묻는다
    gps.timer = setInterval(() => navigator.geolocation.getCurrentPosition(addSample, onGpsError, opt), GPS_INTERVAL_MS);
  }
  function stopGps() {
    if (gps.watchId !== null) navigator.geolocation.clearWatch(gps.watchId);
    clearInterval(gps.timer);
    gps.watchId = gps.timer = null;
    gps.onSample = null;
  }
  const denied = () => gps.error && gps.error.code === 1;

  // 셔터 시각에 가까운 측정부터 최대 GPS_MAX_SAMPLES개
  function pickSamples(shotTime) {
    return [...gps.samples].sort((a, b) => Math.abs(a.t - shotTime) - Math.abs(b.t - shotTime))
      .slice(0, GPS_MAX_SAMPLES).map((s) => ({ ...s }));
  }

  // 셔터 후: 측정이 이미 GPS_MIN_SAMPLES개 이상이면 바로, 모자라면 그만큼 모이거나 제한 시간이 될 때까지
  // 기다린 뒤 셔터 시각에 가까운 측정을 최대 GPS_MAX_SAMPLES개 고른다
  function finishGps(shotTime) {
    return new Promise((resolve) => {
      let finished = false;
      const deadline = setTimeout(done, GPS_POST_DEADLINE_MS);
      function done() {
        if (finished) return;
        finished = true;
        clearTimeout(deadline);
        const picked = pickSamples(shotTime);
        stopGps();
        resolve(picked);
      }
      gps.onSample = () => {
        $("fix").textContent = `촬영 위치 보정 중… ${Math.min(gps.samples.length, GPS_MIN_SAMPLES)}/${GPS_MIN_SAMPLES}`;
        if (gps.samples.length >= GPS_MIN_SAMPLES || denied()) done();
      };
      gps.onSample();
    });
  }

  // ------------------------------------------------------------------ GPS 보정
  function distM(a, b) {
    const R = 6371008.8, rad = Math.PI / 180;
    const dp = (b.lat - a.lat) * rad, dl = (b.lon - a.lon) * rad;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }
  const median = (xs) => {
    const s = [...xs].sort((a, b) => a - b), m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  };

  // 정확도 가중 평균: 가중치 1/accuracy², 중앙값에서 너무 먼 측정은 제외.
  // 보고하는 정확도는 사용한 측정들의 정확도 중앙값 (GPS 오차는 측정끼리 상관이 커서 평균으로 줄지 않음 → 보수적으로)
  function calibrate(samples) {
    const center = { lat: median(samples.map((s) => s.lat)), lon: median(samples.map((s) => s.lon)) };
    const accMed = median(samples.map((s) => s.accuracy));
    const limit = Math.max(OUTLIER_FACTOR * accMed, 1);
    samples.forEach((s) => (s.dropped = distM(center, s) > limit));
    const kept = samples.filter((s) => !s.dropped);
    let w = 0, lat = 0, lon = 0;
    for (const s of kept) {
      const wi = 1 / Math.max(s.accuracy, 1) ** 2;
      w += wi; lat += wi * s.lat; lon += wi * s.lon;
    }
    return { lat: lat / w, lon: lon / w, accuracy: median(kept.map((s) => s.accuracy)),
             n: kept.length, total: samples.length };
  }

  function renderSamples(samples) {
    $("samples").innerHTML = "";
    samples.forEach((s) => {
      const li = add($("samples"), "li", { textContent: `${s.lat.toFixed(6)}, ${s.lon.toFixed(6)}  ±${s.accuracy.toFixed(0)}m` });
      if (s.dropped) li.className = "drop";
    });
  }
  function setFixError(msg) {
    $("fix").innerHTML = "";
    add($("fix"), "span", { className: "err", textContent: msg });
  }

  // ------------------------------------------------------------------ 페이지 안 카메라
  let stream = null;

  function camStatus() {
    const el = $("camGps");
    if (denied()) {
      el.textContent = "위치 권한이 거부됐어요 — 브라우저 설정에서 허용해 주세요";
      el.className = "cam-gps err";
      return;
    }
    const n = gps.samples.length;
    if (!n) { el.textContent = "GPS 측정 중…"; el.className = "cam-gps"; return; }
    const best = Math.min(...gps.samples.map((s) => s.accuracy));
    el.textContent = `GPS 측정 ${n}회 · 최고 정확도 ±${best.toFixed(0)}m` + (n >= GPS_MIN_SAMPLES ? " ✓" : "");
    el.className = n >= GPS_MIN_SAMPLES ? "cam-gps ok" : "cam-gps";
  }

  function closeCamera() {
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
    $("video").srcObject = null;
    $("camera").hidden = true;
  }

  async function openCamera() {
    if (!geoOk) return;
    closeSheet();
    startGps();                                   // 카메라 여는 것과 동시에 GPS 측정 시작
    if (!camOk) return useNativeCamera("이 브라우저는 페이지 안 카메라를 지원하지 않아요.");
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: "environment" }, width: { ideal: 4096 }, height: { ideal: 3072 } },
      });
    } catch (e) {
      return useNativeCamera(e && e.name === "NotAllowedError" ? "카메라 권한이 거부됐어요." : "카메라를 열 수 없어요.");
    }
    $("video").srcObject = stream;
    $("camera").hidden = false;
    gps.onSample = camStatus;
    camStatus();
  }

  function useNativeCamera(reason) {
    // 기본 카메라 앱: 찍는 동안 브라우저가 멈춰 GPS가 끊길 수 있지만, 돌아온 뒤 추가로 측정한다
    showStepResult();
    setActions(true);
    setFixError(`${reason} 아래 '기본 카메라 앱으로 찍기'를 눌러 주세요.`);
    $("nativeLabel").hidden = false;
  }

  // 사진 캡처: 가능하면 ImageCapture.takePhoto (카메라 최대 해상도), 아니면 동영상 프레임
  async function capturePhoto() {
    const track = stream.getVideoTracks()[0];
    if (window.ImageCapture) {
      try {
        return await new ImageCapture(track).takePhoto();
      } catch (_) { /* 미지원 기기 → 프레임 캡처 */ }
    }
    const v = $("video");
    const c = Object.assign(document.createElement("canvas"), { width: v.videoWidth, height: v.videoHeight });
    c.getContext("2d").drawImage(v, 0, 0);
    return new Promise((r) => c.toBlob(r, "image/jpeg", 0.92));
  }

  $("shoot").onclick = openCamera;
  $("camCancel").onclick = () => { closeCamera(); stopGps(); openSheet(); };
  $("camShutter").onclick = async () => {
    const shotTime = Date.now();
    $("camShutter").disabled = true;
    let blob;
    try {
      blob = await capturePhoto();
    } catch (e) {
      $("camShutter").disabled = false;
      $("camGps").textContent = "촬영 실패 — 다시 눌러 주세요";
      return;
    }
    $("camShutter").disabled = false;
    closeCamera();
    const file = new File([blob], `live_${shotTime}.jpg`, { type: blob.type || "image/jpeg" });
    showStepResult();
    showPending(file);
    sendLiveShot(file, shotTime);
  };
  $("nativeLabel").addEventListener("click", () => { if (gps.watchId === null) startGps(); });

  let pendingShot = null;
  async function sendLiveShot(file, shotTime) {
    $("resend").hidden = true;
    setActions(false);
    const samples = await finishGps(shotTime);
    if (samples.length < GPS_MIN_SAMPLES) {
      pendingShot = file;
      renderSamples(samples);
      setFixError(denied() ? "위치 권한이 거부됐어요. 브라우저 설정에서 허용해 주세요."
        : `촬영 중 위치 측정이 ${samples.length}회뿐이에요 (최소 ${GPS_MIN_SAMPLES}회). 하늘이 트인 곳에서 다시 시도해 주세요.`);
      $("resend").hidden = false;
      setActions(true);
      return;
    }
    pendingShot = null;
    const fix = calibrate(samples);
    renderSamples(samples);
    $("fix").textContent = `촬영 위치 ${fix.lat.toFixed(6)}, ${fix.lon.toFixed(6)} ±${fix.accuracy.toFixed(0)}m ` +
      `(${fix.total}회 중 ${fix.n}회 사용)` + (fix.accuracy > 30 ? " — 정확도가 낮아 지도 표시는 보류돼요" : "");
    upload(file, { mode: "live", lat: fix.lat, lon: fix.lon, accuracy_m: fix.accuracy,
                   taken_at: new Date(shotTime).toISOString() });
  }

  // 위치가 부족했던 사진: 같은 자리에서 '지금' 다시 측정해서 보낸다
  $("resend").onclick = () => {
    if (!pendingShot) return;
    startGps();
    sendLiveShot(pendingShot, Date.now());
  };

  // ------------------------------------------------------------------ 업로드 + 재전송 큐 (IndexedDB)
  // 폰 사진은 수 MB라 localStorage(약 5MB 제한)에 담을 수 없어 IndexedDB를 쓴다.
  function db() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open("drain-capture", 1);
      req.onupgradeneeded = () => req.result.createObjectStore("queue", { keyPath: "id", autoIncrement: true });
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function queueOp(mode, fn) {
    const d = await db();
    return new Promise((resolve, reject) => {
      const tx = d.transaction("queue", mode);
      const r = fn(tx.objectStore("queue"));
      tx.oncomplete = () => resolve(r && r.result);
      tx.onerror = () => reject(tx.error);
    });
  }
  const queueAdd = (item) => queueOp("readwrite", (s) => s.add(item));
  const queueAll = () => queueOp("readonly", (s) => s.getAll());
  const queueDel = (id) => queueOp("readwrite", (s) => s.delete(id));

  async function refreshQueue() {
    try {
      const items = await queueAll();
      $("queueCount").textContent = items.length;
      $("queue").hidden = items.length === 0;
    } catch (_) { /* IndexedDB 미지원 브라우저 */ }
  }

  class RetryableError extends Error {}

  async function send(file, fields) {
    const fd = new FormData();
    fd.append("image", file, file.name || "photo.jpg");
    for (const [k, v] of Object.entries(fields)) if (v !== null && v !== undefined) fd.append(k, v);
    let res;
    try {
      res = await fetch("/upload", { method: "POST", body: fd });
    } catch (e) {
      throw new RetryableError("네트워크 오류");
    }
    const body = await res.json().catch(() => ({}));
    if (res.status >= 500) throw new RetryableError(body.detail || `서버 오류 ${res.status}`);
    if (!res.ok) throw new Error(body.detail || `요청 실패 ${res.status}`);
    return body;
  }

  async function upload(file, fields) {
    setActions(false);
    try {
      const b = await send(file, fields);
      showResult(b);
      lastFocus = b.group ? { groupId: b.group.id } : b.gps ? { lat: b.gps.lat, lon: b.gps.lon } : null;
      if (window.drainMap) window.drainMap.reload();
    } catch (e) {
      if (e instanceof RetryableError) {
        try {
          await queueAdd({ file, name: file.name, fields, savedAt: Date.now() });
          showError(`${e.message} — 사진을 보관했어요. 연결되면 다시 보낼게요.`);
        } catch (_) {
          showError(`${e.message} — 보관에도 실패했어요. 다시 시도해 주세요.`);
        }
        refreshQueue();
      } else {
        showError(e.message);
      }
    }
    setActions(true);
  }

  let flushing = false;
  async function flushQueue() {
    if (flushing) return;
    flushing = true;
    let sent = 0;
    try {
      for (const item of await queueAll()) {
        try {
          const file = item.file instanceof File ? item.file : new File([item.file], item.name || "photo.jpg");
          await send(file, item.fields);
          await queueDel(item.id);
          sent++;
        } catch (e) {
          if (e instanceof RetryableError) break;      // 아직 연결 안 됨 → 다음에
          await queueDel(item.id);                      // 다시 보내도 안 되는 요청(GPS 없음 등)은 버림
        }
      }
    } catch (_) { /* IndexedDB 미지원 */ }
    flushing = false;
    refreshQueue();
    if (sent && window.drainMap) window.drainMap.reload();
  }
  $("retry").onclick = flushQueue;
  window.addEventListener("online", flushQueue);

  // ------------------------------------------------------------------ 결과 표시 (팝업 안)
  const pct = (v) => (v === null || v === undefined ? "-" : `${(v * 100).toFixed(1)}%`);
  const GRADE_KO = { "Open": "열림", "Semi-Closed": "반쯤 막힘", "Closed": "막힘", "Uncertain": "불확실", "Unknown": "판정 불가" };

  function resultBox() {
    const r = $("result");
    r.innerHTML = "";
    return r;
  }
  function showPending(file) {
    const r = resultBox();
    add(r, "p", { className: "pending", textContent: "분석 중이에요…" });
    const img = add(r, "img", { className: "preview", alt: "" });
    img.src = URL.createObjectURL(file);
    img.onload = () => URL.revokeObjectURL(img.src);
  }
  function showError(msg) {
    add(resultBox(), "p", { className: "err-box", textContent: msg });
  }
  function showResult(b) {
    const r = resultBox();
    if (b.observation) {
      const g = b.observation.grade;
      const head = add(r, "div", { className: "result-head" });
      add(head, "span", { className: `badge big g-${g}`, textContent: GRADE_KO[g] || g });
      add(head, "span", { className: "result-ratio", textContent: pct(b.observation.open_ratio) });
    }
    add(r, "p", { className: "hint", textContent: b.message || "" });
    if (b.group && b.group.thumb) add(r, "img", { className: "thumb", src: `${b.group.thumb}?v=${encodeURIComponent(b.group.updated_at)}`, alt: "빗물받이 크롭" });
    const dl = add(r, "dl", { className: "kv" });
    const row = (k, v) => { add(dl, "dt", { textContent: k }); add(dl, "dd", { textContent: v }); };
    if (b.observation) {
      row("정면화 개구율", pct(b.observation.open_ratio_rectified));
      row("신뢰도", b.observation.confidence === null ? "-" : b.observation.confidence.toFixed(2));
    }
    if (b.gps) {
      row("위치", `${b.gps.lat.toFixed(6)}, ${b.gps.lon.toFixed(6)}`);
      row("정확도", b.gps.accuracy_m === null ? "알 수 없음" : `±${b.gps.accuracy_m}m`);
      row("위치 출처", b.gps.source === "exif" ? "사진 EXIF" : "실시간 GPS 보정");
    }
    row("검출된 배수구", `${(b.drains || []).length}개`);
    if (b.group) row("지도 그룹", `#${b.group.id} · 관측 ${b.group.n_obs}회 · 개구율 ${pct(b.group.open_ratio)}`);
  }

  // ------------------------------------------------------------------ 파일 선택
  $("fileExif").onchange = (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    showStepResult();
    showPending(f);
    upload(f, { mode: "exif" });
  };
  $("fileLive").onchange = (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) { stopGps(); return; }
    $("nativeLabel").hidden = true;
    if (gps.watchId === null) startGps();
    showPending(f);
    sendLiveShot(f, Date.now());           // 기본 카메라 앱: 사진이 돌아온 시각을 촬영 시각으로
  };

  refreshQueue();
  flushQueue();
})();
