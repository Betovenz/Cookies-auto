const ACCOUNT_STORAGE_KEY = "detectedAccount";

function isVisible(element) {
  const style = getComputedStyle(element);
  const box = element.getBoundingClientRect();
  return (
    style.display !== "none" &&
    style.visibility !== "hidden" &&
    box.width > 0 &&
    box.height > 0
  );
}

function cleanCandidate(element) {
  if (!element || !isVisible(element)) return null;
  const text = element.textContent.replace(/\s+/g, " ").trim();
  if (!/^[\p{L}\p{N}_.@()\- ]{3,50}$/u.test(text)) return null;
  return text;
}

function findAccountName() {
  const namedSelectors = [
    '[data-testid*="username" i]',
    '[data-testid*="account" i]',
    '[class*="user-name" i]',
    '[class*="username" i]',
    '[class*="account-name" i]'
  ];

  for (const selector of namedSelectors) {
    for (const element of document.querySelectorAll(selector)) {
      const text = cleanCandidate(element);
      if (text) return text;
    }
  }

  // Fallback for dynamic class names: inspect short, visible labels in the
  // upper-right header area where Creator Center shows the signed-in account.
  const candidates = [];
  for (const element of document.querySelectorAll("span, button, a")) {
    const text = cleanCandidate(element);
    if (!text) continue;
    const box = element.getBoundingClientRect();
    if (box.top >= 0 && box.top <= 120 && box.left >= innerWidth * 0.55) {
      candidates.push({ text, right: box.right, area: box.width * box.height });
    }
  }

  candidates.sort((left, right) => right.right - left.right || left.area - right.area);
  return candidates[0]?.text ?? null;
}

async function updateDetectedAccount() {
  const name = findAccountName();
  if (!name) return;

  const previous = await chrome.storage.local.get({ [ACCOUNT_STORAGE_KEY]: null });
  if (previous[ACCOUNT_STORAGE_KEY]?.name === name) return;

  await chrome.storage.local.set({
    [ACCOUNT_STORAGE_KEY]: {
      name,
      page: location.origin,
      detectedAt: Date.now()
    }
  });
}

let scheduledUpdate = null;
function scheduleUpdate() {
  clearTimeout(scheduledUpdate);
  scheduledUpdate = setTimeout(updateDetectedAccount, 400);
}

scheduleUpdate();
const observer = new MutationObserver(scheduleUpdate);
observer.observe(document.documentElement, { childList: true, subtree: true });

window.addEventListener("pagehide", () => observer.disconnect(), { once: true });
