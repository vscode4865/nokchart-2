/**
 * 녹차트 2 방송 상세 대시보드 스크립트
 * (원본 nokchart.github.io/ddai/dashboard.html의 세로 하이라이트 타임라인 형식 계승)
 */
(function () {
  const CFG = window.NOKCHART_CONFIG;
  const C = window.NokchartCommon;

  function isMobileViewport() {
    return window.innerWidth <= 768;
  }

  function safeMax(arr, fallback) {
    let max = fallback;
    if (!Array.isArray(arr)) return max;
    for (let i = 0; i < arr.length; i++) {
      const n = Number(arr[i]);
      if (Number.isFinite(n) && n > max) max = n;
    }
    return max;
  }

  const state = {
    data: null,
    viewerChart: null,
    chatChart: null,
    vTimelineChart: null,
    visibleReactions: new Set(),
    showTotalChat: true,
    vtlVisibleReactions: new Set(),
    vtlShowTotalChat: true,
    maxPeakScore: 1,
    currentChunkIndex: 0,
    chunkSize: 10,
    totalChunks: 1,
    totalHours: 1,
    lastIsMobile: isMobileViewport(),
    preparedHighlights: [],
    overlayDelegated: false,
    pinnedHlIdx: null,
    lastPointerType: "mouse",
    activeEmoteId: "",
    matchCursor: -1,
    currentMatches: [],
    syncedHoverIndex: null,
    pendingHoverSync: null,
    hoverSyncRafId: 0,
    lastGuideDataIndex: -1,
    topChartSyncBound: false,
    hoverGuideBound: false,
  };

  const els = {
    broadcastTitle: document.getElementById("broadcastTitle"),
    broadcastMetaSubtitle: document.getElementById("broadcastMetaSubtitle"),
    vodOpenBtn: document.getElementById("vodOpenBtn"),
    sourceBanner: document.getElementById("sourceBanner"),
    kpiGrid: document.getElementById("kpiGrid"),
    segmentGrid: document.getElementById("segmentGrid"),
    ageChangesSection: document.getElementById("ageChangesSection"),
    ageChangesCountBadge: document.getElementById("ageChangesCountBadge"),
    ageChangesGrid: document.getElementById("ageChangesGrid"),
    viewerChart: document.getElementById("viewerChart"),
    viewerChartFallback: document.getElementById("viewerChartFallback"),
    chatChart: document.getElementById("chatChart"),
    chatChartFallback: document.getElementById("chatChartFallback"),
    chartReactionToggles: document.getElementById("chartReactionToggles"),
    reactionNoteBox: document.getElementById("reactionNoteBox"),
    topWordsCloud: document.getElementById("topWordsCloud"),
    topEmotesCloud: document.getElementById("topEmotesCloud"),
    highlightSection: document.getElementById("highlightSection"),
    highlightSummaryDesc: document.getElementById("highlightSummaryDesc"),
    hlSearchInput: document.getElementById("hlSearchInput"),
    hlSearchClearBtn: document.getElementById("hlSearchClearBtn"),
    hlActiveEmoteChip: document.getElementById("hlActiveEmoteChip"),
    hlMatchNav: document.getElementById("hlMatchNav"),
    hlMatchPosText: document.getElementById("hlMatchPosText"),
    hlPrevMatchBtn: document.getElementById("hlPrevMatchBtn"),
    hlNextMatchBtn: document.getElementById("hlNextMatchBtn"),
    hlReactionFilter: document.getElementById("hlReactionFilter"),
    vtlMatches: document.getElementById("vtlMatches"),
    hourButtonContainer: document.getElementById("hourButtonContainer"),
    vtlStickyAxis: document.getElementById("vtlStickyAxis"),
    vTimelineWrapper: document.getElementById("vTimelineWrapper"),
    vTimelineChart: document.getElementById("vTimelineChart"),
    vTimelineOverlay: document.getElementById("vTimelineOverlay"),
    vtlHoverGuide: document.getElementById("vtlHoverGuide"),
    vtlHoverReadout: document.getElementById("vtlHoverReadout"),
    vTimelineFallback: document.getElementById("vTimelineFallback"),
    scrollTopBtn: document.getElementById("scrollTopBtn"),
    exportChatBtn: document.getElementById("exportChatBtn"),
    exportViewerBtn: document.getElementById("exportViewerBtn"),
    exportHighlightBtn: document.getElementById("exportHighlightBtn"),
    exportJsonBtn: document.getElementById("exportJsonBtn"),
  };

  function getBroadcastIdFromUrl() {
    const params = new URLSearchParams(window.location.search);
    return params.get("id") || "";
  }

  /**
   * 원본 녹차트와 동일한 파랑(#89b4fa) -> 초록(#a6e3a1) -> 분홍(#f38ba8) 그라데이션
   */
  function getGradientColor(value, max, alpha) {
    const a = alpha === undefined ? 1 : alpha;
    const ratio = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
    let r, g, b;
    if (ratio < 0.5) {
      const pct = ratio * 2;
      r = Math.round(137 + (166 - 137) * pct);
      g = Math.round(180 + (227 - 180) * pct);
      b = Math.round(250 + (161 - 250) * pct);
    } else {
      const pct = (ratio - 0.5) * 2;
      r = Math.round(166 + (243 - 166) * pct);
      g = Math.round(227 + (139 - 227) * pct);
      b = Math.round(161 + (168 - 161) * pct);
    }
    return `rgba(${r}, ${g}, ${b}, ${a})`;
  }

  function getClosestIndex(secArray, targetSec) {
    const n = secArray.length;
    if (n === 0) return 0;
    let lo = 0;
    let hi = n - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (secArray[mid] < targetSec) lo = mid + 1;
      else hi = mid;
    }
    if (lo > 0 && Math.abs(secArray[lo - 1] - targetSec) <= Math.abs(secArray[lo] - targetSec)) {
      return lo - 1;
    }
    return lo;
  }

  function getActualTimeOnly(elapsedSec, initTimeString) {
    if (!initTimeString) return "(00:00)";
    const parts = String(initTimeString).split(":");
    const initH = parseInt(parts[0], 10) || 0;
    const initM = parseInt(parts[1], 10) || 0;
    const initS = parts.length === 3 ? parseInt(parts[2], 10) || 0 : 0;
    const totalSec = initH * 3600 + initM * 60 + initS + Math.round(elapsedSec);
    const aH = String(Math.floor(totalSec / 3600) % 24).padStart(2, "0");
    const aM = String(Math.floor((totalSec % 3600) / 60)).padStart(2, "0");
    return `(${aH}:${aM})`;
  }

  function getPopoverEl() {
    let pop = document.getElementById("vtlDetailPopover");
    if (!pop) {
      pop = document.createElement("div");
      pop.id = "vtlDetailPopover";
      pop.className = "vtl-detail-popover";
      document.body.appendChild(pop);
    }
    return pop;
  }

  function hidePopover(force) {
    if (!force && state.pinnedHlIdx !== null) return;
    const pop = document.getElementById("vtlDetailPopover");
    if (pop) {
      pop.classList.remove("visible", "pinned");
    }
    state.pinnedHlIdx = null;
  }

  function resolveVodTarget(d, elapsedSec) {
    if (!d || !d.vod) return null;
    const sec = Math.max(0, Math.floor(Number(elapsedSec) || 0));
    const parts = Array.isArray(d.vod.parts) ? d.vod.parts.filter((p) => p && p.videoNo) : [];
    if (parts.length > 0) {
      let chosenIdx = 0;
      for (let i = 0; i < parts.length; i++) {
        if ((Number(parts[i].startOffsetSec) || 0) <= sec) {
          chosenIdx = i;
        }
      }
      const chosen = parts[chosenIdx];
      const localSec = Math.max(0, sec - Math.floor(Number(chosen.startOffsetSec) || 0));
      return {
        videoNo: chosen.videoNo,
        url: `https://chzzk.naver.com/video/${encodeURIComponent(chosen.videoNo)}?currentTime=${localSec}`,
        partIndex: chosenIdx + 1,
        totalParts: parts.length,
      };
    }
    if (d.vod.videoNo) {
      return {
        videoNo: d.vod.videoNo,
        url: `https://chzzk.naver.com/video/${encodeURIComponent(d.vod.videoNo)}?currentTime=${sec}`,
        partIndex: 1,
        totalParts: 1,
      };
    }
    return null;
  }

  function buildPopoverHtml(h, d, pinned) {
    const showParticipants = CFG.features.enableParticipantCount;
    const partLine =
      showParticipants && h.uniqueChatters !== null && h.uniqueChatters !== undefined
        ? `<br>참여 인원: <strong>${C.formatNumber(h.uniqueChatters)}명</strong>`
        : "";
    const vodTarget = resolveVodTarget(d, h.startSec);
    const hasVod = Boolean(vodTarget);
    const vodUrl = vodTarget ? vodTarget.url : "";
    const partSuffix = vodTarget && vodTarget.totalParts > 1 ? ` (${vodTarget.partIndex}/${vodTarget.totalParts})` : "";
    const headerRow = pinned
      ? `<div class="vtl-popover-head">` +
          `<strong>${C.formatElapsed(h.startSec)} ~ ${C.formatElapsed(h.endSec)}</strong>` +
          `<button type="button" class="vtl-popover-close" aria-label="닫기">×</button>` +
        `</div>` +
        `<div class="vtl-popover-meta">${C.escapeHtml(h.realTime)} · 피크 <strong>${C.formatNumber(h.peakScore)}/분</strong>${partLine}</div>`
      : `<strong>${C.formatElapsed(h.startSec)} ~ ${C.formatElapsed(h.endSec)}</strong> (${C.escapeHtml(h.realTime)})<br>` +
        `피크 점수: <strong>${C.formatNumber(h.peakScore)}/분</strong>${partLine}`;

    if (pinned) {
      const sampleHtml = (h.samples || [])
        .map((s) => `<div class="vtl-popover-sample">${C.renderTokensHtml(s.tokens, s.text)}</div>`)
        .join("");
      const vodAction = hasVod
        ? `<div class="vtl-popover-actions">` +
            `<a class="btn btn-primary btn-sm" href="${C.escapeHtml(vodUrl)}" target="_blank" rel="noopener noreferrer">다시보기${partSuffix} 이동 ↗</a>` +
          `</div>`
        : "";
      return headerRow + (sampleHtml ? `<div class="vtl-popover-samples">${sampleHtml}</div>` : "") + vodAction;
    }

    return headerRow + (hasVod ? `<br><span style="color:#89b4fa;">클릭하면 다시보기${partSuffix}로 이동</span>` : "");
  }

  function positionPopoverAt(pop, clientX, clientY) {
    const pad = 14;
    let x = clientX + pad;
    let y = clientY + pad;
    const rect = pop.getBoundingClientRect();
    if (x + rect.width > window.innerWidth - 10) x = clientX - rect.width - pad;
    if (y + rect.height > window.innerHeight - 10) y = clientY - rect.height - pad;
    x = Math.max(8, Math.min(x, Math.max(8, window.innerWidth - rect.width - 8)));
    y = Math.max(8, Math.min(y, Math.max(8, window.innerHeight - rect.height - 8)));
    pop.style.left = `${x}px`;
    pop.style.top = `${y}px`;
  }

  function positionPopover(pop, e) {
    positionPopoverAt(pop, e.clientX, e.clientY);
  }

  function showHoverPopover(hlIdx, e) {
    if (state.pinnedHlIdx !== null) return;
    const item = state.preparedHighlights[hlIdx];
    if (!item || !state.data) return;
    const pop = getPopoverEl();
    pop.classList.remove("pinned");
    pop.innerHTML = buildPopoverHtml(item.h, state.data, false);
    pop.classList.add("visible");
    positionPopover(pop, e);
  }

  function showPinnedPopover(hlIdx, anchorEl) {
    const item = state.preparedHighlights[hlIdx];
    if (!item || !state.data) return;
    const pop = getPopoverEl();
    state.pinnedHlIdx = hlIdx;
    pop.innerHTML = buildPopoverHtml(item.h, state.data, true);
    pop.classList.add("visible", "pinned");
    const closeBtn = pop.querySelector(".vtl-popover-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        hidePopover(true);
      });
    }
    const anchorRect = anchorEl.getBoundingClientRect();
    positionPopoverAt(pop, anchorRect.left + anchorRect.width / 2, anchorRect.bottom);
  }

  function hasActiveFilter() {
    return (els.hlSearchInput.value || "").trim().length > 0 || Boolean(state.activeEmoteId);
  }

  function buildEmoteToken(emoteId) {
    const isFile = /\.(png|gif|webp)$/i.test(emoteId);
    return [{ type: "emote", id: emoteId, kind: isFile ? "nokchart" : "chzzk" }];
  }

  function highlightMatchesFilter(h, query, emoteId) {
    if (emoteId) {
      const hasEmote = (h.samples || []).some((s) => {
        if (Array.isArray(s.tokens) && s.tokens.some((tok) => tok.type === "emote" && tok.id === emoteId)) {
          return true;
        }
        return String(s.text || "").includes(emoteId);
      });
      if (!hasEmote) return false;
    }
    if (query) {
      const msgText = (h.samples || []).map((s) => s.text).join(" ").toLowerCase();
      const timeText = (h.realTime || "").toLowerCase();
      const elapsedText = C.formatElapsedShort(h.peakSec).toLowerCase();
      if (!msgText.includes(query) && !timeText.includes(query) && !elapsedText.includes(query)) return false;
    }
    return true;
  }

  function getMatchingHighlights(d) {
    const query = (els.hlSearchInput.value || "").trim().toLowerCase();
    const emoteId = state.activeEmoteId;
    return d.highlights.filter((h) => highlightMatchesFilter(h, query, emoteId));
  }

  function renderCompactSampleHtml(sample) {
    if (!sample) return "";
    if (!Array.isArray(sample.tokens) || sample.tokens.length === 0) {
      const txt = String(sample.text || "");
      return C.escapeHtml(txt.length > 16 ? `${txt.slice(0, 16)}…` : txt);
    }
    let charBudget = 16;
    const out = [];
    for (const tok of sample.tokens) {
      if (tok.type === "emote") {
        out.push(C.renderTokensHtml([tok], tok.id));
        charBudget -= 2;
      } else {
        const val = String(tok.value || "");
        if (charBudget <= 0) break;
        if (val.length > charBudget) {
          out.push(C.escapeHtml(`${val.slice(0, charBudget)}…`));
          charBudget = 0;
          break;
        }
        out.push(C.escapeHtml(val));
        charBudget -= val.length;
      }
      if (charBudget <= 0) break;
    }
    return out.join("");
  }

  function renderHeaderAndKpis(d) {
    document.title = `${d.date} ${d.title} - 녹차트 2`;
    els.broadcastTitle.textContent = d.title;

    const badge = C.formatSourceBadge(d.source);
    els.broadcastMetaSubtitle.innerHTML =
      `${C.escapeHtml(d.date)} ${C.escapeHtml(d.startTime)} 시작 · 총 ${C.formatDuration(d.durationSec)} ` +
      `· <span class="badge ${badge.cls}" style="vertical-align:middle;">${C.escapeHtml(badge.text)}</span>`;

    if (d.vod && d.vod.videoNo) {
      els.vodOpenBtn.href = `https://chzzk.naver.com/video/${encodeURIComponent(d.vod.videoNo)}`;
      els.vodOpenBtn.style.display = "inline-flex";
    }

    if (d.sourceNote) {
      els.sourceBanner.style.display = "flex";
      els.sourceBanner.className = "notice-banner sample";
      els.sourceBanner.innerHTML = `<span>${C.escapeHtml(d.sourceNote)}</span>`;
    }

    const v = (d.summary && d.summary.viewers) || {};
    const ch = (d.summary && d.summary.chat) || {};

    const cards = [
      {
        label: v.isEstimated ? "평균 시청자 수 (추정)" : "평균 시청자 수",
        value: `${C.formatNumber(v.avg)}명`,
        sub: `중앙값 ${C.formatNumber(v.median)}명`,
      },
      {
        label: v.isEstimated ? "최고 시청자 수 (추정)" : "최고 시청자 수",
        value: `${C.formatNumber(v.peak)}명`,
        sub: v.peakAtRealTime ? `${v.peakAtRealTime} (${C.formatElapsed(v.peakAtSec)})` : "",
        jumpSec: v.peakAtSec !== null && v.peakAtSec !== undefined ? Number(v.peakAtSec) : null,
      },
      {
        label: ch.totalIsEstimated ? "전체 채팅 수 (추정)" : "전체 채팅 수",
        value: `${C.formatNumber(ch.total)}개`,
        sub: `분당 평균 ${C.formatNumber(ch.avgPerMin)}개`,
      },
      {
        label: "분당 최고 채팅 수",
        value: `${C.formatNumber(ch.peakPerMin)}개`,
        sub: ch.peakAtRealTime ? `${ch.peakAtRealTime} (${C.formatElapsed(ch.peakAtSec)})` : "",
        jumpSec: ch.peakAtSec !== null && ch.peakAtSec !== undefined ? Number(ch.peakAtSec) : null,
      },
      {
        label: "하이라이트 구간",
        value: `${C.formatNumber(ch.highlightCount)}개`,
        sub: `총 ${C.formatDuration(d.durationSec)} 동안`,
      },
    ];

    if (CFG.features.enableParticipantCount) {
      const hasCount = ch.uniqueChatters !== null && ch.uniqueChatters !== undefined;
      cards.push({
        label: "채팅 참여 인원수",
        value: hasCount ? `${C.formatNumber(ch.uniqueChatters)}명` : "미수집",
        sub: hasCount ? "닉네임 없이 숫자만 집계" : "이 기록에는 포함되지 않음",
      });
    }

    els.kpiGrid.innerHTML = cards
      .map((c) => {
        const clickable = Number.isFinite(c.jumpSec);
        const tag = clickable ? "button" : "div";
        const attrs = clickable
          ? `type="button" class="kpi-card is-clickable" data-jump-sec="${c.jumpSec}" title="클릭하면 해당 시점 타임라인으로 이동"`
          : `class="kpi-card"`;
        const jumpMark = clickable ? `<span class="kpi-jump-hint">이동 ↓</span>` : "";
        return (
          `<${tag} ${attrs}>` +
            `<div class="kpi-label"><span>${C.escapeHtml(c.label)}</span>${jumpMark}</div>` +
            `<div class="kpi-value">${C.escapeHtml(c.value)}</div>` +
            `<div class="kpi-sub">${C.escapeHtml(c.sub)}</div>` +
          `</${tag}>`
        );
      })
      .join("");

    els.kpiGrid.querySelectorAll(".kpi-card.is-clickable").forEach((btn) => {
      btn.addEventListener("click", () => jumpToSec(Number(btn.dataset.jumpSec)));
    });
  }

  function renderSegments(d) {
    const segs = Array.isArray(d.segments) ? d.segments : [];
    if (segs.length === 0) {
      els.segmentGrid.innerHTML = `<div class="empty-state">구간 정보가 없습니다.</div>`;
      return;
    }
    els.segmentGrid.innerHTML = segs
      .map(
        (s) =>
          `<button type="button" class="segment-card is-clickable" data-jump-sec="${s.startSec}" title="클릭하면 해당 구간 시작 시점으로 이동">` +
            `<div class="segment-head">` +
              `<div class="segment-time">${C.formatElapsed(s.startSec)} ~ ${C.formatElapsed(s.endSec)} (${C.formatDuration(s.durationSec)})</div>` +
              `<span class="segment-jump-hint">타임라인 ↓</span>` +
            `</div>` +
            `<div class="segment-category">${C.escapeHtml(s.category)}</div>` +
            `<div class="segment-title">${C.escapeHtml(s.title)}</div>` +
            `<div class="segment-stats">` +
              `<span>평균 시청자 <strong>${C.formatNumber(s.avgViewers)}명</strong></span>` +
              `<span>최고 시청자 <strong>${C.formatNumber(s.peakViewers)}명</strong></span>` +
              `<span>분당 평균 채팅 <strong>${C.formatNumber(s.avgChatsPerMin)}개</strong></span>` +
              `<span>하이라이트 <strong>${C.formatNumber(s.highlightCount)}개</strong></span>` +
            `</div>` +
          `</button>`
      )
      .join("");

    els.segmentGrid.querySelectorAll(".segment-card.is-clickable").forEach((btn) => {
      btn.addEventListener("click", () => jumpToSec(Number(btn.dataset.jumpSec)));
    });
  }

  function renderAgeChanges(d) {
    if (!els.ageChangesSection || !els.ageChangesGrid) return;
    const list = Array.isArray(d.ageChanges) ? d.ageChanges : [];
    if (list.length === 0) {
      els.ageChangesSection.style.display = "none";
      return;
    }
    els.ageChangesSection.style.display = "";
    if (els.ageChangesCountBadge) {
      els.ageChangesCountBadge.textContent = `${list.length}건`;
    }

    els.ageChangesGrid.innerHTML = list
      .map((item) => {
        const isAdult = Boolean(item.adult);
        const badgeCls = isAdult ? "badge-age-on" : "badge-age-off";
        const cardCls = isAdult ? "is-age-on" : "";
        const label = item.label || (isAdult ? "연령 제한 설정 (19+)" : "연령 제한 해제");
        const rtText = item.realTime ? ` · ${C.escapeHtml(item.realTime)}` : "";
        const catAndTitle = [item.category, item.title].filter(Boolean).join(" · ");
        return (
          `<button type="button" class="segment-card is-clickable ${cardCls}" data-jump-sec="${item.startSec}" title="클릭하면 해당 시점 타임라인으로 이동">` +
            `<div class="segment-head">` +
              `<div class="segment-time">${C.formatElapsed(item.startSec)} ~ ${C.formatElapsed(item.endSec)} (${C.formatDuration(item.durationSec)})${rtText}</div>` +
              `<span class="segment-jump-hint">타임라인 ↓</span>` +
            `</div>` +
            `<div class="age-card-status"><span class="badge ${badgeCls}">${C.escapeHtml(label)}</span></div>` +
            `<div class="segment-title">${C.escapeHtml(catAndTitle || "방송 정보 없음")}</div>` +
            `<div class="segment-stats">` +
              `<span>평균 시청자 <strong>${C.formatNumber(item.avgViewers)}명</strong></span>` +
              `<span>최고 시청자 <strong>${C.formatNumber(item.peakViewers)}명</strong></span>` +
              `<span>분당 평균 채팅 <strong>${C.formatNumber(item.avgChatsPerMin)}개</strong></span>` +
              `<span>하이라이트 <strong>${C.formatNumber(item.highlightCount)}개</strong></span>` +
            `</div>` +
          `</button>`
        );
      })
      .join("");

    els.ageChangesGrid.querySelectorAll(".segment-card.is-clickable").forEach((btn) => {
      btn.addEventListener("click", () => jumpToSec(Number(btn.dataset.jumpSec)));
    });
  }

  function buildSegmentAnnotations(d) {
    const segs = Array.isArray(d.segments) ? d.segments : [];
    const ageChanges = Array.isArray(d.ageChanges) ? d.ageChanges : [];
    const annotations = {};
    const mobile = isMobileViewport();
    const totalPoints = Math.max(1, d.timeline.elapsedSec.length - 1);
    segs.forEach((s, idx) => {
      const closestIndex = getClosestIndex(d.timeline.elapsedSec, s.startSec);
      const labelText = mobile ? s.title : `[${s.category}] ${s.title}`;
      const nearRight = closestIndex / totalPoints > 0.72;
      annotations[`line_${idx}`] = {
        type: "line",
        xMin: closestIndex,
        xMax: closestIndex,
        borderColor: "rgba(166, 227, 161, 0.7)",
        borderWidth: 1.8,
        borderDash: [5, 5],
      };
      annotations[`label_${idx}`] = {
        type: "label",
        xValue: closestIndex,
        yValue: (ctx) => ctx.chart?.scales?.y?.max || 0,
        content: labelText,
        position: { x: nearRight ? "end" : "start", y: "start" },
        backgroundColor: "rgba(24, 24, 37, 0.9)",
        color: "#a6e3a1",
        font: { size: mobile ? 10 : 12, family: "'Malgun Gothic', sans-serif" },
        padding: mobile ? 4 : 6,
        xAdjust: nearRight ? -4 : 4,
        yAdjust: (idx % 3) * (mobile ? 20 : 28) + 8,
      };
    });
    ageChanges.forEach((a, idx) => {
      const closestIndex = getClosestIndex(d.timeline.elapsedSec, a.startSec);
      const isAdult = Boolean(a.adult);
      const labelText = isAdult ? "[19+ 연령 제한]" : "[연령 제한 해제]";
      const nearRight = closestIndex / totalPoints > 0.72;
      const strokeColor = isAdult ? "rgba(243, 139, 168, 0.85)" : "rgba(148, 226, 213, 0.85)";
      const textColor = isAdult ? "#f38ba8" : "#94e2d5";
      annotations[`age_line_${idx}`] = {
        type: "line",
        xMin: closestIndex,
        xMax: closestIndex,
        borderColor: strokeColor,
        borderWidth: 2,
        borderDash: [4, 4],
      };
      annotations[`age_label_${idx}`] = {
        type: "label",
        xValue: closestIndex,
        yValue: (ctx) => ctx.chart?.scales?.y?.max || 0,
        content: labelText,
        position: { x: nearRight ? "end" : "start", y: "start" },
        backgroundColor: "rgba(24, 24, 37, 0.92)",
        color: textColor,
        font: { size: mobile ? 10 : 11.5, weight: "bold", family: "'Malgun Gothic', sans-serif" },
        padding: mobile ? 4 : 5,
        xAdjust: nearRight ? -4 : 4,
        yAdjust: ((segs.length + idx) % 3) * (mobile ? 20 : 28) + (mobile ? 26 : 36),
      };
    });
    return annotations;
  }

  function selectChunk(chunkIndex) {
    const d = state.data;
    if (!d) return;
    const mobile = isMobileViewport();
    const clampedChunk = Math.max(0, Math.min(state.totalChunks - 1, chunkIndex));
    state.currentChunkIndex = clampedChunk;
    hidePopover(true);

    if (state.totalChunks > 1) {
      els.hourButtonContainer.style.display = mobile ? "grid" : "flex";
      els.hourButtonContainer.querySelectorAll(".hour-btn").forEach((btn) => {
        btn.classList.toggle("active", parseInt(btn.dataset.chunk, 10) === clampedChunk);
      });
    } else {
      els.hourButtonContainer.style.display = "none";
    }

    const elapsed = d.timeline.elapsedSec;
    const startSec = clampedChunk * state.chunkSize * 3600;
    const endSec = (clampedChunk + 1) * state.chunkSize * 3600;

    const startIdx = getClosestIndex(elapsed, startSec);
    let endIdx = getClosestIndex(elapsed, endSec);
    if (elapsed[endIdx] > endSec && endIdx > startIdx) endIdx--;

    const rowHeight = mobile ? 8 : 10;
    const minHeightPerMin = mobile ? 40 : 55;
    const numItems = Math.max(endIdx - startIdx, 1);
    const minuteSpan = Math.ceil((elapsed[endIdx] - elapsed[startIdx]) / 60) || 1;
    const calculatedHeight = Math.max(numItems * rowHeight, minuteSpan * minHeightPerMin);
    const safeHeight = mobile
      ? Math.max(600, calculatedHeight)
      : Math.min(Math.max(600, calculatedHeight), 32000);

    els.vTimelineWrapper.style.height = `${safeHeight}px`;

    if (state.vTimelineChart) {
      // category y축은 라벨 값이 아니라 배열 인덱스(startIdx ~ endIdx)를 사용해야 함
      state.vTimelineChart.options.scales.y.min = startIdx;
      state.vTimelineChart.options.scales.y.max = endIdx;
      state.vTimelineChart.resize();
      state.vTimelineChart.update("none");
    }
  }

  function jumpToSec(sec) {
    const d = state.data;
    if (!d) return;
    const targetChunk = Math.max(
      0,
      Math.min(
        state.totalChunks - 1,
        Math.floor(Math.max(0, sec) / (state.chunkSize * 3600))
      )
    );
    if (state.currentChunkIndex !== targetChunk) {
      selectChunk(targetChunk);
    }

    setTimeout(() => {
      if (state.vTimelineChart) {
        const dataIndex = getClosestIndex(d.timeline.elapsedSec, sec);
        const yPixel = state.vTimelineChart.scales.y.getPixelForValue(dataIndex);
        const targetScrollY =
          els.vTimelineWrapper.getBoundingClientRect().top + window.scrollY + yPixel - window.innerHeight / 3;
        window.scrollTo(0, Math.max(0, targetScrollY));
      } else {
        els.highlightSection.scrollIntoView({ behavior: "auto", block: "start" });
      }

      const labels = Array.from(els.vTimelineOverlay.querySelectorAll(".vtl-label"));
      let closest = null;
      let bestDiff = Infinity;
      for (const el of labels) {
        const diff = Math.abs(Number(el.dataset.peakSec || 0) - sec);
        if (diff < bestDiff) {
          bestDiff = diff;
          closest = el;
        }
      }
      if (closest) {
        labels.forEach((l) => l.classList.remove("is-highlight"));
        closest.classList.add("is-highlight");
        setTimeout(() => closest.classList.remove("is-highlight"), 2800);
      }
    }, 80);
  }

  function buildHourScales(d) {
    const elapsed = d.timeline.elapsedSec;
    const initTime = d.startTime;
    const defaultFontSize = isMobileViewport() ? 10 : 12;
    return {
      x: {
        type: "category",
        ticks: {
          autoSkip: false,
          maxRotation: 0,
          callback: function (value) {
            const sec = Math.round(elapsed[value]);
            if (value === 0 || (sec > 0 && sec % 3600 === 0)) {
              const calcSec = value === 0 ? 0 : sec;
              const h = String(Math.floor(calcSec / 3600)).padStart(2, "0");
              const m = String(Math.floor((calcSec % 3600) / 60)).padStart(2, "0");
              return [`${h}:${m}`, getActualTimeOnly(calcSec, initTime)];
            }
            return null;
          },
          font: { size: defaultFontSize },
          color: "#a6adc8",
        },
        grid: {
          color: function (context) {
            if (context.tick && context.tick.value !== undefined) {
              const sec = Math.round(elapsed[context.tick.value]);
              if (context.tick.value === 0 || (sec > 0 && sec % 3600 === 0)) {
                return "rgba(108, 112, 134, 0.5)";
              }
            }
            return "transparent";
          },
        },
      },
      y: {
        beginAtZero: true,
        ticks: { color: "#a6adc8" },
        grid: { color: "rgba(108, 112, 134, 0.1)" },
      },
    };
  }

  function buildTopTooltip(d) {
    const elapsed = d.timeline.elapsedSec;
    const initTime = d.startTime;
    const hasCustomPos =
      typeof window.Chart !== "undefined" &&
      window.Chart.Tooltip &&
      window.Chart.Tooltip.positioners &&
      window.Chart.Tooltip.positioners.besideCrosshair;
    return {
      mode: "index",
      intersect: false,
      animation: false,
      position: hasCustomPos ? "besideCrosshair" : "nearest",
      caretSize: 5,
      caretPadding: 8,
      backgroundColor: "rgba(24, 24, 37, 0.95)",
      borderColor: "#45475a",
      borderWidth: 1,
      titleColor: "#cdd6f4",
      bodyColor: "#bac2de",
      callbacks: {
        title: function (tooltipItems) {
          const sec = Math.round(elapsed[tooltipItems[0].dataIndex]);
          const h = String(Math.floor(sec / 3600)).padStart(2, "0");
          const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
          return `경과시간 ${h}:${m} ${getActualTimeOnly(sec, initTime)}`;
        },
      },
    };
  }

  const syncCrosshairPlugin = {
    id: "syncCrosshair",
    afterDatasetsDraw(chart) {
      if (state.syncedHoverIndex === null || !chart.scales || !chart.scales.x || !chart.chartArea) return;
      const x = chart.scales.x.getPixelForValue(state.syncedHoverIndex);
      const { top, bottom, left, right } = chart.chartArea;
      if (!Number.isFinite(x) || x < left || x > right) return;
      const ctx = chart.ctx;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, bottom);
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(205, 214, 244, 0.5)";
      ctx.setLineDash([4, 4]);
      ctx.stroke();
      ctx.restore();
    },
  };

  function getVisibleActiveElements(chart, dataIndex) {
    if (!chart || !chart.data || !Array.isArray(chart.data.datasets)) return [];
    const out = [];
    chart.data.datasets.forEach((ds, datasetIndex) => {
      if (!chart.isDatasetVisible(datasetIndex)) return;
      if (dataIndex >= 0 && dataIndex < ds.data.length) {
        out.push({ datasetIndex, index: dataIndex });
      }
    });
    return out;
  }

  function applySyncedTopChartsHover(sourceChart, dataIndex) {
    const targetChart = sourceChart === state.viewerChart ? state.chatChart : state.viewerChart;
    if (state.syncedHoverIndex === dataIndex) return;
    state.syncedHoverIndex = dataIndex;

    if (targetChart) {
      if (dataIndex === null) {
        targetChart.setActiveElements([]);
        if (targetChart.tooltip) targetChart.tooltip.setActiveElements([], { x: 0, y: 0 });
      } else {
        const activeEls = getVisibleActiveElements(targetChart, dataIndex);
        targetChart.setActiveElements(activeEls);
        if (targetChart.tooltip && targetChart.scales && targetChart.scales.x && targetChart.chartArea) {
          const x = targetChart.scales.x.getPixelForValue(dataIndex);
          const y = (targetChart.chartArea.top + targetChart.chartArea.bottom) / 2;
          targetChart.tooltip.setActiveElements(activeEls, { x, y });
        }
      }
      targetChart.update("none");
    }
    if (sourceChart) {
      sourceChart.draw();
    }
  }

  function syncTopChartsHover(sourceChart, dataIndex) {
    state.pendingHoverSync = { sourceChart, dataIndex };
    if (state.hoverSyncRafId) return;
    state.hoverSyncRafId = window.requestAnimationFrame(() => {
      state.hoverSyncRafId = 0;
      const pending = state.pendingHoverSync;
      state.pendingHoverSync = null;
      if (pending) {
        applySyncedTopChartsHover(pending.sourceChart, pending.dataIndex);
      }
    });
  }

  function clearTopChartsHover() {
    state.pendingHoverSync = null;
    if (state.hoverSyncRafId) {
      window.cancelAnimationFrame(state.hoverSyncRafId);
      state.hoverSyncRafId = 0;
    }
    if (state.syncedHoverIndex === null) return;
    state.syncedHoverIndex = null;
    [state.viewerChart, state.chatChart].forEach((ch) => {
      if (!ch) return;
      ch.setActiveElements([]);
      if (ch.tooltip) ch.tooltip.setActiveElements([], { x: 0, y: 0 });
      ch.update("none");
    });
  }

  function bindTopChartSyncEventsOnce() {
    if (state.topChartSyncBound) return;
    state.topChartSyncBound = true;
    els.viewerChart.addEventListener("mouseleave", clearTopChartsHover);
    els.chatChart.addEventListener("mouseleave", clearTopChartsHover);
  }

  function renderViewerChart(d) {
    if (typeof window.Chart === "undefined") {
      els.viewerChart.style.display = "none";
      els.viewerChartFallback.style.display = "flex";
      els.viewerChartFallback.textContent = "차트 라이브러리(Chart.js)를 불러오지 못했습니다. 인터넷 연결을 확인하면 그래프가 표시됩니다.";
      return;
    }

    bindTopChartSyncEventsOnce();
    const tl = d.timeline;
    const ctx = els.viewerChart.getContext("2d");
    const mobile = isMobileViewport();

    if (state.viewerChart) state.viewerChart.destroy();
    state.viewerChart = new window.Chart(ctx, {
      type: "line",
      data: {
        labels: tl.elapsedSec.map((s) => `${s}s`),
        datasets: [
          {
            label: "평균 시청자 수",
            data: tl.viewers,
            borderColor: "#f9e2af",
            backgroundColor: "transparent",
            borderWidth: mobile ? 1.5 : 2,
            pointRadius: 0,
            pointHoverRadius: 4,
            fill: false,
            tension: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        transitions: { active: { animation: { duration: 0 } } },
        interaction: { mode: "index", intersect: false },
        onHover: (_, elements, chart) => {
          const idx = elements && elements.length > 0 ? elements[0].index : null;
          syncTopChartsHover(chart, idx);
        },
        onClick: (_, elements) => {
          if (elements && elements.length > 0) {
            jumpToSec(tl.elapsedSec[elements[0].index]);
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: buildTopTooltip(d),
          annotation: { annotations: buildSegmentAnnotations(d) },
        },
        scales: buildHourScales(d),
      },
      plugins: [syncCrosshairPlugin],
    });
  }

  function getReactionSeries(tl, rx) {
    if (!tl || !tl.reactions) return null;
    const direct = tl.reactions[rx.key];
    if (Array.isArray(direct) && direct.length > 0) return direct;
    if (Array.isArray(rx.aliases)) {
      for (const alias of rx.aliases) {
        const alt = tl.reactions[alias];
        if (Array.isArray(alt) && alt.length > 0) return alt;
      }
    }
    return null;
  }

  function buildSeriesToggleHtml(d, showTotal, visibleSet) {
    const html = [
      `<button type="button" class="chip ${showTotal ? "active" : ""}" data-rx="__total__" style="--chip-color:#cba6f7;--chip-bg:rgba(203,166,247,0.18);">` +
        `<span class="swatch" style="background:#cba6f7;"></span>전체` +
      `</button>`,
    ];

    const notes = [];
    for (const rx of CFG.reactions) {
      const arr = getReactionSeries(d.timeline, rx);
      const available = Array.isArray(arr) && arr.length > 0;
      const active = available && visibleSet.has(rx.key);
      const noteText = d.timeline.reactionNotes && d.timeline.reactionNotes[rx.key];
      if (noteText) {
        notes.push(`• ${rx.label}: ${noteText}`);
      }

      html.push(
        `<button type="button" class="chip ${active ? "active" : ""}" data-rx="${rx.key}" ` +
          `${available ? "" : 'disabled title="이 기록에는 10초 시계열 데이터가 없습니다."'} ` +
          `style="--chip-color:${rx.color};--chip-bg:${rx.bg};">` +
          `<span class="swatch" style="background:${rx.color};"></span>` +
          `${C.escapeHtml(rx.label)}` +
          `${available ? "" : ' <span class="chip-note">(미기록)</span>'}` +
        `</button>`
      );
    }

    return { html: html.join(""), notes };
  }

  function applyChartVisibility(chart, showTotal, visibleSet) {
    if (!chart) return;
    chart.data.datasets.forEach((ds) => {
      if (ds._rxKey === "__total__") {
        ds.hidden = !showTotal;
      } else {
        ds.hidden = !visibleSet.has(ds._rxKey);
      }
    });
    chart.update("none");
  }

  function renderChatReactionToggles(d) {
    const { html, notes } = buildSeriesToggleHtml(d, state.showTotalChat, state.visibleReactions);
    els.chartReactionToggles.innerHTML = html;
    els.reactionNoteBox.innerHTML = notes.map((n) => C.escapeHtml(n)).join("<br>");
    els.chartReactionToggles.querySelectorAll(".chip:not(:disabled)").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.rx;
        if (key === "__total__") {
          state.showTotalChat = !state.showTotalChat;
        } else if (state.visibleReactions.has(key)) {
          state.visibleReactions.delete(key);
        } else {
          state.visibleReactions.add(key);
        }
        renderChatReactionToggles(d);
        applyChartVisibility(state.chatChart, state.showTotalChat, state.visibleReactions);
      });
    });
  }

  function renderVTimelineToggles(d) {
    const { html } = buildSeriesToggleHtml(d, state.vtlShowTotalChat, state.vtlVisibleReactions);
    els.hlReactionFilter.innerHTML = html;
    els.hlReactionFilter.querySelectorAll(".chip:not(:disabled)").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.rx;
        if (key === "__total__") {
          state.vtlShowTotalChat = !state.vtlShowTotalChat;
        } else if (state.vtlVisibleReactions.has(key)) {
          state.vtlVisibleReactions.delete(key);
        } else {
          state.vtlVisibleReactions.add(key);
        }
        renderVTimelineToggles(d);
        state.lastGuideDataIndex = -1;
        applyChartVisibility(state.vTimelineChart, state.vtlShowTotalChat, state.vtlVisibleReactions);
      });
    });
  }

  function renderChatChart(d) {
    renderChatReactionToggles(d);

    if (typeof window.Chart === "undefined") {
      els.chatChart.style.display = "none";
      els.chatChartFallback.style.display = "flex";
      els.chatChartFallback.textContent = "차트 라이브러리(Chart.js)를 불러오지 못했습니다. 인터넷 연결을 확인하면 그래프가 표시됩니다.";
      return;
    }

    const tl = d.timeline;
    const mobile = isMobileViewport();
    const datasets = [
      {
        label: "전체",
        data: tl.chatsTotal,
        borderColor: "#cba6f7",
        backgroundColor: "transparent",
        borderWidth: mobile ? 1.5 : 2,
        pointRadius: 0,
        pointHoverRadius: 4,
        fill: false,
        tension: 0,
        _rxKey: "__total__",
        hidden: !state.showTotalChat,
      },
    ];

    for (const rx of CFG.reactions) {
      const arr = getReactionSeries(tl, rx);
      if (!Array.isArray(arr) || arr.length === 0) continue;
      datasets.push({
        label: rx.label,
        data: arr,
        borderColor: rx.color,
        backgroundColor: "transparent",
        borderWidth: 1.5,
        pointRadius: 0,
        pointHoverRadius: 3,
        tension: 0,
        _rxKey: rx.key,
        hidden: !state.visibleReactions.has(rx.key),
      });
    }

    const ctx = els.chatChart.getContext("2d");
    if (state.chatChart) state.chatChart.destroy();
    state.chatChart = new window.Chart(ctx, {
      type: "line",
      data: { labels: tl.elapsedSec.map((s) => `${s}s`), datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        transitions: { active: { animation: { duration: 0 } } },
        interaction: { mode: "index", intersect: false },
        onHover: (_, elements, chart) => {
          const idx = elements && elements.length > 0 ? elements[0].index : null;
          syncTopChartsHover(chart, idx);
        },
        onClick: (_, elements) => {
          if (elements && elements.length > 0) {
            jumpToSec(tl.elapsedSec[elements[0].index]);
          }
        },
        plugins: {
          legend: { display: false },
          tooltip: buildTopTooltip(d),
          annotation: { annotations: buildSegmentAnnotations(d) },
        },
        scales: buildHourScales(d),
      },
      plugins: [syncCrosshairPlugin],
    });
  }

  function syncTopCloudActiveStates() {
    const query = (els.hlSearchInput.value || "").trim().toLowerCase();
    els.topWordsCloud.querySelectorAll(".word-pill").forEach((btn) => {
      const isActive = !state.activeEmoteId && query && (btn.dataset.word || "").toLowerCase() === query;
      btn.classList.toggle("active", Boolean(isActive));
    });
    els.topEmotesCloud.querySelectorAll(".word-pill").forEach((btn) => {
      btn.classList.toggle("active", Boolean(state.activeEmoteId && btn.dataset.emoteId === state.activeEmoteId));
    });
  }

  function renderActiveEmoteChip() {
    if (!els.hlActiveEmoteChip) return;
    if (!state.activeEmoteId) {
      els.hlActiveEmoteChip.style.display = "none";
      els.hlActiveEmoteChip.innerHTML = "";
      return;
    }
    els.hlActiveEmoteChip.style.display = "inline-flex";
    els.hlActiveEmoteChip.innerHTML =
      `<span>이모티콘</span>` +
      `${C.renderTokensHtml(buildEmoteToken(state.activeEmoteId), state.activeEmoteId)}` +
      `<button type="button" class="active-filter-remove" aria-label="이모티콘 필터 해제" title="이모티콘 필터 해제">×</button>`;
    const removeBtn = els.hlActiveEmoteChip.querySelector(".active-filter-remove");
    if (removeBtn) {
      removeBtn.addEventListener("click", () => {
        state.activeEmoteId = "";
        updateTimelineFilter();
      });
    }
  }

  function renderTopTokensAndEmotes(d) {
    const tokens = Array.isArray(d.topTokens) ? d.topTokens : [];
    const emotes = Array.isArray(d.topEmotes) ? d.topEmotes : [];

    if (tokens.length === 0) {
      els.topWordsCloud.innerHTML = `<span class="card-desc">집계된 단어가 없습니다.</span>`;
    } else {
      els.topWordsCloud.innerHTML = tokens
        .map(
          (t) =>
            `<button type="button" class="word-pill" data-word="${C.escapeHtml(t.token)}">` +
              `<span>${C.escapeHtml(t.token)}</span>` +
              `<span class="word-count">${t.count}</span>` +
            `</button>`
        )
        .join("");

      els.topWordsCloud.querySelectorAll(".word-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          const word = btn.dataset.word || "";
          const sameWord = !state.activeEmoteId && (els.hlSearchInput.value || "").trim().toLowerCase() === word.toLowerCase();
          state.activeEmoteId = "";
          els.hlSearchInput.value = sameWord ? "" : word;
          updateTimelineFilter();
          if (!sameWord && state.currentMatches.length > 0) {
            navigateMatch(0);
          }
        });
      });
    }

    if (emotes.length === 0) {
      els.topEmotesCloud.innerHTML = `<span class="card-desc">집계된 이모티콘이 없습니다.</span>`;
    } else {
      els.topEmotesCloud.innerHTML = emotes
        .map((e) => {
          return (
            `<button type="button" class="word-pill" data-emote-id="${C.escapeHtml(e.id)}" title="이 이모티콘이 포함된 하이라이트 필터링">` +
              `${C.renderTokensHtml(buildEmoteToken(e.id), e.id)}` +
              `<span class="word-count">${e.count}</span>` +
            `</button>`
          );
        })
        .join("");

      els.topEmotesCloud.querySelectorAll(".word-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          const emoteId = btn.dataset.emoteId || "";
          const togglingOff = state.activeEmoteId === emoteId;
          state.activeEmoteId = togglingOff ? "" : emoteId;
          if (!togglingOff) {
            els.hlSearchInput.value = "";
          }
          updateTimelineFilter();
          if (!togglingOff && state.currentMatches.length > 0) {
            navigateMatch(0);
          }
        });
      });
    }
  }

  function updateMatchNavUI() {
    const total = state.currentMatches.length;
    const filterActive = hasActiveFilter();
    if (els.hlSearchClearBtn) {
      els.hlSearchClearBtn.style.display = (els.hlSearchInput.value || "").length > 0 ? "inline-flex" : "none";
    }
    if (els.hlMatchNav) {
      if (filterActive && total > 0) {
        els.hlMatchNav.style.display = "inline-flex";
        const pos = state.matchCursor >= 0 ? state.matchCursor + 1 : 0;
        els.hlMatchPosText.textContent = `${pos} / ${total}`;
      } else {
        els.hlMatchNav.style.display = "none";
      }
    }
    els.vtlMatches.querySelectorAll(".vtl-match-chip").forEach((chip) => {
      chip.classList.toggle("active", Number(chip.dataset.matchIdx) === state.matchCursor);
    });
  }

  function navigateMatch(targetIdx) {
    const total = state.currentMatches.length;
    if (total === 0) return;
    const nextIdx = ((targetIdx % total) + total) % total;
    state.matchCursor = nextIdx;
    updateMatchNavUI();
    jumpToSec(state.currentMatches[nextIdx].peakSec);
  }

  function updateMatchChips(d) {
    const filterActive = hasActiveFilter();
    const allMatches = getMatchingHighlights(d);
    state.currentMatches = allMatches;
    state.matchCursor = -1;

    renderActiveEmoteChip();
    syncTopCloudActiveStates();

    els.highlightSummaryDesc.textContent = filterActive
      ? `전체 ${d.highlights.length}개 중 ${allMatches.length}개 일치`
      : `전체 ${d.highlights.length}개 하이라이트`;

    if (!filterActive) {
      els.vtlMatches.style.display = "none";
      els.vtlMatches.innerHTML = "";
      updateMatchNavUI();
      return;
    }

    els.vtlMatches.style.display = "flex";
    if (allMatches.length === 0) {
      els.vtlMatches.innerHTML = `<span>조건에 맞는 하이라이트 구간이 없습니다.</span>`;
      updateMatchNavUI();
      return;
    }

    const preview = allMatches.slice(0, 30);
    const chipsHtml = preview
      .map((h, idx) => {
        const snippetHtml = renderCompactSampleHtml(h.samples && h.samples[0]);
        return `<button type="button" class="vtl-match-chip" data-match-idx="${idx}" data-jump-sec="${h.peakSec}"><span class="vtl-chip-time">${C.escapeHtml(h.realTime)}</span> ${snippetHtml}</button>`;
      })
      .join("");
    const moreText =
      allMatches.length > 30
        ? `<span>외 ${allMatches.length - 30}건 더 있음 (▲/▼ 버튼으로 전체 이동 가능)</span>`
        : "";
    els.vtlMatches.innerHTML = `<span>일치 ${allMatches.length}건:</span>` + chipsHtml + moreText;
    els.vtlMatches.querySelectorAll(".vtl-match-chip").forEach((btn) => {
      btn.addEventListener("click", () => navigateMatch(Number(btn.dataset.matchIdx)));
    });
    updateMatchNavUI();
  }

  function applyOverlayFilterClasses() {
    const query = (els.hlSearchInput.value || "").trim().toLowerCase();
    const emoteId = state.activeEmoteId;
    const filterActive = query.length > 0 || Boolean(emoteId);
    const labels = els.vTimelineOverlay.querySelectorAll(".vtl-label");
    labels.forEach((el) => {
      el.classList.remove("is-matched", "is-dimmed");
      if (!filterActive) return;
      const item = state.preparedHighlights[Number(el.dataset.hlIdx)];
      if (!item) return;
      const matched = highlightMatchesFilter(item.h, query, emoteId);
      el.classList.add(matched ? "is-matched" : "is-dimmed");
    });
  }

  function updateTimelineFilter() {
    const d = state.data;
    if (!d) return;
    updateMatchChips(d);
    applyOverlayFilterClasses();
  }

  function bindOverlayEventsOnce() {
    if (state.overlayDelegated) return;
    state.overlayDelegated = true;

    const overlay = els.vTimelineOverlay;

    overlay.addEventListener("pointerdown", (e) => {
      state.lastPointerType = e.pointerType || "mouse";
    });

    overlay.addEventListener("pointerover", (e) => {
      if (e.pointerType === "touch") return;
      const label = e.target.closest(".vtl-label");
      if (!label || !overlay.contains(label)) return;
      showHoverPopover(Number(label.dataset.hlIdx), e);
    });

    overlay.addEventListener("mousemove", (e) => {
      if (state.pinnedHlIdx !== null) return;
      const label = e.target.closest(".vtl-label");
      const pop = document.getElementById("vtlDetailPopover");
      if (label && overlay.contains(label) && pop && pop.classList.contains("visible")) {
        positionPopover(pop, e);
      }
    });

    overlay.addEventListener("pointerout", (e) => {
      if (e.pointerType === "touch") return;
      const fromLabel = e.target.closest(".vtl-label");
      if (!fromLabel) return;
      const toLabel = e.relatedTarget && e.relatedTarget.closest ? e.relatedTarget.closest(".vtl-label") : null;
      if (fromLabel !== toLabel) {
        hidePopover(false);
      }
    });

    overlay.addEventListener("click", (e) => {
      const label = e.target.closest(".vtl-label");
      if (!label || !overlay.contains(label)) return;
      e.stopPropagation();

      const hlIdx = Number(label.dataset.hlIdx);
      const item = state.preparedHighlights[hlIdx];
      if (!item || !state.data) return;

      const isTouchLike =
        state.lastPointerType === "touch" ||
        (window.matchMedia && window.matchMedia("(hover: none)").matches);

      if (isTouchLike) {
        if (state.pinnedHlIdx === hlIdx) {
          hidePopover(true);
        } else {
          showPinnedPopover(hlIdx, label);
        }
        return;
      }

      const vodTarget = resolveVodTarget(state.data, item.h.startSec);
      if (vodTarget) {
        window.open(
          vodTarget.url,
          "_blank",
          "noopener,noreferrer"
        );
      } else if (state.pinnedHlIdx === hlIdx) {
        hidePopover(true);
      } else {
        showPinnedPopover(hlIdx, label);
      }
    });

    document.addEventListener("click", (e) => {
      if (state.pinnedHlIdx === null) return;
      const pop = document.getElementById("vtlDetailPopover");
      if (pop && pop.contains(e.target)) return;
      if (e.target.closest && e.target.closest(".vtl-label")) return;
      hidePopover(true);
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") hidePopover(true);
    });
  }

  function renderStickyXAxis(chart) {
    if (!els.vtlStickyAxis || !chart || !chart.scales || !chart.scales.x || !chart.chartArea) return;
    const xScale = chart.scales.x;
    const ticks = Array.isArray(xScale.ticks) ? xScale.ticks : [];
    const { left, right } = chart.chartArea;
    if (right <= left || ticks.length === 0) {
      els.vtlStickyAxis.style.display = "none";
      return;
    }

    els.vtlStickyAxis.style.display = "block";
    const parts = [`<span class="vtl-sticky-title" style="max-width:${Math.max(44, left - 8)}px;">채팅/분</span>`];
    for (const tick of ticks) {
      const px = xScale.getPixelForValue(tick.value);
      if (!Number.isFinite(px) || px < left - 4 || px > right + 4) continue;
      const label = tick.label !== undefined ? tick.label : String(tick.value);
      parts.push(`<span class="vtl-sticky-tick" style="left:${px}px;">${C.escapeHtml(label)}</span>`);
    }
    els.vtlStickyAxis.innerHTML = parts.join("");
    updateStickyAxisVisibility();
  }

  function updateStickyAxisVisibility() {
    if (!els.vtlStickyAxis || !els.vTimelineWrapper || !state.vTimelineChart) return;
    const rect = els.vTimelineWrapper.getBoundingClientRect();
    const shouldShow = rect.top < -24 && rect.bottom > 80;
    els.vtlStickyAxis.classList.toggle("is-stuck", shouldShow);
  }

  function hideTimelineHoverGuide() {
    state.lastGuideDataIndex = -1;
    if (els.vtlHoverGuide) els.vtlHoverGuide.style.display = "none";
    if (els.vtlHoverReadout) els.vtlHoverReadout.style.display = "none";
  }

  function bindTimelineHoverGuideOnce() {
    if (state.hoverGuideBound) return;
    state.hoverGuideBound = true;

    let guideRafId = 0;
    let lastClientY = 0;
    let lastOverLabel = false;

    const updateGuideFrame = () => {
      guideRafId = 0;
      const chart = state.vTimelineChart;
      const d = state.data;
      if (!chart || !d || state.pinnedHlIdx !== null || state.lastPointerType === "touch" || lastOverLabel) {
        hideTimelineHoverGuide();
        return;
      }

      const rect = els.vTimelineWrapper.getBoundingClientRect();
      const localY = lastClientY - rect.top;
      const { top, bottom, left, right } = chart.chartArea || {};
      if (!Number.isFinite(top) || localY < top || localY > bottom) {
        hideTimelineHoverGuide();
        return;
      }

      const yScale = chart.scales.y;
      const rawIdx = Math.round(yScale.getValueForPixel(localY));
      const yMinIdx = yScale.min !== undefined ? yScale.min : 0;
      const yMaxIdx = yScale.max !== undefined ? yScale.max : d.timeline.elapsedSec.length - 1;
      const dataIndex = Math.max(yMinIdx, Math.min(yMaxIdx, rawIdx));
      if (dataIndex === state.lastGuideDataIndex) return;
      state.lastGuideDataIndex = dataIndex;

      const snappedY = yScale.getPixelForValue(dataIndex);
      const sec = d.timeline.elapsedSec[dataIndex];
      if (sec === undefined) {
        hideTimelineHoverGuide();
        return;
      }

      els.vtlHoverGuide.style.display = "block";
      els.vtlHoverGuide.style.top = `${snappedY}px`;
      els.vtlHoverGuide.style.left = `${left}px`;
      els.vtlHoverGuide.style.width = `${Math.max(0, right - left)}px`;

      const metrics = [];
      chart.data.datasets.forEach((ds, idx) => {
        if (!chart.isDatasetVisible(idx)) return;
        const val = ds.data[dataIndex];
        if (val === undefined || val === null) return;
        metrics.push(
          `<span class="vtl-readout-item"><span class="vtl-readout-dot" style="background:${ds.borderColor};"></span>${C.escapeHtml(ds.label)} <strong>${C.formatNumber(val)}</strong></span>`
        );
      });

      const h = String(Math.floor(sec / 3600)).padStart(2, "0");
      const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
      els.vtlHoverReadout.innerHTML =
        `<span class="vtl-readout-time">${h}:${m} ${C.escapeHtml(getActualTimeOnly(sec, d.startTime))}</span>` +
        metrics.join("");
      els.vtlHoverReadout.style.display = "flex";
      els.vtlHoverReadout.style.top = `${Math.max(top + 4, snappedY - 28)}px`;
      els.vtlHoverReadout.style.right = `10px`;
    };

    els.vTimelineWrapper.addEventListener("mousemove", (e) => {
      lastClientY = e.clientY;
      lastOverLabel = Boolean(e.target.closest && e.target.closest(".vtl-label"));
      if (!guideRafId) {
        guideRafId = window.requestAnimationFrame(updateGuideFrame);
      }
    });

    els.vTimelineWrapper.addEventListener("mouseleave", () => {
      if (guideRafId) {
        window.cancelAnimationFrame(guideRafId);
        guideRafId = 0;
      }
      hideTimelineHoverGuide();
    });
  }

  /**
   * 원본 녹차트(nokchart.github.io/ddai/dashboard.html)와 동일한
   * Chart.js indexAxis: 'y' + highlightAnnotations + htmlTextOverlayPlugin 구현
   */
  function renderVerticalTimeline(d, preserveSec) {
    updateMatchChips(d);

    if (typeof window.Chart === "undefined") {
      if (els.vtlStickyAxis) els.vtlStickyAxis.style.display = "none";
      els.vTimelineChart.style.display = "none";
      els.vTimelineFallback.style.display = "flex";
      els.vTimelineFallback.textContent =
        "차트 라이브러리(Chart.js)를 불러오지 못했습니다. 인터넷 연결을 확인하면 원본과 동일한 세로 하이라이트 타임라인이 표시됩니다.";
      return;
    }

    bindTimelineHoverGuideOnce();

    const tl = d.timeline;
    const elapsed = tl.elapsedSec;
    const initTime = d.startTime;
    const mobile = isMobileViewport();
    const defaultFontSize = mobile ? 10 : 12;

    const maxTimeSec = elapsed[elapsed.length - 1] || 3600;
    state.totalHours = Math.max(1, Math.ceil(maxTimeSec / 3600));
    state.chunkSize = mobile ? 3 : state.totalHours > 10 ? 10 : state.totalHours;
    state.totalChunks = Math.ceil(state.totalHours / state.chunkSize);

    // 시간대 청크 버튼 생성 (원본과 동일: 데스크톱 10시간 초과 또는 모바일일 때만 표시)
    els.hourButtonContainer.innerHTML = "";
    if (state.totalChunks > 1) {
      for (let i = 0; i < state.totalChunks; i++) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hour-btn";
        const startH = i * state.chunkSize;
        const endH = Math.min((i + 1) * state.chunkSize, state.totalHours);
        btn.innerText = `${startH}~${endH}시간`;
        btn.dataset.chunk = String(i);
        btn.addEventListener("click", () => selectChunk(i));
        els.hourButtonContainer.appendChild(btn);
      }
    }

    const sortedHighlights = [...d.highlights].sort((a, b) => a.startSec - b.startSec);
    const maxGlobalPeak = safeMax(sortedHighlights.map((h) => h.peakScore), 1);

    // 인덱스 및 HTML 사전 계산 (afterDraw 반복 탐색/렌더링 부하 제거)
    state.preparedHighlights = sortedHighlights.map((h, idx) => {
      const startIdx = getClosestIndex(elapsed, h.startSec);
      const endIdx = getClosestIndex(elapsed, h.endSec);
      const peakScore = Math.round(Number(h.peakScore) || 0);
      return {
        idx,
        h,
        startIdx,
        endIdx,
        midIdx: (startIdx + endIdx) / 2,
        peakScore,
        textColor: getGradientColor(peakScore, maxGlobalPeak, 1.0),
        linesHtml: (h.samples || [])
          .map((s) => C.renderTokensHtml(s.tokens, s.text))
          .join("<br>"),
      };
    });

    // 원본과 동일한 전체 너비 수평 하이라이트 밴드(box annotation, alpha 0.15)
    const highlightAnnotations = {};
    state.preparedHighlights.forEach((item) => {
      highlightAnnotations["box" + item.idx] = {
        type: "box",
        yMin: item.startIdx,
        yMax: item.endIdx,
        backgroundColor: getGradientColor(item.peakScore, maxGlobalPeak, 0.15),
        borderWidth: 0,
      };
    });

    bindOverlayEventsOnce();

    // 원본과 동일한 HTML 텍스트 & 이모티콘 오버레이 플러그인 (2-pass 배치로 우측 잘림 방지)
    const htmlTextOverlayPlugin = {
      id: "htmlTextOverlay",
      afterDraw: (chart) => {
        const overlay = els.vTimelineOverlay;
        const yMinIdx = chart.scales.y.min !== undefined ? chart.scales.y.min : 0;
        const yMaxIdx = chart.scales.y.max !== undefined ? chart.scales.y.max : elapsed.length - 1;
        const chartArea = chart.chartArea;
        if (!chartArea) return;

        const mobileNow = isMobileViewport();
        const gap = mobileNow ? 4 : 8;
        const overlayWidth = overlay.clientWidth || chart.width;
        const minLeft = Math.max(4, chartArea.left + 4);
        const maxRight = Math.max(minLeft + 80, overlayWidth - 8);
        const maxLabelWidth = Math.max(100, maxRight - minLeft);

        const query = (els.hlSearchInput.value || "").trim().toLowerCase();
        const emoteId = state.activeEmoteId;
        const filterActive = query.length > 0 || Boolean(emoteId);

        renderStickyXAxis(chart);

        const frag = document.createDocumentFragment();
        const placed = [];

        for (let i = 0; i < state.preparedHighlights.length; i++) {
          const item = state.preparedHighlights[i];
          if (item.endIdx < yMinIdx || item.startIdx > yMaxIdx) continue;

          const rawX = chart.scales.x.getPixelForValue(item.peakScore);
          const xPixel = Math.max(minLeft, Math.min(chartArea.right - 4, rawX));
          const yPixel = chart.scales.y.getPixelForValue(item.midIdx);

          const textContainer = document.createElement("div");
          textContainer.className = "vtl-label";
          if (filterActive) {
            const matched = highlightMatchesFilter(item.h, query, emoteId);
            textContainer.classList.add(matched ? "is-matched" : "is-dimmed");
          }
          textContainer.dataset.hlIdx = String(item.idx);
          textContainer.dataset.peakSec = String(item.h.peakSec);
          textContainer.style.left = `${xPixel + gap}px`;
          textContainer.style.top = `${yPixel}px`;
          textContainer.style.color = item.textColor;
          textContainer.style.maxWidth = `${maxLabelWidth}px`;
          textContainer.innerHTML = item.linesHtml;

          frag.appendChild(textContainer);
          placed.push({ el: textContainer, xPixel });
        }

        overlay.innerHTML = "";
        overlay.appendChild(frag);

        // Pass 1 (일괄 읽기): 각 라벨 너비 측정
        const widths = placed.map((p) => p.el.offsetWidth);

        // Pass 2 (일괄 쓰기): 우측 화면 밖으로 넘치는 라벨을 좌측 정렬 또는 안전 범위로 조정
        for (let i = 0; i < placed.length; i++) {
          const { el, xPixel } = placed[i];
          const w = widths[i];
          if (xPixel + gap + w > maxRight) {
            if (xPixel - gap - w >= minLeft) {
              el.classList.add("align-left");
              el.style.left = `${xPixel - gap}px`;
            } else {
              const clampedLeft = Math.max(minLeft, maxRight - w);
              el.classList.add("is-clamped");
              el.style.left = `${clampedLeft}px`;
              el.style.maxWidth = `${Math.max(100, maxRight - clampedLeft)}px`;
            }
          }
        }
      },
    };

    const datasets = [
      {
        label: "전체",
        data: tl.chatsTotal,
        borderColor: "#cba6f7",
        backgroundColor: "transparent",
        borderWidth: mobile ? 1.5 : 2,
        fill: false,
        tension: 0.28,
        cubicInterpolationMode: "monotone",
        pointRadius: 0,
        pointHoverRadius: 0,
        pointHitRadius: 0,
        _rxKey: "__total__",
        hidden: !state.vtlShowTotalChat,
      },
    ];

    for (const rx of CFG.reactions) {
      const arr = getReactionSeries(tl, rx);
      if (!Array.isArray(arr) || arr.length === 0) continue;
      datasets.push({
        label: rx.label,
        data: arr,
        borderColor: rx.color,
        borderWidth: 1.5,
        fill: false,
        tension: 0.28,
        cubicInterpolationMode: "monotone",
        pointRadius: 0,
        pointHoverRadius: 0,
        pointHitRadius: 0,
        _rxKey: rx.key,
        hidden: !state.vtlVisibleReactions.has(rx.key),
      });
    }

    const initialChunk =
      typeof preserveSec === "number"
        ? Math.max(0, Math.min(state.totalChunks - 1, Math.floor(Math.max(0, preserveSec) / (state.chunkSize * 3600))))
        : 0;
    const initStartSec = initialChunk * state.chunkSize * 3600;
    const initEndSec = (initialChunk + 1) * state.chunkSize * 3600;
    const initStartIdx = getClosestIndex(elapsed, initStartSec);
    let initEndIdx = getClosestIndex(elapsed, initEndSec);
    if (elapsed[initEndIdx] > initEndSec && initEndIdx > initStartIdx) initEndIdx--;

    const initRowHeight = mobile ? 8 : 10;
    const initMinHeightPerMin = mobile ? 40 : 55;
    const initNumItems = Math.max(initEndIdx - initStartIdx, 1);
    const initMinuteSpan = Math.ceil((elapsed[initEndIdx] - elapsed[initStartIdx]) / 60) || 1;
    const initCalculatedHeight = Math.max(initNumItems * initRowHeight, initMinuteSpan * initMinHeightPerMin);
    const initSafeHeight = mobile
      ? Math.max(600, initCalculatedHeight)
      : Math.min(Math.max(600, initCalculatedHeight), 32000);
    els.vTimelineWrapper.style.height = `${initSafeHeight}px`;

    state.currentChunkIndex = initialChunk;
    if (state.totalChunks > 1) {
      els.hourButtonContainer.style.display = mobile ? "grid" : "flex";
      els.hourButtonContainer.querySelectorAll(".hour-btn").forEach((btn) => {
        btn.classList.toggle("active", parseInt(btn.dataset.chunk, 10) === initialChunk);
      });
    } else {
      els.hourButtonContainer.style.display = "none";
    }

    if (state.vTimelineChart) state.vTimelineChart.destroy();
    state.vTimelineChart = new window.Chart(els.vTimelineChart.getContext("2d"), {
      type: "line",
      data: { labels: elapsed.map((s) => `${s}s`), datasets },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        devicePixelRatio: 1,
        animation: false,
        normalized: true,
        events: [],
        plugins: {
          legend: { display: false },
          annotation: { annotations: highlightAnnotations, clip: false },
          tooltip: { enabled: false },
        },
        scales: {
          x: {
            position: "top",
            title: { display: !mobile, text: "채팅 횟수", color: "#cdd6f4" },
            grid: { color: "rgba(108, 112, 134, 0.2)" },
            suggestedMax: safeMax(tl.chatsTotal, 10) * (mobile ? 1.4 : 1.2),
            ticks: { color: "#a6adc8", font: { size: defaultFontSize } },
          },
          y: {
            type: "category",
            min: initStartIdx,
            max: initEndIdx,
            ticks: {
              autoSkip: false,
              callback: function (value) {
                const sec = Math.round(elapsed[value]);
                const prevSec = value > 0 ? Math.round(elapsed[value - 1]) : -1;
                const currentMin = Math.floor(sec / 60);
                const prevMin = prevSec >= 0 ? Math.floor(prevSec / 60) : -1;
                if (currentMin !== prevMin) {
                  const h = String(Math.floor(sec / 3600)).padStart(2, "0");
                  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
                  return [`${h}:${m}`, getActualTimeOnly(sec, initTime)];
                }
                return null;
              },
              color: "#a6adc8",
              font: { size: defaultFontSize },
            },
            grid: {
              color: function (context) {
                if (context.tick && context.tick.value !== undefined) {
                  const sec = Math.round(elapsed[context.tick.value]);
                  const prevSec = context.tick.value > 0 ? Math.round(elapsed[context.tick.value - 1]) : -1;
                  if (Math.floor(sec / 60) !== (prevSec >= 0 ? Math.floor(prevSec / 60) : -1)) {
                    return "rgba(108, 112, 134, 0.2)";
                  }
                }
                return "transparent";
              },
            },
          },
        },
      },
      plugins: [htmlTextOverlayPlugin],
    });
  }

  function bindExports(d) {
    const prefix = d.broadcastId;
    const includeCount = CFG.features.enableParticipantCount;

    els.exportChatBtn.addEventListener("click", () => {
      const rxList = CFG.reactions
        .map((r) => ({ rx: r, arr: getReactionSeries(d.timeline, r) }))
        .filter((item) => Array.isArray(item.arr));
      const headers = ["경과시간(초)", "실제시간", "전체채팅", ...rxList.map((item) => item.rx.label)];
      if (includeCount && Array.isArray(d.timeline.activeChatters)) {
        headers.push("참여인원수");
      }
      const rows = [headers.join(",")];
      for (let i = 0; i < d.timeline.elapsedSec.length; i++) {
        const vals = [
          d.timeline.elapsedSec[i],
          d.timeline.realTime[i] || "",
          d.timeline.chatsTotal[i] ?? 0,
          ...rxList.map((item) => item.arr[i] ?? 0),
        ];
        if (includeCount && Array.isArray(d.timeline.activeChatters)) {
          vals.push(d.timeline.activeChatters[i] ?? "");
        }
        rows.push(vals.map(C.csvEscape).join(","));
      }
      C.downloadTextFile(`전체채팅_${prefix}.csv`, "\uFEFF" + rows.join("\r\n"), "text/csv;charset=utf-8;");
    });

    els.exportViewerBtn.addEventListener("click", () => {
      const rows = ["경과시간(초),실제시간,시청자수"];
      for (let i = 0; i < d.timeline.elapsedSec.length; i++) {
        rows.push(
          [d.timeline.elapsedSec[i], d.timeline.realTime[i] || "", d.timeline.viewers[i] ?? 0]
            .map(C.csvEscape)
            .join(",")
        );
      }
      C.downloadTextFile(`시청자수_${prefix}.csv`, "\uFEFF" + rows.join("\r\n"), "text/csv;charset=utf-8;");
    });

    els.exportHighlightBtn.addEventListener("click", () => {
      const headers = ["시작시간(초)", "종료시간(초)", "피크점수", "실제시간", "채팅내용"];
      if (includeCount) headers.push("참여인원수");
      const rows = [headers.join(",")];
      for (const h of d.highlights) {
        const text = (h.samples || []).map((s) => s.text).join(" / ");
        const vals = [h.startSec, h.endSec, h.peakScore, h.realTime, text];
        if (includeCount) vals.push(h.uniqueChatters ?? "");
        rows.push(vals.map(C.csvEscape).join(","));
      }
      C.downloadTextFile(`하이라이트_${prefix}.csv`, "\uFEFF" + rows.join("\r\n"), "text/csv;charset=utf-8;");
    });

    els.exportJsonBtn.addEventListener("click", () => {
      const clone = JSON.parse(JSON.stringify(d));
      if (!includeCount) {
        if (clone.summary && clone.summary.chat) delete clone.summary.chat.uniqueChatters;
        if (clone.timeline) delete clone.timeline.activeChatters;
        if (Array.isArray(clone.highlights)) {
          clone.highlights.forEach((h) => delete h.uniqueChatters);
        }
      }
      C.downloadTextFile(`${prefix}.json`, JSON.stringify(clone, null, 2), "application/json;charset=utf-8;");
    });
  }

  async function init() {
    if (typeof window.Chart !== "undefined") {
      window.Chart.defaults.font.family = "'Malgun Gothic', 'Pretendard', sans-serif";
      window.Chart.defaults.color = "#cdd6f4";
      window.Chart.defaults.borderColor = "#45475a";
      if (window.Chart.Tooltip && window.Chart.Tooltip.positioners) {
        window.Chart.Tooltip.positioners.besideCrosshair = function (items, eventPosition) {
          if (!items || items.length === 0) return false;
          const chart = this.chart;
          const area = chart && chart.chartArea;
          const firstEl = items[0] && items[0].element;
          const rawX = firstEl && Number.isFinite(firstEl.x) ? firstEl.x : eventPosition.x;
          if (!area) {
            return { x: rawX, y: eventPosition.y };
          }
          const { top, bottom, left, right } = area;
          const x = Math.max(left, Math.min(right, rawX));
          const y = (top + bottom) / 2;
          const placeLeft = x > (left + right) / 2;
          return {
            x,
            y,
            xAlign: placeLeft ? "right" : "left",
            yAlign: "center",
          };
        };
      }
    }

    let scrollRafId = 0;
    window.addEventListener(
      "scroll",
      () => {
        if (scrollRafId) return;
        scrollRafId = window.requestAnimationFrame(() => {
          scrollRafId = 0;
          if (window.scrollY > 300) els.scrollTopBtn.classList.add("visible");
          else els.scrollTopBtn.classList.remove("visible");
          updateStickyAxisVisibility();
        });
      },
      { passive: true }
    );
    els.scrollTopBtn.addEventListener("click", () => {
      window.scrollTo(0, 0);
    });

    try {
      const [catalog, sharedEmotes] = await Promise.all([C.loadCatalog(), C.loadEmotes()]);
      const requestedId = getBroadcastIdFromUrl();
      const list = Array.isArray(catalog.broadcasts) ? catalog.broadcasts : [];
      const entry = requestedId ? list.find((b) => b.broadcastId === requestedId) : list[0];
      const targetId = requestedId || (entry && entry.broadcastId) || "sample-touhou-ufo";

      const data = await C.loadBroadcast(targetId, entry);
      window.NOKCHART_EMOTES_CACHE = Object.assign(
        {},
        sharedEmotes || {},
        data && typeof data.emoteUrls === "object" ? data.emoteUrls : {}
      );
      state.data = data;
      state.maxPeakScore = safeMax((data.highlights || []).map((h) => h.peakScore), 1);

      for (const rx of CFG.reactions) {
        if (rx.defaultVisible && Array.isArray(getReactionSeries(data.timeline, rx))) {
          state.visibleReactions.add(rx.key);
          state.vtlVisibleReactions.add(rx.key);
        }
      }

      renderHeaderAndKpis(data);
      renderSegments(data);
      renderAgeChanges(data);
      renderViewerChart(data);
      renderChatChart(data);
      renderTopTokensAndEmotes(data);
      renderVTimelineToggles(data);
      renderVerticalTimeline(data);
      bindExports(data);

      els.hlSearchInput.addEventListener("input", updateTimelineFilter);
      els.hlSearchInput.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" || state.currentMatches.length === 0) return;
        e.preventDefault();
        const delta = e.shiftKey ? -1 : 1;
        const base = state.matchCursor < 0 ? (delta > 0 ? -1 : 0) : state.matchCursor;
        navigateMatch(base + delta);
      });
      if (els.hlSearchClearBtn) {
        els.hlSearchClearBtn.addEventListener("click", () => {
          els.hlSearchInput.value = "";
          updateTimelineFilter();
          els.hlSearchInput.focus();
        });
      }
      if (els.hlPrevMatchBtn) {
        els.hlPrevMatchBtn.addEventListener("click", () => {
          const base = state.matchCursor < 0 ? 0 : state.matchCursor;
          navigateMatch(base - 1);
        });
      }
      if (els.hlNextMatchBtn) {
        els.hlNextMatchBtn.addEventListener("click", () => {
          const base = state.matchCursor < 0 ? -1 : state.matchCursor;
          navigateMatch(base + 1);
        });
      }

      let resizeTimer = null;
      window.addEventListener("resize", () => {
        hidePopover(true);
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
          const nowMobile = isMobileViewport();
          if (nowMobile !== state.lastIsMobile && state.data) {
            const currentStartSec = state.currentChunkIndex * state.chunkSize * 3600;
            state.lastIsMobile = nowMobile;
            renderViewerChart(state.data);
            renderChatChart(state.data);
            renderVerticalTimeline(state.data, currentStartSec);
          }
        }, 180);
      });
    } catch (err) {
      els.broadcastTitle.textContent = "방송 기록을 불러오지 못했습니다.";
      els.sourceBanner.style.display = "flex";
      els.sourceBanner.className = "notice-banner warning";
      if (window.location.protocol === "file:") {
        els.sourceBanner.textContent =
          "서버 없이(file://) 열면 최근 5건만 표시됩니다. 전체 방송 기록을 보시려면 preview.bat으로 열어주세요.";
      } else {
        els.sourceBanner.textContent = `오류: ${err.message || err}`;
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
