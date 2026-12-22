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
        b.addEventListener("click", () => {
          if (!cmd.confirmation || confirm(cmd)) handler();
        });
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
  window.ozmaCommandBar = Object.freeze({ resolve, mount });
})();
