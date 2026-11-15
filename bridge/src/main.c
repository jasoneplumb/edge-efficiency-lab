/*
 * Intent:  Bench instrument, not application firmware. Forwards every byte
 *          arriving on uart0 (wired to a target's console TX) out this
 *          board's USB-Serial-JTAG console, giving a target with no USB
 *          console of its own (the S2 under the pinned Zephyr — see
 *          boards/adafruit_feather_esp32s2_tft/FACTS.md) a path to the Mac
 *          through a proven profile.
 * Pattern: One identification line at boot, then pure passthrough. The
 *          bytes are forwarded verbatim — the bridge interprets nothing, so
 *          a capture read through it stays a verbatim capture of the
 *          target. Opening the host port reboots this board (measured, C3
 *          FACTS.md), so every connect starts with a fresh "bridge-up"
 *          line; its absence localizes a dead bridge, and its presence
 *          plus target silence localizes a dead target or a bad wire.
 * Wiring:  target TX -> C3 GPIO20 (uart0 RX), GND -> GND. 115200 8N1.
 */

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

/* At 115200 baud a byte arrives every ~87 us; the ESP32-C3 UART FIFO holds
 * 128 bytes, so a 200 us idle nap cannot overrun it.
 */
#define IDLE_POLL_US 200

int main(void)
{
	const struct device *const uart = DEVICE_DT_GET(DT_NODELABEL(uart0));

	if (!device_is_ready(uart)) {
		printk("bridge: {\"report\":\"bridge-error\",\"detail\":\"uart0-not-ready\"}\n");
		return 0;
	}

	printk("bridge: {\"report\":\"bridge-up\",\"board\":\"%s\",\"input\":\"uart0\"}\n",
	       CONFIG_BOARD);

	while (1) {
		unsigned char c;

		if (uart_poll_in(uart, &c) == 0) {
			printk("%c", c);
		} else {
			k_usleep(IDLE_POLL_US);
		}
	}

	return 0;
}
