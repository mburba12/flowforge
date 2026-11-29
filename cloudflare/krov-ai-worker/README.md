# Krov AI for the website (Cloudflare Worker, free)

`worker.js` is the website's Krov AI. It runs on Cloudflare Workers AI (free daily
allowance, no card needed) and knows only the public product guide. It never talks to the
Krov WorkAgent app and cannot see any account data.

## Set it up (about 5 minutes, in the Cloudflare dashboard)

1. Cloudflare dashboard → **Workers & Pages** → **Create** → **Create Worker**.
   Name it `krov-ai` → **Deploy** (the sample code is replaced next).
2. **Edit code**: delete everything in the editor, paste the whole of `worker.js`, then
   **Deploy**.
3. Worker → **Settings** → **Bindings** → **Add** → **Workers AI**. Variable name: `AI`
   (exactly). Save.
4. Optional, Worker → **Settings** → **Variables and Secrets** → add:
   * `APP_URL` = the app's public address (for example `https://app.krovworkagent.com`),
     so Krov AI can link to the demo and sign-up.
   * `ALLOWED_ORIGINS` = only if the website moves from `https://krovworkagent.pages.dev`
     (comma-separated, for example `https://krovworkagent.com,https://www.krovworkagent.com`).
5. Copy the Worker's address shown at the top (like `https://krov-ai.<you>.workers.dev`).
   Open it in a browser: it should say `{"name":"Krov AI","ok":true}`.
6. In the website folder, `krov-config.js`: set `window.KROV_AI_URL` to that address, then
   upload the website again (Workers & Pages → the Pages project → **Create deployment**).
   The **✦ Krov AI** button appears on every page.

## Notes

* Model: Llama 3.1 8B on Workers AI. The free allowance covers on the order of a hundred
  or more questions a day; past it, Krov AI says it is busy until the next day (the free
  plan never charges).
* Only the website's own address may use it (browser CORS check), and each visitor is
  limited to 20 questions per 10 minutes.
* After changing the app's guide (`src/flowforge/assistant/guide.md`), rebuild and paste
  again: `python scripts/website/build_krov_ai_worker.py`.
