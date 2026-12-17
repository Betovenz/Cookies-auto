const copyButton = document.querySelector("#copy");
const formatButtons = document.querySelectorAll(".seg-btn");
const pageLabel = document.querySelector("#page");
const statusLabel = document.querySelector("#status");
const syncStatusLabel = document.querySelector("#sync-status");

let activeTab;
let selectedFormat = "header";

for (const button of formatButtons) {
  button.addEventListener("click", () => {
    selectedFormat = button.dataset.format;
    for (const other of formatButtons) other.classList.toggle("active", other === button);
  });
}

function isAllowedShopeePage(rawUrl) {
  try {
    const url = new URL(rawUrl);
    return (
      url.protocol === "https:" &&
      (url.hostname === "shopee.co.th" || url.hostname.endsWith(".shopee.co.th"))
    );
  } catch {
    return false;
  }
}

function toCookieHeader(cookies) {
  return cookies.map(({ name, value }) => `${name}=${value}`).join("; ");
}

function toJson(cookies) {
  const safeFields = cookies.map((cookie) => ({
    domain: cookie.domain,
    expirationDate: cookie.expirationDate,
    hostOnly: cookie.hostOnly,
    httpOnly: cookie.httpOnly,
    name: cookie.name,
    path: cookie.path,
    sameSite: cookie.sameSite,
    secure: cookie.secure,
    session: cookie.session,
    storeId: cookie.storeId,
    value: cookie.value
  }));

  return JSON.stringify(safeFields, null, 2);
}

function toNetscape(cookies) {
  const lines = ["# Netscape HTTP Cookie File"];

  for (const cookie of cookies) {
    const domain = cookie.httpOnly ? `#HttpOnly_${cookie.domain}` : cookie.domain;
    const includeSubdomains = cookie.domain.startsWith(".") ? "TRUE" : "FALSE";
    const secure = cookie.secure ? "TRUE" : "FALSE";
    const expires = cookie.expirationDate ? Math.floor(cookie.expirationDate) : 0;
    lines.push(
      [domain, includeSubdomains, cookie.path, secure, expires, cookie.name, cookie.value].join("\t")
    );
  }

  return lines.join("\n");
}

function formatCookies(cookies, format) {
  if (format === "json") return toJson(cookies);
  if (format === "netscape") return toNetscape(cookies);
  return toCookieHeader(cookies);
}

async function getCookiesForActiveHost() {
  return chrome.cookies.getAll({ url: activeTab.url });
}

async function initialize() {
  [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });

  if (!activeTab || !isAllowedShopeePage(activeTab.url)) {
    pageLabel.textContent = "เปิดหน้าเว็บ Shopee ก่อนใช้งาน";
    statusLabel.textContent = "รองรับเฉพาะ https://*.shopee.co.th";
    statusLabel.classList.add("error");
    return;
  }

  pageLabel.textContent = new URL(activeTab.url).hostname;
  copyButton.disabled = false;

  const stored = await chrome.storage.local.get({ lastDesktopSync: null });
  renderSyncStatus(stored.lastDesktopSync);
}

function formatSyncTime(timestamp) {
  return new Intl.DateTimeFormat("th-TH", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit"
  }).format(new Date(timestamp));
}

function renderSyncStatus(syncResult) {
  syncStatusLabel.classList.remove("success", "error");
  if (!syncResult?.syncedAt) {
    syncStatusLabel.textContent = "ยังไม่ได้ส่งข้อมูลเข้าโปรแกรม";
    return;
  }

  const profile = syncResult.profile ? ` • ${syncResult.profile}` : "";
  syncStatusLabel.textContent =
    `ส่งข้อมูลแล้วล่าสุด ${formatSyncTime(syncResult.syncedAt)}${profile}`;
  syncStatusLabel.classList.add("success");
}

function renderSyncError(message) {
  syncStatusLabel.textContent = `ส่งเข้าโปรแกรมไม่สำเร็จ: ${message}`;
  syncStatusLabel.classList.remove("success");
  syncStatusLabel.classList.add("error");
}

async function syncWithDesktopApp() {
  if (new URL(activeTab.url).hostname !== "creator.shopee.co.th") {
    throw new Error("เปิดหน้า Shopee Creator ก่อนส่งข้อมูล");
  }
  const result = await chrome.tabs.sendMessage(activeTab.id, { type: "sync-now" });
  if (!result?.ok) throw new Error(result?.error || "ส่งข้อมูลไม่สำเร็จ");
  renderSyncStatus(result);
}

copyButton.addEventListener("click", async () => {
  copyButton.disabled = true;
  statusLabel.classList.remove("error");
  statusLabel.textContent = "กำลังคัดลอก…";

  try {
    const cookies = await getCookiesForActiveHost();
    if (cookies.length === 0) {
      throw new Error("ไม่พบ Cookies ในหน้านี้");
    }

    const output = formatCookies(cookies, selectedFormat);
    await navigator.clipboard.writeText(output);
    statusLabel.textContent = `คัดลอกแล้ว ${cookies.length} Cookies`;

    try {
      await syncWithDesktopApp();
    } catch (syncError) {
      renderSyncError(syncError?.message || "เกิดข้อผิดพลาด");
    }
  } catch (error) {
    statusLabel.textContent = error?.message || "คัดลอกไม่สำเร็จ";
    statusLabel.classList.add("error");
  } finally {
    copyButton.disabled = false;
  }
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName === "local" && changes.lastDesktopSync?.newValue) {
    renderSyncStatus(changes.lastDesktopSync.newValue);
  }
});

initialize().catch((error) => {
  pageLabel.textContent = "เปิด Extension ไม่สำเร็จ";
  statusLabel.textContent = error?.message || "เกิดข้อผิดพลาด";
  statusLabel.classList.add("error");
});
