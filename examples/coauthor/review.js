// SPDX-License-Identifier: MIT
(function () {
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  window.showReview = function (host, changes, review, bulk) {
    const authorValue = host.querySelector("[data-review-author]")?.value || "";
    const statusValue =
      host.querySelector("[data-review-status]")?.value || "all";
    host.replaceChildren();
    const toolbar = el("div", "review");
    const authors = [...new Set(changes.map((c) => c.author))];
    const author = el("select");
    author.dataset.reviewAuthor = "";
    const allAuthors = el("option", "", "All authors");
    allAuthors.value = "";
    author.append(allAuthors);
    authors.forEach((name) => {
      const o = el("option", "", name);
      o.value = name;
      author.append(o);
    });
    author.value = authors.includes(authorValue) ? authorValue : "";
    const status = el("select");
    status.dataset.reviewStatus = "";
    [
      ["all", "All statuses"],
      ["pending", "Pending"],
      ["accepted", "Accepted"],
      ["rejected", "Rejected"],
      ["conflicted", "Conflicted"],
    ].forEach(([v, t]) => {
      const o = el("option", "", t);
      o.value = v;
      status.append(o);
    });
    status.value = [
      "all",
      "pending",
      "accepted",
      "rejected",
      "conflicted",
    ].includes(statusValue)
      ? statusValue
      : "all";
    toolbar.append(author, status);
    author.setAttribute("aria-label", "Filter by author");
    status.setAttribute("aria-label", "Filter by status");
    for (const filter of [author, status])
      filter.onchange = () => window.showReview(host, changes, review, bulk);
    toolbar.style.flexWrap = "wrap";
    const list = el("div", "changes");
    const filtered = changes.filter(
      (c) =>
        (!author.value || c.author === author.value) &&
        (status.value === "all" || c.status === status.value),
    );
    const pending = filtered.filter((c) => c.status === "pending");
    if (pending.length)
      for (const [decision, label] of [
        ["accepted", "Accept all"],
        ["rejected", "Reject all"],
      ]) {
        const button = el(
          "button",
          decision === "rejected" ? "danger" : "",
          label,
        );
        button.addEventListener("click", () => {
          if (window.confirm(`${label} ${pending.length} filtered changes?`))
            bulk(
              pending.map((c) => c.id),
              decision,
            );
        });
        toolbar.append(button);
      }
    host.append(toolbar);
    for (const c of filtered) {
      const card = el("article", "change"),
        top = el("div", "change-top");
      top.append(
        el("span", "", c.author),
        el("span", "change-state", c.status),
      );
      card.append(top);
      const diff = el("div", "diff");
      if (c.before != null && c.before !== "")
        diff.append(el("del", "", c.before));
      if (c.after != null && c.after !== "")
        diff.append(el("ins", "", c.after));
      card.append(diff);
      if (c.reviewer) card.append(el("small", "", `Reviewed by ${c.reviewer}`));
      if (c.status === "pending" || c.status === "conflicted") {
        const actions = el("div", "review");
        for (const [decision, label] of c.status === "conflicted"
          ? [["rejected", "Reject"]]
          : [
              ["accepted", "Accept"],
              ["rejected", "Reject"],
            ]) {
          const button = el(
            "button",
            decision === "rejected" ? "danger" : "",
            label,
          );
          button.addEventListener("click", () => review(c.id, decision));
          actions.append(button);
        }
        card.append(actions);
      }
      list.append(card);
    }
    if (!filtered.length)
      list.append(el("p", "empty", "No changes match these filters."));
    host.append(list);
  };
})();
