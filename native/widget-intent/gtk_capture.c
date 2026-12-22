#include "gtk_capture.h"
#include "ozma_widget.h"

#include <json-c/json.h>
#include <stdio.h>
#include <string.h>

#define MAX_NODES 256
#define MAX_DEPTH 32

typedef struct {
    GtkWidget *widget;
    const char *parent;
    unsigned depth;
} Pending;

static GQuark capture_error_quark(void) {
    return g_quark_from_static_string("ozma-gtk-capture-error");
}

static void fail(GError **error, const char *message) {
    g_set_error_literal(error, capture_error_quark(), 1, message);
}

static const char *widget_role(GtkWidget *w, const char **label) {
    *label = "";
    if (GTK_IS_WINDOW(w)) {
        *label = gtk_window_get_title(GTK_WINDOW(w));
        return "window";
    }
    if (GTK_IS_LABEL(w)) {
        *label = gtk_label_get_label(GTK_LABEL(w));
        return "label";
    }
    if (GTK_IS_CHECK_BUTTON(w)) {
        *label = gtk_check_button_get_label(GTK_CHECK_BUTTON(w));
        return "toggle";
    }
    if (GTK_IS_TOGGLE_BUTTON(w)) {
        *label = gtk_button_get_label(GTK_BUTTON(w));
        return "toggle";
    }
    if (GTK_IS_BUTTON(w)) {
        GtkWidget *child = gtk_button_get_child(GTK_BUTTON(w));
        if (GTK_IS_LABEL(child)) *label = gtk_label_get_label(GTK_LABEL(child));
        return "button";
    }
    if (GTK_IS_ENTRY(w)) {
        if (!gtk_entry_get_visibility(GTK_ENTRY(w))) return "unsupported";
        *label = gtk_entry_get_placeholder_text(GTK_ENTRY(w));
        return "text-input";
    }
    if (GTK_IS_SCALE(w)) return "range";
    if (GTK_IS_PROGRESS_BAR(w)) return "progress";
    if (GTK_IS_TEXT_VIEW(w)) return "text-area";
    if (GTK_IS_LIST_BOX(w)) return "list";
    if (GTK_IS_LIST_VIEW(w)) return g_object_get_data(G_OBJECT(w),"ozma-tree") ? "tree" : "list";
    if (GTK_IS_COLUMN_VIEW(w)) return "table";
    if (GTK_IS_DROP_DOWN(w)) return "choice";
    if (GTK_IS_BOX(w) || GTK_IS_GRID(w) || GTK_IS_FRAME(w) ||
        GTK_IS_STACK(w) || GTK_IS_SCROLLED_WINDOW(w)) return "group";
    return "unsupported";
}

static gboolean leaf_role(const char *role) {
    return !strcmp(role, "label") || !strcmp(role, "button") ||
           !strcmp(role, "toggle") || !strcmp(role, "text-input") ||
           !strcmp(role, "unsupported") || !strcmp(role, "range") ||
           !strcmp(role, "progress") || !strcmp(role, "text-area") ||
           !strcmp(role, "tree") || !strcmp(role,"table") || !strcmp(role, "list") || !strcmp(role, "choice");
}

char *ozma_gtk_capture(GtkWidget *root, GError **error) {
    if (error && *error) return NULL;
    if (!GTK_IS_WIDGET(root)) {
        fail(error, "root must be a GTK widget");
        return NULL;
    }
    struct json_object *array = json_object_new_array();
    GPtrArray *pending = g_ptr_array_new_with_free_func(g_free);
    GHashTable *ids = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL);
    Pending *first = g_new(Pending, 1);
    *first = (Pending){root, NULL, 0};
    g_ptr_array_add(pending, first);
    guint count = 0;
    gboolean ok = TRUE;

    while (pending->len && ok) {
        g_autofree Pending *item = g_ptr_array_steal_index(pending, pending->len - 1);
        if (count >= MAX_NODES || item->depth >= MAX_DEPTH) {
            fail(error, "widget tree exceeds budget"); ok = FALSE; break;
        }
        GtkWidget *w = item->widget;
        const char *gtkname = gtk_widget_get_name(w);
        const char *type = G_OBJECT_TYPE_NAME(w);
        char *id = (!gtkname || !*gtkname || !strcmp(gtkname, type))
            ? g_strdup_printf("widget-%u", count + 1) : g_strdup(gtkname);
        if (g_hash_table_contains(ids, id)) {
            g_free(id); fail(error, "duplicate widget name"); ok = FALSE; break;
        }
        g_hash_table_add(ids, g_strdup(id));
        const char *label;
        const char *role = widget_role(w, &label);
        struct json_object *node = json_object_new_object();
        json_object_object_add(node, "id", json_object_new_string(id));
        json_object_object_add(node, "parent", item->parent ? json_object_new_string(item->parent) : NULL);
        json_object_object_add(node, "role", json_object_new_string(role));
        json_object_object_add(node, "label", json_object_new_string(label ? label : ""));
        json_object_object_add(node, "visible", json_object_new_boolean(gtk_widget_get_visible(w)));
        json_object_object_add(node, "enabled", json_object_new_boolean(gtk_widget_get_sensitive(w)));
        json_object_array_add(array, node);
        count++;

        if (!leaf_role(role)) {
            /* Gather siblings first, then push in reverse to preserve GTK order. */
            GPtrArray *children = g_ptr_array_new();
            for (GtkWidget *child = gtk_widget_get_first_child(w); child;
                 child = gtk_widget_get_next_sibling(child)) {
                g_ptr_array_add(children, child);
                if (children->len > MAX_NODES) break;
            }
            if (count + pending->len + children->len > MAX_NODES) {
                g_ptr_array_free(children, TRUE); g_free(id);
                fail(error, "widget tree exceeds budget"); ok = FALSE; break;
            }
            for (guint i = children->len; i > 0; --i) {
                Pending *next = g_new(Pending, 1);
                *next = (Pending){g_ptr_array_index(children, i - 1),
                                  g_hash_table_lookup(ids, id), item->depth + 1};
                g_ptr_array_add(pending, next);
            }
            g_ptr_array_free(children, TRUE);
        }
        g_free(id);
    }

    char *result = NULL;
    if (ok) result = g_strdup(json_object_to_json_string_ext(array, JSON_C_TO_STRING_PLAIN));
    json_object_put(array);
    g_hash_table_destroy(ids);
    g_ptr_array_free(pending, TRUE);
    return result;
}

char *ozma_gtk_intent(GtkWidget *root, const char *app_id, GError **error) {
    g_autofree char *nodes = ozma_gtk_capture(root, error);
    if (!nodes) return NULL;
    char *raw = ozma_widget_compile(app_id, nodes);
    if (!raw) {fail(error,"invalid widget inventory"); return NULL;}
    char *result = g_strdup(raw);
    ozma_widget_free(raw);
    return result;
}
#ifdef OZMA_FIXTURE
int main(void) {
    gtk_init();
    GtkWidget *root = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0);
    g_object_ref_sink(root);
    gtk_widget_set_name(root, "root");
    GtkWidget *title = gtk_label_new("Title");
    gtk_widget_set_name(title, "title");
    GtkWidget *name = gtk_entry_new();
    gtk_entry_set_placeholder_text(GTK_ENTRY(name), "Name");
    gtk_widget_set_name(name, "name");
    GtkWidget *ok = gtk_check_button_new_with_label("OK");
    gtk_widget_set_name(ok, "ok");
    GtkWidget *save = gtk_button_new_with_label("Save");
    gtk_widget_set_name(save, "save");
    gtk_box_append(GTK_BOX(root), title);
    gtk_box_append(GTK_BOX(root), name);
    gtk_box_append(GTK_BOX(root), ok);
    gtk_box_append(GTK_BOX(root), save);
    GError *error = NULL;
    char *json = ozma_gtk_intent(root, "editor", &error);
    if (!json) { g_printerr("%s\n", error->message); g_clear_error(&error); return 1; }
    puts(json);
    g_free(json);
    g_object_unref(root);
    return 0;
}
#endif
