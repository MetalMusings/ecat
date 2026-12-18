//
//  Copyright (C) 2026 ecat authors
//
//  The pins renamed to ETG's terms (SubDevice, MainDevice): made under their
//  old name and given the new one as a HAL alias. HAL shows the alias and
//  finds a pin by either, so a machine's HAL files with the old name still
//  connect.
//
#ifndef _ECAT_PINALIAS_H_
#define _ECAT_PINALIAS_H_

/// @brief Each pin's old and new name after the prefix ("%s.").
typedef struct {
  const char *old_name;
  const char *new_name;
} ecat_pinalias_t;

extern const ecat_pinalias_t ecat_slave_pin_aliases[];
extern const ecat_pinalias_t ecat_master_pin_aliases[];

/// @brief The new name of an old pin suffix in list, or NULL.
const char *ecat_pinalias_new(const ecat_pinalias_t *list, const char *old_name);

/// @brief Give each pin of list under pfx, made with its old name, the new
/// name as its alias. 0, or HAL's error.
int ecat_pinalias_apply(const ecat_pinalias_t *list, const char *pfx);

#endif
