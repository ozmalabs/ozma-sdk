#include "gtk_render.h"
#include "gtk_capture.h"
#include "ozma_widget.h"

#include <json-c/json.h>
#include <string.h>

typedef struct {
  GtkWidget *root;
  char *app_id, *last;
  OzmaGtkChanged callback;
  gpointer data;
  guint idle;
} Watch;
static const char *str_field(struct json_object *, const char *, const char *);
static gboolean bool_field(struct json_object *, const char *, gboolean);
static GQuark render_error_quark(void);

static struct json_object *parse_valid(const char *text) {
  if (!text)
    return NULL;
  char *v = ozma_widget_validate(text);
  if (!v)
    return NULL;
  struct json_tokener *t = json_tokener_new();
  struct json_object *o = json_tokener_parse_ex(t, v, (int)strlen(v));
  gboolean ok = json_tokener_get_error(t) == json_tokener_success && o &&
                json_object_is_type(o, json_type_array);
  json_tokener_free(t);
  ozma_widget_free(v);
  if (!ok) {
    if (o)
      json_object_put(o);
    return NULL;
  }
  return o;
}
static gboolean same(const char *a, const char *b) { return !g_strcmp0(a, b); }
static gboolean update_error(GError **e, const char *s) {
  g_set_error_literal(e, render_error_quark(), 1, s);
  return FALSE;
}
static GtkWidget *find_named(GtkWidget *root, const char *id) {
  if (same(gtk_widget_get_name(root), id))
    return root;
  if (!(GTK_IS_WINDOW(root)||GTK_IS_BOX(root)||GTK_IS_GRID(root)||GTK_IS_STACK(root)||GTK_IS_FRAME(root)||GTK_IS_SCROLLED_WINDOW(root)))return NULL;
  for (GtkWidget *c = gtk_widget_get_first_child(root); c;
       c = gtk_widget_get_next_sibling(c)) {
    GtkWidget *r = find_named(c, id);
    if (r)
      return r;
  }
  return NULL;
}
static gboolean get_bool(struct json_object *o, const char *k, gboolean d) {
  return bool_field(o, k, d);
}
gboolean ozma_gtk_update(GtkWidget *root, const char *before, const char *after,
                         GError **error) {
  if (error && *error)
    return FALSE;
  struct json_object *a = parse_valid(before), *b = parse_valid(after);
  if (!a || !b) {
    if (a)
      json_object_put(a);
    if (b)
      json_object_put(b);
    return update_error(error, "invalid widget inventory");
  }
  struct json_object *old = json_tokener_parse(before),
                     *next = json_tokener_parse(after);
  g_autofree char *app1 = g_strdup(
      str_field(json_object_object_get(old, "application"), "app_id", NULL));
  g_autofree char *app2 = g_strdup(
      str_field(json_object_object_get(next, "application"), "app_id", NULL));
  json_object_put(old);
  json_object_put(next);
  if (!same(app1, app2) || !app1) {
    json_object_put(a);
    json_object_put(b);
    return update_error(error, "application ids differ");
  }
  g_autofree char *current = ozma_gtk_intent(root, app1, error);
  struct json_object *live_nodes = parse_valid(current);
  gboolean matches = live_nodes && json_object_equal(live_nodes, a);
  json_object_put(live_nodes);
  if (!matches) {
    json_object_put(a);
    json_object_put(b);
    if (!current)
      return FALSE;
    return update_error(error, "before inventory does not match GTK tree");
  }
  guint n = json_object_array_length(a);
  if (n != json_object_array_length(b)) {
    json_object_put(a);
    json_object_put(b);
    return update_error(error, "topology changed");
  }
  for (guint i = 0; i < n; i++) {
    struct json_object *x = json_object_array_get_idx(a, i),
                       *y = json_object_array_get_idx(b, i);
    const char *id = str_field(x, "id", NULL),
               *role = str_field(x, "role", NULL);
    GtkWidget *w = id ? find_named(root, id) : NULL;
    if (!w || !same(id, str_field(y, "id", NULL)) ||
        !same(role, str_field(y, "role", NULL)) ||
        !same(str_field(x, "parent", NULL), str_field(y, "parent", NULL))) {
      json_object_put(a);
      json_object_put(b);
      return update_error(error, "topology changed");
    }
    if (!same(str_field(x, "label", ""), str_field(y, "label", "")) &&
        !(GTK_IS_LABEL(w) || GTK_IS_BUTTON(w) || GTK_IS_CHECK_BUTTON(w) ||
          GTK_IS_ENTRY(w) || GTK_IS_WINDOW(w))) {
      json_object_put(a);
      json_object_put(b);
      return update_error(error, "unsupported label change");
    }
  }
  for (guint i = 0; i < n; i++) {
    struct json_object *x = json_object_array_get_idx(a, i),
                       *y = json_object_array_get_idx(b, i);
    GtkWidget *w = find_named(root, str_field(y, "id", ""));
    const char *label = str_field(y, "label", "");
    if (!same(str_field(x, "label", ""), label)) {
      if (GTK_IS_ENTRY(w) || GTK_IS_CHECK_BUTTON(w) || GTK_IS_BUTTON(w))
        gtk_accessible_update_property(GTK_ACCESSIBLE(w), GTK_ACCESSIBLE_PROPERTY_LABEL,
                                       *label ? label : str_field(y, "id", ""), -1);
      if (GTK_IS_LABEL(w))
        gtk_label_set_label(GTK_LABEL(w), label);
      else if (GTK_IS_CHECK_BUTTON(w))
        gtk_check_button_set_label(GTK_CHECK_BUTTON(w), label);
      else if (GTK_IS_BUTTON(w))
        gtk_button_set_label(GTK_BUTTON(w), label);
      else if (GTK_IS_ENTRY(w))
        gtk_entry_set_placeholder_text(GTK_ENTRY(w), label);
      else if (GTK_IS_WINDOW(w))
        gtk_window_set_title(GTK_WINDOW(w), label);
    }
    if (get_bool(x, "enabled", TRUE) != get_bool(y, "enabled", TRUE))
      gtk_widget_set_sensitive(w, get_bool(y, "enabled", TRUE));
    if (get_bool(x, "visible", TRUE) != get_bool(y, "visible", TRUE))
      gtk_widget_set_visible(w, get_bool(y, "visible", TRUE));
  }
  json_object_put(a);
  json_object_put(b);
  return TRUE;
}
static gboolean watch_idle(gpointer p) {
  Watch *w = p;
  w->idle = 0;
  g_autofree char *s = ozma_gtk_intent(w->root, w->app_id, NULL);
  if (s && !same(s, w->last)) {
    g_free(w->last);
    w->last = g_strdup(s);
    w->callback(s, w->data);
  }
  return G_SOURCE_REMOVE;
}
static void watch_notify(GObject *obj, GParamSpec *ps, gpointer owner) {
  (void)obj;
  (void)ps;
  Watch *w = g_object_get_data(owner, "watch");
  if (w && !w->idle)
    w->idle = g_idle_add(watch_idle, w);
}
static void watch_destroy(gpointer p) {
  Watch *w = p;
  if (w->idle)
    g_source_remove(w->idle);
  g_free(w->last);
  g_free(w->app_id);
  g_free(w);
}
static void watch_walk(GtkWidget *w, GObject *owner) {
  g_signal_connect_object(w, "notify", G_CALLBACK(watch_notify), owner, 0);
  if (GTK_IS_BOX(w) || GTK_IS_WINDOW(w) || GTK_IS_FRAME(w) || GTK_IS_GRID(w) ||
      GTK_IS_STACK(w) || GTK_IS_SCROLLED_WINDOW(w))
    for (GtkWidget *c = gtk_widget_get_first_child(w); c;
         c = gtk_widget_get_next_sibling(c))
      watch_walk(c, owner);
}
void ozma_gtk_watch(GtkWidget *root, const char *app_id,
                    OzmaGtkChanged callback, gpointer data) {
  if (!GTK_IS_WIDGET(root))
    return;
  g_object_set_data(G_OBJECT(root), "ozma-gtk-watch", NULL);
  if (!app_id || !callback)
    return;
  char *initial = ozma_gtk_intent(root, app_id, NULL);
  if (!initial)
    return;
  Watch *w = g_new0(Watch, 1);
  w->root = root;
  w->last = initial;
  w->app_id = g_strdup(app_id);
  w->callback = callback;
  w->data = data;
  GObject *owner = g_object_new(G_TYPE_OBJECT, NULL);
  g_object_set_data_full(owner, "watch", w, watch_destroy);
  g_object_set_data_full(G_OBJECT(root), "ozma-gtk-watch", owner,
                         g_object_unref);
  watch_walk(root, owner);
}

typedef struct {
  OzmaGtkDispatch dispatch;
  gpointer data;
  char *id;
  GtkWidget *widget;
} Binding;

static GQuark render_error_quark(void) {
  return g_quark_from_static_string("ozma-gtk-render-error");
}

static void render_fail(GError **error, const char *message) {
  g_set_error_literal(error, render_error_quark(), 1, message);
}

static const char *str_field(struct json_object *obj, const char *key,
                             const char *fallback) {
  struct json_object *v = NULL;
  return json_object_object_get_ex(obj, key, &v) &&
                 json_object_is_type(v, json_type_string)
             ? json_object_get_string(v)
             : fallback;
}

static gboolean bool_field(struct json_object *obj, const char *key,
                           gboolean fallback) {
  struct json_object *v = NULL;
  return json_object_object_get_ex(obj, key, &v) &&
                 json_object_is_type(v, json_type_boolean)
             ? json_object_get_boolean(v)
             : fallback;
}

static gboolean live(Binding *b) {
  return b->dispatch && gtk_widget_is_visible(b->widget) &&
         gtk_widget_is_sensitive(b->widget);
}

static void button_activate(GtkButton *button, gpointer p) {
  (void)button;
  Binding *b = p;
  if (live(b))
    b->dispatch(b->id, "activate", "", b->data);
}

static void toggle_changed(GtkCheckButton *button, gpointer p) {
  Binding *b = p;
  if (live(b))
    b->dispatch(b->id, "toggle",
                gtk_check_button_get_active(button) ? "true" : "false",
                b->data);
}

static void entry_activate(GtkEntry *entry, gpointer p) {
  Binding *b = p;
  if (live(b) && gtk_entry_get_visibility(entry))
    b->dispatch(b->id, "submit", gtk_editable_get_text(GTK_EDITABLE(entry)),
                b->data);
}

static void binding_free(gpointer p, GClosure *closure) {
  (void)closure;
  Binding *b = p;
  g_free(b->id);
  g_free(b);
}

static Binding *bind_widget(GtkWidget *w, const char *id,
                            OzmaGtkDispatch dispatch, gpointer data) {
  Binding *b = g_new0(Binding, 1);
  b->dispatch = dispatch;
  b->data = data;
  b->id = g_strdup(id);
  b->widget = w;
  return b;
}

GtkWidget *ozma_gtk_render(const char *records, OzmaGtkDispatch dispatch,
                           gpointer data, GError **error) {
  if (error && *error)
    return NULL;
  if (!records) {
    render_fail(error, "records are required");
    return NULL;
  }
  char *validated = ozma_widget_validate(records);
  if (!validated) {
    render_fail(error, "invalid widget inventory");
    return NULL;
  }
  struct json_tokener *tok = json_tokener_new();
  struct json_object *array =
      json_tokener_parse_ex(tok, validated, (int)strlen(validated));
  ozma_widget_free(validated);
  if (json_tokener_get_error(tok) != json_tokener_success || !array ||
      !json_object_is_type(array, json_type_array)) {
    if (array)
      json_object_put(array);
    json_tokener_free(tok);
    render_fail(error, "validator returned malformed nodes");
    return NULL;
  }
  json_tokener_free(tok);

  guint n = json_object_array_length(array);
  if (!n || n > 256) {
    json_object_put(array);
    render_fail(error, "invalid node count");
    return NULL;
  }
  GtkWidget **widgets = g_new0(GtkWidget *, n);
  GtkWidget *root = NULL;
  gboolean ok = TRUE;
  for (guint i = 0; i < n && ok; i++) {
    struct json_object *node = json_object_array_get_idx(array, i);
    const char *id = str_field(node, "id", NULL),
               *role = str_field(node, "role", NULL);
    const char *label = str_field(node, "label", "");
    const char *parent = str_field(node, "parent", NULL);
    gboolean enabled = bool_field(node, "enabled", TRUE),
             visible = bool_field(node, "visible", TRUE);
    GtkWidget *w = NULL;
    if (!id || !role) {
      ok = FALSE;
      break;
    }
    if (!strcmp(role, "group"))
      w = gtk_box_new(GTK_ORIENTATION_VERTICAL, 6);
    else if (!strcmp(role, "window")) {
      w = gtk_window_new();
      gtk_window_set_title(GTK_WINDOW(w), label);
    } else if (!strcmp(role, "label"))
      w = gtk_label_new(label);
    else if (!strcmp(role, "button"))
      w = gtk_button_new_with_label(label);
    else if (!strcmp(role, "toggle"))
      w = gtk_check_button_new_with_label(label);
    else if (!strcmp(role, "text-input")) {
      w = gtk_entry_new();
      gtk_entry_set_placeholder_text(GTK_ENTRY(w), label);
    } else if (!strcmp(role, "range"))
      w = gtk_scale_new_with_range(GTK_ORIENTATION_HORIZONTAL, 0, 100, 1);
    else if (!strcmp(role, "progress"))
      w = gtk_progress_bar_new();
    else if (!strcmp(role, "choice"))
      w = gtk_drop_down_new(NULL, NULL);
    else if (!strcmp(role, "list"))
      w = gtk_list_box_new();
    else if (!strcmp(role, "text-area"))
      w = gtk_text_view_new();
    else if (!strcmp(role, "table"))
      w = gtk_column_view_new(NULL);
    else if (!strcmp(role, "tree")) {
      w = gtk_list_view_new(NULL, NULL);
      g_object_set_data(G_OBJECT(w), "ozma-tree", GINT_TO_POINTER(1));
    } else {
      ok = FALSE;
      break;
    }
    gtk_widget_set_name(w, id);
    if (GTK_IS_ENTRY(w) || GTK_IS_CHECK_BUTTON(w) || GTK_IS_BUTTON(w))
      gtk_accessible_update_property(GTK_ACCESSIBLE(w), GTK_ACCESSIBLE_PROPERTY_LABEL,
                                     *label ? label : id, -1);
    gtk_widget_set_sensitive(w, enabled);
    if (parent)
      gtk_widget_set_visible(w, visible);
    if (!parent) {
      if (root) {
        ok = FALSE;
        break;
      }
      root = w;
    } else {
      guint pi;
      for (pi = 0; pi < i; pi++)
        if (!strcmp(str_field(json_object_array_get_idx(array, pi), "id", ""),
                    parent))
          break;
      if (pi == i || !widgets[pi]) {
        ok = FALSE;
        break;
      }
      GtkWidget *p = widgets[pi];
      if (GTK_IS_BOX(p))
        gtk_box_append(GTK_BOX(p), w);
      else if (GTK_IS_WINDOW(p) && !gtk_window_get_child(GTK_WINDOW(p)))
        gtk_window_set_child(GTK_WINDOW(p), w);
      else {
        g_object_ref_sink(w);
        g_object_unref(w);
        ok = FALSE;
        break;
      }
    }
    widgets[i] = w;
    if (dispatch && GTK_IS_BUTTON(w) && !GTK_IS_CHECK_BUTTON(w))
      g_signal_connect_data(w, "clicked", G_CALLBACK(button_activate),
                            bind_widget(w, id, dispatch, data), binding_free,
                            0);
    if (dispatch && GTK_IS_CHECK_BUTTON(w))
      g_signal_connect_data(w, "toggled", G_CALLBACK(toggle_changed),
                            bind_widget(w, id, dispatch, data), binding_free,
                            0);
    if (dispatch && GTK_IS_ENTRY(w))
      g_signal_connect_data(w, "activate", G_CALLBACK(entry_activate),
                            bind_widget(w, id, dispatch, data), binding_free,
                            0);
  }
  gboolean show =
      bool_field(json_object_array_get_idx(array, 0), "visible", FALSE);
  g_free(widgets);
  json_object_put(array);
  if (!ok || !root) {
    if (GTK_IS_WINDOW(root))
      gtk_window_destroy(GTK_WINDOW(root));
    else if (root) {
      g_object_ref_sink(root);
      g_object_unref(root);
    }
    render_fail(error, "unsupported or structurally invalid inventory");
    return NULL;
  }
  g_object_ref_sink(root);
  gtk_widget_set_visible(root, show);
  return root;
}

#ifdef OZMA_FIXTURE
#include "gtk_capture.h"
#include <stdio.h>
static void observe(const char *id, const char *event, const char *value,
                    gpointer data) {
  *(int *)data +=
      (!strcmp(id, "save") && !strcmp(event, "activate") && !*value) ? 1 : 100;
}
static void changed(const char *snapshot, gpointer data) {
  *(int *)data += strstr(snapshot, "Updated") ? 1 : 100;
}
int main(void) {
  gtk_init();
  GString *input = g_string_new(NULL);
  char buf[4096];
  size_t got;
  while ((got = fread(buf, 1, sizeof buf, stdin)) != 0)
    g_string_append_len(input, buf, got);
  GError *error = NULL;
  int events = 0;
  GtkWidget *root = ozma_gtk_render(input->str, observe, &events, &error);
  g_string_free(input, TRUE);
  if (!root) {
    g_printerr("%s\n", error ? error->message : "render failed");
    g_clear_error(&error);
    return 1;
  }
  if (events)
    return 1;
  g_signal_emit_by_name(gtk_widget_get_last_child(root), "clicked");
  if (events != 1)
    return 1;
  GtkWidget *title = gtk_widget_get_first_child(root),
            *entry = gtk_widget_get_next_sibling(title);
  gtk_editable_set_text(GTK_EDITABLE(entry), "draft");
  gtk_editable_select_region(GTK_EDITABLE(entry), 1, 3);
  g_autofree char *base = ozma_gtk_intent(root, "editor", &error);
  gtk_label_set_text(GTK_LABEL(title), "Updated");
  g_autofree char *updated = ozma_gtk_intent(root, "editor", &error);
  gtk_label_set_text(GTK_LABEL(title), "Title");
  int count = 0;
  ozma_gtk_watch(root, "editor", changed, &count);
  if (!ozma_gtk_update(root, base, updated, &error) ||
      ozma_gtk_update(root, base, updated, NULL))
    return 2;
  for (int i = 0; i < 20; i++)
    g_main_context_iteration(NULL, FALSE);
  ozma_gtk_watch(root, NULL, NULL, NULL);
  int start, end;
  if (count != 1 || events != 1 ||
      entry != gtk_widget_get_next_sibling(title) ||
      !gtk_editable_get_selection_bounds(GTK_EDITABLE(entry), &start, &end) ||
      start != 1 || end != 3 || !ozma_gtk_update(root, updated, base, &error))
    return 3;
  char *records = ozma_gtk_intent(root, "editor", &error);
  if (!records) {
    g_printerr("%s\n", error->message);
    g_clear_error(&error);
    g_object_unref(root);
    return 1;
  }
  puts(records);
  g_free(records);
  g_object_unref(root);
  return 0;
}
#endif
