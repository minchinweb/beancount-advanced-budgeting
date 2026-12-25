// Copyright (c) 2026 William Minchin
// Makes the income slider and the editor work. The server does all the arithmetic, and
// all the checks.

const CELLS = "input, select"; // in each row of the editor
const WAIT = 80; // milliseconds to pause before asking, while the slider moves

// Asks for the page again with another income, and swaps in the part that depends on it.
function setUpSlider() {
  const form = document.querySelector("form.budget-income:has(input[type=range])");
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
}

// Offers accounts for the one being typed. A browser's own list can't do this for a cell
// that holds several.
function setUpChoices(body) {
  const menu = document.getElementById("budget-choices");
  const choices = JSON.parse(menu.dataset.choices);
  let input = null; // the cell that the menu is open for
  let picked = -1;

  const close = () => {
    input?.setAttribute("aria-expanded", "false");
    input?.removeAttribute("aria-activedescendant");
    input = null;
    menu.hidden = true;
  };
  const pick = (index) => {
    picked = index;
    [...menu.children].forEach((item, at) => {
      item.setAttribute("aria-selected", String(at === index));
    });
    const item = menu.children[index];
    item?.scrollIntoView({ block: "nearest" });
    if (item) {
      input.setAttribute("aria-activedescendant", item.id);
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  };
  // Accounts can have several, so only the last one is being typed.
  const split = (cell) => {
    const at = cell.name === "accounts" ? cell.value.lastIndexOf(",") + 1 : 0;
    return [cell.value.slice(0, at), cell.value.slice(at).trim()];
  };
  const accept = (account) => {
    const [before] = split(input);
    input.value = before ? `${before} ${account}` : account;
    close();
  };
  const rank = (account, typed) => {
    const name = account.toLowerCase();
    if (name === typed) return 0;
    if (name.startsWith(typed)) return 1;
    if (name.includes(`:${typed}`)) return 2;
    return name.includes(typed) ? 3 : null;
  };
  const open = (cell) => {
    close();
    const [before, text] = split(cell);
    const typed = text.toLowerCase();
    if (typed === "none") {
      return;
    }
    const used = before.split(",").map((account) => account.trim());
    const found = choices[cell.name]
      .filter((account) => !used.includes(account))
      .map((account) => [rank(account, typed), account])
      .filter(([score]) => score !== null)
      .sort(([a], [b]) => a - b); // otherwise they stay in order
    if (!found.length || (found.length === 1 && found[0][1] === text)) {
      return;
    }
    input = cell;
    menu.replaceChildren(
      ...found.map(([, account], index) => {
        const item = document.createElement("li");
        item.id = `budget-choice-${index}`;
        item.setAttribute("role", "option");
        item.textContent = account;
        return item;
      }),
    );
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
    const cellBox = cell.getBoundingClientRect();
    const isLow = cellBox.bottom + menu.offsetHeight > window.innerHeight;
    menu.style.left = `${cellBox.left}px`;
    menu.style.minWidth = `${cellBox.width}px`;
    menu.style.top = `${isLow ? cellBox.top - menu.offsetHeight : cellBox.bottom}px`;
    // Nothing is picked until you type, so that Tab only moves on.
    pick(typed ? 0 : -1);
  };

  body.addEventListener("input", (event) => {
    if (choices[event.target.name]) {
      open(event.target);
    }
  });
  body.addEventListener("click", (event) => {
    if (choices[event.target.name] && !input) {
      open(event.target);
    }
  });
  body.addEventListener("focusout", close);
  body.addEventListener("keydown", (event) => {
    if (!choices[event.target.name] || event.isComposing) {
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!input) {
        open(event.target);
      } else {
        const count = menu.children.length;
        const from = picked < 0 && event.key === "ArrowUp" ? 0 : picked;
        pick((from + (event.key === "ArrowDown" ? 1 : -1) + count) % count);
      }
    } else if (input && (event.key === "Enter" || event.key === "Tab")) {
      if (picked >= 0) {
        if (event.key === "Enter") {
          event.preventDefault();
        }
        accept(menu.children[picked].textContent);
      }
    } else if (input && event.key === "Escape") {
      close();
    }
  });
  menu.addEventListener("mousedown", (event) => {
    event.preventDefault(); // stay in the cell
    const item = event.target.closest("li");
    if (item && event.button === 0) {
      accept(item.textContent);
    }
  });
  // It would stay behind if the page moved.
  for (let item = body.parentElement; item; item = item.parentElement) {
    item.addEventListener("scroll", close);
  }
}

function setUpEditor() {
  const grid = document.querySelector(".budget-editor");
  if (!grid) {
    return;
  }
  const body = grid.querySelector("tbody");
  const problem = document.getElementById("budget-edit-error");
  const save = document.getElementById("budget-save");

  const addRow = () => {
    const template = document.getElementById("budget-new-row");
    const row = template.content.querySelector("tr").cloneNode(true);
    body.append(row);
    return row;
  };
  // A thicker line wherever the tier changes. An empty tier is the same as the row above.
  const markTiers = () => {
    let above;
    for (const row of body.rows) {
      const tier = row.querySelector("input[name=tier]").value.trim() || above;
      row.classList.toggle("new-tier", above !== undefined && tier !== above);
      above = tier;
    }
  };
  markTiers();
  body.addEventListener("input", markTiers);
  setUpChoices(body);

  const show = (message) => {
    problem.textContent = message;
    problem.hidden = !message;
  };

  document.getElementById("budget-add").addEventListener("click", () => {
    addRow().querySelector("input").focus();
  });

  body.addEventListener("click", (event) => {
    const row = event.target.closest("tr");
    if (event.target.closest(".remove")) {
      row.remove();
    } else if (event.target.closest(".up")) {
      row.previousElementSibling?.before(row);
    }
    markTiers();
  });

  // Spreadsheets copy cells with tabs between them, and a new line for each row.
  body.addEventListener("paste", (event) => {
    const text = event.clipboardData.getData("text/plain").replace(/\r?\n$/, "");
    if (!/[\t\n]/.test(text) || !event.target.matches("input")) {
      return;
    }
    event.preventDefault();
    let row = event.target.closest("tr");
    const first = [...row.querySelectorAll(CELLS)].indexOf(event.target);
    const unknown = [];
    for (const line of text.split(/\r?\n/)) {
      row ??= addRow();
      const cells = [...row.querySelectorAll(CELLS)].slice(first);
      line.split("\t").forEach((text, index) => {
        const cell = cells[index];
        if (cell?.matches("select")) {
          const kind = text.trim().toLowerCase();
          if ([...cell.options].some((option) => option.value === kind)) {
            cell.value = kind;
          } else {
            unknown.push(text.trim());
          }
        } else if (cell && !cell.readOnly) {
          cell.value = text.trim();
        }
      });
      row = row.nextElementSibling;
    }
    show(unknown.length ? `These aren't types, so they weren't pasted: ${unknown.join(", ")}` : "");
    markTiers();
  });

  const readRows = () =>
    [...body.rows].map((row) => {
      const cells = [...row.querySelectorAll(CELLS)].map((cell) => [cell.name, cell.value]);
      const index = row.dataset.index === undefined ? null : Number(row.dataset.index);
      return { ...Object.fromEntries(cells), index };
    });

  // Going to another one would lose what you've typed, so that takes a second try.
  const opened = JSON.stringify(readRows());
  const unsaved = document.getElementById("budget-unsaved");
  let warned = "";
  for (const item of document.querySelectorAll(".budget-leave")) {
    item.addEventListener(item.matches("form") ? "submit" : "click", (event) => {
      const now = JSON.stringify(readRows());
      if (now !== opened && now !== warned) {
        event.preventDefault();
        event.stopPropagation();
        warned = now;
        unsaved.hidden = false;
      }
    });
  }

  save.addEventListener("click", async () => {
    show("");
    save.disabled = true;
    const rows = readRows();
    const { budget, edit, from, version } = grid.dataset;
    try {
      const response = await fetch(grid.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ budget, edit, from, version, rows }),
      });
      if (response.status === 401) {
        throw new Error("Fava is read-only, so it can't save.");
      }
      const answer = await response.json();
      if (!response.ok) {
        throw new Error(answer.error);
      }
      window.location.assign(grid.dataset.done);
    } catch (error) {
      show(`This wasn't saved. ${error.message}`);
      save.disabled = false;
    }
  });
}

export default {
  onExtensionPageLoad() {
    setUpSlider();
    setUpEditor();
  },
};
