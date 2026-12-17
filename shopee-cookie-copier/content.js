const SYNC_CONFIG_KEY = "desktopSyncConfig";
const USER_INFO_URL = "/supply/api/lm/sellercenter/userInfo";
const CREATOR_URL = "https://creator.shopee.co.th/insight/live/list";

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function waitForPageLoad(maxWaitMilliseconds = 15000) {
  if (document.readyState === "complete") return;
  await Promise.race([
    new Promise((resolve) => window.addEventListener("load", resolve, { once: true })),
    delay(maxWaitMilliseconds)
  ]);
}

async function captureDesktopLink() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const port = Number(fragment.get("cpm_port"));
  const token = fragment.get("cpm_token");
  if (!Number.isInteger(port) || port < 1 || port > 65535 || !token) return false;

  await chrome.storage.local.set({
    [SYNC_CONFIG_KEY]: { port, token, capturedAt: Date.now() }
  });

  fragment.delete("cpm_port");
  fragment.delete("cpm_token");
  fragment.delete("cpm_extension_id");
  const remainingHash = fragment.toString();
  history.replaceState(
    null,
    "",
    `${location.pathname}${location.search}${remainingHash ? `#${remainingHash}` : ""}`
  );
  return true;
}

async function removeLegacyCopyForDesktopLink() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const managedExtensionId = fragment.get("cpm_extension_id");
  if (!/^[a-p]{32}$/.test(managedExtensionId || "")) return false;
  fragment.delete("cpm_extension_id");
  if (chrome.runtime.id === managedExtensionId) return false;
  await chrome.runtime.sendMessage({ type: "cpm-remove-legacy-copy" });
  return true;
}

async function fetchUserInfo() {
  let response;
  try {
    response = await fetch(USER_INFO_URL, {
      method: "GET",
      credentials: "include",
      headers: {
        accept: "application/json",
        "content-type": "application/json",
        language: "en",
        "x-env": "live",
        "x-region": "th",
        "x-region-domain": "co.th",
        "x-region-timezone": "+0700"
      }
    });
  } catch (error) {
    throw Object.assign(new Error(`เชื่อมต่อ Shopee API ไม่สำเร็จ: ${error.message}`), {
      kind: "temporary"
    });
  }

  if (response.status === 401 || response.status === 403) {
    throw Object.assign(new Error("กรุณาเข้าสู่ระบบ Shopee"), { kind: "login" });
  }
  if (!response.ok) {
    throw Object.assign(new Error(`อ่านชื่อช่องไม่สำเร็จ (${response.status})`), {
      kind: "temporary"
    });
  }
  let payload;
  try {
    payload = await response.json();
  } catch (_error) {
    throw Object.assign(new Error("Shopee API ส่งข้อมูลไม่ถูกต้อง"), { kind: "temporary" });
  }
  if (payload?.code !== 0 || !payload?.data) {
    const message = String(payload?.msg || "API userInfo ตอบกลับไม่สำเร็จ");
    const kind = /(login|log in|auth|unauthor|เข้าสู่ระบบ)/i.test(message)
      ? "login"
      : "temporary";
    throw Object.assign(new Error(message), { kind });
  }

  return {
    userName: String(payload.data.userName || ""),
    userId: String(payload.data.userId || "")
  };
}

async function fetchUserInfoWithRetry(maxAttempts = 3) {
  let lastError;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      return await fetchUserInfo();
    } catch (error) {
      if (error?.kind === "login") throw error;
      lastError = error;
      if (attempt < maxAttempts) await delay(1000 * (2 ** (attempt - 1)));
    }
  }
  throw lastError || Object.assign(new Error("Shopee API ไม่ตอบกลับ"), { kind: "temporary" });
}

async function performSyncNow() {
  let userInfo;
  try {
    userInfo = await fetchUserInfoWithRetry();
  } catch (error) {
    const temporary = error?.kind !== "login";
    const result = await chrome.runtime.sendMessage({
      type: temporary ? "sync-temporary-error" : "sync-login-required",
      error: temporary ? error.message : "กรุณาเข้าสู่ระบบ Shopee"
    });
    if (!result?.ok) throw new Error(result?.error || "ส่งสถานะไม่สำเร็จ");
    return {
      ...result,
      loginRequired: !temporary,
      temporaryError: temporary
    };
  }
  const result = await chrome.runtime.sendMessage({
    type: "sync-profile",
    userInfo
  });
  if (!result?.ok) throw new Error(result?.error || "ส่งข้อมูลไม่สำเร็จ");
  return { ...result, userInfo };
}

let syncInFlight = null;
function syncNow() {
  if (!syncInFlight) {
    syncInFlight = performSyncNow().finally(() => { syncInFlight = null; });
  }
  return syncInFlight;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type !== "sync-now") return false;
  syncNow()
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: error.message }));
  return true;
});

(async () => {
  // The desktop link names the exact managed ID. A second copy with a
  // different ID silently removes itself before it can send duplicate data.
  if (await removeLegacyCopyForDesktopLink()) return;

  const captured = await captureDesktopLink();
  const stored = await chrome.storage.local.get({ [SYNC_CONFIG_KEY]: null });
  if (!stored[SYNC_CONFIG_KEY]?.port || !stored[SYNC_CONFIG_KEY]?.token) return;

  const isCreator = location.hostname === "creator.shopee.co.th";
  const isLoginPage = (
    location.hostname === "shopee.co.th" &&
    location.pathname.startsWith("/buyer/login")
  );

  if (isLoginPage) {
    // Creator redirects here before its content script can run when the
    // profile is signed out. The desktop link was captured on Shopee first.
    setTimeout(() => {
      chrome.runtime.sendMessage({
        type: "sync-login-required",
        error: "กรุณาเข้าสู่ระบบ Shopee"
      }).catch((error) => console.error("Could not report login state", error));
    }, 500);
    return;
  }

  // A normal Shopee page is only used to persist the desktop connection. Once
  // the token is stored, wait for Shopee to finish loading before navigating
  // to Creator. This keeps the collection flow deterministic:
  // Shopee loaded -> Creator loaded -> collect and send cookies.
  if (!isCreator) {
    if (captured) {
      await waitForPageLoad();
      await delay(500);
      location.replace(CREATOR_URL);
    }
    return;
  }

  // Wait for Creator itself to finish loading before reading userInfo and
  // cookies, including profiles that already sent data in a previous round.
  await waitForPageLoad();
  await delay(1000);
  await syncNow();
})().catch((error) => console.error("Shopee desktop link failed", error));
