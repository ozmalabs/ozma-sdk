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
          Object.keys(profile.families).length === specs.size,
      );
      for (const spec of profile.operations) {
        const target = `surface.${spec.id}`;
        const task = app.application.tasks[target];
        const controls = app.intent.controls.filter((c) => c.id === spec.id);
        const c = controls[0];
        requireBinding(
          controls.length === 1 &&
            c.target === target &&
            c.activation === "discrete" &&
            c.cadence === "one-shot" &&
            c.feedback.source === "local" &&
            c.feedback.kind === "preview" &&
            task.contract === "org.ozma.document-surface" &&
            task.operation === spec.operation &&
            task.revision === "1" &&
            task.confirmation === false &&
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
    function bind(operation, callback) {
      if (!operation || !profile) return callback;
      const spec = byOperation.get(operation);
      requireBinding(spec && typeof callback === "function");
      callbacks.set(spec.id, callback);
      return callback;
    }
    return { family, specs, callbacks, bind };
  }
  window.ozmaCommandBar = Object.freeze({ resolve, mount, operations });
})();
