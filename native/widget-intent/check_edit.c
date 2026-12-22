#include "gtk_edit.h"
#include <stdio.h>
#include <string.h>

static GtkWidget *find(GtkWidget *w, const char *name) {
  if (!strcmp(gtk_widget_get_name(w), name))
    return w;
  for (GtkWidget *c = gtk_widget_get_first_child(w); c;
       c = gtk_widget_get_next_sibling(c)) {
    GtkWidget *match = find(c, name);
    if (match)
      return match;
  }
  return NULL;
}
static void send(const char *proposal, gpointer data) {
  (*(int *)data)++;
  puts(proposal);
}
int main(int argc, char **argv) {
  gtk_init();
  int count = 0;
  if (argc != 3 || ozma_gtk_edit("{}", send, &count, NULL))
    return 1;
  GtkWidget *root = ozma_gtk_edit(argv[1], send, &count, NULL);
  if (!root)
    return 2;
  g_object_ref_sink(root);
  GtkWidget *entry = find(root, argv[2]);
  if (!GTK_IS_ENTRY(entry))
    return 3;
  gtk_editable_set_text(GTK_EDITABLE(entry), "Changed β");
  gtk_entry_set_visibility(GTK_ENTRY(entry), FALSE);
  g_signal_emit_by_name(entry, "activate");
  if (count)
    return 4;
  gtk_entry_set_visibility(GTK_ENTRY(entry), TRUE);
  g_signal_emit_by_name(entry, "activate");
  g_object_unref(root);
  return count == 1 ? 0 : 5;
}
