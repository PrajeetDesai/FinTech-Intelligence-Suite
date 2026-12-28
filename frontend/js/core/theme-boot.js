/* Runs before the first paint: day or night, and where the light comes from. So nothing flashes or jumps. */
(function () {
  const root = document.documentElement;
  let saved = null;
  try {
    saved = localStorage.getItem("fis-theme");
  } catch {
    /* storage can be switched off; the system setting is used instead */
  }
  const dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  if (dark) root.setAttribute("data-theme", "dark");

  // From 6 to 18 the sun crosses from left to right, at night the moon does. Shadows point the other way and are longest when it is low.
  const now = new Date();
  const along = ((now.getHours() + now.getMinutes() / 60 + 18) % 12) / 12;
  root.style.setProperty("--sun-x", (Math.cos(along * Math.PI) * 0.92 || 0.2).toFixed(3));
  root.style.setProperty("--sun-reach", (0.45 + 0.5 * (1 - Math.sin(along * Math.PI))).toFixed(3));

  // the fade between two pages may be skipped, for example when a new page is asked for right away
  const skipped = (event) => event.viewTransition?.ready.catch(() => {});
  addEventListener("pagereveal", skipped);
  addEventListener("pageswap", skipped);
})();
