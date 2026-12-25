(() => {
  'use strict';

  const select = (query) => document.querySelector(query);
  const all = (query) => [...document.querySelectorAll(query)];
  const list = (value) => Array.isArray(value) ? value : [];
  const text = (value) => value === undefined || value === null ? '' : String(value);
  const visible = (value) => text(value) || '—';
  const values = (array) => [...new Set(array.filter(Boolean))];
  const views = ['overview', 'findings', 'stimuli', 'timeline', 'map', 'fixes', 'gaps'];
  const statusNames = {
    planned: '待推演', traced: '已推演', matched: '与预期一致', mismatch: '与预期不一致',
    blocked: '受阻', hypothetical: '修复后推演', hit: '已命中', open: '待覆盖'
  };
  const decisions = {
    pending: '待复核', confirmed: '确认', intent: '设计预期', false_positive: '误报', spec: '需补规格'
  };

  let data;
  try {
    data = JSON.parse(select('#data').textContent);
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('invalid report');
  } catch {
    select('#load-error').hidden = false;
    select('#export-review').disabled = true;
    return;
  }

  const scenarios = list(data.scenarios);
  const points = list(data.points);
  const instances = list(data.instances);
  const contracts = list(data.contracts);
  const scenarioById = new Map(scenarios.map((item) => [item.id, item]));
  const contractById = new Map(contracts.map((item) => [item.id, item]));
  const instanceByPath = new Map(instances.map((item) => [item.path, item]));
  const findings = list(data.findings);
  const findingsA = findings.filter((item) => item.grade === 'A');
  const findingsB = findings.filter((item) => item.grade === 'B');
  const findingById = new Map(findings.map((item) => [item.id, item]));
  const fixes = findings.filter((item) => item.fix);
  const picked = new Set();
  const decisionsById = new Map();
  const storageKey = data.run && data.fingerprint
    ? 'rtl-precheck-review:' + JSON.stringify([data.run, data.fingerprint])
    : null;
  let selectedFinding = '';
  let selectedInstance = '';
  let selectedFix = '';
  let selectedScenario = (scenarios.find((item) => list(item.steps).length) || scenarios[0] || {}).id;
  let comparison = null;
  let stepIndex = 0;
  let signalPage = 0;
  let phase = 'both';
  let noticeTimer;

  try {
    const saved = storageKey && JSON.parse(localStorage.getItem(storageKey));
    if (saved) {
      list(saved.decisions).forEach((item) => {
        if (findingById.has(item.id) && Object.hasOwn(decisions, item.decision)) {
          decisionsById.set(item.id, { id: item.id, decision: item.decision, note: text(item.note) });
        }
      });
      list(saved.scenarios).filter((id) => scenarioById.has(id)).forEach((id) => picked.add(id));
    }
  } catch {
    // A file URL may have storage disabled, and review export still works.
  }

  function element(tag, className, ...children) {
    const target = document.createElement(tag);
    if (className) target.className = className;
    children.flat().forEach((child) => {
      if (child !== null && child !== undefined) target.append(child);
    });
    return target;
  }

  function button(label, handler, className = 'button') {
    const target = element('button', className, label);
    target.type = 'button';
    target.addEventListener('click', handler);
    return target;
  }

  function badge(label, tone) {
    return element('span', 'tag' + (tone ? ' ' + tone : ''), label);
  }

  function status(value) {
    const tone = { mismatch: 'danger', blocked: 'warn', open: 'warn', hit: 'ok', matched: 'ok' };
    return badge(statusNames[value] || visible(value), tone[value]);
  }

  function heading(title, description) {
    const h1 = element('h1', '', title);
    h1.tabIndex = -1;
    return element('header', 'page-heading', h1, description ? element('p', '', description) : null);
  }

  function section(title, ...body) {
    return element('section', 'panel stack', element('h2', '', title), ...body);
  }

  function facts(entries) {
    const rows = entries.filter(([, value]) => value instanceof Node || text(value));
    if (!rows.length) return element('p', 'empty', '没有记录。');
    return element('dl', 'detail-grid', rows.map(([label, value]) =>
      element('div', '', element('dt', '', label), element('dd', '', value))
    ));
  }

  function source(value) {
    return value ? element('code', 'path', value) : null;
  }

  function table(headers, items, cellValues, label) {
    const header = element('tr', '', headers.map((item) => {
      const cell = element('th', '', item);
      cell.scope = 'col';
      return cell;
    }));
    const rows = items.map((item) => element('tr', '', cellValues(item).map((value) =>
      element('td', '', value === undefined || value === null || value === '' ? '—' : value)
    )));
    const scroll = element('div', 'scroll', element('table', '', element('thead', '', header), element('tbody', '', rows)));
    scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region');
    scroll.setAttribute('aria-label', label);
    return scroll;
  }

  function empty(message) {
    return element('p', 'empty', message);
  }

  function pageList(host, items, render, label, initial = 0, size = 12) {
    let page = Math.max(0, Math.min(initial, Math.ceil(items.length / size) - 1));
    function update(moveFocus) {
      const first = page * size;
      const last = Math.min(first + size, items.length);
      const previous = button('上一页', () => { page -= 1; update('previous'); }, 'button small');
      const next = button('下一页', () => { page += 1; update('next'); }, 'button small');
      previous.disabled = page === 0;
      next.disabled = last >= items.length;
      previous.setAttribute('aria-label', label + '上一页');
      next.setAttribute('aria-label', label + '下一页');
      const count = element('span', 'mono', (first + 1) + '–' + last + ' / ' + items.length);
      count.setAttribute('aria-live', 'polite');
      host.replaceChildren(
        render(items.slice(first, last), first),
        items.length > size ? element('div', 'pager', previous, count, next) : document.createTextNode('')
      );
      if (moveFocus === 'previous') (previous.disabled ? next : previous).focus();
      if (moveFocus === 'next') (next.disabled ? previous : next).focus();
    }
    if (items.length) update();
    else host.replaceChildren(empty('没有符合条件的记录。'));
  }

  function picklist(label, options, current, onchange) {
    const field = element('select', '');
    options.forEach(([value, caption]) => {
      const option = element('option', '', caption);
      option.value = value;
      field.append(option);
    });
    field.value = current;
    field.addEventListener('change', () => onchange(field.value));
    return element('label', '', label, field);
  }

  function search(label, placeholder, onchange) {
    const input = element('input', '');
    input.type = 'search';
    input.placeholder = placeholder;
    input.addEventListener('input', () => onchange(input.value.trim().toLowerCase()));
    return element('label', 'question', label, input);
  }

  function match(query, ...parts) {
    return !query || parts.some((value) => text(value).toLowerCase().includes(query));
  }

  function notice(message) {
    clearTimeout(noticeTimer);
    select('#notice').textContent = message;
    noticeTimer = setTimeout(() => { select('#notice').textContent = ''; }, 3000);
  }

  function openView(view, focus = true) {
    views.forEach((id) => { document.getElementById(id).hidden = id !== view; });
    all('.navigation a').forEach((link) => {
      if (link.hash === '#' + view) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
    if (focus) {
      const h1 = select('#' + view + ' h1');
      if (h1) h1.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }

  function go(view) {
    if (location.hash !== '#' + view) history.pushState(null, '', '#' + view);
    openView(view);
  }

  function navigateFromHash(focus = true) {
    const hash = location.hash.slice(1);
    if (hash === 'workspace') return;
    openView(views.includes(hash) ? hash : 'overview', focus);
  }

  function currentReview() {
    return {
      run: text(data.run),
      fingerprint: text(data.fingerprint),
      decisions: [...decisionsById.values()],
      scenarios: [...picked]
    };
  }

  function persist() {
    if (!storageKey) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(currentReview()));
    } catch {
      // Storage is optional because the file itself can export the review.
    }
  }

  function exportReview() {
    const payload = new Blob([JSON.stringify(currentReview(), null, 2) + '\n'], { type: 'application/json' });
    const href = URL.createObjectURL(payload);
    const download = element('a', '');
    download.href = href;
    download.download = 'review.json';
    document.body.append(download);
    download.click();
    download.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
    notice('已生成 review.json。');
  }

  async function copyEvidence(item) {
    const scenario = scenarioById.get(item.scenario);
    const contract = contractById.get(item.contract);
    const cycles = list(scenario && scenario.steps).filter((step) =>
      [item.first, item.failure].filter(Boolean).map(text).includes(text(step.cycle))
    );
    const lines = [
      ['缺陷', item.id + ' ' + visible(item.title)], ['等级', item.grade],
      ['源码', item.source], ['实例', item.instance], ['场景', item.scenario],
      ['规格', contract ? [contract.id, contract.rule, contract.source].filter(Boolean).join(' · ') : item.contract],
      ['根因', item.root], ['首次偏离', item.first], ['失败周期', item.failure],
      ['激励合法性', item.legal], ['最小激励', item.minimal], ['假设', item.assumption],
      ['影响', item.impact], ['反证条件', item.refutation], ['复核', item.review]
    ].filter(([, value]) => text(value)).map(([label, value]) => label + '：' + value);
    for (const step of cycles) {
      lines.push('周期 ' + visible(step.cycle) + ' · ' + visible(step.source),
        '沿前 ' + JSON.stringify(step.pre || {}), '沿后 ' + JSON.stringify(step.post || {}),
        '分支 ' + visible(step.branch), '期望 ' + visible(step.expected), '观察 ' + visible(step.observed));
      if (step.code) lines.push(step.code);
    }
    const evidence = lines.join('\n');
    try {
      await navigator.clipboard.writeText(evidence);
      notice('已复制缺陷证据。');
    } catch {
      const field = element('textarea', '');
      field.setAttribute('aria-label', '缺陷证据文本');
      field.value = evidence;
      const restore = document.activeElement;
      document.body.append(field);
      field.select();
      let copied = false;
      try { copied = document.execCommand('copy'); } catch { /* Clipboard may be unavailable. */ }
      if (copied) {
        field.remove();
        restore.focus();
        notice('已复制缺陷证据。');
      } else {
        const dialog = element('dialog', 'panel stack', element('h2', '', '复制缺陷证据'), field);
        dialog.append(button('关闭', () => dialog.close()));
        dialog.addEventListener('close', () => { dialog.remove(); restore.focus(); }, { once: true });
        document.body.append(dialog);
        dialog.showModal();
        field.select();
      }
    }
  }

  function reviewBox(item) {
    const saved = decisionsById.get(item.id) || { id: item.id, decision: 'pending', note: '' };
    const note = element('textarea', '');
    note.value = saved.note;
    function save(update) {
      decisionsById.set(item.id, { ...(decisionsById.get(item.id) || saved), ...update });
      persist();
    }
    note.addEventListener('input', () => save({ note: note.value }));
    return element('div', 'review-box stack',
      picklist('复核标记', Object.entries(decisions), saved.decision, (decision) => {
        save({ decision });
        notice('已更新 ' + item.id + ' 的复核标记。');
      }),
      element('label', '', '复核备注', note)
    );
  }

  function openFinding(id) {
    selectedFinding = id;
    renderFindings();
    go('findings');
    const detail = select('#finding-detail');
    if (detail) detail.scrollIntoView({ block: 'nearest' });
  }

  function openFix(id) {
    selectedFix = id;
    renderFixes();
    go('fixes');
  }

  function pointLink(id) {
    const item = scenarioById.get(id);
    return item ? button(id, () => showTimeline(id), 'text-button') : visible(id);
  }

  function instanceLink(path) {
    if (!instanceByPath.has(path)) return source(path);
    return button(path, () => {
      selectedInstance = path;
      renderMap();
      go('map');
    }, 'text-button mono');
  }

  function itemLabels(item) {
    return element('div', 'pills',
      badge(item.grade + ' 类', item.grade === 'A' ? 'danger' : 'warn'),
      badge(item.id), item.severity ? badge(item.severity) : null
    );
  }

  function findingCard(item) {
    return element('article', 'panel stack finding-card' + (item.grade === 'B' ? ' grade-b' : ''),
      itemLabels(item),
      element('h3', '', button(item.title || item.id, () => openFinding(item.id), 'text-button finding-title')),
      item.root ? element('p', '', item.root) : null,
      source(item.source),
      element('div', 'actions',
        scenarioById.has(item.scenario) ? button('查看逐拍证据', () => showTimeline(item.scenario, '', item.failure || item.first), 'button small') : null,
        button('复制证据', () => copyEvidence(item), 'button small')
      )
    );
  }

  function renderOverview() {
    const root = select('#overview');
    const primary = element('div', 'stack');
    const review = element('div', 'stack');
    const counts = [
      [findingsA.length, 'A 类缺陷', 'danger', () => { if (findingsA.length) openFinding(findingsA[0].id); else go('findings'); }],
      [scenarios.filter(s => ['matched','mismatch','traced'].includes(s.status)).length, '已推演场景', '', () => go('stimuli')],
      [scenarios.filter(s => ['matched','mismatch'].includes(s.status) &&
        list(data.contracts).some(c => c.id === s.contract && c.kind !== 'assumption')).length, '已比对场景', '', () => go('stimuli')],
      [list(data.gaps).length, '续查缺口', '', () => go('gaps')]
    ].map(([value, label, tone, handler]) => {
      const card = button('', handler, 'metric ' + tone);
      card.append(element('strong', '', text(value)), element('span', '', label));
      return card;
    });

    primary.append(element('div', 'section-head', element('h2', '', 'A 类缺陷'),
      button('进入缺陷中心', () => go('findings'), 'button small')));
    const primaryList = element('div', 'stack');
    primary.append(primaryList);
    pageList(primaryList, findingsA, (items) => element('div', 'stack', items.map(findingCard)), 'A 类缺陷');
    if (!findingsA.length) primaryList.replaceChildren(section('当前没有 A 类缺陷', empty('仍可查看已推演场景和续查缺口。')));
    pageList(review, findingsB, (items) => element('div', 'stack', items.map(findingCard)), 'B 类待复核');
    const run = facts([
      ['运行', data.run], ['输入指纹', data.fingerprint], ['模式', data.mode],
      ['配置', data.config], ['顶层', data.top]
    ]);
    root.replaceChildren(
      heading('RTL 核查概览', 'AI 源码推演，未经仿真。' + points.length + ' 个测试点 · ' + scenarios.filter(s => ['planned','blocked'].includes(s.status)).length + ' 个场景待完成 · ' + list(data.branches).filter(b => b.status !== 'hit').length + ' 项分支待查'),
      element('div', 'metric-grid', counts), primary,
      element('details', 'panel', element('summary', '', 'B 类待复核（' + findingsB.length + '）'), review),
      section('运行信息', run)
    );
  }

  function findingDetail(item) {
    if (!item) return section('缺陷详情', empty('选择一条缺陷以查看证据。'));
    const node = element('section', 'panel stack finding-detail');
    node.id = 'finding-detail';
    const title = element('h2', '', item.title || item.id);
    title.tabIndex = -1;
    const itemContract = contractById.get(item.contract);
    node.append(
      element('div', 'section-head', title, itemLabels(item)),
      facts([
        ['根因', item.root], ['影响', item.impact],
        ['源码', source(item.source)], ['实例', instanceLink(item.instance)],
        ['证据场景', pointLink(item.scenario)],
        ['规格契约', itemContract ? element('span', '', itemContract.id + ' · ' + itemContract.rule,
          itemContract.source ? element('div', 'path mono', itemContract.source) : null) : item.contract],
        ['首次偏离周期', item.first], ['失败周期', item.failure],
        ['合法激励', item.legal], ['最小复现激励', item.minimal],
        ['依赖假设', item.assumption], ['反证条件', item.refutation],
        ['复核记录', item.review],
        ['关联记录', list(item.related).length ? element('span', 'pills', item.related.map((id) =>
          findingById.has(id) ? button(id, () => openFinding(id), 'text-button mono') : badge(id)
        )) : null]
      ]),
      element('div', 'actions',
        scenarioById.has(item.scenario) ? button('打开故障周期', () => showTimeline(item.scenario, '', item.failure || item.first)) : null,
        item.fix ? button('查看修复与影响', () => openFix(item.id)) : null,
        button('复制证据', () => copyEvidence(item))
      ),
      reviewBox(item)
    );
    return node;
  }

  function renderFindings() {
    const root = select('#findings');
    const body = element('div', 'stack');
    const detail = element('div', '');
    let term = '';
    const initial = findingById.get(selectedFinding) || findingsA[0];
    let grade = initial?.grade || 'A';
    if (initial) selectedFinding = initial.id;
    function refresh() {
      const relevant = findingsA.concat(findingsB).filter((item) =>
        (!grade || item.grade === grade) && match(term, item.id, item.title, item.root, item.instance, item.source, item.severity)
      );
      pageList(body, relevant, (items) => table(['缺陷', '等级', '源码'], items, (item) => [
        button(item.id + ' · ' + visible(item.title), () => {
          selectedFinding = item.id;
          detail.replaceChildren(findingDetail(item));
          detail.querySelector('h2').focus();
        }, 'text-button'),
        badge(item.grade + ' 类', item.grade === 'A' ? 'danger' : 'warn'),
        source(item.source)
      ], '缺陷列表'), '缺陷');
    }
    root.replaceChildren(
      heading('缺陷中心', '查看根因、规格约束、复现激励并保存复核意见。'),
      element('div', 'panel stack',
        element('div', 'toolbar', search('查找缺陷', '编号、标题、实例或源码', (value) => { term = value; refresh(); }),
          picklist('缺陷等级', [['', '全部'], ['A', 'A 类'], ['B', 'B 类']], grade, (value) => { grade = value; refresh(); })),
        body
      ),
      detail
    );
    detail.replaceChildren(findingDetail(initial));
    refresh();
  }
  function pickScenario(item) {
    const input = element('input', '');
    input.type = 'checkbox';
    input.checked = picked.has(item.id);
    input.dataset.pickScenario = item.id;
    input.setAttribute('aria-label', '导出场景 ' + item.id);
    input.addEventListener('change', () => {
      if (input.checked) picked.add(item.id);
      else picked.delete(item.id);
      all('[data-pick-scenario]').forEach((checkbox) => {
        if (checkbox.dataset.pickScenario === item.id) checkbox.checked = input.checked;
      });
      updateExportCount();
      persist();
    });
    return input;
  }

  function updateExportCount() {
    select('#export-review').textContent = picked.size
      ? '导出 review.json（' + picked.size + ' 个场景）'
      : '导出 review.json';
  }

  function renderStimuli() {
    const root = select('#stimuli');
    const rows = element('div', 'stack');
    const testPoints = element('div', 'stack');
    const pointOptions = values(points.map((item) => item.id).concat(scenarios.map((item) => item.tp)));
    let term = '';
    let config = '';
    let filterStatus = '';
    let filterPoint = '';
    const pointField = picklist('测试点', [['', '全部'], ...pointOptions.map((id) => [id, id])], '', (value) => {
      filterPoint = value;
      refresh();
    });
    function refresh() {
      const filtered = scenarios.filter((item) =>
        (!config || config === item.config) && (!filterStatus || filterStatus === item.status) &&
        (!filterPoint || filterPoint === item.tp) &&
        match(term, item.id, item.tp, item.stimulus, item.reason, item.config)
      );
      pageList(rows, filtered, (items) => table(
        ['导出', '场景', '测试点', '配置', '激励', '状态 / 原因'], items,
        (item) => [pickScenario(item), pointLink(item.id), item.tp, item.config, item.stimulus,
          element('div', 'stack', status(item.status), item.reason || null)], '场景列表'), '激励场景');
    }
    pageList(testPoints, points, (items) => table(
      ['测试点', '功能 / 类别', '风险', '目标', '期望', '源码'], items,
      (item) => [
        button(item.id, () => {
          filterPoint = item.id;
          pointField.querySelector('select').value = item.id;
          refresh();
          root.querySelector('.toolbar').scrollIntoView({ block: 'nearest' });
        }, 'text-button mono'),
        [item.feature, item.category].filter(Boolean).join(' / '), item.risk, item.target, item.expected, source(item.source)
      ], '测试点列表'), '测试点');
    root.replaceChildren(
      heading('激励与测试点', '按配置、状态和测试点筛选场景。勾选所需场景后可随复核结果一起导出。'),
      section('场景',
        element('div', 'toolbar', search('查找场景', '场景编号、激励或原因', (value) => { term = value; refresh(); }),
          picklist('配置', [['', '全部'], ...values(scenarios.map((item) => item.config)).map((value) => [value, value])], '',
            (value) => { config = value; refresh(); }),
          picklist('状态', [['', '全部'], ...values(scenarios.map((item) => item.status)).map((value) => [value, statusNames[value] || value])], '',
            (value) => { filterStatus = value; refresh(); }),
          pointField), rows),
      section('测试点', testPoints)
    );
    refresh();
  }

  function showTimeline(id, compare = '', target = '') {
    if (!scenarioById.has(id)) return;
    selectedScenario = id;
    comparison = scenarioById.has(compare) ? compare : null;
    const steps = list(scenarioById.get(id).steps);
    stepIndex = Math.max(0, steps.findIndex((step) => text(step.cycle) === text(target)));
    signalPage = 0;
    renderTimeline();
    go('timeline');
  }

  function compatibleComparisons(item) {
    const seen = new Map();
    function remember(id, caption) {
      if (id !== item.id && scenarioById.has(id) && !seen.has(id)) seen.set(id, caption + ' · ' + id);
    }
    remember(item.compare, '正常对照');
    for (const finding of fixes) {
      if (finding.scenario === item.id) remember(finding.fix.scenario, '修复后推演');
      if (finding.fix.scenario === item.id) remember(finding.scenario, '修复前');
    }
    remember(comparison, '场景对照');
    return seen;
  }

  function valueAt(step, side, signal) {
    const signals = step && step[side];
    return signals && Object.hasOwn(signals, signal) ? text(signals[signal]) : '';
  }

  function logic(value) {
    if (/^(0|1'b0)$/i.test(value)) return 'low';
    if (/^(1|1'b1)$/i.test(value)) return 'high';
    return '';
  }

  function stepFacts(step, title) {
    if (!step) return section(title, empty('当前周期没有记录。'));
    return section(title,
      facts([
        ['周期', visible(step.cycle)], ['实例', instanceLink(step.instance)],
        ['源码', source(step.source)], ['命中分支', step.branch],
        ['期望', step.expected], ['观察', step.observed]
      ]),
      step.code ? element('pre', '', element('code', '', step.code)) : null
    );
  }

  function renderTimeline() {
    const root = select('#timeline');
    const item = scenarioById.get(selectedScenario);
    if (!item) {
      root.replaceChildren(heading('信号时间轴'), section('逐拍观察', empty('没有场景可供查看。')));
      return;
    }
    const steps = list(item.steps);
    const choices = compatibleComparisons(item);
    const reference = scenarioById.get(comparison === null ? item.compare : comparison);
    const referenceByCycle = new Map();
    const referenceByInstance = new Map();
    for (const step of list(reference && reference.steps)) {
      const cycle = text(step.cycle);
      if (!referenceByCycle.has(cycle)) referenceByCycle.set(cycle, step);
      referenceByInstance.set(JSON.stringify([cycle, step.instance]), step);
    }
    const matrix = element('div', 'stack');
    const details = element('div', reference ? 'split' : '');
    const cycleNav = element('div', 'toolbar');
    const shownScenarios = scenarios.map((entry) => [entry.id, entry.id + (entry.tp ? ' · ' + entry.tp : '')]);
    const stepsPerPage = 9;
    const signalsPerPage = 20;
    const previousCycle = button('上一拍', () => changeStep(stepIndex - 1), 'button small');
    const nextCycle = button('下一拍', () => changeStep(stepIndex + 1), 'button small');
    const currentCycle = element('span', 'mono');
    currentCycle.setAttribute('aria-live', 'polite');
    cycleNav.append(previousCycle, currentCycle, nextCycle);

    function referenceAt(step) {
      if (!step || !reference) return null;
      const cycle = text(step.cycle);
      return referenceByInstance.get(JSON.stringify([cycle, step.instance]))
        || referenceByCycle.get(cycle)
        || null;
    }

    function drawDetails() {
      const step = steps[stepIndex];
      previousCycle.disabled = stepIndex <= 0;
      nextCycle.disabled = stepIndex >= steps.length - 1;
      currentCycle.textContent = step ? '第 ' + (stepIndex + 1) + ' / ' + steps.length + ' 拍' : '';
      details.replaceChildren(stepFacts(step, '当前周期证据'),
        ...(reference ? [stepFacts(referenceAt(step), '对照周期 · ' + reference.id)] : []));
    }

    function changeStep(next) {
      const priorPage = Math.floor(stepIndex / stepsPerPage);
      stepIndex = Math.max(0, Math.min(steps.length - 1, next));
      if (priorPage !== Math.floor(stepIndex / stepsPerPage)) {
        signalPage = 0;
        drawMatrix();
      } else {
        matrix.querySelectorAll('[data-step]').forEach((node) => {
          const selected = Number(node.dataset.step) === stepIndex;
          node.classList.toggle('selected', selected);
          node.firstElementChild.setAttribute('aria-pressed', String(selected));
        });
      }
      drawDetails();
    }

    function matrixCell(tag, index, content, label, extra = '') {
      const control = button('', () => changeStep(index), 'signal-value');
      control.setAttribute('aria-label', label);
      control.setAttribute('aria-pressed', String(index === stepIndex));
      control.append(content);
      const cell = element(tag, (index === stepIndex ? 'selected ' : '') + extra, control);
      cell.dataset.step = index;
      if (tag === 'th') cell.scope = 'col';
      return cell;
    }

    function drawMatrix() {
      const first = Math.floor(stepIndex / stepsPerPage) * stepsPerPage;
      const page = steps.slice(first, first + stepsPerPage);
      const pageReferences = page.map(referenceAt);
      const signals = values(page.flatMap((step) => [...Object.keys(step.pre || {}), ...Object.keys(step.post || {})]));
      signalPage = Math.max(0, Math.min(signalPage, Math.ceil(signals.length / signalsPerPage) - 1));
      const signalFirst = signalPage * signalsPerPage;
      const signalLast = Math.min(signalFirst + signalsPerPage, signals.length);
      const axis = element('th', 'signal-label', '信号 / 周期');
      axis.scope = 'col';
      const header = element('tr', '', axis, page.map((step, index) =>
        matrixCell('th', first + index, '周期 ' + visible(step.cycle), '查看周期 ' + visible(step.cycle))
      ));
      const rows = signals.slice(signalFirst, signalLast).map((signal) => {
        const rowLabel = element('th', 'signal-label', signal);
        rowLabel.scope = 'row';
        const cells = page.map((step, index) => {
          const pre = valueAt(step, 'pre', signal);
          const post = valueAt(step, 'post', signal);
          const shown = phase === 'pre' ? pre : post;
          const changed = pre && post && pre !== post;
          const result = phase === 'both' && pre !== post ? visible(pre) + ' → ' + visible(post) : visible(shown);
          const prior = index > 0 ? page[index - 1] : steps[first - 1];
          const priorValue = prior ? valueAt(prior, phase === 'pre' ? 'pre' : 'post', signal) : '';
          const level = logic(shown);
          const mark = level ? element('span', 'wave ' + level + (logic(priorValue) && priorValue !== shown ? ' transition-wave' : '')) : null;
          if (mark) mark.setAttribute('aria-hidden', 'true');
          const ref = pageReferences[index];
          const refValue = ref ? valueAt(ref, phase === 'pre' ? 'pre' : 'post', signal) : '';
          const refPre = ref && phase === 'both' ? valueAt(ref, 'pre', signal) : '';
          const differs = ref && (refValue !== shown || (phase === 'both' && refPre !== pre));
          let referenceDisplay = null;
          if (differs) {
            const refText = phase === 'both' && refPre !== refValue
              ? visible(refPre) + ' → ' + visible(refValue) : visible(refValue);
            referenceDisplay = element('small', 'reference-value', '对照 ' + refText);
          }
          const label = signal + ' 周期 ' + visible(step.cycle) + ' ' + result +
            (referenceDisplay ? ' ' + referenceDisplay.textContent : '');
          return matrixCell('td', first + index, element('span', '', result, mark, referenceDisplay), label, changed ? 'transition' : '');
        });
        return element('tr', '', rowLabel, cells);
      });
      const scrolling = element('div', 'scroll', element('table', 'matrix',
        element('thead', '', header), element('tbody', '', rows)));
      scrolling.tabIndex = 0;
      scrolling.setAttribute('role', 'region');
      scrolling.setAttribute('aria-label', '逐拍信号表');
      const tail = [
        first > 0 ? button('前 ' + stepsPerPage + ' 拍', () => changeStep(first - 1), 'button small') : null,
        element('span', 'mono', (first + 1) + '–' + (first + page.length) + ' / ' + steps.length + ' 拍'),
        first + page.length < steps.length ? button('后 ' + stepsPerPage + ' 拍', () => changeStep(first + page.length), 'button small') : null,
        signalFirst > 0 ? button('上一组信号', () => { signalPage -= 1; drawMatrix(); }, 'button small') : null,
        signals.length > signalsPerPage ? element('span', 'mono', (signalFirst + 1) + '–' + signalLast + ' / ' + signals.length + ' 信号') : null,
        signalLast < signals.length ? button('下一组信号', () => { signalPage += 1; drawMatrix(); }, 'button small') : null
      ];
      matrix.replaceChildren(scrolling, element('div', 'pager', tail));
    }

    const controls = element('div', 'toolbar',
      picklist('场景', shownScenarios, item.id, (id) => {
        const next = scenarioById.get(id);
        selectedScenario = id;
        comparison = next.compare || null;
        stepIndex = 0;
        signalPage = 0;
        renderTimeline();
        root.querySelector('select').focus();
      }),
      picklist('边沿', [['both', '沿前 → 沿后'], ['pre', '沿前'], ['post', '沿后']], phase, (value) => {
        phase = value;
        if (steps.length) drawMatrix();
      }),
      choices.size ? picklist('对照', [['', '关闭对照'], ...choices], reference ? reference.id : '', (value) => {
        comparison = value;
        renderTimeline();
        root.querySelectorAll('select')[2].focus();
      }) : null,
      element('label', 'checkbox-label', pickScenario(item), '随复核导出此场景')
    );
    root.replaceChildren(
      heading('信号时间轴', '选择周期以查看关联分支、源码、期望和值。'),
      section('场景', controls, facts([
        ['测试点', item.tp], ['配置', item.config], ['激励', item.stimulus],
        ['状态', status(item.status)], ['原因', item.reason]
      ])),
      section('逐拍信号', steps.length ? cycleNav : empty('此场景没有逐拍记录。'), matrix),
      steps.length ? details : null
    );
    if (steps.length) {
      drawMatrix();
      drawDetails();
    }
  }

  function renderMap() {
    const root = select('#map');
    const tree = element('div', 'stack');
    const links = element('div', 'stack');
    const agreements = element('div', 'stack');
    const detail = element('div', 'spotlight');
    const graphLinks = list(data.links);
    function choose(path) {
      selectedInstance = path;
      const item = instanceByPath.get(path);
      if (!item) return;
      detail.replaceChildren(section(item.path, facts([['模块', item.module], ['端口', item.ports], ['源码', source(item.source)]])));
    }
    function redraw(query = '') {
      const filtered = instances.filter((item) => match(query, item.path, item.module, item.ports, item.source));
      pageList(tree, filtered, (items) => table(['实例层级', '模块', '端口', '源码'], items, (item) => [
        button(item.path, () => choose(item.path), 'text-button mono'), item.module, item.ports, source(item.source)
      ], '实例层级'), '实例层级', Math.max(0, Math.floor(filtered.findIndex((item) => item.path === selectedInstance) / 12)));
    }
    pageList(links, graphLinks, (items) => table(['来源', '连接', '去向'], items,
      (item) => [instanceLink(item.from), item.label, instanceLink(item.to)], '模块连接'), '模块连接');
    pageList(agreements, contracts, (items) => table(['规格 ID', '规格约束', '来源'], items,
      (item) => [item.id, item.rule, source(item.source)], '规格契约'), '规格契约');
    root.replaceChildren(
      heading('设计地图', '定位实例、模块连线和规格约束。'),
      section('实例层级', element('div', 'toolbar', search('查找实例', '实例路径、模块或端口', redraw)), tree),
      detail,
      section('模块连接', links),
      section('规格契约', agreements)
    );
    choose(selectedInstance);
    redraw();
  }

  function renderFixes() {
    const root = select('#fixes');
    const body = element('div', 'stack');
    if (!fixes.length) {
      root.replaceChildren(heading('修复与影响'), section('修复建议', empty('没有修复建议。')));
      return;
    }
    const item = findingById.get(selectedFix);
    const current = item && item.fix ? item : fixes[0];
    const editor = picklist('缺陷', fixes.map((entry) => [entry.id, entry.id + ' · ' + visible(entry.title)]), current.id, (id) => {
      selectedFix = id;
      renderFixes();
      select('#fixes select').focus();
    });
    const patch = current.fix;
    const diff = element('pre', 'diff', text(patch.diff).split(/\r?\n/).map((line) => {
      const change = line.startsWith('+') && !line.startsWith('+++') ? 'add'
        : line.startsWith('-') && !line.startsWith('---') ? 'remove' : 'context';
      return element('span', 'diff-' + change, line);
    }));
    diff.tabIndex = 0;
    diff.setAttribute('aria-label', '修复差异');
    pageList(body, list(patch.checks), (items) => table(['检查目标', '影响或结果'], items,
      (entry) => [entry.target, entry.result], '修复影响检查'), '修复影响检查');
    root.replaceChildren(
      heading('修复与影响', '核对建议变更、影响检查和修复前后推演。'),
      section('修复建议',
        element('div', 'toolbar', editor),
        facts([['建议依据', patch.rationale], ['原始影响', current.impact], ['源码', source(current.source)]]),
        patch.diff ? diff : empty(patch.blocked || '没有可显示的 diff。'),
        element('div', 'actions',
          button('返回缺陷详情', () => openFinding(current.id)),
          scenarioById.has(patch.scenario) && scenarioById.has(current.scenario)
            ? button('对照原始与修复后推演', () => showTimeline(current.scenario, patch.scenario, current.failure || current.first))
            : scenarioById.has(patch.scenario) ? button('查看修复后推演', () => showTimeline(patch.scenario)) : null)),
      section('影响检查', body)
    );
  }

  function renderGaps() {
    const gaps = element('div', 'stack');
    const branches = element('div', 'stack');
    let branchFilter = '';
    function refresh() {
      const records = list(data.branches).filter((item) => !branchFilter || item.status === branchFilter);
      pageList(branches, records, (items) => table(['分支', '源码', '条件', '状态', '关联场景'], items,
        (item) => [item.id, source(item.source), item.condition, status(item.status), pointLink(item.scenario)], '分支与覆盖'), '分支与覆盖');
    }
    pageList(gaps, list(data.gaps), (items) => table(['续查目标', '缺口原因', '下一步'], items,
      (item) => [item.target, item.reason, item.next], '续查缺口'), '续查缺口');
    select('#gaps').replaceChildren(
      heading('缺口与续查', '查看受阻原因、分支覆盖情况与续查建议。'),
      section('续查清单', gaps),
      section('分支与覆盖',
        element('div', 'toolbar', picklist('分支状态', [['', '全部'], ['hit', '已命中'], ['open', '待覆盖'], ['blocked', '受阻']], '',
          (value) => { branchFilter = value; refresh(); })),
        branches)
    );
    refresh();
  }

  select('#run-meta').append(...[['顶层', data.top], ['配置', data.config], ['模式', data.mode]]
    .filter(([, value]) => value)
    .map(([label, value]) => badge(label + ' · ' + value)));
  select('#finding-count').textContent = text(findingsA.length + findingsB.length);
  select('#export-review').addEventListener('click', exportReview);
  updateExportCount();
  renderOverview();
  renderFindings();
  renderStimuli();
  renderTimeline();
  renderMap();
  renderFixes();
  renderGaps();
  window.addEventListener('hashchange', () => navigateFromHash());
  window.addEventListener('popstate', () => navigateFromHash());
  navigateFromHash(false);
})();
