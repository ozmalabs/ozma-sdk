// SPDX-License-Identifier: MIT
(function () {
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  window.showThreads = function (host, threads, send, selectRange) {
    const drafts = new Map();
    host
      .querySelectorAll("textarea[data-draft]")
      .forEach((input) => drafts.set(input.dataset.draft, input.value));
    host.replaceChildren();
    function composer(key, submit) {
      const form = el("form", "editor"),
        input = el("textarea");
      input.dataset.draft = key;
      input.placeholder = "Write a comment";
      input.value = drafts.get(key) || "";
      const button = el("button", "", "Send");
      form.append(input, button);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const body = input.value.trim();
        if (!body) return;
        button.disabled = true;
        try {
          await submit(body);
          const current = host.querySelector(`[data-draft="${key}"]`);
          if (current?.value.trim() === body) current.value = "";
        } catch (error) {
          window.alert(error.message);
        } finally {
          button.disabled = false;
        }
      });
      return form;
    }
    const newKey = "new";
    host.append(composer(newKey, (body) => send("/comment", { body })));
    for (const thread of threads) {
      const card = el("article", "change");
      const passage = el(
        "button",
        "secondary",
        thread.detached ? "Passage unavailable" : thread.quote,
      );
      passage.disabled = !!thread.detached;
      if (!thread.detached)
        passage.addEventListener("click", () =>
          selectRange(thread.start, thread.end),
        );
      const heading = el("div", "change-top");
      heading.append(
        el("span", "", thread.author),
        el("span", "change-state", thread.resolved ? "Resolved" : "Open"),
      );
      card.append(heading, passage);
      for (const message of thread.messages) {
        const row = el("p", "diff");
        row.append(
          el("strong", "", message.author),
          document.createTextNode(": " + message.body),
        );
        card.append(row);
      }
      const actions = el("div", "review"),
        toggle = el(
          "button",
          "secondary",
          thread.resolved ? "Reopen" : "Resolve",
        );
      toggle.addEventListener("click", () =>
        send("/resolve", {
          thread_id: thread.id,
          resolved: !thread.resolved,
        }).catch((e) => window.alert(e.message)),
      );
      actions.append(toggle);
      card.append(actions);
      const key = "reply:" + thread.id;
      card.append(
        composer(key, (body) => send("/reply", { thread_id: thread.id, body })),
      );
      host.append(card);
    }
  };
})();
