#include "gtk_edit.h"
#include "ozma_widget.h"

#include <json-c/json.h>
#include <string.h>

typedef struct {
  OzmaGtkProposal emit;
  gpointer data;
  char *type;
  gint64 revision;
  guint a, b;
  char *id;
  gboolean bold, italic;
} EditBinding;

static GQuark edit_error_quark(void) {
  return g_quark_from_static_string("ozma-gtk-edit-error");
}

static const char *field_string(struct json_object *o, const char *key) {
  struct json_object *v = NULL;
  return json_object_object_get_ex(o, key, &v) &&
                 json_object_is_type(v, json_type_string)
             ? json_object_get_string(v)
             : "";
}

static gboolean field_bool(struct json_object *o, const char *key) {
  struct json_object *v = NULL;
  return json_object_object_get_ex(o, key, &v) &&
         json_object_is_type(v, json_type_boolean) &&
         json_object_get_boolean(v);
}

static void binding_free(gpointer p, GClosure *closure) {
  (void)closure;
  EditBinding *b = p;
  g_free(b->type);
  g_free(b->id);
  g_free(b);
}

static struct json_object *proposal(EditBinding *b, GtkEntry *entry,
                                    const char *value) {
  struct json_object *o = json_object_new_object();
  json_object_object_add(o, "revision", json_object_new_int64(b->revision));
  json_object_object_add(o, "op", json_object_new_string(b->type));
  if (!strcmp(b->type, "cell")) {
    json_object_object_add(o, "row", json_object_new_int(b->a));
    json_object_object_add(o, "column", json_object_new_int(b->b));
    json_object_object_add(o, "before",
                           json_object_new_string(g_object_get_data(
                               G_OBJECT(entry), "ozma-before")));
    json_object_object_add(o, "value", json_object_new_string(value));
  } else if (!strcmp(b->type, "rename")) {
    json_object_object_add(o, "id", json_object_new_string(b->id));
    json_object_object_add(o, "before",
                           json_object_new_string(g_object_get_data(
                               G_OBJECT(entry), "ozma-before")));
    json_object_object_add(o, "value", json_object_new_string(value));
  } else {
    json_object_object_add(o, "paragraph", json_object_new_int(b->a));
    json_object_object_add(o, "run", json_object_new_int(b->b));
    struct json_object *before = json_object_new_object(),
                       *after = json_object_new_object();
    json_object_object_add(before, "text",
                           json_object_new_string(g_object_get_data(
                               G_OBJECT(entry), "ozma-before")));
    json_object_object_add(before, "bold", json_object_new_boolean(b->bold));
    json_object_object_add(before, "italic",
                           json_object_new_boolean(b->italic));
    json_object_object_add(after, "text", json_object_new_string(value));
    json_object_object_add(after, "bold", json_object_new_boolean(b->bold));
    json_object_object_add(after, "italic", json_object_new_boolean(b->italic));
    json_object_object_add(o, "before", before);
    json_object_object_add(o, "value", after);
  }
  return o;
}

static void entry_enter(GtkEntry *entry, gpointer data) {
  if (!gtk_entry_get_visibility(entry) ||
      !gtk_widget_is_sensitive(GTK_WIDGET(entry)) ||
      !gtk_widget_is_visible(GTK_WIDGET(entry)) ||
      !gtk_editable_get_editable(GTK_EDITABLE(entry)))
    return;
  EditBinding *b = data;
  struct json_object *o =
      proposal(b, entry, gtk_editable_get_text(GTK_EDITABLE(entry)));
  const char *s = json_object_to_json_string_ext(o, JSON_C_TO_STRING_PLAIN);
  b->emit(s, b->data);
  json_object_put(o);
}

static GtkWidget *entry_new(const char *text, const char *name,
                            const char *accessible, EditBinding *b) {
  GtkWidget *e = gtk_entry_new();
  gtk_editable_set_editable(GTK_EDITABLE(e), b != NULL);
  gtk_editable_set_text(GTK_EDITABLE(e), text);
  g_object_set_data_full(G_OBJECT(e), "ozma-before", g_strdup(text), g_free);
  gtk_widget_set_name(e, name);
  gtk_accessible_update_property(GTK_ACCESSIBLE(e),
                                 GTK_ACCESSIBLE_PROPERTY_LABEL, accessible, -1);
  if (b)
    g_signal_connect_data(e, "activate", G_CALLBACK(entry_enter), b,
                          binding_free, 0);
  return e;
}

static EditBinding *binding_new(OzmaGtkProposal emit, gpointer data,
                                const char *type, gint64 revision, guint a,
                                guint b, const char *id, gboolean bold,
                                gboolean italic) {
  EditBinding *x = g_new0(EditBinding, 1);
  x->emit = emit;
  x->data = data;
  x->type = g_strdup(type);
  x->revision = revision;
  x->a = a;
  x->b = b;
  x->id = id ? g_strdup(id) : NULL;
  x->bold = bold;
  x->italic = italic;
  return x;
}

static void tree_add(GtkBox *box, struct json_object *nodes, guint depth,
                     guint *serial, OzmaGtkProposal emit, gpointer data,
                     gint64 revision) {
  for (guint i = 0; i < json_object_array_length(nodes); i++) {
    struct json_object *n = json_object_array_get_idx(nodes, i);
    guint ix = (*serial)++;
    char *name = g_strdup_printf("tree-%u", ix);
    char *label = g_strdup_printf("Tree level %u, node %u", depth + 1, ix + 1);
    EditBinding *b = emit ? binding_new(emit, data, "rename", revision, 0, 0,
                                        field_string(n, "id"), FALSE, FALSE)
                          : NULL;
    GtkWidget *e = entry_new(field_string(n, "label"), name, label, b);
    gtk_widget_set_margin_start(e, depth * 16);
    gtk_box_append(box, e);
    tree_add(box, json_object_object_get(n, "children"), depth + 1, serial,
             emit, data, revision);
    g_free(label);
    g_free(name);
  }
}

GtkWidget *ozma_gtk_edit(const char *model, OzmaGtkProposal emit, gpointer data,
                         GError **error) {
  if (error && *error)
    return NULL;
  char *normalized = model ? ozma_widget_model(model) : NULL;
  if (!normalized) {
    g_set_error_literal(error, edit_error_quark(), 1, "invalid widget model");
    return NULL;
  }
  struct json_tokener *t = json_tokener_new_ex(64);
  struct json_object *o =
      json_tokener_parse_ex(t, normalized, (int)strlen(normalized));
  ozma_widget_free(normalized);
  if (json_tokener_get_error(t) != json_tokener_success || !o ||
      !json_object_is_type(o, json_type_object)) {
    if (o)
      json_object_put(o);
    json_tokener_free(t);
    g_set_error_literal(error, edit_error_quark(), 1,
                        "validator returned malformed model");
    return NULL;
  }
  json_tokener_free(t);
  const char *type = field_string(o, "type");
  struct json_object *rv = json_object_object_get(o, "revision");
  gint64 revision = rv ? json_object_get_int64(rv) : 0;
  GtkWidget *root = gtk_box_new(GTK_ORIENTATION_VERTICAL, 4);
  gtk_widget_set_name(root, "widget-edit");
  if (!strcmp(type, "table")) {
    struct json_object *cols = json_object_object_get(o, "columns");
    struct json_object *rows = json_object_object_get(o, "rows");
    GtkWidget *grid = gtk_grid_new();
    gtk_grid_set_row_spacing(GTK_GRID(grid), 2);
    gtk_grid_set_column_spacing(GTK_GRID(grid), 4);
    for (guint c = 0; c < json_object_array_length(cols); c++) {
      const char *v =
          json_object_get_string(json_object_array_get_idx(cols, c));
      GtkWidget *h = gtk_label_new(v);
      gtk_accessible_update_property(GTK_ACCESSIBLE(h),
                                     GTK_ACCESSIBLE_PROPERTY_LABEL, v, -1);
      gtk_grid_attach(GTK_GRID(grid), h, (int)c, 0, 1, 1);
    }
    for (guint r = 0; r < json_object_array_length(rows); r++) {
      struct json_object *row = json_object_array_get_idx(rows, r);
      for (guint c = 0; c < json_object_array_length(cols); c++) {
        char *name = g_strdup_printf("cell-%u-%u", r, c);
        const char *v =
            json_object_get_string(json_object_array_get_idx(row, c));
        EditBinding *b = emit ? binding_new(emit, data, "cell", revision, r, c,
                                            NULL, FALSE, FALSE)
                              : NULL;
        g_autofree char *accessible = g_strdup_printf(
            "Row %u, column %u, %s", r + 1, c + 1,
            json_object_get_string(json_object_array_get_idx(cols, c)));
        GtkWidget *e = entry_new(v, name, accessible, b);
        gtk_grid_attach(GTK_GRID(grid), e, (int)c, (int)r + 1, 1, 1);
        g_free(name);
      }
    }
    gtk_box_append(GTK_BOX(root), grid);
  } else if (!strcmp(type, "tree")) {
    guint serial = 0;
    tree_add(GTK_BOX(root), json_object_object_get(o, "nodes"), 0, &serial,
             emit, data, revision);
  } else if (!strcmp(type, "document")) {
    struct json_object *paras = json_object_object_get(o, "paragraphs");
    for (guint p = 0; p < json_object_array_length(paras); p++) {
      struct json_object *para = json_object_array_get_idx(paras, p);
      GtkWidget *line = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0);
      for (guint r = 0; r < json_object_array_length(para); r++) {
        struct json_object *run = json_object_array_get_idx(para, r);
        const char *text = field_string(run, "text");
        g_autofree char *accessible =
            g_strdup_printf("Paragraph %u, run %u", p + 1, r + 1);
        GtkWidget *e =
            entry_new(text, "", accessible,
                      emit ? binding_new(emit, data, "replace_run", revision, p,
                                         r, NULL, field_bool(run, "bold"),
                                         field_bool(run, "italic"))
                           : NULL);
        PangoAttrList *attrs = pango_attr_list_new();
        if (field_bool(run, "bold"))
          pango_attr_list_insert(attrs,
                                 pango_attr_weight_new(PANGO_WEIGHT_BOLD));
        if (field_bool(run, "italic"))
          pango_attr_list_insert(attrs,
                                 pango_attr_style_new(PANGO_STYLE_ITALIC));
        gtk_entry_set_attributes(GTK_ENTRY(e), attrs);
        pango_attr_list_unref(attrs);
        char *name = g_strdup_printf("run-%u-%u", p, r);
        gtk_widget_set_name(e, name);
        g_free(name);
        gtk_box_append(GTK_BOX(line), e);
      }
      gtk_box_append(GTK_BOX(root), line);
    }
  } else {
    g_object_unref(root);
    root = NULL;
    g_set_error_literal(error, edit_error_quark(), 1,
                        "unsupported widget model");
  }
  json_object_put(o);
  return root;
}
