// Email-code login. An account exists only once the code sent to that address
// has been typed back, so every member's email is confirmed.
(() => {
  const C = window.IW, KEY = "iw.session", live = !!C.supabaseUrl;
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } };
  const save = s => s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY);
  const call = async (path, body, token) => {
    const r = await fetch(`${C.supabaseUrl}/auth/v1/${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", apikey: C.supabaseKey,
                 ...(token ? { authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body || {}) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.msg || d.error_description || "failed"), { status: r.status });
    return d;
  };
  const keep = d => save({ access: d.access_token, refresh: d.refresh_token,
                           exp: Date.now() / 1000 + d.expires_in, email: d.user && d.user.email });
  let pending = null;
  const auth = window.IWAuth = {
    live,
    signedIn: () => !!read(),
    sendCode: email => call("otp", { email, create_user: true }),
    async confirm(email, token) { keep(await call("verify", { type: "email", email, token })); },
    // null when there is no valid session. Files load in parallel, and a refresh
    // token works once, so everyone waits on the same refresh.
    token() { return pending = pending || renew().finally(() => { pending = null; }); },
  };
  async function renew() {
    const s = read();
    if (!s) return null;
    if (s.exp - 60 > Date.now() / 1000) return s.access;
    try { keep(await call("token?grant_type=refresh_token", { refresh_token: s.refresh })); return read().access; }
    catch (e) { if (e.status) save(null); return null; }
  }
  Object.assign(auth, {
    // A members-only file. Live, it comes from the private bucket; in preview,
    // from the local checkout.
    async file(path) {
      if (!live) return fetch(path, { cache: "no-store" });
      const t = await auth.token();
      if (!t) throw new Error("You are not logged in.");
      return fetch(`${C.supabaseUrl}/storage/v1/object/authenticated/members/${path}`,
        { cache: "no-store", headers: { apikey: C.supabaseKey, authorization: `Bearer ${t}` } });
    },
    async logout() {
      const s = read(); save(null);
      if (live && s) await call("logout", {}, s.access).catch(() => {});
      location.href = "./";
    },
  });
  // Members' pages load this script with data-members. Hide first, then check.
  if (document.currentScript.hasAttribute("data-members") && live) {
    const root = document.documentElement;
    root.style.visibility = "hidden";
    auth.token().then(t => t ? root.style.visibility = ""
      : location.replace("./?next=" + location.pathname.split("/").pop() + "#login"));
  }
  addEventListener("click", e => { if (e.target.closest("[data-logout]")) auth.logout(); });
  addEventListener("DOMContentLoaded", () =>
    document.querySelectorAll("[data-tv]").forEach(a => { a.href = C.tradingViewLink; }));
})();
