//
//  Copyright (C) 2026 ecat authors
//
//  The terms of the component's messages and pins: slave and master, or
//  ETG's SubDevice and MainDevice. ETG's terms are taken when the INI file's
//  [ETHERCAT] has MAINDEVICE or SUBDEVICE lines (EtherCAT Setup writes them
//  so when its window has ETG's terms; ecatsetup/i18n.py).
//
#ifndef _ECAT_TERMS_H_
#define _ECAT_TERMS_H_

/// @brief 1 with ETG's terms, 0 with slave and master (the default).
extern int ecat_terms_etg;

/// @brief A message's text with the terms in use: old with slave and
/// master, etg with ETG's terms. Both are format strings with the same
/// conversions (the compiler checks each).
#define ECAT_T(old, etg) (ecat_terms_etg ? (etg) : (old))

#endif
