(() => {
  "use strict";
  function requireBinding(ok) {
    if (!ok) throw new Error("Unsupported command binding");
  }
  function resolve({ app, legacyCommands }) {
    const { intent, application } = app;
    if (!intent?.groups?.length) {
      const { groups, labels, confirmation, richTextOnly } = legacyCommands;
      return groups.map(({ id, label, members }) => ({
        id,
        label,
        commands: members
          .filter((k) => app.kind === "writer" || !richTextOnly.includes(k))
          .map((k) => ({
            id: k,
            label: labels[k],
            confirmation: confirmation.includes(k),
          })),
      }));
    }
    const labels = intent.extensions["org.ozma.command-bar/1"].labels;
    const controls = new Map(intent.controls.map((c) => [c.id, c]));
    requireBinding(controls.size === intent.controls.length);
    return intent.groups.map(({ id, members, relations }) => {
      requireBinding(relations.length === 1 && relations[0] === "affinity");
      return {
        id,
        label: labels[id],
        commands: members.map((key) => {
          const c = controls.get(key),
            save = key === "commit";
          const task = application.tasks[c.target];
          requireBinding(
            c.activation === "discrete" &&
              c.cadence === "one-shot" &&
              c.target === (save ? "save" : `document.${key}`) &&
              intent.tasks.some(
                (t) => t.id === c.target && t.application_task === c.target,
              ) &&
              task.contract ===
                (save ? "org.ozma.delivery" : "org.ozma.document") &&
              task.revision === "1" &&
              task.operation === (save ? "state.put" : key) &&
              task.confirmation === (key === "delete") &&
              (save || task.permissions.length === 0),
          );
          return {
            id: key,
            label: labels[key],
            confirmation: task.confirmation,
          };
        }),
      };
    });
  }
  function mount(groups, slots, handlers, confirm) {
    const buttons = new Map(),
      seen = new Set();
    for (const group of groups) {
      requireBinding(
        slots.has(group.id) &&
          !seen.has(group.id) &&
          group.commands.length &&
          group.label,
      );
      seen.add(group.id);
      for (const cmd of group.commands) {
        const handler = handlers.get(cmd.id);
        requireBinding(
          handler &&
            !buttons.has(cmd.id) &&
            typeof cmd.label === "string" &&
            cmd.label.length,
        );
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = cmd.label;
        b.dataset.command = cmd.id;
        const invoke = () => {
          if (b.disabled) return;
          if (!cmd.confirmation || confirm(cmd)) handler();
        };
        b.addEventListener("click", invoke);
        b.invokeCommand = invoke;
        buttons.set(cmd.id, b);
      }
    }
    requireBinding(buttons.size === handlers.size && seen.size === slots.size);
    for (const group of groups) {
      const slot = slots.get(group.id);
      slot.setAttribute("aria-label", group.label);
      slot.append(...group.commands.map((c) => buttons.get(c.id)));
    }
    return buttons;
  }
  function operations({ app }, groups) {
    const profile = app.intent?.extensions?.["org.ozma.document-operations/1"];
    const families = new Map(),
      specs = new Map(),
      callbacks = new Map();
    const family = (name) => families.get(name) || [];
    function add(name, id) {
      requireBinding(typeof name === "string" && name.length && !specs.has(id));
      families.set(name, [...family(name), id]);
    }
    for (const group of groups)
      for (const item of group.commands) {
        const legacy =
          {
            bold: "font",
            italic: "font",
            heading: "paragraph",
            list: "paragraph",
            undo: "history",
            redo: "history",
            commit: "persistence",
          }[item.id] || "file";
        add(profile ? profile.families[item.id] : legacy, item.id);
        specs.set(item.id, item);
      }
    const byOperation = new Map();
    if (profile) {
      requireBinding(
        Array.isArray(profile.operations) &&
          [undefined, 2, 3, 4, 5].includes(profile.edition) &&
          Object.keys(profile.families).length === specs.size,
      );
      for (const spec of profile.operations) {
        const target = `surface.${spec.id}`;
        const task = app.application.tasks[target];
        const controls = app.intent.controls.filter((c) => c.id === spec.id);
        const c = controls[0];
        const rangeAction =
          profile.edition >= 4 &&
          [
            "font-size",
            "font-family",
            "align-left",
            "align-center",
            "align-right",
            "indent-paragraph",
            "outdent-paragraph",
            "suggest",
          ].includes(spec.operation);
        const expectedArgs =
          spec.family === "context"
            ? ["id"]
            : spec.subject === "cell-range"
              ? ["row", "column", "endRow", "endColumn"]
              : rangeAction
                ? ["start", "end"]
                : [];
        if (
          rangeAction &&
          ["font-size", "font-family", "suggest"].includes(spec.operation)
        )
          expectedArgs.push("value");
        const args = c?.arguments ?? [];
        if (spec.subject === "shape-set") expectedArgs.push("ids");
        requireBinding(
          controls.length === 1 &&
            Array.isArray(args) &&
            args.length === expectedArgs.length &&
            args.every(
              (arg, index) =>
                arg.name === expectedArgs[index] &&
                arg.type ===
                  (arg.name === "ids"
                    ? "string-list"
                    : arg.name === "value"
                      ? "string"
                      : "integer"),
            ) &&
            c.target === target &&
            c.activation === "discrete" &&
            c.cadence === "one-shot" &&
            c.feedback.source === "local" &&
            c.feedback.kind === "preview" &&
            task.contract === "org.ozma.document-surface" &&
            task.operation === spec.operation &&
            task.revision === "1" &&
            task.confirmation ===
              [
                "delete-slide",
                "restore-version",
                "accept",
                "reject",
                "delete-row",
                "delete-column",
              ].includes(spec.operation) &&
            task.permissions.length === 0 &&
            app.intent.tasks.some(
              (t) =>
                t.id === target &&
                t.application_task === target &&
                t.phase === "editing",
            ) &&
            !byOperation.has(spec.operation) &&
            typeof spec.label === "string" &&
            spec.label.length,
        );
        add(spec.family, spec.id);
        specs.set(spec.id, spec);
        byOperation.set(spec.operation, spec);
      }
      requireBinding(
        Object.keys(app.application.tasks).filter((k) =>
          k.startsWith("surface."),
        ).length === byOperation.size,
      );
    }
    function bind(operation, callback, selection) {
      if (!operation || !profile) return callback;
      const spec = byOperation.get(operation);
      requireBinding(spec && typeof callback === "function");
      const invoke = (...args) => {
        if (callbacks.get(spec.id) !== invoke) return;
        let question = `${spec.label}?`;
        if (spec.subject === "shape-set") {
          const ids = selection();
          if (
            !Array.isArray(ids) ||
            ids.length < 2 ||
            ids.length > 256 ||
            new Set(ids).size !== ids.length ||
            ids.some((id) => typeof id !== "string" || !id || id.length > 128)
          )
            return;
          args = [Object.freeze([...ids])];
        }
        if (spec.subject === "cell-range") {
          const range = selection();
          if (!range) return;
          const { row, column, endRow, endColumn } = range;
          if (
            ![row, column, endRow, endColumn].every(Number.isSafeInteger) ||
            row < 0 ||
            column < 0 ||
            endRow < row ||
            endColumn < column ||
            endRow >= 500 ||
            endColumn >= 100
          )
            return;
          args = [Object.freeze({ row, column, endRow, endColumn })];
          const [start, end] =
            operation === "delete-row" ? [row, endRow] : [column, endColumn];
          question = `${spec.label} ${start + 1}–${end + 1}?`;
        }
        if (
          spec.family === "context" &&
          (args.length !== 1 || !Number.isSafeInteger(args[0]) || args[0] < 1)
        )
          return;
        if (
          app.application.tasks[`surface.${spec.id}`].confirmation &&
          !window.confirm(
            spec.family === "context"
              ? `${spec.label} ${spec.subject === "suggestion" ? "suggestion" : "version"} #${args[0]}?`
              : question,
          )
        )
          return;
        return callback(...args);
      };
      callbacks.set(spec.id, invoke);
      return invoke;
    }
    bind.supports = (operation) => byOperation.has(operation);
    return { family, specs, callbacks, bind };
  }
  // The host admits the records and owns task execution. No application kind
  // or operation name is used to choose a presentation.
  function present(
    host,
    records,
    {
      principal,
      authorize,
      dispatch,
      confirm,
      content,
      rules,
      state = {},
      models = {},
      commitModel,
      selections = {},
      onSelection,
      preference,
      onLayout,
      projection,
      profile = "auto",
    } = {},
  ) {
    const { application: app, intent } = JSON.parse(JSON.stringify(records));
    requireBinding(
      app.schema === "org.ozma.application/1" &&
        intent.schema === "org.ozma.interface-intent/1" &&
        app.app_id === intent.application.id &&
        app.revision &&
        app.revision === intent.revision &&
        app.revision === intent.application.revision &&
        !intent.rules?.length,
    );
    const nodes = intent.extensions?.["org.ozma.widget-import/1"]?.nodes;
    const compiled = intent.extensions?.["org.ozma.program-commands/1"];
    if (compiled) {
      requireBinding(
        nodes &&
          (rules === undefined ||
            JSON.stringify(rules) === JSON.stringify(compiled.rules)),
      );
      rules = compiled.conditions;
    } else rules ??= {};
    const labels = intent.extensions?.["org.ozma.command-bar/1"]?.labels ?? {};
    const controls = new Map(intent.controls.map((c) => [c.id, c]));
    requireBinding(
      controls.size === intent.controls.length && controls.size <= 256,
    );
    const section = (tag, text) => {
      const el = document.createElement(tag);
      if (text !== undefined) el.textContent = text;
      return el;
    };
    const root = section("section");
    root.className = "oz-suite oz-program";
    requireBinding(
      ["auto", "mobile", "accessible", "compact"].includes(profile),
    );
    root.dataset.profile = profile;
    const bar = section("nav");
    bar.dataset.intentPresenter = "";
    bar.setAttribute("aria-label", "Program commands");
    const body = section("div"),
      feedback = section("output");
    feedback.setAttribute("aria-live", "polite");
    const choice = layoutChoice(root, principal, preference);
    choice.addEventListener("change", async () => {
      if (!onLayout) return;
      choice.disabled = true;
      try {
        if ((await onLayout(choice.value)) === false) throw Error();
      } catch {
        feedback.textContent =
          "Layout changed locally. Shared preference was not saved.";
      } finally {
        choice.disabled = false;
      }
    });
    const buttons = new Map(),
      shortcuts = new Map();
    const dictionary = (v) =>
      v !== null && typeof v === "object" && !Array.isArray(v);
    function facts(value) {
      requireBinding(
        dictionary(value) &&
          Object.keys(value).length <= 256 &&
          Object.values(value).every((v) => typeof v === "boolean"),
      );
      return new Map(Object.entries(value));
    }
    let context = facts(state),
      generation = 0;
    const policies = new Map();
    requireBinding(dictionary(rules));
    for (const [id, rule] of Object.entries(rules)) {
      requireBinding(
        controls.get(id)?.activation === "discrete" &&
          dictionary(rule) &&
          Object.keys(rule).every((k) =>
            ["primary", "shortcut", "when", "visible_when"].includes(k),
          ),
      );
      if (Object.hasOwn(rule, "primary"))
        requireBinding(typeof rule.primary === "boolean");
      if (Object.hasOwn(rule, "shortcut")) {
        requireBinding(
          typeof rule.shortcut === "string" &&
            /^[a-z]$/.test(rule.shortcut) &&
            !shortcuts.has(rule.shortcut),
        );
        shortcuts.set(rule.shortcut, id);
      }
      policies.set(id, {
        primary: rule.primary,
        shortcut: rule.shortcut,
        when: facts(rule.when === undefined ? {} : rule.when),
        visible: facts(
          rule.visible_when === undefined ? {} : rule.visible_when,
        ),
      });
    }
    let projected = null;
    function applyProjection(next) {
      requireBinding(
        compiled &&
          next?.revision === app.revision &&
          Array.isArray(next.groups),
      );
      const map = new Map();
      for (const group of next.groups) {
        const source = compiled.groups.find((g) => g.id === group.id);
        requireBinding(source && Array.isArray(group.items));
        for (const item of group.items) {
          requireBinding(
            source.members.includes(item.id) &&
              !map.has(item.id) &&
              typeof item.enabled === "boolean" &&
              typeof item.primary === "boolean",
          );
          map.set(item.id, { enabled: item.enabled, primary: item.primary });
        }
      }
      projected = map;
    }
    if (projection !== undefined) applyProjection(projection);
    const matches = (conditions) =>
      !conditions ||
      [...conditions].every(([key, value]) => context.get(key) === value);
    const available = (key) =>
      projected && buttons.has(key)
        ? projected.get(key)?.enabled === true
        : matches(policies.get(key)?.when) &&
          matches(policies.get(key)?.visible);
    const current = () =>
      root.parentNode === host &&
      host.isConnected &&
      records.application.revision === app.revision &&
      records.intent.revision === app.revision;
    const groups = [],
      seen = new Set();
    const enabled =
      typeof dispatch === "function" && typeof authorize === "function";
    let busy = false;
    function control(key, label) {
      const c = controls.get(key),
        task = c && app.tasks[c.target];
      requireBinding(
        !seen.has(key) &&
          typeof label === "string" &&
          label.length &&
          c &&
          Object.hasOwn(app.tasks, c.target) &&
          intent.tasks.some(
            (t) => t.id === c.target && t.application_task === c.target,
          ) &&
          c.cadence === "one-shot" &&
          Array.isArray(task.permissions) &&
          typeof task.confirmation === "boolean",
      );
      seen.add(key);
      const action = c.activation === "discrete",
        toggle = c.activation === "latching";
      requireBinding(
        action
          ? !(c.arguments ?? []).length
          : (toggle || c.activation === "absolute") &&
              c.arguments?.length === 1 &&
              c.arguments[0].name === "value" &&
              c.arguments[0].type === (toggle ? "boolean" : "string"),
      );
      const el = section(
        action ? "button" : "input",
        action ? label : undefined,
      );
      el.type = action ? "button" : toggle ? "checkbox" : "text";
      el.dataset.command = key;
      el.disabled = !enabled;
      el.setAttribute("aria-label", label);
      if (action) buttons.set(key, el);
      let accepted = false;
      el.addEventListener(action ? "click" : "change", async () => {
        const start = generation;
        const valid = () =>
          current() &&
          generation === start &&
          !el.disabled &&
          root.contains(el) &&
          available(key);
        if (!valid() || busy || !enabled) return;
        const request = {
          appId: app.app_id,
          revision: app.revision,
          control: key,
          target: c.target,
          task,
          arguments: action ? {} : { value: toggle ? el.checked : el.value },
        };
        const copy = () => JSON.parse(JSON.stringify(request));
        busy = true;
        bar.inert = true;
        body.inert = true;
        try {
          if (
            task.confirmation &&
            (!confirm || (await confirm(copy())) !== true)
          )
            return;
          if (!valid() || (await authorize(copy())) !== true || !valid())
            throw Error();
          if ((await dispatch(copy())) !== true) throw Error();
          if (toggle) accepted = request.arguments.value;
          feedback.textContent = label + " completed";
        } catch {
          feedback.textContent = label + " unavailable";
        } finally {
          if (toggle) el.checked = accepted;
          busy = false;
          bar.inert = false;
          body.inert = false;
        }
      });
      if (action) return el;
      const field = section("label", label);
      field.append(el);
      return field;
    }
    const animated = Object.create(null);
    const timeline = intent.extensions?.["org.ozma.temporal/1"];
    if (nodes) {
      const inactive = new Set();
      const parents = new Map(),
        sets = new Map();
      for (const n of nodes) {
        const parent = n.parent === null ? body : parents.get(n.parent);
        if (!parent || !n.visible) continue;
        if (!n.enabled || inactive.has(n.parent)) inactive.add(n.id);
        if (n.role === "window" || n.role === "group") {
          const box = section("section");
          box.append(section(n.role === "window" ? "h2" : "h3", n.label));
          parent.append(box);
          parents.set(n.id, box);
          continue;
        }
        if (!controls.has(n.id)) {
          if (Object.hasOwn(models, n.id)) {
            const region = section("section");
            region.setAttribute("aria-label", n.label);
            parent.append(region);
            requireBinding(
              { table: "table", tree: "tree", "text-area": "document" }[
                n.role
              ] === models[n.id].type,
            );
            const contracts = intent.extensions?.["org.ozma.program-models/1"];
            const spec =
              contracts && Object.hasOwn(contracts, n.id)
                ? contracts[n.id]
                : null;
            const writer =
              (!contracts || !!spec) &&
              typeof commitModel === "function" &&
              !inactive.has(n.id) &&
              typeof authorize === "function"
                ? async (proposal) => {
                    const start = generation;
                    const request = {
                      appId: app.app_id,
                      revision: app.revision,
                      model: n.id,
                      proposal,
                    };
                    if (spec) {
                      request.target = "model." + n.id;
                      request.task = structuredClone(app.tasks[request.target]);
                      const text =
                        proposal.op === "replace_run"
                          ? proposal.value.text
                          : proposal.value;
                      if (
                        request.task?.operation !== proposal.op ||
                        typeof text !== "string" ||
                        Array.from(text).length > spec.maxLength ||
                        (spec.required && !text.trim()) ||
                        (proposal.op === "cell" &&
                          !spec.columns.includes(proposal.column))
                      )
                        return false;
                    }
                    if (
                      !current() ||
                      (await authorize(structuredClone(request))) !== true ||
                      !current() ||
                      generation !== start
                    )
                      return false;
                    return commitModel(request);
                  }
                : undefined;
            globalThis.ozmaProgramModel(region, models[n.id], writer, {
              editable: !!writer,
              columns: spec?.columns,
              selection: selections[n.id],
              onSelection: onSelection
                ? (selection, modelRevision) =>
                    current() &&
                    onSelection({
                      appId: app.app_id,
                      revision: app.revision,
                      model: n.id,
                      modelRevision,
                      selection,
                    })
                : undefined,
            });
            continue;
          }
          const label = section("span", n.label);
          if (
            timeline &&
            n.role === "label" &&
            timeline.tracks.some((t) => t.target === n.id)
          ) {
            label.style.display = "inline-block";
            animated[n.id] = label;
          }
          parent.append(label);
          continue;
        }
        const el = control(n.id, n.label);
        if (n.role !== "button") {
          parent.append(el);
          continue;
        }
        if (!sets.has(n.parent))
          sets.set(n.parent, {
            label: parent.firstChild.textContent || "Actions",
            items: [],
          });
        sets.get(n.parent).items.push(el);
      }
      if (compiled) {
        const assigned = new Set();
        for (const group of compiled.groups) {
          requireBinding(
            typeof group.label === "string" && group.members.length,
          );
          groups.push({
            label: group.label,
            items: group.members.map((id) => {
              requireBinding(buttons.has(id) && !assigned.has(id));
              assigned.add(id);
              return buttons.get(id);
            }),
          });
        }
        requireBinding(assigned.size === buttons.size);
      } else groups.push(...sets.values());
    } else {
      for (const group of intent.groups) {
        requireBinding(
          group.relations?.includes("affinity") &&
            group.members.length &&
            typeof labels[group.id] === "string",
        );
        groups.push({
          label: labels[group.id],
          items: group.members.map((key) => control(key, labels[key])),
        });
      }
    }
    requireBinding(seen.size === controls.size);
    if (content) body.append(content);
    const sceneRecord = intent.extensions?.["org.ozma.scene/1"];
    const sceneHost = sceneRecord && section("div");
    if (sceneHost) body.append(sceneHost);
    const find = section("input"),
      results = section("div");
    find.type = "search";
    find.placeholder = "Find command";
    find.setAttribute("aria-label", "Find command");
    results.className = "oz-matches";
    function search() {
      results.replaceChildren();
      const query = find.value.trim().toLowerCase();
      if (!query) return [];
      const found = [...buttons.values()].filter(
        (el) =>
          bar.contains(el) && el.textContent.toLowerCase().includes(query),
      );
      for (const el of found) {
        const hit = section("button", el.textContent);
        hit.type = "button";
        hit.disabled = el.disabled;
        hit.onclick = () => {
          if (!results.contains(hit)) return;
          find.value = "";
          results.replaceChildren();
          el.click();
        };
        results.append(hit);
      }
      return found;
    }
    find.oninput = search;
    find.setAttribute("aria-keyshortcuts", "Alt+/");
    results.setAttribute("aria-label", "Matching commands");
    results.setAttribute("role", "group");
    find.onkeydown = (e) => {
      if (e.key === "Escape") {
        find.value = "";
        search();
      }
      if (e.key === "Enter") {
        e.preventDefault();
        if (search().length === 1) results.firstChild.click();
      }
    };
    root.addEventListener("keydown", (e) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.repeat || e.isComposing)
        return;
      if (e.key === "/" && !e.shiftKey) {
        e.preventDefault();
        find.focus();
        return;
      }
      const button = buttons.get(shortcuts.get(e.key.toLowerCase()));
      if (e.shiftKey && button && bar.contains(button) && !button.disabled) {
        e.preventDefault();
        button.click();
      }
    });
    let activeGroup;
    function layout() {
      bar.replaceChildren();
      const mode = root.dataset.layout;
      const tabs = section("div"),
        panels = [];
      if (mode === "office") bar.append(tabs);
      let selectedTab;
      for (const group of groups) {
        const { label, items: original } = group;
        const items = original.filter((el) =>
          projected
            ? projected.has(el.dataset.command)
            : matches(policies.get(el.dataset.command)?.visible),
        );
        if (!items.length) continue;
        const explicit = items.some(
          (el) => policies.get(el.dataset.command)?.primary === true,
        );
        items.forEach((el, i) => {
          const rule = policies.get(el.dataset.command);
          if (el.tagName !== "BUTTON") return;
          el.disabled = !enabled || !available(el.dataset.command);
          el.dataset.primary = String(
            projected?.get(el.dataset.command)?.primary ??
              rule?.primary ??
              (!explicit && i === 0),
          );
          if (rule?.shortcut) {
            const shortcut = "Alt+Shift+" + rule.shortcut.toUpperCase();
            el.setAttribute("aria-keyshortcuts", shortcut);
            el.title = shortcut;
          }
        });
        items.sort(
          (a, b) =>
            Number(b.dataset.primary === "true") -
            Number(a.dataset.primary === "true"),
        );
        const panel = section(mode === "docs" ? "details" : "div");
        panels.push(panel);
        panel.setAttribute("aria-label", label);
        if (mode === "office") {
          const tab = section("button", label);
          tab.type = "button";
          tabs.append(tab);
          panel.id = `oz-group-${crypto.randomUUID?.() ?? Math.random().toString(36).slice(2)}`;
          tab.setAttribute("aria-controls", panel.id);
          if (activeGroup === group) selectedTab = tab;
          tab.onclick = () => {
            activeGroup = group;
            panels.forEach((p, i) => {
              p.hidden = p !== panel;
              tabs.children[i].setAttribute("aria-pressed", String(!p.hidden));
            });
          };
        } else
          panel.append(section(mode === "docs" ? "summary" : "strong", label));
        panel.append(...items);
        bar.append(panel);
      }
      (selectedTab ?? tabs.firstChild)?.click();
      search();
    }
    bar.addEventListener("ozma-layout", layout);
    root.append(choice, find, results, bar, body, feedback);
    layout();
    host.replaceChildren(root);
    const scene =
      sceneHost && globalThis.ozmaSceneSequence.mount(sceneHost, sceneRecord);
    const stop = timeline
      ? globalThis.ozmaTemporal.play(timeline, animated)
      : null;
    return {
      root,
      choice,
      setProjection(next) {
        applyProjection(next);
        generation++;
        layout();
      },
      setState(next) {
        requireBinding(!projected);
        context = facts(next);
        generation++;
        layout();
      },
      destroy: () => {
        stop?.();
        scene?.destroy();
        root.remove();
      },
    };
  }
  // Keep only unsaved choices across remounts. Successful writes leave the
  // next mount free to observe a newer preference from another tab.
  const unsavedLayouts = new Map();
  function layoutChoice(root, principal, preference) {
    const layoutKey = `ozma-suite-layout:1:${principal || "guest"}`;
    const style = document.createElement("select");
    style.className = "oz-layout-choice";
    style.setAttribute("aria-label", "Suite layout");
    for (const [key, label] of [
      ["native", "Ozma native"],
      ["office", "Office ribbon"],
      ["docs", "Google Docs-style"],
    ])
      style.add(new Option(label, key));
    const notice = document.createElement("div");
    notice.setAttribute("role", "status");
    function warn() {
      notice.textContent = "Browser could not save this layout. Reloading may restore a previous choice.";
      root.prepend(notice);
    }
    if (preference !== undefined) {
      requireBinding(["office", "docs", "native"].includes(preference));
      style.value = preference;
    } else if (unsavedLayouts.has(layoutKey)) {
      style.value = unsavedLayouts.get(layoutKey);
      warn();
    } else {
      try {
        style.value = localStorage.getItem(layoutKey) || "native";
      } catch {}
    }
    if (!style.value) style.value = "native";
    root.dataset.layout = style.value;
    style.onchange = () => {
      root.dataset.layout = style.value;
      try {
        localStorage.setItem(layoutKey, style.value);
        unsavedLayouts.delete(layoutKey);
        notice.remove();
      } catch {
        unsavedLayouts.set(layoutKey, style.value);
        warn();
      }
      root
        .querySelectorAll(".oz-office, [data-intent-presenter]")
        .forEach((section) => section.dispatchEvent(new Event("ozma-layout")));
    };
    return style;
  }
  window.ozmaCommandBar = Object.freeze({
    resolve,
    mount,
    operations,
    layoutChoice,
    present,
  });
})();
