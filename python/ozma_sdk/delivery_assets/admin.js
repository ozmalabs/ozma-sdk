(function () {
  "use strict";
  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = String(text);
    if (cls) n.className = cls;
    return n;
  }
  function btn(text, fn, disabled) {
    const b = el("button", text, "oa-button");
    b.type = "button";
    b.disabled = !!disabled;
    b.addEventListener("click", fn);
    return b;
  }
  window.ozmaAdmin = function (c, plan, request) {
    const root = el("section", undefined, "oa-root");
    c.append(root);
    let data = null,
      busy = false,
      tab = "Queue";
    const head = el("div", undefined, "oa-head"),
      title = el("div"),
      status = el("div", "", "oa-status");
    status.setAttribute("role", "status");
    title.append(
      el("h1", "Administration"),
      el("p", "Operational overview and controls"),
    );
    const refresh = btn("Refresh", () => load(true));
    head.append(title, refresh);
    root.append(head, status);
    const cards = el("section", undefined, "oa-cards"),
      nav = el("nav", undefined, "oa-tabs"),
      body = el("div", undefined, "oa-body");
    nav.setAttribute("aria-label", "Administration sections");
    root.append(cards, nav, body);
    function say(s) {
      status.textContent = s;
    }
    function call(operation, args) {
      if (busy) return Promise.resolve(null);
      busy = true;
      refresh.disabled = true;
      say("Working");
      return Promise.resolve()
        .then(() =>
          request("/invoke/admin", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Ozma-Action": "1",
            },
            body: JSON.stringify({
              principal: plan.principal,
              revision: plan.revision,
              operation,
              args,
            }),
          }),
        )
        .then((r) => {
          if (r && typeof r.json === "function") return r.json();
          return r;
        })
        .then((v) => {
          if (v && v.error)
            throw Error(
              typeof v.error === "string" ? v.error : JSON.stringify(v.error),
            );
          if (v) data = v;
          say("Updated");
          return v;
        })
        .catch((e) => {
          say(e && e.message ? e.message : "Request failed");
          return null;
        })
        .finally(() => {
          busy = false;
          refresh.disabled = false;
          render();
        });
    }
    function load(clear) {
      if (clear) say("");
      return call("overview", {});
    }
    function table(rows, cols) {
      const t = el("table"),
        th = el("thead"),
        tr = el("tr");
      cols.forEach((x) => tr.append(el("th", x[0])));
      th.append(tr);
      t.append(th);
      const tb = el("tbody");
      (rows || []).forEach((row) => {
        const r = el("tr");
        cols.forEach((x) => {
          const td = el("td");
          const v = x[1](row);
          if (v instanceof Node) td.append(v);
          else td.textContent = v == null ? "—" : String(v);
          r.append(td);
        });
        tb.append(r);
      });
      t.append(tb);
      return t;
    }
    function controls(items) {
      const box = el("div", undefined, "oa-actions");
      items.forEach((i) => box.append(i));
      return box;
    }
    function act(op, args, confirmText) {
      if (confirmText && !window.confirm(confirmText)) return;
      call(op, args);
    }
    function dispatchControl(x, action) {
      if (busy) return;
      busy = true;
      refresh.disabled = true;
      say("Working");
      Promise.resolve().then(() => request("/maintenance/control", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Ozma-Action":"1" },
        body: JSON.stringify({ principal: plan.principal, workspace: x.workspace,
          pin: x.pin, binding: x.binding, id: x.id, revision: x.revision, action }),
      })).then(r => r && typeof r.json === "function" ? r.json() : r).then(v => {
        if (v && v.error) throw Error(typeof v.error === "string" ? v.error : JSON.stringify(v.error));
        busy=false;
        return load(false);
      }).catch(e => {
        const message = e && e.message ? e.message : "Request failed";
        busy=false;
        return load(false).then(()=>say(/409|conflict|stale/i.test(message) ? "Job changed since this snapshot; check its current state." : message));
      });
    }
    function render() {
      if (!data) return;
      cards.replaceChildren();
      [
        ["Queue", (data.items || []).length + (data.more ? "+" : "")],
        ["Schedules", (data.schedules || []).length],
        ["Active leases", data.metrics && data.metrics.active_leases],
        [
          "Database",
          data.metrics && data.metrics.db_bytes == null
            ? "—"
            : data.metrics
              ? data.metrics.db_bytes + " bytes"
              : "—",
        ],
        [
          "Memory RSS",
          data.metrics && data.metrics.rss_kib != null
            ? data.metrics.rss_kib + " KiB"
            : "—",
        ],
        [
          "Threads",
          data.metrics && data.metrics.threads != null
            ? data.metrics.threads
            : "—",
        ],
      ].forEach((x) => {
        const q = el("article", undefined, "oa-card");
        q.append(el("span", x[0]), el("strong", x[1]));
        cards.append(q);
      });
      nav.replaceChildren();
      [
        "Queue",
        "Schedules",
        "Actions",
        "Applications",
        "Access",
        "Audit",
      ].forEach((x) => {
        const b = btn(x, () => {
          tab = x;
          render();
        });
        b.setAttribute("aria-current", tab === x ? "page" : "false");
        nav.append(b);
      });
      body.replaceChildren();
      const perms = new Set(data.permissions || []),
        can = (p) => perms.has(p);
      if (tab === "Queue") {
        const dispatchJobs = data.dispatch_jobs || [];
        body.append(el("h2", "Retained delivery jobs"));
        if (dispatchJobs.length) body.append(table(dispatchJobs.map(x => ({ ...x,
          ops: controls([
            ...(x.state === "pending" ? [btn("Suspend", () => dispatchControl(x, "suspend"))] : []),
            ...(x.state === "suspended" ? [btn("Resume", () => dispatchControl(x, "resume"))] : []),
            ...(["pending", "suspended"].includes(x.state) ? [btn("Cancel", () => {
              if (window.confirm("Cancel this delivery job?")) dispatchControl(x, "cancel");
            })] : []),
          ]),
        })), [["Workspace", x => x.workspace], ["Binding", x => x.binding], ["Pin", x => x.pin.slice(0,12)],
          ["ID", x => x.id], ["State", x => x.state], ["Attempt", x => x.attempt],
          ["Revision", x => x.revision], ["Receipt", x => x.receipt ? "Present" : "None"],
          ["Provider", x => x.provider], ["Controls", x => x.ops]]));
        else body.append(el("p", "No retained delivery jobs in your control scope.", "oa-note"));
        if (data.provider_installations?.length) {
          body.append(el('h2','Bound provider installations'));
          body.append(table(data.provider_installations,[['Workspace',x=>x.workspace],['Binding',x=>x.binding],['Installation',x=>x.installation.slice(0,16)],['Package',x=>x.pin.slice(0,16)],['Scopes',x=>x.scopes]]));
        }
        const overview = data.provider_overview;
        if (overview) {
          body.append(el("h2", "Provider queues"));
          body.append(table(overview.queues || [], [["Workspace", x => x.workspace], ["Binding", x => x.binding], ["Provider", x => x.provider], ["State", x => x.state], ["Count", x => x.count]]));
          body.append(el("h2", "Active scoped workers"));
          body.append(table(overview.workers || [], [["Workspace", x => x.workspace], ["Binding", x => x.binding], ["Active", x => x.active]]));
          body.append(el("h2", "Provider receipts"));
          body.append(table(overview.receipts || [], [["Workspace", x => x.workspace], ["Binding", x => x.binding], ["Count", x => x.count]]));
        }
        const items = data.items || [];
        if (items.length)
          body.append(
            table(
              items.map((x, i) => {
                const ops = [];
                if (can("queue")) {
                  ops.push(
                    btn(x.paused ? "Resume" : "Pause", () =>
                      act(x.paused ? "resume" : "pause", {
                        id: x.id,
                        epoch: x.epoch,
                      }),
                    ),
                  );
                  ops.push(
                    btn("Cancel", () =>
                      act(
                        "cancel",
                        { id: x.id, epoch: x.epoch },
                        "Request a cooperative interruption for this job?",
                      ),
                    ),
                  );
                  const disabled = !!data.more;
                  ops.push(
                    btn(
                      "Move up",
                      () => {
                        const expected = data.items.map((i) => i.id),
                          order = [...expected];
                        [order[i - 1], order[i]] = [order[i], order[i - 1]];
                        act(
                          "reorder",
                          { expected, order },
                          "Reorder and request that displaced workers yield?",
                        );
                      },
                      i === 0 || disabled,
                    ),
                  );
                  ops.push(
                    btn(
                      "Move down",
                      () => {
                        const expected = data.items.map((i) => i.id),
                          order = [...expected];
                        [order[i], order[i + 1]] = [order[i + 1], order[i]];
                        act(
                          "reorder",
                          { expected, order },
                          "Reorder and request that displaced workers yield?",
                        );
                      },
                      i === items.length - 1 || disabled,
                    ),
                  );
                }
                return { ...x, ops: controls(ops) };
              }),
              [
                ["ID", (x) => x.id],
                [
                  "Status",
                  (x) =>
                    x.status +
                    (x.paused ? " (paused)" : "") +
                    (x.yield_requested ? " (yield requested)" : ""),
                ],
                ["Checkpoint", (x) => String(!!x.checkpoint)],
                ["Progress", (x) => `${x.completed || 0} / ${x.total || 0}`],
                ["Attempts", (x) => x.attempts],
                ["Control", (x) => x.ops],
              ],
            ),
          );
        else body.append(el("p", "No managed jobs in admin:jobs.", "oa-note"));
        if (data.more)
          body.append(
            el(
              "p",
              "More queue records are available; reordering is disabled.",
              "oa-note",
            ),
          );
        body.append(
          el("h2", "Channels"),
          table(data.channels || [], [
            ["Channel", (x) => x.channel],
            ["Active", (x) => x.active],
            ["Paused", (x) => x.paused],
          ]),
        );
      } else if (tab === "Schedules") {
        body.append(
          table(
            (data.schedules || []).map((x) => ({
              ...x,
              ops: controls(
                !x.cancelled && can("schedule")
                  ? [
                      btn(x.paused ? "Resume" : "Pause", () =>
                        act(x.paused ? "schedule-resume" : "schedule-pause", {
                          id: x.id,
                          expected: !!x.paused,
                        }),
                      ),
                      btn("Cancel", () =>
                        act(
                          "schedule-cancel",
                          { id: x.id, expected: !!x.paused },
                          "Cancel this schedule?",
                        ),
                      ),
                    ]
                  : [],
              ),
            })),
            [
              ["ID", (x) => x.id],
              ["Channel", (x) => x.channel],
              [
                "Next",
                (x) =>
                  x.next == null
                    ? null
                    : new Date(1000 * x.next).toLocaleString(),
              ],
              ["Interval", (x) => `${x.interval} s`],
              [
                "State",
                (x) =>
                  x.cancelled ? "Cancelled" : x.paused ? "Paused" : "Active",
              ],
              ["Controls", (x) => x.ops],
            ],
          ),
        );
        if (can("schedule")) {
          const f = el("form", undefined, "oa-form"),
            id = el("input"),
            interval = el("input");
          id.placeholder = "Schedule ID";
          id.required = interval.required = true;
          id.maxLength = 80;
          id.pattern = "[A-Za-z0-9._\\-]+";
          id.setAttribute("aria-label", "Schedule ID");
          interval.type = "number";
          interval.min = "30";
          interval.max = "31536000";
          interval.placeholder = "Interval (seconds)";
          interval.setAttribute("aria-label", "Interval in seconds");
          const b = el("button", "Create schedule", "oa-button oa-primary");
          b.type = "submit";
          f.append(id, interval, b);
          f.addEventListener("submit", (e) => {
            e.preventDefault();
            const n = Number(interval.value);
            if (id.value && Number.isInteger(n) && n >= 30 && n <= 31536000)
              act("schedule-create", { id: id.value, interval: n });
          });
          body.prepend(el("p", "Each tick publishes an empty signal to admin:jobs when the scheduler runs. A consumer must process it.", "oa-note"), f);
        }
      } else if (tab === "Actions")
        body.append(
          table(data.actions || [], [
            ["ID", (x) => x.id],
            ["Route", (x) => x.route],
            ["State", (x) => x.state],
            ["Generation", (x) => x.generation],
            [
              "Created",
              (x) =>
                x.created == null
                  ? null
                  : new Date(1000 * x.created).toLocaleString(),
            ],
            ["Receipt", (x) => x.receipt],
            [
              "Decision",
              (x) => {
                if (!can("reconcile") || x.state !== "uncertain" || !x.receipt) return "—";
                const box = el("div"),
                  select = el("select");
                ["finished", "cancelled", "ready"].forEach((v) => {
                  const o = el("option", v);
                  o.value = v;
                  select.append(o);
                });
                box.append(
                  select,
                  btn("Reconcile", () => {
                    const evidence = window.prompt(
                      "Evidence required to reconcile this action",
                    );
                    if (evidence)
                      act(
                        "reconcile",
                        {
                          id: x.id,
                          receipt: x.receipt,
                          outcome: select.value,
                          evidence,
                        },
                        "Apply this decision?",
                      );
                  }),
                );
                return box;
              },
            ],
          ]),
        );
      else if (tab === "Applications")
        body.append(
          table(data.apps || [], [
            ["ID", (x) => x.id],
            ["Application", (x) => x.title],
            ["Kind", (x) => x.kind],
            ["Pinned", (x) => (x.pin ? "Yes" : "No")],
            ["Grants", (x) => x.grants],
          ]),
        );
      else if (tab === "Access") {
        body.append(
          el("h2", "Permissions"),
          el(
            "p",
            (data.permissions || []).join(" · ") || "No permissions granted.",
          ),
        );
        body.append(
          table(data.grants || [], [
            ["User", (x) => x.user],
            ["Application", (x) => x.app],
            ["Capability", (x) => x.capability],
          ]),
        );
        body.append(
          table(data.routes || [], [
            ["Route", (x) => x.route],
            ["Generation", (x) => x.generation],
            ["Enabled", (x) => (x.enabled ? "Yes" : "No")],
            ["Principal", (x) => x.principal],
            ["Operation", (x) => x.operation],
            ["Capability", (x) => x.capability],
            ["Resource", (x) => x.resource],
          ]),
        );
      } else
        body.append(
          table(data.audit || [], [
            [
              "Time",
              (x) =>
                x.at == null ? null : new Date(1000 * x.at).toLocaleString(),
            ],
            ["Actor", (x) => x.actor],
            ["Operation", (x) => x.operation],
            ["Target", (x) => x.target],
          ]),
        );
    }
    load(true);
    return root;
  };
})();
