#ifndef OZMA_GTK_CAPTURE_H
#define OZMA_GTK_CAPTURE_H

#include <gtk/gtk.h>
G_BEGIN_DECLS
char *ozma_gtk_intent(GtkWidget *root, const char *app_id, GError **error);

/* Returns a compact JSON array of widget metadata. The caller owns the
 * returned string and must release it with g_free(). */
char *ozma_gtk_capture(GtkWidget *root, GError **error);
G_END_DECLS

#endif
