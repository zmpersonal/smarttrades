// Email-code login. An account exists only once the code sent to that address
// has been typed back, so every member's email is confirmed.
(() => {
  const C = window.IW, KEY = "iw.session", live = !!C.supabaseUrl;
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } };
  const save = s => s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY);
  const call = async (path, body, token) => {
    const r = await fetch(`${C.supabaseUrl}/auth/v1/${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", apikey: C.supabaseAnonKey,
                 ...(token ? { authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body || {}) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.msg || d.error_description || "failed"), { status: r.status });
    return d;
  };
  const keep = d => save({ access: d.access_token, refresh: d.refresh_token,
                           exp: Date.now() / 1000 + d.expires_in, email: d.user && d.user.email });
  const auth = window.IWAuth = {
    live,
    signedIn: () => !!read(),
    sendCode: email => call("otp", { email, create_user: true }),
    async confirm(email, token) { keep(await call("verify", { type: "email", email, token })); },
    async token() {                       // null when there is no valid session
      const s = read();
      if (!s) return null;
      if (s.exp - 60 > Date.now() / 1000) return s.access;
      try { keep(await call("token?grant_type=refresh_token", { refresh_token: s.refresh })); return read().access; }
      catch (e) { if (e.status) save(null); return null; }
    },
    async logout() {
      const s = read(); save(null);
      if (live && s) await call("logout", {}, s.access).catch(() => {});
      location.href = "./";
    },
  };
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
