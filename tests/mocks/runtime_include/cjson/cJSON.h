#ifndef TEST_CJSON_DECLARATIONS_H
#define TEST_CJSON_DECLARATIONS_H
/* Test-only ABI declarations for the installed cJSON runtime. Production uses libcjson-dev. */
#include <stddef.h>
typedef struct cJSON cJSON;
typedef int cJSON_bool;
cJSON *cJSON_CreateObject(void);
void cJSON_Delete(cJSON *item);
cJSON *cJSON_AddNumberToObject(cJSON *,const char *,double);
cJSON *cJSON_AddStringToObject(cJSON *,const char *,const char *);
cJSON *cJSON_AddNullToObject(cJSON *,const char *);
cJSON *cJSON_AddArrayToObject(cJSON *,const char *);
cJSON_bool cJSON_AddItemToArray(cJSON *,cJSON *);
cJSON *cJSON_GetObjectItemCaseSensitive(const cJSON *,const char *);
char *cJSON_GetStringValue(const cJSON *);
double cJSON_GetNumberValue(const cJSON *);
double cJSON_SetNumberHelper(cJSON *,double);
#define cJSON_SetNumberValue(object,number) cJSON_SetNumberHelper(object, (double)(number))
char *cJSON_PrintUnformatted(const cJSON *);
void cJSON_free(void *);
int cJSON_GetArraySize(const cJSON *);
cJSON *cJSON_GetArrayItem(const cJSON *,int);
cJSON_bool cJSON_IsNull(const cJSON *);
cJSON *cJSON_Parse(const char *);
#endif
