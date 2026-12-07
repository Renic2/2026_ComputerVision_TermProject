// 메인 지도: /results 를 받아 네이버 지도에 마커와 목록을 그린다.
// Client ID가 없거나 인증 실패면 목록만 보여 준다.
// 등록이 끝나면 app.js가 window.drainMap.reload({lat, lon})를 불러 새로 그린다.
"use strict";
(() => {
  // 파스텔 채움 + 진한 테두리 (지도 위에서도 잘 보이게)
  const STYLE = {
    "Open":        { fill: "#a8e6c1", line: "#3f9d6b" },
    "Semi-Closed": { fill: "#fde9a2", line: "#c29a1d" },
    "Closed":      { fill: "#f8b4b4", line: "#c8575a" },
  };
  const GRAY = { fill: "#d9d5e6", line: "#8b86a3" };     // Uncertain · Unknown(판정 불가)
  const GRADE_KO = { "Open": "열림", "Semi-Closed": "반쯤 막힘", "Closed": "막힘", "Uncertain": "불확실", "Unknown": "판정 불가" };
  const DEFAULT_CENTER = [37.5665, 126.9780];
  const $ = (id) => document.getElementById(id);
  const pct = (v) => (v === null || v === undefined ? "-" : `${(v * 100).toFixed(1)}%`);
  const add = (parent, tag, props = {}) => parent.appendChild(Object.assign(document.createElement(tag), props));

  let map = null, info = null, markers = [], failed = false;

  function noMap(msg) {
    failed = true;
    $("noMap").textContent = msg;
    $("noMap").hidden = false;
  }

  // 네이버 지도 인증 실패 시 호출되는 전역 콜백
  window.navermap_authFailure = () =>
    noMap("네이버 지도 인증에 실패했어요. 콘솔에서 Client ID와 허용 도메인(이 주소)을 확인해 주세요. 목록은 우상단 버튼으로 볼 수 있어요.");

  function infoContent(g) {
    const box = document.createElement("div");
    box.className = "iw";
    const head = add(box, "div", { className: "iw-head" });
    add(head, "span", { className: `badge g-${g.grade}`, textContent: GRADE_KO[g.grade] || g.grade });
    add(box, "div", { className: "iw-main", textContent: `개구율 ${pct(g.open_ratio)}` });
    add(box, "div", { className: "iw-sub",
      textContent: `신뢰도 ${g.confidence === null ? "-" : g.confidence.toFixed(2)} · 관측 ${g.n_obs}회` });
    add(box, "div", { className: "iw-sub", textContent: g.updated_at.slice(0, 16).replace("T", " ") });
    addViews(box, head, g);
    return box;
  }

  // 정보창 위쪽 토글: [사진 | 격자]
  const VIEW_INFO = {
    photo: { name: "사진", alt: "빗물받이 사진", note: "" },
    bev:   { name: "격자", alt: "위에서 본 격자", note: "위에서 본 격자 · 빨간 칸 = 낙엽에 덮여 청소 필요" },
  };
  function addViews(box, head, g) {
    const views = g.views || (g.thumb ? { photo: g.thumb } : {});
    const kinds = Object.keys(VIEW_INFO).filter((k) => views[k]);
    if (!kinds.length) return;
    const v = encodeURIComponent(g.updated_at);           // 새 관측으로 이미지가 바뀌면 새로 받기
    const img = add(box, "img", { src: `${views[kinds[0]]}?v=${v}`, alt: VIEW_INFO[kinds[0]].alt });
    const note = add(box, "div", { className: "iw-note", hidden: true });
    if (kinds.length < 2) return;
    const toggle = add(head, "div", { className: "iw-toggle", role: "group", ariaLabel: "이미지 선택" });
    const btns = kinds.map((k) => {
      const b = add(toggle, "button", { type: "button", textContent: VIEW_INFO[k].name });
      b.addEventListener("click", (e) => {
        e.stopPropagation();                               // 지도 클릭으로 정보창이 닫히지 않게
        show(k);
      });
      return b;
    });
    function show(k) {
      img.src = `${views[k]}?v=${v}`;
      img.alt = VIEW_INFO[k].alt;
      note.textContent = VIEW_INFO[k].note;
      note.hidden = !VIEW_INFO[k].note;
      btns.forEach((b, i) => b.setAttribute("aria-pressed", String(kinds[i] === k)));
    }
    show(kinds[0]);
  }

  function ensureMap(groups) {
    if (map || failed) return !!map;
    if (!(window.naver && naver.maps)) {
      noMap("네이버 지도 Client ID가 설정되지 않았어요 (.env의 NAVER_CLIENT_ID). 목록은 우상단 버튼으로 볼 수 있어요.");
      return false;
    }
    const c = groups.length
      ? [groups.reduce((s, g) => s + g.lat, 0) / groups.length, groups.reduce((s, g) => s + g.lon, 0) / groups.length]
      : DEFAULT_CENTER;
    map = new naver.maps.Map("map", { center: new naver.maps.LatLng(c[0], c[1]), zoom: 17,
                                      zoomControl: true, zoomControlOptions: { position: naver.maps.Position.TOP_RIGHT } });
    info = new naver.maps.InfoWindow({ content: "", borderWidth: 0, backgroundColor: "transparent",
                                       disableAnchor: true, pixelOffset: new naver.maps.Point(0, -8) });
    naver.maps.Event.addListener(map, "click", () => info.close());
    return true;
  }

  function drawMarkers(groups) {
    markers.forEach((m) => m.setMap(null));
    markers = [];
    for (const g of groups) {
      const st = STYLE[g.grade] || GRAY;
      const el = document.createElement("div");
      el.className = "marker";
      el.style.background = st.fill;
      el.style.borderColor = st.line;
      const marker = new naver.maps.Marker({
        position: new naver.maps.LatLng(g.lat, g.lon), map,
        icon: { content: el, anchor: new naver.maps.Point(13, 13) },
      });
      marker.group = g;
      naver.maps.Event.addListener(marker, "click", () => openInfo(marker));
      markers.push(marker);
    }
  }
  function openInfo(marker) {
    info.setContent(infoContent(marker.group));
    info.open(map, marker);
  }

  // 우상단 '등록된 빗물받이' 패널
  const openList = () => { $("listPanel").hidden = false; document.body.classList.add("no-scroll"); };
  const closeList = () => { $("listPanel").hidden = true; document.body.classList.remove("no-scroll"); };
  $("listOpen").onclick = openList;
  $("listClose").onclick = closeList;
  $("listPanel").addEventListener("click", (e) => { if (e.target === $("listPanel")) closeList(); });

  function focusGroup(g) {
    closeList();
    if (!map) return;
    map.setZoom(18);
    map.panTo(new naver.maps.LatLng(g.lat, g.lon));
    const m = markers.find((x) => x.group.id === g.id);
    if (m) openInfo(m);
    $("map").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function drawList(groups) {
    $("count").textContent = groups.length ? `${groups.length}` : "";
    $("emptyList").hidden = groups.length > 0;
    const ul = $("rows");
    ul.innerHTML = "";
    for (const g of [...groups].sort((a, b) => b.updated_at.localeCompare(a.updated_at))) {
      const li = add(ul, "li");
      add(li, "i", { className: `dot g-${g.grade}` });
      const t = add(li, "div", { className: "list-text" });
      add(t, "b", { textContent: `#${g.id} ${GRADE_KO[g.grade] || g.grade}` });
      add(t, "small", { textContent: `개구율 ${pct(g.open_ratio)} · 관측 ${g.n_obs}회 · ${g.updated_at.slice(5, 16).replace("T", " ")}` });
      if (g.thumb) add(li, "img", { src: `${g.thumb}?v=${encodeURIComponent(g.updated_at)}`, alt: "", loading: "lazy" });
      li.onclick = () => focusGroup(g);
    }
  }

  async function reload(focus) {
    let groups;
    try {
      groups = await (await fetch("/results", { cache: "no-store" })).json();
    } catch (e) {
      noMap(`결과를 불러오지 못했어요: ${e.message}`);
      return;
    }
    if (ensureMap(groups)) drawMarkers(groups);
    drawList(groups);
    if (focus && focus.groupId) {
      const g = groups.find((x) => x.id === focus.groupId);
      if (g) return focusGroup(g);
    }
    if (map && focus && focus.lat !== undefined) {
      map.setZoom(18);
      map.panTo(new naver.maps.LatLng(focus.lat, focus.lon));
    }
  }

  window.drainMap = { reload };
  reload();
})();
