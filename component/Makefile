# ecat HAL component: lcec's code built against the IgH EtherCAT master,
# configured from the INI file's [ETHERCAT] (or ethercat.yaml).
#
#   make                 build ecat.so (the loader) and the parts for the masters
#                        whose headers are there: ecat_uspace.so, ecat_kernel.so
#   sudo make install    install them in LinuxCNC's module directory
#   make check           build and run the unit tests in tests/
#
# Needs the halcompile and headers of LinuxCNC 2.9 or 2.10 (linuxcnc-uspace-dev,
# or a run-in-place build: ". scripts/rip-environment" first; COMP= names
# another halcompile; ecat_hal.h is the only part that differs), libyaml-dev, and
# one master or both: the userspace master in USPACE_ETHERCAT (the package
# linuxcnc-ethercat-uspace 1.1 or newer, or a master built from source), IgH's
# kernel master 1.6 or newer (libethercat-dev). The unit tests need the
# userspace master's headers.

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

# The component is built once for each master (ecat_variant.h): ecat_uspace.so
# against the userspace master in USPACE_ETHERCAT, ecat_kernel.so against IgH's
# kernel master (1.6 or newer: ecrt.h in IGH_INCLUDE, libethercat.so.1 in the
# system's library paths; package libethercat-dev or a master built from
# source), each when its master's headers are there; ecat.so is the loader that
# opens one of them. ETHERCAT_MASTER=uspace or kernel builds only that part (and
# fails without its master).
IGH_INCLUDE ?= /usr/include
HAVE_USPACE := $(if $(wildcard $(USPACE_BUILD)/include/ecrt.h),uspace)
HAVE_KERNEL := $(if $(wildcard $(IGH_INCLUDE)/ecrt.h),kernel)
ifeq ($(ETHERCAT_MASTER),)
VARIANTS := $(HAVE_USPACE) $(HAVE_KERNEL)
else ifeq ($(ETHERCAT_MASTER),uspace)
VARIANTS := uspace
ifeq (,$(HAVE_USPACE))
  $(error the userspace EtherCAT master is not in $(USPACE_BUILD); set USPACE_ETHERCAT)
endif
else ifeq ($(ETHERCAT_MASTER),kernel)
VARIANTS := kernel
ifeq (,$(HAVE_KERNEL))
  $(error IgH's ecrt.h is not in $(IGH_INCLUDE): install libethercat-dev, or set IGH_INCLUDE)
endif
else
  $(error ETHERCAT_MASTER=$(ETHERCAT_MASTER): uspace, kernel, or empty for both)
endif
VARIANTS := $(strip $(VARIANTS))
ifeq (,$(VARIANTS))
  $(error no EtherCAT master to build against: the userspace master in $(USPACE_BUILD) (USPACE_ETHERCAT) or IgH's ecrt.h in $(IGH_INCLUDE))
endif

ECRT_CFLAGS_uspace := -I$(USPACE_BUILD)/include
ECRT_LIBS_uspace := -L$(USPACE_BUILD)/lib -Wl,-rpath,$(USPACE_ETHERCAT)/lib -l:libethercat.so.2
ECRT_CFLAGS_kernel := $(if $(filter /usr/include,$(IGH_INCLUDE)),,-I$(IGH_INCLUDE))
ECRT_LIBS_kernel := -l:libethercat.so.1

# the unit tests and the tools in tests/ use the userspace master's ecrt.h
ECRT_CFLAGS := $(ECRT_CFLAGS_uspace)
CFLAGS_BASE := $(EXTRA_CFLAGS) -Wall -I. -MMD -MP
CFLAGS_ECAT := $(CFLAGS_BASE) $(ECRT_CFLAGS)

objs := lcec_main.o lcec_ethercat.o lcec_pins.o lcec_malloc.o lcec_lookup.o \
	lcec_modparam.o lcec_devicelist.o lcec_autoshift.o ecat_config.o ecat_iniconfig.o ecat_startcheck.o ecat_syncs.o ecat_irqprio.o ecat_sdoparam.o ecat_events.o ecat_monitor_core.o ecat_pinalias.o ecat_terms.o ecat_frameprobe.o ecat_inframe.o ecat_slavetime.o devices/lcec_generic.o devices/ecat_cia402.o devices/ecat_encoder.o \
	devices/ecat_serial.o devices/ecat_serial_core.o devices/ecat_serial_bridge.o

loader_objs := ecat_loader.o ecat_variant.o ecat_iniconfig.o ecat_terms.o

probe_objs := ecat_rtprobe.o ecat_rtprobe_core.o

PARTS := $(foreach v,$(VARIANTS),ecat_$(v).so)

.PHONY: all install clean check
all: ecat.so $(PARTS) ecat_rtprobe.so

%.o: %.c
	@echo Compiling $<
	@$(CC) -o $@ $(CFLAGS_ECAT) -c $<

build/uspace/%.o: %.c
	@mkdir -p $(dir $@)
	@echo Compiling $< for the userspace master
	@$(CC) -o $@ $(CFLAGS_BASE) $(ECRT_CFLAGS_uspace) -c $<

build/kernel/%.o: %.c
	@mkdir -p $(dir $@)
	@echo Compiling $< for the kernel master
	@$(CC) -o $@ $(CFLAGS_BASE) $(ECRT_CFLAGS_kernel) -c $<

build/loader/%.o: %.c
	@mkdir -p $(dir $@)
	@echo Compiling $< for the loader
	@$(CC) -o $@ $(CFLAGS_BASE) -c $<

-include $(objs:.o=.d) $(probe_objs:.o=.d) $(wildcard build/*/*.d build/*/devices/*.d)

# a module's exported symbols (rtapi_app_main, the parameters) from its
# .rtapi_export section, all others local: $(call link_module,target,objects,libraries)
define link_module
	@echo Linking $(1)
	@ld -d -r -o $(1).tmp $(2)
	@objcopy -j .rtapi_export -O binary $(1).tmp $(1).sym
	@(echo '{ global : '; tr -s '\0' < $(1).sym | xargs -r0 printf '%s;\n' | grep .; echo 'local : * ; };') > $(1).ver
	@$(CC) -shared -Bsymbolic -Wl,--version-script,$(1).ver -o $(1) $(2) $(3)
	@chmod -x $(1)
	@rm -f $(1).tmp $(1).sym $(1).ver
endef

# Not linked to liblinuxcnchal: like LinuxCNC's own modules, ecat.so takes HAL
# and RTAPI from hal_lib.so and rtapi_app, which are loaded when rtapi_app
# loads it. A link to the library made ecat.so look for it in the build tree's
# directory (rpath), which a run-in-place install or the CI build does not
# have; 0.12-0.16 then found it only where LinuxCNC 2.9 was still installed.
ecat_uspace.so: $(addprefix build/uspace/,$(objs))
	$(call link_module,$@,$^,-lm $(ECRT_LIBS_uspace) $(YAML_LIBS) -lpthread -lrt)

ecat_kernel.so: $(addprefix build/kernel/,$(objs))
	$(call link_module,$@,$^,-lm $(ECRT_LIBS_kernel) $(YAML_LIBS) -lpthread -lrt)

# the loader: no master, no HAL; libyaml for master.variant
ecat.so: $(addprefix build/loader/,$(loader_objs))
	$(call link_module,$@,$^,$(YAML_LIBS) -ldl)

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
tests := tests/test_generic tests/test_cia402 tests/test_encoder tests/test_config tests/test_autoshift tests/test_startcheck tests/test_int64 tests/test_events tests/test_bits tests/test_captured tests/test_serial tests/test_serial_bridge tests/test_hal29 tests/test_rtprobe tests/test_monitor tests/test_syncs tests/test_irqprio tests/test_sdoparam tests/test_pinalias tests/test_frameprobe tests/test_inframe tests/test_slavetime tests/test_variant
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
tests/test_variant: tests/test_variant.o tests/fake.o ecat_variant.o ecat_iniconfig.o ecat_terms.o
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
install: ecat.so $(PARTS) ecat_rtprobe.so
	install -d $(DESTDIR)$(RTLIBDIR)
	install -m 644 ecat.so $(PARTS) ecat_rtprobe.so $(DESTDIR)$(RTLIBDIR)/

clean:
	rm -rf build
	rm -f ecat.so ecat_uspace.so ecat_kernel.so ecat_rtprobe.so *.o *.d devices/*.o devices/*.d tests/*.o tests/*.d $(tests) tests/serial_sim_port tests/ini2yaml tests/config_compare *.tmp *.sym *.ver
