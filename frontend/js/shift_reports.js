// ============================================================================
// Mashal EMS Intelligence — Shift-Wise Executive Reports (Report 1 & Report 2)
// Separate Day & Night Shift Reports, Print-Friendly & PDF-Ready
// ============================================================================

const shiftReports = {
  data: null,
  viewMode: 'both', // 'both' | 'report1' | 'report2'
  currentReportId: null,
  cache: new Map(),
  inFlight: new Map(),
  _loadSeq: 0,

  clearCache() {
    this.cache.clear();
    this.inFlight.clear();
  },

  async fetchReportCached(reportId) {
    const key = reportId ? Number(reportId) : 'latest';
    if (this.cache.has(key)) {
      return this.cache.get(key);
    }
    if (this.inFlight.has(key)) {
      return await this.inFlight.get(key);
    }
    const reqPromise = api.getShiftReports(reportId).then((res) => {
      if (res && !res.is_empty) {
        this.cache.set(key, res);
        if (res.report_id) {
          this.cache.set(Number(res.report_id), res);
        }
      }
      return res;
    }).finally(() => {
      this.inFlight.delete(key);
    });
    this.inFlight.set(key, reqPromise);
    return await reqPromise;
  },

  preloadSibling(siblingId) {
    if (!siblingId) return;
    const key = Number(siblingId);
    if (this.cache.has(key) || this.inFlight.has(key)) return;
    // Defer slightly so active shift renders first, then warm sibling in background
    setTimeout(() => {
      this.fetchReportCached(key).catch(() => {});
    }, 50);
  },

  escapeHtml(val) {
    return String(val ?? '').replace(/[&<>"']/g, (c) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    })[c]);
  },

  fmtNum(val, decimals = 0) {
    const n = Number(val || 0);
    return n.toLocaleString('en-IN', {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  },

  fmtKwh(val) {
    const n = Number(val || 0);
    const hasDec = Math.abs(n - Math.round(n)) >= 0.05;
    return n.toLocaleString('en-IN', {
      minimumFractionDigits: hasDec ? 1 : 0,
      maximumFractionDigits: 1,
    });
  },

  async load(reportId = null) {
    const container = document.getElementById('shift-reports-print-area');
    if (!container) return;

    const targetId = reportId || window.activeReportId || null;
    const cacheKey = targetId ? Number(targetId) : 'latest';
    const reqSeq = ++this._loadSeq;
    this.currentReportId = targetId;

    const isCached = this.cache.has(cacheKey);
    if (!isCached) {
      if (this.data && !this.data.is_empty && container.querySelector('.sr-report-sheet')) {
        container.classList.add('sr-switching');
      } else {
        container.innerHTML = `<div class="sr-loading-state"><i class="fa-solid fa-spinner fa-spin"></i> Generating Shift Reports...</div>`;
      }
    }

    try {
      const res = await this.fetchReportCached(targetId);
      if (reqSeq !== this._loadSeq) return; // Discard stale response if user switched again

      container.classList.remove('sr-switching');
      this.data = res;

      if (!res || res.is_empty) {
        this.updateShiftSwitcher(null);
        container.innerHTML = `
          <div class="sr-empty-state">
            <i class="fa-solid fa-file-excel"></i>
            <h3>No Shift Report Available</h3>
            <p>Upload a Day or Night Shift EMS Excel report to generate Report 1 &amp; Report 2.</p>
          </div>
        `;
        return;
      }

      this.updateShiftSwitcher(res);
      this.render(!isCached);

      // Warm sibling shift (Day <-> Night) in background for 0ms instant toggle
      if (res.sibling_report && res.sibling_report.report_id) {
        this.preloadSibling(res.sibling_report.report_id);
      }
    } catch (err) {
      if (reqSeq !== this._loadSeq) return;
      container.classList.remove('sr-switching');
      console.error('Shift Reports load error:', err);
      container.innerHTML = `
        <div class="sr-empty-state">
          <i class="fa-solid fa-circle-exclamation text-red"></i>
          <h3>Unable to Load Shift Reports</h3>
          <p>${this.escapeHtml(err.message || 'Please check server connection and try again.')}</p>
        </div>
      `;
    }
  },

  updateShiftSwitcher(res) {
    const wrap = document.getElementById('sr-shift-switcher');
    const btnDay = document.getElementById('sr-btn-day');
    const btnNight = document.getElementById('sr-btn-night');
    if (!wrap || !btnDay || !btnNight) return;

    if (!res || res.is_empty) {
      wrap.style.display = 'none';
      return;
    }

    const isDay = res.shift_type === 'DAY';
    const hasSibling = Boolean(res.sibling_report && res.sibling_report.report_id);

    wrap.style.display = 'inline-flex';
    btnDay.classList.toggle('active', isDay);
    btnNight.classList.toggle('active', !isDay);

    if (hasSibling) {
      btnDay.style.display = 'inline-flex';
      btnNight.style.display = 'inline-flex';
      btnDay.disabled = false;
      btnNight.disabled = false;
    } else {
      // Only show the active shift button if sibling shift was not uploaded in this batch
      btnDay.style.display = isDay ? 'inline-flex' : 'none';
      btnNight.style.display = !isDay ? 'inline-flex' : 'none';
    }
  },

  async switchShift(targetShift) {
    if (!this.data) return;
    if (this.data.shift_type === targetShift) return;
    const sib = this.data.sibling_report;
    if (!sib || !sib.report_id) return;

    // Immediate snappy button highlight
    const btnDay = document.getElementById('sr-btn-day');
    const btnNight = document.getElementById('sr-btn-night');
    if (btnDay && btnNight) {
      btnDay.classList.toggle('active', targetShift === 'DAY');
      btnNight.classList.toggle('active', targetShift === 'NIGHT');
    }

    // Load & render Shift Reports immediately (0ms if preloaded in cache)
    await this.load(sib.report_id);

    // Sync global active report & header controls without blocking Shift Reports UI
    if (typeof window.syncGlobalReportSelection === 'function') {
      window.syncGlobalReportSelection(sib.report_id);
    }
  },

  setViewMode(mode) {
    this.viewMode = mode;
    document.querySelectorAll('.sr-pill-btn[data-sr-view]').forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-sr-view') === mode);
    });
    this.render(true);
  },

  render(animate = true) {
    const container = document.getElementById('shift-reports-print-area');
    if (!container || !this.data || this.data.is_empty) return;

    let html = '';
    if (this.viewMode === 'both' || this.viewMode === 'report1') {
      html += this.renderReport1(this.data);
    }
    if (this.viewMode === 'both' || this.viewMode === 'report2') {
      html += this.renderReport2(this.data);
    }
    container.innerHTML = html;
    if (animate) {
      container.classList.remove('sr-fade-in');
      void container.offsetWidth;
      container.classList.add('sr-fade-in');
    }
  },

  renderSheetHeader(titleHtml, d) {
    const isDay = d.shift_type === 'DAY';
    const shiftIcon = isDay
      ? '<i class="fa-solid fa-sun" style="color:#fbbf24;"></i>'
      : '<i class="fa-solid fa-moon" style="color:#c4b5fd;"></i>';
    const shiftBadgeText = isDay ? 'Day Shift (7:00 AM – 7:00 PM)' : 'Night Shift (7:00 PM – 7:00 AM)';

    return `
      <div class="sr-sheet-header">
        <div class="sr-header-brand">
          <div class="sr-header-logos">
            <img src="/img/3d_logo1.webp?v=20261112_logo_fast_v1" alt="KOGM" class="sr-brand-logo">
            <img src="/img/3d_logo2.webp?v=20261112_logo_fast_v1" alt="Mashal" class="sr-brand-logo">
          </div>
          <div class="sr-header-title-wrap">
            <div class="sr-header-title">${titleHtml}</div>
            <div class="sr-header-sub">
              <span><i class="fa-solid fa-file-excel"></i> ${this.escapeHtml(d.filename)}</span>
            </div>
          </div>
        </div>
        <div class="sr-header-meta">
          <div class="sr-meta-chip sr-meta-date">
            <i class="fa-regular fa-calendar-days"></i>
            <span>${this.escapeHtml(d.shift_date_display)}</span>
          </div>
          <div class="sr-meta-chip ${isDay ? 'sr-meta-day' : 'sr-meta-night'}">
            ${shiftIcon}
            <span>${shiftBadgeText}</span>
          </div>
          <div class="sr-meta-chip sr-meta-live">
            <span class="sr-live-dot"></span>
            <span>SCADA 12H</span>
          </div>
        </div>
      </div>
    `;
  },

  renderStatusDotSvg(isRunning) {
    if (isRunning) {
      return `
        <svg class="sr-status-svg" width="16" height="16" viewBox="0 0 16 16" aria-label="Running" role="img">
          <title>Running</title>
          <circle cx="8" cy="8" r="6.75" fill="#16a34a" stroke="#14532d" stroke-width="1.5"/>
          <path d="M5.2 8.2 L7.1 10.1 L11 6" fill="none" stroke="#ffffff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      `;
    }
    return `
      <svg class="sr-status-svg" width="16" height="16" viewBox="0 0 16 16" aria-label="Stopped" role="img">
        <title>Stopped</title>
        <circle cx="8" cy="8" r="6.75" fill="#94a3b8" stroke="#475569" stroke-width="1.5"/>
        <line x1="5.2" y1="8" x2="10.8" y2="8" stroke="#ffffff" stroke-width="1.7" stroke-linecap="round"/>
      </svg>
    `;
  },

  renderReport1(d) {
    const r1 = d.report1;
    const ps = r1.plant_summary;
    const eb = r1.energy_breakup;
    const kl = r1.kohlu_line;
    const el = r1.expeller_line;

    // Kohlu 12-motor table columns
    const kohluHeaders = kl.motors.map((m) => `<th>${this.escapeHtml(m.label)}</th>`).join('');
    const kohluStatusCells = kl.motors
      .map((m) => `<td>${this.renderStatusDotSvg(m.is_running)}</td>`)
      .join('');
    const kohluHpCells = kl.motors.map((m) => `<td class="sr-hp-val">${m.hp}</td>`).join('');
    const kohluKwhCells = kl.motors
      .map((m) =>
        m.is_running
          ? `<td class="sr-kwh-active">${this.fmtKwh(m.shift_kwh)}</td>`
          : `<td class="sr-kwh-off">-</td>`
      )
      .join('');

    // Expeller 5-group table rows
    const groupColors = ['#3b82f6', '#8b5cf6', '#f97316', '#ef4444', '#f59e0b'];
    const expellerRows = el.groups
      .map((g, idx) => {
        const badgeColor = groupColors[idx % groupColors.length];
        const motorCells = g.motors
          .map((m) => {
            if (m.is_running) {
              return `
                <td class="sr-exp-cell sr-exp-on">
                  ${this.renderStatusDotSvg(true)}
                  <div class="sr-exp-kwh">${this.fmtKwh(m.shift_kwh)} kWh</div>
                </td>
              `;
            }
            return `
              <td class="sr-exp-cell sr-exp-off">
                ${this.renderStatusDotSvg(false)}
                <div class="sr-exp-dash">-</div>
              </td>
            `;
          })
          .join('');

        return `
          <tr>
            <td class="sr-grp-num-cell">
              <span class="sr-grp-badge" style="background:${badgeColor};">${g.group_num}</span>
            </td>
            <td class="sr-grp-detail">${this.escapeHtml(g.motor_detail)}</td>
            <td class="sr-num-bold">${g.total_hp}</td>
            <td class="sr-num-run">${g.running}</td>
            <td class="sr-num-stop">${g.stopped}</td>
            <td class="sr-grp-energy">${this.fmtKwh(g.shift_energy_kwh)} kWh</td>
            ${motorCells}
          </tr>
        `;
      })
      .join('');

    return `
      <article class="sr-report-sheet sr-report1-sheet" id="sr-sheet-report1">
        ${this.renderSheetHeader(
          `<i class="fa-solid fa-industry"></i> Plant EMS – Motor Running Status &amp; Shift Energy <span class="sr-title-accent">(12 Hours)</span>`,
          d
        )}

        <!-- ROW 1: PLANT SUMMARY (Total Motors, Running, Stopped, Total Shift Energy from Col BF) -->
        <div class="sr-summary-strip">
          <div class="sr-strip-banner">
            <i class="fa-solid fa-gauge-high"></i>
            <span>Plant Summary</span>
          </div>
          <div class="sr-r1-kpi-grid">
            <div class="sr-kpi-card sr-kpi-neutral">
              <div class="sr-kpi-icon sr-icon-blue"><i class="fa-solid fa-cubes"></i></div>
              <div class="sr-kpi-body">
                <div class="sr-kpi-label">Total Motors</div>
                <div class="sr-kpi-value">${ps.total_motors}</div>
              </div>
            </div>
            <div class="sr-kpi-card sr-kpi-green">
              <div class="sr-kpi-icon sr-icon-green"><i class="fa-solid fa-circle-play"></i></div>
              <div class="sr-kpi-body">
                <div class="sr-kpi-label">Running</div>
                <div class="sr-kpi-value text-emerald">${ps.running}</div>
              </div>
            </div>
            <div class="sr-kpi-card sr-kpi-gray">
              <div class="sr-kpi-icon sr-icon-gray"><i class="fa-solid fa-power-off"></i></div>
              <div class="sr-kpi-body">
                <div class="sr-kpi-label">Stopped</div>
                <div class="sr-kpi-value">${ps.stopped}</div>
              </div>
            </div>
            <div class="sr-kpi-card sr-kpi-energy">
              <div class="sr-kpi-icon sr-icon-emerald"><i class="fa-solid fa-bolt-lightning"></i></div>
              <div class="sr-kpi-body">
                <div class="sr-kpi-label">Total Shift Energy (12 Hours)</div>
                <div class="sr-kpi-value sr-energy-big">${this.fmtKwh(ps.total_shift_energy_kwh)} <span class="sr-unit">kWh</span></div>
              </div>
            </div>
          </div>
        </div>

        <!-- ROW 2: SHIFT ENERGY BREAKUP (12 HOURS) -->
        <div class="sr-breakup-strip">
          <div class="sr-strip-banner sr-banner-dark">
            <span>Shift Energy Breakup</span>
            <small>(12 Hours)</small>
          </div>
          <div class="sr-breakup-grid">
            <div class="sr-breakup-card sr-bk-kohlu">
              <div class="sr-bk-icon sr-bk-ic-blue"><i class="fa-solid fa-seedling"></i></div>
              <div class="sr-bk-info">
                <div class="sr-bk-title">Kohlu Line</div>
                <div class="sr-bk-val">${this.fmtKwh(eb.kohlu_line.kwh)} kWh <span class="sr-bk-pct">(${eb.kohlu_line.pct}%)</span></div>
              </div>
            </div>
            <div class="sr-breakup-card sr-bk-expeller">
              <div class="sr-bk-icon sr-bk-ic-amber"><i class="fa-solid fa-gears"></i></div>
              <div class="sr-bk-info">
                <div class="sr-bk-title">Expeller Line</div>
                <div class="sr-bk-val">${this.fmtKwh(eb.expeller_line.kwh)} kWh <span class="sr-bk-pct">(${eb.expeller_line.pct}%)</span></div>
              </div>
            </div>
            <div class="sr-breakup-card sr-bk-seed" title="Col BH (Seed Unloading) + Col BG (Office &amp; Lab)">
              <div class="sr-bk-icon sr-bk-ic-purple"><i class="fa-solid fa-warehouse"></i></div>
              <div class="sr-bk-info">
                <div class="sr-bk-title">Seed Unloading &amp; Office</div>
                <div class="sr-bk-val">${this.fmtKwh(eb.seed_unloading_office.kwh)} kWh <span class="sr-bk-pct">(${eb.seed_unloading_office.pct}%)</span></div>
                <div class="sr-bk-formula">
                  Seed (${this.fmtKwh(eb.seed_unloading_office.seed_kwh)}) + Office (${this.fmtKwh(eb.seed_unloading_office.office_kwh)})
                </div>
              </div>
            </div>
            <div class="sr-breakup-card sr-bk-conveyor" title="Total Shift Energy (Col BF) − Kohlu Line − Expeller Line − Seed Unloading &amp; Office">
              <div class="sr-bk-icon sr-bk-ic-green"><i class="fa-solid fa-diagram-project"></i></div>
              <div class="sr-bk-info">
                <div class="sr-bk-title">Plant Conveyors &amp; Pumps</div>
                <div class="sr-bk-val">${this.fmtKwh(eb.plant_conveyors_pumps.kwh)} kWh <span class="sr-bk-pct">(${eb.plant_conveyors_pumps.pct}%)</span></div>
                <div class="sr-bk-formula">
                  ${this.fmtKwh(eb.total.kwh)} &minus; ${this.fmtKwh(eb.kohlu_line.kwh)} &minus; ${this.fmtKwh(eb.expeller_line.kwh)} &minus; ${this.fmtKwh(eb.seed_unloading_office.kwh)}
                </div>
              </div>
            </div>
            <div class="sr-breakup-card sr-bk-total">
              <div class="sr-bk-title">Total</div>
              <div class="sr-bk-val">${this.fmtKwh(eb.total.kwh)} kWh</div>
              <div class="sr-bk-pct">(${eb.total.pct}%)</div>
            </div>
          </div>
        </div>

        <!-- SECTION A: KOHLU LINE - 12 MOTORS (ALL 40 HP) -->
        <div class="sr-section-block">
          <div class="sr-section-bar sr-bar-kohlu">
            <div class="sr-section-title">
              <i class="fa-solid fa-seedling"></i>
              <span>Kohlu Line – 12 Motors</span>
              <span class="sr-section-note">(All 40 HP)</span>
            </div>
            <div class="sr-section-shift">Shift: 12 Hours (${this.escapeHtml(d.shift_window)})</div>
          </div>

          <div class="sr-section-content">
            <div class="sr-side-summary">
              <div class="sr-mini-counts">
                <div class="sr-mini-box"><span>Total</span><strong>${kl.total}</strong></div>
                <div class="sr-mini-box sr-mini-run"><span>Running</span><strong>${kl.running}</strong></div>
                <div class="sr-mini-box"><span>Stopped</span><strong>${kl.stopped}</strong></div>
              </div>
              <div class="sr-energy-box">
                <div class="sr-energy-box-lbl"><i class="fa-solid fa-bolt"></i> Shift Energy <small>(Running Motors)</small></div>
                <div class="sr-energy-box-val">${this.fmtKwh(kl.shift_energy_kwh)} kWh</div>
              </div>
            </div>

            <div class="sr-table-scroll">
              <table class="sr-table sr-kohlu-table">
                <thead>
                  <tr>
                    <th class="sr-row-hdr"></th>
                    ${kohluHeaders}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td class="sr-row-hdr">Status</td>
                    ${kohluStatusCells}
                  </tr>
                  <tr>
                    <td class="sr-row-hdr">HP</td>
                    ${kohluHpCells}
                  </tr>
                  <tr>
                    <td class="sr-row-hdr">Shift kWh<br><small>(12 Hrs)</small></td>
                    ${kohluKwhCells}
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- SECTION B: EXPELLER LINE - 25 MOTORS (5 GROUPS x 5 MOTORS) -->
        <div class="sr-section-block">
          <div class="sr-section-bar sr-bar-expeller">
            <div class="sr-section-title">
              <i class="fa-solid fa-industry"></i>
              <span>Expeller Line – 25 Motors</span>
              <span class="sr-section-note">(5 Groups &times; 5 Motors)</span>
            </div>
            <div class="sr-section-shift">Shift: 12 Hours (${this.escapeHtml(d.shift_window)})</div>
          </div>

          <div class="sr-section-content">
            <div class="sr-side-summary">
              <div class="sr-mini-counts">
                <div class="sr-mini-box"><span>Total</span><strong>${el.total}</strong></div>
                <div class="sr-mini-box sr-mini-run"><span>Running</span><strong>${el.running}</strong></div>
                <div class="sr-mini-box"><span>Stopped</span><strong>${el.stopped}</strong></div>
              </div>
              <div class="sr-energy-box">
                <div class="sr-energy-box-lbl"><i class="fa-solid fa-bolt"></i> Shift Energy <small>(Running Motors)</small></div>
                <div class="sr-energy-box-val">${this.fmtKwh(el.shift_energy_kwh)} kWh</div>
              </div>
              <div class="sr-machine-visual" title="Mustard Oil Expeller Machine">
                <img src="/img/machine1.webp" alt="Expeller Machine" class="sr-machine-img">
              </div>
            </div>

            <div class="sr-table-scroll">
              <table class="sr-table sr-expeller-table">
                <thead>
                  <tr>
                    <th>Group</th>
                    <th>Motor Detail</th>
                    <th>Total HP</th>
                    <th>Running</th>
                    <th>Stopped</th>
                    <th>Shift Energy<br><small>(Running Motors)</small></th>
                    <th>E-1</th>
                    <th>E-2</th>
                    <th>E-3</th>
                    <th>E-4</th>
                    <th>E-5</th>
                  </tr>
                </thead>
                <tbody>
                  ${expellerRows}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </article>
    `;
  },

  renderReport2(d) {
    const r2 = d.report2;
    const sum = r2.summary;

    let rowSerial = 0;
    const groupIcons = [
      'fa-solid fa-seedling',
      'fa-solid fa-gauge-high',
      'fa-solid fa-bolt',
      'fa-solid fa-bolt',
      'fa-solid fa-gear',
      'fa-solid fa-gear',
    ];
    const groupBgClasses = [
      'sr-r2-grp-blue',
      'sr-r2-grp-purple',
      'sr-r2-grp-green',
      'sr-r2-grp-cyan',
      'sr-r2-grp-amber',
      'sr-r2-grp-rose',
    ];

    const tableRowsHtml = r2.groups
      .map((grp, gIdx) => {
        const list = grp.all_group_motors || grp.all_motors || grp.motors || [];
        const iconCls = groupIcons[gIdx % groupIcons.length];
        const grpBg = groupBgClasses[gIdx % groupBgClasses.length];
        const rowCount = Math.max(1, list.length);

        const isNotLastGroup = gIdx < r2.groups.length - 1;
        const grpEndCellCls = isNotLastGroup ? ' sr-r2-group-cell-end' : '';

        const groupCell = `
          <td rowspan="${rowCount}" class="sr-r2-group-cell ${grpBg}${grpEndCellCls}">
            <div class="sr-r2-group-inner">
              <i class="${iconCls}"></i>
              <div>
                <div class="sr-r2-group-name">${this.escapeHtml(grp.group_title)}</div>
                <div class="sr-r2-group-sub">(${grp.total_motors} Motors)</div>
              </div>
            </div>
          </td>
        `;

        if (list.length === 0) {
          return `
            <tr class="sr-r2-empty-row${isNotLastGroup ? ' sr-r2-group-end' : ''}">
              ${groupCell}
              <td colspan="8" class="sr-r2-no-abnormal">
                <i class="fa-solid fa-circle-check text-emerald"></i> All motors operating within normal load range (0 abnormal motors)
              </td>
            </tr>
          `;
        }

        return list
          .map((m, mIdx) => {
            rowSerial += 1;
            const isAvgHigh = m.is_running && m.avg_load_pct >= 80;
            const isAvgLow = m.is_running && m.avg_load_pct < 40;
            const avgClass = !m.is_running ? 'sr-avg-off' : (isAvgHigh ? 'sr-avg-high' : (isAvgLow ? 'sr-avg-low' : 'sr-avg-mid'));
            const olClass = m.ol_slots >= 5 ? 'sr-slot-ol-hi' : '';
            const ulClass = m.ul_slots >= 5 ? 'sr-slot-ul-hi' : '';
            const isGroupEnd = isNotLastGroup && (mIdx === list.length - 1);
            const abnRowCls = m.is_abnormal
              ? (m.abnormal_type === 'OVERLOAD' ? 'sr-r2-row-overload' : 'sr-r2-row-underload')
              : '';
            const rowClasses = [
              abnRowCls || (rowSerial % 2 === 0 ? 'sr-r2-row-alt' : ''),
              isGroupEnd ? 'sr-r2-group-end' : '',
            ].filter(Boolean).join(' ');

            // Render 12 hourly groups of 4 slots (15 min each) aligned pixel-for-pixel with the 12-hour header
            const slots = m.pattern || [];
            let hoursHtml = '';
            for (let h = 0; h < 12; h++) {
              let hourBoxes = '';
              for (let q = 0; q < 4; q++) {
                const idx = h * 4 + q;
                const slot = slots[idx] || { idx, zone: 'off', val: 0, pct: 0, ts: '' };
                const cls = `sr-pat-box sr-pat-${slot.zone}`;
                const tip = `Slot ${slot.idx + 1}${slot.ts ? ' (' + slot.ts + ')' : ''}: ${slot.val} kWh (${slot.pct}%)`;
                hourBoxes += `<span class="${cls}" title="${this.escapeHtml(tip)}"></span>`;
              }
              hoursHtml += `<div class="sr-pat-hour">${hourBoxes}</div>`;
            }

            return `
              <tr class="${rowClasses}">
                ${mIdx === 0 ? groupCell : ''}
                <td class="sr-r2-idx">${rowSerial}</td>
                <td class="sr-r2-motor">${this.escapeHtml(m.label)}</td>
                <td>${m.hp}</td>
                <td class="sr-r2-kwh">${this.fmtKwh(m.shift_kwh)}</td>
                <td class="${avgClass}">${m.avg_load_pct}%</td>
                <td class="${olClass}">${m.ol_slots} / 48</td>
                <td class="${ulClass}">${m.ul_slots} / 48</td>
                <td class="sr-r2-pattern-cell">
                  <div class="sr-pat-strip">${hoursHtml}</div>
                </td>
              </tr>
            `;
          })
          .join('');
      })
      .join('');

    return `
      <article class="sr-report-sheet sr-report2-sheet" id="sr-sheet-report2">
        ${this.renderSheetHeader(
          `<i class="fa-solid fa-triangle-exclamation text-amber"></i> Plant EMS – <span class="sr-title-amber">Abnormal</span> Motor Monitoring <span class="sr-title-accent">(12 Hours)</span>`,
          d
        )}

        <!-- TOP SUMMARY & LOAD ZONE LEGEND -->
        <div class="sr-r2-summary-row">
          <div class="sr-r2-kpi sr-r2-kpi-abn">
            <div class="sr-r2-abn-icon"><i class="fa-solid fa-triangle-exclamation"></i></div>
            <div>
              <div class="sr-r2-kpi-lbl">Abnormal Motors<br><small>(Require Attention)</small></div>
            </div>
            <div class="sr-r2-kpi-big">${sum.abnormal_count} <span class="sr-r2-denom">/ ${sum.total_motors}</span></div>
          </div>

          <div class="sr-r2-kpi sr-r2-kpi-ol">
            <div class="sr-r2-dir-icon sr-dir-red"><i class="fa-solid fa-arrow-trend-up"></i></div>
            <div>
              <div class="sr-r2-kpi-lbl">Overload</div>
              <div class="sr-r2-kpi-num">${sum.overload_count}</div>
            </div>
          </div>

          <div class="sr-r2-kpi sr-r2-kpi-ul">
            <div class="sr-r2-dir-icon sr-dir-amber"><i class="fa-solid fa-arrow-trend-down"></i></div>
            <div>
              <div class="sr-r2-kpi-lbl">Underload</div>
              <div class="sr-r2-kpi-num">${sum.underload_count}</div>
            </div>
          </div>

          <div class="sr-r2-legend-box">
            <div class="sr-r2-legend-hdr">Load Zone (vs Full Load kWh / 15 Min)</div>
            <div class="sr-r2-legend-grid">
              <div class="sr-leg-item"><span class="sr-led sr-led-red"></span> &ge; 80% <span class="sr-leg-pill sr-pill-red">Overload</span></div>
              <div class="sr-leg-item"><span class="sr-led sr-led-green"></span> 50%–80% <span class="sr-leg-pill sr-pill-green">Healthy</span></div>
              <div class="sr-leg-item"><span class="sr-led sr-led-yellow"></span> &lt; 40% <span class="sr-leg-pill sr-pill-yellow">Underload</span></div>
              <div class="sr-leg-item"><span class="sr-led sr-led-gray"></span> 40%–50% <span class="sr-leg-pill sr-pill-gray">Low Load</span></div>
              <div class="sr-leg-item"><span class="sr-led sr-led-off-white"></span> 0% <span class="sr-leg-pill sr-pill-off">Motor Off</span></div>
            </div>
          </div>
        </div>

        <!-- LINE WISE ABNORMAL MOTORS TABLE -->
        <div class="sr-section-block">
          <div class="sr-section-bar sr-bar-expeller">
            <div class="sr-section-title">
              <i class="fa-solid fa-gear"></i>
              <span>Abnormal Motors – Line Wise</span>
              <span class="sr-section-note">(All 37 Motors &ndash; Abnormal &amp; Normal Status)</span>
            </div>
            <div class="sr-section-shift">Shift: 12 Hours (${this.escapeHtml(d.shift_window)})</div>
          </div>

          <div class="sr-table-scroll">
            <table class="sr-table sr-r2-table">
              <thead>
                <tr>
                  <th>Line / Motor Group<br><small>(Total Motors)</small></th>
                  <th>#</th>
                  <th>Motor<br><small>(No.)</small></th>
                  <th>HP</th>
                  <th>Shift kWh<br><small>(12 Hours)</small></th>
                  <th>Avg Load</th>
                  <th>O/L Slots<br><small>(&ge;80%)</small></th>
                  <th>U/L Slots<br><small>(&lt;40%)</small></th>
                  <th class="sr-r2-pattern-hdr">
                    <div>Load Pattern (48 Slots &ndash; 15 Min Each)</div>
                    <div class="sr-pat-hour-scale">${Array.from({ length: 12 }, (_, i) => {
                      const startH = d.shift_type === 'DAY' ? 7 : 19;
                      const hr24 = (startH + i) % 24;
                      const ampm = hr24 >= 12 ? 'PM' : 'AM';
                      const hr12 = hr24 % 12 || 12;
                      return `<span>${hr12} ${ampm}</span>`;
                    }).join('')}</div>
                  </th>
                </tr>
              </thead>
              <tbody>
                ${tableRowsHtml}
              </tbody>
            </table>
          </div>
        </div>
      </article>
    `;
  },

  printReport() {
    if (!this.data || this.data.is_empty) {
      if (typeof showToast === 'function') showToast('No shift report loaded to print.', 'warning');
      return;
    }
    const cleanup = () => {
      document.body.classList.remove('printing-shift-reports');
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    document.body.classList.add('printing-shift-reports');
    setTimeout(() => {
      window.print();
      setTimeout(cleanup, 1200);
    }, 60);
  },

  async exportPDF() {
    const area = document.getElementById('shift-reports-print-area');
    const btn = document.getElementById('sr-btn-export-pdf');
    if (!area || !this.data || this.data.is_empty) {
      if (typeof showToast === 'function') showToast('No shift report loaded to export.', 'warning');
      return;
    }
    if (typeof html2pdf === 'undefined') {
      if (typeof showToast === 'function') showToast('PDF library not ready yet, opening Print dialog instead.', 'info');
      this.printReport();
      return;
    }

    const sheets = Array.from(area.querySelectorAll('.sr-report-sheet'));
    if (!sheets.length) {
      if (typeof showToast === 'function') showToast('No report sheets found to export.', 'warning');
      return;
    }

    const origHtml = btn ? btn.innerHTML : '';
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Exporting PDF...`;
    }

    try {
      const shiftTag = this.data.shift_type === 'DAY' ? 'Day_Shift' : 'Night_Shift';
      const dateTag = (this.data.shift_date_display || 'Report').replace(/\s+/g, '_');
      const modeTag = this.viewMode === 'both' ? 'Report1_and_Report2' : this.viewMode.toUpperCase();
      const filename = `Mashal_EMS_${dateTag}_${shiftTag}_${modeTag}.pdf`;

      const pageW = 297; // A4 Landscape width in mm
      const pageH = 210; // A4 Landscape height in mm
      const marginMm = 6;
      const availW = pageW - marginMm * 2;
      const availH = pageH - marginMm * 2;

      // 1. Render each report sheet individually inside html2pdf's built-in invisible container.
      // For tall Report 2 (37 motors), split cleanly at group boundaries into 2 full-width sheets
      // so neither page shrinks into a tiny box.
      const exportSheets = [];
      for (const s of sheets) {
        if (s.classList.contains('sr-report2-sheet')) {
          const tbody = s.querySelector('.sr-r2-table tbody');
          const allTrs = tbody ? Array.from(tbody.querySelectorAll('tr')) : [];
          if (allTrs.length > 20) {
            // Find group-end row closest to half (~17 rows = Kohlu 12 + 75HP 5)
            let splitIdx = -1;
            for (let r = 0; r < allTrs.length; r++) {
              if (allTrs[r].classList.contains('sr-r2-group-end') && r >= 11) {
                splitIdx = r;
                if (r >= 15) break;
              }
            }
            if (splitIdx > 0 && splitIdx < allTrs.length - 1) {
              const part1 = s.cloneNode(true);
              const p1Trs = Array.from(part1.querySelectorAll('.sr-r2-table tbody tr'));
              p1Trs.slice(splitIdx + 1).forEach((tr) => tr.remove());

              const part2 = s.cloneNode(true);
              const p2Summary = part2.querySelector('.sr-r2-summary-row');
              if (p2Summary) p2Summary.remove();
              const p2Note = part2.querySelector('.sr-section-note');
              if (p2Note) p2Note.textContent = '(Continued – 60 HP & 50 HP Groups)';
              const p2Trs = Array.from(part2.querySelectorAll('.sr-r2-table tbody tr'));
              p2Trs.slice(0, splitIdx + 1).forEach((tr) => tr.remove());

              exportSheets.push(part1, part2);
              continue;
            }
          }
        }
        exportSheets.push(s);
      }

      const canvases = [];
      for (let i = 0; i < exportSheets.length; i++) {
        const wrapper = document.createElement('div');
        wrapper.className = 'sr-pdf-exporting';
        const clone = exportSheets[i].cloneNode(true);
        clone.style.margin = '0';
        wrapper.appendChild(clone);

        const canvas = await html2pdf()
          .set({
            margin: 0,
            jsPDF: { unit: 'mm', format: 'a4', orientation: 'landscape' },
            html2canvas: {
              scale: 2,
              useCORS: true,
              logging: false,
              backgroundColor: '#ffffff',
              scrollX: 0,
              scrollY: 0,
            },
          })
          .from(wrapper)
          .toCanvas()
          .get('canvas');

        if (!canvas || canvas.width < 10 || canvas.height < 10) {
          throw new Error('Failed to render report sheet to canvas.');
        }
        canvases.push(canvas);
      }

      // 2. Initialize a clean 1-page A4 Landscape jsPDF instance
      const seed = document.createElement('div');
      seed.style.width = '100px';
      seed.style.height = '100px';
      seed.style.background = '#ffffff';
      const pdf = await html2pdf()
        .set({
          margin: 0,
          filename,
          html2canvas: { scale: 1, width: 100, height: 100, backgroundColor: '#ffffff', logging: false },
          jsPDF: { unit: 'mm', format: 'a4', orientation: 'landscape' },
        })
        .from(seed)
        .toPdf()
        .get('pdf');

      while (pdf.internal.getNumberOfPages() > 1) {
        pdf.deletePage(pdf.internal.getNumberOfPages());
      }

      // 3. Place each captured report onto its own dedicated Landscape page, centered & scaled cleanly
      for (let i = 0; i < canvases.length; i++) {
        const canvas = canvases[i];
        if (i > 0) {
          pdf.addPage('a4', 'landscape');
        }
        const ratio = Math.min(availW / canvas.width, availH / canvas.height);
        const drawW = canvas.width * ratio;
        const drawH = canvas.height * ratio;
        const offsetX = (pageW - drawW) / 2;
        const offsetY = (pageH - drawH) / 2;

        const imgData = canvas.toDataURL('image/jpeg', 0.96);
        pdf.addImage(imgData, 'JPEG', offsetX, offsetY, drawW, drawH);
      }

      pdf.save(filename);
      if (typeof showToast === 'function') showToast(`Downloaded ${filename}`, 'success');
    } catch (err) {
      console.error('PDF export failed:', err);
      if (typeof showToast === 'function') {
        showToast(`PDF export failed: ${err.message || 'Unknown error'}`, 'error');
      }
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = origHtml;
      }
    }
  },
};

window.shiftReports = shiftReports;

