# ---------------------------------------------------------------
#  QEMU Cortex-M33 quirc decode test
#
#  Targets:
#    make           – build ELF for QEMU (Cortex-M33)
#    make test      – build + run in QEMU, assert PASS
#    make native    – build + run natively (host compiler)
#    make clean     – remove build artefacts
#
#  Inspired by:
#    https://github.com/ajblane/armv8m-hello
#    https://github.com/passingduck/cortex-m-hello-world
# ---------------------------------------------------------------

# ---- Paths -------------------------------------------------------
QUIRC_DIR  := ../../ext/quirc/lib
TESTS_DIR  := ..
BUILD_DIR  := build

# ---- ARM cross-compilation ----------------------------------------
CROSS      := arm-none-eabi-
CC         := $(CROSS)gcc
OBJCOPY    := $(CROSS)objcopy
SIZE       := $(CROSS)size

CPU_FLAGS  := -mcpu=cortex-m33 -mthumb -mfloat-abi=hard -mfpu=fpv5-sp-d16

CFLAGS     := $(CPU_FLAGS) -O2 -g -Wall -DNDEBUG \
              -fdata-sections -ffunction-sections \
              -I$(QUIRC_DIR)

LDFLAGS    := $(CPU_FLAGS) --specs=nano.specs -nostartfiles \
              -T cortex-m33.ld -Wl,--gc-sections \
              -Wl,-Map=$(BUILD_DIR)/test_quirc.map -lm

# ---- Source files --------------------------------------------------
QUIRC_SRCS := $(QUIRC_DIR)/quirc.c $(QUIRC_DIR)/identify.c \
              $(QUIRC_DIR)/decode.c $(QUIRC_DIR)/version_db.c
C_SRCS     := test_quirc.c $(QUIRC_SRCS)
ASM_SRCS   := boot.s

# Object files (all land in BUILD_DIR with flat names)
C_OBJS     := $(patsubst %.c,$(BUILD_DIR)/%.o,$(notdir $(C_SRCS)))
ASM_OBJS   := $(patsubst %.s,$(BUILD_DIR)/%.o,$(notdir $(ASM_SRCS)))
ALL_OBJS   := $(ASM_OBJS) $(C_OBJS)
ELF        := $(BUILD_DIR)/test_quirc.elf

# ---- QEMU ---------------------------------------------------------
QEMU       := qemu-system-arm
QEMU_FLAGS := -machine mps2-an505 -cpu cortex-m33 \
              -nographic -no-reboot \
              -kernel $(ELF)

# ---- Native (host) build -------------------------------------------
HOST_CC     := cc
HOST_CFLAGS := -O2 -g -Wall -I$(QUIRC_DIR) -DNATIVE_BUILD
HOST_EXE    := $(BUILD_DIR)/test_quirc_native

# ====================================================================

.PHONY: all test native clean

all: $(ELF)

# ---- Build directory -----------------------------------------------
$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

# ---- Compile rules (ARM) ------------------------------------------
# Local C sources
$(BUILD_DIR)/test_quirc.o: test_quirc.c uart.h grab_qr_bmp.h | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

# quirc library sources
$(BUILD_DIR)/quirc.o: $(QUIRC_DIR)/quirc.c | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/identify.o: $(QUIRC_DIR)/identify.c | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/decode.o: $(QUIRC_DIR)/decode.c | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/version_db.o: $(QUIRC_DIR)/version_db.c | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

# Assembly
$(BUILD_DIR)/boot.o: boot.s | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

# ---- Link (ARM) ---------------------------------------------------
$(ELF): $(ALL_OBJS) cortex-m33.ld
	$(CC) $(ALL_OBJS) $(LDFLAGS) -o $@
	$(SIZE) $@

# ---- Run in QEMU --------------------------------------------------
TIMEOUT    := gtimeout

test: $(ELF)
	@echo "--- Running quirc test in QEMU Cortex-M33 (MPS2-AN505) ---"
	@$(TIMEOUT) 10 $(QEMU) $(QEMU_FLAGS) < /dev/null 2>&1 | tee $(BUILD_DIR)/test_output.txt; \
	 if grep -q "PASS" $(BUILD_DIR)/test_output.txt; then \
	   echo "--- TEST PASSED ---"; \
	 else \
	   echo "--- TEST FAILED ---"; exit 1; \
	 fi

# ---- Native build & run -------------------------------------------
native: $(HOST_EXE)
	@cp $(TESTS_DIR)/grab_qr.bmp . 2>/dev/null || true
	@echo "--- Running quirc test natively ---"
	./$(HOST_EXE)

$(HOST_EXE): test_quirc.c $(QUIRC_SRCS) | $(BUILD_DIR)
	$(HOST_CC) $(HOST_CFLAGS) $^ -lm -o $@

# ---- Clean ---------------------------------------------------------
clean:
	rm -rf $(BUILD_DIR) grab_qr.bmp
