"use strict";

const config = window.APP_CONFIG;
const $ = (id) => document.getElementById(id);
const terminal = new Set(["SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED"]);
let pollTimer;
let expiryTimer;

function randomString(bytes = 32) {
  const data = crypto.getRandomValues(new Uint8Array(bytes));
  return base64url(data);
}

function base64url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function login() {
  clearTimeout(pollTimer);
  clearTimeout(expiryTimer);
  $("app").hidden = true;
  $("loading").hidden = false;
  sessionStorage.removeItem("idToken");
  const verifier = randomString();
  const state = randomString();
  sessionStorage.setItem("verifier", verifier);
  sessionStorage.setItem("oauthState", state);
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  const params = new URLSearchParams({
    client_id: config.clientId,
    response_type: "code",
    scope: "openid email",
    prompt: "login",
    redirect_uri: config.redirectUri,
    code_challenge_method: "S256",
    code_challenge: base64url(new Uint8Array(digest)),
    state,
  });
  window.location.assign(config.loginUrl + "/oauth2/authorize?" + params);
}

function tokenClaims(token) {
  const payload = token.split(".")[1];
  if (!payload) throw new Error("認証トークンが不正です。");
  const decoded = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/")));
  if (!Number.isFinite(decoded.exp) || typeof decoded.sub !== "string") throw new Error("認証トークンが不正です。");
  return decoded;
}

async function authenticate() {
  const params = new URLSearchParams(window.location.search);
  if (params.has("error")) {
    history.replaceState(null, "", "/");
    throw new Error("認証に失敗しました: " + (params.get("error_description") || params.get("error")));
  }
  if (params.has("code")) {
    history.replaceState(null, "", "/");
    const verifier = sessionStorage.getItem("verifier");
    const expectedState = sessionStorage.getItem("oauthState");
    sessionStorage.removeItem("verifier");
    sessionStorage.removeItem("oauthState");
    if (!verifier || !expectedState || params.get("state") !== expectedState) {
      throw new Error("認証状態が一致しません。ページを再読み込みしてください。");
    }
    const result = await fetch(config.loginUrl + "/oauth2/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        client_id: config.clientId,
        code: params.get("code"),
        redirect_uri: config.redirectUri,
        code_verifier: verifier,
      }),
    });
    if (!result.ok) throw new Error("認証トークンを取得できませんでした。ページを再読み込みしてください。");
    const tokens = await result.json();
    if (typeof tokens.id_token !== "string") throw new Error("認証トークンがありません。");
    sessionStorage.setItem("idToken", tokens.id_token);
  }
  const token = sessionStorage.getItem("idToken");
  if (!token || tokenClaims(token).exp * 1000 <= Date.now()) {
    await login();
    return false;
  }
  const claims = tokenClaims(token);
  if (sessionStorage.getItem("subject") !== claims.sub) {
    sessionStorage.removeItem("executionId");
    sessionStorage.setItem("subject", claims.sub);
  }
  expiryTimer = setTimeout(() => login().catch(showFatal), claims.exp * 1000 - Date.now());
  return true;
}

function showFatal(error) {
  $("app").hidden = true;
  $("loading").hidden = false;
  $("loading").textContent = error.message || String(error);
}

async function api(path, body) {
  const token = sessionStorage.getItem("idToken");
  if (!token || tokenClaims(token).exp * 1000 <= Date.now()) {
    await login();
    throw new Error("認証の有効期限が切れました。");
  }
  const result = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": token },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (result.status === 401) {
    await login();
    throw new Error("認証の有効期限が切れました。");
  }
  const data = await result.json();
  if (!result.ok) throw new Error(data.error || data.message || `HTTP ${result.status}`);
  return data;
}

async function poll(executionId) {
  try {
    const data = await api("/api/executions/status", { executionId });
    $("status").textContent = data.status;
    if (data.status === "SUCCEEDED") {
      try {
        const result = JSON.parse(data.output);
        $("output").value = JSON.stringify(result.decision ?? result, null, 2);
      } catch (error) {
        $("output").value = data.output;
      }
      if (data.animation) {
        $("animation").src = data.animation;
        $("animation").hidden = false;
      }
      if (data.animationError) $("error").textContent = data.animationError;
    } else if (terminal.has(data.status)) {
      $("error").textContent = [data.error, data.cause].filter(Boolean).join("\n") || "実行が完了しませんでした。";
    }
    if (terminal.has(data.status)) {
      sessionStorage.removeItem("executionId");
      $("run").disabled = false;
    } else {
      pollTimer = setTimeout(() => poll(executionId), 5000);
    }
  } catch (error) {
    $("error").textContent = `状態取得に失敗しました: ${error.message} 「状態を再取得」で再試行できます。`;
    $("retry").hidden = false;
  }
}

async function initialize() {
  if (!await authenticate()) return;
  for (const name of config.devices) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    $("device").appendChild(option);
  }
  $("loading").hidden = true;
  $("app").hidden = false;
  const executionId = sessionStorage.getItem("executionId");
  if (executionId) {
    $("run").disabled = true;
    await poll(executionId);
  }
}

$("run").addEventListener("click", async () => {
  $("error").textContent = "";
  $("output").value = "";
  $("animation").hidden = true;
  $("animation").removeAttribute("src");
  try {
    const prompt = $("state").value;
    if (!prompt.trim()) throw new Error("入力指示を入力してください。");
    if (!$("device").value) throw new Error("MQTT 制御デバイスを選択してください。");
    $("run").disabled = true;
    $("status").textContent = "開始中";
    const data = await api("/api/executions", { prompt, device: $("device").value });
    sessionStorage.setItem("executionId", data.executionId);
    await poll(data.executionId);
  } catch (error) {
    $("status").textContent = "エラー";
    $("error").textContent = error.message;
    $("run").disabled = false;
  }
});

$("retry").addEventListener("click", () => {
  $("retry").hidden = true;
  $("error").textContent = "";
  const executionId = sessionStorage.getItem("executionId");
  if (executionId) poll(executionId);
});

$("logout").addEventListener("click", () => {
  sessionStorage.removeItem("idToken");
  sessionStorage.removeItem("executionId");
  sessionStorage.removeItem("subject");
  const params = new URLSearchParams({ client_id: config.clientId, logout_uri: config.redirectUri });
  window.location.assign(config.loginUrl + "/logout?" + params);
});

initialize().catch(showFatal);
