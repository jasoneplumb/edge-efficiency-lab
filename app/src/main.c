/*
 * Intent:  Template bring-up firmware. Proves the board boots and its console
 *          is reachable, by emitting one machine-readable line per second.
 * Pattern: A repeating report, not a one-shot boot print. On USB consoles the
 *          device re-enumerates across a reset, so a host that opens the port
 *          after the reset has already missed a boot-time line — and on
 *          USB-Serial-JTAG, holding the port open across the reset drives the
 *          very lines that select download mode. Learned on benchloop's
 *          bench; recorded per family in boards/<profile>/FACTS.md.
 * Contract: failures must be structured. tools/smoke.py greps for the
 *          "benchseed: " prefix and parses the JSON after it. A line a
 *          human must interpret is a hint, not a result.
 */

#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#define REPORT_PERIOD_MS 1000U

int main(void)
{
	uint32_t tick = 0;

	while (1) {
		printk("benchseed: {\"report\":\"alive\",\"board\":\"%s\",\"tick\":%u}\n",
		       CONFIG_BOARD, tick);
		tick++;
		k_msleep(REPORT_PERIOD_MS);
	}

	return 0;
}
