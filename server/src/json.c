#include "internal.h"
#include <regex.h>
#include <stdlib.h>
#include <string.h>

/* Validate raw Unicode before cJSON can discard lexical distinctions. */
bool valid_utf8(const unsigned char *s, size_t n) {
    for (size_t i=0;i<n;) {
        uint32_t cp=s[i++]; unsigned more=0; uint32_t min=0;
        if (cp<0x80) continue;
        if (cp>=0xc2 && cp<=0xdf) { more=1; min=0x80; cp&=31; }
        else if (cp>=0xe0 && cp<=0xef) { more=2; min=0x800; cp&=15; }
        else if (cp>=0xf0 && cp<=0xf4) { more=3; min=0x10000; cp&=7; }
        else return false;
        if (n-i<more) return false;
        while (more--) { unsigned b=s[i++]; if ((b&0xc0)!=0x80) return false; cp=(cp<<6)|(b&63); }
        if (cp<min || cp>0x10ffff || (cp>=0xd800 && cp<=0xdfff)) return false;
    }
    return true;
}
typedef struct { const unsigned char *s; size_t n,p; } Scanner;
static void ws(Scanner *s) { while (s->p<s->n && strchr(" \t\r\n",s->s[s->p])) ++s->p; }
static bool take(Scanner *s, unsigned char ch) {
    if (s->p>=s->n || s->s[s->p]!=ch) return false;
    ++s->p; return true;
}
static bool hex4(Scanner *s, unsigned *out) {
    *out=0;
    for (unsigned i=0;i<4;++i) {
        if (s->p==s->n) return false;
        unsigned ch=s->s[s->p++], digit;
        if (ch>='0' && ch<='9') digit=ch-'0';
        else if (ch>='a' && ch<='f') digit=ch-'a'+10;
        else if (ch>='A' && ch<='F') digit=ch-'A'+10;
        else return false;
        *out=(*out<<4)|digit;
    }
    return true;
}
static bool string_token(Scanner *s) {
    if (!take(s,'"')) return false;
    while (s->p<s->n) {
        unsigned ch=s->s[s->p++];
        if (ch=='"') return true;
        if (ch<32) return false;
        if (ch!='\\') continue;
        if (s->p==s->n) return false;
        ch=s->s[s->p++];
        if (ch && strchr("\"\\/bfnrt",ch)) continue;
        if (ch!='u') return false;
        unsigned cp;
        if (!hex4(s,&cp) || cp==0 || (cp>=0xdc00 && cp<=0xdfff)) return false;
        if (cp>=0xd800 && cp<=0xdbff) {
            if (!take(s,'\\') || !take(s,'u') || !hex4(s,&cp) || cp<0xdc00 || cp>0xdfff) return false;
        }
    }
    return false;
}
static bool value(Scanner *s, unsigned depth) {
    ws(s); if (s->p==s->n) return false;
    unsigned ch=s->s[s->p];
    if (ch=='"') return string_token(s);
    if (ch=='{' || ch=='[') {
        if (depth>=16) return false;
        ++s->p; ws(s); unsigned end=ch=='{' ? '}' : ']';
        if (take(s,end)) return true;
        for (;;) {
            if (ch=='{') { if (!string_token(s)) return false; ws(s); if (!take(s,':')) return false; }
            if (!value(s,depth+1)) return false;
            ws(s); if (take(s,end)) return true;
            if (!take(s,',')) return false;
            ws(s);
        }
    }
    if (ch>='0' && ch<='9') {
        uint64_t number=0; size_t begin=s->p;
        while (s->p<s->n && s->s[s->p]>='0' && s->s[s->p]<='9') {
            unsigned digit=s->s[s->p++]-'0';
            if (number>(FSP_JSON_MAX-digit)/10) return false;
            number=number*10+digit;
        }
        return s->p-begin==1 || s->s[begin]!='0';
    }
    const char *literal=ch=='t'?"true":ch=='f'?"false":ch=='n'?"null":NULL;
    if (!literal) return false;
    size_t len=strlen(literal);
    if (s->n-s->p<len || memcmp(s->s+s->p,literal,len)) return false;
    s->p+=len; return true;
}
bool strict_json(const unsigned char *s, size_t n) {
    if (!valid_utf8(s,n) || memchr(s,0,n)) return false;
    Scanner scanner={s,n,0};
    if (!value(&scanner,0)) return false;
    ws(&scanner); return scanner.p==n;
}
static size_t characters(const char *s) {
    size_t n=0;
    for (const unsigned char *p=(const unsigned char *)s;*p;++p) if ((*p&0xc0)!=0x80) ++n;
    return n;
}
bool schema_matches(const cJSON *v, const cJSON *schema) {
    if (!schema || !v) return false;
    const cJSON *type=cJSON_GetObjectItemCaseSensitive(schema,"type");
    const cJSON *prop;
    if (cJSON_IsString(type)) {
        const char *t=type->valuestring;
        if ((!strcmp(t,"object") && !cJSON_IsObject(v)) ||
            (!strcmp(t,"string") && !cJSON_IsString(v)) ||
            (!strcmp(t,"integer") && !cJSON_IsNumber(v)) ||
            (!strcmp(t,"boolean") && !cJSON_IsBool(v))) return false;
    }
    if (cJSON_IsObject(v)) {
        const cJSON *properties=cJSON_GetObjectItemCaseSensitive(schema,"properties");
        const cJSON *required=cJSON_GetObjectItemCaseSensitive(schema,"required");
        cJSON_ArrayForEach(prop,required) if (!cJSON_GetObjectItemCaseSensitive(v,prop->valuestring)) return false;
        cJSON_ArrayForEach(prop,v) {
            const cJSON *rule=cJSON_GetObjectItemCaseSensitive(properties,prop->string);
            if (!rule || !schema_matches(prop,rule)) return false;
        }
        const cJSON *deps=cJSON_GetObjectItemCaseSensitive(schema,"dependencies"), *dep;
        cJSON_ArrayForEach(dep,deps) if (cJSON_GetObjectItemCaseSensitive(v,dep->string)) {
            cJSON_ArrayForEach(prop,dep) if (!cJSON_GetObjectItemCaseSensitive(v,prop->valuestring)) return false;
        }
    } else if (cJSON_IsString(v)) {
        size_t chars=characters(v->valuestring), bytes=strlen(v->valuestring);
        prop=cJSON_GetObjectItemCaseSensitive(schema,"minLength");
        if (prop && chars<prop->valuedouble) return false;
        prop=cJSON_GetObjectItemCaseSensitive(schema,"maxLength");
        if (prop && chars>prop->valuedouble) return false;
        prop=cJSON_GetObjectItemCaseSensitive(schema,"x-maxUtf8Bytes");
        if (prop && bytes>prop->valuedouble) return false;
        prop=cJSON_GetObjectItemCaseSensitive(schema,"x-minUtf8Bytes");
        if (prop && bytes<prop->valuedouble) return false;
        prop=cJSON_GetObjectItemCaseSensitive(schema,"pattern");
        if (prop) {
            regex_t regex;
            if (regcomp(&regex,prop->valuestring,REG_EXTENDED|REG_NOSUB)) return false;
            int rc=regexec(&regex,v->valuestring,0,NULL,0); regfree(&regex);
            if (rc) return false;
        }
    } else if (cJSON_IsNumber(v)) {
        prop=cJSON_GetObjectItemCaseSensitive(schema,"minimum");
        if (prop && v->valuedouble<prop->valuedouble) return false;
        prop=cJSON_GetObjectItemCaseSensitive(schema,"maximum");
        if (prop && v->valuedouble>prop->valuedouble) return false;
    }
    const cJSON *values=cJSON_GetObjectItemCaseSensitive(schema,"enum");
    if (values) {
        bool match=false;
        cJSON_ArrayForEach(prop,values) if (cJSON_Compare(v,prop,true)) match=true;
        if (!match) return false;
    }
    return true;
}
