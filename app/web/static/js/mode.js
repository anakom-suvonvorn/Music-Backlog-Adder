// Light or dark before the page draws (loaded as a plain, blocking script in <head>, so there is
// no flash of the wrong colours). Only does anything for Preferences > "Same as my computer":
// then it follows the computer's setting, also when that changes while the page is open.
(function () {
  var root = document.documentElement;
  if (root.getAttribute("data-mode-pref") !== "system") return;
  var dark = window.matchMedia("(prefers-color-scheme: dark)");
  var apply = function () { root.setAttribute("data-mode", dark.matches ? "dark" : "light"); };
  apply();
  dark.addEventListener("change", apply);
})();
