/**
 * Vitocal Remote - iOS/Android PWA Onboarding, Installer & PIN-Encrypted Family Invite
 * Encrypts { repo, token } locally in the browser using WebCrypto AES-256-GCM + PBKDF2-SHA256
 * (with pure-JS SHA-256 fallback only when running on non-HTTPS local LAN HTTP).
 * Zero secrets ever touch servers, URL query strings, or GitHub commits.
 */
(function (globalScope) {
  "use strict";

  const INVITE_PREFIX_GCM = "VITOCAL1.";
  const INVITE_PREFIX_FALLBACK = "VITOCAL0.";
  const PBKDF2_ITERATIONS = 120000;
  const AAD_TEXT = "vitocal-invite-v1";
  const INSTALL_DISMISSED_KEY = "vitocal_install_banner_dismissed";
  const IOS_ONBOARD_SEEN_KEY = "vitocal_ios_onboard_seen";

  const inviteState = {
    initialized: false,
    deferredPrompt: null,
    pendingCode: "",
    generatedUrl: "",
    generatedCode: "",
    modalMode: "closed",
  };

  if (typeof window !== "undefined") {
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      inviteState.deferredPrompt = e;
      if (inviteState.initialized) {
        refreshHomeSetupBanners();
        if (inviteState.modalMode === "android-install") {
          const androidNativeBtn = document.getElementById("btnInviteAndroidNativeInstall");
          const androidManualBox = document.getElementById("inviteAndroidManualHint");
          if (androidNativeBtn) androidNativeBtn.style.display = "flex";
          if (androidManualBox) androidManualBox.style.display = "none";
        }
      }
    });
    window.addEventListener("appinstalled", () => {
      inviteState.deferredPrompt = null;
      refreshHomeSetupBanners();
      if (inviteState.modalMode === "android-install") {
        closeOnboardingModal();
      }
      if (typeof showToast === "function") {
        showToast("✅ App Vitocal installata! La trovi nella schermata Home.");
      }
    });
  }

  function getDevicePlatformInfo() {
    if (typeof navigator === "undefined" || typeof window === "undefined") {
      return {
        isIOS: false,
        isAndroid: false,
        isStandalone: false,
        isInAppBrowser: false,
        isSafariIOS: false,
      };
    }
    const ua = navigator.userAgent || "";
    const platform = navigator.platform || "";
    const maxTouch = navigator.maxTouchPoints || 0;
    const isIOS = /iPad|iPhone|iPod/.test(ua) || (platform === "MacIntel" && maxTouch > 1);
    const isAndroid = /Android/i.test(ua);
    const isStandalone = Boolean(
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
      window.navigator.standalone === true
    );
    const isInAppBrowser = /WhatsApp|FBAN|FBAV|Instagram|Line\/|MicroMessenger|Twitter|Snapchat/i.test(ua);
    const isNonSafariIOS = isIOS && /CriOS|FxiOS|EdgiOS|OPiOS|DuckDuckGo/i.test(ua);
    const isSafariIOS = isIOS && !isInAppBrowser && !isNonSafariIOS;
    return { isIOS, isAndroid, isStandalone, isInAppBrowser, isSafariIOS };
  }

  function bytesToBase64Url(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) {
      bin += String.fromCharCode(bytes[i]);
    }
    const b64 = typeof btoa === "function"
      ? btoa(bin)
      : Buffer.from(bytes).toString("base64");
    return b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function base64UrlToBytes(str) {
    const b64 = str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4);
    if (typeof atob === "function") {
      const bin = atob(b64);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }
    return new Uint8Array(Buffer.from(b64, "base64"));
  }

  function utf8Encode(str) {
    if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(str);
    return new Uint8Array(Buffer.from(str, "utf8"));
  }

  function utf8Decode(bytes) {
    if (typeof TextDecoder !== "undefined") return new TextDecoder().decode(bytes);
    return Buffer.from(bytes).toString("utf8");
  }

  function getRandomBytes(len) {
    const out = new Uint8Array(len);
    if (typeof globalScope.crypto !== "undefined" && typeof globalScope.crypto.getRandomValues === "function") {
      globalScope.crypto.getRandomValues(out);
      return out;
    }
    for (let i = 0; i < len; i++) out[i] = Math.floor(Math.random() * 256);
    return out;
  }

  const SHA256_K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);

  function sha256Bytes(msgBytes) {
    const l = msgBytes.length;
    const bitLenHi = Math.floor((l * 8) / 0x100000000);
    const bitLenLo = (l * 8) >>> 0;
    const paddedLen = Math.ceil((l + 9) / 64) * 64;
    const padded = new Uint8Array(paddedLen);
    padded.set(msgBytes, 0);
    padded[l] = 0x80;
    const dv = new DataView(padded.buffer);
    dv.setUint32(paddedLen - 8, bitLenHi, false);
    dv.setUint32(paddedLen - 4, bitLenLo, false);

    let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
    let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
    const w = new Uint32Array(64);

    for (let off = 0; off < paddedLen; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 64; i++) {
        const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^ ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3);
        const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^ ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
      for (let i = 0; i < 64; i++) {
        const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        const ch = (e & f) ^ ((~e) & g);
        const t1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
        const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const t2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + t1) >>> 0;
        d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
      h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
    }

    const out = new Uint8Array(32);
    const outView = new DataView(out.buffer);
    [h0, h1, h2, h3, h4, h5, h6, h7].forEach((val, idx) => outView.setUint32(idx * 4, val, false));
    return out;
  }

  function hmacSha256(keyBytes, msgBytes) {
    const k = keyBytes.length > 64 ? sha256Bytes(keyBytes) : keyBytes;
    const ipad = new Uint8Array(64 + msgBytes.length);
    const opad = new Uint8Array(64 + 32);
    for (let i = 0; i < 64; i++) {
      const kb = i < k.length ? k[i] : 0;
      ipad[i] = kb ^ 0x36;
      opad[i] = kb ^ 0x5c;
    }
    ipad.set(msgBytes, 64);
    opad.set(sha256Bytes(ipad), 64);
    return sha256Bytes(opad);
  }

  function deriveFallbackKeys(pinBytes, saltBytes) {
    const acc = new Uint8Array(saltBytes.length + pinBytes.length);
    acc.set(saltBytes, 0);
    acc.set(pinBytes, saltBytes.length);
    let digest = sha256Bytes(acc);
    for (let i = 0; i < 4000; i++) {
      digest = hmacSha256(pinBytes, digest);
    }
    return {
      encKey: hmacSha256(digest, utf8Encode("enc")),
      macKey: hmacSha256(digest, utf8Encode("mac")),
    };
  }

  function xorStreamWithKey(encKey, ivBytes, dataBytes) {
    const out = new Uint8Array(dataBytes.length);
    let offset = 0;
    let counter = 0;
    while (offset < dataBytes.length) {
      const blkIn = new Uint8Array(ivBytes.length + 4);
      blkIn.set(ivBytes, 0);
      new DataView(blkIn.buffer).setUint32(ivBytes.length, counter++, false);
      const ks = hmacSha256(encKey, blkIn);
      const n = Math.min(ks.length, dataBytes.length - offset);
      for (let i = 0; i < n; i++) out[offset + i] = dataBytes[offset + i] ^ ks[i];
      offset += n;
    }
    return out;
  }
  function hasWebCrypto() {
    return Boolean(
      typeof globalScope.crypto !== "undefined" &&
      globalScope.crypto.subtle &&
      typeof globalScope.crypto.subtle.importKey === "function"
    );
  }

  async function deriveAesGcmKey(pin, saltBytes) {
    const subtle = globalScope.crypto.subtle;
    const keyMaterial = await subtle.importKey(
      "raw",
      utf8Encode(pin),
      { name: "PBKDF2" },
      false,
      ["deriveKey"]
    );
    return subtle.deriveKey(
      { name: "PBKDF2", salt: saltBytes, iterations: PBKDF2_ITERATIONS, hash: "SHA-256" },
      keyMaterial,
      { name: "AES-GCM", length: 256 },
      false,
      ["encrypt", "decrypt"]
    );
  }

  function buildPublicAppBaseUrl(repo) {
    if (typeof window !== "undefined" && window.location) {
      const proto = window.location.protocol;
      const host = window.location.hostname || "";
      if (proto === "https:" || host.endsWith("github.io")) {
        let p = window.location.pathname || "/";
        p = p.replace(/index\.html$/i, "");
        if (!p.endsWith("/")) p += "/";
        return `${window.location.origin}${p}`;
      }
    }
    const parts = String(repo || "").trim().split("/");
    if (parts.length === 2 && parts[0] && parts[1]) {
      return `https://${parts[0]}.github.io/${parts[1]}/`;
    }
    if (typeof window !== "undefined" && window.location) {
      return window.location.href.split("#")[0].split("?")[0];
    }
    return "";
  }

  async function encryptInvitePayload(repo, token, pin) {
    const cleanRepo = String(repo || "").trim();
    const cleanToken = String(token || "").trim();
    const cleanPin = String(pin || "").trim();
    if (!cleanRepo || !cleanRepo.includes("/")) throw new Error("Repository GitHub non valido.");
    if (!cleanToken) throw new Error("Inserisci o salva prima il tuo GitHub PAT.");
    if (cleanPin.length < 4) throw new Error("Scegli un PIN di almeno 4 cifre.");

    const payloadBytes = utf8Encode(JSON.stringify({ v: 1, r: cleanRepo, t: cleanToken }));
    const salt = getRandomBytes(16);
    const iv = getRandomBytes(12);
    let code = "";

    if (hasWebCrypto()) {
      const key = await deriveAesGcmKey(cleanPin, salt);
      const cipherBuf = await globalScope.crypto.subtle.encrypt(
        { name: "AES-GCM", iv, additionalData: utf8Encode(AAD_TEXT) },
        key,
        payloadBytes
      );
      const cipherBytes = new Uint8Array(cipherBuf);
      const packed = new Uint8Array(salt.length + iv.length + cipherBytes.length);
      packed.set(salt, 0);
      packed.set(iv, salt.length);
      packed.set(cipherBytes, salt.length + iv.length);
      code = INVITE_PREFIX_GCM + bytesToBase64Url(packed);
    } else {
      const { encKey, macKey } = deriveFallbackKeys(utf8Encode(cleanPin), salt);
      const cipherBytes = xorStreamWithKey(encKey, iv, payloadBytes);
      const macIn = new Uint8Array(salt.length + iv.length + cipherBytes.length);
      macIn.set(salt, 0);
      macIn.set(iv, salt.length);
      macIn.set(cipherBytes, salt.length + iv.length);
      const tag = hmacSha256(macKey, macIn).slice(0, 16);
      const packed = new Uint8Array(macIn.length + tag.length);
      packed.set(macIn, 0);
      packed.set(tag, macIn.length);
      code = INVITE_PREFIX_FALLBACK + bytesToBase64Url(packed);
    }

    const baseUrl = buildPublicAppBaseUrl(cleanRepo);
    return { code, url: `${baseUrl}#invite=${code}` };
  }
  function extractInviteCodeFromText(rawText) {
    const s = String(rawText || "").trim();
    if (!s) return "";
    const match = s.match(/VITOCAL[01]\.[A-Za-z0-9_-]+/);
    if (match) return match[0];
    try {
      const decoded = decodeURIComponent(s);
      const m2 = decoded.match(/VITOCAL[01]\.[A-Za-z0-9_-]+/);
      if (m2) return m2[0];
    } catch (e) {}
    return "";
  }

  async function decryptInviteCode(rawInput, pin) {
    const code = extractInviteCodeFromText(rawInput);
    const cleanPin = String(pin || "").trim();
    if (!code) throw new Error("Chiave di attivazione mancante o non riconosciuta.");
    if (cleanPin.length < 4) throw new Error("Inserisci tutte le 4 cifre del PIN.");

    let plainBytes;
    if (code.startsWith(INVITE_PREFIX_GCM)) {
      if (!hasWebCrypto()) throw new Error("Questa chiave richiede apertura in HTTPS (GitHub Pages).");
      const packed = base64UrlToBytes(code.slice(INVITE_PREFIX_GCM.length));
      if (packed.length < 44) throw new Error("Chiave incompleta o danneggiata.");
      const salt = packed.slice(0, 16);
      const iv = packed.slice(16, 28);
      const cipherBytes = packed.slice(28);
      const key = await deriveAesGcmKey(cleanPin, salt);
      try {
        const plainBuf = await globalScope.crypto.subtle.decrypt(
          { name: "AES-GCM", iv, additionalData: utf8Encode(AAD_TEXT) },
          key,
          cipherBytes
        );
        plainBytes = new Uint8Array(plainBuf);
      } catch (e) {
        throw new Error("PIN errato o chiave non valida. Riprova.");
      }
    } else if (code.startsWith(INVITE_PREFIX_FALLBACK)) {
      const packed = base64UrlToBytes(code.slice(INVITE_PREFIX_FALLBACK.length));
      if (packed.length < 48) throw new Error("Chiave incompleta o danneggiata.");
      const salt = packed.slice(0, 16);
      const iv = packed.slice(16, 28);
      const cipherBytes = packed.slice(28, packed.length - 16);
      const tag = packed.slice(packed.length - 16);
      const { encKey, macKey } = deriveFallbackKeys(utf8Encode(cleanPin), salt);
      const expectedTag = hmacSha256(macKey, packed.slice(0, packed.length - 16)).slice(0, 16);
      let diff = 0;
      for (let i = 0; i < 16; i++) diff |= (tag[i] ^ expectedTag[i]);
      if (diff !== 0) throw new Error("PIN errato o chiave non valida. Riprova.");
      plainBytes = xorStreamWithKey(encKey, iv, cipherBytes);
    } else {
      throw new Error("Formato chiave non supportato.");
    }

    let parsed;
    try {
      parsed = JSON.parse(utf8Decode(plainBytes));
    } catch (e) {
      throw new Error("PIN errato o contenuto chiave corrotto.");
    }
    if (!parsed || !parsed.t || !parsed.r) {
      throw new Error("Chiave decifrata priva di credenziali valide.");
    }
    return { repo: String(parsed.r).trim(), token: String(parsed.t).trim() };
  }

  async function verifyGitHubTokenLive(repo, token) {
    const cleanRepo = String(repo || "").trim();
    const cleanToken = String(token || "").trim();
    if (!cleanToken) {
      return { ok: false, status: 0, message: "Nessuna chiave configurata (modalità sola lettura)." };
    }
    if (!cleanRepo || !cleanRepo.includes("/")) {
      return { ok: false, status: 0, message: "Nome repository non valido." };
    }
    try {
      if (typeof globalScope.trackClientGithubCall === "function") {
        globalScope.trackClientGithubCall(1);
      }
      const res = await fetch(`https://api.github.com/repos/${cleanRepo}/actions/workflows?per_page=1`, {
        headers: {
          "Accept": "application/vnd.github.v3+json",
          "Authorization": `Bearer ${cleanToken}`,
        },
        cache: "no-store",
      });
      if (res.status === 200) return { ok: true, status: 200, message: "✅ Chiave attiva e verificata con GitHub!" };
      if (res.status === 401) return { ok: false, status: 401, message: "❌ Chiave scaduta o non valida (401)." };
      if (res.status === 403 || res.status === 404) {
        return { ok: false, status: res.status, message: `⚠️ Chiave senza permessi Actions su ${cleanRepo} (${res.status}).` };
      }
      return { ok: false, status: res.status, message: `⚠️ Risposta GitHub inattesa (HTTP ${res.status}).` };
    } catch (e) {
      return { ok: false, status: -1, message: "⚠️ Impossibile verificare ora (rete assente): chiave salvata." };
    }
  }
  async function copyTextReliable(text) {
    if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (e) {}
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, text.length);
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return Boolean(ok);
    } catch (e) {
      return false;
    }
  }

  function getInviteCodeFromLocationHash() {
    if (typeof window === "undefined" || !window.location) return "";
    const fromHash = extractInviteCodeFromText(window.location.hash || "");
    if (fromHash) return fromHash;
    return extractInviteCodeFromText(window.location.search || "");
  }

  function clearInviteFromUrl() {
    if (typeof window === "undefined" || !window.history || !window.location) return;
    if (window.location.hash && window.location.hash.includes("invite=")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }

  function applyUnlockedCredentials(repo, token) {
    if (typeof state !== "undefined") {
      state.repo = repo;
      state.githubToken = token;
    }
    localStorage.setItem("vitocal_repo", repo);
    localStorage.setItem("vitocal_token", token);
    const repoInput = document.getElementById("settingRepo");
    const tokenInput = document.getElementById("settingToken");
    if (repoInput) repoInput.value = repo;
    if (tokenInput) tokenInput.value = token;
    if (typeof updateCommandsTransportUI === "function") updateCommandsTransportUI();
    refreshHomeSetupBanners();
    refreshInviteSettingsUI();
  }

  function refreshHomeSetupBanners() {
    const actBanner = document.getElementById("homeActivationBanner");
    const instBanner = document.getElementById("homeInstallBanner");
    const instText = document.getElementById("homeInstallBannerText");
    const instBtn = document.getElementById("btnHomeInstallApp");
    const info = getDevicePlatformInfo();
    const hasToken = typeof state !== "undefined" && Boolean(state.githubToken);
    const hasBackend = typeof state !== "undefined" && Boolean(state.backendConnected);

    if (actBanner) {
      actBanner.style.display = (!hasToken && !hasBackend) ? "flex" : "none";
    }

    if (instBanner) {
      const dismissed = localStorage.getItem(INSTALL_DISMISSED_KEY) === "1";
      const canNativeAndroidInstall = Boolean(inviteState.deferredPrompt);
      const canShowIOSInstallHint = info.isIOS && !info.isStandalone && !dismissed;
      const showBanner = !info.isStandalone && !dismissed && (canNativeAndroidInstall || canShowIOSInstallHint);
      instBanner.style.display = showBanner ? "flex" : "none";
      if (showBanner && instText && instBtn) {
        if (canNativeAndroidInstall) {
          instText.textContent = "📲 Installa Vitocal sulla schermata Home del telefono (1 tocco)";
          instBtn.textContent = "Installa App";
        } else {
          instText.textContent = "📱 Aggiungi Vitocal alla schermata Home dell'iPhone per usarla come app";
          instBtn.textContent = "Come fare";
        }
      }
    }

    const settingsInstBtn = document.getElementById("btnSettingsInstallApp");
    if (settingsInstBtn) {
      const showSettingsInst = !info.isStandalone && (Boolean(inviteState.deferredPrompt) || info.isIOS || info.isAndroid);
      settingsInstBtn.style.display = showSettingsInst ? "flex" : "none";
    }
  }

  async function triggerInstallPromptOrGuide() {
    const info = getDevicePlatformInfo();
    if (inviteState.deferredPrompt) {
      try {
        inviteState.deferredPrompt.prompt();
        const choice = await inviteState.deferredPrompt.userChoice;
        inviteState.deferredPrompt = null;
        refreshHomeSetupBanners();
        if (choice && choice.outcome === "accepted") {
          if (typeof showToast === "function") showToast("📲 Installazione avviata! Troverai l'icona Vitocal sulla Home.");
          closeOnboardingModal();
          return true;
        }
      } catch (e) {}
    }
    if (info.isIOS && !info.isStandalone) {
      openOnboardingModal("ios-install-only");
      return false;
    }
    if (info.isAndroid && !info.isStandalone) {
      openOnboardingModal("android-install");
      return false;
    }
    if (typeof showToast === "function") {
      showToast("ℹ️ Dal browser tocca il menu (⋮ o Condividi) e scegli 'Aggiungi a schermata Home'.");
    }
    return false;
  }
  function openOnboardingModal(mode, codeOverride = "") {
    const modal = document.getElementById("inviteOnboardingModal");
    if (!modal) return;
    if (codeOverride) inviteState.pendingCode = codeOverride;
    inviteState.modalMode = mode;

    const info = getDevicePlatformInfo();
    const titleEl = document.getElementById("inviteModalTitle");
    const stepIosCopy = document.getElementById("inviteStepIosCopy");
    const stepUnlock = document.getElementById("inviteStepUnlock");
    const stepAndroidInst = document.getElementById("inviteStepAndroidInstall");
    const inAppWarn = document.getElementById("inviteInAppWarn");
    const pasteBlock = document.getElementById("invitePasteBlock");
    const codeInput = document.getElementById("inviteCodeInput");
    const pinInput = document.getElementById("inviteUnlockPin");
    const statusEl = document.getElementById("inviteUnlockStatus");
    const iosCopyBtn = document.getElementById("btnInviteCopyForIos");
    const iosCopyStatus = document.getElementById("inviteIosCopyStatus");
    const androidNativeBtn = document.getElementById("btnInviteAndroidNativeInstall");
    const androidManualBox = document.getElementById("inviteAndroidManualHint");
    const switchToUnlockBtn = document.getElementById("btnInviteIosUnlockInSafari");

    if (stepIosCopy) stepIosCopy.style.display = "none";
    if (stepUnlock) stepUnlock.style.display = "none";
    if (stepAndroidInst) stepAndroidInst.style.display = "none";
    if (statusEl) {
      statusEl.style.display = "none";
      statusEl.textContent = "";
      statusEl.className = "invite-status-msg";
    }

    if (inAppWarn) {
      inAppWarn.style.display = info.isInAppBrowser ? "block" : "none";
      if (info.isInAppBrowser) {
        inAppWarn.innerHTML = info.isIOS
          ? "⚠️ <strong>Sei dentro l'app di messaggistica:</strong> tocca l'icona <strong>Bussola (Safari)</strong> in basso a destra prima di installare."
          : "⚠️ <strong>Sei in un browser interno:</strong> tocca <strong>⋮</strong> in alto a destra e scegli <strong>«Apri in Chrome»</strong> per installare l'app.";
      }
    }

    if (mode === "ios-safari-copy" || mode === "ios-install-only") {
      if (titleEl) {
        titleEl.textContent = mode === "ios-install-only"
          ? "📱 Aggiungi Vitocal su iPhone"
          : "📱 Installa Vitocal su iPhone";
      }
      if (stepIosCopy) stepIosCopy.style.display = "flex";
      const copyCard = document.getElementById("inviteIosStep1Card");
      if (copyCard) copyCard.style.display = (mode === "ios-safari-copy" && inviteState.pendingCode) ? "flex" : "none";
      if (switchToUnlockBtn) switchToUnlockBtn.style.display = (mode === "ios-safari-copy" && inviteState.pendingCode) ? "inline-block" : "none";
      if (iosCopyBtn) {
        iosCopyBtn.textContent = "📋 1. COPIA CHIAVE APP";
        iosCopyBtn.classList.remove("is-copied");
      }
      if (iosCopyStatus) iosCopyStatus.style.display = "none";
    } else if (mode === "android-install") {
      if (titleEl) titleEl.textContent = "🎉 Chiave Attivata!";
      if (stepAndroidInst) stepAndroidInst.style.display = "flex";
      const hasNative = Boolean(inviteState.deferredPrompt);
      if (androidNativeBtn) androidNativeBtn.style.display = hasNative ? "flex" : "none";
      if (androidManualBox) androidManualBox.style.display = hasNative ? "none" : "block";
    } else {
      const needsPaste = mode === "paste-unlock" || !inviteState.pendingCode;
      if (titleEl) titleEl.textContent = "🔑 Attiva Vitocal Remote";
      if (stepUnlock) stepUnlock.style.display = "flex";
      if (pasteBlock) pasteBlock.style.display = needsPaste ? "flex" : "none";
      if (codeInput) codeInput.value = inviteState.pendingCode || "";
      if (pinInput) pinInput.value = "";
      if (!needsPaste && pinInput) setTimeout(() => pinInput.focus(), 120);
    }

    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeOnboardingModal() {
    const modal = document.getElementById("inviteOnboardingModal");
    if (!modal) return;
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    inviteState.modalMode = "closed";
  }
  async function handleUnlockSubmit() {
    const pinEl = document.getElementById("inviteUnlockPin");
    const codeEl = document.getElementById("inviteCodeInput");
    const statusEl = document.getElementById("inviteUnlockStatus");
    const submitBtn = document.getElementById("btnInviteUnlockSubmit");

    const rawCode = (codeEl && codeEl.value.trim()) ? codeEl.value.trim() : inviteState.pendingCode;
    const pin = pinEl ? pinEl.value.trim() : "";

    const setStatus = (cls, msg) => {
      if (!statusEl) return;
      statusEl.style.display = "block";
      statusEl.className = `invite-status-msg ${cls}`;
      statusEl.textContent = msg;
    };

    if (!extractInviteCodeFromText(rawCode)) {
      setStatus("is-err", "⚠️ Incolla prima la chiave di attivazione (es. VITOCAL1.... o il link WhatsApp).");
      return;
    }
    if (pin.length < 4) {
      setStatus("is-err", "⚠️ Inserisci le 4 cifre del PIN.");
      if (pinEl) pinEl.focus();
      return;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "⏳ Verifica in corso...";
    }
    try {
      const creds = await decryptInviteCode(rawCode, pin);
      setStatus("is-info", "🔍 Chiave decifrata! Verifica permessi su GitHub...");
      const check = await verifyGitHubTokenLive(creds.repo, creds.token);
      if (check.status === 401 || check.status === 403 || check.status === 404) {
        setStatus("is-err", check.message);
        return;
      }

      applyUnlockedCredentials(creds.repo, creds.token);
      clearInviteFromUrl();
      inviteState.pendingCode = "";
      localStorage.setItem(IOS_ONBOARD_SEEN_KEY, "1");

      if (typeof globalScope.syncWithGitHub === "function") globalScope.syncWithGitHub(false);
      if (typeof globalScope.refreshAutopilotStatus === "function") globalScope.refreshAutopilotStatus();

      const info = getDevicePlatformInfo();
      if (info.isAndroid && !info.isStandalone) {
        openOnboardingModal("android-install");
        return;
      }
      if (typeof showToast === "function") showToast("🎉 App attivata e verificata! Tutto pronto.");
      closeOnboardingModal();
    } catch (err) {
      setStatus("is-err", `❌ ${err.message || "PIN errato o chiave non valida."}`);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "✅ Sblocca e Attiva App";
      }
    }
  }

  async function refreshInviteSettingsUI(runLiveVerify = false) {
    const repo = (typeof state !== "undefined" && state.repo) ? state.repo : "";
    const token = (typeof state !== "undefined" && state.githubToken) ? state.githubToken : "";

    const badge = document.getElementById("settingsTokenStatusBadge");
    if (badge) {
      if (!token) {
        badge.textContent = "⚠️ Nessuna chiave (solo lettura)";
        badge.className = "settings-token-pill is-warn";
      } else if (runLiveVerify) {
        badge.textContent = "⏳ Verifica connessione GitHub...";
        badge.className = "settings-token-pill is-info";
        const res = await verifyGitHubTokenLive(repo, token);
        badge.textContent = res.message;
        badge.className = `settings-token-pill ${res.ok ? "is-ok" : (res.status === -1 ? "is-warn" : "is-err")}`;
      } else {
        badge.textContent = "✅ Chiave salvata sul telefono";
        badge.className = "settings-token-pill is-ok";
      }
    }

    const sourceHint = document.getElementById("inviteGenSourceHint");
    const genBtn = document.getElementById("btnGenerateFamilyInvite");
    const customCheck = document.getElementById("chkInviteUseCustomPat");
    const useCustom = Boolean(customCheck && customCheck.checked);
    const customInput = document.getElementById("inviteCustomPatInput");
    if (customInput) customInput.style.display = useCustom ? "block" : "none";

    if (sourceHint) {
      if (useCustom) {
        sourceHint.textContent = "Modalità avanzata: usa la chiave personalizzata inserita sotto.";
        sourceHint.style.color = "#bae6fd";
      } else if (token) {
        sourceHint.textContent = "✅ Usa automaticamente il tuo PAT già salvato in questa app (nessun copia-incolla).";
        sourceHint.style.color = "#6ee7b7";
      } else {
        sourceHint.textContent = "⚠️ Salva prima il tuo PAT qui sotto (oppure spunta 'Usa un PAT diverso').";
        sourceHint.style.color = "#fbbf24";
      }
    }
    if (genBtn) genBtn.disabled = !useCustom && !token;
    refreshHomeSetupBanners();
  }
  function bindSettingsInviteUI() {
    document.getElementById("btnVerifyGithubToken")?.addEventListener("click", () => {
      refreshInviteSettingsUI(true);
    });

    document.getElementById("btnSettingsInstallApp")?.addEventListener("click", () => {
      const modal = document.getElementById("settingsModal");
      if (modal) {
        modal.classList.remove("open");
        modal.setAttribute("aria-hidden", "true");
      }
      triggerInstallPromptOrGuide();
    });

    document.getElementById("chkInviteUseCustomPat")?.addEventListener("change", () => {
      refreshInviteSettingsUI(false);
    });

    const btnGen = document.getElementById("btnGenerateFamilyInvite");
    if (btnGen && btnGen.dataset.bound !== "1") {
      btnGen.dataset.bound = "1";
      btnGen.addEventListener("click", async () => {
        const useCustom = Boolean(document.getElementById("chkInviteUseCustomPat")?.checked);
        const customPat = document.getElementById("inviteCustomPatInput")?.value.trim() || "";
        const repoVal = document.getElementById("settingRepo")?.value.trim() || (typeof state !== "undefined" ? state.repo : "");
        const tokenVal = useCustom
          ? customPat
          : ((typeof state !== "undefined" ? state.githubToken : "") || document.getElementById("settingToken")?.value.trim() || "");
        const pinVal = document.getElementById("inviteGenPin")?.value.trim() || "";

        if (!tokenVal) {
          if (typeof showToast === "function") showToast("⚠️ Inserisci prima il tuo GitHub PAT nelle impostazioni.");
          return;
        }
        if (pinVal.length < 4) {
          if (typeof showToast === "function") showToast("⚠️ Scegli un PIN di almeno 4 cifre (es. 1960).");
          document.getElementById("inviteGenPin")?.focus();
          return;
        }

        btnGen.disabled = true;
        btnGen.textContent = "⏳ Cifratura AES-256 in corso...";
        try {
          const { code, url } = await encryptInvitePayload(repoVal, tokenVal, pinVal);
          inviteState.generatedCode = code;
          inviteState.generatedUrl = url;

          const resBox = document.getElementById("inviteGenResult");
          const urlOut = document.getElementById("inviteGeneratedUrlPreview");
          if (urlOut) urlOut.value = url;
          if (resBox) resBox.style.display = "flex";
          if (typeof showToast === "function") showToast("🔗 Link protetto pronto! Invialo su WhatsApp.");
        } catch (err) {
          if (typeof showToast === "function") showToast(`❌ ${err.message}`);
        } finally {
          btnGen.disabled = false;
          btnGen.textContent = "🔗 Genera Link Protetto";
        }
      });
    }

    document.getElementById("btnShareInviteWhatsapp")?.addEventListener("click", async () => {
      if (!inviteState.generatedUrl) return;
      const shareText = `Ecco il link per installare e attivare Vitocal Remote (Casa in Montagna).\nApri il link e usa il PIN a 4 cifre che ti comunico a voce:\n${inviteState.generatedUrl}`;
      if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
        try {
          await navigator.share({
            title: "Vitocal Remote - Attivazione App",
            text: "Apri questo link per attivare l'app Vitocal della casa in montagna (ti dirò il PIN a voce):",
            url: inviteState.generatedUrl,
          });
          return;
        } catch (e) {
          if (e && e.name === "AbortError") return;
        }
      }
      window.open(`https://wa.me/?text=${encodeURIComponent(shareText)}`, "_blank", "noopener");
    });

    document.getElementById("btnCopyInviteUrl")?.addEventListener("click", async () => {
      if (!inviteState.generatedUrl) return;
      const ok = await copyTextReliable(inviteState.generatedUrl);
      if (typeof showToast === "function") showToast(ok ? "📋 Link di invito copiato!" : "⚠️ Copia manuale dalla casella.");
    });

    document.getElementById("btnCopyInviteCode")?.addEventListener("click", async () => {
      if (!inviteState.generatedCode) return;
      const ok = await copyTextReliable(inviteState.generatedCode);
      if (typeof showToast === "function") showToast(ok ? "📋 Chiave cifrata copiata!" : "⚠️ Copia manuale necessaria.");
    });
  }

  function bindOnboardingModalEvents() {
    const modal = document.getElementById("inviteOnboardingModal");
    if (modal && modal.dataset.bound !== "1") {
      modal.dataset.bound = "1";
      document.getElementById("btnCloseInviteModal")?.addEventListener("click", closeOnboardingModal);
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeOnboardingModal();
      });
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && modal.classList.contains("open")) closeOnboardingModal();
      });
    }

    document.getElementById("btnHomeOpenActivation")?.addEventListener("click", () => {
      openOnboardingModal(inviteState.pendingCode ? "unlock" : "paste-unlock");
    });

    document.getElementById("btnHomeInstallApp")?.addEventListener("click", () => {
      triggerInstallPromptOrGuide();
    });

    document.getElementById("btnDismissInstallBanner")?.addEventListener("click", () => {
      localStorage.setItem(INSTALL_DISMISSED_KEY, "1");
      refreshHomeSetupBanners();
    });

    const iosCopyBtn = document.getElementById("btnInviteCopyForIos");
    if (iosCopyBtn && iosCopyBtn.dataset.bound !== "1") {
      iosCopyBtn.dataset.bound = "1";
      iosCopyBtn.addEventListener("click", async () => {
        const codeToCopy = inviteState.pendingCode || extractInviteCodeFromText(document.getElementById("inviteCodeInput")?.value || "");
        if (!codeToCopy) return;
        const ok = await copyTextReliable(codeToCopy);
        const statusEl = document.getElementById("inviteIosCopyStatus");
        if (ok) {
          iosCopyBtn.textContent = "✅ 1. CHIAVE COPIATA!";
          iosCopyBtn.classList.add("is-copied");
          if (statusEl) {
            statusEl.style.display = "block";
            statusEl.textContent = "Perfetto! Ora segui il punto 2 qui sotto per aggiungere l'app alla Home.";
          }
          if (typeof showToast === "function") showToast("✅ Chiave copiata negli appunti!");
        } else if (statusEl) {
          statusEl.style.display = "block";
          statusEl.textContent = "⚠️ Copia manuale non riuscita: premi 'Attiva subito qui in Safari' qui sotto.";
        }
      });
    }

    document.getElementById("btnInviteIosUnlockInSafari")?.addEventListener("click", () => {
      openOnboardingModal("unlock");
    });

    document.getElementById("btnInviteIosSkipInstall")?.addEventListener("click", () => {
      localStorage.setItem(IOS_ONBOARD_SEEN_KEY, "1");
      closeOnboardingModal();
    });

    const pasteBtn = document.getElementById("btnInvitePasteCode");
    if (pasteBtn && pasteBtn.dataset.bound !== "1") {
      pasteBtn.dataset.bound = "1";
      pasteBtn.addEventListener("click", async () => {
        const codeInput = document.getElementById("inviteCodeInput");
        const pinInput = document.getElementById("inviteUnlockPin");
        const statusEl = document.getElementById("inviteUnlockStatus");
        const showPasteMsg = (cls, msg) => {
          if (!statusEl) return;
          statusEl.style.display = "block";
          statusEl.className = `invite-status-msg ${cls}`;
          statusEl.textContent = msg;
        };

        if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.readText === "function") {
          try {
            const clip = await navigator.clipboard.readText();
            const extracted = extractInviteCodeFromText(clip);
            if (extracted) {
              if (codeInput) codeInput.value = extracted;
              inviteState.pendingCode = extracted;
              showPasteMsg("is-info", "✅ Chiave incollata! Ora digita le 4 cifre del PIN qui sotto.");
              if (pinInput) pinInput.focus();
              return;
            }
            if (clip && clip.trim()) {
              if (codeInput) codeInput.value = clip.trim();
              showPasteMsg("is-err", "⚠️ Il testo negli appunti non sembra una chiave Vitocal. Controlla di averla copiata.");
              return;
            }
            showPasteMsg("is-err", "⚠️ Appunti vuoti: torna su WhatsApp/Safari e copia il link o la chiave.");
            return;
          } catch (err) {}
        }

        if (codeInput) {
          codeInput.focus();
          codeInput.select();
        }
        showPasteMsg("is-info", "ℹ️ Tocca dentro la casella sopra e scegli «Incolla», poi inserisci il PIN.");
      });
    }

    document.getElementById("btnInviteUnlockSubmit")?.addEventListener("click", () => {
      handleUnlockSubmit();
    });

    document.getElementById("inviteUnlockPin")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        handleUnlockSubmit();
      }
    });

    document.getElementById("btnInviteAndroidNativeInstall")?.addEventListener("click", () => {
      triggerInstallPromptOrGuide();
    });

    document.getElementById("btnInviteAndroidSkipInstall")?.addEventListener("click", () => {
      closeOnboardingModal();
    });
  }

  function initInviteAndOnboarding() {
    if (inviteState.initialized) return;
    inviteState.initialized = true;

    bindSettingsInviteUI();
    bindOnboardingModalEvents();
    refreshInviteSettingsUI(false);

    const urlCode = getInviteCodeFromLocationHash();
    const info = getDevicePlatformInfo();
    const hasToken = typeof state !== "undefined" && Boolean(state.githubToken);
    const hasBackend = typeof state !== "undefined" && Boolean(state.backendConnected);

    if (urlCode) {
      inviteState.pendingCode = urlCode;
      if (info.isIOS && !info.isStandalone) {
        openOnboardingModal("ios-safari-copy", urlCode);
      } else {
        openOnboardingModal("unlock", urlCode);
      }
      return;
    }

    if (!hasToken && !hasBackend && info.isIOS && info.isStandalone) {
      openOnboardingModal("paste-unlock");
    }
  }

  globalScope.initInviteAndOnboarding = initInviteAndOnboarding;
  globalScope.refreshInviteSettingsUI = refreshInviteSettingsUI;
  globalScope.refreshHomeSetupBanners = refreshHomeSetupBanners;
  globalScope.openOnboardingModal = openOnboardingModal;
  globalScope.VitocalInvite = {
    encryptInvitePayload,
    decryptInviteCode,
    extractInviteCodeFromText,
    verifyGitHubTokenLive,
    getDevicePlatformInfo,
  };
})(typeof window !== "undefined" ? window : globalThis);
