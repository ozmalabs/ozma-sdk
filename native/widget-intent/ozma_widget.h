#pragma once
#ifdef __cplusplus
extern "C" {
#endif
char *ozma_widget_compile(const char *app_id, const char *nodes);
char *ozma_widget_validate(const char *records);
char *ozma_widget_model(const char *model);
char *ozma_widget_bind(const char *records, const char *policy);
char *ozma_widget_propose(const char *records, const char *event);
typedef int (*OzmaWidgetOwner)(const char *proposal, void *data);
int ozma_widget_dispatch(const char *records, const char *event, OzmaWidgetOwner owner, void *data);
char *ozma_widget_difference(const char *before, const char *after);
char *ozma_widget_apply(const char *before, const char *delta);
void ozma_widget_free(char *records);
#ifdef __cplusplus
}
#endif
