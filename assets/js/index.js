/**
 * 녹차트 2 통합 달력 및 방송 목록 스크립트
 */
(function () {
  const CFG = window.NOKCHART_CONFIG;
  const C = window.NokchartCommon;

  const state = {
    catalog: [],
    legacyItems: [],
    byDateNew: new Map(),
    byDateLegacy: new Map(),
    viewYear: 2026,
    viewMonth: 11, // 1~12
  };

  const els = {
    siteTitle: document.getElementById("siteTitle"),
    chzzkChannelBtn: document.getElementById("chzzkChannelBtn"),
    legacySiteBtn: document.getElementById("legacySiteBtn"),
    legacyStatusBanner: document.getElementById("legacyStatusBanner"),
    calLatestBtn: document.getElementById("calLatestBtn"),
    calPrevBtn: document.getElementById("calPrevBtn"),
    calNextBtn: document.getElementById("calNextBtn"),
    calYearSelect: document.getElementById("calYearSelect"),
    calMonthSelect: document.getElementById("calMonthSelect"),
    calDays: document.getElementById("calDays"),
    legacyCountText: document.getElementById("legacyCountText"),
    catalogSummaryText: document.getElementById("catalogSummaryText"),
    searchInput: document.getElementById("searchInput"),
    sourceFilter: document.getElementById("sourceFilter"),
    sortOrder: document.getElementById("sortOrder"),
    broadcastList: document.getElementById("broadcastList"),
    dateModal: document.getElementById("dateModal"),
    dateModalTitle: document.getElementById("dateModalTitle"),
    dateModalSub: document.getElementById("dateModalSub"),
    dateModalList: document.getElementById("dateModalList"),
    dateModalClose: document.getElementById("dateModalClose"),
  };

  function indexByDate() {
    state.byDateNew.clear();
    state.byDateLegacy.clear();

    for (const b of state.catalog) {
      if (!state.byDateNew.has(b.date)) state.byDateNew.set(b.date, []);
      state.byDateNew.get(b.date).push(b);
    }
    for (const item of state.legacyItems) {
      if (!state.byDateLegacy.has(item.date)) state.byDateLegacy.set(item.date, []);
      state.byDateLegacy.get(item.date).push(item);
    }
  }

  function countRecordsForYear(year) {
    const prefix = `${year}-`;
    let count = 0;
    for (const [dateStr, list] of state.byDateNew.entries()) {
      if (dateStr.startsWith(prefix)) count += list.length;
    }
    for (const [dateStr, list] of state.byDateLegacy.entries()) {
      if (dateStr.startsWith(prefix)) count += list.length;
    }
    return count;
  }

  function countRecordsForMonth(year, month) {
    const prefix = `${year}-${C.pad2(month)}-`;
    let count = 0;
    for (const [dateStr, list] of state.byDateNew.entries()) {
      if (dateStr.startsWith(prefix)) count += list.length;
    }
    for (const [dateStr, list] of state.byDateLegacy.entries()) {
      if (dateStr.startsWith(prefix)) count += list.length;
    }
    return count;
  }

  function populateYearMonthSelects() {
    const years = new Set([2024, 2025, 2026, new Date().getFullYear(), state.viewYear]);
    for (const b of state.catalog) {
      const y = Number(String(b.date).slice(0, 4));
      if (y) years.add(y);
    }
    for (const l of state.legacyItems) {
      const y = Number(String(l.date).slice(0, 4));
      if (y) years.add(y);
    }

    const sortedYears = Array.from(years).sort((a, b) => a - b);
    els.calYearSelect.innerHTML = sortedYears
      .map((y) => {
        const cnt = countRecordsForYear(y);
        const label = cnt > 0 ? `${y}년 (${cnt}건)` : `${y}년`;
        return `<option value="${y}" ${y === state.viewYear ? "selected" : ""}>${label}</option>`;
      })
      .join("");

    els.calMonthSelect.innerHTML = Array.from({ length: 12 }, (_, i) => {
      const m = i + 1;
      const cnt = countRecordsForMonth(state.viewYear, m);
      const label = cnt > 0 ? `${m}월 (${cnt}건)` : `${m}월`;
      return `<option value="${m}" ${m === state.viewMonth ? "selected" : ""}>${label}</option>`;
    }).join("");
  }

  function jumpToLatestRecord() {
    if (state.catalog.length > 0) {
      const latest = [...state.catalog].sort((a, b) => (a.date + a.startTime < b.date + b.startTime ? 1 : -1))[0];
      const [y, m] = String(latest.date).split("-").map(Number);
      if (y && m) {
        state.viewYear = y;
        state.viewMonth = m;
        populateYearMonthSelects();
        renderCalendar();
        return;
      }
    }
    const now = new Date();
    state.viewYear = now.getFullYear();
    state.viewMonth = now.getMonth() + 1;
    populateYearMonthSelects();
    renderCalendar();
  }

  function openDateModal(dateStr, newList, legacyList) {
    els.dateModalTitle.textContent = `${dateStr} 기록 선택`;
    const parts = [];
    if (newList.length > 0) parts.push(`새 기록 ${newList.length}건`);
    if (legacyList.length > 0) parts.push(`예전 녹차트(외부 링크) ${legacyList.length}건`);
    els.dateModalSub.textContent = parts.join(" · ");

    const html = [];
    for (const b of newList) {
      const badge = C.formatSourceBadge(b.source);
      html.push(
        `<a class="modal-entry" href="dashboard.html?id=${encodeURIComponent(b.broadcastId)}">` +
          `<div style="min-width:0;">` +
            `<div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;">` +
              `<span class="badge ${badge.cls}">${C.escapeHtml(badge.text)}</span>` +
              `<strong style="font-size:13px;">${C.escapeHtml(b.startTime)}</strong>` +
            `</div>` +
            `<div style="font-size:13px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${C.escapeHtml(b.title)}</div>` +
          `</div>` +
          `<span style="color:var(--accent);font-weight:700;font-size:13px;flex-shrink:0;">열기 →</span>` +
        `</a>`
      );
    }
    for (const l of legacyList) {
      html.push(
        `<a class="modal-entry" href="${C.escapeHtml(l.url)}" target="_blank" rel="noopener noreferrer">` +
          `<div>` +
            `<div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;">` +
              `<span class="badge badge-legacy">예전 녹차트</span>` +
              `<strong style="font-size:13px;">${C.escapeHtml(l.startTime)}</strong>` +
            `</div>` +
            `<div style="font-size:12px;color:var(--text-muted);">원본 사이트(nokchart.github.io)에서 열기</div>` +
          `</div>` +
          `<span style="color:var(--legacy);font-weight:700;font-size:13px;flex-shrink:0;">이동 ↗</span>` +
        `</a>`
      );
    }

    els.dateModalList.innerHTML = html.join("");
    els.dateModal.classList.add("open");
  }

  function closeDateModal() {
    els.dateModal.classList.remove("open");
  }

  function buildCalendarDayTooltip(newList, legacyList) {
    const lines = [];
    for (const b of newList) {
      const cats = Array.isArray(b.categories) ? b.categories.filter(Boolean) : [];
      const gamePart = cats.length > 0 ? ` (${cats.join(", ")})` : "";
      lines.push(`[새 기록] ${b.title}${gamePart}`);
    }
    if (legacyList.length > 0) {
      lines.push(`예전 녹차트 ${legacyList.length}건 (외부 링크)`);
    }
    return lines.join("\n");
  }

  function renderCalendar() {
    const year = state.viewYear;
    const month = state.viewMonth;
    const firstDay = new Date(year, month - 1, 1).getDay();
    const lastDate = new Date(year, month, 0).getDate();
    const now = new Date();
    const todayStr = `${now.getFullYear()}-${C.pad2(now.getMonth() + 1)}-${C.pad2(now.getDate())}`;

    const cells = [];
    for (let i = 0; i < firstDay; i++) {
      cells.push(`<div class="cal-day empty"></div>`);
    }

    for (let d = 1; d <= lastDate; d++) {
      const dateStr = `${year}-${C.pad2(month)}-${C.pad2(d)}`;
      const newList = state.byDateNew.get(dateStr) || [];
      const legacyList = state.byDateLegacy.get(dateStr) || [];
      const hasNew = newList.length > 0;
      const hasLegacy = legacyList.length > 0;
      const todayCls = dateStr === todayStr ? " is-today" : "";

      if (!hasNew && !hasLegacy) {
        cells.push(`<div class="cal-day${todayCls}"><span>${d}</span><span class="cal-dots"></span></div>`);
      } else {
        const cls = hasNew && hasLegacy ? "has-both" : hasNew ? "has-new" : "has-legacy";
        const dots =
          (hasNew ? `<span class="cal-dot new" title="새 기록 ${newList.length}건"></span>` : "") +
          (hasLegacy ? `<span class="cal-dot legacy" title="예전 녹차트 ${legacyList.length}건"></span>` : "");
        const tooltipText = buildCalendarDayTooltip(newList, legacyList);
        const ariaLabel = `${dateStr} ${tooltipText.replace(/\n/g, ", ")}`;

        cells.push(
          `<button type="button" class="cal-day has-record ${cls}${todayCls}" data-date="${dateStr}" title="${C.escapeHtml(tooltipText)}" aria-label="${C.escapeHtml(ariaLabel)}">` +
            `<span>${d}</span>` +
            `<span class="cal-dots">${dots}</span>` +
          `</button>`
        );
      }
    }

    els.calDays.innerHTML = cells.join("");

    els.calDays.querySelectorAll(".cal-day.has-record").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dateStr = btn.dataset.date;
        const newList = state.byDateNew.get(dateStr) || [];
        const legacyList = state.byDateLegacy.get(dateStr) || [];
        const total = newList.length + legacyList.length;

        if (total === 1) {
          if (newList.length === 1) {
            window.location.href = `dashboard.html?id=${encodeURIComponent(newList[0].broadcastId)}`;
          } else {
            window.open(legacyList[0].url, "_blank", "noopener,noreferrer");
          }
        } else {
          openDateModal(dateStr, newList, legacyList);
        }
      });
    });

    els.calYearSelect.value = String(year);
    els.calMonthSelect.value = String(month);
  }

  function compareBroadcasts(a, b, sortOrder) {
    const sa = a.summary || {};
    const sb = b.summary || {};
    const timeKeyA = `${a.date || ""} ${a.startTime || ""}`;
    const timeKeyB = `${b.date || ""} ${b.startTime || ""}`;
    switch (sortOrder) {
      case "oldest":
        return timeKeyA > timeKeyB ? 1 : timeKeyA < timeKeyB ? -1 : 0;
      case "peak_viewers":
        return (Number(sb.peakViewers) || 0) - (Number(sa.peakViewers) || 0) || (timeKeyA < timeKeyB ? 1 : -1);
      case "peak_chats":
        return (Number(sb.peakChatsPerMin) || 0) - (Number(sa.peakChatsPerMin) || 0) || (timeKeyA < timeKeyB ? 1 : -1);
      case "duration":
        return (Number(b.durationSec) || 0) - (Number(a.durationSec) || 0) || (timeKeyA < timeKeyB ? 1 : -1);
      case "latest":
      default:
        return timeKeyA < timeKeyB ? 1 : timeKeyA > timeKeyB ? -1 : 0;
    }
  }

  function renderBroadcastList() {
    const query = (els.searchInput.value || "").trim().toLowerCase();
    const sourceFilter = els.sourceFilter.value;
    const sortOrder = els.sortOrder ? els.sortOrder.value : "latest";

    const filtered = state.catalog
      .filter((b) => {
        if (sourceFilter !== "all" && b.source !== sourceFilter) return false;
        if (!query) return true;
        const hay = [b.title, b.date, ...(b.categories || [])].join(" ").toLowerCase();
        return hay.includes(query);
      })
      .sort((a, b) => compareBroadcasts(a, b, sortOrder));

    els.catalogSummaryText.textContent =
      filtered.length === state.catalog.length
        ? `총 ${state.catalog.length}건의 새 기록이 등록되어 있습니다.`
        : `전체 ${state.catalog.length}건 중 ${filtered.length}건 표시 중`;

    if (filtered.length === 0) {
      els.broadcastList.innerHTML = `<div class="empty-state">조건에 맞는 방송 기록이 없습니다.</div>`;
      return;
    }

    const showParticipants = CFG.features.enableParticipantCount;

    els.broadcastList.innerHTML = filtered
      .map((b) => {
        const badge = C.formatSourceBadge(b.source);
        const s = b.summary || {};
        const participantPart =
          showParticipants && s.uniqueChatters !== null && s.uniqueChatters !== undefined
            ? `<span>채팅 인원 <strong>${C.formatNumber(s.uniqueChatters)}명</strong></span>`
            : "";

        const tags = (b.categories || [])
          .map((cat) => {
            const isActiveTag = query && String(cat).toLowerCase() === query;
            return `<span class="tag tag-clickable${isActiveTag ? " active" : ""}" role="button" tabindex="0" data-tag="${C.escapeHtml(cat)}" title="클릭하여 '${C.escapeHtml(cat)}' 검색">${C.escapeHtml(cat)}</span>`;
          })
          .join("");

        return (
          `<a class="broadcast-item" href="dashboard.html?id=${encodeURIComponent(b.broadcastId)}">` +
            `<div class="broadcast-item-top">` +
              `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">` +
                `<span class="broadcast-date">${C.escapeHtml(b.date)} ${C.escapeHtml(b.startTime)}</span>` +
                `<span class="badge ${badge.cls}">${C.escapeHtml(badge.text)}</span>` +
              `</div>` +
              `<span style="font-size:12.5px;color:var(--text-muted);">${C.formatDuration(b.durationSec)}</span>` +
            `</div>` +
            `<h3 class="broadcast-title">${C.escapeHtml(b.title)}</h3>` +
            `<div class="tag-list">${tags}</div>` +
            `<div class="broadcast-meta">` +
              `<span>평균 시청자 <strong>${C.formatNumber(s.avgViewers)}명</strong></span>` +
              `<span>최고 시청자 <strong>${C.formatNumber(s.peakViewers)}명</strong></span>` +
              `<span>분당 최고 채팅 <strong>${C.formatNumber(s.peakChatsPerMin)}개</strong></span>` +
              `<span>하이라이트 <strong>${C.formatNumber(s.highlightCount)}개</strong></span>` +
              participantPart +
            `</div>` +
          `</a>`
        );
      })
      .join("");
  }

  function shiftMonth(delta) {
    let y = state.viewYear;
    let m = state.viewMonth + delta;
    if (m < 1) {
      m = 12;
      y -= 1;
    } else if (m > 12) {
      m = 1;
      y += 1;
    }
    state.viewYear = y;
    state.viewMonth = m;
    populateYearMonthSelects();
    renderCalendar();
  }

  async function init() {
    els.siteTitle.textContent = CFG.siteTitle;
    els.chzzkChannelBtn.href = CFG.channel.chzzkUrl;
    els.legacySiteBtn.href = CFG.legacy.baseUrl + "index.html";

    // 1. 새 기록 목록 불러오기 (로컬 데이터를 먼저 즉시 표시)
    let catalogLoadFailed = false;
    try {
      const cat = await C.loadCatalog();
      state.catalog = Array.isArray(cat.broadcasts) ? cat.broadcasts : [];
      if (state.catalog.length > 0) {
        const latest = [...state.catalog].sort((a, b) => (a.date < b.date ? 1 : -1))[0];
        const [y, m] = latest.date.split("-").map(Number);
        if (y && m) {
          state.viewYear = y;
          state.viewMonth = m;
        }
      }
    } catch (err) {
      catalogLoadFailed = true;
      els.catalogSummaryText.textContent = "새 기록 목록을 불러오지 못했습니다.";
      els.broadcastList.innerHTML =
        `<div class="empty-state">새 기록 목록(data/catalog.json)을 불러오지 못했습니다.<br>preview.bat으로 열어주시거나 파일 경로를 확인해주세요.</div>`;
    }

    indexByDate();
    populateYearMonthSelects();
    renderCalendar();
    if (!catalogLoadFailed) {
      renderBroadcastList();
    }

    // 이벤트 연결
    if (els.calLatestBtn) {
      els.calLatestBtn.addEventListener("click", jumpToLatestRecord);
    }
    els.calPrevBtn.addEventListener("click", () => shiftMonth(-1));
    els.calNextBtn.addEventListener("click", () => shiftMonth(1));
    els.calYearSelect.addEventListener("change", () => {
      state.viewYear = Number(els.calYearSelect.value);
      populateYearMonthSelects();
      renderCalendar();
    });
    els.calMonthSelect.addEventListener("change", () => {
      state.viewMonth = Number(els.calMonthSelect.value);
      renderCalendar();
    });
    els.searchInput.addEventListener("input", () => {
      if (!catalogLoadFailed) renderBroadcastList();
    });
    els.sourceFilter.addEventListener("change", () => {
      if (!catalogLoadFailed) renderBroadcastList();
    });
    if (els.sortOrder) {
      els.sortOrder.addEventListener("change", () => {
        if (!catalogLoadFailed) renderBroadcastList();
      });
    }
    els.broadcastList.addEventListener("click", (e) => {
      const tagEl = e.target.closest(".tag-clickable");
      if (!tagEl || !els.broadcastList.contains(tagEl)) return;
      e.preventDefault();
      e.stopPropagation();
      const tagVal = tagEl.dataset.tag || "";
      els.searchInput.value = els.searchInput.value.trim().toLowerCase() === tagVal.toLowerCase() ? "" : tagVal;
      if (!catalogLoadFailed) renderBroadcastList();
      els.searchInput.focus();
    });
    els.broadcastList.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const tagEl = e.target.closest(".tag-clickable");
      if (!tagEl || !els.broadcastList.contains(tagEl)) return;
      e.preventDefault();
      e.stopPropagation();
      tagEl.click();
    });
    els.dateModalClose.addEventListener("click", closeDateModal);
    els.dateModal.addEventListener("click", (e) => {
      if (e.target === els.dateModal) closeDateModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeDateModal();
    });

    // 2. 예전 녹차트 외부 목록은 백그라운드에서 비동기 로드 후 달력만 갱신
    if (CFG.features.enableLegacyLinks) {
      els.legacyCountText.textContent = "예전 기록 확인 중...";
      C.loadLegacyList().then((legacyResult) => {
        state.legacyItems = legacyResult.items;
        if (!legacyResult.disabled) {
          if (legacyResult.ok) {
            els.legacyCountText.textContent = `예전 기록 ${state.legacyItems.length}건 연결됨`;
            indexByDate();
            populateYearMonthSelects();
            renderCalendar();
          } else {
            els.legacyCountText.textContent = "";
            els.legacyStatusBanner.style.display = "flex";
            els.legacyStatusBanner.className = "notice-banner warning";
            els.legacyStatusBanner.innerHTML =
              `<span>예전 녹차트(외부 사이트) 날짜 목록을 불러오지 못했습니다. (오프라인이거나 접속 지연) 새 기록은 정상적으로 볼 수 있습니다.</span>` +
              `<a class="btn btn-legacy btn-sm" href="${C.escapeHtml(CFG.legacy.baseUrl)}index.html" target="_blank" rel="noopener noreferrer">원본 직접 열기 ↗</a>`;
          }
        }
      });
    }
  }

  init();
})();
