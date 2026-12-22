#ifndef OZMA_GTK_RENDER_H
#define OZMA_GTK_RENDER_H

#include <gtk/gtk.h>

G_BEGIN_DECLS
typedef void (*OzmaGtkDispatch)(const char *id, const char *event,
                                const char *value, gpointer data);
GtkWidget *ozma_gtk_render(const char *records, OzmaGtkDispatch dispatch,
                           gpointer data, GError **error);
gboolean ozma_gtk_update(GtkWidget *root, const char *before, const char *after,
                         GError **error);
typedef void (*OzmaGtkChanged)(const char *records, gpointer data);
void ozma_gtk_watch(GtkWidget *root, const char *app_id,
                    OzmaGtkChanged callback, gpointer data);
G_END_DECLS

#endif
