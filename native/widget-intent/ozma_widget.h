#pragma once
#ifdef __cplusplus
extern "C" {
#endif
char *ozma_widget_compile(const char *app_id, const char *nodes);
char *ozma_widget_validate(const char *records);
void ozma_widget_free(char *records);
#ifdef __cplusplus
}
#endif
