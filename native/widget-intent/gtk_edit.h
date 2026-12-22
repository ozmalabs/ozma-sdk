#pragma once

#include <gtk/gtk.h>

G_BEGIN_DECLS

typedef void (*OzmaGtkProposal)(const char *proposal, gpointer data);

GtkWidget *ozma_gtk_edit(const char *model, OzmaGtkProposal emit, gpointer data,
                         GError **error);

G_END_DECLS
