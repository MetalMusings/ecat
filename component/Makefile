# ecat HAL component (ecat.so): lcec's code built against the userspace IgH
# EtherCAT master, configured from ethercat.yaml.
#
#   make                 build ecat.so
#   sudo make install    install it in LinuxCNC's module directory
#   make check           build and run the unit tests in tests/
#
# Needs the halcompile and headers of LinuxCNC 2.9 or 2.10 (linuxcnc-uspace-dev,
# or a run-in-place build: ". scripts/rip-environment" first; COMP= names
# another halcompile; ecat_hal.h is the only part that differs), libyaml-dev, and the
# userspace master installed in USPACE_ETHERCAT: the package
# linuxcnc-ethercat-uspace 1.1 or newer, or a master built from source.

.DEFAULT_GOAL := all

# YAML_STATIC=1 links libyaml into ecat.so (the installation archive for a
# run-in-place LinuxCNC uses it, so that the user needs no libyaml package).
ifeq ($(YAML_STATIC),1)
YAML_LIBS := -Wl,-Bstatic -lyaml -Wl,-Bdynamic
else
YAML_LIBS := -lyaml
endif

USPACE_ETHERCAT ?= /opt/linuxcnc-ethercat-uspace
# A package build can take the master's headers and libraries from a staging
# directory, while the run-time path (rpath) stays USPACE_ETHERCAT.
USPACE_SYSROOT ?=
USPACE_BUILD := $(USPACE_SYSROOT)$(USPACE_ETHERCAT)

COMP ?= $(shell which halcompile)
ifeq (, $(COMP))
  $(error halcompile not found: install linuxcnc-uspace-dev)
endif
MODINC := $(shell $(COMP) --print-modinc)
include $(MODINC)

# ETHERCAT_MASTER=kernel: built against IgH's kernel master instead, through
# its libethercat (libethercat-dev: ecrt.h and the library in the system's
# paths). Experimental: what the kernel master lacks is left out (frame
# statistics, two frames a cycle, the stop guard, the master's messages).
ifeq ($(ETHERCAT_MASTER),kernel)
ECRT_CFLAGS :=
ECRT_LIBS := -lethercat
ifeq (, $(wildcard /usr/include/ecrt.h))
  $(error IgH's ecrt.h is not in /usr/include: install libethercat-dev)
endif
else
ECRT_CFLAGS := -I$(USPACE_BUILD)/include
ECRT_LIBS := -L$(USPACE_BUILD)/lib -Wl,-rpath,$(USPACE_ETHERCAT)/lib -l:libethercat.so.2
ifeq (, $(wildcard $(USPACE_BUILD)/include/ecrt.h))
  $(error the userspace EtherCAT master is not in $(USPACE_BUILD); set USPACE_ETHERCAT)
endif
endif

CFLAGS_ECAT := $(EXTRA_CFLAGS) -Wall -I. $(ECRT_CFLAGS) -MMD -MP

objs := lcec_main.o lcec_ethercat.o lcec_pins.o lcec_malloc.o lcec_lookup.o \
	lcec_modparam.o lcec_devicelist.o lcec_autoshift.o ecat_config.o ecat_iniconfig.o ecat_startcheck.o ecat_syncs.o ecat_irqprio.o ecat_sdoparam.o ecat_events.o ecat_monitor_core.o ecat_pinalias.o ecat_terms.o ecat_frameprobe.o ecat_inframe.o ecat_slavetime.o devices/lcec_generic.o devices/ecat_cia402.o devices/ecat_encoder.o \
	devices/ecat_serial.o devices/ecat_serial_core.o devices/ecat_serial_bridge.o

probe_objs := ecat_rtprobe.o ecat_rtprobe_core.o

.PHONY: all install clean check
all: ecat.so ecat_rtprobe.so

%.o: %.c
	@echo Compiling $<
	@$(CC) -o $@ $(CFLAGS_ECAT) -c $<

-include $(objs:.o=.d) $(probe_objs:.o=.d)

# Not linked to liblinuxcnchal: like LinuxCNC's own modules, ecat.so takes HAL
# and RTAPI from hal_lib.so and rtapi_app, which are loaded when rtapi_app
# loads it. A link to the library made ecat.so look for it in the build tree's
# directory (rpath), which a run-in-place install or the CI build does not
# have; 0.12-0.16 then found it only where LinuxCNC 2.9 was still installed.
ecat.so: $(objs)
	@echo Linking $@
	@ld -d -r -o $@.tmp $(objs)
	@objcopy -j .rtapi_export -O binary $@.tmp $@.sym
	@(echo '{ global : '; tr -s '\0' < $@.sym | xargs -r0 printf '%s;\n' | grep .; echo 'local : * ; };') > $@.ver
	@$(CC) -shared -Bsymbolic -Wl,--version-script,$@.ver -o $@ $(objs) -lm \
	  $(ECRT_LIBS) $(YAML_LIBS) -lpthread -lrt
	@chmod -x $@
	@rm -f $@.tmp $@.sym $@.ver

# ecat_rtprobe.so: the time of every thread run, for EtherCAT Setup's
# real-time check (ecat_rtprobe_core.h). No master, no libyaml.
ecat_rtprobe.so: $(probe_objs)
	@echo Linking $@
	@ld -d -r -o $@.tmp $(probe_objs)
	@objcopy -j .rtapi_export -O binary $@.tmp $@.sym
	@(echo '{ global : '; tr -s '\0' < $@.sym | xargs -r0 printf '%s;\n' | grep .; echo 'local : * ; };') > $@.ver
	@$(CC) -shared -Bsymbolic -Wl,--version-script,$@.ver -o $@ $(probe_objs) -lrt
	@chmod -x $@
	@rm -f $@.tmp $@.sym $@.ver

# Unit tests: a device's code with a fake of HAL, the master and lcec
# (tests/fake.c), so that its read and write functions run without a bus.
tests := tests/test_generic tests/test_cia402 tests/test_encoder tests/test_config tests/test_autoshift tests/test_startcheck tests/test_int64 tests/test_events tests/test_bits tests/test_captured tests/test_serial tests/test_serial_bridge tests/test_hal29 tests/test_rtprobe tests/test_monitor tests/test_syncs tests/test_irqprio tests/test_sdoparam tests/test_pinalias tests/test_frameprobe tests/test_inframe tests/test_slavetime
tests/test_generic: tests/test_generic.o tests/fake.o devices/lcec_generic.o
tests/test_cia402: tests/test_cia402.o tests/fake.o tests/fake_generic.o devices/ecat_cia402.o ecat_events.o ecat_monitor_core.o
tests/test_encoder: tests/test_encoder.o tests/fake.o tests/fake_generic.o devices/ecat_encoder.o
tests/test_config: tests/test_config.o tests/fake.o tests/fake_generic.o ecat_config.o ecat_iniconfig.o ecat_terms.o devices/ecat_serial_core.o
tests/test_autoshift: tests/test_autoshift.o tests/fake.o tests/fake_generic.o lcec_autoshift.o
tests/test_startcheck: tests/test_startcheck.o tests/fake.o tests/fake_generic.o ecat_startcheck.o ecat_terms.o
tests/test_int64: tests/test_int64.o tests/fake.o tests/fake_generic.o
tests/test_bits: tests/test_bits.o tests/fake.o tests/fake_generic.o
tests/test_captured: tests/test_captured.o tests/fake.o tests/fake_generic.o devices/ecat_cia402.o
tests/test_serial: tests/test_serial.o tests/sim_el60xx.o tests/fake.o tests/fake_generic.o devices/ecat_serial.o devices/ecat_serial_core.o
tests/test_serial_bridge: tests/test_serial_bridge.o tests/sim_el60xx.o tests/sim_modbus.o tests/fake.o tests/fake_generic.o devices/ecat_serial_bridge.o devices/ecat_serial_core.o
tests/test_serial_bridge: TEST_LIBS = -lmodbus -lpthread
tests/test_hal29: tests/test_hal29.o tests/fake.o
tests/test_rtprobe: tests/test_rtprobe.o tests/fake.o ecat_rtprobe_core.o
tests/test_events: tests/test_events.o tests/fake.o tests/fake_generic.o ecat_events.o
tests/test_syncs: tests/test_syncs.o ecat_syncs.o
tests/test_irqprio: tests/test_irqprio.o ecat_irqprio.o
tests/test_sdoparam: tests/test_sdoparam.o ecat_sdoparam.o
tests/test_pinalias: tests/test_pinalias.o tests/fake.o tests/fake_generic.o ecat_pinalias.o
tests/test_frameprobe: tests/test_frameprobe.o tests/fake.o tests/fake_generic.o ecat_frameprobe.o
tests/test_inframe: tests/test_inframe.o tests/fake.o tests/fake_generic.o ecat_inframe.o
tests/test_monitor: tests/test_monitor.o tests/fake.o tests/fake_generic.o ecat_events.o ecat_monitor_core.o
tests/test_slavetime: tests/test_slavetime.o tests/fake.o tests/fake_generic.o ecat_slavetime.o
-include tests/*.d

$(tests):
	@echo Linking $@
	@$(CC) -o $@ $^ -lm -lyaml $(TEST_LIBS)

# Not a test: a serial port with a simulated terminal and Modbus slave
# behind it, for scripts/serial-mb2hal-test.
tests/serial_sim_port: tests/serial_sim_port.o tests/sim_el60xx.o tests/sim_modbus.o tests/fake.o tests/fake_generic.o \
	devices/ecat_serial_bridge.o devices/ecat_serial_core.o
	@echo Linking $@
	@$(CC) -o $@ $^ -lm -lyaml -lpthread

# Not a test: an INI file's [ETHERCAT] as the YAML text the component reads,
# for tests/test_iniconfig.py.
tests/ini2yaml: tests/ini2yaml.o ecat_iniconfig.o ecat_terms.o
	@echo Linking $@
	@$(CC) -o $@ $^

# Not a test: the records from a YAML file and an INI file compared, for
# tests/test_iniconfig.py.
tests/config_compare: tests/config_compare.o tests/fake.o tests/fake_generic.o ecat_config.o ecat_iniconfig.o ecat_terms.o devices/ecat_serial_core.o
	@echo Linking $@
	@$(CC) -o $@ $^ -lm -lyaml

check: $(tests) tests/ini2yaml tests/config_compare
	@fail=0; for t in $(tests); do $$t || fail=1; done; exit $$fail

# Makefile.modinc has an install target of its own; this one replaces it.
install: ecat.so ecat_rtprobe.so
	install -d $(DESTDIR)$(RTLIBDIR)
	install -m 644 ecat.so ecat_rtprobe.so $(DESTDIR)$(RTLIBDIR)/

clean:
	rm -f ecat.so ecat_rtprobe.so *.o *.d devices/*.o devices/*.d tests/*.o tests/*.d $(tests) tests/serial_sim_port tests/ini2yaml tests/config_compare *.tmp *.sym *.ver
