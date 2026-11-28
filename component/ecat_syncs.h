//
//  Sync managers the file does not configure.
//
//  ecrt_slave_config_pdos() sets only the sync managers it is given; the
//  others keep the master's default configuration, which comes from the
//  slave's SII. The SII marks a PDO that is not assigned with 0xFF. A device
//  that writes 0 there instead (a Lichuan LC10E: its optional PDOs
//  0x1701-0x1705 and 0x1B01-0x1B04) has them on SM0, the mailbox, which is
//  not standard; they would come into the domain (196 bytes in place of 18)
//  and the drive does not reach OP. Such PDOs on SM0 or SM1, below the first
//  sync manager the file configures, are taken out (the master writes PDO
//  assignments by CoE only from SM2 on, so nothing is sent to the slave),
//  and the event log says so. A device that keeps to the standard is not
//  touched.
//
//  A plain function, without the master, so that it can be unit tested.
//

#ifndef _ECAT_SYNCS_H_
#define _ECAT_SYNCS_H_

#include <stdint.h>

/// The sync managers to clear, into out (room for 2): SM0 and SM1 when they
/// are below the lowest of `configured` (n of them) and have PDOs in the
/// slave's default configuration (default_pdos[0], [1]). Returns their
/// number; 0 when nothing is configured.
int ecat_syncs_to_clear(const uint8_t *configured, int n, const unsigned *default_pdos, uint8_t *out);

#endif
