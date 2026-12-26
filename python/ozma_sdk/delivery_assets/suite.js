(() => {
  "use strict";
  const root = document.getElementById("app");
  if (location.pathname === "/login" && location.search === "?reauth=1")
    history.replaceState(null, "", "/login");
  if (!root) return;
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const button = (label, action, cls = "") => {
    const b = el("button", cls, label);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  };
  const state = {
    plan: null,
    appId: null,
    saving: false,
    generation: 0,
  };
  const request = async (url, options = {}, observeHeaders) => {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
    });
    if (!response.ok) {
      let message = `${response.status} ${response.statusText}`;
      try {
        const data = await response.json();
        message = data.error || data.message || message;
      } catch (_) {}
      const err = new Error(message);
      err.status = response.status;
      throw err;
    }
    observeHeaders?.(response.headers);
    if (response.status === 204) return null;
    const type = response.headers.get("content-type") || "";
    return type.includes("json") ? response.json() : response.blob();
  };
  const actionHeaders = {
    "Content-Type": "application/json",
    "X-Ozma-Action": "1",
  };
  const offline = window.ozmaOffline;
  const localKey = "ozma-device-workspace";
  async function activate(plan) {
    state.stopReadings?.();
    state.stopReadings = null;
    state.plan = plan;
    state.appId = plan.app.id;
    state.generation++;
    state.documentFlush = null;
    state.loadError = null;
    state.value = "";
    state.version = 0;
    state.local = null;
    if (
      localStorage.getItem(localKey) ===
      JSON.stringify([plan.principal, plan.app.id])
    ) {
      const local = await offline.restore(plan.principal, plan.app.id);
      if (local?.dirty || local?.plan.revision === plan.revision)
        state.local = local;
    }
    shell();
  }
  function followReadings(plan, interval, draw) {
    const { workspace } = plan;
    const watch =
      workspace.intent.extensions["org.ozma.workspace-cell/1"].watchReadings ===
      "prefer-owner";
    const channels = new Map();
    function subscribe(readings) {
      const sources = new Set(readings.map((r) => r.source));
      for (const [source, channel] of channels)
        if (!sources.has(source)) {
          channel.close();
          channels.delete(source);
        }
      for (const source of sources) {
        if (channels.has(source)) continue;
        const channel = saveChannel(plan, source);
        if (!channel) continue;
        channels.set(source, channel);
        channel.onmessage = () => {
          if (!document.hidden && navigator.onLine) refresh();
        };
      }
    }
    subscribe(plan.readings);
    const url = new URL("/plan", location.origin);
    url.search = new URLSearchParams({
      app: workspace.id,
      surface: workspace.selected,
      view: "readings",
      ...(watch ? { watch: "1" } : {}),
    });
    let timer, active, cursor;
    function clearReadings(denied = false) {
      cursor = null;
      draw([], denied);
    }
    function pause() {
      clearTimeout(timer);
      active?.abort();
      active = null;
    }
    async function refresh() {
      pause();
      if (document.hidden || !navigator.onLine) {
        clearReadings();
        return;
      }
      const controller = (active = new AbortController());
      let resume = false;
      const deadline = setTimeout(
        () => controller.abort(),
        Math.min(interval, 10000) + (watch ? 5000 : 0),
      );
      try {
        url.searchParams.set("since", cursor || "initial");
        const next = await request(
          url,
          {
            signal: controller.signal,
            cache: "no-store",
          },
          (headers) => {
            resume = watch && headers.get("X-Ozma-Watch") === "resume";
          },
        );
        if (active !== controller) return;
        if (next === null && cursor) return;
        if (
          next.principal !== plan.principal ||
          next.pin !== plan.pin ||
          next.app !== plan.app.id ||
          next.revision !== plan.revision ||
          !Array.isArray(next.readings)
        ) {
          draw([]);
          stop();
          return;
        }
        draw(next.readings);
        subscribe(next.readings);
        cursor = /^[a-f0-9]{64}$/.test(next.cursor) ? next.cursor : null;
      } catch (e) {
        if (active !== controller) return;
        resume = false;
        clearReadings(e.status === 403);
        if ([401, 403, 404].includes(e.status)) stop();
      } finally {
        clearTimeout(deadline);
        if (active === controller) {
          active = null;
          timer = setTimeout(refresh, resume ? 0 : interval);
        }
      }
    }
    function stop() {
      subscribe([]);
      pause();
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("online", refresh);
      window.removeEventListener("offline", refresh);
    }
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("online", refresh);
    window.addEventListener("offline", refresh);
    if (document.hidden || !navigator.onLine) draw([]);
    else timer = setTimeout(refresh, watch ? 0 : interval);
    return stop;
  }
  function shell() {
    root.replaceChildren();
    root.className = "oz-suite";
    const header = el("header", "oz-header");
    const brand = el("div", "oz-brand");
    const mark = el("span", "oz-mark", "O");
    mark.setAttribute("aria-hidden", "true");
    brand.append(mark, el("span", "", "Ozma"));
    const identity = el(
      "span",
      "oz-principal",
      state.plan.principal || "Trusted session",
    );
    const app = state.plan.app;
    const workspace = state.plan.workspace;
    const destination = workspace?.id ?? state.appId;
    const top = el("div", "oz-page-head");
    const title = el("h1", "", workspace?.title || app.title || app.id);
    title.title = `Revision ${state.plan.revision.slice(0, 12)}`;
    top.append(title);
    const style = window.ozmaCommandBar.layoutChoice(root, state.plan.principal);
    header.append(brand, top, style, identity);
    if (state.plan.principal === "guest") {
      const login = el("a", "", "Sign in");
      login.href = "/login";
      header.append(login);
    }
    const layout = el("div", "oz-layout");
    const aside = el("aside", "oz-sidebar");
    aside.setAttribute("aria-label", "Applications");
    for (const app of state.plan.apps || []) {
      const item = button(
        app.title || app.id,
        () => openApp(app.id),
        "oz-nav-item",
      );
      if (app.id === destination) {
        item.classList.add("active");
        item.setAttribute("aria-current", "page");
      }
      aside.append(item);
    }
    if (state.plan.more || state.plan.offset) {
      if (state.plan.offset)
        aside.append(
          button("Previous", () =>
            openApp(destination, state.plan.offset - 100, workspace?.selected),
          ),
        );
      if (state.plan.more)
        aside.append(
          button("Next", () =>
            openApp(destination, state.plan.offset + 100, workspace?.selected),
          ),
        );
    }
    const main = el("main", "oz-main");
    if (workspace) {
      const binding = workspace.intent?.extensions?.["org.ozma.workspace/1"];
      if (
        binding?.selection !== "local-exclusive" ||
        workspace.intent.rules?.length !== 0 ||
        workspace.application?.app_id !== workspace.id ||
        workspace.intent.application?.revision !==
          workspace.application.revision ||
        workspace.application.tasks?.select?.operation !== "select" ||
        !workspace.intent.controls?.some(
          (c) => c.id === binding.control && c.target === "select",
        )
      )
        return showFatal(new Error("Unsupported workspace intent"));
      const switcher = el("nav", "oz-sidebar oz-surfaces");
      switcher.setAttribute("aria-label", workspace.title);
      for (const surface of workspace.surfaces) {
        const item = button(
          surface.title,
          () => {
            if (surface.id !== workspace.selected)
              openApp(destination, state.plan.offset, surface.id);
          },
          "oz-nav-item",
        );
        if (surface.id === workspace.selected) {
          item.classList.add("active");
          item.setAttribute("aria-current", "page");
        }
        switcher.append(item);
      }
      main.append(switcher);
      const policy = workspace.intent.extensions["org.ozma.workspace-cell/1"];
      const follow =
        policy?.when === "visible" &&
        policy.onFailure === "clear" &&
        Number.isInteger(policy.intervalMs) &&
        policy.intervalMs >= 5000 &&
        policy.intervalMs <= 300000;
      if (
        policy?.access === "read" &&
        policy.storage === "transient" &&
        (policy.when === "open" || follow) &&
        state.plan.readings?.length
      ) {
        const strip = el("dl", "oz-readings");
        strip.setAttribute("aria-label", "Linked values");
        const access = el("div");
        access.setAttribute("role", "status");
        const deadlines = [];
        function cancelExpiry() {
          for (const timer of deadlines) clearTimeout(timer);
          deadlines.length = 0;
        }
        const draw = (readings, denied = false) => {
          cancelExpiry();
          strip.replaceChildren();
          strip.hidden = !readings.length;
          // An omitted source or unavailable value says nothing about access.
          access.className = denied ? "oz-notice error" : "";
          access.textContent = denied ? "Access to linked values was denied." : "";
          for (const reading of readings) {
            const pair = el("div");
            const value = el("dd", "", displayReading(reading));
            if (reading.expiresAtMs != null) {
              const remaining = reading.expiresAtMs - Date.now();
              const expire = () => { value.textContent = "Unavailable"; };
              if (remaining <= 0) expire();
              else deadlines.push(setTimeout(expire, remaining));
            }
            pair.append(
              el("dt", "", reading.label),
              value,
              el(
                "small",
                "",
                `${reading.provider === "remote" ? "Remote" : follow ? "Linked" : "At open"} · v${reading.version}`,
              ),
            );
            if (reading.incident) {
              const incident = reading.incident;
              for (const job of [incident.job,...(incident.retainedJobs||[])].filter(Boolean)) {
                const jobId=job.id??incident.id;
                const row=jobId===incident.id?pair:el('details','oz-history');
                if(row!==pair)pair.append(row);
                row.append(el(row===pair?'span':'summary', 'oz-job', job.state === "full"
                  ? "Queue full · Not queued"
                  : `Job ${jobId} · ${job.state} · Attempt ${job.attempt}`));
                if (job.receipt) row.append(el('span','oz-receipt',`${job.receipt.status==='cancelled'?'Cancelled':'Accepted'} by ${job.receipt.provider}`));
                if (job.state==='unknown') row.append(el('small','','Awaiting provider evidence'));
                if (job.state==='failed') row.append(el('small','','Check provider capacity'));
                if (job.canControl && ['pending','suspended'].includes(job.state)) {
                  const feedback=el('span','oz-control-result');
                  feedback.setAttribute('role','status');
                  for (const action of [job.state==='pending'?'suspend':'resume','cancel']) {
                    const body=JSON.stringify({principal:state.plan.principal,workspace:workspace.id,pin:state.plan.pin,binding:reading.id,id:jobId,revision:job.revision,action});
                    const control=button(`${action[0].toUpperCase()+action.slice(1)} job`,async()=>{
                      control.disabled=true;
                      try {
                        const receipt=await request('/maintenance/control',{method:'POST',headers:actionHeaders,body});
                        feedback.textContent=`Job ${receipt.id} · ${receipt.state}`;
                      } catch {feedback.textContent='Change unconfirmed · Refresh before retrying';}
                    });
                    row.append(control);
                  }
                  row.append(feedback);
                }
              }
              if (incident.maintenance) {
                const receipt = incident.maintenance;
                pair.append(el("span", "oz-maintenance", receipt.status === "requested"
                  ? `Maintenance request ${receipt.id} recorded locally`
                  : "Maintenance request withheld"));
              }
              const label = `Incident ${incident.id} · ${incident.status}`;
              const status = el("span", "oz-incident", label + (incident.acknowledged ? " · Acknowledged" : " · Unacknowledged"));
              status.setAttribute("role", "status");
              pair.append(status);
              if (incident.canAcknowledge) {
                const body = JSON.stringify({principal: state.plan.principal, workspace: workspace.id,
                  pin: state.plan.pin, binding: reading.id, id: incident.id});
                const ack = button("Acknowledge", async () => {
                  ack.disabled = true;
                  try {
                    const receipt = await request("/incidents/ack", {method: "POST", headers: actionHeaders, body});
                    if (receipt.id !== incident.id || !receipt.acknowledged) throw new Error();
                    status.textContent = `Incident ${receipt.id} · ${receipt.status} · Acknowledged`;
                    ack.remove();
                  } catch (error) {
                    status.textContent = label + (error.status === 403 ? " · Permission denied" : " · Acknowledgement unconfirmed");
                    ack.disabled = [403,409].includes(error.status);
                  }
                });
                pair.append(ack);
              }
            }
            strip.append(pair);
          }
        };
        draw(state.plan.readings);
        state.stopReadings = cancelExpiry;
        if (follow) {
          const stop = followReadings(
            state.plan,
            policy.intervalMs,
            draw,
          );
          state.stopReadings = () => { stop(); cancelExpiry(); };
          delete state.plan.readings;
        }
        main.append(strip, access);
      }
    }
    const content = el("section", "oz-content");
    main.append(content);
    layout.append(aside, main);
    root.append(header, layout);
    aside
      .querySelector(".active")
      ?.scrollIntoView({ inline: "nearest", block: "nearest" });
    renderApp(content);
  }
  function displayReading({ value, type, measure }) {
    if (value == null) return "Unavailable";
    if (measure?.statistic === "sustained-outside")
      return value === true ? "Sustained" : value === false ? "Not sustained" : "Unavailable";
    if (measure?.statistic === "outside-count")
      return `${value} ${value === "1" ? "sample" : "samples"}`;
    if (type === "quantity") return `${value} ${measure.unit}`;
    if (type === "money") return `${measure.currency} ${value} · ${measure.period}`;
    return value;
  }
  async function openApp(id, offset = state.plan?.offset || 0, surface) {
    if (state.loading || (state.saving && !state.documentFlush)) return;
    const pane = document.querySelector(".oz-draw-pane");
    if (typeof pane?.canLeave === "function" && !(await pane.canLeave()))
      return;
    if (state.documentFlush) {
      state.loading = true;
      root.inert = true;
      try {
        if (!(await state.documentFlush("leave"))) return;
      } finally {
        state.loading = false;
        root.inert = false;
      }
    }
    state.loading = true;
    root.inert = true;
    const url = new URL("/plan", location.origin);
    if (id) url.searchParams.set("app", id);
    if (surface) url.searchParams.set("surface", surface);
    url.searchParams.set("offset", offset);
    try {
      const plan = await request(url);
      await activate(plan);
    } catch (e) {
      if (surface && !e.status && !navigator.onLine) {
        notice(
          root.querySelector(".oz-main"),
          "Reconnect to switch surfaces.",
          "error",
        );
        return;
      }
      if (!e.status && !navigator.onLine && !id) {
        const cached = await offline.lastCollection().catch(() => null);
        if (cached) return activate(cached);
      }
      if (!e.status && !navigator.onLine && localStorage.getItem(localKey)) {
        const local = await offline.restore(
          ...JSON.parse(localStorage.getItem(localKey)),
        );
        if (local && (!id || local.plan.app.id === id))
          return activate(local.plan);
      }
      showFatal(e);
    } finally {
      state.loading = false;
      root.inert = false;
    }
  }
  function showFatal(error) {
    state.stopReadings?.();
    root.replaceChildren();
    root.className = "oz-suite";
    const box = el("div", "oz-error-panel");
    box.append(
      el("h1", "", "Could not load workspace"),
      el("p", "", error.message),
      button("Try again", () => openApp(state.appId)),
    );
    root.append(box);
  }
  function notice(parent, message, kind = "info") {
    parent.append(el("div", `oz-notice ${kind}`, message));
  }
  function card(parent, title, subtitle) {
    const c = el("article", "oz-card");
    const h = el("div", "oz-card-head");
    h.append(el("h2", "", title));
    if (subtitle) h.append(el("span", "oz-muted", subtitle));
    c.append(h);
    parent.append(c);
    return c;
  }
  // Task IDs resolve only to local, fixed adapters. The owner rechecks every request.
  function stateEndpoint(plan, write) {
    const a = plan.app;
    if (a.intent || a.application) {
      const id = write ? "save" : "inspect";
      const task = a.application?.tasks?.[id];
      if (
        task?.contract !== "org.ozma.delivery" ||
        task.revision !== "1" ||
        task.confirmation !== false ||
        task.operation !== (write ? "state.put" : "state.read") ||
        task.permissions?.length !== 1 ||
        task.permissions[0] !== a.kind ||
        !a.intent?.controls?.some(
          (c) => c.target === id && c.activation === "discrete",
        ) ||
        !a.intent.tasks?.some((t) => t.id === id && t.application_task === id)
      )
        throw new Error("Unsupported document task");
    }
    return `/state/${encodeURIComponent(a.id)}`;
  }
  function renderApp(host) {
    const a = state.plan.app;
    let kind = String(a.kind || "").toLowerCase();
    if ("intent" in a || "application" in a) {
      const i = a.intent,
        app = a.application,
        role = i?.content?.[0]?.role;
      const task = app?.tasks?.inspect;
      const adapter = new Map([
        ["rich-text", "writer"],
        ["spreadsheet", "sheets"],
        ["presentation", "slides"],
        ["vector-canvas", "canvas"],
        ["semantic-diagram", "draw"],
        ["plain-text", "notes"],
        ["markdown-text", "markdown"],
        ["address-book", "contacts"],
        ["dated-events", "calendar"],
        ["operations-overview", "admin"],
      ]).get(role);
      if (
        i?.schema !== "org.ozma.interface-intent/1" ||
        i.profile_revision !== "draft-1" ||
        app?.schema !== "org.ozma.application/1" ||
        app.app_id !== a.id ||
        i.application?.id !== a.id ||
        !app.revision ||
        i.application.revision !== app.revision ||
        i.revision !== app.revision ||
        i.rules?.length !== 0 ||
        !Array.isArray(i.groups) ||
        (i.groups.length &&
          !["writer", "sheets", "slides", "draw", "canvas"].includes(
            adapter,
          )) ||
        i.controls?.[0]?.target !== "inspect" ||
        i.tasks?.[0]?.application_task !== "inspect" ||
        task?.contract !== "org.ozma.delivery" ||
        task.revision !== "1" ||
        task.confirmation !== false ||
        task.operation !== (adapter === "admin" ? "overview" : "state.read") ||
        (kind === "document"
          ? a.surface !== role ||
            !["writer", "sheets", "slides", "canvas"].includes(adapter) ||
            !i.extensions?.["org.ozma.document-workspace/1"] ||
            !i.extensions?.["org.ozma.document-save/1"]
          : adapter !== kind)
      )
        return notice(host, "Unsupported inspection intent.", "error");
      kind = adapter;
      host.dataset.intent = i.document_id;
    }
    if (kind === "admin") {
      const c = host;
      return window.ozmaAdmin(c, state.plan, request);
    }
    if (kind === "draw") return drawWorkspace(host);
    if (["writer", "sheets", "slides", "canvas"].includes(kind)) {
      return window.ozmaOffice(host, kind, documentOwner());
    }
    if (kind === "ozagia") {
      if (window.ozagiaWorkspace)
        return window.ozagiaWorkspace(host, {
          id: state.appId,
          title: a.title,
          principal: state.plan.principal,
          revision: state.plan.revision,
        });
      notice(host, "Ozagia workspace unavailable.", "error");
      return;
    }
    if (kind === "calculator") return calculator(host);
    if (kind === "records") {
      const generation = state.generation;
      return window.ozmaForms(host, a, {
        async load() {
          await loadState();
          if (state.loadError || state.generation !== generation)
            throw new Error("State unavailable");
          return JSON.parse(state.value || "[]");
        },
        async save(rows) {
          if (generation !== state.generation) return false;
          return save(JSON.stringify(rows), el("span"));
        },
      });
    }
    if (kind === "notes" || kind === "markdown") {
      const api = documentOwner();
      // Existing private device drafts retain their explicit sync path.
      if (state.local) return legacyDraft(host, kind);
      const cardHost = card(
        host,
        a.title,
        "Your changes are saved to this application",
      );
      return window.ozmaOffice(cardHost, kind, api, (preview, value) =>
        renderMarkdown(preview, value, kind === "notes"),
      );
    }
    if (kind === "contacts" || kind === "calendar")
      return records(host, a, kind);
    if (kind === "files" || kind === "gallery") return resources(host, a, kind);
    if (kind === "dashboard") {
      const c = card(host, "Overview", "Published suite");
      const grid = el("div", "oz-widgets");
      for (const w of a.widgets || []) {
        const item = el("div", "oz-widget");
        item.append(el("span", "oz-muted", w.label), el("strong", "", w.value));
        grid.append(item);
      }
      c.append(grid);
      return;
    }
    if (kind === "monitor" || kind === "report") return invoke(host, a, kind);
    const c = card(host, a.title || "Application");
    notice(c, "This application has no supported view.", "info");
  }
  function documentOwner() {
    const generation = state.generation;
    const plan = state.plan;
    const saveIntent =
      plan.app.intent?.extensions?.["org.ozma.document-save/1"] ??
      plan.legacySave;
    const cache =
      saveIntent?.recovery?.storage === "device-opt-in" &&
      window.isSecureContext &&
      "serviceWorker" in navigator &&
      "indexedDB" in window
        ? offline.collection(plan)
        : null;
    let local,
      observedVersion = 0,
      needsReadback = false,
      unavailable = false;

    // A restored device copy may have been sent before the browser stopped.
    // Recheck the current session and binding before comparing owner state.
    async function verifyBinding(signal) {
      const url = new URL("/plan", location.origin);
      url.searchParams.set("app", plan.workspace?.id ?? plan.app.id);
      if (plan.workspace) url.searchParams.set("surface", plan.workspace.selected);
      const current = await request(url, { cache: "no-store", signal });
      if (
        generation !== state.generation ||
        current.principal !== plan.principal ||
        current.app?.id !== plan.app.id ||
        current.app.kind !== plan.app.kind ||
        current.app.application?.revision !== plan.app.application?.revision ||
        current.pin !== plan.pin ||
        current.revision !== plan.revision ||
        current.workspace?.id !== plan.workspace?.id ||
        current.workspace?.selected !== plan.workspace?.selected
      ) throw Object.assign(new Error("Workspace changed"), { status: 409 });
      return current;
    }
    async function readOwner(signal) {
      const current = await verifyBinding(signal);
      const ticket = local ? await cache.beginRead() : null;
      let owner;
      try {
        owner = await request(stateEndpoint(current, false), { cache: "no-store", signal });
      } finally {
        if (ticket) await cache.observe(owner?.version, false, ticket);
      }
      if (
        generation !== state.generation ||
        !Number.isSafeInteger(owner.version) ||
        owner.version < Math.max(state.version, observedVersion) ||
        typeof owner.value !== "string"
      ) throw new Error("Invalid owner state");
      observedVersion = owner.version;
      if (generation !== state.generation || signal?.aborted)
        throw new Error("Stale workspace");
      return owner;
    }
    async function reconcile(value) {
      const owner = await readOwner();
      if (owner.value === value) {
        state.version = owner.version;
        return { ok: true };
      }
      if (owner.version !== state.version) return { ok: false, conflict: true };
      // The conditional PUT still checks this base in case of a racing edit.
      return null;
    }
    return {
      plan,
      saveIntent,
      withSender(send) {
        if (!local) return send();
        return cache.withSender(send);
      },
      get enabled() {
        return !!local;
      },
      get available() {
        return !!cache && !unavailable;
      },
      async enable(value, dirty) {
        await cache.enable(state.version, value, dirty);
        local = {};
      },
      async remove() {
        await cache.remove();
        local = null;
      },
      checkpoint(value, dirty, conflict, phase) {
        if (generation !== state.generation) throw new Error("Stale workspace");
        return cache.write(state.version, value, dirty, conflict, undefined, phase);
      },
      async load() {
        if (cache) {
          try {
            local = await cache.open();
          } catch {
            unavailable = true;
          }
        }
        if (generation !== state.generation) throw new Error("Stale workspace");
        const incompatible = local && !cache.matches(local);
        let interrupted = false;
        if (local?.sending && !incompatible && local.sending.startsWith("locked:")) {
          const recovered = await cache.recoverSender(local).catch(() => false);
          if (generation !== state.generation) throw new Error("Stale workspace");
          if (!recovered) {
            state.version = local.version;
            return { raw: local.value, dirty: true, conflict: true, blocked: true,
              warning: "Device save unresolved. Download your changes and reopen after checking other tabs." };
          }
          local = recovered;
          interrupted = true;
        }
        if (local && !incompatible) observedVersion = cache.minimumVersion(local);
        if (local?.pendingRead && !incompatible) {
          state.version = local.version;
          return { raw: local.value, dirty: true, conflict: true, blocked: true,
            warning: "Server check interrupted. Download your changes before removing the device copy, or check other tabs and reopen." };
        }
        // An unguarded sender may still be live. Never release it on a timeout
        // or reserve a pending read that could block its receipt checkpoint.
        if (local?.sending && !incompatible) {
          if (navigator.onLine) {
            try {
              const current = await verifyBinding();
              const owner = await request(stateEndpoint(current, false), { cache: "no-store" });
              if (generation !== state.generation) throw new Error("Stale workspace");
              if (Number.isSafeInteger(owner.version) && owner.version >= observedVersion &&
                  owner.version > local.version) {
                await cache.observe(owner.version, true);
                if (owner.value === local.value && typeof owner.value === "string") {
                  await cache.write(owner.version, owner.value, false, false,
                    () => generation === state.generation, "readback");
                  if (generation !== state.generation) throw new Error("Stale workspace");
                  state.version = owner.version;
                  state.value = owner.value;
                  return { raw: owner.value };
                }
              }
            } catch {
              // A failed read or local commit leaves the reservation unresolved.
            }
          }
          if (generation !== state.generation) throw new Error("Stale workspace");
          state.version = local.version;
          return { raw: local.value, dirty: true, conflict: true, blocked: true,
            warning: "Device save unresolved. Download your changes and reopen online after checking other tabs." };
        }
        if (!navigator.onLine && local && !incompatible) {
          needsReadback = true;
          state.version = local.version;
          return {
            raw: local.value,
            dirty: local.dirty,
            conflict: local.conflict,
            stale: !local.dirty && observedVersion > local.version,
          };
        }
        if (interrupted) {
          try {
            const owner = await readOwner();
            state.value = owner.value;
            state.version = owner.version;
          } catch {
            if (generation !== state.generation) throw new Error("Stale workspace");
            state.version = local.version;
            return { raw: local.value, dirty: true, conflict: true, blocked: true,
              warning: "Could not verify the interrupted save. Download your changes and reopen when connected." };
          }
        } else await loadState();
        if (generation !== state.generation || state.loadError)
          throw new Error(state.loadError || "State unavailable");
        if (local && !incompatible && (!Number.isSafeInteger(state.version) ||
            state.version < observedVersion || typeof state.value !== "string")) {
          state.version = local.version;
          return { raw: local.value, dirty: true, conflict: true };
        }
        if (local?.dirty && (incompatible || local.value !== state.value)) {
          const changed = local.version !== state.version;
          if (!incompatible) {
            observedVersion = state.version;
            await cache.observe(observedVersion, changed);
            if (generation !== state.generation) throw new Error("Stale workspace");
          }
          state.version = local.version;
          return {
            raw: local.value,
            dirty: true,
            conflict:
              local.conflict || incompatible || changed,
          };
        }
        if (
          local &&
          (local.dirty || incompatible || local.version !== state.version)
        ) {
          try {
            await cache.write(state.version, state.value, false, false, undefined, "readback");
          } catch {
            unavailable = true;
          }
        }
        return { raw: state.value || "" };
      },
      replacement: readOwner,
      async verifyReplacement(owner, signal) {
        const latest = await readOwner(signal);
        if (latest.version !== owner.version || latest.value !== owner.value)
          throw new Error("Server collection changed");
      },
      async acceptReplacement(owner, current) {
        const valid = () => generation === state.generation && !state.saving && current();
        if (!valid()) throw new Error("Stale replacement");
        if (local) await cache.write(owner.version, owner.value, false, false, valid);
        if (!valid()) throw new Error("Stale replacement");
        state.version = owner.version;
        state.value = owner.value;
        needsReadback = false;
        state.documentFlush = null;
      },
      pending(flush) {
        if (generation !== state.generation) return;
        state.documentFlush = flush;
      },
      async save(value) {
        if (generation !== state.generation || state.saving)
          return { ok: false };
        state.saving = true;
        try {
          if (needsReadback) {
            const result = await reconcile(value);
            if (result) {
              if (result.ok) needsReadback = false;
              return result;
            }
          }
          await putState(value);
          needsReadback = false;
          return { ok: true };
        } catch (e) {
          needsReadback = true;
          return { ok: false, conflict: e.status === 409 };
        } finally {
          state.saving = false;
        }
      },
    };
  }
  function drawWorkspace(host) {
    const generation = state.generation;
    const tabs = el("nav", "oz-draw-tabs");
    tabs.setAttribute("aria-label", "Drawing views");
    const editorHost = el("div", "oz-draw-editor");
    const pane = el("div", "oz-draw-pane");
    const editor = window.ozmaOffice(editorHost, "draw", documentOwner());
    let active = "editor";
    let mounted = null;
    const api = async (operation, args = {}) => {
      if (generation !== state.generation) throw new Error("Stale workspace");
      return request("/invoke/draw", {
        method: "POST",
        headers: actionHeaders,
        body: JSON.stringify({
          principal: state.plan.principal,
          revision: state.plan.revision,
          operation,
          args,
        }),
      });
    };
    const show = async (name) => {
      if (name === active) return;
      if (typeof pane.canLeave === "function" && !(await pane.canLeave()))
        return;
      if (typeof mounted === "function") mounted();
      mounted = null;
      delete pane.canLeave;
      active = name;
      for (const tab of tabs.children)
        tab.setAttribute("aria-pressed", String(tab.dataset.view === active));
      editorHost.hidden = name !== "editor";
      if (name === "editor") host.insertBefore(editorHost, pane);
      else editorHost.remove();
      pane.hidden = name === "editor";
      pane.replaceChildren();
      if (name !== "editor") {
        const mount =
          name === "shared" ? window.ozmaBoards : window.ozmaProjections;
        if (mount) mounted = mount(pane, api) || null;
        else notice(pane, "This view is unavailable.", "error");
      }
    };
    for (const [name, label] of [
      ["editor", "My drawings"],
      ["shared", "Shared boards"],
      ["resources", "Resources"],
    ]) {
      const tab = button(label, () => show(name), "oz-button");
      tab.dataset.view = name;
      tab.setAttribute("aria-pressed", String(name === active));
      tabs.append(tab);
    }
    host.append(tabs, editorHost, pane);
    pane.hidden = true;
    return editor;
  }
  function calculator(host) {
    const c = card(host, "Calculator", "Runs locally in your browser");
    const input = el("input", "oz-input");
    input.type = "text";
    input.inputMode = "decimal";
    input.placeholder = "Enter an arithmetic expression";
    input.setAttribute("aria-label", "Expression");
    const output = el("div", "oz-result", "Result appears here");
    c.append(
      input,
      button(
        "Calculate",
        () => {
          try {
            const v = calculate(input.value);
            output.textContent = String(v);
            output.className = "oz-result";
          } catch (e) {
            output.textContent = e.message;
            output.className = "oz-result oz-bad";
          }
        },
        "oz-primary",
      ),
      output,
    );
  }
  function calculate(s) {
    if (!s.trim() || !/^[\d\s()+\-*/%.]+$/.test(s))
      throw new Error("Use numbers and arithmetic operators only.");
    const tokens = s.match(/\d+(?:\.\d+)?|\.\d+|[()+\-*/%]/g) || [];
    let p = 0;
    if (tokens.join("") !== s.replace(/\s/g, ""))
      throw new Error("Invalid number");
    const expr = () => {
      let x = term();
      while (tokens[p] === "+" || tokens[p] === "-") {
        const op = tokens[p++],
          y = term();
        x = op === "+" ? x + y : x - y;
      }
      return x;
    };
    const term = () => {
      let x = factor();
      while (["*", "/", "%"].includes(tokens[p])) {
        const op = tokens[p++],
          y = factor();
        x = op === "*" ? x * y : op === "/" ? x / y : x % y;
      }
      return x;
    };
    const factor = () => {
      if (tokens[p] === "+" || tokens[p] === "-") {
        const sign = tokens[p++];
        return (sign === "-" ? -1 : 1) * factor();
      }
      if (tokens[p] === "(") {
        p++;
        const x = expr();
        if (tokens[p++] !== ")") throw new Error("Unclosed parenthesis.");
        return x;
      }
      const n = Number(tokens[p++]);
      if (!Number.isFinite(n)) throw new Error("Invalid expression.");
      return n;
    };
    const result = expr();
    if (p !== tokens.length || !Number.isFinite(result))
      throw new Error("Invalid arithmetic expression.");
    return result;
  }
  async function loadState() {
    if (state.local && (!navigator.onLine || state.local.dirty)) {
      state.value = state.local.value;
      state.version = state.local.version;
      return;
    }
    const gen = state.generation;
    try {
      const data = await request(stateEndpoint(state.plan, false));
      if (gen !== state.generation) return;
      state.version = data.version;
      state.value = data.value || "";
      if (state.local)
        await offline.remember(state.plan, state.version, state.value);
    } catch (e) {
      if (gen === state.generation) state.loadError = e.message;
    }
  }
  async function legacyDraft(host, kind) {
    const c = card(
      host,
      kind === "notes" ? "Notes" : "Markdown",
      "Previous offline copy. Sync or clear this copy to resume editing.",
    );
    const status = el("span", "oz-save-status", "Loading…");
    c.querySelector(".oz-card-head").append(status);
    await loadState();
    if (!c.isConnected) return;
    const area = el("textarea", "oz-editor");
    area.readOnly = true;
    area.setAttribute("aria-label", "Document text");
    area.placeholder =
      kind === "notes" ? "Write a note…" : "# Write in Markdown…";
    area.value = state.value;
    const preview = el("div", "oz-preview");
    c.append(area, el("h3", "oz-preview-title", "Preview"), preview);
    if (state.loadError) {
      area.disabled = true;
      return notice(
        c,
        `Unable to load saved content: ${state.loadError}`,
        "error",
      );
    }
    status.textContent = "Saved";
    if ("serviceWorker" in navigator && window.isSecureContext) {
      const plan = state.plan;
      if (state.local.dirty) status.textContent = "Local draft";
      c.append(
        button("Sync draft", async () => {
          if (await offline.sync(plan)) {
            localStorage.removeItem(localKey);
            await activate(plan);
          } else
            status.textContent =
              "No sync. Check connection, access or version. Draft retained.";
        }),
        button("Clear offline copy", async () => {
          if (!confirm("Discard local drafts and remove the offline copy?"))
            return;
          await offline.clear(plan);
          localStorage.removeItem(localKey);
          location.reload();
        }),
      );
    }
    renderMarkdown(preview, area.value, kind === "notes");
  }
  function saveChannel(plan, source) {
    if (
      plan.workspace?.intent.extensions["org.ozma.workspace-cell/1"]
        ?.notifyOnSave !== "same-origin"
    )
      return;
    try {
      return new BroadcastChannel(
        JSON.stringify([
          "ozma-save",
          plan.principal,
          plan.pin,
          plan.workspace.id,
          source,
        ]),
      );
    } catch {
      return;
    }
  }
  async function putState(value) {
    const result = await request(stateEndpoint(state.plan, true), {
      method: "PUT",
      headers: actionHeaders,
      body: JSON.stringify({
        version: state.version,
        value,
        principal: state.plan.principal,
        revision: state.plan.revision,
      }),
    });
    state.version = result.version;
    const channel = saveChannel(state.plan, state.plan.workspace?.selected);
    if (channel) {
      try {
        channel.postMessage(null);
      } catch {
      } finally {
        channel.close();
      }
    }
  }
  async function save(value, status) {
    if (state.saving) return false;
    state.saving = true;
    root.inert = true;
    status.textContent = "Saving…";
    try {
      await putState(value);
      status.textContent = "Saved";
      return true;
    } catch (e) {
      status.textContent =
        e.status === 409
          ? "Conflict — reload to resolve"
          : `Save failed: ${e.message}`;
      status.classList.add("oz-bad");
    } finally {
      state.saving = false;
      root.inert = false;
    }
  }
  function renderMarkdown(parent, text, plain) {
    parent.replaceChildren();
    if (plain) {
      for (const line of text.split("\n"))
        parent.append(el("p", "", line || "\u00a0"));
      return;
    }
    for (const line of text.split("\n")) {
      let m;
      if (!line.trim()) continue;
      if ((m = /^(#{1,3})\s+(.+)$/.exec(line)))
        parent.append(el(`h${m[1].length}`, "", m[2]));
      else if (/^[-*]\s+/.test(line)) {
        const li = el("li", "", line.replace(/^[-*]\s+/, ""));
        parent.append(li);
      } else if (/^>\s?/.test(line))
        parent.append(el("blockquote", "", line.replace(/^>\s?/, "")));
      else parent.append(el("p", "", line));
    }
  }
  async function records(host, app, kind) {
    const c = card(host, app.title, "Private records");
    await loadState();
    if (!c.isConnected) return;
    if (state.loadError) return notice(c, state.loadError, "error");
    const items = JSON.parse(state.value || "[]");
    const label = el("input", "oz-input"),
      value = el("input", "oz-input"),
      status = el("span", "oz-save-status"),
      list = el("div", "oz-records");
    label.placeholder = kind === "contacts" ? "Name" : "Event";
    value.placeholder = "Phone or email";
    if (kind === "calendar") value.type = "date";
    function render() {
      list.replaceChildren();
      items.forEach((item, i) => {
        const row = el("div", "oz-record");
        row.append(
          el("strong", "", item.label),
          el("span", "", item.value),
          button("Remove", async () => {
            const copy = items.slice();
            copy.splice(i, 1);
            if (await save(JSON.stringify(copy), status)) {
              items.splice(i, 1);
              render();
            }
          }),
        );
        list.append(row);
      });
    }
    c.append(
      label,
      value,
      button(
        "Add",
        async () => {
          if (!label.value.trim() || !value.value.trim()) return;
          const item = { label: label.value, value: value.value };
          if (await save(JSON.stringify([...items, item]), status)) {
            items.push(item);
            label.value = value.value = "";
            render();
          }
        },
        "oz-primary",
      ),
      status,
      list,
    );
    render();
  }
  function safeResource(app, path) {
    return `/resource/${encodeURIComponent(app)}/${String(path).split("/").map(encodeURIComponent).join("/")}`;
  }
  function resources(host, app, kind) {
    const c = card(
      host,
      kind === "gallery" ? "Gallery" : "Files",
      "Application resources",
    );
    const list = el("div", kind === "gallery" ? "oz-gallery" : "oz-file-list");
    for (const file of app.files || []) {
      const url = safeResource(app.id, file.path);
      if (kind === "gallery") {
        const figure = el("figure", "oz-image");
        const img = document.createElement("img");
        img.src = url;
        img.alt = file.path;
        img.loading = "lazy";
        figure.append(img, el("figcaption", "", file.path));
        list.append(figure);
      } else {
        const row = el("div", "oz-file-row");
        const link = el("a", "", file.path);
        link.href = url;
        link.rel = "noopener";
        row.append(link, el("span", "oz-muted", formatSize(file.size)));
        list.append(row);
      }
    }
    if (!list.childNodes.length) notice(c, "No files available.", "info");
    else c.append(list);
  }
  function formatSize(n) {
    if (!Number.isFinite(Number(n))) return "";
    let x = Number(n),
      i = 0;
    const units = ["B", "KB", "MB", "GB"];
    while (x >= 1024 && i < units.length - 1) {
      x /= 1024;
      i++;
    }
    return `${x.toFixed(i ? 1 : 0)} ${units[i]}`;
  }
  async function invoke(host, app, kind) {
    const c = card(
      host,
      kind === "monitor" ? "Monitor" : "Report",
      "Request a fresh result",
    );
    const out = el("pre", "oz-output", "No result yet.");
    c.append(
      button(
        kind === "monitor" ? "Refresh status" : "Generate report",
        async (e) => {
          e.target.disabled = true;
          out.textContent = "Working…";
          try {
            const data = await request(
              `/invoke/${encodeURIComponent(app.id)}`,
              { method: "POST", headers: actionHeaders, body: "{}" },
            );
            out.textContent =
              typeof data === "string" ? data : JSON.stringify(data, null, 2);
          } catch (err) {
            out.textContent = `Request failed: ${err.message}`;
          } finally {
            e.target.disabled = false;
          }
        },
        "oz-primary",
      ),
      out,
    );
  }
  window.addEventListener("online", () => state.documentFlush?.("reconnect"));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) state.documentFlush?.("hidden");
  });
  window.addEventListener("beforeunload", (e) => {
    if (state.documentFlush || state.saving) {
      state.documentFlush?.("close");
      e.preventDefault();
      e.returnValue = "";
    }
  });
  openApp(null);
})();
