(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const PAGE_SIZE = 24;
  const SEARCH_DELAY_MS = 600;
  const SEARCH_CACHE_MS = 30 * 60 * 1000;
  const FAVORITES_KEY = 'trending-zh:pages:favorites:v1';
  const SEARCH_CACHE_KEY = 'trending-zh:pages:github-search:v1';
  const params = new URLSearchParams(location.search);
  const state = {
    catalog: null, trending: null, errors: [],
    view: params.get('view') === 'trending' ? 'trending' : 'catalog',
    query: params.get('q') || '', type: '', source: '', field: '', subcategory: '',
    savedOnly: false, period: ['daily', 'weekly', 'monthly'].includes(params.get('since')) ? params.get('since') : 'daily',
    visibleLimit: PAGE_SIZE, favorites: readFavorites(),
    global: { query: '', loading: false, data: null, error: '', stale: false },
    globalTimer: null, globalController: null, globalRequestId: 0
  };
  const ui = {
    search: $('searchInput'), scope: $('searchScope'), statItems: $('statItems'), statSources: $('statSources'),
    statFields: $('statFields'), snapshotStatus: $('snapshotStatus'), snapshotTime: $('snapshotTime'),
    stamp: document.querySelector('.overview-stamp'), reload: $('reloadData'),
    catalogView: $('catalogView'), trendingView: $('trendingView'),
    catalogTab: $('catalogTab'), trendingTab: $('trendingTab'),
    catalogTabCount: $('catalogTabCount'), trendingTabCount: $('trendingTabCount'),
    typeFilters: $('typeFilters'), source: $('sourceFilter'), savedOnly: $('savedOnly'),
    savedCount: $('savedCount'), fieldFilters: $('fieldFilters'), subFilters: $('subFilters'),
    subTitle: $('subTitle'), subHint: $('subHint'), catalogCount: $('catalogCount'),
    clearFilters: $('clearFilters'), activeFilters: $('activeFilters'),
    catalogCards: $('catalogCards'), catalogEmpty: $('catalogEmpty'),
    emptyClear: $('emptyClear'), showMore: $('showMore'), moreCount: $('moreCount'),
    periodFilters: $('periodFilters'), trendingStatus: $('trendingStatus'),
    trendingCards: $('trendingCards'), trendingEmpty: $('trendingEmpty'),
    sourceCards: $('sourceCards'), githubSearchLink: $('githubSearchLink'),
    globalSection: $('globalSearchSection'), globalSourceLink: $('globalSourceLink'),
    globalStatus: $('globalSearchStatus'), globalCount: $('globalSearchCount'), globalCards: $('globalCards')
  };
  const collator = new Intl.Collator('zh-CN');

  function node(tag, className, text) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text !== undefined) result.textContent = String(text);
    return result;
  }
  function plain(value, fallback = '') {
    return value === undefined || value === null || value === '' ? fallback : String(value);
  }
  function list(value) {
    return Array.isArray(value) ? value.map((part) => plain(part).trim()).filter(Boolean) : [];
  }
  function validUrl(value, githubOnly = false) {
    try {
      const url = new URL(String(value || ''));
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return '';
      if (githubOnly && (url.protocol !== 'https:' || url.hostname !== 'github.com')) return '';
      return url.href;
    } catch (_) { return ''; }
  }
  function link(text, url, className = '', githubOnly = false) {
    const href = validUrl(url, githubOnly);
    if (!href) return node('span', className, text);
    const a = node('a', className, text);
    a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
    return a;
  }
  function number(value) {
    return Number.isFinite(Number(value)) ? new Intl.NumberFormat('zh-CN').format(Number(value)) : '—';
  }
  function date(value) {
    const d = value ? new Date(value) : null;
    if (!d || Number.isNaN(d.getTime())) return '时间未记录';
    return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(d) + '（北京时间）';
  }
  function old(value) {
    const t = Date.parse(value || '');
    return !Number.isFinite(t) || Date.now() - t > 48 * 60 * 60 * 1000;
  }
  function readFavorites() {
    try {
      const value = JSON.parse(localStorage.getItem(FAVORITES_KEY) || '[]');
      return new Set(Array.isArray(value) ? value.filter((entry) => typeof entry === 'string') : []);
    } catch (_) { return new Set(); }
  }
  function saveFavorites() {
    try { localStorage.setItem(FAVORITES_KEY, JSON.stringify([...state.favorites])); } catch (_) { /* Browsing still works. */ }
  }
  function itemKey(item) { return plain(item.id) || validUrl(item.url) || plain(item.title); }
  function sourcesOf(item) {
    return Array.isArray(item.sources) ? item.sources.filter((entry) => entry && typeof entry === 'object') : [];
  }
  function pathsOf(item) {
    if (Array.isArray(item.taxonomyPaths)) return item.taxonomyPaths.filter((path) => path && path.field).map((path) => ({ field: plain(path.field), subcategory: plain(path.subcategory) }));
    const fields = list(item.fields);
    const subs = list(item.subcategories);
    return fields.flatMap((field) => (subs.length ? subs : ['']).map((subcategory) => ({ field, subcategory })));
  }
  function fieldsOf(item) { return [...new Set([...list(item.fields), ...pathsOf(item).map((path) => path.field)])]; }
  function searchBlob(item) {
    return [item.title, item.descriptionZh, item.descriptionOriginal, item.type,
      ...fieldsOf(item), ...list(item.subcategories), ...sourcesOf(item).flatMap((source) => [source.name, source.categoryOriginal, source.categoryZh])]
      .map((part) => plain(part).toLocaleLowerCase()).join(' ');
  }
  function queryMatches(item, query) {
    if (!query) return true;
    return query.toLocaleLowerCase().split(/\s+/).filter(Boolean).every((part) => searchBlob(item).includes(part));
  }
  function relevance(item, query) {
    if (!query) return 0;
    const q = query.toLocaleLowerCase();
    const title = plain(item.title).toLocaleLowerCase();
    const category = [...list(item.subcategories), ...sourcesOf(item).flatMap((source) => [source.categoryZh, source.categoryOriginal])]
      .map((value) => plain(value).toLocaleLowerCase()).join(' ');
    const zh = plain(item.descriptionZh).toLocaleLowerCase();
    const original = plain(item.descriptionOriginal).toLocaleLowerCase();
    return (title.startsWith(q) ? 30 : title.includes(q) ? 24 : 0) +
      (category.includes(q) ? 12 : 0) + (zh.includes(q) ? 6 : 0) + (original.includes(q) ? 2 : 0);
  }
  function baseCatalog() {
    const items = Array.isArray(state.catalog?.items) ? state.catalog.items : [];
    return items.filter((item) => item && typeof item === 'object' &&
      queryMatches(item, state.query.trim()) &&
      (!state.type || plain(item.type) === state.type) &&
      (!state.source || sourcesOf(item).some((source) => source.id === state.source)) &&
      (!state.savedOnly || state.favorites.has(itemKey(item))));
  }
  function filteredCatalog(base) {
    const items = base.filter((item) => (!state.field || fieldsOf(item).includes(state.field)) &&
      (!state.subcategory || pathsOf(item).some((path) => path.field === state.field && path.subcategory === state.subcategory)));
    if (state.query.trim()) items.sort((a, b) => relevance(b, state.query.trim()) - relevance(a, state.query.trim()) || collator.compare(plain(a.title), plain(b.title)));
    return items;
  }
  function trendSnapshot() {
    const data = state.trending || {};
    return data.periods?.[state.period] || data.snapshots?.[state.period] || data[state.period] ||
      (state.period === 'daily' && Array.isArray(data.items) ? data : null);
  }
  function trendItems() {
    const snapshot = trendSnapshot();
    const items = Array.isArray(snapshot?.items) ? snapshot.items : [];
    const q = state.query.trim().toLocaleLowerCase();
    return items.filter((item) => !q || [item.name, item.descriptionZh, item.description, item.language]
      .some((part) => plain(part).toLocaleLowerCase().includes(q)));
  }
  function githubSearchUrl(query) {
    const url = new URL('https://github.com/search');
    if (query) url.searchParams.set('q', query);
    url.searchParams.set('type', 'repositories');
    return url.href;
  }
  function updateUrl() {
    const url = new URL(location.href);
    if (state.query.trim()) url.searchParams.set('q', state.query.trim()); else url.searchParams.delete('q');
    if (state.view === 'trending') url.searchParams.set('view', 'trending'); else url.searchParams.delete('view');
    if (state.period !== 'daily') url.searchParams.set('since', state.period); else url.searchParams.delete('since');
    history.replaceState(null, '', url);
  }
  function button(label, count, active, className, action) {
    const result = node('button', className + (active ? ' is-active' : ''));
    result.type = 'button'; result.setAttribute('aria-pressed', String(active));
    result.append(node('span', '', label));
    if (count !== null && count !== undefined) result.append(node('b', '', number(count)));
    result.addEventListener('click', action);
    return result;
  }
  function renderOverview() {
    const catalogItems = Array.isArray(state.catalog?.items) ? state.catalog.items : [];
    const sources = Array.isArray(state.catalog?.sources) ? state.catalog.sources : [];
    ui.statItems.textContent = state.catalog ? number(catalogItems.length) : '—';
    ui.statSources.textContent = state.catalog ? number(sources.length) : '—';
    ui.statFields.textContent = state.catalog ? number(new Set(catalogItems.flatMap((item) => fieldsOf(item))).size) : '—';
    const times = sources.map((source) => source.fetchedAt).filter(Boolean);
    const freshest = times.length ? times.sort((a, b) => Date.parse(b) - Date.parse(a))[0] : state.catalog?.generatedAt;
    const hasOldSource = sources.some((source) => ['stale','unavailable','partial'].includes(source.status) || old(source.fetchedAt));
    ui.stamp.classList.toggle('is-error', !state.catalog);
    ui.stamp.classList.toggle('is-old', Boolean(state.catalog) && (old(freshest) || hasOldSource || state.errors.length > 0));
    ui.snapshotStatus.textContent = !state.catalog ? '资源快照不可用' :
      state.errors.length ? '更新检查失败，显示已读数据' :
        old(freshest) ? '当前为旧快照' : hasOldSource ? '部分来源为旧快照' : '已读取公开快照';
    ui.snapshotTime.textContent = state.catalog ? '最近抓取 ' + date(freshest) : (state.errors[0] || '请稍后重试');
  }
  function renderView() {
    const catalogActive = state.view === 'catalog';
    ui.catalogView.hidden = !catalogActive; ui.trendingView.hidden = catalogActive;
    for (const tab of [ui.catalogTab, ui.trendingTab]) {
      const active = tab.dataset.view === state.view;
      tab.classList.toggle('is-active', active);
      tab.setAttribute('aria-selected', String(active));
    }
    document.querySelectorAll('.top-nav [data-view]').forEach((item) => {
      const active = item.dataset.view === state.view;
      item.classList.toggle('is-active', active);
      if (active) item.setAttribute('aria-current', 'page'); else item.removeAttribute('aria-current');
    });
    ui.scope.textContent = catalogActive
      ? '搜索范围：本站已收录目录。下方同时查询 GitHub 全站公开仓库。'
      : '搜索范围：当前周期的 GitHub 热榜。下方另查 GitHub 全站公开仓库，结果无热榜名次。';
    const catalogItems = Array.isArray(state.catalog?.items) ? state.catalog.items : [];
    const matches = catalogItems.filter((item) => queryMatches(item, state.query.trim())).length;
    ui.catalogTabCount.textContent = number(matches);
    ui.trendingTabCount.textContent = number(trendItems().length);
    updateUrl();
  }
  function renderTypeAndSource() {
    const items = Array.isArray(state.catalog?.items) ? state.catalog.items : [];
    const types = [...new Set(items.map((item) => plain(item.type)).filter(Boolean))].sort(collator.compare);
    const fragment = document.createDocumentFragment();
    fragment.append(button('全部类型', null, !state.type, 'type-chip', () => { state.type = ''; changed(); }));
    for (const type of types) fragment.append(button(type, null, state.type === type, 'type-chip', () => { state.type = type; changed(); }));
    ui.typeFilters.replaceChildren(fragment);
    const sourceValue = state.source;
    ui.source.replaceChildren();
    const defaultOption = node('option', '', '全部来源'); defaultOption.value = ''; ui.source.append(defaultOption);
    for (const source of (state.catalog?.sources || [])) {
      const option = node('option', '', plain(source.name, source.id)); option.value = source.id; ui.source.append(option);
    }
    ui.source.value = sourceValue;
    ui.savedCount.textContent = number(state.favorites.size);
    ui.savedOnly.checked = state.savedOnly;
  }
  function renderTaxonomy(base) {
    const fieldCounts = new Map();
    for (const item of base) for (const field of fieldsOf(item)) fieldCounts.set(field, (fieldCounts.get(field) || 0) + 1);
    const allFields = [...new Set((state.catalog?.items || []).flatMap((item) => fieldsOf(item)))];
    allFields.sort((a, b) => (fieldCounts.get(b) || 0) - (fieldCounts.get(a) || 0) || collator.compare(a, b));
    const fragment = document.createDocumentFragment();
    fragment.append(button('全部领域', base.length, !state.field, 'field-chip', () => { state.field = ''; state.subcategory = ''; changed(); }));
    for (const field of allFields) fragment.append(button(field, fieldCounts.get(field) || 0, state.field === field, 'field-chip', () => { state.field = field; state.subcategory = ''; changed(); }));
    ui.fieldFilters.replaceChildren(fragment);
    ui.subTitle.textContent = state.field ? state.field + ' · 细分类别' : '细分类别';
    ui.subHint.textContent = state.field ? '使用原站子类继续缩小范围' : '选择领域后查看';
    const subFragment = document.createDocumentFragment();
    if (state.field) {
      const fieldItems = base.filter((item) => fieldsOf(item).includes(state.field));
      const counts = new Map();
      for (const item of fieldItems) {
        const subs = new Set(pathsOf(item).filter((path) => path.field === state.field).map((path) => path.subcategory).filter(Boolean));
        for (const sub of subs) counts.set(sub, (counts.get(sub) || 0) + 1);
      }
      const names = [...counts.keys()].sort((a, b) => (counts.get(b) || 0) - (counts.get(a) || 0) || collator.compare(a, b));
      if (names.length) subFragment.append(button('全部子类', fieldItems.length, !state.subcategory, 'sub-chip', () => { state.subcategory = ''; changed(); }));
      for (const sub of names) subFragment.append(button(sub, counts.get(sub), state.subcategory === sub, 'sub-chip', () => { state.subcategory = sub; changed(); }));
      if (!names.length) ui.subHint.textContent = '当前条件下无独立子类';
    }
    ui.subFilters.replaceChildren(subFragment);
  }
  function renderActiveFilters() {
    const entries = [
      [state.query && '关键词：' + state.query, () => { state.query = ''; ui.search.value = ''; scheduleGlobal(); }],
      [state.type && '类型：' + state.type, () => { state.type = ''; }],
      [state.source && '来源：' + plain(ui.source.selectedOptions[0]?.textContent, state.source), () => { state.source = ''; }],
      [state.field && '领域：' + state.field, () => { state.field = ''; state.subcategory = ''; }],
      [state.subcategory && '子类：' + state.subcategory, () => { state.subcategory = ''; }],
      [state.savedOnly && '只看收藏', () => { state.savedOnly = false; }]
    ];
    const fragment = document.createDocumentFragment();
    for (const [label, clear] of entries) if (label) {
      const chip = node('button', 'active-chip', label + ' ×'); chip.type = 'button';
      chip.setAttribute('aria-label', '移除筛选：' + label);
      chip.addEventListener('click', () => { clear(); changed(); });
      fragment.append(chip);
    }
    ui.activeFilters.replaceChildren(fragment);
    ui.clearFilters.hidden = !ui.activeFilters.childNodes.length;
  }
  function saveButton(item) {
    const key = itemKey(item);
    const isSaved = state.favorites.has(key);
    const result = node('button', 'save-button' + (isSaved ? ' is-saved' : ''), isSaved ? '★' : '☆');
    result.type = 'button'; result.title = isSaved ? '取消收藏' : '收藏资源';
    result.setAttribute('aria-pressed', String(isSaved));
    result.setAttribute('aria-label', (isSaved ? '取消收藏 ' : '收藏 ') + plain(item.title, '资源'));
    result.addEventListener('click', () => {
      if (state.favorites.has(key)) state.favorites.delete(key); else state.favorites.add(key);
      saveFavorites(); changed(false);
    });
    return result;
  }
  function resourceCard(item) {
    const card = node('article', 'resource-card');
    const top = node('div', 'card-top');
    const left = node('div');
    const type = plain(item.type, '资源');
    left.append(node('span', 'card-type' + (type === '模型' ? ' is-model' : type === 'AI工具' ? ' is-tool' : ''), type));
    const heading = node('h4'); heading.append(link(plain(item.title, '未命名资源'), item.url)); left.append(heading);
    top.append(left, saveButton(item)); card.append(top);
    const zh = plain(item.descriptionZh).trim();
    const original = plain(item.descriptionOriginal).trim();
    if (zh) card.append(node('p', 'card-zh', zh));
    else card.append(node('p', 'card-pending', original ? '中文简介待补全，请核对原文。' : '来源未提供简介。'));
    if (item.translationStatus === '机器翻译，需核对') card.append(node('span', 'translation-note', '机器翻译 · 请核对原文'));
    if (item.translationStatus === 'AI译文，已对照原文') card.append(node('span', 'translation-note is-reviewed', 'AI 译文 · 已对照原文'));
    if (original && original !== zh) card.append(node('p', 'card-original', '原文 · ' + original));
    const taxonomy = node('div', 'card-taxonomy');
    const seen = new Set();
    for (const path of pathsOf(item)) {
      const label = path.field + (path.subcategory && path.subcategory !== path.field ? ' / ' + path.subcategory : '');
      if (!seen.has(label)) taxonomy.append(node('span', '', label));
      seen.add(label);
    }
    if (taxonomy.childNodes.length) card.append(taxonomy);
    const meta = node('div', 'card-meta');
    const sources = sourcesOf(item);
    meta.append(node('span', '', '来源'));
    for (const source of sources.slice(0, 2)) meta.append(link(plain(source.name, source.id) + ' ↗', source.url || item.url));
    if (sources.length > 2) meta.append(node('span', '', '等 ' + sources.length + ' 处'));
    meta.append(node('span', '', (old(item.fetchedAt) ? '旧快照 · ' : '抓取 ') + date(item.fetchedAt)));
    card.append(meta);
    return card;
  }
  function renderCatalog() {
    const base = baseCatalog();
    renderTaxonomy(base);
    renderActiveFilters();
    const items = filteredCatalog(base);
    ui.catalogCount.textContent = '显示 ' + number(items.length) + ' / 收录 ' + number(state.catalog?.items?.length || 0);
    const fragment = document.createDocumentFragment();
    for (const item of items.slice(0, state.visibleLimit)) fragment.append(resourceCard(item));
    ui.catalogCards.replaceChildren(fragment);
    ui.catalogEmpty.hidden = items.length > 0;
    const remaining = Math.max(0, items.length - state.visibleLimit);
    ui.showMore.hidden = !remaining;
    ui.moreCount.textContent = number(remaining);
  }
  function trendCard(item) {
    const card = node('article', 'trend-card');
    card.append(node('div', 'trend-rank', plain(item.rank, '—')));
    const body = node('div');
    const heading = node('h4'); heading.append(link(plain(item.name, '未命名仓库'), item.url, '', true)); body.append(heading);
    const zh = plain(item.descriptionZh).trim();
    const original = plain(item.description).trim();
    body.append(node('p', zh ? 'card-zh' : 'card-pending', zh || (original ? '中文简介待补全，请核对原文。' : '仓库未填写简介。')));
    if (item.translationStatus === '机器翻译，需核对') body.append(node('span', 'translation-note', '机器翻译 · 请核对原文'));
    if (item.translationStatus === 'AI译文，已对照原文') body.append(node('span', 'translation-note is-reviewed', 'AI 译文 · 已对照原文'));
    if (original && original !== zh) body.append(node('p', 'card-original', '原文 · ' + original));
    const meta = node('div', 'card-meta');
    if (item.language) meta.append(node('span', '', item.language));
    meta.append(node('span', '', '★ ' + number(item.stars)));
    meta.append(node('span', '', '⑂ ' + number(item.forks)));
    if (item.periodStars != null) meta.append(node('span', '', '本期新增 ★ ' + number(item.periodStars)));
    body.append(meta); card.append(body);
    return card;
  }
  function renderTrending() {
    const periodNames = { daily: '今日', weekly: '本周', monthly: '本月' };
    const fragment = document.createDocumentFragment();
    for (const period of Object.keys(periodNames)) fragment.append(button(periodNames[period], null, state.period === period, 'period-chip', () => { state.period = period; renderTrending(); renderView(); }));
    ui.periodFilters.replaceChildren(fragment);
    const snapshot = trendSnapshot();
    const items = trendItems();
    const source = snapshot?.sourceUrl || 'https://github.com/trending?since=' + state.period;
    const status = snapshot
      ? (old(snapshot.fetchedAt) ? '旧快照 · ' : '已发布快照 · ') + date(snapshot.fetchedAt) + ' · ' + number(snapshot.items?.length || 0) + ' 条原榜项目'
      : '这个周期的榜单快照尚未发布。';
    ui.trendingStatus.classList.toggle('is-old', !snapshot || old(snapshot.fetchedAt));
    ui.trendingStatus.replaceChildren(document.createTextNode(status + ' · '));
    ui.trendingStatus.append(link('打开对应 GitHub 原榜 ↗', source, '', true));
    const cards = document.createDocumentFragment();
    for (const item of items) cards.append(trendCard(item));
    ui.trendingCards.replaceChildren(cards);
    ui.trendingEmpty.hidden = items.length > 0 || !state.query.trim();
    ui.trendingTabCount.textContent = number(items.length);
  }
  function coverageText(coverage) {
    if (typeof coverage === 'string') return coverage.trim().startsWith("{'scope':")
      ? '旧快照的覆盖详情格式不完整；请到原站核对。' : coverage;
    if (!coverage || typeof coverage !== 'object') return '覆盖范围尚未记录。';
    return [coverage.scope, coverage.availableOnReadPages != null ? '可读取 ' + number(coverage.availableOnReadPages) + ' 条' : '',
      coverage.note, coverage.failures?.length ? '部分页面失败：' + coverage.failures.join('、') : ''].filter(Boolean).join(' · ');
  }
  function sourceState(source) {
    if (source.status === 'unavailable' || source.status === 'error') return ['暂不可用', 'is-error'];
    if (source.status === 'partial') return ['部分可用', 'is-old'];
    if (source.status === 'stale' || old(source.fetchedAt)) return ['旧快照', 'is-old'];
    return ['已读取', ''];
  }
  function renderSources() {
    const fragment = document.createDocumentFragment();
    const sources = Array.isArray(state.catalog?.sources) ? state.catalog.sources : [];
    for (const source of sources) {
      const card = node('article', 'source-card');
      const head = node('div', 'source-card-head');
      const heading = node('h3'); heading.append(link(plain(source.name, source.id), source.url)); head.append(heading);
      const [label, cls] = sourceState(source); head.append(node('span', 'source-state ' + cls, label)); card.append(head);
      const stats = node('div', 'source-card-stats');
      const itemStat = node('span'); itemStat.append(node('b', '', number(source.itemCount)), document.createTextNode('已收录条目'));
      const categoryStat = node('span'); categoryStat.append(node('b', '', number(source.categoryCount)), document.createTextNode('分类入口'));
      stats.append(itemStat, categoryStat); card.append(stats);
      card.append(node('p', '', coverageText(source.coverage)));
      card.append(node('p', '', '最近抓取：' + date(source.fetchedAt)));
      if (source.error) card.append(node('p', '', '当前问题：' + source.error));
      const categories = Array.isArray(source.categories) ? source.categories : [];
      if (categories.length) {
        const details = node('details');
        details.append(node('summary', '', '查看原站分类（' + number(categories.length) + '）'));
        const ul = node('ul');
        for (const category of categories) {
          const li = node('li'); li.append(link(plain(category.nameZh, '未命名分类'), category.url)); ul.append(li);
        }
        details.append(ul); card.append(details);
      }
      fragment.append(card);
    }
    if (!sources.length) fragment.append(node('p', 'card-pending', state.errors[0] || '来源快照暂不可用。'));
    ui.sourceCards.replaceChildren(fragment);
  }
  function renderGlobal() {
    const query = state.query.trim();
    ui.githubSearchLink.href = githubSearchUrl(query);
    ui.globalSection.hidden = !query;
    if (!query) return;
    const sourceUrl = githubSearchUrl(query);
    ui.githubSearchLink.href = sourceUrl;
    ui.globalSourceLink.href = sourceUrl;
    const current = state.global.query === query ? state.global : { loading: true, data: null, error: '' };
    const items = Array.isArray(current.data?.items) ? current.data.items : [];
    ui.globalCount.textContent = current.data ? '显示 ' + number(items.length) + ' / 匹配 ' + number(current.data.totalCount) : '—';
    ui.globalStatus.classList.toggle('is-error', Boolean(current.error));
    ui.globalStatus.textContent = current.loading ? '正在查询 GitHub 全站仓库…' :
      current.error ? current.error + (current.data ? ' · 当前显示缓存结果。' : ' · 可打开 GitHub 原搜索。') :
        current.data ? (current.stale ? '离线缓存 · ' : '') + '直接来自 GitHub 仓库搜索。更新于 ' + date(current.data.fetchedAt) :
          '等待关键词…';
    const fragment = document.createDocumentFragment();
    for (const item of items) {
      const card = node('article', 'global-card');
      const heading = node('h4'); heading.append(link(plain(item.name, '未命名仓库'), item.url, '', true)); card.append(heading);
      if (item.description) card.append(node('p', /[\u3400-\u9fff]/.test(item.description) ? 'card-zh' : 'card-original',
        /[\u3400-\u9fff]/.test(item.description) ? item.description : '原文 · ' + item.description));
      else card.append(node('p', 'card-pending', '仓库未填写简介。'));
      const meta = node('div', 'card-meta');
      if (item.language) meta.append(node('span', '', item.language));
      meta.append(node('span', '', '★ ' + number(item.stars)));
      if (item.updatedAt) meta.append(node('span', '', '更新于 ' + date(item.updatedAt)));
      card.append(meta); fragment.append(card);
    }
    ui.globalCards.replaceChildren(fragment);
  }
  function readSearchCache() {
    try {
      const value = JSON.parse(localStorage.getItem(SEARCH_CACHE_KEY) || '{}');
      return value && typeof value === 'object' ? value : {};
    } catch (_) { return {}; }
  }
  function saveSearchCache(query, data) {
    try {
      const cache = readSearchCache();
      cache[query.toLocaleLowerCase()] = { savedAt: Date.now(), data };
      const keys = Object.keys(cache).sort((a, b) => (cache[b]?.savedAt || 0) - (cache[a]?.savedAt || 0));
      for (const key of keys.slice(20)) delete cache[key];
      localStorage.setItem(SEARCH_CACHE_KEY, JSON.stringify(cache));
    } catch (_) { /* Search still works. */ }
  }
  function cachedSearch(query) {
    const record = readSearchCache()[query.toLocaleLowerCase()];
    return record && record.data && Array.isArray(record.data.items) ? record : null;
  }
  function scheduleGlobal() {
    clearTimeout(state.globalTimer);
    if (state.globalController) state.globalController.abort();
    const query = state.query.trim();
    state.global = { query, loading: Boolean(query), data: null, error: '', stale: false };
    renderGlobal();
    if (query && [...query].length >= 2) state.globalTimer = setTimeout(() => searchGlobal(query), SEARCH_DELAY_MS);
    else if (query) { state.global.loading = false; state.global.error = '输入至少 2 个字符再查 GitHub 全站'; renderGlobal(); }
  }
  async function searchGlobal(query) {
    const id = ++state.globalRequestId;
    const cached = cachedSearch(query);
    if (cached && Date.now() - cached.savedAt < SEARCH_CACHE_MS) {
      if (query === state.query.trim()) {
        state.global = { query, loading: false, data: cached.data, error: '', stale: false };
        renderGlobal();
      }
      return;
    }
    state.globalController = new AbortController();
    try {
      const url = new URL('https://api.github.com/search/repositories');
      url.searchParams.set('q', query);
      url.searchParams.set('per_page', '20');
      const response = await fetch(url, { headers: { Accept: 'application/vnd.github+json' }, signal: state.globalController.signal });
      if (!response.ok) throw new Error([403, 429].includes(response.status) ? 'GitHub 匿名搜索额度已用尽，请稍后重试' : 'GitHub 搜索返回 HTTP ' + response.status);
      const raw = await response.json();
      const data = {
        fetchedAt: new Date().toISOString(), totalCount: Number(raw.total_count) || 0,
        items: (Array.isArray(raw.items) ? raw.items : []).filter((repo) => validUrl(repo.html_url, true)).slice(0, 20).map((repo) => ({
          name: plain(repo.full_name), url: repo.html_url, description: plain(repo.description),
          stars: repo.stargazers_count, language: plain(repo.language), updatedAt: repo.updated_at
        }))
      };
      saveSearchCache(query, data);
      if (id === state.globalRequestId && query === state.query.trim()) state.global = { query, loading: false, data, error: '', stale: false };
    } catch (error) {
      if (error.name === 'AbortError' || id !== state.globalRequestId || query !== state.query.trim()) return;
      state.global = { query, loading: false, data: cached?.data || null,
        error: error instanceof TypeError ? '浏览器无法连接 GitHub API' : plain(error.message, 'GitHub 搜索失败'),
        stale: Boolean(cached?.data) };
    } finally {
      if (id === state.globalRequestId && query === state.query.trim()) {
        state.globalController = null;
        renderGlobal();
      }
    }
  }
  function changed(resetLimit = true) {
    if (resetLimit) state.visibleLimit = PAGE_SIZE;
    renderTypeAndSource();
    renderView();
    renderCatalog();
    renderTrending();
    renderGlobal();
  }
  async function load() {
    ui.reload.disabled = true;
    const paths = ['./data/catalog.json', './data/trending.json'];
    const results = await Promise.allSettled(paths.map(async (path) => {
      const response = await fetch(path + '?checked=' + Date.now(), { cache: 'no-store' });
      if (!response.ok) throw new Error(path + ' 返回 HTTP ' + response.status);
      return response.json();
    }));
    state.errors = [];
    if (results[0].status === 'fulfilled' && Array.isArray(results[0].value.items) && Array.isArray(results[0].value.sources)) state.catalog = results[0].value;
    else state.errors.push('资源目录读取失败');
    if (results[1].status === 'fulfilled') state.trending = results[1].value;
    else state.errors.push('GitHub 热榜快照读取失败');
    ui.reload.disabled = false;
    renderOverview();
    changed();
    renderSources();
    if (state.query.trim()) scheduleGlobal();
  }

  ui.search.value = state.query;
  ui.search.addEventListener('input', () => { state.query = ui.search.value; changed(); scheduleGlobal(); });
  ui.source.addEventListener('change', () => { state.source = ui.source.value; changed(); });
  ui.savedOnly.addEventListener('change', () => { state.savedOnly = ui.savedOnly.checked; changed(); });
  ui.clearFilters.addEventListener('click', () => { state.query = ''; state.type = ''; state.source = ''; state.field = ''; state.subcategory = ''; state.savedOnly = false; ui.search.value = ''; changed(); scheduleGlobal(); });
  ui.emptyClear.addEventListener('click', () => ui.clearFilters.click());
  ui.showMore.addEventListener('click', () => { state.visibleLimit += PAGE_SIZE; renderCatalog(); });
  ui.reload.addEventListener('click', load);
  $('headerSearch').addEventListener('click', () => {
    ui.search.focus({ preventScroll: true });
    ui.search.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
  for (const button of document.querySelectorAll('[data-view]')) button.addEventListener('click', () => { state.view = button.dataset.view; changed(false); });
  document.addEventListener('keydown', (event) => {
    if (event.key === '/' && !['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName)) { event.preventDefault(); ui.search.focus(); }
  });
  load();
})();
