// PicSwift 소개 페이지: 언어 전환 + 최신 릴리스 설치파일로 바로 연결
(function () {
  "use strict";
  var REPO = "cybereun/PicSwift";
  var root = document.documentElement;

  // ---- 언어 전환
  var toggle = document.getElementById("lang-toggle");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var next = root.lang === "ko" ? "en" : "ko";
      root.lang = next;
      try { localStorage.setItem("picswift-lang", next); } catch (e) {}
      renderMeta();
    });
  }

  // ---- 최신 릴리스: 설치파일 직접 링크 + 버전/크기 표시.
  // API 를 못 쓰면(오프라인, 요청 한도) 버튼은 고정 링크 releases/latest/download/PicSwift_Setup.exe 그대로.
  var release = null;

  function sizeMB(bytes) { return (bytes / 1048576).toFixed(1) + " MB"; }

  function renderMeta() {
    if (!release) return;
    var ko = root.lang === "ko";
    var date = new Date(release.date);
    var when = date.toLocaleDateString(ko ? "ko-KR" : "en-US", { year: "numeric", month: "long", day: "numeric" });
    var text = ko
      ? "최신 버전 " + release.version + " · " + release.size + " · " + when + " · Windows 10/11 (64비트)"
      : "Latest " + release.version + " · " + release.size + " · " + when + " · Windows 10/11 (64-bit)";
    var nodes = document.querySelectorAll("#release-meta, [data-release-meta]");
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = text;
  }

  function pickInstaller(assets) {
    var best = null;
    for (var i = 0; i < assets.length; i++) {
      var a = assets[i];
      if (!/^PicSwift_Setup.*\.exe$/i.test(a.name)) continue;
      // 버전이 붙은 이름(PicSwift_Setup_1.3.0.exe)을 우선: 받은 파일이 몇 버전인지 알기 쉽게
      if (!best || /_\d/.test(a.name)) best = a;
    }
    return best;
  }

  function verKey(v) {
    var m = String(v || "").match(/\d+/g) || [];
    return [0, 1, 2].map(function (k) { return parseInt(m[k] || "0", 10); });
  }
  function newer(a, b) {   // a 가 b 보다 높은 버전인가
    if (!b) return true;
    var x = verKey(a.version), y = verKey(b.version);
    for (var k = 0; k < 3; k++) if (x[k] !== y[k]) return x[k] > y[k];
    return false;
  }
  function apply(info) {
    if (!info || !info.url || !newer(info, release)) return;
    release = { version: info.version, size: sizeMB(info.size), date: info.date };
    var links = document.querySelectorAll("#download, [data-download]");
    for (var i = 0; i < links.length; i++) links[i].href = info.url;
    renderMeta();
  }
  function getJSON(url, opts) {
    return fetch(url, opts).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  // 1) latest.json: 릴리스마다 사이트를 다시 배포하며 만들어지는 파일(같은 사이트라 요청 한도 없음)
  getJSON("latest.json?t=" + Date.now(), { cache: "no-store" })
    .then(apply)
    .catch(function () {});

  // 2) GitHub API: 가장 최신 상태. 둘 중 더 높은 버전을 표시한다.
  getJSON("https://api.github.com/repos/" + REPO + "/releases/latest", {
    cache: "no-store",
    headers: { Accept: "application/vnd.github+json" }
  })
    .then(function (data) {
      var asset = pickInstaller(data.assets || []);
      if (!asset) return;
      apply({
        version: data.tag_name || "",
        url: asset.browser_download_url,
        size: asset.size,
        date: data.published_at || asset.updated_at
      });
    })
    .catch(function () { /* 고정 다운로드 링크 유지 */ });
})();
