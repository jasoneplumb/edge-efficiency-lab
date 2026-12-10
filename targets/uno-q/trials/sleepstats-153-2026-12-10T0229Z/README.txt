The sleep counters read around one s2idle suspend on the board, 2026-12-10 02:29 to 02:31 UTC by the bench host's
clock (issue #153, REQ-034, D69). The account is in docs/VALIDATION.md.

Unit 2707241677, image 20251127-441, kernel 6.16.7-g0dd6551ae96b, about 44 minutes after boot. Reached over SSH on
Wi-Fi. The board's USB device port was not on the bench host (adb listed nothing); what powered the board was not
recorded. No sensor, and nothing here is a power figure.

  deploy.json           `bench.py deploy --via ssh`: the six target/*.py as at mainline 140a38c copied to the board,
                        each SHA-256 read back and equal.
  config-excerpt.txt    15 lines of the running image's /proc/config.gz, chosen by name. The whole file (66889 bytes,
                        SHA-256 c123a1d48c1a7f11eab770735de639926edff4a06f5c60b9e2f059d422f5bd06) is on the bench host.
  devicetree-and-cpuidle.txt
                        one SSH command's output, read before the trial: the names under /proc/device-tree's
                        cpus/idle-states, cpus/domain-idle-states and psci, cpu@0's properties, the node whose
                        compatible holds rpm-stats, `lsmod` for qcom_stats and mpm, the cpuidle driver, and cpu0's
                        states. The line `psci` under `== cpu0` is cpu@0's power-domain-names.
  summary.json, cycles.ndjson
                        `cycle.py --control ssh --cycles 1 ... s2idle`, no trial.py options: 1 of 1 passed. The
                        summary's `out` is written with `~` for the bench host's home directory; nothing else is
                        changed.
  trial.ndjson          the trial's record from the board. Its two `sleep_stats` records are the readings before
                        and after the suspend; the verdict's `sleep_states` is what rose between them.
  suspend.json          suspend.py's two readings: 16.76 s suspended by the two clocks, the same boot.
