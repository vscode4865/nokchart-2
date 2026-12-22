/**
 * 녹차트2 공통 도우미 함수
 */
(function () {
  const CFG = window.NOKCHART_CONFIG;

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function pad2(n) {
    return String(Math.floor(Math.max(0, n))).padStart(2, "0");
  }

  function formatDuration(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "-";
    const total = Math.max(0, Math.round(Number(sec)));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}시간 ${m}분`;
    if (m > 0) return `${m}분 ${s}초`;
    return `${s}초`;
  }

  function formatElapsed(sec) {
    const total = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return `${h}:${pad2(m)}:${pad2(s)}`;
  }

  function formatElapsedShort(sec) {
    const total = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    return `${h}:${pad2(m)}`;
  }

  function formatNumber(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
    return Number(val).toLocaleString("ko-KR");
  }

  function formatSourceBadge(source) {
    switch (source) {
      case "live":
        return { text: "실시간 수집", cls: "badge-live" };
      case "vod_backfill":
        return { text: "다시보기 수집", cls: "badge-vod" };
      case "legacy_nokchart":
        return { text: "예전 녹차트", cls: "badge-legacy" };
      case "sample_csv":
        return { text: "첨부 CSV 샘플", cls: "badge-sample" };
      default:
        return { text: source || "알 수 없음", cls: "badge-legacy" };
    }
  }

  function getReactionMeta(key) {
    return (
      CFG.reactions.find((r) => r.key === key) || {
        key,
        label: key || "기타",
        shortLabel: key || "기타",
        color: "#94a3b8",
        bg: "rgba(148, 163, 184, 0.18)",
      }
    );
  }

  /**
   * 예전 녹차트 파일명("YYYY-MM-DD HH-MM-SS.json")을 파싱합니다.
   */
  function parseLegacyFilename(filename) {
    const m = String(filename).match(/^(\d{4}-\d{2}-\d{2}) (\d{2})-(\d{2})-(\d{2})\.json$/);
    if (!m) return null;
    return {
      filename,
      date: m[1],
      startTime: `${m[2]}:${m[3]}:${m[4]}`,
      url: CFG.legacy.dashboardUrl + encodeURIComponent(filename),
    };
  }

  let localBundlePromise = null;

  /**
   * file://(탐색기 더블클릭) 환경일 때만 data/local-bundle.js 를 1회 동적 로드합니다.
   * http:// / https://(GitHub Pages)에서는 불필요한 대용량 번들을 전혀 내려받지 않습니다.
   */
  function ensureLocalBundle() {
    if (window.location.protocol !== "file:") {
      return Promise.resolve();
    }
    if (window.NOKCHART_LOCAL_CATALOG || window.NOKCHART_LOCAL_BROADCASTS) {
      return Promise.resolve();
    }
    if (!localBundlePromise) {
      localBundlePromise = new Promise((resolve) => {
        const sc = document.createElement("script");
        sc.src = "data/local-bundle.js";
        sc.onload = () => resolve();
        sc.onerror = () => resolve();
        document.head.appendChild(sc);
      });
    }
    return localBundlePromise;
  }

  /**
   * JSON 파일을 불러오되, 서버 없이(file://) 열었을 때는
   * data/local-bundle.js 의 로컬 번들을 자동으로 사용합니다.
   */
  async function loadCatalog() {
    if (window.location.protocol === "file:") {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_CATALOG) {
        return window.NOKCHART_LOCAL_CATALOG;
      }
    }
    try {
      const res = await fetch(CFG.paths.catalogUrl, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (err) {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_CATALOG) {
        return window.NOKCHART_LOCAL_CATALOG;
      }
      throw err;
    }
  }

  async function loadBroadcast(broadcastId, catalogEntry) {
    if (window.location.protocol === "file:") {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_BROADCASTS && window.NOKCHART_LOCAL_BROADCASTS[broadcastId]) {
        return window.NOKCHART_LOCAL_BROADCASTS[broadcastId];
      }
    }
    const url = (catalogEntry && catalogEntry.file) || `data/broadcasts/${encodeURIComponent(broadcastId)}.json`;
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (err) {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_BROADCASTS && window.NOKCHART_LOCAL_BROADCASTS[broadcastId]) {
        return window.NOKCHART_LOCAL_BROADCASTS[broadcastId];
      }
      throw err;
    }
  }

  /**
   * 예전 녹차트 외부 목록(list.json)을 불러옵니다.
   * 오프라인이거나 응답이 없으면 빈 배열과 오류 상태를 돌려줍니다.
   */
  async function loadLegacyList() {
    if (!CFG.features.enableLegacyLinks) {
      return { items: [], ok: true, disabled: true };
    }
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      const res = await fetch(CFG.legacy.listUrl, {
        cache: "no-store",
        signal: controller.signal,
      });
      clearTimeout(timer);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const list = await res.json();
      const items = (Array.isArray(list) ? list : []).map(parseLegacyFilename).filter(Boolean);
      return { items, ok: true, disabled: false };
    } catch (err) {
      return { items: [], ok: false, disabled: false, error: err };
    }
  }

  async function loadEmotes() {
    if (window.location.protocol === "file:") {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_EMOTES && typeof window.NOKCHART_LOCAL_EMOTES === "object") {
        return window.NOKCHART_LOCAL_EMOTES;
      }
    }
    const url = (CFG.paths && CFG.paths.emotesUrl) || "data/emotes.json";
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const obj = await res.json();
      return obj && typeof obj === "object" ? obj : {};
    } catch (err) {
      await ensureLocalBundle();
      if (window.NOKCHART_LOCAL_EMOTES && typeof window.NOKCHART_LOCAL_EMOTES === "object") {
        return window.NOKCHART_LOCAL_EMOTES;
      }
      return {};
    }
  }

  /**
   * 토큰 배열을 안전한 HTML 문자열로 변환 (이모티콘 이미지 실패 시 텍스트 배지로 대체)
   */
  function renderTokensHtml(tokens, fallbackText, emoteUrls) {
    if (!Array.isArray(tokens) || tokens.length === 0) {
      return escapeHtml(fallbackText || "");
    }
    const map = emoteUrls || window.NOKCHART_EMOTES_CACHE || {};
    return tokens
      .map((tok) => {
        if (tok.type === "emote") {
          const safeId = escapeHtml(tok.id);
          if (tok.kind === "nokchart") {
            const src = escapeHtml(CFG.legacy.emoticonBaseUrl + encodeURIComponent(tok.id));
            return (
              `<span class="emote-wrap">` +
              `<img class="emote-img" src="${src}" alt="[${safeId}]" loading="lazy" referrerpolicy="no-referrer" ` +
              `onerror="this.style.display='none';this.nextElementSibling.style.display='inline-flex';">` +
              `<span class="emote-pill" style="display:none;">[${safeId}]</span>` +
              `</span>`
            );
          }
          const chzzkUrl = typeof map[tok.id] === "string" ? map[tok.id] : "";
          if (chzzkUrl && (chzzkUrl.startsWith("https://") || chzzkUrl.startsWith("http://"))) {
            const safeUrl = escapeHtml(chzzkUrl);
            return (
              `<span class="emote-wrap">` +
              `<img class="emote-img" src="${safeUrl}" alt=":${safeId}:" loading="lazy" referrerpolicy="no-referrer" ` +
              `onerror="this.style.display='none';this.nextElementSibling.style.display='inline-flex';">` +
              `<span class="emote-pill emote-chzzk" style="display:none;">:${safeId}:</span>` +
              `</span>`
            );
          }
          return `<span class="emote-pill emote-chzzk">:${safeId}:</span>`;
        }
        return escapeHtml(tok.value);
      })
      .join("");
  }

  /**
   * 피크 점수에 따른 색상 (원본 녹차트 c-0 ~ c-6 느낌의 파랑 → 초록 → 주황 → 빨강)
   */
  function getPeakColor(score, maxScore) {
    const ratio = maxScore > 0 ? Math.min(1, Math.max(0, score / maxScore)) : 0;
    if (ratio < 0.28) return { stroke: "#60a5fa", fill: "rgba(96, 165, 250, 0.55)", label: "보통" };
    if (ratio < 0.52) return { stroke: "#34d399", fill: "rgba(52, 211, 153, 0.62)", label: "활발" };
    if (ratio < 0.76) return { stroke: "#fb923c", fill: "rgba(251, 146, 60, 0.68)", label: "급증" };
    return { stroke: "#f87171", fill: "rgba(248, 113, 113, 0.76)", label: "폭발" };
  }

  function downloadTextFile(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType || "text/plain;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function csvEscape(value) {
    const s = String(value ?? "");
    if (/[",\n\r]/.test(s)) {
      return `"${s.replace(/"/g, '""')}"`;
    }
    return s;
  }

  window.NokchartCommon = {
    escapeHtml,
    pad2,
    formatDuration,
    formatElapsed,
    formatElapsedShort,
    formatNumber,
    formatSourceBadge,
    getReactionMeta,
    parseLegacyFilename,
    loadCatalog,
    loadBroadcast,
    loadEmotes,
    loadLegacyList,
    renderTokensHtml,
    getPeakColor,
    downloadTextFile,
    csvEscape,
  };
})();
