#ifndef FSP_RESERVATION_H
#define FSP_RESERVATION_H
#include "fsp_types.h"

/* reservation.h: all calls require namespace lock */
FspCode reserve_upload(Db *db, const ResourceRef *parent,
                        const char *name, uint64_t size,
                        const char *sha256, uint64_t sid,
                        UploadReservation *out);
FspCode pin_read(Db *db, const ResourceRef *r, uint64_t sid,
                 Reservation *out);
FspCode reserve_mutation(Db *db, const MutationScope *scope,
                         uint64_t sid, Reservation *out);
bool reservation_valid(const Reservation *r);
void reservation_release(Reservation *r);
#endif /* FSP_RESERVATION_H */
