#include "gtk_render.h"
#include "ozma_widget.h"

#include <json-c/json.h>
#include <string.h>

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
        ? json_object_get_string(v) : fallback;
}

static gboolean bool_field(struct json_object *obj, const char *key,
                           gboolean fallback) {
    struct json_object *v = NULL;
    return json_object_object_get_ex(obj, key, &v) &&
           json_object_is_type(v, json_type_boolean)
        ? json_object_get_boolean(v) : fallback;
}

static gboolean live(Binding *b) {
    return b->dispatch && gtk_widget_is_visible(b->widget) && gtk_widget_is_sensitive(b->widget);
}

static void button_activate(GtkButton *button, gpointer p) {
    (void)button;
    Binding *b = p;
    if (live(b)) b->dispatch(b->id, "activate", "", b->data);
}

static void toggle_changed(GtkCheckButton *button, gpointer p) {
    Binding *b = p;
    if (live(b)) b->dispatch(b->id, "toggle",
        gtk_check_button_get_active(button) ? "true" : "false", b->data);
}

static void entry_activate(GtkEntry *entry, gpointer p) {
    Binding *b = p;
    if (live(b) && gtk_entry_get_visibility(entry)) b->dispatch(b->id, "submit", gtk_editable_get_text(GTK_EDITABLE(entry)), b->data);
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
    b->dispatch = dispatch; b->data = data; b->id = g_strdup(id); b->widget = w;
    return b;
}

GtkWidget *ozma_gtk_render(const char *records, OzmaGtkDispatch dispatch,
                           gpointer data, GError **error) {
    if (error && *error) return NULL;
    if (!records) { render_fail(error, "records are required"); return NULL; }
    char *validated = ozma_widget_validate(records);
    if (!validated) { render_fail(error, "invalid widget inventory"); return NULL; }
    struct json_tokener *tok = json_tokener_new();
    struct json_object *array = json_tokener_parse_ex(tok, validated, (int)strlen(validated));
    ozma_widget_free(validated);
    if (json_tokener_get_error(tok) != json_tokener_success || !array ||
        !json_object_is_type(array, json_type_array)) {
        if (array) json_object_put(array);
        json_tokener_free(tok);
        render_fail(error, "validator returned malformed nodes"); return NULL;
    }
    json_tokener_free(tok);

    guint n = json_object_array_length(array);
    if (!n || n > 256) { json_object_put(array); render_fail(error, "invalid node count"); return NULL; }
    GtkWidget **widgets = g_new0(GtkWidget *, n);
    GtkWidget *root = NULL;
    gboolean ok = TRUE;
    for (guint i = 0; i < n && ok; i++) {
        struct json_object *node = json_object_array_get_idx(array, i);
        const char *id = str_field(node, "id", NULL), *role = str_field(node, "role", NULL);
        const char *label = str_field(node, "label", "");
        const char *parent = str_field(node, "parent", NULL);
        gboolean enabled = bool_field(node, "enabled", TRUE), visible = bool_field(node, "visible", TRUE);
        GtkWidget *w = NULL;
        if (!id || !role) { ok = FALSE; break; }
        if (!strcmp(role,"group")) w = gtk_box_new(GTK_ORIENTATION_VERTICAL, 6);
        else if (!strcmp(role,"window")) { w = gtk_window_new(); gtk_window_set_title(GTK_WINDOW(w), label); }
        else if (!strcmp(role,"label")) w = gtk_label_new(label);
        else if (!strcmp(role,"button")) w = gtk_button_new_with_label(label);
        else if (!strcmp(role,"toggle")) w = gtk_check_button_new_with_label(label);
        else if (!strcmp(role,"text-input")) { w = gtk_entry_new(); gtk_entry_set_placeholder_text(GTK_ENTRY(w), label); }
        else if (!strcmp(role,"range")) w = gtk_scale_new_with_range(GTK_ORIENTATION_HORIZONTAL, 0, 100, 1);
        else if (!strcmp(role,"progress")) w = gtk_progress_bar_new();
        else if (!strcmp(role,"choice")) w=gtk_drop_down_new(NULL,NULL);
        else if (!strcmp(role,"list")) w = gtk_list_box_new();
        else if (!strcmp(role,"text-area")) w = gtk_text_view_new();
        else if (!strcmp(role,"table")) w=gtk_column_view_new(NULL);
        else if (!strcmp(role,"tree")) { w=gtk_list_view_new(NULL,NULL); g_object_set_data(G_OBJECT(w),"ozma-tree",GINT_TO_POINTER(1)); }
        else { ok = FALSE; break; }
        gtk_widget_set_name(w, id); gtk_widget_set_sensitive(w, enabled); if(parent)gtk_widget_set_visible(w, visible);
        if (!parent) {
            if (root) { ok = FALSE; break; }
            root = w;
        } else {
            guint pi;
            for (pi = 0; pi < i; pi++) if (!strcmp(str_field(json_object_array_get_idx(array, pi), "id", ""), parent)) break;
            if (pi == i || !widgets[pi]) { ok = FALSE; break; }
            GtkWidget *p = widgets[pi];
            if (GTK_IS_BOX(p)) gtk_box_append(GTK_BOX(p), w);
            else if (GTK_IS_WINDOW(p) && !gtk_window_get_child(GTK_WINDOW(p))) gtk_window_set_child(GTK_WINDOW(p), w);
            else { g_object_ref_sink(w); g_object_unref(w); ok = FALSE; break; }
        }
        widgets[i] = w;
        if (dispatch && GTK_IS_BUTTON(w) && !GTK_IS_CHECK_BUTTON(w))
            g_signal_connect_data(w, "clicked", G_CALLBACK(button_activate), bind_widget(w,id,dispatch,data), binding_free, 0);
        if (dispatch && GTK_IS_CHECK_BUTTON(w))
            g_signal_connect_data(w, "toggled", G_CALLBACK(toggle_changed), bind_widget(w,id,dispatch,data), binding_free, 0);
        if (dispatch && GTK_IS_ENTRY(w))
            g_signal_connect_data(w, "activate", G_CALLBACK(entry_activate), bind_widget(w,id,dispatch,data), binding_free, 0);
    }
    gboolean show=bool_field(json_object_array_get_idx(array,0),"visible",FALSE);
    g_free(widgets); json_object_put(array);
    if (!ok || !root) { if (GTK_IS_WINDOW(root))gtk_window_destroy(GTK_WINDOW(root));else if(root){g_object_ref_sink(root);g_object_unref(root);} render_fail(error, "unsupported or structurally invalid inventory"); return NULL; }
    g_object_ref_sink(root);
    gtk_widget_set_visible(root,show);
    return root;
}

#ifdef OZMA_FIXTURE
#include "gtk_capture.h"
#include <stdio.h>
static void observe(const char *id,const char *event,const char *value,gpointer data){
    *(int*)data+=(!strcmp(id,"save")&&!strcmp(event,"activate")&&!*value)?1:100;
}
int main(void) {
    gtk_init();
    GString *input = g_string_new(NULL); char buf[4096]; size_t got;
    while ((got = fread(buf, 1, sizeof buf, stdin)) != 0) g_string_append_len(input, buf, got);
    GError *error = NULL;
    int events=0;
    GtkWidget *root = ozma_gtk_render(input->str, observe, &events, &error);
    g_string_free(input, TRUE);
    if (!root) { g_printerr("%s\n", error ? error->message : "render failed"); g_clear_error(&error); return 1; }
    if(events)return 1;
    g_signal_emit_by_name(gtk_widget_get_last_child(root),"clicked");
    if(events!=1)return 1;
    char *records = ozma_gtk_intent(root, "editor", &error);
    if (!records) { g_printerr("%s\n", error->message); g_clear_error(&error); g_object_unref(root); return 1; }
    puts(records); g_free(records); g_object_unref(root); return 0;
}
#endif
