(() => {
  "use strict";
  window.ozagiaWorkspace = (host, app) => {
    let active = true,
      chosen = null,
      reviewed = null,
      key = null,
      draft = "",
      allRuns = [],
      inspectSeq = 0,
      executeEnabled = false;
    const el = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text !== undefined) n.textContent = text;
      return n;
    };
    const btn = (text, fn, cls = "") => {
      const b = el("button", cls, text);
      b.type = "button";
      b.addEventListener("click", fn);
      return b;
    };
    const box = el("section", "ozagia"),
      head = el("header", "ozagia-head"),
      intro = el("div");
    intro.append(
      el("span", "ozagia-kicker", "OZAGIA WORKSPACE"),
      el("h1", "", app.title || app.id),
      el("p", "", "Project operations and reviewed task runs"),
    );
    const health = el("span", "ozagia-health", "Connecting…"),
      refreshButton = btn("Refresh", refresh, "ozagia-button");
    head.append(intro, health, refreshButton);
    const grid = el("div", "ozagia-grid"),
      side = el("div", "ozagia-column"),
      main = el("div", "ozagia-column");
    const card = (parent, title) => {
      const c = el("article", "ozagia-card");
      c.append(el("h2", "", title));
      parent.append(c);
      return c;
    };
    const pc = card(side, "Projects"),
      projectList = el("div");
    pc.append(projectList);
    const rc = card(side, "Runs"),
      filter = el("input", "ozagia-input");
    filter.type = "search";
    filter.placeholder = "Filter runs";
    filter.setAttribute("aria-label", "Filter runs");
    rc.append(filter);
    const runList = el("div");
    rc.append(runList);
    const dc = card(main, "Run details"),
      details = el(
        "div",
        "ozagia-transcript",
        "Select a run to inspect its details and transcript.",
      );
    dc.append(details);
    const cancelButton = btn("Cancel run", cancel, "ozagia-button danger");
    cancelButton.hidden = true;
    dc.append(cancelButton);
    const qc = card(main, "Pending requests"),
      composer = card(main, "Task composer"),
      task = el("textarea", "ozagia-input");
    main.prepend(composer);
    task.setAttribute("aria-label", "Task");
    task.placeholder = "Describe a task…";
    composer.append(task);
    const previewText = el(
      "div",
      "ozagia-preview",
      "Preview before submitting. Preview does not start a run.",
    );
    const previewButton = btn("Preview", preview, "ozagia-button primary"),
      submitButton = btn("Submit run", submit, "ozagia-button primary");
    submitButton.disabled = true;
    composer.append(previewButton, previewText, submitButton);
    grid.append(side, main);
    box.append(head, grid);
    host.replaceChildren(box);
    const call = async (operation, args = {}) => {
      const r = await fetch(`/invoke/${encodeURIComponent(app.id)}`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Ozma-Action": "1" },
        body: JSON.stringify({
          operation,
          args,
          principal: app.principal,
          revision: app.revision,
        }),
      });
      let data;
      try {
        data = await r.json();
      } catch {
        data = {};
      }
      if (!r.ok)
        throw Error(
          data.error || data.message || `${r.status} ${r.statusText}`,
        );
      return data;
    };
    const fmt = (x) => JSON.stringify(x, null, 2);
    function draw() {
      runList.replaceChildren();
      const term = filter.value.toLowerCase();
      const list = allRuns.filter((x) => fmt(x).toLowerCase().includes(term));
      if (!list.length)
        runList.append(el("p", "ozagia-muted", "No matching runs."));
      list.forEach((x) => {
        const id = x.session || x.id;
        const item = btn(
          `${x.state || x.status || "Run"} · ${id || "—"}`,
          () => inspect(id),
          `ozagia-run${id === chosen ? " active" : ""}`,
        );
        runList.append(item);
      });
    }
    async function inspect(id) {
      if (!id || !active) return;
      chosen = id;
      const seq = ++inspectSeq;
      cancelButton.hidden = true;
      draw();
      try {
        const d = await call("run", { id });
        if (!active || seq !== inspectSeq || chosen !== id) return;
        details.replaceChildren();
        const status = d.status || {};
        const summary = el("div", "ozagia-status");
        summary.append(
          el("strong", "", `Phase: ${status.phase || "Unknown"}`),
          el("span", "", `Active workers: ${status.active_workers ?? 0}`),
          el(
            "span",
            "",
            `Calls: ${status.totals?.calls ?? 0} · Edits: ${status.totals?.edits ?? 0}`,
          ),
        );
        details.append(summary);
        (d.agents || []).forEach((a) =>
          details.append(
            el(
              "p",
              "ozagia-agent",
              `${a.title || "Agent"} · ${a.status || "Unknown"}`,
            ),
          ),
        );
        const transcript = el("div", "ozagia-messages");
        (d.messages || []).forEach((m) => {
          const row = el("article", "ozagia-message");
          row.append(
            el("strong", "", m.role || "Message"),
            el("p", "", m.text || ""),
          );
          transcript.append(row);
        });
        details.append(transcript);
        cancelButton.hidden = !(executeEnabled && d.controls?.cancel);
        draw();
      } catch (e) {
        if (active && seq === inspectSeq) {
          details.textContent = `Could not load run: ${e.message}`;
          cancelButton.hidden = true;
        }
      }
    }
    async function refresh() {
      try {
        const [p, r, q] = await Promise.all([
          call("projects"),
          call("runs"),
          call("requests"),
        ]);
        if (!active) return;
        executeEnabled =
          r.execute_enabled === true &&
          r.available === true &&
          r.can_start !== false;
        health.textContent = `Connected · ${executeEnabled ? "Execution enabled" : "Preview only"}${r.available === false && r.message ? ` · ${r.message}` : ""}`;
        health.className = "ozagia-health connected";
        submitButton.disabled = !executeEnabled || !reviewed?.available;
        projectList.replaceChildren();
        (p.projects || []).forEach((x) => {
          const item = el("div", "ozagia-project");
          item.append(
            el(
              "strong",
              "ozagia-project-name",
              x.project?.name || x.name || x.title || x.id || "Project",
            ),
          );
          if (x.project?.repository)
            item.append(el("span", "ozagia-repository", x.project.repository));
          projectList.append(item);
        });
        if (!p.projects?.length)
          projectList.append(el("p", "ozagia-muted", "No visible projects."));
        allRuns = r.runs || [];
        draw();
        qc.replaceChildren(el("h2", "", "Pending requests"));
        (q.requests || []).forEach((x) =>
          qc.append(el("pre", "ozagia-request", fmt(x))),
        );
        if (!q.requests?.length)
          qc.append(el("p", "ozagia-muted", "No pending requests."));
        if (chosen) await inspect(chosen);
      } catch (e) {
        if (active) {
          health.textContent = `Configuration unavailable · ${e.message}`;
          health.className = "ozagia-health disconnected";
        }
      }
    }
    task.addEventListener("input", () => {
      if (draft !== task.value) {
        draft = task.value;
        reviewed = null;
        key = null;
        submitButton.disabled = true;
        previewText.textContent =
          "Draft changed. Preview again before submitting.";
      }
    });
    async function preview() {
      const value = task.value;
      draft = value;
      if (!value.trim()) {
        previewText.textContent = "Enter a task first.";
        return;
      }
      const requestKey = key || crypto.randomUUID();
      key = requestKey;
      reviewed = null;
      submitButton.disabled = true;
      try {
        const result = await call("preview", {
          request: value,
          idempotency_key: requestKey,
        });
        if (!active || key !== requestKey || task.value !== value) return;
        reviewed = result;
        previewText.replaceChildren(
          el("strong", "", "Preview approval"),
          el("p", "", `Draft: ${value}`),
          el(
            "p",
            "",
            `Model: ${result.inference?.model_override || "Default model"}`,
          ),
          el("p", "", `Approval: ${result.approval || "Review required"}`),
          el("p", "", `Message: ${result.message || "Preview ready"}`),
        );
        submitButton.disabled = !executeEnabled || !result.available;
      } catch (e) {
        if (active && key === requestKey) {
          reviewed = null;
          previewText.textContent = `Preview failed: ${e.message}`;
        }
      }
    }
    async function submit() {
      const captureKey = key,
        captureDraft = draft,
        captureReview = reviewed;
      if (
        !captureKey ||
        !captureReview ||
        !executeEnabled ||
        !captureReview.available ||
        !confirm("Submit the reviewed task?")
      )
        return;
      try {
        const out = await call("submit", {
          request: captureDraft,
          idempotency_key: captureKey,
        });
        if (!active || key !== captureKey || reviewed !== captureReview) return;
        previewText.textContent =
          out.message ||
          `Run submitted${out.session ? ` · ${out.session}` : ""}`;
        reviewed = null;
        submitButton.disabled = true;
        if (out.session) {
          chosen = out.session;
          await refresh();
        }
      } catch (e) {
        if (active && key === captureKey)
          previewText.textContent = `Submit failed: ${e.message}`;
      }
    }
    async function cancel() {
      if (!chosen || cancelButton.hidden) return;
      if (!confirm("Cancel this run?")) return;
      try {
        await call("cancel", { session: chosen });
        if (active) await refresh();
      } catch (e) {
        details.textContent = `Cancel failed: ${e.message}`;
      }
    }
    filter.addEventListener("input", draw);
    const observer = new MutationObserver(() => {
      if (!host.isConnected) {
        active = false;
        observer.disconnect();
        inspectSeq++;
      }
    });
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
    refresh();
  };
})();
