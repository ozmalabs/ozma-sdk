#ifndef OZMA_GTK_RENDER_H
#define OZMA_GTK_RENDER_H

#include <gtk/gtk.h>

G_BEGIN_DECLS
typedef void (*OzmaGtkDispatch)(const char *id, const char *event,
                                const char *value, gpointer data);
GtkWidget *ozma_gtk_render(const char *records, OzmaGtkDispatch dispatch,
                           gpointer data, GError **error);
G_END_DECLS

#endif
