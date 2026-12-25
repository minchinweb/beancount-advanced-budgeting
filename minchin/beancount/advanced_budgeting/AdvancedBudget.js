// Copyright (c) 2026 William Minchin
// Makes the income slider work. The server does all the arithmetic: this asks for the
// page again with another income, and swaps in the part that depends on it.

const WAIT = 80; // milliseconds to pause before asking, while the slider moves

export default {
  onExtensionPageLoad() {
    const form = document.querySelector(".budget-income");
    const slider = form?.querySelector("input[type=range]");
    const income = form?.querySelector("input[name=income]");
    if (!slider || !income) {
      return;
    }
    slider.hidden = false;

    let timer;
    let request;
    const update = async () => {
      request?.abort();
      request = new AbortController();
      const url = new URL(form.action);
      url.search = new URLSearchParams(new FormData(form)).toString();
      url.searchParams.set("partial", "true");
      try {
        const response = await fetch(url, { signal: request.signal });
        if (!response.ok) {
          throw new Error(`the server answered ${response.status}`);
        }
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const fresh = page.getElementById("budget-period");
        if (fresh) {
          document.getElementById("budget-period")?.replaceWith(fresh);
        }
      } catch (error) {
        if (error.name !== "AbortError") {
          console.error("Budget: could not work out that income:", error);
        }
      }
    };
    slider.addEventListener("input", () => {
      income.value = slider.value;
      clearTimeout(timer);
      timer = setTimeout(update, WAIT);
    });
  },
};
