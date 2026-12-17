const SYNC_CONFIG_KEY = "desktopSyncConfig";
const LAST_SYNC_KEY = "lastDesktopSync";

function toCookieHeader(cookies) {
  return cookies.map(({ name, value }) => `${name}=${value}`).join("; ");
}

async function getDesktopConfig() {
  const stored = await chrome.storage.local.get({ [SYNC_CONFIG_KEY]: null });
  const config = stored[SYNC_CONFIG_KEY];
  if (!config?.port || !config?.token) {
    throw new Error("ยังไม่ได้เชื่อมกับ Bluelink Profile Manager");
  }
  return config;
}

async function syncProfile(sender, userInfo = {}) {
  const config = await getDesktopConfig();

  const pageUrl = sender.tab?.url || "https://creator.shopee.co.th/";
  const cookies = await chrome.cookies.getAll({ url: pageUrl });
  if (cookies.length === 0) {
    return reportLoginRequired("กรุณาเข้าสู่ระบบ Shopee");
  }

  // The desktop app intentionally receives Cookie header format only.
  const cookieHeader = toCookieHeader(cookies);
  const response = await fetch(`http://127.0.0.1:${config.port}/profile-data`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      token: config.token,
      cookies: cookieHeader,
      userName: userInfo.userName || "",
      userId: userInfo.userId || "",
      extensionVersion: chrome.runtime.getManifest().version
    })
  });

  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.ok !== true) {
    throw new Error(result.error || `ส่งข้อมูลไม่สำเร็จ (${response.status})`);
  }

  const syncResult = {
    syncedAt: Date.now(),
    cookieCount: cookies.length,
    profile: result.profile,
    userName: userInfo.userName || "",
    extensionVersion: chrome.runtime.getManifest().version
  };
  await chrome.storage.local.set({ [LAST_SYNC_KEY]: syncResult });
  return syncResult;
}

async function reportLoginRequired(message) {
  return reportStatus("login_required", message || "กรุณาเข้าสู่ระบบ Shopee");
}

async function reportTemporaryError(message) {
  return reportStatus("temporary_error", message || "Shopee API ขัดข้องชั่วคราว");
}

async function reportStatus(status, message) {
  const config = await getDesktopConfig();
  const response = await fetch(`http://127.0.0.1:${config.port}/profile-data`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      token: config.token,
      status,
      message
    })
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.ok !== true) {
    throw new Error(result.error || `ส่งสถานะไม่สำเร็จ (${response.status})`);
  }
  return {
    profile: result.profile,
    loginRequired: status === "login_required",
    temporaryError: status === "temporary_error"
  };
}

async function closeSyncedChrome(sender) {
  const windowId = sender.tab?.windowId;
  const tabId = sender.tab?.id;

  // Keep this action in the same message event. MV3 may suspend a service
  // worker after sendResponse, so a delayed close is not reliable.
  if (Number.isInteger(windowId)) {
    try {
      await chrome.windows.remove(windowId);
      return { closed: "window", windowId };
    } catch (windowError) {
      console.warn("Could not close synced Chrome window", windowError);
    }
  }

  if (Number.isInteger(tabId)) {
    await chrome.tabs.remove(tabId);
    return { closed: "tab", tabId };
  }

  throw new Error("ไม่พบ Chrome tab/window ที่ส่งข้อมูล");
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === "cpm-remove-legacy-copy") {
    chrome.management.uninstallSelf({ showConfirmDialog: false })
      .then(() => sendResponse({ ok: true }))
      .catch((error) => sendResponse({ ok: false, error: error.message }));
    return true;
  }

  if (!["sync-profile", "sync-login-required", "sync-temporary-error"].includes(message?.type)) {
    return false;
  }

  const operation = message.type === "sync-login-required"
    ? reportLoginRequired(message.error)
    : message.type === "sync-temporary-error"
      ? reportTemporaryError(message.error)
      : syncProfile(sender, message.userInfo);

  operation
    .then(async (result) => {
      if (result?.loginRequired || result?.temporaryError) {
        // Keep the login window open so the user can sign in. The stored sync
        // token stays valid, so once login succeeds the content script will
        // capture cookies and close the window through the normal path.
        sendResponse({ ok: true, ...result });
        return;
      }
      const closed = await closeSyncedChrome(sender);
      // The sender may already be gone after closing its window. The backend
      // has accepted and saved the data before this point.
      sendResponse({ ok: true, ...result, ...closed });
    })
    .catch((error) => sendResponse({ ok: false, error: error.message }));
  return true;
});
