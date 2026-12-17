const sessionToken = window.CPM_SESSION;
const appShell = document.querySelector("#app-shell");
const loginGate = document.querySelector("#login-gate");
const loginForm = document.querySelector("#login-form");
const loginUsername = document.querySelector("#login-username");
const loginPassword = document.querySelector("#login-password");
const loginSubmit = document.querySelector("#login-submit");
const loginError = document.querySelector("#login-error");
const loginLoading = document.querySelector("#login-loading");
const profileList = document.querySelector("#profiles");
const collectCookiesButton = document.querySelector("#collect-cookies-button");
const addBluelinkSelectedButton = document.querySelector("#add-bluelink-selected");
const collectRemainingButton = document.querySelector("#collect-remaining-button");
const reloadButton = document.querySelector("#reload-button");
const checkExtensionsButton = document.querySelector("#check-extensions-button");
const installExtensionButton = document.querySelector("#install-extension-button");
const selectAllToggle = document.querySelector("#select-all-toggle");
const profileSearchInput = document.querySelector("#profile-search");
const sortModeSelect = document.querySelector("#sort-mode");
const collectStopButton = document.querySelector("#collect-stop-button");
const collectSkipButton = document.querySelector("#collect-skip-button");
const filterExpiredBtn = document.querySelector("#filter-expired-btn");
const cookieTestButton = document.querySelector("#cookie-test-btn");
const profileFilterSubtoolbar = document.querySelector("#profile-filter-subtoolbar");
const profileShopNameFetched = document.querySelector("#profile-shop-name-fetched");
const profileShopNameMissing = document.querySelector("#profile-shop-name-missing");
const profileBluelinkExisting = document.querySelector("#profile-bluelink-existing");
const profileBluelinkMissing = document.querySelector("#profile-bluelink-missing");
const profileExtensionInstalled = document.querySelector("#profile-extension-installed");
const profileExtensionMissing = document.querySelector("#profile-extension-missing");
const cookieTestExpiredFilter = document.querySelector("#cookie-test-expired-filter");
const cookieTestExpiredOnly = document.querySelector("#cookie-test-expired-only");
const cookieTestHasChrome = document.querySelector("#cookie-test-has-chrome");
const cookieTestNoChrome = document.querySelector("#cookie-test-no-chrome");
const cookieTestSubtoolbar = document.querySelector("#cookie-test-subtoolbar");
const cookieTestControls = document.querySelector("#cookie-test-controls");
const cookieTestStopButton = document.querySelector("#cookie-test-stop");
const cookieTestRemainingButton = document.querySelector("#cookie-test-remaining");
const cookieTestRetryErrorsButton = document.querySelector("#cookie-test-retry-errors");
const cookieTestRestartButton = document.querySelector("#cookie-test-restart");
const autoSyncButton = document.querySelector("#auto-sync-toggle");
const collectModeSelect = document.querySelector("#collect-mode-select");
const COLLECT_BATCH_SIZE = 10;
const localStatePanel = document.querySelector("#local-state-panel");
const localStatePath = document.querySelector("#local-state-path");
const copyPathButton = document.querySelector("#copy-path-button");
const statusText = document.querySelector("#status-text");
const statusDot = document.querySelector("#status-dot");
const visibleShopCount = document.querySelector("#visible-shop-count");
const loadedLabel = document.querySelector("#loaded-label");
const bluelinkDot = document.querySelector("#bluelink-dot");
const bluelinkText = document.querySelector("#bluelink-text");
const bluelinkConnectButton = document.querySelector("#bluelink-connect");
const logoutButton = document.querySelector("#app-logout");
const appUser = document.querySelector("#app-user");
const toastRegion = document.querySelector("#toast-region");
const bluelinkSummaryModal = document.querySelector("#bluelink-summary-modal");
const bluelinkSummaryCount = document.querySelector("#bluelink-summary-count");
const bluelinkSummaryClose = document.querySelector("#bluelink-summary-close");
let bluelinkSummaryPreviousFocus = null;

const selected = new Set();
const expiredSelected = new Set();
const cookieTestSelected = new Set();
const syncedBluelinkShops = new Set();
const syncingBluelinkShops = new Set();
const autoSyncCookieVersions = new Map();
const bluelinkSyncErrors = new Map();
const addingBluelinkProfiles = new Set();
const addedBluelinkCookieVersions = new Map();
const existingBluelinkDirectories = new Set();
const missingBluelinkDirectories = new Set();
let addBluelinkProgress = null;
let bluelinkPresenceLoaded = false;
let bluelinkPresenceLoading = null;
let bluelinkPresenceGeneration = 0;
let autoSyncQueueRunning = false;
let autoSyncProcessed = 0;
let autoSyncTotal = 0;
let busy = false;
let lastRevision = -1;
let currentProfiles = [];
let collectionJob = null;
let activeOperation = "idle";
let sortMode = "name-asc";
let searchQuery = "";
let filterExpired = false;
let filterCookieTest = false;
let bluelinkExpiredShops = [];
let bluelinkExpiredMeta = null;
let expiredLoading = false;
let bluelinkPull = { running: false, processed: 0, total: 0, expired: 0, message: "", shops: [] };
let bluelinkCookieTest = { running: false, processed: 0, total: 0, valid: 0, invalid: 0, errors: 0, stopped: false, message: "", shops: [] };
let cookieTestShops = [];
let cookieTestLoading = false;
let cookieTestStopRequested = false;
let currentBluelinkState = "offline";
let appAuthenticated = false;
let autoSyncEnabled = true;
try {
  autoSyncEnabled = window.localStorage.getItem("cpmBluelinkAutoSync") !== "false";
} catch {
  // Keep the safe default when browser storage is unavailable.
}

function applyFilters(profiles) {
  let list = profiles;
  const showNamed = profileShopNameFetched.checked;
  const showUnnamed = profileShopNameMissing.checked;
  if (showNamed !== showUnnamed) {
    list = list.filter(profile => Boolean(String(profile.userName || "").trim()) === showNamed);
  }
  const showBluelinkExisting = profileBluelinkExisting.checked;
  const showBluelinkMissing = profileBluelinkMissing.checked;
  if (showBluelinkExisting || showBluelinkMissing) {
    list = bluelinkPresenceLoaded
      ? list.filter(profile => (
          (showBluelinkExisting && bluelinkShopAlreadyExists(profile))
          || (showBluelinkMissing && missingBluelinkDirectories.has(profile.directory)
            && !bluelinkShopAlreadyExists(profile))
        ))
      : [];
  }
  const showInstalled = profileExtensionInstalled.checked;
  const showMissing = profileExtensionMissing.checked;
  if (showInstalled || showMissing) {
    list = list.filter(profile => (
      (showInstalled && profile.extensionInstalled === true)
      || (showMissing && profile.extensionInstalled === false)
    ));
  }
  if (searchQuery) {
    list = list.filter(profile => [
      profile.name,
      profile.directory,
      profile.email,
      profile.userName,
      profile.userId
    ].some(value => String(value || "").toLocaleLowerCase("th").includes(searchQuery)));
  }
  return list;
}

function alreadyAddedToBluelink(profile) {
  return Boolean(profile)
    && addedBluelinkCookieVersions.has(profile.directory)
    && addedBluelinkCookieVersions.get(profile.directory) === profile.receivedAt;
}

function bluelinkShopAlreadyExists(profile) {
  return existingBluelinkDirectories.has(profile.directory) || alreadyAddedToBluelink(profile);
}

function bluelinkShopKey(profile) {
  return String(profile.userName || "").trim().replace(/^@+/, "").toLowerCase();
}

function selectedProfilesForBluelink() {
  const seenShops = new Set();
  return currentProfiles.filter(profile => {
    const shopKey = bluelinkShopKey(profile);
    if (!selected.has(profile.directory) || !shopKey || seenShops.has(shopKey)
        || !profile.hasCookie || !missingBluelinkDirectories.has(profile.directory)
        || bluelinkShopAlreadyExists(profile)) return false;
    seenShops.add(shopKey);
    return true;
  });
}

function updateVisibleShopCount(rows, getName) {
  const count = rows.reduce((total, row) => (
    String(getName(row) || "").trim() ? total + 1 : total
  ), 0);
  visibleShopCount.textContent = `ชื่อร้านบนหน้านี้ ${count.toLocaleString("th-TH")} ร้าน`;
  visibleShopCount.title = `พบชื่อร้านที่กำลังแสดงอยู่ ${count.toLocaleString("th-TH")} ร้าน`;
}

function profileNumberKey(directory) {
  if (directory === "Default") return [0, 0];
  const m = /^Profile\s+(\d+)$/.exec(directory);
  if (m) return [1, Number(m[1])];
  return [2, directory.toLowerCase()];
}

function sortProfiles(profiles) {
  const list = [...profiles];
  if (sortMode === "name-asc" || sortMode === "name-desc") {
    list.sort((a, b) => String(a.name).localeCompare(String(b.name), "th"));
    if (sortMode === "name-desc") list.reverse();
  } else {
    list.sort((a, b) => {
      const ka = profileNumberKey(a.directory);
      const kb = profileNumberKey(b.directory);
      return ka[0] - kb[0] || (ka[1] < kb[1] ? -1 : ka[1] > kb[1] ? 1 : 0);
    });
  }
  return list;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function receivedToday(timestamp) {
  if (!timestamp) return false;
  const received = new Date(timestamp * 1000);
  const now = new Date();
  return (
    received.getFullYear() === now.getFullYear() &&
    received.getMonth() === now.getMonth() &&
    received.getDate() === now.getDate()
  );
}

function formatTime(timestamp) {
  if (!timestamp) return "—";
  return new Intl.DateTimeFormat("th-TH", {
    hour: "2-digit", minute: "2-digit", second: "2-digit"
  }).format(new Date(timestamp * 1000));
}

function formatDateTime(timestamp) {
  if (!timestamp) return "—";
  return new Intl.DateTimeFormat("th-TH", {
    day: "2-digit", month: "2-digit", year: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit"
  }).format(new Date(timestamp * 1000));
}

function showToast(message, kind = "ok") {
  const toast = document.createElement("div");
  toast.className = `toast ${kind === "error" ? "error" : ""}`;
  toast.textContent = message;
  toastRegion.append(toast);
  setTimeout(() => toast.remove(), 2800);
}

function renderAppAuth(auth = {}) {
  const wasAuthenticated = appAuthenticated;
  appAuthenticated = Boolean(auth.authenticated);
  if (wasAuthenticated && !appAuthenticated) {
    addedBluelinkCookieVersions.clear();
    addingBluelinkProfiles.clear();
    existingBluelinkDirectories.clear();
    missingBluelinkDirectories.clear();
    bluelinkPresenceLoaded = false;
    bluelinkPresenceLoading = null;
    bluelinkPresenceGeneration += 1;
    addBluelinkProgress = null;
    selected.clear();
  }
  if (!wasAuthenticated && appAuthenticated) {
    queueMicrotask(() => loadBluelinkShopPresence({ showSummary: true }));
  }
  loginGate.hidden = appAuthenticated;
  logoutButton.hidden = !appAuthenticated;
  const username = auth.user?.username || auth.user?.name || "";
  appUser.hidden = !appAuthenticated || !username;
  appUser.textContent = username ? `user : ${username}` : "";
  appUser.title = appUser.textContent;
  appShell.setAttribute("aria-hidden", appAuthenticated ? "false" : "true");
  document.body.classList.toggle("auth-pending", !appAuthenticated);
  if (appAuthenticated) {
    loginError.hidden = true;
    loginPassword.value = "";
  } else {
    loginError.textContent = auth.message || "กรุณาเข้าสู่ระบบ";
    loginError.hidden = !auth.message || auth.message === "กรุณาเข้าสู่ระบบ";
    if (!loginUsername.value) loginUsername.focus();
  }
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("X-Session-Token", sessionToken);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  const payload = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  return payload;
}

function showBluelinkSummary(missingCount) {
  bluelinkSummaryCount.textContent = Number(missingCount || 0).toLocaleString("th-TH");
  bluelinkSummaryPreviousFocus = document.activeElement;
  bluelinkSummaryModal.hidden = false;
  bluelinkSummaryClose.focus();
}

function closeBluelinkSummary() {
  bluelinkSummaryModal.hidden = true;
  const previous = bluelinkSummaryPreviousFocus;
  if (previous?.isConnected && !previous.closest("[hidden]")) previous.focus();
  else reloadButton.focus();
  bluelinkSummaryPreviousFocus = null;
}

bluelinkSummaryClose.addEventListener("click", closeBluelinkSummary);

async function loadBluelinkShopPresence({ quiet = false, force = false, showSummary = false } = {}) {
  if (!appAuthenticated) return false;
  if (bluelinkPresenceLoading) {
    if (!force) return bluelinkPresenceLoading;
    await bluelinkPresenceLoading;
    if (!appAuthenticated) return false;
  }
  const generation = bluelinkPresenceGeneration;
  bluelinkPresenceLoaded = false;
  renderProfiles(currentProfiles);
  const request = (async () => {
    try {
      const result = await api("/api/bluelink/shops/presence");
      if (generation !== bluelinkPresenceGeneration || !appAuthenticated) return false;
      existingBluelinkDirectories.clear();
      missingBluelinkDirectories.clear();
      for (const directory of result.existingDirectories || []) {
        existingBluelinkDirectories.add(directory);
      }
      for (const directory of result.missingDirectories || []) {
        missingBluelinkDirectories.add(directory);
      }
      // A successful GET is authoritative: discard optimistic POST results so
      // deleted or missing shops become eligible to add again after reload.
      addedBluelinkCookieVersions.clear();
      addBluelinkProgress = null;
      bluelinkPresenceLoaded = true;
      if (showSummary) showBluelinkSummary(result.missingCount);
      return true;
    } catch (error) {
      if (generation === bluelinkPresenceGeneration && !quiet) {
        showToast(`ตรวจสอบร้านจาก Bluelink ไม่สำเร็จ: ${error.message}`, "error");
      }
      return false;
    } finally {
      if (generation === bluelinkPresenceGeneration) renderProfiles(currentProfiles);
    }
  })();
  bluelinkPresenceLoading = request;
  try {
    return await request;
  } finally {
    if (bluelinkPresenceLoading === request) bluelinkPresenceLoading = null;
  }
}

function setBusy(value) {
  busy = value;
  updateControls();
}

function updateControls() {
  const collecting = Boolean(collectionJob?.running);
  const paused = Boolean(collectionJob?.paused);
  const locked = busy || collecting || activeOperation !== "idle";
  const testingCookies = filterCookieTest
    && (cookieTestLoading || Boolean(bluelinkCookieTest?.running));
  // When paused, the collect button becomes the "resume" button, so keep it live.
  collectCookiesButton.disabled = testingCookies || (locked && !paused);
  collectCookiesButton.classList.toggle("running", collecting && !paused);
  collectStopButton.disabled = !collecting || busy;
  collectRemainingButton.disabled = filterCookieTest || locked;
  addBluelinkSelectedButton.disabled = locked || !bluelinkPresenceLoaded
    || selectedProfilesForBluelink().length === 0;
  profileBluelinkExisting.disabled = !bluelinkPresenceLoaded;
  profileBluelinkMissing.disabled = !bluelinkPresenceLoaded;
  reloadButton.disabled = locked;
  checkExtensionsButton.disabled = filterCookieTest || locked;
  installExtensionButton.disabled = locked;
  collectModeSelect.disabled = locked;
  document.querySelectorAll("[data-action='open'], [data-action='extensions']")
    .forEach(button => { button.disabled = locked; });
  document.querySelectorAll("[data-action='add-bluelink']").forEach(button => {
    const directory = decodeURIComponent(button.dataset.directory || "");
    const profile = currentProfiles.find(item => item.directory === directory);
    button.disabled = locked || !bluelinkPresenceLoaded || !profile?.hasCookie
      || !missingBluelinkDirectories.has(directory) || bluelinkShopAlreadyExists(profile);
  });
}

function updateSelectionLabels() {
  const expiredDirectories = filterExpired ? expiredPageDirectories() : [];
  const cookieTestDirectories = filterCookieTest ? cookieTestPageDirectories() : [];
  const activeSelection = filterCookieTest
    ? cookieTestSelected
    : filterExpired ? expiredSelected : selected;
  const count = activeSelection.size;
  const collecting = Boolean(collectionJob?.running);
  const paused = Boolean(collectionJob?.paused);
  if (!collecting) {
    const scope = filterCookieTest
      ? (count ? `เลือก ${count}` : `หน้านี้ ${cookieTestDirectories.length}`)
      : filterExpired
        ? (count ? `เลือก ${count}` : `หน้านี้ ${expiredDirectories.length}`)
        : (count ? `เลือก ${count}` : "ทั้งหมด");
    collectCookiesButton.innerHTML = `<span class="collect-icon" aria-hidden="true">↓</span> ดึง Cookies (${scope})`;
  } else if (paused) {
    collectCookiesButton.innerHTML = `<span class="collect-icon" aria-hidden="true">▶</span> ดึงคุกกี้ต่อ ${collectionJob.completed || 0}/${collectionJob.total || 0}`;
  } else {
    collectCookiesButton.innerHTML = `<span class="collect-icon" aria-hidden="true">…</span> กำลังดึง ${collectionJob.completed || 0}/${collectionJob.total || 0}`;
  }
  collectStopButton.hidden = !collecting;
  collectSkipButton.hidden = !(collecting && paused);
  const remainingDirectories = filterExpired && expiredSelected.size
    ? [...expiredSelected]
    : expiredDirectories;
  const expiredDirectorySet = new Set(remainingDirectories);
  const remaining = currentProfiles.filter(profile =>
    (!filterExpired || expiredDirectorySet.has(profile.directory))
    && !receivedToday(profile.receivedAt)
  ).length;
  collectRemainingButton.textContent = collecting
    ? "ดึง Cookies ที่เหลือ"
    : `ดึง Cookies ที่เหลือ (${remaining})`;
  checkExtensionsButton.textContent = count
    ? `เช็ค Extension (เลือก ${count})` : "เช็ค Extension (ทั้งหมด)";
  const selectionUniverse = filterCookieTest
    ? cookieTestDirectories
    : filterExpired ? expiredDirectories : currentProfiles.map(profile => profile.directory);
  const total = selectionUniverse.length;
  const allSelected = total > 0
    && selectionUniverse.every(directory => activeSelection.has(directory));
  selectAllToggle.textContent = allSelected ? "ยกเลิกทั้งหมด" : "เลือกทั้งหมด";
  selectAllToggle.disabled = total === 0 || collecting;
  autoSyncButton.hidden = !(filterExpired || filterCookieTest);
  addBluelinkSelectedButton.hidden = filterExpired || filterCookieTest;
  addBluelinkSelectedButton.textContent = !bluelinkPresenceLoaded
    ? (bluelinkPresenceLoading ? "กำลังตรวจร้านใน Bluelink…" : "รอตรวจร้านใน Bluelink")
    : addBluelinkProgress
    ? `เพิ่มสำเร็จ ${addBluelinkProgress.success}/${addBluelinkProgress.total} ร้าน`
    : `เพิ่มร้านไป Bluelink (เลือก ${selectedProfilesForBluelink().length})`;
  checkExtensionsButton.hidden = filterExpired || filterCookieTest;
  profileFilterSubtoolbar.hidden = filterExpired || filterCookieTest;
  cookieTestExpiredFilter.hidden = !filterCookieTest;
  cookieTestControls.hidden = !filterCookieTest;
  cookieTestSubtoolbar.hidden = !filterCookieTest;
  const cookieTestRunning = filterCookieTest
    && (cookieTestLoading || Boolean(bluelinkCookieTest.running));
  const cookieTestProcessed = Number(bluelinkCookieTest.processed || 0);
  const cookieTestTotal = Number(bluelinkCookieTest.total || 0);
  cookieTestStopButton.disabled = !cookieTestRunning || cookieTestStopRequested;
  cookieTestStopButton.textContent = cookieTestStopRequested ? "กำลังหยุด…" : "หยุด";
  cookieTestRemainingButton.disabled = cookieTestRunning
    || cookieTestTotal === 0
    || cookieTestProcessed >= cookieTestTotal;
  cookieTestRetryErrorsButton.hidden = !filterCookieTest || Number(bluelinkCookieTest.errors || 0) === 0;
  cookieTestRetryErrorsButton.disabled = cookieTestRunning;
  cookieTestRestartButton.disabled = cookieTestRunning;
  autoSyncButton.textContent = autoSyncQueueRunning
    ? `Sync อัตโนมัติ ${autoSyncProcessed}/${autoSyncTotal}`
    : `Sync อัตโนมัติ: ${autoSyncEnabled ? "เปิด" : "ปิด"}`;
  autoSyncButton.setAttribute("aria-pressed", String(autoSyncEnabled));
  autoSyncButton.classList.toggle("active", autoSyncEnabled);
  updateControls();
}

function renderStatus(data) {
  statusText.textContent = data.status || "พร้อมใช้งาน";
  statusDot.className = `status-dot status-${data.statusKind || "ok"}`;
  loadedLabel.textContent = `โหลดล่าสุด ${formatTime(data.loadedAt)}`;
}

function formatIsoDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("th-TH", {
    day: "2-digit", month: "2-digit", year: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit"
  }).format(date);
}

function renderBluelink(data = {}) {
  const state = ["online", "connecting", "offline"].includes(data.state)
    ? data.state
    : "offline";
  currentBluelinkState = state;
  bluelinkText.textContent = data.message || "Bluelink ออฟไลน์";
  bluelinkDot.className = `status-dot status-${state === "online" ? "ok" : state === "connecting" ? "busy" : "error"}`;
  bluelinkConnectButton.hidden = state !== "offline";
  const received = data.receivedAt ? `รับ Token ${formatDateTime(data.receivedAt)}` : "ยังไม่มี Token";
  const expires = data.expiresAt ? ` • หมดอายุ ${formatDateTime(data.expiresAt)}` : "";
  bluelinkText.title = `${received}${expires}`;
}

function statusInfo(profile) {
  // This is informational on normal profile cards; the expired page uses Bluelink only.
  if (profile.isOnline === false) return { key: "expired", label: "หมดอายุ" };
  if (!profile.hasCookie) return { key: "nodata", label: "ยังไม่มีข้อมูล" };
  if (profile.isOnline === true) return { key: "online", label: "ออนไลน์" };
  if (profile.checkMessage) return { key: "unverifiable", label: "ตรวจสอบไม่ได้" };
  return { key: "unchecked", label: "ยังไม่ได้ตรวจ" };
}

function filteredExpiredShops(source = bluelinkExpiredShops) {
  let rows = [...source];
  if (searchQuery) {
    rows = rows.filter(row => [
      row.shopName,
      row.shopeeUsername,
      row.profileName,
      row.profileDirectory,
      row.profileUserName
    ].some(value => String(value || "").toLocaleLowerCase("th").includes(searchQuery)));
  }
  rows.sort((a, b) => {
    if (sortMode === "number") return Number(a.id || 0) - Number(b.id || 0);
    const compared = String(a.shopName || "").localeCompare(String(b.shopName || ""), "th");
    return sortMode === "name-desc" ? -compared : compared;
  });
  return rows;
}

function expiredPageDirectories() {
  return [...new Set(bluelinkExpiredShops
    .filter(row => row.matched && row.profileDirectory)
    .map(row => row.profileDirectory))];
}

function expiredShopCardMarkup(row, index) {
  const encodedDirectory = encodeURIComponent(row.profileDirectory || "");
  const isSelected = row.matched && expiredSelected.has(row.profileDirectory);
  const syncSucceeded = syncedBluelinkShops.has(String(row.id));
  const syncRunning = syncingBluelinkShops.has(String(row.id));
  const syncError = bluelinkSyncErrors.get(String(row.id));
  const canSync = row.matched && row.hasCookie && !syncRunning && !expiredLoading;
  const matchLabel = row.matched
    ? `จับคู่แล้ว • ${row.profileName || row.profileDirectory}`
    : "ไม่พบ Profile เดียวกันใน Chrome Profile";
  const cookieLabel = row.matched
    ? (row.hasCookie
        ? syncSucceeded
          ? `Sync Cookie ล่าสุด ${formatDateTime(row.cookieReceivedAt)}`
          : `Cookie รับล่าสุด ${formatDateTime(row.cookieReceivedAt)} • ${syncRunning ? "กำลัง Sync อัตโนมัติ…" : syncError ? "Sync ไม่สำเร็จ • กด Sync Cookie อีกครั้ง" : "ต้อง Sync อัตโนมัติก่อน"}`
        : "Profile นี้ยังไม่มี Cookie")
    : `ชื่อช่อง ${row.shopeeUsername || "ไม่ระบุ"} ไม่ตรงกับ Profile ใน App`;
  return `
    <article class="profile-card bluelink-shop-card ${isSelected ? "selected" : ""}" data-directory="${escapeHtml(row.profileDirectory || "")}" data-selection-scope="expired">
      ${row.matched
        ? `<input class="profile-select" data-selection-scope="expired" type="checkbox" ${isSelected ? "checked" : ""} aria-label="เลือก ${escapeHtml(row.profileName || row.shopName)}">`
        : `<span class="profile-select-placeholder" aria-hidden="true"></span>`}
      <span class="profile-number">${index + 1}</span>
      <div class="profile-main">
        <div class="profile-name" title="${escapeHtml(row.shopName)}">${escapeHtml(row.shopName)}</div>
        <div class="profile-meta">Bluelink Shop ID ${escapeHtml(row.id)}</div>
      </div>
      <div class="channel-block">
        <div class="channel-name"><span>ช่อง </span><strong>${escapeHtml(row.shopeeUsername || "ไม่ระบุ")}</strong></div>
        <div class="channel-time">Sync ล่าสุด ${formatIsoDateTime(row.lastSyncAt)}</div>
      </div>
      <div class="status-block">
        <span class="badge ${syncSucceeded ? "badge-online" : "badge-expired"}">${syncSucceeded ? "ได้รับคุกกี้ใหม่แล้ว" : "คุกกี้หมดอายุ"}</span>
        <div class="checked-line ${row.matched ? "match-ok" : "match-missing"}">${escapeHtml(matchLabel)}</div>
        <div class="extension-state ${syncSucceeded ? "cookie-sync-success" : syncError ? "cookie-sync-error" : ""}"${syncError ? ` title="${escapeHtml(syncError)}"` : ""}>${escapeHtml(cookieLabel)}</div>
      </div>
      <div class="card-actions">
        <button class="card-button card-button-sync" data-action="sync-bluelink" data-shop-id="${escapeHtml(row.id)}" data-directory="${encodedDirectory}" ${canSync ? "" : "disabled"}>${syncRunning ? "กำลัง Sync…" : expiredLoading && row.matched ? "รอดึงข้อมูลครบ…" : "Sync Cookie"}</button>
        ${row.matched ? `<button class="card-button card-button-dark" data-action="open" data-directory="${encodedDirectory}">ดึง Cookie</button>` : ""}
      </div>
    </article>`;
}

function updateBluelinkCookieTimestamp(shopId, directory, syncedAt = "") {
  const profile = currentProfiles.find(item => item.directory === directory);
  for (const rows of [
    bluelinkExpiredShops,
    bluelinkPull.shops || [],
    cookieTestShops,
    bluelinkCookieTest.shops || []
  ]) {
    for (const row of rows) {
      if (String(row.id) !== String(shopId)) continue;
      if (profile?.receivedAt) {
        row.cookieReceivedAt = profile.receivedAt;
        row.hasCookie = true;
      }
      if (syncedAt) row.lastSyncAt = syncedAt;
    }
  }
}

async function syncBluelinkShop(shopId, directory) {
  const key = String(shopId);
  if (syncingBluelinkShops.has(key)) return;
  syncingBluelinkShops.add(key);
  bluelinkSyncErrors.delete(key);
  if (filterExpired) renderExpiredShopCards();
  if (filterCookieTest) renderCookieTestCards();
  try {
    let prepared = await api(`/api/bluelink/shops/${encodeURIComponent(key)}/sync`, {
      method: "POST",
      body: JSON.stringify({ directory })
    });
    let request = prepared.request || {};
    const sendSync = current => fetch(current.url, {
        method: "PUT",
        headers: {
          "Accept": "*/*",
          "Content-Type": "application/json",
          "Authorization": `Bearer ${current.apiToken}`
        },
        body: JSON.stringify({
          shopName: current.shopName,
          shopCookie: current.shopCookie
        })
      });
    let response = await sendSync(request);
    if (response.status === 401 || response.status === 403) {
      await api("/api/bluelink/token-expired", { method: "POST" });
      throw new Error("Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง");
    }
    const result = await response.json().catch(() => ({}));
    const responsePayload = result && typeof result === "object" ? result : {};
    if (!response.ok) {
      throw new Error(responsePayload.message || responsePayload.error || `Bluelink API ตอบกลับ HTTP ${response.status}`);
    }
    const responseShopCandidate = responsePayload.item
      || responsePayload.shop
      || responsePayload.data
      || responsePayload;
    const responseShop = responseShopCandidate && typeof responseShopCandidate === "object"
      ? responseShopCandidate
      : {};
    const syncedAt = responseShop.last_sync_at
      || responseShop.lastSyncAt
      || responseShop.updated_at
      || new Date().toISOString();
    syncedBluelinkShops.add(key);
    updateBluelinkCookieTimestamp(key, directory, syncedAt);
    return request.shopName;
  } catch (error) {
    bluelinkSyncErrors.set(key, error?.message || "Sync Cookie ไม่สำเร็จ");
    throw error;
  } finally {
    syncingBluelinkShops.delete(key);
    if (filterExpired) renderExpiredShopCards();
    if (filterCookieTest) renderCookieTestCards();
  }
}

async function createBluelinkShop(directory) {
  const prepare = () => api("/api/bluelink/shops/create", {
    method: "POST",
    body: JSON.stringify({ directory })
  });
  let request = (await prepare()).request || {};
  const send = current => fetch(current.url, {
    method: "POST",
    headers: {
      "Accept": "*/*",
      "Content-Type": "application/json",
      "Authorization": `Bearer ${current.apiToken}`
    },
    body: JSON.stringify({ shopName: current.shopName, shopCookie: current.shopCookie })
  });
  let response = await send(request);
  if (response.status === 401 || response.status === 403) {
    await api("/api/bluelink/token-expired", { method: "POST" });
    throw new Error("Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result?.status !== true) {
    throw new Error(result?.message || result?.error ||
      (response.ok ? "Bluelink ไม่ยืนยันการเพิ่มร้าน" : `Bluelink API ตอบกลับ HTTP ${response.status}`));
  }
  return request.cookieReceivedAt;
}

async function addProfilesToBluelink(profiles) {
  if (!profiles.length) {
    showToast("เลือกร้านที่มี Cookie บันทึกไว้ก่อน", "error");
    return;
  }
  if (busy || collectionJob?.running || activeOperation !== "idle") return;
  addBluelinkProgress = null;
  setBusy(true);
  const failures = [];
  try {
    // Recheck the complete remote list immediately before posting, because
    // another session may have added a shop since this page was opened.
    if (!await loadBluelinkShopPresence()) return;
    const seenShops = new Set();
    const eligible = profiles.filter(profile => {
      const shopKey = bluelinkShopKey(profile);
      if (!shopKey || seenShops.has(shopKey) || !profile.hasCookie
          || !missingBluelinkDirectories.has(profile.directory)
          || bluelinkShopAlreadyExists(profile)) return false;
      seenShops.add(shopKey);
      return true;
    });
    const skipped = profiles.length - eligible.length;
    if (!eligible.length) {
      showToast("ร้านที่เลือกมีใน Bluelink แล้ว หรือยังไม่มี Cookie บันทึกไว้", "error");
      return;
    }
    if (skipped) showToast(`ข้าม ${skipped} การ์ดที่ซ้ำ มีใน Bluelink แล้ว หรือยังไม่มีข้อมูลพร้อมส่ง`, "ok");
    addBluelinkProgress = { success: 0, total: eligible.length };
    renderProfiles(currentProfiles);
    for (const profile of eligible) {
      addingBluelinkProfiles.add(profile.directory);
      renderProfiles(currentProfiles);
      try {
        const receivedAt = await createBluelinkShop(profile.directory);
        const shopKey = bluelinkShopKey(profile);
        for (const matchingProfile of currentProfiles) {
          if (bluelinkShopKey(matchingProfile) !== shopKey) continue;
          existingBluelinkDirectories.add(matchingProfile.directory);
          missingBluelinkDirectories.delete(matchingProfile.directory);
          addedBluelinkCookieVersions.set(matchingProfile.directory,
            matchingProfile.directory === profile.directory ? receivedAt : matchingProfile.receivedAt);
        }
        addBluelinkProgress.success += 1;
      } catch (error) {
        failures.push(`${profile.name}: ${error.message}`);
      } finally {
        addingBluelinkProfiles.delete(profile.directory);
        renderProfiles(currentProfiles);
      }
    }
  } finally {
    setBusy(false);
    renderProfiles(currentProfiles);
  }
  if (!addBluelinkProgress) return;
  const summary = `เพิ่มสำเร็จ ${addBluelinkProgress.success}/${addBluelinkProgress.total} ร้าน`;
  showToast(failures.length ? `${summary} • ผิดพลาด ${failures.length} ร้าน` : summary,
    failures.length ? "error" : "ok");
  if (failures.length) showToast(failures[0], "error");
}

async function runAutomaticBluelinkSyncQueue() {
  const autoSyncViewOpen = filterExpired || filterCookieTest;
  const pageLoading = filterExpired
    ? expiredLoading
    : cookieTestLoading || Boolean(bluelinkCookieTest.running);
  const sourceRows = filterExpired ? bluelinkExpiredShops : cookieTestShops;
  if (!appAuthenticated || autoSyncQueueRunning || !autoSyncEnabled || !autoSyncViewOpen
      || pageLoading || currentBluelinkState !== "online" || !sourceRows.length) return;

  // Display filters must never prevent a freshly collected profile from
  // syncing. Build the queue only from cards whose profile received a newer
  // collection round. The Cookie text itself may be identical; receivedAt is
  // the version, so every collection replaces and syncs again.
  const rows = sourceRows.filter(row => {
    if (!row.matched || !row.profileDirectory) return false;
    const profile = currentProfiles.find(item => item.directory === row.profileDirectory);
    return Number(profile?.receivedAt || 0) > Number(row.cookieReceivedAt || 0);
  });
  rows.sort((a, b) => {
    if (sortMode === "number") return Number(a.id || 0) - Number(b.id || 0);
    const compared = String(a.shopName || "").localeCompare(String(b.shopName || ""), "th");
    return sortMode === "name-desc" ? -compared : compared;
  });
  if (!rows.length) return;
  autoSyncQueueRunning = true;
  autoSyncProcessed = 0;
  autoSyncTotal = rows.length;
  updateSelectionLabels();

  try {
    for (const row of rows) {
      if (!autoSyncEnabled || !(filterExpired || filterCookieTest)) break;
      if (!row.matched || !row.profileDirectory) {
        autoSyncProcessed += 1;
        updateSelectionLabels();
        continue;
      }
      const key = String(row.id);
      const profile = currentProfiles.find(item => item.directory === row.profileDirectory);
      const receivedAt = Number(profile?.receivedAt || row.cookieReceivedAt || 0);

      // All queued rows have a newly received collection round. Clear every
      // previous result before replacing the card's Cookie version.
      syncedBluelinkShops.delete(key);
      bluelinkSyncErrors.delete(key);
      updateBluelinkCookieTimestamp(key, row.profileDirectory);

      const hasCookie = Boolean(profile?.hasCookie || row.hasCookie);
      const version = receivedAt;
      if (!hasCookie || !version || syncedBluelinkShops.has(key)
          || autoSyncCookieVersions.get(key) === version) {
        autoSyncProcessed += 1;
        updateSelectionLabels();
        continue;
      }

      autoSyncCookieVersions.set(key, version);
      try {
        await syncBluelinkShop(key, row.profileDirectory);
      } catch {
        // Keep the error on this card and continue with the next card.
      }
      autoSyncProcessed += 1;
      updateSelectionLabels();
    }
  } finally {
    autoSyncQueueRunning = false;
    updateSelectionLabels();
    if (filterExpired) renderExpiredShopCards();
    if (filterCookieTest) renderCookieTestCards();
  }
}

function scheduleAutomaticBluelinkSync() {
  runAutomaticBluelinkSyncQueue().catch(() => {
    autoSyncQueueRunning = false;
    updateSelectionLabels();
  });
}

function renderExpiredShopCards() {
  updateSelectionLabels();
  if (expiredLoading) {
    const processed = Number(bluelinkPull.processed || 0);
    const total = Number(bluelinkPull.total || 0);
    const progress = total > 0
      ? `${processed} ช่อง`
      : currentBluelinkState === "connecting"
        ? "รอ Token จาก Bluelink…"
        : "กำลังเชื่อมต่อ API…";
    const percent = total > 0 ? Math.min(100, Math.round(processed / total * 100)) : 0;
    const rows = filteredExpiredShops(bluelinkPull.shops || []);
    updateVisibleShopCount(rows, row => row.shopName);
    const previousScroll = profileList.scrollTop;
    profileList.innerHTML = `
      <div class="empty-state bluelink-loading-state">
        <strong>${total > 0 ? `กำลังดึงข้อมูลจาก Bluelink ${progress}` : progress}</strong>
        <div class="bluelink-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${processed}">
          <span style="width:${percent}%"></span>
        </div>
        <small>พบคุกกี้หมดอายุแล้ว ${Number(bluelinkPull.expired || 0)} ร้าน</small>
      </div>
      ${rows.map(expiredShopCardMarkup).join("")}`;
    profileList.scrollTop = previousScroll;
    return;
  }
  const rows = filteredExpiredShops();
  updateVisibleShopCount(rows, row => row.shopName);
  if (!rows.length) {
    const suffix = searchQuery ? "ที่ตรงกับคำค้นหา" : "สำหรับวันที่เลือก";
    profileList.innerHTML = `<div class="empty-state">ไม่พบคุกกี้หมดอายุจาก Bluelink${suffix}<br><small>สถานะหน้านี้อ้างอิง commission_ymd จาก Bluelink เท่านั้น</small></div>`;
    return;
  }
  profileList.innerHTML = rows.map(expiredShopCardMarkup).join("");
}

async function ensureBluelinkOnline() {
  if (currentBluelinkState === "online") return;
  const data = await api("/api/profiles");
  renderAppAuth(data.appAuth);
  renderBluelink(data.bluelink);
  if (data.bluelink?.state === "online") return;
  if (!data.appAuth?.authenticated) {
    throw new Error(data.appAuth?.message || "กรุณาเข้าสู่ระบบ");
  }
  throw new Error("ไม่พบ Token ที่พร้อมใช้งาน กรุณาเข้าระบบอีกครั้ง");
}

async function loadExpiredShops() {
  expiredLoading = true;
  filterExpired = true;
  filterExpiredBtn.disabled = true;
  cookieTestButton.disabled = true;
  filterExpiredBtn.textContent = "กำลังดึงจาก Bluelink…";
  filterExpiredBtn.setAttribute("aria-pressed", "true");
  filterExpiredBtn.setAttribute("aria-label", "ปิดหน้าคุกกี้หมดอายุและกลับหน้ารวม");
  filterExpiredBtn.title = "กดเพื่อปิดหน้าคุกกี้หมดอายุและกลับหน้ารวม";
  filterExpiredBtn.classList.add("active");
  renderExpiredShopCards();
  const progressTimer = setInterval(() => refresh({ quiet: true }), 180);
  try {
    await ensureBluelinkOnline();
    const result = await api("/api/bluelink/commission-shops");
    bluelinkExpiredShops = result.shops || [];
    const availableDirectories = new Set(expiredPageDirectories());
    for (const directory of [...expiredSelected]) {
      if (!availableDirectories.has(directory)) expiredSelected.delete(directory);
    }
    bluelinkExpiredMeta = result;
    filterExpiredBtn.textContent = `คุกกี้หมดอายุ (${result.expiredCount || 0})`;
    showToast(`วันที่ ${result.date} • หมดอายุ ${result.expiredCount || 0} ร้าน • จับคู่ได้ ${result.matchedCount || 0} ร้าน`);
  } catch (error) {
    filterExpired = false;
    bluelinkExpiredShops = [];
    bluelinkExpiredMeta = null;
    filterExpiredBtn.textContent = "คุกกี้หมดอายุ";
    filterExpiredBtn.setAttribute("aria-pressed", "false");
    filterExpiredBtn.setAttribute("aria-label", "เปิดหน้าคุกกี้หมดอายุ");
    filterExpiredBtn.title = "เปิดหน้าคุกกี้หมดอายุ";
    filterExpiredBtn.classList.remove("active");
    showToast(error.message, "error");
  } finally {
    clearInterval(progressTimer);
    expiredLoading = false;
    filterExpiredBtn.disabled = false;
    cookieTestButton.disabled = false;
    renderProfiles(currentProfiles);
    await refresh({ quiet: true });
    scheduleAutomaticBluelinkSync();
  }
}

function filteredCookieTestShops(source = cookieTestShops) {
  let rows = [...source];
  if (cookieTestExpiredOnly.checked) rows = rows.filter(row => row.valid === false);
  const showWithChrome = cookieTestHasChrome.checked;
  const showWithoutChrome = cookieTestNoChrome.checked;
  if (showWithChrome || showWithoutChrome) {
    rows = rows.filter(row => (
      (showWithChrome && row.matched)
      || (showWithoutChrome && !row.matched)
    ));
  }
  if (searchQuery) {
    rows = rows.filter(row => [
      row.shopName,
      row.shopeeUsername,
      row.profileName,
      row.profileDirectory,
      row.cookieStatus
    ].some(value => String(value || "").toLocaleLowerCase("th").includes(searchQuery)));
  }
  rows.sort((a, b) => {
    if (sortMode === "number") return Number(a.id || 0) - Number(b.id || 0);
    const compared = String(a.shopName || "").localeCompare(String(b.shopName || ""), "th");
    return sortMode === "name-desc" ? -compared : compared;
  });
  return rows;
}

function cookieTestPageDirectories() {
  const state = bluelinkCookieTest || {};
  const source = state.running ? (state.shops || []) : cookieTestShops;
  return [...new Set(filteredCookieTestShops(source)
    .filter(row => row.matched && row.profileDirectory)
    .map(row => row.profileDirectory))];
}

function cookieTestCardMarkup(row, index) {
  const encodedDirectory = encodeURIComponent(row.profileDirectory || "");
  const key = String(row.id);
  const syncSucceeded = syncedBluelinkShops.has(key);
  const syncRunning = syncingBluelinkShops.has(key);
  const syncError = bluelinkSyncErrors.get(key);
  const isSelected = row.matched && cookieTestSelected.has(row.profileDirectory);
  const canSync = row.matched && row.hasCookie && !syncRunning && !cookieTestLoading;
  const status = row.valid === true
    ? { badge: "online", label: "Cookie ใช้งานได้" }
    : row.valid === false
      ? { badge: "expired", label: "Cookie ใช้งานไม่ได้" }
      : { badge: "unverifiable", label: "ตรวจสอบไม่สำเร็จ" };
  const matchLabel = row.matched
    ? `จับคู่แล้ว • ${row.profileName || row.profileDirectory}`
    : "ไม่พบ Profile เดียวกันใน Chrome Profile";
  const detail = syncSucceeded
    ? `Sync Cookie ล่าสุด ${formatIsoDateTime(row.lastSyncAt)}`
    : syncError
      ? `Sync ไม่สำเร็จ • ${syncError}`
      : row.error
        || [row.cookieStatus, row.shopeeMessage].filter(Boolean).join(" • ")
        || "ไม่มีรายละเอียดจาก Bluelink";
  return `
    <article class="profile-card bluelink-shop-card ${isSelected ? "selected" : ""}" data-directory="${escapeHtml(row.profileDirectory || "")}" data-selection-scope="cookie-test">
      ${row.matched
        ? `<input class="profile-select" data-selection-scope="cookie-test" type="checkbox" ${isSelected ? "checked" : ""} aria-label="เลือก ${escapeHtml(row.profileName || row.shopName)}">`
        : `<span class="profile-select-placeholder" aria-hidden="true"></span>`}
      <span class="profile-number">${index + 1}</span>
      <div class="profile-main">
        <div class="profile-name" title="${escapeHtml(row.shopName)}">${escapeHtml(row.shopName)}</div>
        <div class="profile-meta">Bluelink Shop ID ${escapeHtml(row.id)}</div>
      </div>
      <div class="channel-block">
        <div class="channel-name"><span>ช่อง </span><strong>${escapeHtml(row.shopeeUsername || "ไม่ระบุ")}</strong></div>
        <div class="channel-time">Sync ล่าสุด ${formatIsoDateTime(row.lastSyncAt)}</div>
      </div>
      <div class="status-block">
        <span class="badge badge-${status.badge}">${status.label}</span>
        <div class="checked-line ${row.matched ? "match-ok" : "match-missing"}">${escapeHtml(matchLabel)}</div>
        <div class="extension-state ${syncSucceeded || row.valid === true ? "cookie-sync-success" : row.valid === false || syncError ? "cookie-sync-error" : "extension-unknown"}" title="${escapeHtml(detail)}">${escapeHtml(detail)}</div>
      </div>
      <div class="card-actions">
        <button class="card-button card-button-sync" data-action="sync-bluelink" data-shop-id="${escapeHtml(row.id)}" data-directory="${encodedDirectory}" ${canSync ? "" : "disabled"}>${syncRunning ? "กำลัง Sync…" : "Sync Cookie"}</button>
        <button class="card-button" data-action="copy" data-directory="${encodedDirectory}" ${row.matched && row.hasCookie ? "" : "disabled"}>Copy Cookies</button>
        <button class="card-button" data-action="copy-bluelink" data-shop-id="${escapeHtml(row.id)}" title="คัดลอก Cookie ที่เก็บอยู่ใน Bluelink">Copy Bluelink Cookie</button>
        ${row.matched ? `<button class="card-button card-button-dark" data-action="open" data-directory="${encodedDirectory}">ดึง Cookie</button>` : ""}
      </div>
    </article>`;
}

function renderCookieTestCards() {
  updateSelectionLabels();
  const state = bluelinkCookieTest || {};
  const source = state.running ? (state.shops || []) : cookieTestShops;
  const rows = filteredCookieTestShops(source);
  updateVisibleShopCount(rows, row => row.shopName);
  const progress = `ทดสอบแล้ว ${Number(state.processed || 0)}/${Number(state.total || 0)} ร้าน`;
  const summary = `ใช้ได้ ${Number(state.valid || 0)} • ใช้ไม่ได้ ${Number(state.invalid || 0)} • ผิดพลาด ${Number(state.errors || 0)}`;
  if (cookieTestLoading || state.running) {
    const total = Number(state.total || 0);
    const processed = Number(state.processed || 0);
    const percent = total > 0 ? Math.min(100, Math.round(processed / total * 100)) : 0;
    profileList.innerHTML = `
      <div class="empty-state bluelink-loading-state">
        <strong>${total ? progress : "กำลังดึงร้านทั้งหมดจาก Bluelink…"}</strong>
        <div class="bluelink-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${processed}">
          <span style="width:${percent}%"></span>
        </div>
        <small>${summary}</small>
      </div>
      ${rows.map(cookieTestCardMarkup).join("")}`;
    return;
  }
  if (!rows.length) {
    profileList.innerHTML = `<div class="empty-state">ไม่พบผลทดสอบ Cookie${searchQuery ? "ที่ตรงกับคำค้นหา" : ""}</div>`;
    return;
  }
  profileList.innerHTML = `
    <div class="cookie-test-summary">${escapeHtml(summary)}</div>
    ${rows.map(cookieTestCardMarkup).join("")}`;
}

async function loadCookieTests(mode = "restart") {
  filterCookieTest = true;
  cookieTestLoading = true;
  cookieTestStopRequested = false;
  if (mode === "restart") {
    cookieTestSelected.clear();
    cookieTestShops = [];
    bluelinkCookieTest = {
      running: true, processed: 0, total: 0, valid: 0,
      invalid: 0, errors: 0, stopped: false, message: "", shops: []
    };
  }
  cookieTestButton.disabled = true;
  filterExpiredBtn.disabled = true;
  cookieTestButton.textContent = mode === "remaining" ? "กำลังดึงร้านที่เหลือ…" : mode === "errors" ? "กำลังดึงซ้ำร้านที่ผิดพลาด…" : "กำลังเช็ค Cookies ใน Bluelink…";
  cookieTestButton.setAttribute("aria-pressed", "true");
  cookieTestButton.setAttribute("aria-label", "ปิดหน้าเช็ค Cookies ใน Bluelink และกลับหน้ารวม");
  cookieTestButton.title = "กดเพื่อปิดหน้าเช็ค Cookies ใน Bluelink และกลับหน้ารวม";
  cookieTestButton.classList.add("active");
  renderCookieTestCards();
  const progressTimer = setInterval(() => refresh({ quiet: true }), 250);
  try {
    await ensureBluelinkOnline();
    const result = await api(`/api/bluelink/cookie-test?mode=${encodeURIComponent(mode)}`);
    cookieTestShops = result.shops || [];
    cookieTestButton.textContent = result.stopped
      ? `เช็ค Cookies ใน Bluelink (${result.processed || 0}/${result.total || 0})`
      : `เช็ค Cookies ใน Bluelink (${result.total || 0})`;
    showToast(result.stopped
      ? `หยุดแล้วที่ ${result.processed || 0}/${result.total || 0} ร้าน`
      : `ทดสอบครบ ${result.total || 0} ร้าน • ใช้ได้ ${result.validCount || 0} • ใช้ไม่ได้ ${result.invalidCount || 0} • ผิดพลาด ${result.errorCount || 0}`);
  } catch (error) {
    filterCookieTest = false;
    cookieTestShops = [];
    cookieTestButton.textContent = "เช็ค Cookies ใน Bluelink";
    cookieTestButton.setAttribute("aria-pressed", "false");
    cookieTestButton.setAttribute("aria-label", "เปิดหน้าเช็ค Cookies ใน Bluelink");
    cookieTestButton.title = "ตรวจสอบ Cookie ของร้านทั้งหมดจาก Bluelink";
    cookieTestButton.classList.remove("active");
    showToast(error.message, "error");
  } finally {
    clearInterval(progressTimer);
    cookieTestLoading = false;
    cookieTestStopRequested = false;
    cookieTestButton.disabled = false;
    filterExpiredBtn.disabled = false;
    renderProfiles(currentProfiles);
    await refresh({ quiet: true });
    scheduleAutomaticBluelinkSync();
  }
}

function renderProfiles(profiles) {
  currentProfiles = profiles;
  if (filterCookieTest) {
    renderCookieTestCards();
    return;
  }
  if (filterExpired) {
    renderExpiredShopCards();
    return;
  }
  const available = new Set(profiles.map(profile => profile.directory));
  for (const directory of [...selected]) if (!available.has(directory)) selected.delete(directory);
  updateSelectionLabels();

  if (!profiles.length) {
    updateVisibleShopCount([], profile => profile.userName);
    profileList.innerHTML = '<div class="empty-state">ไม่พบโปรไฟล์ใน Local State — ตรวจสอบว่า Chrome ติดตั้งอยู่แล้วกดโหลดใหม่</div>';
    return;
  }

  profiles = sortProfiles(applyFilters(profiles));
  updateVisibleShopCount(profiles, profile => profile.userName);

  if (!profiles.length) {
    const waitingForBluelink = !bluelinkPresenceLoaded
      && profileBluelinkExisting.checked !== profileBluelinkMissing.checked;
    profileList.innerHTML = waitingForBluelink
      ? '<div class="empty-state">ยังตรวจสอบร้านจาก Bluelink ไม่สำเร็จ — กดโหลดใหม่เพื่อลองอีกครั้ง</div>'
      : '<div class="empty-state">ไม่พบโปรไฟล์ที่ตรงกับคำค้นหาหรือตัวกรอง</div>';
    return;
  }

  profileList.innerHTML = profiles.map((profile, index) => {
    const status = statusInfo(profile);
    const isSelected = selected.has(profile.directory);
    const locked = busy || Boolean(collectionJob?.running) || activeOperation !== "idle";
    const encoded = encodeURIComponent(profile.directory);
    const addingToBluelink = addingBluelinkProfiles.has(profile.directory);
    const addedToBluelink = alreadyAddedToBluelink(profile);
    const existsOnBluelink = existingBluelinkDirectories.has(profile.directory);
    const missingOnBluelink = missingBluelinkDirectories.has(profile.directory);
    const email = profile.email || "ไม่ได้ลงชื่อเข้าใช้ Google";
    const extensionState = profile.extensionInstallState === "managed"
      ? {
          key: "installed",
          label: "ติดตั้งจาก path ถาวร"
        }
      : profile.extensionInstallState === "other"
        ? { key: "other", label: "ติดตั้งจาก path ชั่วคราว" }
      : profile.extensionInstallState === "duplicate"
        ? { key: "installed", label: "ติดตั้งจาก path ถาวร" }
      : profile.extensionInstallState === "missing"
        ? { key: "missing", label: "ยังไม่ติดตั้ง" }
        : { key: "unknown", label: "ยังไม่ตรวจ path" };
    return `
      <article class="profile-card ${isSelected ? "selected" : ""}" data-directory="${escapeHtml(profile.directory)}">
        <input class="profile-select" type="checkbox" ${isSelected ? "checked" : ""} aria-label="เลือก ${escapeHtml(profile.name)}">
        <span class="profile-number">${index + 1}</span>
        <div class="profile-main">
          <div class="profile-name" title="${escapeHtml(profile.name)}">${escapeHtml(profile.name)}</div>
          <div class="profile-meta" title="${escapeHtml(`${profile.directory} • ${email}`)}">${escapeHtml(profile.directory)} • ${escapeHtml(email)}</div>
        </div>
        <div class="channel-block">
          <div class="channel-name"><span>ช่อง </span><strong>${escapeHtml(profile.userName || "ยังไม่ได้เชื่อมต่อ")}</strong></div>
          <div class="channel-time">รับล่าสุด ${formatDateTime(profile.receivedAt)}</div>
        </div>
        <div class="status-block">
          <span class="badge badge-${status.key}">${status.label}</span>
          <div class="checked-line">${profile.lastCheckedAt ? `ตรวจล่าสุด ${formatTime(profile.lastCheckedAt)}` : "ยังไม่เคยตรวจ"}</div>
          <div class="extension-state extension-${extensionState.key}">${extensionState.label}</div>
          ${profile.collection ? `<div class="collection-state collection-${escapeHtml(profile.collection.state)}" title="${escapeHtml(profile.collection.message)}">${escapeHtml(profile.collection.message)}</div>` : ""}
        </div>
        <div class="card-actions">
          <button class="card-button" data-action="copy" data-directory="${encoded}" ${profile.hasCookie ? "" : "disabled"}>Copy Cookies</button>
          <button class="card-button card-button-add-bluelink" data-action="add-bluelink" data-directory="${encoded}" ${profile.hasCookie && !locked && bluelinkPresenceLoaded && missingOnBluelink && !existsOnBluelink && !addedToBluelink ? "" : "disabled"}>${addingToBluelink ? "กำลังเพิ่ม…" : addedToBluelink ? "เพิ่มสำเร็จ 1/1 ร้าน" : existsOnBluelink ? "มีร้านใน Bluelink แล้ว" : !bluelinkPresenceLoaded ? "รอตรวจร้านใน Bluelink" : !profile.userName ? "ยังไม่มีชื่อร้าน" : "เพิ่มร้านไป Bluelink"}</button>
          <button class="card-button" data-action="extensions" data-directory="${encoded}" ${locked ? "disabled" : ""}>หน้า Extension</button>
          <button class="card-button card-button-dark" data-action="open" data-directory="${encoded}" ${locked ? "disabled" : ""}>ดึง Cookie</button>
        </div>
      </article>`;
  }).join("");
}

function render(data) {
  lastRevision = data.revision;
  collectionJob = data.cookieCollection || null;
  activeOperation = data.activeOperation || "idle";
  bluelinkPull = data.bluelinkPull || bluelinkPull;
  bluelinkCookieTest = data.bluelinkCookieTest || bluelinkCookieTest;
  localStatePath.textContent = data.localStatePath || data.localStateError || "ไม่พบ Local State";
  localStatePath.title = localStatePath.textContent;
  // Keep the Local State bar hidden; only surface it when reading fails.
  localStatePanel.hidden = !data.localStateError;
  localStatePanel.classList.toggle("error", Boolean(data.localStateError));
  copyPathButton.hidden = Boolean(data.localStateError);
  renderStatus(data);
  renderAppAuth(data.appAuth);
  renderBluelink(data.bluelink);
  renderProfiles(data.profiles || []);
  scheduleAutomaticBluelinkSync();
}

async function refresh({ quiet = false } = {}) {
  try {
    const data = await api("/api/profiles");
    renderBluelink(data.bluelink);
    if (data.revision !== lastRevision) render(data);
  } catch (error) {
    if (!quiet) showToast(error.message, "error");
  }
}

async function runAction(path, message) {
  setBusy(true);
  try {
    const result = await api(path, { method: "POST" });
    if (result.message) showToast(result.message);
    await refresh();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setBusy(false);
    renderProfiles(currentProfiles);
  }
}

profileList.addEventListener("change", event => {
  const checkbox = event.target.closest(".profile-select");
  if (!checkbox) return;
  const card = checkbox.closest(".profile-card");
  const directory = card.dataset.directory;
  const targetSelection = checkbox.dataset.selectionScope === "cookie-test"
    ? cookieTestSelected
    : checkbox.dataset.selectionScope === "expired" ? expiredSelected : selected;
  checkbox.checked ? targetSelection.add(directory) : targetSelection.delete(directory);
  if (targetSelection === selected) addBluelinkProgress = null;
  card.classList.toggle("selected", checkbox.checked);
  updateSelectionLabels();
});

profileList.addEventListener("click", async event => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  const directory = decodeURIComponent(button.dataset.directory || "");
  const encoded = encodeURIComponent(directory);
  if (action === "sync-bluelink") {
    try {
      const rawShopId = button.dataset.shopId || "";
      const shopName = await syncBluelinkShop(rawShopId, directory);
      showToast(`Sync Cookie ไปยัง ${shopName} สำเร็จ`);
    } catch (error) {
      showToast(error.message, "error");
      await refresh({ quiet: true });
    }
    return;
  }
  if (action === "copy-bluelink") {
    const rawShopId = button.dataset.shopId || "";
    return runAction(`/api/bluelink/shops/${encodeURIComponent(rawShopId)}/copy-cookie`);
  }
  if (action === "copy") return runAction(`/api/profiles/${encoded}/copy-cookie`);
  if (action === "add-bluelink") {
    const profile = currentProfiles.find(item => item.directory === directory);
    if (profile) await addProfilesToBluelink([profile]);
    return;
  }
  if (action === "open") return runAction(`/api/profiles/${encoded}/open`);
  if (action === "extensions") return runAction(`/api/profiles/${encoded}/extensions`);
});

reloadButton.addEventListener("click", async () => {
  reloadButton.textContent = "กำลังโหลด…";
  await runAction("/api/reload");
  if (appAuthenticated) await loadBluelinkShopPresence({ force: true, showSummary: true });
  reloadButton.textContent = "โหลดใหม่";
});

addBluelinkSelectedButton.addEventListener("click", () => {
  addProfilesToBluelink(selectedProfilesForBluelink());
});

selectAllToggle.addEventListener("click", () => {
  if (filterCookieTest) {
    const directories = cookieTestPageDirectories();
    const allSelected = directories.length > 0
      && directories.every(directory => cookieTestSelected.has(directory));
    for (const directory of directories) {
      allSelected ? cookieTestSelected.delete(directory) : cookieTestSelected.add(directory);
    }
    renderCookieTestCards();
    return;
  }
  if (filterExpired) {
    const directories = expiredPageDirectories();
    const allSelected = directories.length > 0
      && directories.every(directory => expiredSelected.has(directory));
    for (const directory of directories) {
      allSelected ? expiredSelected.delete(directory) : expiredSelected.add(directory);
    }
    renderExpiredShopCards();
    return;
  }
  const allSelected = currentProfiles.length > 0 && selected.size >= currentProfiles.length;
  if (allSelected) {
    selected.clear();
  } else {
    for (const profile of currentProfiles) selected.add(profile.directory);
  }
  addBluelinkProgress = null;
  renderProfiles(currentProfiles);
});

sortModeSelect.addEventListener("change", () => {
  sortMode = sortModeSelect.value;
  renderProfiles(currentProfiles);
});

profileSearchInput.addEventListener("input", () => {
  searchQuery = profileSearchInput.value.trim().toLocaleLowerCase("th");
  renderProfiles(currentProfiles);
});

filterExpiredBtn.addEventListener("click", async () => {
  if (filterExpired) {
    filterExpired = false;
    filterExpiredBtn.textContent = "คุกกี้หมดอายุ";
    filterExpiredBtn.setAttribute("aria-pressed", "false");
    filterExpiredBtn.setAttribute("aria-label", "เปิดหน้าคุกกี้หมดอายุ");
    filterExpiredBtn.title = "เปิดหน้าคุกกี้หมดอายุ";
    filterExpiredBtn.classList.remove("active");
    renderProfiles(currentProfiles);
    return;
  }
  if (filterCookieTest) {
    filterCookieTest = false;
    cookieTestButton.textContent = "เช็ค Cookies ใน Bluelink";
    cookieTestButton.setAttribute("aria-pressed", "false");
    cookieTestButton.setAttribute("aria-label", "เปิดหน้าเช็ค Cookies ใน Bluelink");
    cookieTestButton.title = "ตรวจสอบ Cookie ของร้านทั้งหมดจาก Bluelink";
    cookieTestButton.classList.remove("active");
  }
  await loadExpiredShops();
});

cookieTestButton.addEventListener("click", async () => {
  if (filterCookieTest) {
    filterCookieTest = false;
    cookieTestButton.textContent = "เช็ค Cookies ใน Bluelink";
    cookieTestButton.setAttribute("aria-pressed", "false");
    cookieTestButton.setAttribute("aria-label", "เปิดหน้าเช็ค Cookies ใน Bluelink");
    cookieTestButton.title = "ตรวจสอบ Cookie ของร้านทั้งหมดจาก Bluelink";
    cookieTestButton.classList.remove("active");
    renderProfiles(currentProfiles);
    return;
  }
  if (filterExpired) {
    filterExpired = false;
    filterExpiredBtn.textContent = "คุกกี้หมดอายุ";
    filterExpiredBtn.setAttribute("aria-pressed", "false");
    filterExpiredBtn.setAttribute("aria-label", "เปิดหน้าคุกกี้หมดอายุ");
    filterExpiredBtn.title = "เปิดหน้าคุกกี้หมดอายุ";
    filterExpiredBtn.classList.remove("active");
  }
  await loadCookieTests();
});

for (const checkbox of [
  cookieTestExpiredOnly,
  cookieTestHasChrome,
  cookieTestNoChrome
]) {
  checkbox.addEventListener("change", () => {
    if (filterCookieTest) {
      renderCookieTestCards();
      scheduleAutomaticBluelinkSync();
    }
  });
}

for (const checkbox of [
  profileShopNameFetched,
  profileShopNameMissing,
  profileBluelinkExisting,
  profileBluelinkMissing,
  profileExtensionInstalled,
  profileExtensionMissing
]) {
  checkbox.addEventListener("change", () => {
    if (!filterExpired && !filterCookieTest) renderProfiles(currentProfiles);
  });
}

cookieTestStopButton.addEventListener("click", async () => {
  cookieTestStopRequested = true;
  updateSelectionLabels();
  try {
    const result = await api("/api/bluelink/cookie-test/stop", { method: "POST" });
    showToast(result.message || "สั่งหยุดแล้ว");
    await refresh({ quiet: true });
  } catch (error) {
    showToast(error.message, "error");
  } finally { updateSelectionLabels(); }
});

cookieTestRemainingButton.addEventListener("click", () => loadCookieTests("remaining"));
cookieTestRetryErrorsButton.addEventListener("click", () => loadCookieTests("errors"));
cookieTestRestartButton.addEventListener("click", () => loadCookieTests("restart"));

autoSyncButton.addEventListener("click", () => {
  autoSyncEnabled = !autoSyncEnabled;
  try {
    window.localStorage.setItem("cpmBluelinkAutoSync", String(autoSyncEnabled));
  } catch {
    // The current session still keeps the selected value.
  }
  updateSelectionLabels();
  showToast(`Sync อัตโนมัติ${autoSyncEnabled ? "เปิดแล้ว" : "ปิดแล้ว"}`);
  if (autoSyncEnabled) {
    // Turning Auto Sync back on is also an explicit retry for cards that
    // failed during the previous pass.
    for (const key of bluelinkSyncErrors.keys()) autoSyncCookieVersions.delete(key);
    scheduleAutomaticBluelinkSync();
  }
});

function collectOptions() {
  const mode = collectModeSelect.value === "once" ? "once" : "batch";
  return { mode, batchSize: COLLECT_BATCH_SIZE };
}

collectCookiesButton.addEventListener("click", async () => {
  // While paused this button resumes the queue instead of starting a new one.
  if (collectionJob?.paused) {
    try {
      const result = await api("/api/profiles/collect-resume", { method: "POST" });
      showToast(result.message || "ดึง Cookies ต่อ");
      await refresh();
    } catch (error) { showToast(error.message, "error"); }
    return;
  }
  const directories = filterCookieTest
    ? (cookieTestSelected.size ? [...cookieTestSelected] : cookieTestPageDirectories())
    : filterExpired
      ? (expiredSelected.size ? [...expiredSelected] : expiredPageDirectories())
      : [...selected];
  if ((filterExpired || filterCookieTest) && directories.length === 0) {
    showToast("หน้านี้ยังไม่มีร้านที่จับคู่กับ Chrome Profile", "error");
    return;
  }
  setBusy(true);
  try {
    const result = await api("/api/profiles/collect-cookies", {
      method: "POST",
      body: JSON.stringify({ directories, ...collectOptions() })
    });
    showToast(result.message || "เริ่มดึง Cookies แล้ว");
    await refresh();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setBusy(false);
    updateSelectionLabels();
  }
});

collectStopButton.addEventListener("click", async () => {
  try {
    const result = await api("/api/profiles/collect-stop", { method: "POST" });
    showToast(result.message || "กำลังหยุด…");
    await refresh();
  } catch (error) { showToast(error.message, "error"); }
});

collectSkipButton.addEventListener("click", async () => {
  try {
    const result = await api("/api/profiles/collect-skip", { method: "POST" });
    showToast(result.message || "ข้ามไปคิวถัดไป");
    await refresh();
  } catch (error) { showToast(error.message, "error"); }
});


installExtensionButton.addEventListener("click", () => openInstallModal());

collectRemainingButton.addEventListener("click", async () => {
  let expiredRemaining = [];
  if (filterExpired) {
    const scope = expiredSelected.size ? [...expiredSelected] : expiredPageDirectories();
    const profileByDirectory = new Map(currentProfiles.map(profile => [profile.directory, profile]));
    expiredRemaining = scope.filter(directory => {
      const profile = profileByDirectory.get(directory);
      return profile && !receivedToday(profile.receivedAt);
    });
    if (!expiredRemaining.length) {
      showToast("ไม่มี Cookie ที่เหลือในรายการที่เลือกของหน้านี้");
      return;
    }
  }
  setBusy(true);
  try {
    const result = await api(filterExpired ? "/api/profiles/collect-cookies" : "/api/profiles/collect-remaining", {
      method: "POST",
      body: JSON.stringify(filterExpired
        ? { directories: expiredRemaining, ...collectOptions() }
        : collectOptions())
    });
    showToast(result.message || "เริ่มดึง Cookies ที่เหลือแล้ว");
    await refresh();
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setBusy(false);
    updateSelectionLabels();
  }
});

checkExtensionsButton.addEventListener("click", async () => {
  const directories = [...selected];
  setBusy(true);
  try {
    const result = await api("/api/profiles/check-extension", {
      method: "POST",
      body: JSON.stringify({ directories })
    });
    showToast(result.message || "ตรวจ Extension แล้ว");
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    setBusy(false);
    await refresh();
  }
});

copyPathButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(localStatePath.textContent);
    showToast("คัดลอก path แล้ว");
  } catch {
    showToast("คัดลอก path ไม่สำเร็จ", "error");
  }
});

refresh();
setInterval(() => refresh({ quiet: true }), 1200);
setInterval(() => {
  if (appAuthenticated && !filterExpired && !filterCookieTest && !busy) {
    loadBluelinkShopPresence({ quiet: true });
  }
}, 60000);

/* ---- Install Extension popup ---- */
const installModal = document.querySelector("#install-modal");
const installFolder = document.querySelector("#install-folder");
const installBrowse = document.querySelector("#install-browse");
const installScan = document.querySelector("#install-scan");
const installExtList = document.querySelector("#install-ext-list");
const installProfileList = document.querySelector("#install-profile-list");
const installCountLabel = document.querySelector("#install-count");
const installSkip = document.querySelector("#install-skip");
const installCloseChrome = document.querySelector("#install-close-chrome");
const installLog = document.querySelector("#install-log");
const installRun = document.querySelector("#install-run");
const installStop = document.querySelector("#install-stop");
const installClose = document.querySelector("#install-close");
const installUpdate = document.querySelector("#install-update");
const installUpdateStatus = document.querySelector("#install-update-status");

const installExtSelected = new Set();
const installProfSelected = new Set();
let installSpeed = 1;
const installSpeedButtons = document.querySelectorAll("#install-speed .install-seg-btn");
for (const button of installSpeedButtons) {
  button.addEventListener("click", () => {
    installSpeed = Number(button.dataset.speed) || 1;
    for (const other of installSpeedButtons) other.classList.toggle("active", other === button);
  });
}
let installTimer = null;
let installRevision = -1;
let installExtInit = false;

async function openInstallModal() {
  installModal.hidden = false;
  installRevision = -1;
  installExtInit = false;
  await pollInstall();
  if (installTimer) clearInterval(installTimer);
  installTimer = setInterval(pollInstall, 900);
}

function closeInstallModal() {
  installModal.hidden = true;
  if (installTimer) { clearInterval(installTimer); installTimer = null; }
}

async function pollInstall() {
  try {
    const data = await api("/api/install");
    if (data.revision !== installRevision) renderInstall(data);
  } catch (error) { /* keep polling */ }
}

function renderInstall(data) {
  installRevision = data.revision;
  if (document.activeElement !== installFolder) installFolder.value = data.folder || "";

  if (!installExtInit) {
    installExtSelected.clear();
    for (const ext of data.extensions) installExtSelected.add(ext.id);
    installExtInit = true;
  }
  installExtList.innerHTML = data.extensions.length
    ? data.extensions.map(ext => `
      <label class="install-ext-row">
        <input type="checkbox" data-ext="${escapeHtml(ext.id)}" ${installExtSelected.has(ext.id) ? "checked" : ""}>
        <span>${escapeHtml(ext.name)}</span>
        <span class="muted">v${escapeHtml(ext.version)}</span>
      </label>`).join("")
    : '<div class="install-empty">ยังไม่พบ Extension — เลือกโฟลเดอร์ที่มี manifest.json แล้วกดสแกน</div>';

  installProfileList.innerHTML = data.profiles.map(p => {
    const st = data.job?.running || p.status?.kind === "error" ? p.status : null;
    const detected = p.installState || (p.installed ? "managed" : "missing");
    const statusText = st
      ? st.text
      : detected === "managed"
        ? "ติดตั้งจาก path ถาวร"
        : detected === "duplicate"
          ? "ติดตั้งจาก path ถาวร"
        : detected === "other"
          ? "ติดตั้งจาก path ชั่วคราว"
          : "ยังไม่ติดตั้ง";
    const statusKind = st
      ? st.kind
      : detected === "managed"
        ? "ok"
        : detected === "duplicate" ? "ok" : detected === "other" ? "error" : "muted";
    return `
      <label class="install-prow">
        <input type="checkbox" data-dir="${escapeHtml(p.directory)}" ${installProfSelected.has(p.directory) ? "checked" : ""}>
        <span><span class="p-name">${escapeHtml(p.label)}</span><br><span class="p-dir">${escapeHtml(p.directory)}</span></span>
        <span class="install-pstatus ${statusKind}">${escapeHtml(statusText)}</span>
      </label>`;
  }).join("");

  installLog.textContent = (data.log || []).join("\n");
  installLog.scrollTop = installLog.scrollHeight;

  const running = Boolean(data.job && data.job.running);
  const externalOperation = data.activeOperation
    && !["idle", "installing_extension", "migrating_extension", "updating_extension"].includes(data.activeOperation);
  const updating = running && data.job.action === "update";
  const update = data.update || {};
  installRun.disabled = running || externalOperation;
  installStop.disabled = !running;
  installBrowse.disabled = running || externalOperation;
  installScan.disabled = running || externalOperation;
  installUpdate.disabled = running || externalOperation || (!update.available && !update.pendingReload);
  if (updating) {
    installUpdate.textContent = `กำลัง Reload ${(data.job && data.job.completed) || 0}/${(data.job && data.job.total) || 0}`;
  } else if (update.available) {
    installUpdate.textContent = `อัปเดตเป็น v${update.availableVersion}`;
  } else if (update.pendingReload) {
    installUpdate.textContent = `Reload v${update.currentVersion} (เหลือ ${update.pendingCount || 0})`;
  } else {
    installUpdate.textContent = "เป็นเวอร์ชันล่าสุดแล้ว";
  }
  installUpdateStatus.textContent = update.available
    ? `ปัจจุบัน v${update.currentVersion || "—"} • มี v${update.availableVersion}`
    : update.pendingReload
      ? `ไฟล์เป็น v${update.currentVersion || "—"} แล้ว • ยังเหลือ ${update.pendingCount || 0} โปรไฟล์ที่ต้อง Reload`
      : `เวอร์ชันปัจจุบัน v${update.currentVersion || "—"}`;
  updateInstallCount(running, data.job);
}

bluelinkConnectButton.addEventListener("click", () => {
  renderAppAuth({ authenticated: false, message: "กรุณาเข้าสู่ระบบใหม่" });
});
logoutButton.addEventListener("click", async () => {
  logoutButton.disabled = true;
  try {
    await api("/api/auth/logout", { method: "POST" });
    window.location.reload();
  } catch (error) {
    showToast(error.message, "error");
    logoutButton.disabled = false;
  }
});

loginForm.addEventListener("submit", async event => {
  event.preventDefault();
  loginSubmit.disabled = true;
  loginError.hidden = true;
  loginLoading.hidden = false;
  try {
    const result = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: loginUsername.value.trim(),
        password: loginPassword.value
      })
    });
    renderAppAuth(result);
    await refresh();
  } catch (error) {
    loginError.textContent = error.message;
    loginError.hidden = false;
    loginPassword.select();
  } finally {
    loginLoading.hidden = true;
    loginSubmit.disabled = false;
  }
});

function updateInstallCount(running, job) {
  const total = installProfileList.querySelectorAll("input[data-dir]").length;
  const selected = installProfSelected.size;
  installCountLabel.textContent = total ? `เลือก ${selected}/${total}` : "";
  installRun.textContent = running
    ? `กำลังติดตั้ง ${(job && job.completed) || 0}/${(job && job.total) || 0}`
    : `▶ ติดตั้ง/ย้าย${selected ? ` (${selected})` : ""}`;
}

installExtList.addEventListener("change", event => {
  const cb = event.target.closest("input[data-ext]");
  if (!cb) return;
  cb.checked ? installExtSelected.add(cb.dataset.ext) : installExtSelected.delete(cb.dataset.ext);
});

installProfileList.addEventListener("change", event => {
  const cb = event.target.closest("input[data-dir]");
  if (!cb) return;
  cb.checked ? installProfSelected.add(cb.dataset.dir) : installProfSelected.delete(cb.dataset.dir);
  updateInstallCount(false, null);
});

document.querySelector("#install-pick-all").addEventListener("click", () => {
  installProfileList.querySelectorAll("input[data-dir]").forEach(cb => {
    cb.checked = true; installProfSelected.add(cb.dataset.dir);
  });
  updateInstallCount(false, null);
});
document.querySelector("#install-pick-none").addEventListener("click", () => {
  installProfSelected.clear();
  installProfileList.querySelectorAll("input[data-dir]").forEach(cb => { cb.checked = false; });
  updateInstallCount(false, null);
});
document.querySelector("#install-pick-missing").addEventListener("click", async () => {
  try {
    const data = await api("/api/install");
    installProfSelected.clear();
    for (const p of data.profiles) {
      if ((p.installState || "missing") !== "managed") installProfSelected.add(p.directory);
    }
    renderInstall({ ...data, revision: -2 });
  } catch (error) { showToast(error.message, "error"); }
});

installBrowse.addEventListener("click", async () => {
  installBrowse.disabled = true;
  try {
    const result = await api("/api/install/browse", { method: "POST" });
    if (!result.cancelled) { installExtInit = false; await pollInstall(); }
  } catch (error) { showToast(error.message, "error"); }
  finally { installBrowse.disabled = false; }
});

installScan.addEventListener("click", async () => {
  try {
    await api("/api/install/scan", { method: "POST", body: JSON.stringify({ folder: installFolder.value }) });
    installExtInit = false;
    await pollInstall();
  } catch (error) { showToast(error.message, "error"); }
});

installRun.addEventListener("click", async () => {
  const extensionIds = [...installExtSelected];
  const directories = [...installProfSelected];
  if (!extensionIds.length) { showToast("ยังไม่ได้เลือก Extension", "error"); return; }
  if (!directories.length) { showToast("ยังไม่ได้เลือกโปรไฟล์", "error"); return; }
  installRun.disabled = true;
  try {
    const result = await api("/api/install/start", {
      method: "POST",
      body: JSON.stringify({
        extensionIds, directories,
        skipInstalled: installSkip.checked,
        closeOnSuccess: installCloseChrome.checked,
        speed: installSpeed
      })
    });
    showToast(result.message || "เริ่มติดตั้งแล้ว");
    await pollInstall();
  } catch (error) { showToast(error.message, "error"); installRun.disabled = false; }
});

installStop.addEventListener("click", async () => {
  try { await api("/api/install/stop", { method: "POST" }); } catch (error) { showToast(error.message, "error"); }
});

installUpdate.addEventListener("click", async () => {
  installUpdate.disabled = true;
  try {
    const result = await api("/api/install/update", {
      method: "POST",
      body: JSON.stringify({
        directories: [...installProfSelected],
        closeOnSuccess: installCloseChrome.checked,
        speed: installSpeed
      })
    });
    showToast(result.message || "เริ่มอัปเดต Extension แล้ว");
    await pollInstall();
  } catch (error) {
    showToast(error.message, "error");
    installUpdate.disabled = false;
  }
});

installClose.addEventListener("click", closeInstallModal);
installModal.addEventListener("click", event => { if (event.target === installModal) closeInstallModal(); });

/* ---- Electron custom title bar (Mica Fluent) ---- */
if (window.cpmDesktop) {
  document.body.classList.add("desktop");
  const winMin = document.querySelector("#win-min");
  const winMax = document.querySelector("#win-max");
  const winClose = document.querySelector("#win-close");
  winMin.addEventListener("click", () => window.cpmDesktop.minimize());
  winMax.addEventListener("click", () => window.cpmDesktop.toggleMaximize());
  winClose.addEventListener("click", () => window.cpmDesktop.close());
  const ICON_MAX = '<svg width="11" height="11" aria-hidden="true"><rect x="1.5" y="1.5" width="8" height="8" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>';
  const ICON_RESTORE = '<svg width="11" height="11" aria-hidden="true"><rect x="1.5" y="3.5" width="6" height="6" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M3.5 3.5V1.5h6v6h-2" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>';
  window.cpmDesktop.onMaximizeChange(isMax => {
    winMax.innerHTML = isMax ? ICON_RESTORE : ICON_MAX;
    winMax.title = isMax ? "คืนขนาด" : "ขยาย";
  });
}
